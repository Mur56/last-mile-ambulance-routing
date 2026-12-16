"""Fictional ambulance, hospital, capacity, and assignment domain models."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum

from ..common import (
    DomainValidationError,
    GeoPoint,
    InvariantViolation,
    require_nonempty,
    require_utc,
)


class AmbulanceStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    RESERVED = "RESERVED"
    IN_MISSION = "IN_MISSION"
    OUT_OF_SERVICE = "OUT_OF_SERVICE"


class HospitalOperationalStatus(StrEnum):
    ACCEPTING = "ACCEPTING"
    NOT_ACCEPTING = "NOT_ACCEPTING"
    OFFLINE = "OFFLINE"


class AssignmentState(StrEnum):
    RESERVED = "RESERVED"
    AWAITING_CREW_ACK = "AWAITING_CREW_ACK"
    EN_ROUTE_TO_SCENE = "EN_ROUTE_TO_SCENE"
    AT_SCENE = "AT_SCENE"
    READY_FOR_TRANSPORT = "READY_FOR_TRANSPORT"
    TRANSPORTING = "TRANSPORTING"
    ARRIVED_HOSPITAL = "ARRIVED_HOSPITAL"
    MANUAL_HOLD = "MANUAL_HOLD"
    RELEASED = "RELEASED"
    CANCELLED = "CANCELLED"


TERMINAL_ASSIGNMENT_STATES = frozenset({AssignmentState.RELEASED, AssignmentState.CANCELLED})


@dataclass(frozen=True, slots=True)
class AmbulanceSnapshot:
    ambulance_id: str
    status: AmbulanceStatus
    version: int
    capabilities: frozenset[str]
    location: GeoPoint | None
    observed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "ambulance_id",
            require_nonempty(self.ambulance_id, "ambulance_id"),
        )
        if self.version < 0:
            raise DomainValidationError("ambulance version must be non-negative")
        object.__setattr__(self, "observed_at", require_utc(self.observed_at, "observed_at"))
        if any(not capability.strip() for capability in self.capabilities):
            raise DomainValidationError("ambulance capabilities must not be empty")

    def is_fresh(self, now: datetime, maximum_age: timedelta) -> bool:
        now = require_utc(now, "now")
        if maximum_age.total_seconds() <= 0:
            raise DomainValidationError("maximum_age must be positive")
        age = now - self.observed_at
        return timedelta(0) <= age <= maximum_age

    def supports(self, required: frozenset[str]) -> bool:
        return required.issubset(self.capabilities)


@dataclass(frozen=True, slots=True)
class HospitalCapacity:
    resource_code: str
    total_units: int
    unavailable_units: int = 0
    held_units: int = 0
    reserved_units: int = 0
    version: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "resource_code",
            require_nonempty(self.resource_code, "resource_code"),
        )
        values = (
            self.total_units,
            self.unavailable_units,
            self.held_units,
            self.reserved_units,
            self.version,
        )
        if any(value < 0 for value in values):
            raise DomainValidationError("capacity counters and version must be non-negative")
        if self.unavailable_units + self.held_units + self.reserved_units > self.total_units:
            raise InvariantViolation("capacity consumption exceeds total units")

    @property
    def free_units(self) -> int:
        return self.total_units - self.unavailable_units - self.held_units - self.reserved_units

    def with_hold(self, units: int) -> HospitalCapacity:
        if units <= 0:
            raise DomainValidationError("hold units must be positive")
        if self.free_units < units:
            raise InvariantViolation("insufficient free capacity for hold")
        return replace(self, held_units=self.held_units + units, version=self.version + 1)

    def accept_hold(self, units: int) -> HospitalCapacity:
        if units <= 0 or self.held_units < units:
            raise InvariantViolation("accepted units must come from an existing hold")
        return replace(
            self,
            held_units=self.held_units - units,
            reserved_units=self.reserved_units + units,
            version=self.version + 1,
        )

    def release_hold(self, units: int) -> HospitalCapacity:
        if units <= 0 or self.held_units < units:
            raise InvariantViolation("cannot release more held units than exist")
        return replace(self, held_units=self.held_units - units, version=self.version + 1)

    def release_reservation(self, units: int) -> HospitalCapacity:
        if units <= 0 or self.reserved_units < units:
            raise InvariantViolation("cannot release more reserved units than exist")
        return replace(self, reserved_units=self.reserved_units - units, version=self.version + 1)


@dataclass(frozen=True, slots=True)
class HospitalSnapshot:
    hospital_id: str
    operational_status: HospitalOperationalStatus
    version: int
    capabilities: frozenset[str]
    capacities: tuple[HospitalCapacity, ...]
    location: GeoPoint
    observed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "hospital_id", require_nonempty(self.hospital_id, "hospital_id"))
        if self.version < 0:
            raise DomainValidationError("hospital version must be non-negative")
        object.__setattr__(self, "observed_at", require_utc(self.observed_at, "observed_at"))
        codes = [capacity.resource_code for capacity in self.capacities]
        if len(codes) != len(set(codes)):
            raise DomainValidationError("hospital capacity resource codes must be unique")

    def capacity_for(self, resource_code: str) -> HospitalCapacity | None:
        return next(
            (capacity for capacity in self.capacities if capacity.resource_code == resource_code),
            None,
        )

    def supports(self, required: frozenset[str]) -> bool:
        return required.issubset(self.capabilities)

    def is_fresh(self, now: datetime, maximum_age: timedelta) -> bool:
        now = require_utc(now, "now")
        if maximum_age.total_seconds() <= 0:
            raise DomainValidationError("maximum_age must be positive")
        age = now - self.observed_at
        return timedelta(0) <= age <= maximum_age


@dataclass(frozen=True, slots=True)
class Assignment:
    assignment_id: str
    incident_id: str
    ambulance_id: str
    state: AssignmentState
    version: int = 0
    resume_state: AssignmentState | None = None
    released_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("assignment_id", "incident_id", "ambulance_id"):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        if self.version < 0:
            raise DomainValidationError("assignment version must be non-negative")
        if self.released_at is not None:
            object.__setattr__(self, "released_at", require_utc(self.released_at, "released_at"))
        if self.state in TERMINAL_ASSIGNMENT_STATES and self.released_at is None:
            raise DomainValidationError("terminal assignments require released_at")
        if self.state not in TERMINAL_ASSIGNMENT_STATES and self.released_at is not None:
            raise DomainValidationError("active assignments cannot have released_at")
        if self.state is AssignmentState.MANUAL_HOLD and self.resume_state is None:
            raise DomainValidationError("manual hold requires resume_state")
        if self.state is not AssignmentState.MANUAL_HOLD and self.resume_state is not None:
            raise DomainValidationError("resume_state is only valid during manual hold")


def replace_capacity(hospital: HospitalSnapshot, updated: HospitalCapacity) -> HospitalSnapshot:
    if hospital.capacity_for(updated.resource_code) is None:
        raise InvariantViolation("capacity does not belong to hospital snapshot")
    capacities = tuple(
        updated if item.resource_code == updated.resource_code else item
        for item in hospital.capacities
    )
    return replace(hospital, capacities=capacities, version=hospital.version + 1)
