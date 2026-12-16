#!/usr/bin/env python3
"""Build and verify deterministic, participant-free SUMO topology demand.

This utility deliberately does not claim to model observed traffic demand.  It samples
origin/destination edges from the passenger-edge set that is mutually reachable with a fixed
anchor.  That makes the small scenario useful for reproducible routing and runtime checks while
keeping the stronger mobility experiment gated on a separately calibrated demand model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _selection_edges(path: Path) -> set[str]:
    edges: set[str] = set()
    with path.open(encoding="utf-8") as stream:
        for line_number, raw_line in enumerate(stream, start=1):
            line = raw_line.strip()
            if not line:
                continue
            if not line.startswith("edge:") or len(line) == len("edge:"):
                raise ValueError(f"{path}:{line_number}: expected a non-empty edge selection")
            edges.add(line.removeprefix("edge:"))
    if not edges:
        raise ValueError(f"{path}: selection contains no edges")
    return edges


def _write_xml(root: ET.Element, path: Path) -> None:
    ET.indent(root, space="    ")
    tree = ET.ElementTree(root)
    tree.write(path, encoding="UTF-8", xml_declaration=True, short_empty_elements=True)
    with path.open("ab") as stream:
        stream.write(b"\n")


def _create(args: argparse.Namespace) -> None:
    reachable_from = _selection_edges(args.reachable_from)
    can_reach = _selection_edges(args.can_reach)
    mutually_reachable = (reachable_from & can_reach) - {args.anchor}
    required_pool = args.count * 2
    if len(mutually_reachable) < required_pool:
        raise ValueError(
            "mutually reachable edge pool is too small: "
            f"need at least {required_pool}, found {len(mutually_reachable)}"
        )

    def rank(edge_id: str) -> tuple[str, str]:
        material = f"{args.seed}:{edge_id}".encode()
        return hashlib.sha256(material).hexdigest(), edge_id

    ranked = sorted(mutually_reachable, key=rank)
    origins = ranked[: args.count]
    destinations = ranked[args.count : required_pool]

    routes = ET.Element(
        "routes",
        {
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
            "xsi:noNamespaceSchemaLocation": "https://sumo.dlr.de/xsd/routes_file.xsd",
        },
    )
    ET.SubElement(
        routes,
        "vType",
        {
            "id": "synthetic_passenger",
            "vClass": "passenger",
            "sigma": "0",
            "speedDev": "0",
        },
    )
    for index, (origin, destination) in enumerate(zip(origins, destinations, strict=True)):
        departure = args.begin + index * args.period
        if departure >= args.end:
            raise ValueError(
                f"trip {index} departs at {departure}, outside the half-open "
                f"[{args.begin}, {args.end}) interval"
            )
        ET.SubElement(
            routes,
            "trip",
            {
                "id": f"synthetic-{index:03d}",
                "type": "synthetic_passenger",
                "depart": f"{departure:.2f}",
                "from": origin,
                "to": destination,
                "departLane": "best",
                "departSpeed": "max",
            },
        )
    _write_xml(routes, args.output)

    metadata = {
        "schema_version": 1,
        "scenario_id": "mumbai-topology-demand-v1",
        "participant_free": True,
        "traffic_demand_claim": False,
        "purpose": "deterministic directed-routing and SUMO runtime verification",
        "seed": args.seed,
        "anchor_edge": args.anchor,
        "selection_algorithm": "sha256(seed + ':' + edge_id) over anchor SCC intersection",
        "reachable_from_anchor_edges": len(reachable_from),
        "can_reach_anchor_edges": len(can_reach),
        "mutually_reachable_pool_edges_excluding_anchor": len(mutually_reachable),
        "trip_count_requested": args.count,
        "unique_origins": len(set(origins)),
        "unique_destinations": len(set(destinations)),
        "begin_seconds": args.begin,
        "end_seconds": args.end,
        "period_seconds": args.period,
        "inputs": {
            args.reachable_from.name: _sha256(args.reachable_from),
            args.can_reach.name: _sha256(args.can_reach),
        },
        "trip_file": {"path": args.output.name, "sha256": _sha256(args.output)},
        "limitations": [
            "This topology-check demand is not calibrated against observed Mumbai traffic.",
            "Hash-ranked edges are reproducible but are not a geographic or population sample.",
            "Successful simulated routes do not establish real dispatch, travel-time, or "
            "safety performance.",
        ],
    }
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def _validate(args: argparse.Namespace) -> None:
    # Both documents are locally generated from pinned inputs; no untrusted XML enters this tool.
    trip_root = ET.parse(args.trips).getroot()  # noqa: S314
    route_root = ET.parse(args.routes).getroot()  # noqa: S314
    trips = {item.attrib["id"]: item for item in trip_root.findall("trip")}
    vehicles = {item.attrib["id"]: item for item in route_root.findall("vehicle")}

    if len(trips) != args.expected_count:
        raise ValueError(f"expected {args.expected_count} input trips, found {len(trips)}")
    if len(vehicles) != args.expected_count:
        raise ValueError(f"expected {args.expected_count} routed vehicles, found {len(vehicles)}")
    if trips.keys() != vehicles.keys():
        missing = sorted(trips.keys() - vehicles.keys())
        unexpected = sorted(vehicles.keys() - trips.keys())
        raise ValueError(f"route IDs differ; missing={missing}, unexpected={unexpected}")

    edge_counts: list[int] = []
    for vehicle_id, trip in trips.items():
        route = vehicles[vehicle_id].find("route")
        if route is None:
            raise ValueError(f"vehicle {vehicle_id} has no explicit route")
        edges = route.attrib.get("edges", "").split()
        if len(edges) < 2:
            raise ValueError(f"vehicle {vehicle_id} has fewer than two route edges")
        if edges[0] != trip.attrib["from"] or edges[-1] != trip.attrib["to"]:
            raise ValueError(f"vehicle {vehicle_id} route endpoints do not match its trip")
        edge_counts.append(len(edges))

    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    expected_inputs = {
        args.reachable_from.name: _sha256(args.reachable_from),
        args.can_reach.name: _sha256(args.can_reach),
    }
    if metadata.get("inputs") != expected_inputs:
        raise ValueError("demand metadata does not match the directed-reachability selections")
    metadata["validation"] = {
        "status": "PASS",
        "routed_vehicle_count": len(vehicles),
        "routes_with_nonempty_explicit_paths": len(edge_counts),
        "route_edge_count_min": min(edge_counts),
        "route_edge_count_median": statistics.median(edge_counts),
        "route_edge_count_max": max(edge_counts),
        "route_file": {"path": args.routes.name, "sha256": _sha256(args.routes)},
    }
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create", help="create fixed trips from a directed SCC")
    create.add_argument("--reachable-from", type=Path, required=True)
    create.add_argument("--can-reach", type=Path, required=True)
    create.add_argument("--anchor", required=True)
    create.add_argument("--seed", type=int, required=True)
    create.add_argument("--count", type=int, required=True)
    create.add_argument("--begin", type=float, default=0.0)
    create.add_argument("--end", type=float, required=True)
    create.add_argument("--period", type=float, required=True)
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--metadata", type=Path, required=True)
    create.set_defaults(handler=_create)

    validate = subparsers.add_parser("validate", help="fail unless every trip has a routed path")
    validate.add_argument("--trips", type=Path, required=True)
    validate.add_argument("--routes", type=Path, required=True)
    validate.add_argument("--metadata", type=Path, required=True)
    validate.add_argument("--reachable-from", type=Path, required=True)
    validate.add_argument("--can-reach", type=Path, required=True)
    validate.add_argument("--expected-count", type=int, required=True)
    validate.set_defaults(handler=_validate)
    return parser


def main() -> None:
    args = _parser().parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
