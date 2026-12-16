"""Hospital proposal/hold/acceptance aggregate."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ..common import DomainValidationError, require_nonempty, require_utc


class ReservationState(StrEnum):
    PROPOSED = "PROPOSED"
    HELD = "HELD"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    WITHDRAWN = "WITHDRAWN"
    RELEASED = "RELEASED"


TERMINAL_RESERVATION_STATES = frozenset(
    {
        ReservationState.REJECTED,
        ReservationState.EXPIRED,
        ReservationState.WITHDRAWN,
        ReservationState.RELEASED,
    }
)


@dataclass(frozen=True, slots=True)
class HospitalReservation:
    reservation_id: str
    incident_id: str
    hospital_id: str
    resource_code: str
    units: int
    state: ReservationState
    expires_at: datetime
    version: int = 0
    renewal_count: int = 0
    reason_code: str | None = None
    accepted_at: datetime | None = None
    released_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("reservation_id", "incident_id", "hospital_id", "resource_code"):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        if self.units <= 0:
            raise DomainValidationError("reservation units must be positive")
        if self.version < 0 or self.renewal_count < 0:
            raise DomainValidationError("reservation version/count must be non-negative")
        object.__setattr__(self, "expires_at", require_utc(self.expires_at, "expires_at"))
        if self.accepted_at is not None:
            object.__setattr__(self, "accepted_at", require_utc(self.accepted_at, "accepted_at"))
        if self.released_at is not None:
            object.__setattr__(self, "released_at", require_utc(self.released_at, "released_at"))
        if self.state is ReservationState.ACCEPTED and self.accepted_at is None:
            raise DomainValidationError("accepted reservation requires accepted_at")
        if (
            self.state
            in {
                ReservationState.PROPOSED,
                ReservationState.HELD,
                ReservationState.REJECTED,
                ReservationState.EXPIRED,
            }
            and self.accepted_at is not None
        ):
            raise DomainValidationError("this reservation state cannot have accepted_at")
        if self.state in TERMINAL_RESERVATION_STATES and self.released_at is None:
            raise DomainValidationError("terminal reservation requires released_at")
        if self.state not in TERMINAL_RESERVATION_STATES and self.released_at is not None:
            raise DomainValidationError("active reservation cannot have released_at")

    @property
    def consumes_hold(self) -> bool:
        return self.state is ReservationState.HELD

    @property
    def consumes_reserved_capacity(self) -> bool:
        return self.state is ReservationState.ACCEPTED

    def is_expired_at(self, now: datetime) -> bool:
        return require_utc(now, "now") >= self.expires_at
