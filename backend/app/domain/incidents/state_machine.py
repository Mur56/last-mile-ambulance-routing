"""The sole pure command handler for incident lifecycle transitions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..common import (
    AuthorizationRequired,
    DomainValidationError,
    IllegalTransition,
    TransitionRecord,
    check_expected_version,
    require_nonempty,
    require_utc,
)
from .models import TERMINAL_INCIDENT_STATES, Incident, IncidentState

_BASE_TRANSITIONS: dict[IncidentState, frozenset[IncidentState]] = {
    IncidentState.DRAFT: frozenset({IncidentState.INPUT_RECEIVED}),
    IncidentState.INPUT_RECEIVED: frozenset(
        {IncidentState.TRANSCRIBING, IncidentState.INTAKE_PROPOSED}
    ),
    IncidentState.TRANSCRIBING: frozenset(
        {IncidentState.INTAKE_PROPOSED, IncidentState.MANUAL_INPUT_REQUIRED}
    ),
    IncidentState.MANUAL_INPUT_REQUIRED: frozenset({IncidentState.INTAKE_CONFIRMED}),
    IncidentState.INTAKE_PROPOSED: frozenset(
        {IncidentState.CLARIFICATION_REQUIRED, IncidentState.INTAKE_CONFIRMED}
    ),
    IncidentState.CLARIFICATION_REQUIRED: frozenset({IncidentState.INTAKE_PROPOSED}),
    IncidentState.INTAKE_CONFIRMED: frozenset({IncidentState.ALLOCATION_PLANNING}),
    IncidentState.ALLOCATION_PLANNING: frozenset(
        {IncidentState.DISPATCH_APPROVAL_REQUIRED, IncidentState.MANUAL_ALLOCATION_REQUIRED}
    ),
    IncidentState.MANUAL_ALLOCATION_REQUIRED: frozenset({IncidentState.AMBULANCE_RESERVED}),
    IncidentState.DISPATCH_APPROVAL_REQUIRED: frozenset({IncidentState.AMBULANCE_RESERVED}),
    IncidentState.AMBULANCE_RESERVED: frozenset(
        {IncidentState.AWAITING_DRIVER_ACK, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.AWAITING_DRIVER_ACK: frozenset(
        {IncidentState.EN_ROUTE_TO_SCENE, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.EN_ROUTE_TO_SCENE: frozenset(
        {IncidentState.AT_SCENE, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.AT_SCENE: frozenset(
        {
            IncidentState.READY_FOR_TRANSPORT,
            IncidentState.DESTINATION_REQUIRED,
            IncidentState.MANUAL_INTERVENTION,
        }
    ),
    IncidentState.DESTINATION_REQUIRED: frozenset(
        {IncidentState.READY_FOR_TRANSPORT, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.READY_FOR_TRANSPORT: frozenset(
        {IncidentState.TRANSPORTING, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.TRANSPORTING: frozenset(
        {IncidentState.ARRIVED_HOSPITAL, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.ARRIVED_HOSPITAL: frozenset(
        {IncidentState.CLOSED, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.MANUAL_INTERVENTION: frozenset(),  # exact resume state is dynamic
    IncidentState.CANCEL_PENDING: frozenset(
        {IncidentState.CANCELLED, IncidentState.MANUAL_INTERVENTION}
    ),
    IncidentState.CANCELLED: frozenset(),
    IncidentState.CLOSED: frozenset(),
}

_HUMAN_GATED_TARGETS = frozenset(
    {
        (IncidentState.MANUAL_INPUT_REQUIRED, IncidentState.INTAKE_CONFIRMED),
        (IncidentState.INTAKE_PROPOSED, IncidentState.INTAKE_CONFIRMED),
        (IncidentState.MANUAL_ALLOCATION_REQUIRED, IncidentState.AMBULANCE_RESERVED),
        (IncidentState.DISPATCH_APPROVAL_REQUIRED, IncidentState.AMBULANCE_RESERVED),
        (IncidentState.AWAITING_DRIVER_ACK, IncidentState.EN_ROUTE_TO_SCENE),
        (IncidentState.READY_FOR_TRANSPORT, IncidentState.TRANSPORTING),
        (IncidentState.ARRIVED_HOSPITAL, IncidentState.CLOSED),
    }
)


@dataclass(frozen=True, slots=True)
class IncidentTransitionCommand:
    target: IncidentState
    expected_version: int
    actor_id: str
    reason_code: str
    occurred_at: datetime
    guard_satisfied: bool = False
    human_authorized: bool = False
    compensation_verified: bool = False

    def __post_init__(self) -> None:
        require_nonempty(self.actor_id, "actor_id")
        require_nonempty(self.reason_code, "reason_code")
        object.__setattr__(self, "occurred_at", require_utc(self.occurred_at, "occurred_at"))
        if self.expected_version < 0:
            raise DomainValidationError("expected_version must be non-negative")


def allowed_targets(incident: Incident) -> frozenset[IncidentState]:
    if incident.is_terminal:
        return frozenset()
    if incident.state is IncidentState.MANUAL_INTERVENTION:
        assert incident.resume_state is not None
        return frozenset({incident.resume_state, IncidentState.CANCEL_PENDING})
    targets = set(_BASE_TRANSITIONS[incident.state])
    if incident.state is not IncidentState.CANCEL_PENDING:
        targets.add(IncidentState.CANCEL_PENDING)
    return frozenset(targets)


def transition_incident(
    incident: Incident, command: IncidentTransitionCommand
) -> tuple[Incident, TransitionRecord]:
    """Validate and apply one versioned transition without side effects."""

    check_expected_version(incident.version, command.expected_version)
    if command.target not in allowed_targets(incident):
        raise IllegalTransition(f"{incident.state.value} -> {command.target.value} is not legal")
    if not command.guard_satisfied:
        raise IllegalTransition("transition guard was not satisfied")
    if (
        incident.state is IncidentState.CANCEL_PENDING
        and command.target is IncidentState.CANCELLED
        and not command.compensation_verified
    ):
        raise IllegalTransition("cancellation compensation has not been verified")

    requires_human = (
        (incident.state, command.target) in _HUMAN_GATED_TARGETS
        or command.target is IncidentState.CANCEL_PENDING
        or incident.state is IncidentState.MANUAL_INTERVENTION
    )
    if requires_human and not command.human_authorized:
        raise AuthorizationRequired(
            f"{incident.state.value} -> {command.target.value} requires a human gate"
        )

    if command.target is IncidentState.MANUAL_INTERVENTION:
        resume_state = (
            incident.resume_state
            if incident.state is IncidentState.CANCEL_PENDING and incident.resume_state is not None
            else incident.state
        )
        if resume_state in TERMINAL_INCIDENT_STATES:
            raise IllegalTransition("a terminal incident cannot enter manual intervention")
    else:
        resume_state = None

    return incident._apply(
        command.target,
        actor_id=command.actor_id,
        reason_code=command.reason_code,
        occurred_at=command.occurred_at,
        resume_state=resume_state,
    )
