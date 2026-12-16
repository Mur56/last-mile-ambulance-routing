"""Pure coordinator service suitable for an API/application-service wrapper."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ..agents.types import DecisionOwner, ProposedAction
from ..domain.common import IllegalTransition, VersionConflict
from ..operational_metrics import (
    HUMAN_GATE_BYPASS,
    SAFETY_INVARIANT_FAILURES,
    observe_safety_policy,
)
from .gates import (
    GateState,
    HumanGateDecision,
    HumanGateKind,
    HumanGateRequest,
    decide_human_gate,
    open_human_gate,
)
from .models import (
    CANCELLATION_ORDER,
    CancellationStep,
    CommandIntent,
    CoordinationResult,
    SafetyVerdict,
    WorkflowState,
    WorkflowStatus,
)

_OWNER_GATE: dict[DecisionOwner, HumanGateKind] = {
    DecisionOwner.INTAKE: HumanGateKind.INTAKE_CONFIRMATION,
    DecisionOwner.ALLOCATION: HumanGateKind.DISPATCH_APPROVAL,
    DecisionOwner.HOSPITAL: HumanGateKind.DESTINATION_DECISION,
    DecisionOwner.MOBILITY: HumanGateKind.TRANSPORT_AUTHORIZATION,
    DecisionOwner.TRAFFIC: HumanGateKind.SIGNAL_PRIORITY_POLICY,
}

_OWNER_ACTIONS: dict[DecisionOwner, frozenset[str]] = {
    DecisionOwner.INTAKE: frozenset(
        {
            "intake_assessment_proposed",
            "clarification_required",
            "manual_intervention_required",
        }
    ),
    DecisionOwner.ALLOCATION: frozenset({"allocation_plan_proposed", "no_feasible_resource"}),
    DecisionOwner.HOSPITAL: frozenset(
        {
            "reservation_waiting",
            "try_next_destination_proposed",
            "manual_intervention_required",
            "reservation_expiry_proposed",
            "reservation_hold_proposed",
            "reservation_rejection_proposed",
            "reservation_withdrawal_proposed",
            "reservation_acceptance_proposed",
            "reservation_renewal_proposed",
            "readiness_coordination_proposed",
        }
    ),
    DecisionOwner.MOBILITY: frozenset(
        {
            "manual_intervention_required",
            "route_unavailable",
            "route_replan_proposed",
            "route_plan_proposed",
        }
    ),
    DecisionOwner.TRAFFIC: frozenset(
        {
            "priority_request_proposed",
            "priority_request_suppressed",
            "priority_clearance_proposed",
            "priority_denial_proposed",
            "priority_recovery_proposed",
            "priority_wait",
        }
    ),
}

_MANDATORY_HUMAN_ACTIONS = frozenset(
    {
        "intake_assessment_proposed",
        "clarification_required",
        "manual_intervention_required",
        "allocation_plan_proposed",
        "no_feasible_resource",
        "try_next_destination_proposed",
        "reservation_hold_proposed",
        "reservation_rejection_proposed",
        "reservation_withdrawal_proposed",
        "reservation_acceptance_proposed",
        "reservation_renewal_proposed",
        "route_unavailable",
        "route_replan_proposed",
        "route_plan_proposed",
        "priority_clearance_proposed",
    }
)

_NO_COMMAND_ACTIONS = frozenset(
    {
        "reservation_waiting",
        "readiness_coordination_proposed",
        "priority_request_suppressed",
        "priority_wait",
    }
)


class WorkflowCoordinator:
    """Schedules decisions but is deliberately not a sixth decision agent."""

    def consider(
        self,
        state: WorkflowState,
        proposed: ProposedAction[object],
        safety: SafetyVerdict,
        *,
        now: datetime,
        gate_kind: HumanGateKind | None = None,
    ) -> CoordinationResult:
        self._check_proposal_version(state, proposed)
        if state.status is not WorkflowStatus.ACTIVE:
            raise IllegalTransition("workflow must be ACTIVE before considering a proposal")
        if not safety.allowed:
            for reason_code in safety.reason_codes or ("safety_policy_blocked",):
                observe_safety_policy(reason_code=reason_code, outcome="blocked")
            manual = replace(
                state,
                status=WorkflowStatus.MANUAL_REVIEW,
                pending_gate_id=None,
                last_proposal_key=proposed.idempotency_key,
                failure_codes=safety.reason_codes,
            )
            return CoordinationResult(manual, reason_codes=safety.reason_codes)
        if proposed.action in _MANDATORY_HUMAN_ACTIONS and not proposed.requires_human_gate:
            HUMAN_GATE_BYPASS.inc()
            raise IllegalTransition("proposal attempted to bypass a mandatory human gate")
        if proposed.requires_human_gate:
            interrupt = open_human_gate(
                proposed,
                gate_kind or self.gate_kind_for(proposed),
                requested_at=now,
            )
            waiting = replace(
                state,
                status=WorkflowStatus.WAITING_HUMAN,
                pending_gate_id=interrupt.gate_id,
                last_proposal_key=proposed.idempotency_key,
                failure_codes=(),
            )
            return CoordinationResult(waiting, interrupt=interrupt)
        if proposed.action in _NO_COMMAND_ACTIONS:
            waiting = replace(
                state,
                last_proposal_key=proposed.idempotency_key,
                failure_codes=(),
            )
            return CoordinationResult(waiting, reason_codes=proposed.reason_codes)
        command = self._command_for(proposed)
        ready = replace(
            state,
            status=WorkflowStatus.READY_TO_COMMIT,
            pending_gate_id=None,
            last_proposal_key=proposed.idempotency_key,
            last_command_key=command.idempotency_key,
            failure_codes=(),
        )
        return CoordinationResult(ready, command=command)

    def resume_after_gate(
        self,
        state: WorkflowState,
        proposed: ProposedAction[object],
        request: HumanGateRequest,
        decision: HumanGateDecision,
        safety_recheck: SafetyVerdict,
        *,
        current_incident_version: int,
    ) -> CoordinationResult:
        if state.status is not WorkflowStatus.WAITING_HUMAN:
            SAFETY_INVARIANT_FAILURES.inc()
            raise IllegalTransition("workflow is not waiting for human input")
        self._check_proposal_version(state, proposed)
        if state.pending_gate_id != request.gate_id:
            SAFETY_INVARIANT_FAILURES.inc()
            raise IllegalTransition("gate does not match the workflow interrupt")
        if request.proposal_idempotency_key != proposed.idempotency_key:
            SAFETY_INVARIANT_FAILURES.inc()
            raise IllegalTransition("gate does not match the proposed action")
        if state.incident_version != current_incident_version:
            raise VersionConflict("authoritative incident version changed during interrupt")
        decided = decide_human_gate(
            request,
            decision,
            current_incident_version=current_incident_version,
        )
        if decided.state is GateState.REJECTED:
            manual = replace(
                state,
                status=WorkflowStatus.MANUAL_REVIEW,
                pending_gate_id=None,
                failure_codes=("HUMAN_REJECTED",),
            )
            return CoordinationResult(manual, reason_codes=("HUMAN_REJECTED",))
        if not safety_recheck.allowed:
            for reason_code in safety_recheck.reason_codes or ("safety_recheck_blocked",):
                observe_safety_policy(reason_code=reason_code, outcome="blocked")
            manual = replace(
                state,
                status=WorkflowStatus.MANUAL_REVIEW,
                pending_gate_id=None,
                failure_codes=safety_recheck.reason_codes,
            )
            return CoordinationResult(manual, reason_codes=safety_recheck.reason_codes)
        command = self._command_for(proposed, human_gate_id=decided.gate_id)
        ready = replace(
            state,
            status=WorkflowStatus.READY_TO_COMMIT,
            pending_gate_id=None,
            last_command_key=command.idempotency_key,
            failure_codes=(),
        )
        return CoordinationResult(ready, command=command)

    def record_committed(
        self, state: WorkflowState, *, command_key: str, resulting_incident_version: int
    ) -> WorkflowState:
        if state.status is not WorkflowStatus.READY_TO_COMMIT:
            SAFETY_INVARIANT_FAILURES.inc()
            raise IllegalTransition("workflow has no command ready to commit")
        if state.last_command_key != command_key:
            SAFETY_INVARIANT_FAILURES.inc()
            raise IllegalTransition("committed command does not match coordinator state")
        if resulting_incident_version <= state.incident_version:
            SAFETY_INVARIANT_FAILURES.inc()
            raise VersionConflict("committed aggregate version did not advance")
        return replace(
            state,
            incident_version=resulting_incident_version,
            status=WorkflowStatus.ACTIVE,
            failure_codes=(),
        )

    def record_step_failure(self, state: WorkflowState, *reason_codes: str) -> WorkflowState:
        codes = tuple(code for code in reason_codes if code.strip()) or ("WORKFLOW_STEP_FAILED",)
        return replace(
            state,
            status=WorkflowStatus.MANUAL_REVIEW,
            pending_gate_id=None,
            failure_codes=codes,
        )

    def resume_manual_review(
        self, state: WorkflowState, approved_gate: HumanGateRequest
    ) -> WorkflowState:
        if state.status is not WorkflowStatus.MANUAL_REVIEW:
            raise IllegalTransition("workflow is not in manual review")
        if approved_gate.kind is not HumanGateKind.MANUAL_RESOLUTION:
            raise IllegalTransition("manual review requires a manual-resolution gate")
        if approved_gate.state is not GateState.APPROVED:
            raise IllegalTransition("manual-resolution gate has not been approved")
        if approved_gate.proposed_action != "resume_manual_review":
            raise IllegalTransition("gate did not authorize manual-review resume")
        if approved_gate.incident_id != state.incident_id:
            raise IllegalTransition("manual-resolution gate belongs to another incident")
        if approved_gate.expected_incident_version != state.incident_version:
            raise VersionConflict("manual-resolution gate is stale")
        return replace(state, status=WorkflowStatus.ACTIVE, failure_codes=())

    def start_cancellation(
        self, state: WorkflowState, approved_gate: HumanGateRequest
    ) -> WorkflowState:
        if approved_gate.kind is not HumanGateKind.CANCEL_OR_CLOSE:
            raise IllegalTransition("cancellation requires the cancellation human gate")
        if approved_gate.state is not GateState.APPROVED:
            raise IllegalTransition("cancellation gate has not been approved")
        if approved_gate.incident_id != state.incident_id:
            raise IllegalTransition("cancellation gate belongs to another incident")
        if approved_gate.proposed_action != "cancel_incident":
            raise IllegalTransition("gate did not authorize incident cancellation")
        if approved_gate.expected_incident_version != state.incident_version:
            raise VersionConflict("cancellation gate is stale")
        if state.status in {WorkflowStatus.COMPLETED, WorkflowStatus.CANCELLED}:
            raise IllegalTransition("terminal workflow cannot start cancellation")
        return replace(
            state,
            status=WorkflowStatus.COMPENSATING,
            pending_gate_id=None,
            completed_cancellation_steps=(),
            failure_codes=(),
        )

    def record_compensation(
        self,
        state: WorkflowState,
        step: CancellationStep,
        *,
        verified: bool,
    ) -> WorkflowState:
        if state.status is not WorkflowStatus.COMPENSATING:
            raise IllegalTransition("workflow is not compensating")
        expected = CANCELLATION_ORDER[len(state.completed_cancellation_steps)]
        if step is not expected:
            raise IllegalTransition(f"expected compensation {expected.value}")
        if not verified:
            return replace(
                state,
                status=WorkflowStatus.MANUAL_REVIEW,
                failure_codes=(f"COMPENSATION_UNVERIFIED:{step.value}",),
            )
        completed = state.completed_cancellation_steps + (step,)
        status = (
            WorkflowStatus.READY_TO_COMMIT
            if len(completed) == len(CANCELLATION_ORDER)
            else WorkflowStatus.COMPENSATING
        )
        return replace(state, status=status, completed_cancellation_steps=completed)

    def mark_cancellation_committed(
        self, state: WorkflowState, *, resulting_incident_version: int
    ) -> WorkflowState:
        if state.status is not WorkflowStatus.READY_TO_COMMIT:
            raise IllegalTransition("cancellation is not ready for its domain commit")
        if state.completed_cancellation_steps != CANCELLATION_ORDER:
            raise IllegalTransition("not every cancellation compensation is verified")
        if resulting_incident_version <= state.incident_version:
            raise VersionConflict("cancellation domain version did not advance")
        return replace(
            state,
            status=WorkflowStatus.CANCELLED,
            incident_version=resulting_incident_version,
        )

    @staticmethod
    def gate_kind_for(proposed: ProposedAction[object]) -> HumanGateKind:
        if proposed.owner is DecisionOwner.HOSPITAL and "readiness" in proposed.action:
            return HumanGateKind.READINESS_ACKNOWLEDGEMENT
        if proposed.owner is DecisionOwner.MOBILITY and proposed.action == "route_plan_proposed":
            return HumanGateKind.CREW_ROUTE_ACKNOWLEDGEMENT
        return _OWNER_GATE[proposed.owner]

    @staticmethod
    def _check_proposal_version(state: WorkflowState, proposed: ProposedAction[object]) -> None:
        if state.incident_id != proposed.incident_id:
            raise IllegalTransition("proposal belongs to another incident")
        if proposed.action not in _OWNER_ACTIONS[proposed.owner]:
            raise IllegalTransition("proposal action is not owned by this decision agent")
        if state.incident_version != proposed.expected_incident_version:
            raise VersionConflict("proposal used a stale incident version")

    @staticmethod
    def _command_for(
        proposed: ProposedAction[object], *, human_gate_id: str | None = None
    ) -> CommandIntent:
        return CommandIntent(
            command_type=proposed.action,
            incident_id=proposed.incident_id,
            expected_incident_version=proposed.expected_incident_version,
            idempotency_key=proposed.idempotency_key,
            owner=proposed.owner,
            payload=proposed.payload,
            evidence=proposed.evidence,
            human_gate_id=human_gate_id,
        )
