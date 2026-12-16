from __future__ import annotations

import unittest

from backend.app.agents.types import DecisionOwner, proposal
from backend.app.domain import AuthorizationRequired, IllegalTransition
from backend.app.workflow import (
    CANCELLATION_ORDER,
    HumanGateDecision,
    HumanGateKind,
    HumanRole,
    SafetyVerdict,
    WorkflowCoordinator,
    WorkflowState,
    WorkflowStatus,
    decide_human_gate,
    open_human_gate,
)
from backend.tests.unit.fixtures import NOW, evidence


class WorkflowCoordinatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.coordinator = WorkflowCoordinator()
        self.state = WorkflowState("incident-1", 3)
        self.proposed = proposal(
            owner=DecisionOwner.INTAKE,
            incident_id="incident-1",
            incident_version=3,
            action="intake_assessment_proposed",
            payload={"revision": 2},
            evidence=(evidence("intake-proposal"),),
            reason_codes=("REVIEW_REQUIRED",),
            requires_human_gate=True,
            config_version="config-v1",
        )

    def test_human_interrupt_is_version_and_role_bound(self) -> None:
        result = self.coordinator.consider(self.state, self.proposed, SafetyVerdict(True), now=NOW)
        self.assertEqual(result.state.status, WorkflowStatus.WAITING_HUMAN)
        self.assertIsNotNone(result.interrupt)
        assert result.interrupt is not None
        with self.assertRaises(AuthorizationRequired):
            self.coordinator.resume_after_gate(
                result.state,
                self.proposed,
                result.interrupt,
                HumanGateDecision(True, "crew-1", HumanRole.CREW, 3, NOW, "APPROVE"),
                SafetyVerdict(True),
                current_incident_version=3,
            )

    def test_approved_gate_rechecks_safety_before_command_intent(self) -> None:
        waiting = self.coordinator.consider(self.state, self.proposed, SafetyVerdict(True), now=NOW)
        assert waiting.interrupt is not None
        decision = HumanGateDecision(
            True, "dispatcher-1", HumanRole.DISPATCHER, 3, NOW, "CONFIRMED"
        )
        blocked = self.coordinator.resume_after_gate(
            waiting.state,
            self.proposed,
            waiting.interrupt,
            decision,
            SafetyVerdict(False, ("RESOURCE_VERSION_CHANGED",)),
            current_incident_version=3,
        )
        self.assertEqual(blocked.state.status, WorkflowStatus.MANUAL_REVIEW)
        self.assertIsNone(blocked.command)

        waiting = self.coordinator.consider(self.state, self.proposed, SafetyVerdict(True), now=NOW)
        assert waiting.interrupt is not None
        ready = self.coordinator.resume_after_gate(
            waiting.state,
            self.proposed,
            waiting.interrupt,
            decision,
            SafetyVerdict(True),
            current_incident_version=3,
        )
        self.assertEqual(ready.state.status, WorkflowStatus.READY_TO_COMMIT)
        self.assertIsNotNone(ready.command)
        assert ready.command is not None
        self.assertEqual(ready.command.human_gate_id, waiting.interrupt.gate_id)
        advanced = self.coordinator.record_committed(
            ready.state,
            command_key=ready.command.idempotency_key,
            resulting_incident_version=4,
        )
        self.assertEqual(advanced.status, WorkflowStatus.ACTIVE)
        self.assertEqual(advanced.incident_version, 4)

    def test_non_human_safe_proposal_becomes_intent_not_side_effect(self) -> None:
        proposed = proposal(
            owner=DecisionOwner.TRAFFIC,
            incident_id="incident-1",
            incident_version=3,
            action="priority_denial_proposed",
            payload={"codes": ("STALE_TELEMETRY",)},
            evidence=(evidence("priority"),),
            reason_codes=("STALE_TELEMETRY",),
            requires_human_gate=False,
            config_version="traffic-v1",
        )
        result = self.coordinator.consider(self.state, proposed, SafetyVerdict(True), now=NOW)
        self.assertIsNotNone(result.command)
        self.assertFalse(hasattr(result.command, "execute"))

    def test_coordinator_rejects_human_gate_bypass(self) -> None:
        bypass = proposal(
            owner=DecisionOwner.ALLOCATION,
            incident_id="incident-1",
            incident_version=3,
            action="allocation_plan_proposed",
            payload={"ranked_pairs": ()},
            evidence=(evidence("allocation"),),
            reason_codes=("FORGED_NO_GATE",),
            requires_human_gate=False,
            config_version="allocation-v1",
        )
        with self.assertRaises(IllegalTransition):
            self.coordinator.consider(self.state, bypass, SafetyVerdict(True), now=NOW)

    def test_wait_proposal_does_not_create_a_mutating_command(self) -> None:
        waiting = proposal(
            owner=DecisionOwner.TRAFFIC,
            incident_id="incident-1",
            incident_version=3,
            action="priority_wait",
            payload={"state": "NORMAL"},
            evidence=(evidence("priority-wait"),),
            reason_codes=("NO_SAFE_STATE_CHANGE_PROPOSED",),
            requires_human_gate=False,
            config_version="traffic-v1",
        )
        result = self.coordinator.consider(self.state, waiting, SafetyVerdict(True), now=NOW)
        self.assertIsNone(result.command)
        self.assertIsNone(result.interrupt)

    def test_cancellation_requires_approved_gate_and_ordered_compensation(self) -> None:
        cancellation = proposal(
            owner=DecisionOwner.ALLOCATION,
            incident_id="incident-1",
            incident_version=3,
            action="cancel_incident",
            payload={"reason": "AUTHORIZED_TEST_CANCEL"},
            evidence=(evidence("cancel"),),
            reason_codes=("AUTHORIZED_CANCEL_REQUEST",),
            requires_human_gate=True,
            config_version="workflow-v1",
        )
        gate = open_human_gate(cancellation, HumanGateKind.CANCEL_OR_CLOSE, NOW)
        approved = decide_human_gate(
            gate,
            HumanGateDecision(True, "dispatcher-1", HumanRole.DISPATCHER, 3, NOW, "CANCEL"),
            current_incident_version=3,
        )
        state = self.coordinator.start_cancellation(self.state, approved)
        self.assertEqual(state.status, WorkflowStatus.COMPENSATING)
        for step in CANCELLATION_ORDER:
            state = self.coordinator.record_compensation(state, step, verified=True)
        self.assertEqual(state.status, WorkflowStatus.READY_TO_COMMIT)
        state = self.coordinator.mark_cancellation_committed(state, resulting_incident_version=4)
        self.assertEqual(state.status, WorkflowStatus.CANCELLED)

    def test_unverified_compensation_enters_manual_review(self) -> None:
        cancellation = proposal(
            owner=DecisionOwner.ALLOCATION,
            incident_id="incident-1",
            incident_version=3,
            action="cancel_incident",
            payload={"reason": "AUTHORIZED_TEST_CANCEL"},
            evidence=(evidence("cancel"),),
            reason_codes=("AUTHORIZED_CANCEL_REQUEST",),
            requires_human_gate=True,
            config_version="workflow-v1",
        )
        gate = open_human_gate(cancellation, HumanGateKind.CANCEL_OR_CLOSE, NOW)
        approved = decide_human_gate(
            gate,
            HumanGateDecision(True, "dispatcher-1", HumanRole.DISPATCHER, 3, NOW, "CANCEL"),
            current_incident_version=3,
        )
        state = self.coordinator.start_cancellation(self.state, approved)
        state = self.coordinator.record_compensation(state, CANCELLATION_ORDER[0], verified=False)
        self.assertEqual(state.status, WorkflowStatus.MANUAL_REVIEW)
        self.assertIn("COMPENSATION_UNVERIFIED", state.failure_codes[0])

    def test_manual_review_resume_requires_named_approved_gate(self) -> None:
        state = self.coordinator.record_step_failure(self.state, "ROUTE_PROVIDER_FAILED")
        resolution = proposal(
            owner=DecisionOwner.MOBILITY,
            incident_id="incident-1",
            incident_version=3,
            action="resume_manual_review",
            payload={"resolution": "dispatcher-confirmed-static-route"},
            evidence=(evidence("manual-resolution"),),
            reason_codes=("MANUAL_RESOLUTION_RECORDED",),
            requires_human_gate=True,
            config_version="workflow-v1",
        )
        gate = open_human_gate(resolution, HumanGateKind.MANUAL_RESOLUTION, NOW)
        approved = decide_human_gate(
            gate,
            HumanGateDecision(True, "dispatcher-1", HumanRole.DISPATCHER, 3, NOW, "RESOLVED"),
            current_incident_version=3,
        )
        resumed = self.coordinator.resume_manual_review(state, approved)
        self.assertEqual(resumed.status, WorkflowStatus.ACTIVE)
        self.assertEqual(resumed.failure_codes, ())


if __name__ == "__main__":
    unittest.main()
