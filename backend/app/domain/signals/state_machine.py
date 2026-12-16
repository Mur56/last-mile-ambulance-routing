"""Safety-checked SUMO priority transitions; contains no TraCI actuator."""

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
    PriorityDenialCode,
    PriorityEligibility,
    PriorityEligibilityDecision,
    PriorityRequest,
    PriorityState,
    SignalControllerSnapshot,
    SignalPriorityPolicy,
)


def evaluate_priority_eligibility(
    request: PriorityRequest,
    eligibility: PriorityEligibility,
    policy: SignalPriorityPolicy,
) -> PriorityEligibilityDecision:
    codes: list[PriorityDenialCode] = []
    if not policy.simulation_only or not eligibility.simulation_mode:
        codes.append(PriorityDenialCode.NOT_SIMULATION)
    if eligibility.kill_switch_active:
        codes.append(PriorityDenialCode.KILL_SWITCH_ACTIVE)
    if not eligibility.crew_acknowledged_assignment:
        codes.append(PriorityDenialCode.ASSIGNMENT_NOT_ACKNOWLEDGED)
    if not eligibility.incident_phase_eligible:
        codes.append(PriorityDenialCode.INCIDENT_PHASE_INELIGIBLE)
    if not eligibility.telemetry_fresh:
        codes.append(PriorityDenialCode.STALE_TELEMETRY)
    if eligibility.observed_route_version != request.route_version:
        codes.append(PriorityDenialCode.STALE_ROUTE_VERSION)
    if policy.policy_version != request.policy_version:
        codes.append(PriorityDenialCode.POLICY_VERSION_MISMATCH)
    if not eligibility.movement_map_valid:
        codes.append(PriorityDenialCode.MOVEMENT_MAP_INVALID)
    if eligibility.conflicting_green:
        codes.append(PriorityDenialCode.CONFLICT)
    if not eligibility.clearance_policy_valid:
        codes.append(PriorityDenialCode.CLEARANCE_POLICY_INVALID)
    if eligibility.predicted_opposing_red_s > policy.max_opposing_red_s:
        codes.append(PriorityDenialCode.MAX_RED_EXCEEDED)
    if eligibility.predicted_civilian_delay_s > policy.civilian_delay_budget_s:
        codes.append(PriorityDenialCode.CIVILIAN_DELAY_BUDGET_EXCEEDED)
    if eligibility.requested_green_extension_s > policy.max_green_extension_s:
        codes.append(PriorityDenialCode.GREEN_EXTENSION_EXCEEDED)
    if eligibility.requested_override_s > policy.max_override_s:
        codes.append(PriorityDenialCode.OVERRIDE_LIMIT_EXCEEDED)
    return PriorityEligibilityDecision(
        request_id=request.request_id,
        request_version=request.version,
        policy_version=policy.policy_version,
        route_version=eligibility.observed_route_version,
        allowed=not codes,
        denial_codes=tuple(codes),
    )


_ALLOWED: dict[PriorityState, frozenset[PriorityState]] = {
    PriorityState.NORMAL: frozenset({PriorityState.REQUESTED}),
    PriorityState.REQUESTED: frozenset({PriorityState.DENIED, PriorityState.CLEARANCE}),
    PriorityState.DENIED: frozenset({PriorityState.NORMAL}),
    PriorityState.CLEARANCE: frozenset({PriorityState.PRIORITY_GREEN, PriorityState.RECOVERY}),
    PriorityState.PRIORITY_GREEN: frozenset(
        {PriorityState.CLEARANCE_TO_RESTORE, PriorityState.RECOVERY}
    ),
    PriorityState.CLEARANCE_TO_RESTORE: frozenset({PriorityState.RECOVERY}),
    PriorityState.RECOVERY: frozenset({PriorityState.NORMAL}),
}


@dataclass(frozen=True, slots=True)
class PriorityTransitionCommand:
    target: PriorityState
    expected_version: int
    actor_id: str
    reason_code: str
    occurred_at: datetime
    preapproved_experiment_policy: bool = False
    clearance_complete: bool = False
    restore_transition_complete: bool = False
    termination_condition_met: bool = False
    restoration_verified: bool = False
    denial_codes: tuple[PriorityDenialCode, ...] = ()
    original_snapshot: SignalControllerSnapshot | None = None

    def __post_init__(self) -> None:
        require_nonempty(self.actor_id, "actor_id")
        require_nonempty(self.reason_code, "reason_code")
        object.__setattr__(self, "occurred_at", require_utc(self.occurred_at, "occurred_at"))


def transition_priority(
    request: PriorityRequest,
    command: PriorityTransitionCommand,
    *,
    eligibility_decision: PriorityEligibilityDecision | None = None,
) -> tuple[PriorityRequest, TransitionRecord]:
    check_expected_version(request.version, command.expected_version)
    if command.target not in _ALLOWED[request.state]:
        raise IllegalTransition(f"{request.state.value} -> {command.target.value} is not legal")

    snapshot = request.original_snapshot
    denial_codes: tuple[PriorityDenialCode, ...] = ()
    override_started_at = request.override_started_at
    restored_at = request.restored_at

    if request.state is PriorityState.NORMAL and command.target is PriorityState.REQUESTED:
        restored_at = None
    elif request.state is PriorityState.REQUESTED and command.target is PriorityState.CLEARANCE:
        if not command.preapproved_experiment_policy:
            raise AuthorizationRequired("signal priority requires pre-approved experiment policy")
        if eligibility_decision is None or not eligibility_decision.allowed:
            raise InvariantViolation("priority eligibility did not pass")
        if (
            eligibility_decision.request_id != request.request_id
            or eligibility_decision.request_version != request.version
            or eligibility_decision.policy_version != request.policy_version
            or eligibility_decision.route_version != request.route_version
        ):
            raise InvariantViolation("priority eligibility decision is stale or misbound")
        if command.original_snapshot is None:
            raise InvariantViolation(
                "original controller state must be snapshotted before clearance"
            )
        snapshot = command.original_snapshot
        override_started_at = command.occurred_at
    elif request.state is PriorityState.REQUESTED and command.target is PriorityState.DENIED:
        denial_codes = command.denial_codes or (
            eligibility_decision.denial_codes if eligibility_decision is not None else ()
        )
        if not denial_codes:
            raise InvariantViolation("denial requires at least one stable reason code")
    elif (
        request.state is PriorityState.CLEARANCE and command.target is PriorityState.PRIORITY_GREEN
    ):
        if not command.clearance_complete:
            raise InvariantViolation("yellow/all-red clearance must complete before priority green")
    elif (
        request.state is PriorityState.PRIORITY_GREEN
        and command.target is PriorityState.CLEARANCE_TO_RESTORE
        and not command.termination_condition_met
    ):
        raise InvariantViolation("vehicle-clear, TTL, or budget termination condition is required")
    elif (
        request.state is PriorityState.CLEARANCE_TO_RESTORE
        and command.target is PriorityState.RECOVERY
        and not command.restore_transition_complete
    ):
        raise InvariantViolation("safe clearance-to-restore transition is incomplete")
    elif request.state is PriorityState.RECOVERY and command.target is PriorityState.NORMAL:
        if not command.restoration_verified:
            raise InvariantViolation("original/recovery program restoration must be verified")
        snapshot = None
        restored_at = command.occurred_at
        override_started_at = None
    elif request.state is PriorityState.DENIED and command.target is PriorityState.NORMAL:
        restored_at = command.occurred_at

    next_version = request.version + 1
    updated = replace(
        request,
        state=command.target,
        version=next_version,
        original_snapshot=snapshot,
        denial_codes=denial_codes,
        override_started_at=override_started_at,
        restored_at=restored_at,
    )
    record = TransitionRecord(
        aggregate_id=request.request_id,
        from_state=request.state.value,
        to_state=command.target.value,
        actor_id=command.actor_id,
        reason_code=command.reason_code,
        occurred_at=command.occurred_at,
        resulting_version=next_version,
    )
    return updated, record
