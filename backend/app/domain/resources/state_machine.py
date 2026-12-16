"""Pure assignment transition command handler."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ..common import (
    AuthorizationRequired,
    IllegalTransition,
    InvariantViolation,
    TransitionRecord,
    check_expected_version,
    require_nonempty,
    require_utc,
)
from .models import (
    TERMINAL_ASSIGNMENT_STATES,
    AmbulanceSnapshot,
    AmbulanceStatus,
    Assignment,
    AssignmentState,
)

_NEXT: dict[AssignmentState, frozenset[AssignmentState]] = {
    AssignmentState.RESERVED: frozenset({AssignmentState.AWAITING_CREW_ACK}),
    AssignmentState.AWAITING_CREW_ACK: frozenset({AssignmentState.EN_ROUTE_TO_SCENE}),
    AssignmentState.EN_ROUTE_TO_SCENE: frozenset({AssignmentState.AT_SCENE}),
    AssignmentState.AT_SCENE: frozenset({AssignmentState.READY_FOR_TRANSPORT}),
    AssignmentState.READY_FOR_TRANSPORT: frozenset({AssignmentState.TRANSPORTING}),
    AssignmentState.TRANSPORTING: frozenset({AssignmentState.ARRIVED_HOSPITAL}),
    AssignmentState.ARRIVED_HOSPITAL: frozenset({AssignmentState.RELEASED}),
    AssignmentState.MANUAL_HOLD: frozenset(),
    AssignmentState.RELEASED: frozenset(),
    AssignmentState.CANCELLED: frozenset(),
}


@dataclass(frozen=True, slots=True)
class AssignmentTransitionCommand:
    target: AssignmentState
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


def assignment_targets(assignment: Assignment) -> frozenset[AssignmentState]:
    if assignment.state in TERMINAL_ASSIGNMENT_STATES:
        return frozenset()
    if assignment.state is AssignmentState.MANUAL_HOLD:
        assert assignment.resume_state is not None
        return frozenset(
            {assignment.resume_state, AssignmentState.RELEASED, AssignmentState.CANCELLED}
        )
    return _NEXT[assignment.state] | frozenset(
        {AssignmentState.MANUAL_HOLD, AssignmentState.CANCELLED}
    )


def transition_assignment(
    assignment: Assignment, command: AssignmentTransitionCommand
) -> tuple[Assignment, TransitionRecord]:
    check_expected_version(assignment.version, command.expected_version)
    if command.target not in assignment_targets(assignment):
        raise IllegalTransition(f"{assignment.state.value} -> {command.target.value} is not legal")
    if not command.guard_satisfied:
        raise IllegalTransition("assignment transition guard was not satisfied")
    if (
        command.target
        in {
            AssignmentState.EN_ROUTE_TO_SCENE,
            AssignmentState.TRANSPORTING,
            AssignmentState.RELEASED,
            AssignmentState.CANCELLED,
        }
        or assignment.state is AssignmentState.MANUAL_HOLD
    ) and not command.human_authorized:
        raise AuthorizationRequired("assignment transition requires a human gate")
    if command.target in {AssignmentState.RELEASED, AssignmentState.CANCELLED}:
        if not command.compensation_verified:
            raise IllegalTransition("assignment release requires verified compensation")
        released_at = command.occurred_at
    else:
        released_at = None

    resume_state = assignment.state if command.target is AssignmentState.MANUAL_HOLD else None
    next_version = assignment.version + 1
    updated = replace(
        assignment,
        state=command.target,
        version=next_version,
        resume_state=resume_state,
        released_at=released_at,
    )
    record = TransitionRecord(
        aggregate_id=assignment.assignment_id,
        from_state=assignment.state.value,
        to_state=command.target.value,
        actor_id=command.actor_id,
        reason_code=command.reason_code,
        occurred_at=command.occurred_at,
        resulting_version=next_version,
    )
    return updated, record


@dataclass(frozen=True, slots=True)
class ReserveAmbulanceCommand:
    assignment_id: str
    incident_id: str
    expected_ambulance_version: int
    human_authorized: bool
    hard_constraints_revalidated: bool = False

    def __post_init__(self) -> None:
        require_nonempty(self.assignment_id, "assignment_id")
        require_nonempty(self.incident_id, "incident_id")


def reserve_ambulance(
    ambulance: AmbulanceSnapshot,
    command: ReserveAmbulanceCommand,
    *,
    active_assignments: tuple[Assignment, ...] = (),
) -> tuple[AmbulanceSnapshot, Assignment]:
    """Shape of the atomic assignment operation; persistence supplies the lock."""

    check_expected_version(ambulance.version, command.expected_ambulance_version)
    if not command.human_authorized:
        raise AuthorizationRequired("dispatcher approval is required to reserve an ambulance")
    if not command.hard_constraints_revalidated:
        raise InvariantViolation("hard constraints were not revalidated at assignment time")
    if ambulance.status is not AmbulanceStatus.AVAILABLE:
        raise InvariantViolation("ambulance is not available")
    for active in active_assignments:
        if active.state not in TERMINAL_ASSIGNMENT_STATES and (
            active.ambulance_id == ambulance.ambulance_id
            or active.incident_id == command.incident_id
        ):
            raise InvariantViolation("active ambulance or incident assignment already exists")
    updated_ambulance = replace(
        ambulance,
        status=AmbulanceStatus.RESERVED,
        version=ambulance.version + 1,
    )
    assignment = Assignment(
        assignment_id=command.assignment_id,
        incident_id=command.incident_id,
        ambulance_id=ambulance.ambulance_id,
        state=AssignmentState.RESERVED,
    )
    return updated_ambulance, assignment


def release_ambulance(
    ambulance: AmbulanceSnapshot,
    assignment: Assignment,
    *,
    expected_ambulance_version: int,
) -> AmbulanceSnapshot:
    check_expected_version(ambulance.version, expected_ambulance_version)
    if assignment.ambulance_id != ambulance.ambulance_id:
        raise InvariantViolation("assignment belongs to another ambulance")
    if assignment.state not in TERMINAL_ASSIGNMENT_STATES:
        raise InvariantViolation("assignment compensation is not terminal")
    if ambulance.status not in {AmbulanceStatus.RESERVED, AmbulanceStatus.IN_MISSION}:
        raise InvariantViolation("ambulance is not consumed by an assignment")
    return replace(
        ambulance,
        status=AmbulanceStatus.AVAILABLE,
        version=ambulance.version + 1,
    )
