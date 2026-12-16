"""Provider-neutral two-leg routing contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import isfinite

from ..common import DomainValidationError, GeoPoint, require_nonempty, require_utc


class RouteProvider(StrEnum):
    OSRM_STATIC = "OSRM_STATIC"
    SUMO_SIMULATED = "SUMO_SIMULATED"


class RouteLeg(StrEnum):
    TO_SCENE = "TO_SCENE"
    TO_HOSPITAL = "TO_HOSPITAL"


class RouteStatus(StrEnum):
    PREVIEW = "PREVIEW"
    ACTIVE = "ACTIVE"
    STALE = "STALE"
    CANCELLED = "CANCELLED"


class RerouteReason(StrEnum):
    BLOCKED_EDGE = "BLOCKED_EDGE"
    DESTINATION_CHANGED = "DESTINATION_CHANGED"
    OFF_ROUTE = "OFF_ROUTE"
    ETA_DEGRADED = "ETA_DEGRADED"
    INTERVAL = "INTERVAL"
    EXPLICIT_REQUEST = "EXPLICIT_REQUEST"
    NONE = "NONE"


@dataclass(frozen=True, slots=True)
class ProviderEdgeRef:
    provider: RouteProvider
    edge_id: str
    network_manifest_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "edge_id", require_nonempty(self.edge_id, "edge_id"))
        object.__setattr__(
            self,
            "network_manifest_hash",
            require_nonempty(self.network_manifest_hash, "network_manifest_hash"),
        )


@dataclass(frozen=True, slots=True)
class RouteClosure:
    closure_id: str
    geometry: tuple[GeoPoint, ...]
    provider_edges: tuple[ProviderEdgeRef, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "closure_id", require_nonempty(self.closure_id, "closure_id"))
        if len(self.geometry) < 2:
            raise DomainValidationError("closure geometry must contain at least two points")
        if not self.provider_edges:
            raise DomainValidationError("closure must contain provider-specific edge references")


@dataclass(frozen=True, slots=True)
class RouteRequest:
    origin: GeoPoint
    destination: GeoPoint
    departure_time: datetime
    vehicle_profile: str
    closures: tuple[RouteClosure, ...]
    network_manifest_hash: str
    provider: RouteProvider

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "departure_time", require_utc(self.departure_time, "departure_time")
        )
        object.__setattr__(
            self, "vehicle_profile", require_nonempty(self.vehicle_profile, "vehicle_profile")
        )
        object.__setattr__(
            self,
            "network_manifest_hash",
            require_nonempty(self.network_manifest_hash, "network_manifest_hash"),
        )
        for closure in self.closures:
            for edge in closure.provider_edges:
                if (
                    edge.provider is self.provider
                    and edge.network_manifest_hash != self.network_manifest_hash
                ):
                    raise DomainValidationError("closure edge belongs to another network manifest")


@dataclass(frozen=True, slots=True)
class RouteResult:
    provider: RouteProvider
    geometry: tuple[GeoPoint, ...]
    distance_m: float
    duration_s: float
    edge_ids: tuple[str, ...]
    snapped_origin: GeoPoint
    snapped_destination: GeoPoint
    computed_at: datetime
    network_manifest_hash: str
    traffic_snapshot_or_step: str | None = None
    uncertainty_s: float | None = None

    def __post_init__(self) -> None:
        if len(self.geometry) < 2:
            raise DomainValidationError("route geometry must contain at least two points")
        if not isfinite(self.distance_m) or self.distance_m < 0:
            raise DomainValidationError("distance_m must be finite and non-negative")
        if not isfinite(self.duration_s) or self.duration_s <= 0:
            raise DomainValidationError("duration_s must be finite and positive")
        if not self.edge_ids or any(not edge_id.strip() for edge_id in self.edge_ids):
            raise DomainValidationError("route edge_ids must be non-empty")
        object.__setattr__(self, "computed_at", require_utc(self.computed_at, "computed_at"))
        object.__setattr__(
            self,
            "network_manifest_hash",
            require_nonempty(self.network_manifest_hash, "network_manifest_hash"),
        )
        if self.uncertainty_s is not None:
            if not isfinite(self.uncertainty_s) or self.uncertainty_s < 0:
                raise DomainValidationError("uncertainty_s must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class RoutePlan:
    route_id: str
    incident_id: str
    assignment_id: str
    leg: RouteLeg
    version: int
    provider: RouteProvider
    origin: GeoPoint
    destination: GeoPoint
    geometry: tuple[GeoPoint, ...]
    distance_m: float
    duration_s: float
    edge_ids: tuple[str, ...]
    network_manifest_hash: str
    computed_at: datetime
    status: RouteStatus = RouteStatus.PREVIEW
    driver_acknowledged: bool = False
    stale_reason: str | None = None

    def __post_init__(self) -> None:
        for name in ("route_id", "incident_id", "assignment_id", "network_manifest_hash"):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        if self.version <= 0:
            raise DomainValidationError("route plan version must be positive")
        object.__setattr__(self, "computed_at", require_utc(self.computed_at, "computed_at"))
        if self.status is RouteStatus.STALE and self.stale_reason is None:
            raise DomainValidationError("stale route requires a reason")
        if self.status is not RouteStatus.STALE and self.stale_reason is not None:
            raise DomainValidationError("stale_reason is valid only for stale routes")


@dataclass(frozen=True, slots=True)
class RerouteAssessment:
    required: bool
    reason: RerouteReason
    safety_trigger: bool
