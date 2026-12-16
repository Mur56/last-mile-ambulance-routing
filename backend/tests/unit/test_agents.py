from __future__ import annotations

import unittest
from datetime import timedelta

from backend.app.agents import DECISION_AGENT_TYPES
from backend.app.agents.allocation import (
    AllocationObservation,
    JointResourceAllocationAgent,
    NormalizedPairMetrics,
    ObjectiveWeights,
    PairObservation,
)
from backend.app.agents.hospital import (
    HospitalNegotiationReadinessAgent,
    HospitalObservation,
    HospitalResponse,
    ReadinessItem,
)
from backend.app.agents.intake import IntakeObservation, IntakeUncertaintyAgent
from backend.app.agents.mobility import MobilityObservation, TwoLegMobilityAgent
from backend.app.agents.traffic import TrafficObservation, TrafficPriorityCoordinationAgent
from backend.app.domain.common import DomainValidationError
from backend.app.domain.reservations import (
    HospitalReservation,
    ReservationState,
    create_proposal,
)
from backend.app.domain.routing import RerouteAssessment, RerouteReason, RouteLeg
from backend.app.domain.signals import (
    PriorityEligibility,
    PriorityRequest,
    PriorityState,
    SignalPriorityPolicy,
)
from backend.tests.unit.fixtures import NOW, ambulance, evidence, hospital


class DecisionAgentTests(unittest.TestCase):
    def test_exactly_five_proposal_only_decision_agents(self) -> None:
        self.assertEqual(len(DECISION_AGENT_TYPES), 5)
        self.assertEqual(len(set(DECISION_AGENT_TYPES)), 5)
        for decision_type in DECISION_AGENT_TYPES:
            instance = decision_type()
            self.assertTrue(callable(instance.propose))
            for forbidden in ("execute", "commit", "dispatch", "actuate", "mutate"):
                self.assertFalse(hasattr(instance, forbidden))

    def test_intake_never_defaults_an_unresolved_location(self) -> None:
        observation = IntakeObservation(
            "incident-1",
            2,
            1,
            True,
            "fictional-category",
            "fictional-urgent",
            (),
            (),
            (),
            (),
            (evidence("intake"),),
            "intake-config-v1",
            "LOCAL-OLLAMA:model-digest",
        )
        decision = IntakeUncertaintyAgent().propose(observation)
        self.assertEqual(decision.action, "clarification_required")
        self.assertIn("UNRESOLVED_LOCATION", decision.reason_codes)
        self.assertTrue(decision.requires_human_gate)
        self.assertEqual(
            decision.idempotency_key,
            IntakeUncertaintyAgent().propose(observation).idempotency_key,
        )

    def test_allocation_hard_filters_before_deterministic_ranking(self) -> None:
        weights = ObjectiveWeights(0.3, 0.25, 0.15, 0.1, 0.05, 0.1, 0.03, 0.02)
        metrics = NormalizedPairMetrics(0.2, 0.3, 0.0, 0.2, 0.1, 0.1, 0.2, 0.1)
        feasible = PairObservation(
            ambulance(),
            hospital(),
            "BAY",
            1,
            frozenset({"ALS"}),
            frozenset({"TRAUMA_RECEIVING"}),
            True,
            True,
            False,
            metrics,
            (evidence("pair-1"),),
        )
        impossible = PairObservation(
            ambulance("amb-2"),
            hospital("hospital-2", free_units=0),
            "BAY",
            1,
            frozenset({"ALS"}),
            frozenset({"TRAUMA_RECEIVING"}),
            True,
            True,
            False,
            metrics,
            (evidence("pair-2"),),
        )
        observation = AllocationObservation(
            "incident-1",
            5,
            True,
            True,
            NOW,
            timedelta(seconds=30),
            timedelta(seconds=60),
            (impossible, feasible),
            weights,
            "policy-v1",
            "allocation-config-v1",
            (evidence("scene"),),
        )
        decision = JointResourceAllocationAgent().propose(observation)
        self.assertEqual(decision.action, "allocation_plan_proposed")
        self.assertEqual(decision.payload.ranked_pairs[0].ambulance_id, "amb-1")
        self.assertIn("INSUFFICIENT_CAPACITY", decision.payload.exclusions[0].reason_codes)
        self.assertTrue(decision.requires_human_gate)

    def test_hospital_agent_refuses_direct_acceptance_without_hold(self) -> None:
        reservation = create_proposal(
            reservation_id="reservation-1",
            incident_id="incident-1",
            hospital_id="hospital-1",
            resource_code="BAY",
            units=1,
            expires_at=NOW + timedelta(minutes=2),
            now=NOW,
        )
        decision = HospitalNegotiationReadinessAgent().propose(
            HospitalObservation(
                "incident-1",
                4,
                reservation,
                HospitalResponse.ACCEPT,
                None,
                None,
                (),
                (),
                NOW,
                (evidence("hospital-response"),),
                "hospital-config-v1",
            )
        )
        self.assertEqual(decision.action, "manual_intervention_required")
        self.assertIn("HOLD_REQUIRED_BEFORE_ACCEPTANCE", decision.reason_codes)

    def test_accepted_destination_does_not_expire_on_old_hold_ttl(self) -> None:
        accepted = HospitalReservation(
            "reservation-1",
            "incident-1",
            "hospital-1",
            "BAY",
            1,
            ReservationState.ACCEPTED,
            NOW + timedelta(seconds=10),
            version=2,
            accepted_at=NOW,
        )
        decision = HospitalNegotiationReadinessAgent().propose(
            HospitalObservation(
                "incident-1",
                4,
                accepted,
                HospitalResponse.NONE,
                None,
                None,
                (),
                (),
                NOW + timedelta(minutes=5),
                (evidence("accepted-reservation"),),
                "hospital-config-v1",
            )
        )
        self.assertEqual(decision.action, "readiness_coordination_proposed")

    def test_hospital_agent_covers_bounded_reservation_response_matrix(self) -> None:
        """Every response remains a proposal and unsafe combinations fail closed."""

        def reservation(state: ReservationState) -> HospitalReservation:
            terminal = state in {
                ReservationState.REJECTED,
                ReservationState.EXPIRED,
                ReservationState.WITHDRAWN,
                ReservationState.RELEASED,
            }
            return HospitalReservation(
                "reservation-matrix",
                "incident-1",
                "hospital-1",
                "BAY",
                1,
                state,
                NOW + timedelta(minutes=5),
                version=2,
                accepted_at=NOW if state is ReservationState.ACCEPTED else None,
                released_at=NOW if terminal else None,
            )

        cases = (
            # state, response, reason, expiry, expected action, expected domain action
            (
                ReservationState.PROPOSED,
                HospitalResponse.HOLD,
                None,
                NOW,
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.PROPOSED,
                HospitalResponse.HOLD,
                None,
                NOW + timedelta(minutes=3),
                "reservation_hold_proposed",
                "HOLD",
            ),
            (
                ReservationState.PROPOSED,
                HospitalResponse.REJECT,
                None,
                None,
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.PROPOSED,
                HospitalResponse.REJECT,
                "NO_SIM_BAY",
                None,
                "reservation_rejection_proposed",
                "REJECT",
            ),
            (
                ReservationState.PROPOSED,
                HospitalResponse.WITHDRAW,
                None,
                None,
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.PROPOSED,
                HospitalResponse.WITHDRAW,
                "SIM_OUTAGE",
                None,
                "reservation_withdrawal_proposed",
                "WITHDRAW",
            ),
            (
                ReservationState.HELD,
                HospitalResponse.ACCEPT,
                None,
                None,
                "reservation_acceptance_proposed",
                "ACCEPT",
            ),
            (
                ReservationState.HELD,
                HospitalResponse.REJECT,
                None,
                None,
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.HELD,
                HospitalResponse.REJECT,
                "NO_SIM_BAY",
                None,
                "reservation_rejection_proposed",
                "REJECT",
            ),
            (
                ReservationState.HELD,
                HospitalResponse.WITHDRAW,
                None,
                None,
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.HELD,
                HospitalResponse.WITHDRAW,
                "SIM_OUTAGE",
                None,
                "reservation_withdrawal_proposed",
                "WITHDRAW",
            ),
            (
                ReservationState.HELD,
                HospitalResponse.RENEW,
                None,
                NOW + timedelta(minutes=4),
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.HELD,
                HospitalResponse.RENEW,
                None,
                NOW + timedelta(minutes=8),
                "reservation_renewal_proposed",
                "RENEW",
            ),
            (
                ReservationState.ACCEPTED,
                HospitalResponse.WITHDRAW,
                None,
                None,
                "manual_intervention_required",
                None,
            ),
            (
                ReservationState.ACCEPTED,
                HospitalResponse.WITHDRAW,
                "SIM_CLOSURE",
                None,
                "reservation_withdrawal_proposed",
                "WITHDRAW",
            ),
        )
        agent = HospitalNegotiationReadinessAgent()
        for state, response, reason, expiry, expected_name, expected_action in cases:
            with self.subTest(state=state, response=response, reason=reason, expiry=expiry):
                result = agent.propose(
                    HospitalObservation(
                        "incident-1",
                        7,
                        reservation(state),
                        response,
                        reason,
                        expiry,
                        (),
                        (),
                        NOW,
                        (evidence("hospital-matrix"),),
                        "hospital-config-v1",
                    )
                )
                self.assertEqual(result.action, expected_name)
                self.assertEqual(
                    result.payload.action.value if result.payload.action else None,
                    expected_action,
                )
                self.assertTrue(result.requires_human_gate)

        expired = HospitalReservation(
            "expired-active",
            "incident-1",
            "hospital-1",
            "BAY",
            1,
            ReservationState.PROPOSED,
            NOW,
        )
        expiry = agent.propose(
            HospitalObservation(
                "incident-1",
                8,
                expired,
                HospitalResponse.NONE,
                None,
                None,
                (),
                (),
                NOW,
                (evidence("expired-active"),),
                "hospital-config-v1",
            )
        )
        self.assertEqual(expiry.payload.action.value, "EXPIRE")
        self.assertFalse(expiry.requires_human_gate)

        terminal = agent.propose(
            HospitalObservation(
                "incident-1",
                8,
                reservation(ReservationState.REJECTED),
                HospitalResponse.NONE,
                None,
                None,
                ("hospital-2",),
                (),
                NOW,
                (evidence("terminal-alternative"),),
                "hospital-config-v1",
            )
        )
        self.assertEqual(terminal.action, "try_next_destination_proposed")
        self.assertEqual(terminal.payload.next_alternative_id, "hospital-2")

        exhausted = agent.propose(
            HospitalObservation(
                "incident-1",
                8,
                reservation(ReservationState.RELEASED),
                HospitalResponse.NONE,
                None,
                None,
                (),
                (),
                NOW,
                (evidence("terminal-exhausted"),),
                "hospital-config-v1",
            )
        )
        self.assertEqual(exhausted.action, "manual_intervention_required")

    def test_hospital_readiness_catalogue_is_non_clinical_and_adviser_approved(self) -> None:
        safe = ReadinessItem("SIM_ENTRY_CLEAR", "v1", "Clear the simulated entry bay", True)
        accepted = HospitalReservation(
            "accepted-ready",
            "incident-1",
            "hospital-1",
            "BAY",
            1,
            ReservationState.ACCEPTED,
            NOW + timedelta(minutes=1),
            accepted_at=NOW,
        )
        decision = HospitalNegotiationReadinessAgent().propose(
            HospitalObservation(
                "incident-1",
                9,
                accepted,
                HospitalResponse.NONE,
                None,
                None,
                (),
                (safe,),
                NOW,
                (evidence("readiness"),),
                "hospital-config-v1",
            )
        )
        self.assertEqual(decision.payload.readiness_items, (safe,))
        self.assertTrue(decision.requires_human_gate)

        with self.assertRaisesRegex(DomainValidationError, "prohibited clinical content"):
            ReadinessItem("SIM_UNSAFE", "v1", "Prepare medication dosage", True)
        with self.assertRaisesRegex(DomainValidationError, "approved catalogue"):
            ReadinessItem("SIM_UNREVIEWED", "v1", "Clear the entry", False)

    def test_mobility_agent_blocks_leg_b_without_crew_pickup(self) -> None:
        decision = TwoLegMobilityAgent().propose(
            MobilityObservation(
                "incident-1",
                8,
                "assignment-1",
                RouteLeg.TO_HOSPITAL,
                True,
                False,
                True,
                False,
                RerouteAssessment(False, RerouteReason.NONE, False),
                2,
                (evidence("route"),),
                "routing-config-v1",
            )
        )
        self.assertEqual(decision.action, "manual_intervention_required")
        self.assertFalse(decision.payload.may_activate_after_gate)

    def test_traffic_agent_suppresses_non_simulation_request(self) -> None:
        request = PriorityRequest(
            "priority-1",
            "incident-1",
            "assignment-1",
            "amb-1",
            "tls-1",
            "northbound",
            1,
            "policy-v1",
            PriorityState.NORMAL,
            NOW,
        )
        eligibility = PriorityEligibility(
            False,
            False,
            True,
            True,
            True,
            1,
            True,
            False,
            True,
            10.0,
            10.0,
            10.0,
            10.0,
        )
        decision = TrafficPriorityCoordinationAgent().propose(
            TrafficObservation(
                9,
                request,
                eligibility,
                SignalPriorityPolicy("policy-v1"),
                (evidence("sumo"),),
                "traffic-config-v1",
            )
        )
        self.assertEqual(decision.action, "priority_request_suppressed")
        self.assertEqual(decision.payload.proposed_state, PriorityState.NORMAL)
        self.assertIn("NOT_SIMULATION", decision.reason_codes)


if __name__ == "__main__":
    unittest.main()
