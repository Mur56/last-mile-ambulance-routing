from __future__ import annotations

import unittest
from datetime import timedelta

from backend.app.domain import AuthorizationRequired, IllegalTransition, InvariantViolation
from backend.app.domain.reservations import (
    ReservationAction,
    ReservationActorRole,
    ReservationCommand,
    ReservationState,
    create_proposal,
    transition_reservation,
)
from backend.app.domain.resources import HospitalCapacity
from backend.tests.unit.fixtures import NOW


class ReservationStateMachineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.capacity = HospitalCapacity("BAY", total_units=1)
        self.proposal = create_proposal(
            reservation_id="reservation-1",
            incident_id="incident-1",
            hospital_id="hospital-1",
            resource_code="BAY",
            units=1,
            expires_at=NOW + timedelta(minutes=2),
            now=NOW,
        )

    def command(
        self,
        action: ReservationAction,
        reservation_version: int,
        capacity_version: int,
        *,
        at=NOW,
        role=ReservationActorRole.HOSPITAL_COORDINATOR,
        reason: str | None = None,
        expiry=None,
    ) -> ReservationCommand:
        return ReservationCommand(
            action,
            reservation_version,
            capacity_version,
            "actor-1",
            role,
            at,
            reason,
            expiry,
        )

    def test_proposal_hold_accept_transfers_capacity_exactly(self) -> None:
        self.assertEqual(self.capacity.free_units, 1)
        held, capacity, _ = transition_reservation(
            self.proposal,
            self.capacity,
            self.command(
                ReservationAction.HOLD,
                0,
                0,
                expiry=NOW + timedelta(minutes=5),
            ),
        )
        self.assertEqual((capacity.held_units, capacity.reserved_units), (1, 0))
        accepted, capacity, _ = transition_reservation(
            held,
            capacity,
            self.command(ReservationAction.ACCEPT, 1, 1, at=NOW + timedelta(seconds=1)),
        )
        self.assertEqual(accepted.state, ReservationState.ACCEPTED)
        self.assertEqual((capacity.held_units, capacity.reserved_units), (0, 1))

        released, capacity, _ = transition_reservation(
            accepted,
            capacity,
            self.command(
                ReservationAction.RELEASE,
                2,
                2,
                at=NOW + timedelta(seconds=2),
                role=ReservationActorRole.DISPATCHER,
            ),
        )
        self.assertEqual(released.state, ReservationState.RELEASED)
        self.assertEqual(capacity.free_units, 1)
        self.assertEqual(released.accepted_at, accepted.accepted_at)

    def test_acceptance_requires_hold_and_single_destination(self) -> None:
        with self.assertRaises(IllegalTransition):
            transition_reservation(
                self.proposal,
                self.capacity,
                self.command(ReservationAction.ACCEPT, 0, 0),
            )
        held, capacity, _ = transition_reservation(
            self.proposal,
            self.capacity,
            self.command(ReservationAction.HOLD, 0, 0, expiry=NOW + timedelta(minutes=4)),
        )
        other = create_proposal(
            reservation_id="reservation-2",
            incident_id="incident-1",
            hospital_id="hospital-2",
            resource_code="BAY",
            units=1,
            expires_at=NOW + timedelta(minutes=4),
            now=NOW,
        )
        other_held, other_capacity, _ = transition_reservation(
            other,
            HospitalCapacity("BAY", total_units=1),
            self.command(ReservationAction.HOLD, 0, 0, expiry=NOW + timedelta(minutes=4)),
        )
        other_accepted, _, _ = transition_reservation(
            other_held,
            other_capacity,
            self.command(ReservationAction.ACCEPT, 1, 1),
        )
        with self.assertRaises(InvariantViolation):
            transition_reservation(
                held,
                capacity,
                self.command(ReservationAction.ACCEPT, 1, 1),
                other_incident_reservations=(other_accepted,),
            )

    def test_expiry_and_role_rules_fail_closed(self) -> None:
        held, capacity, _ = transition_reservation(
            self.proposal,
            self.capacity,
            self.command(ReservationAction.HOLD, 0, 0, expiry=NOW + timedelta(seconds=10)),
        )
        with self.assertRaises(IllegalTransition):
            transition_reservation(
                held,
                capacity,
                self.command(
                    ReservationAction.EXPIRE,
                    1,
                    1,
                    role=ReservationActorRole.SYSTEM_POLICY,
                ),
            )
        with self.assertRaises(AuthorizationRequired):
            transition_reservation(
                held,
                capacity,
                self.command(
                    ReservationAction.ACCEPT,
                    1,
                    1,
                    role=ReservationActorRole.DISPATCHER,
                ),
            )
        expired, capacity, _ = transition_reservation(
            held,
            capacity,
            self.command(
                ReservationAction.EXPIRE,
                1,
                1,
                at=NOW + timedelta(seconds=10),
                role=ReservationActorRole.SYSTEM_POLICY,
            ),
        )
        self.assertEqual(expired.state, ReservationState.EXPIRED)
        self.assertEqual(capacity.free_units, 1)


if __name__ == "__main__":
    unittest.main()
