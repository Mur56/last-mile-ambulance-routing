"""Atomic-in-shape reservation and capacity transition logic.

Persistence adapters must lock and commit both returned aggregates together.
This pure function makes the counter deltas and legal state graph testable.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from ..common import (
    AuthorizationRequired,
    DomainValidationError,
    IllegalTransition,
    InvariantViolation,
    TransitionRecord,
    check_expected_version,
    require_nonempty,
    require_utc,
)
from ..resources import HospitalCapacity
from .models import TERMINAL_RESERVATION_STATES, HospitalReservation, ReservationState


class ReservationAction(StrEnum):
    HOLD = "HOLD"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    EXPIRE = "EXPIRE"
    WITHDRAW = "WITHDRAW"
    RELEASE = "RELEASE"
    RENEW = "RENEW"


class ReservationActorRole(StrEnum):
    HOSPITAL_COORDINATOR = "HOSPITAL_COORDINATOR"
    DISPATCHER = "DISPATCHER"
    SYSTEM_POLICY = "SYSTEM_POLICY"


@dataclass(frozen=True, slots=True)
class ReservationCommand:
    action: ReservationAction
    expected_version: int
    expected_capacity_version: int
    actor_id: str
    actor_role: ReservationActorRole
    occurred_at: datetime
    reason_code: str | None = None
    new_expires_at: datetime | None = None

    def __post_init__(self) -> None:
        require_nonempty(self.actor_id, "actor_id")
        object.__setattr__(self, "occurred_at", require_utc(self.occurred_at, "occurred_at"))
        if self.new_expires_at is not None:
            object.__setattr__(
                self, "new_expires_at", require_utc(self.new_expires_at, "new_expires_at")
            )
        if self.reason_code is not None:
            object.__setattr__(
                self,
                "reason_code",
                require_nonempty(self.reason_code, "reason_code"),
            )


_TARGET: dict[tuple[ReservationState, ReservationAction], ReservationState] = {
    (ReservationState.PROPOSED, ReservationAction.HOLD): ReservationState.HELD,
    (ReservationState.PROPOSED, ReservationAction.REJECT): ReservationState.REJECTED,
    (ReservationState.PROPOSED, ReservationAction.EXPIRE): ReservationState.EXPIRED,
    (ReservationState.PROPOSED, ReservationAction.WITHDRAW): ReservationState.WITHDRAWN,
    (ReservationState.HELD, ReservationAction.ACCEPT): ReservationState.ACCEPTED,
    (ReservationState.HELD, ReservationAction.REJECT): ReservationState.REJECTED,
    (ReservationState.HELD, ReservationAction.EXPIRE): ReservationState.EXPIRED,
    (ReservationState.HELD, ReservationAction.WITHDRAW): ReservationState.WITHDRAWN,
    (ReservationState.HELD, ReservationAction.RENEW): ReservationState.HELD,
    (ReservationState.ACCEPTED, ReservationAction.RELEASE): ReservationState.RELEASED,
    (ReservationState.ACCEPTED, ReservationAction.WITHDRAW): ReservationState.WITHDRAWN,
}

_ROLE_POLICY: dict[ReservationAction, frozenset[ReservationActorRole]] = {
    ReservationAction.HOLD: frozenset({ReservationActorRole.HOSPITAL_COORDINATOR}),
    ReservationAction.ACCEPT: frozenset({ReservationActorRole.HOSPITAL_COORDINATOR}),
    ReservationAction.REJECT: frozenset({ReservationActorRole.HOSPITAL_COORDINATOR}),
    ReservationAction.EXPIRE: frozenset({ReservationActorRole.SYSTEM_POLICY}),
    ReservationAction.WITHDRAW: frozenset(
        {ReservationActorRole.HOSPITAL_COORDINATOR, ReservationActorRole.SYSTEM_POLICY}
    ),
    ReservationAction.RELEASE: frozenset(
        {ReservationActorRole.DISPATCHER, ReservationActorRole.SYSTEM_POLICY}
    ),
    ReservationAction.RENEW: frozenset({ReservationActorRole.HOSPITAL_COORDINATOR}),
}


def create_proposal(
    *,
    reservation_id: str,
    incident_id: str,
    hospital_id: str,
    resource_code: str,
    units: int,
    expires_at: datetime,
    now: datetime,
) -> HospitalReservation:
    expires_at = require_utc(expires_at, "expires_at")
    now = require_utc(now, "now")
    if expires_at <= now:
        raise DomainValidationError("proposal expiry must be in the future")
    return HospitalReservation(
        reservation_id=reservation_id,
        incident_id=incident_id,
        hospital_id=hospital_id,
        resource_code=resource_code,
        units=units,
        state=ReservationState.PROPOSED,
        expires_at=expires_at,
    )


def _ensure_single_accepted(
    reservation: HospitalReservation,
    others: tuple[HospitalReservation, ...],
) -> None:
    for other in others:
        if (
            other.reservation_id != reservation.reservation_id
            and other.incident_id == reservation.incident_id
            and other.state is ReservationState.ACCEPTED
        ):
            raise InvariantViolation("incident already has an accepted destination")


def transition_reservation(
    reservation: HospitalReservation,
    capacity: HospitalCapacity,
    command: ReservationCommand,
    *,
    other_incident_reservations: tuple[HospitalReservation, ...] = (),
    maximum_renewals: int = 1,
) -> tuple[HospitalReservation, HospitalCapacity, TransitionRecord]:
    """Return reservation/capacity changes that must be committed atomically."""

    check_expected_version(reservation.version, command.expected_version)
    check_expected_version(capacity.version, command.expected_capacity_version)
    if reservation.resource_code != capacity.resource_code:
        raise InvariantViolation("reservation and capacity resource codes differ")
    if reservation.state in TERMINAL_RESERVATION_STATES:
        raise IllegalTransition("terminal reservations are immutable")
    target = _TARGET.get((reservation.state, command.action))
    if target is None:
        raise IllegalTransition(f"{reservation.state.value} cannot apply {command.action.value}")
    if command.actor_role not in _ROLE_POLICY[command.action]:
        raise AuthorizationRequired(
            f"{command.actor_role.value} cannot perform {command.action.value}"
        )
    if command.action in {ReservationAction.REJECT, ReservationAction.WITHDRAW}:
        if command.reason_code is None:
            raise DomainValidationError("rejection/withdrawal requires a reason code")

    now = command.occurred_at
    if command.action in {ReservationAction.ACCEPT, ReservationAction.RENEW}:
        if reservation.is_expired_at(now):
            raise IllegalTransition("an expired hold cannot be accepted or renewed")
    if command.action is ReservationAction.EXPIRE and not reservation.is_expired_at(now):
        raise IllegalTransition("reservation TTL has not elapsed")

    updated_capacity = capacity
    if command.action is ReservationAction.HOLD:
        if command.new_expires_at is None or command.new_expires_at <= now:
            raise DomainValidationError("hold requires a future expiry")
        updated_capacity = capacity.with_hold(reservation.units)
    elif command.action is ReservationAction.ACCEPT:
        _ensure_single_accepted(reservation, other_incident_reservations)
        updated_capacity = capacity.accept_hold(reservation.units)
    elif reservation.state is ReservationState.HELD and command.action in {
        ReservationAction.REJECT,
        ReservationAction.EXPIRE,
        ReservationAction.WITHDRAW,
    }:
        updated_capacity = capacity.release_hold(reservation.units)
    elif reservation.state is ReservationState.ACCEPTED and command.action in {
        ReservationAction.RELEASE,
        ReservationAction.WITHDRAW,
    }:
        updated_capacity = capacity.release_reservation(reservation.units)

    renewal_count = reservation.renewal_count
    expires_at = reservation.expires_at
    if command.action is ReservationAction.RENEW:
        if maximum_renewals < 0 or renewal_count >= maximum_renewals:
            raise InvariantViolation("reservation renewal limit reached")
        if command.new_expires_at is None or command.new_expires_at <= expires_at:
            raise DomainValidationError("renewal must extend the hold expiry")
        renewal_count += 1
        expires_at = command.new_expires_at
    elif command.action is ReservationAction.HOLD:
        assert command.new_expires_at is not None
        expires_at = command.new_expires_at

    accepted_at = reservation.accepted_at
    if target is ReservationState.ACCEPTED and accepted_at is None:
        accepted_at = now
    released_at = now if target in TERMINAL_RESERVATION_STATES else None
    next_version = reservation.version + 1
    updated_reservation = replace(
        reservation,
        state=target,
        expires_at=expires_at,
        version=next_version,
        renewal_count=renewal_count,
        reason_code=command.reason_code,
        accepted_at=accepted_at,
        released_at=released_at,
    )
    record = TransitionRecord(
        aggregate_id=reservation.reservation_id,
        from_state=reservation.state.value,
        to_state=target.value,
        actor_id=command.actor_id,
        reason_code=command.reason_code or command.action.value,
        occurred_at=now,
        resulting_version=next_version,
    )
    return updated_reservation, updated_capacity, record
