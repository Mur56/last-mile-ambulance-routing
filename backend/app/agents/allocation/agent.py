"""Agent 2: deterministic hard-filtering and explainable pair ranking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isclose

from ...domain.common import DomainValidationError, EvidenceRef, require_nonempty, require_utc
from ...domain.resources import (
    AmbulanceSnapshot,
    AmbulanceStatus,
    HospitalOperationalStatus,
    HospitalSnapshot,
)
from ..types import DecisionOwner, ProposedAction, proposal


@dataclass(frozen=True, slots=True)
class ObjectiveWeights:
    scene_time: float
    hospital_time: float
    capability_penalty: float
    capacity_risk: float
    workload: float
    uncertainty: float
    civilian_disruption: float
    reliability: float

    def __post_init__(self) -> None:
        values = self.values()
        if any(value < 0.0 for value in values):
            raise DomainValidationError("objective weights must be non-negative")
        if not isclose(sum(values), 1.0, abs_tol=1e-9):
            raise DomainValidationError("objective weights must sum to one")

    def values(self) -> tuple[float, ...]:
        return (
            self.scene_time,
            self.hospital_time,
            self.capability_penalty,
            self.capacity_risk,
            self.workload,
            self.uncertainty,
            self.civilian_disruption,
            self.reliability,
        )


@dataclass(frozen=True, slots=True)
class NormalizedPairMetrics:
    scene_time: float
    hospital_time: float
    capability_penalty: float
    capacity_risk: float
    workload: float
    uncertainty: float
    civilian_disruption: float
    reliability: float

    def __post_init__(self) -> None:
        if any(not 0.0 <= value <= 1.0 for value in self.values()):
            raise DomainValidationError("normalized objective components must be in [0, 1]")

    def values(self) -> tuple[float, ...]:
        return (
            self.scene_time,
            self.hospital_time,
            self.capability_penalty,
            self.capacity_risk,
            self.workload,
            self.uncertainty,
            self.civilian_disruption,
            self.reliability,
        )


@dataclass(frozen=True, slots=True)
class PairObservation:
    ambulance: AmbulanceSnapshot
    hospital: HospitalSnapshot
    resource_code: str
    required_units: int
    required_vehicle_capabilities: frozenset[str]
    required_hospital_capabilities: frozenset[str]
    route_to_scene_exists: bool
    route_to_hospital_exists: bool
    conflicting_assignment_or_hold: bool
    metrics: NormalizedPairMetrics
    evidence: tuple[EvidenceRef, ...]

    def __post_init__(self) -> None:
        require_nonempty(self.resource_code, "resource_code")
        if self.required_units <= 0:
            raise DomainValidationError("required_units must be positive")


@dataclass(frozen=True, slots=True)
class AllocationObservation:
    incident_id: str
    incident_version: int
    scene_confirmed: bool
    scene_in_study_polygon: bool
    now: datetime
    ambulance_max_age: timedelta
    hospital_max_age: timedelta
    pairs: tuple[PairObservation, ...]
    weights: ObjectiveWeights
    policy_version: str
    config_version: str
    evidence: tuple[EvidenceRef, ...]
    top_k: int = 3

    def __post_init__(self) -> None:
        require_nonempty(self.incident_id, "incident_id")
        require_nonempty(self.policy_version, "policy_version")
        require_nonempty(self.config_version, "config_version")
        object.__setattr__(self, "now", require_utc(self.now, "now"))
        if self.incident_version < 0 or self.top_k <= 0:
            raise DomainValidationError("incident_version/top_k are invalid")
        if self.ambulance_max_age.total_seconds() <= 0:
            raise DomainValidationError("ambulance_max_age must be positive")
        if self.hospital_max_age.total_seconds() <= 0:
            raise DomainValidationError("hospital_max_age must be positive")
        pair_keys = [
            (pair.ambulance.ambulance_id, pair.hospital.hospital_id) for pair in self.pairs
        ]
        if len(pair_keys) != len(set(pair_keys)):
            raise DomainValidationError("allocation candidate pairs must be unique")
        if not self.evidence:
            raise DomainValidationError("allocation observation requires evidence")


@dataclass(frozen=True, slots=True)
class RankedPair:
    ambulance_id: str
    hospital_id: str
    total_cost: float
    display_score: float
    components: NormalizedPairMetrics
    ambulance_version: int
    hospital_version: int
    capacity_version: int


@dataclass(frozen=True, slots=True)
class ExcludedPair:
    ambulance_id: str
    hospital_id: str
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AllocationPlanPayload:
    ranked_pairs: tuple[RankedPair, ...]
    recommended_pairs: tuple[RankedPair, ...]
    exclusions: tuple[ExcludedPair, ...]
    policy_version: str


class JointResourceAllocationAgent:
    """Enumerates, hard-filters, and ranks; it never reserves a resource."""

    owner = DecisionOwner.ALLOCATION

    @staticmethod
    def _exclusions(observation: AllocationObservation, pair: PairObservation) -> tuple[str, ...]:
        reasons: list[str] = []
        if not observation.scene_confirmed:
            reasons.append("SCENE_NOT_CONFIRMED")
        if not observation.scene_in_study_polygon:
            reasons.append("SCENE_OUTSIDE_STUDY_POLYGON")
        if pair.ambulance.status is not AmbulanceStatus.AVAILABLE:
            reasons.append("AMBULANCE_NOT_AVAILABLE")
        if pair.ambulance.location is None:
            reasons.append("AMBULANCE_LOCATION_MISSING")
        elif not pair.ambulance.is_fresh(observation.now, observation.ambulance_max_age):
            reasons.append("AMBULANCE_LOCATION_STALE")
        if not pair.ambulance.supports(pair.required_vehicle_capabilities):
            reasons.append("AMBULANCE_CAPABILITY_MISMATCH")
        if pair.hospital.operational_status is not HospitalOperationalStatus.ACCEPTING:
            reasons.append("HOSPITAL_NOT_ACCEPTING")
        if not pair.hospital.is_fresh(observation.now, observation.hospital_max_age):
            reasons.append("HOSPITAL_SNAPSHOT_STALE")
        if not pair.hospital.supports(pair.required_hospital_capabilities):
            reasons.append("HOSPITAL_CAPABILITY_MISMATCH")
        capacity = pair.hospital.capacity_for(pair.resource_code)
        if capacity is None:
            reasons.append("CAPACITY_RESOURCE_MISSING")
        elif capacity.free_units < pair.required_units:
            reasons.append("INSUFFICIENT_CAPACITY")
        if not pair.route_to_scene_exists:
            reasons.append("ROUTE_TO_SCENE_UNAVAILABLE")
        if not pair.route_to_hospital_exists:
            reasons.append("ROUTE_TO_HOSPITAL_UNAVAILABLE")
        if pair.conflicting_assignment_or_hold:
            reasons.append("ACTIVE_RESOURCE_CONFLICT")
        return tuple(reasons)

    def propose(self, observation: AllocationObservation) -> ProposedAction[AllocationPlanPayload]:
        ranked: list[RankedPair] = []
        excluded: list[ExcludedPair] = []
        for pair in observation.pairs:
            reasons = self._exclusions(observation, pair)
            if reasons:
                excluded.append(
                    ExcludedPair(
                        pair.ambulance.ambulance_id,
                        pair.hospital.hospital_id,
                        reasons,
                    )
                )
                continue
            capacity = pair.hospital.capacity_for(pair.resource_code)
            assert capacity is not None
            total_cost = sum(
                weight * component
                for weight, component in zip(
                    observation.weights.values(), pair.metrics.values(), strict=True
                )
            )
            ranked.append(
                RankedPair(
                    ambulance_id=pair.ambulance.ambulance_id,
                    hospital_id=pair.hospital.hospital_id,
                    total_cost=total_cost,
                    display_score=100.0 * (1.0 - total_cost),
                    components=pair.metrics,
                    ambulance_version=pair.ambulance.version,
                    hospital_version=pair.hospital.version,
                    capacity_version=capacity.version,
                )
            )
        ranked.sort(key=lambda item: (item.total_cost, item.ambulance_id, item.hospital_id))
        excluded.sort(key=lambda item: (item.ambulance_id, item.hospital_id))
        selected = tuple(ranked[: observation.top_k])
        payload = AllocationPlanPayload(
            tuple(ranked), selected, tuple(excluded), observation.policy_version
        )
        action = "allocation_plan_proposed" if selected else "no_feasible_resource"
        reasons = ("HUMAN_DISPATCH_APPROVAL_REQUIRED",) if selected else ("NO_FEASIBLE_PAIR",)
        pair_evidence = tuple(item for pair in observation.pairs for item in pair.evidence)
        evidence = observation.evidence + pair_evidence
        return proposal(
            owner=self.owner,
            incident_id=observation.incident_id,
            incident_version=observation.incident_version,
            action=action,
            payload=payload,
            evidence=evidence,
            reason_codes=reasons,
            requires_human_gate=True,
            config_version=observation.config_version,
        )
