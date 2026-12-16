"""Deterministic joint ambulance-hospital candidate generation."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from typing import Any

from backend.app.persistence.models import AmbulanceRecord, HospitalRecord

_CAPABILITY_MAP: dict[str, set[str]] = {
    "CARDIAC_LIKE_SYMPTOMS": {"SIM_ED", "SIM_CARDIAC_SERVICE"},
    "STROKE_LIKE_SYMPTOMS": {"SIM_ED", "SIM_CT", "SIM_STROKE_SERVICE"},
    "MAJOR_TRAUMA_SCENARIO": {"SIM_ED", "SIM_TRAUMA_SERVICE"},
    "RESPIRATORY_DISTRESS_SCENARIO": {"SIM_ED", "SIM_RESPIRATORY_SUPPORT"},
    "OBSTETRIC_SCENARIO": {"SIM_OBSTETRIC_SERVICE"},
    "PEDIATRIC_SCENARIO": {"SIM_PEDIATRIC_EMERGENCY"},
    "BURN_SCENARIO": {"SIM_ED", "SIM_BURN_SERVICE"},
    "GENERAL_EMERGENCY": {"SIM_ED"},
}


def haversine_km(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    radius_km = 6_371.0
    phi_a, phi_b = math.radians(lat_a), math.radians(lat_b)
    d_phi = math.radians(lat_b - lat_a)
    d_lambda = math.radians(lon_b - lon_a)
    value = (
        math.sin(d_phi / 2) ** 2 + math.cos(phi_a) * math.cos(phi_b) * math.sin(d_lambda / 2) ** 2
    )
    return radius_km * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def duration_minutes(distance_km: float, speed_kmh: float, fixed_delay_min: float = 1.0) -> float:
    return fixed_delay_min + (distance_km / max(speed_kmh, 1.0)) * 60.0


@dataclass(frozen=True, slots=True)
class AllocationContext:
    plan_id: str
    scene_latitude: float
    scene_longitude: float
    category: str
    urgency: str


def build_candidates(
    context: AllocationContext,
    ambulances: list[AmbulanceRecord],
    hospitals: list[HospitalRecord],
) -> list[dict[str, Any]]:
    required = _CAPABILITY_MAP.get(context.category)
    candidates: list[dict[str, Any]] = []
    for ambulance in ambulances:
        for hospital in hospitals:
            exclusions: list[str] = []
            if ambulance.status != "AVAILABLE":
                exclusions.append("AMBULANCE_NOT_AVAILABLE")
            if context.urgency == "P1" and "ALS" not in ambulance.capabilities:
                exclusions.append("ALS_REQUIRED_FOR_P1_POLICY")
            if hospital.status != "OPERATING":
                exclusions.append("HOSPITAL_NOT_OPERATING")
            if required is None:
                exclusions.append("CATEGORY_REQUIRES_MANUAL_REVIEW")
            elif not required.issubset(set(hospital.capabilities)):
                exclusions.append("REQUIRED_SIMULATED_CAPABILITY_MISSING")
            consumed = hospital.unavailable_units + hospital.held_units + hospital.reserved_units
            if consumed >= hospital.total_units:
                exclusions.append("SIMULATED_CAPACITY_UNAVAILABLE")

            leg_a_km = haversine_km(
                ambulance.latitude,
                ambulance.longitude,
                context.scene_latitude,
                context.scene_longitude,
            )
            leg_b_km = haversine_km(
                context.scene_latitude,
                context.scene_longitude,
                hospital.latitude,
                hospital.longitude,
            )
            eta_scene = duration_minutes(leg_a_km, 32.0, 1.5)
            eta_hospital = duration_minutes(leg_b_km, 27.0, 2.0)
            coverage_penalty = 4.0 if ambulance.home_zone in {"SOUTH", "NORTH_WEST"} else 2.0
            capacity_pressure = (consumed / hospital.total_units) * 10.0
            fairness_penalty = (
                0.75 if ambulance.vehicle_type == "ALS" and context.urgency != "P1" else 0.0
            )
            total_cost = (
                eta_scene
                + 0.72 * eta_hospital
                + coverage_penalty
                + capacity_pressure
                + fairness_penalty
            )
            candidate_id = str(
                uuid.uuid5(
                    uuid.UUID(context.plan_id),
                    f"{ambulance.id}:{hospital.id}",
                )
            )
            candidates.append(
                {
                    "id": candidate_id,
                    "ambulance_id": ambulance.id,
                    "ambulance_code": ambulance.code,
                    "ambulance_version": ambulance.version,
                    "hospital_id": hospital.id,
                    "hospital_code": hospital.code,
                    "hospital_name": hospital.name,
                    "hospital_version": hospital.version,
                    "feasible": not exclusions,
                    "exclusion_codes": exclusions,
                    "eta_to_scene_min": round(eta_scene, 2),
                    "eta_scene_to_hospital_min": round(eta_hospital, 2),
                    "total_response_cost": round(total_cost, 3),
                    "components": {
                        "leg_a_distance_km": round(leg_a_km, 3),
                        "leg_b_distance_km": round(leg_b_km, 3),
                        "coverage_penalty": coverage_penalty,
                        "capacity_pressure": round(capacity_pressure, 3),
                        "fairness_penalty": fairness_penalty,
                    },
                    "rank": None,
                }
            )

    feasible = sorted(
        (candidate for candidate in candidates if candidate["feasible"]),
        key=lambda candidate: (candidate["total_response_cost"], candidate["id"]),
    )
    for rank, candidate in enumerate(feasible, start=1):
        candidate["rank"] = rank
    return sorted(
        candidates,
        key=lambda candidate: (
            not candidate["feasible"],
            candidate["rank"] if candidate["rank"] is not None else 10_000,
            candidate["total_response_cost"],
        ),
    )


def required_capability(category: str) -> str:
    capabilities = required_capabilities(category)
    return sorted(capabilities)[0]


def required_capabilities(category: str) -> set[str]:
    return set(_CAPABILITY_MAP.get(category, {"SIM_ED"}))
