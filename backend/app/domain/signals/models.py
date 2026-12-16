"""SUMO-only bounded traffic-priority domain models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import isfinite

from ..common import DomainValidationError, require_nonempty, require_utc

SIMULATION_LABEL = "SUMO SIMULATION - NO REAL SIGNAL CONTROL"


class PriorityState(StrEnum):
    NORMAL = "NORMAL"
    REQUESTED = "REQUESTED"
    DENIED = "DENIED"
    CLEARANCE = "CLEARANCE"
    PRIORITY_GREEN = "PRIORITY_GREEN"
    CLEARANCE_TO_RESTORE = "CLEARANCE_TO_RESTORE"
    RECOVERY = "RECOVERY"


class PriorityDenialCode(StrEnum):
    NOT_SIMULATION = "NOT_SIMULATION"
    KILL_SWITCH_ACTIVE = "KILL_SWITCH_ACTIVE"
    ASSIGNMENT_NOT_ACKNOWLEDGED = "ASSIGNMENT_NOT_ACKNOWLEDGED"
    INCIDENT_PHASE_INELIGIBLE = "INCIDENT_PHASE_INELIGIBLE"
    STALE_TELEMETRY = "STALE_TELEMETRY"
    STALE_ROUTE_VERSION = "STALE_ROUTE_VERSION"
    POLICY_VERSION_MISMATCH = "POLICY_VERSION_MISMATCH"
    MOVEMENT_MAP_INVALID = "MOVEMENT_MAP_INVALID"
    CONFLICT = "CONFLICT"
    CLEARANCE_POLICY_INVALID = "CLEARANCE_POLICY_INVALID"
    MAX_RED_EXCEEDED = "MAX_RED_EXCEEDED"
    CIVILIAN_DELAY_BUDGET_EXCEEDED = "CIVILIAN_DELAY_BUDGET_EXCEEDED"
    GREEN_EXTENSION_EXCEEDED = "GREEN_EXTENSION_EXCEEDED"
    OVERRIDE_LIMIT_EXCEEDED = "OVERRIDE_LIMIT_EXCEEDED"


@dataclass(frozen=True, slots=True)
class SignalPriorityPolicy:
    policy_version: str
    simulation_only: bool = True
    min_yellow_s: float = 3.0
    min_all_red_s: float = 1.0
    max_green_extension_s: float = 20.0
    max_override_s: float = 45.0
    max_opposing_red_s: float = 120.0
    civilian_delay_budget_s: float = 120.0

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "policy_version", require_nonempty(self.policy_version, "policy_version")
        )
        values = (
            self.min_yellow_s,
            self.min_all_red_s,
            self.max_green_extension_s,
            self.max_override_s,
            self.max_opposing_red_s,
            self.civilian_delay_budget_s,
        )
        if any(not isfinite(value) or value <= 0 for value in values):
            raise DomainValidationError("all priority policy limits must be positive")


@dataclass(frozen=True, slots=True)
class SignalControllerSnapshot:
    program_id: str
    phase_id: str
    phase_remaining_s: float
    simulation_step: str
    snapshot_hash: str

    def __post_init__(self) -> None:
        for name in ("program_id", "phase_id", "simulation_step", "snapshot_hash"):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        if not isfinite(self.phase_remaining_s) or self.phase_remaining_s < 0:
            raise DomainValidationError("phase_remaining_s must be non-negative")


@dataclass(frozen=True, slots=True)
class PriorityRequest:
    request_id: str
    incident_id: str
    assignment_id: str
    vehicle_id: str
    signal_id: str
    approach_id: str
    route_version: int
    policy_version: str
    state: PriorityState
    requested_at: datetime
    version: int = 0
    original_snapshot: SignalControllerSnapshot | None = None
    denial_codes: tuple[PriorityDenialCode, ...] = ()
    override_started_at: datetime | None = None
    restored_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in (
            "request_id",
            "incident_id",
            "assignment_id",
            "vehicle_id",
            "signal_id",
            "approach_id",
            "policy_version",
        ):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        if self.route_version <= 0 or self.version < 0:
            raise DomainValidationError(
                "route version must be positive and request version non-negative"
            )
        object.__setattr__(self, "requested_at", require_utc(self.requested_at, "requested_at"))
        if self.override_started_at is not None:
            object.__setattr__(
                self,
                "override_started_at",
                require_utc(self.override_started_at, "override_started_at"),
            )
        if self.restored_at is not None:
            object.__setattr__(self, "restored_at", require_utc(self.restored_at, "restored_at"))
        snapshot_states = {
            PriorityState.CLEARANCE,
            PriorityState.PRIORITY_GREEN,
            PriorityState.CLEARANCE_TO_RESTORE,
            PriorityState.RECOVERY,
        }
        if self.state in snapshot_states and self.original_snapshot is None:
            raise DomainValidationError("mutating priority states require an original snapshot")
        if self.state not in snapshot_states and self.original_snapshot is not None:
            raise DomainValidationError("snapshot is only valid during intervention/recovery")
        if self.state is PriorityState.DENIED and not self.denial_codes:
            raise DomainValidationError("denied request requires stable denial codes")
        if self.state is not PriorityState.DENIED and self.denial_codes:
            raise DomainValidationError("denial codes are only valid in DENIED")
        if self.state is PriorityState.NORMAL and self.restored_at is None and self.version > 0:
            raise DomainValidationError("returned NORMAL state requires restoration evidence")


@dataclass(frozen=True, slots=True)
class PriorityEligibility:
    simulation_mode: bool
    kill_switch_active: bool
    crew_acknowledged_assignment: bool
    incident_phase_eligible: bool
    telemetry_fresh: bool
    observed_route_version: int
    movement_map_valid: bool
    conflicting_green: bool
    clearance_policy_valid: bool
    predicted_opposing_red_s: float
    predicted_civilian_delay_s: float
    requested_green_extension_s: float
    requested_override_s: float

    def __post_init__(self) -> None:
        if self.observed_route_version <= 0:
            raise DomainValidationError("observed_route_version must be positive")
        numeric_values = (
            self.predicted_opposing_red_s,
            self.predicted_civilian_delay_s,
            self.requested_green_extension_s,
            self.requested_override_s,
        )
        if any(not isfinite(value) or value < 0 for value in numeric_values):
            raise DomainValidationError("predicted priority values must be non-negative")


@dataclass(frozen=True, slots=True)
class PriorityEligibilityDecision:
    request_id: str
    request_version: int
    policy_version: str
    route_version: int
    allowed: bool
    denial_codes: tuple[PriorityDenialCode, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "request_id", require_nonempty(self.request_id, "request_id"))
        object.__setattr__(
            self, "policy_version", require_nonempty(self.policy_version, "policy_version")
        )
        if self.request_version < 0 or self.route_version <= 0:
            raise DomainValidationError("eligibility decision versions are invalid")
        if self.allowed and self.denial_codes:
            raise DomainValidationError("allowed eligibility cannot contain denial codes")
        if not self.allowed and not self.denial_codes:
            raise DomainValidationError("denied eligibility requires denial codes")
