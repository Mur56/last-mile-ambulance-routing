from __future__ import annotations

import unittest
from datetime import timedelta

from backend.app.domain import (
    AuthorizationRequired,
    IllegalTransition,
    InvariantViolation,
    VersionConflict,
)
from backend.app.domain.incidents import (
    Incident,
    IncidentState,
    IncidentTransitionCommand,
    transition_incident,
)
from backend.app.domain.resources import (
    AmbulanceStatus,
    Assignment,
    AssignmentState,
    AssignmentTransitionCommand,
    ReserveAmbulanceCommand,
    reserve_ambulance,
    transition_assignment,
)
from backend.tests.unit.fixtures import NOW, ambulance


class IncidentStateMachineTests(unittest.TestCase):
    def command(
        self,
        target: IncidentState,
        version: int,
        *,
        human: bool = False,
        guard: bool = True,
    ) -> IncidentTransitionCommand:
        return IncidentTransitionCommand(
            target=target,
            expected_version=version,
            actor_id="dispatcher-1",
            reason_code="TEST",
            occurred_at=NOW + timedelta(seconds=version),
            guard_satisfied=guard,
            human_authorized=human,
        )

    def test_illegal_skip_and_stale_version_are_rejected(self) -> None:
        incident = Incident("incident-1")
        with self.assertRaises(IllegalTransition):
            transition_incident(incident, self.command(IncidentState.INTAKE_CONFIRMED, 0))
        with self.assertRaises(VersionConflict):
            transition_incident(incident, self.command(IncidentState.INPUT_RECEIVED, 9))

    def test_human_gate_and_manual_resume_are_explicit(self) -> None:
        incident = Incident("incident-1", IncidentState.INTAKE_PROPOSED, version=5)
        with self.assertRaises(AuthorizationRequired):
            transition_incident(incident, self.command(IncidentState.INTAKE_CONFIRMED, 5))
        confirmed, record = transition_incident(
            incident, self.command(IncidentState.INTAKE_CONFIRMED, 5, human=True)
        )
        self.assertEqual(confirmed.version, 6)
        self.assertEqual(record.to_state, "INTAKE_CONFIRMED")

        reserved = Incident("incident-2", IncidentState.AMBULANCE_RESERVED, version=2)
        held, _ = transition_incident(reserved, self.command(IncidentState.MANUAL_INTERVENTION, 2))
        self.assertEqual(held.resume_state, IncidentState.AMBULANCE_RESERVED)
        with self.assertRaises(AuthorizationRequired):
            transition_incident(held, self.command(IncidentState.AMBULANCE_RESERVED, 3))
        resumed, _ = transition_incident(
            held, self.command(IncidentState.AMBULANCE_RESERVED, 3, human=True)
        )
        self.assertIsNone(resumed.resume_state)

    def test_cancellation_never_jumps_directly_to_cancelled(self) -> None:
        incident = Incident("incident-1", IncidentState.EN_ROUTE_TO_SCENE, version=7)
        with self.assertRaises(IllegalTransition):
            transition_incident(incident, self.command(IncidentState.CANCELLED, 7, human=True))
        pending, _ = transition_incident(
            incident, self.command(IncidentState.CANCEL_PENDING, 7, human=True)
        )
        with self.assertRaises(IllegalTransition):
            transition_incident(
                pending,
                IncidentTransitionCommand(
                    IncidentState.CANCELLED,
                    8,
                    "dispatcher-1",
                    "MISSING_COMPENSATION",
                    NOW + timedelta(seconds=9),
                    guard_satisfied=True,
                ),
            )
        cancelled, _ = transition_incident(
            pending,
            IncidentTransitionCommand(
                IncidentState.CANCELLED,
                8,
                "dispatcher-1",
                "COMPENSATION_VERIFIED",
                NOW + timedelta(seconds=9),
                guard_satisfied=True,
                compensation_verified=True,
            ),
        )
        self.assertTrue(cancelled.is_terminal)


class AssignmentStateMachineTests(unittest.TestCase):
    def test_atomic_assignment_shape_rejects_conflicts(self) -> None:
        vehicle = ambulance()
        reserved_vehicle, assignment = reserve_ambulance(
            vehicle,
            ReserveAmbulanceCommand("assignment-1", "incident-1", 3, True, True),
        )
        self.assertEqual(reserved_vehicle.status, AmbulanceStatus.RESERVED)
        with self.assertRaises(InvariantViolation):
            reserve_ambulance(
                vehicle,
                ReserveAmbulanceCommand("assignment-x", "incident-x", 3, True, False),
            )
        with self.assertRaises(AuthorizationRequired):
            reserve_ambulance(
                vehicle,
                ReserveAmbulanceCommand("assignment-2", "incident-2", 3, False),
            )
        with self.assertRaises(InvariantViolation):
            reserve_ambulance(
                ambulance("amb-2"),
                ReserveAmbulanceCommand("assignment-2", "incident-1", 3, True, True),
                active_assignments=(assignment,),
            )

    def test_crew_ack_and_release_are_human_gated(self) -> None:
        assignment = Assignment(
            "assignment-1",
            "incident-1",
            "amb-1",
            AssignmentState.AWAITING_CREW_ACK,
        )
        base = dict(
            target=AssignmentState.EN_ROUTE_TO_SCENE,
            expected_version=0,
            actor_id="crew-1",
            reason_code="ACK",
            occurred_at=NOW,
            guard_satisfied=True,
        )
        with self.assertRaises(AuthorizationRequired):
            transition_assignment(assignment, AssignmentTransitionCommand(**base))
        updated, _ = transition_assignment(
            assignment, AssignmentTransitionCommand(**base, human_authorized=True)
        )
        self.assertEqual(updated.state, AssignmentState.EN_ROUTE_TO_SCENE)

    def test_terminal_assignment_requires_verified_compensation(self) -> None:
        assignment = Assignment(
            "assignment-1",
            "incident-1",
            "amb-1",
            AssignmentState.ARRIVED_HOSPITAL,
        )
        command = AssignmentTransitionCommand(
            AssignmentState.RELEASED,
            0,
            "dispatcher-1",
            "CLOSE",
            NOW,
            guard_satisfied=True,
            human_authorized=True,
        )
        with self.assertRaises(IllegalTransition):
            transition_assignment(assignment, command)
        released, _ = transition_assignment(
            assignment,
            AssignmentTransitionCommand(
                AssignmentState.RELEASED,
                0,
                "dispatcher-1",
                "CLOSE",
                NOW,
                guard_satisfied=True,
                human_authorized=True,
                compensation_verified=True,
            ),
        )
        self.assertEqual(released.released_at, NOW)


if __name__ == "__main__":
    unittest.main()
