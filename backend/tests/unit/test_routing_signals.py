from __future__ import annotations

import unittest
from datetime import timedelta

from backend.app.domain import AuthorizationRequired, InvariantViolation
from backend.app.domain.common import GeoPoint
from backend.app.domain.routing import (
    RerouteReason,
    RouteActivationContext,
    RouteLeg,
    RouteProvider,
    RouteRequest,
    RouteResult,
    activate_route,
    assess_reroute,
    build_route_plan,
)
from backend.app.domain.signals import (
    PriorityDenialCode,
    PriorityEligibility,
    PriorityRequest,
    PriorityState,
    PriorityTransitionCommand,
    SignalControllerSnapshot,
    SignalPriorityPolicy,
    evaluate_priority_eligibility,
    transition_priority,
)
from backend.tests.unit.fixtures import NOW


class RoutingTests(unittest.TestCase):
    def route_plan(self, leg: RouteLeg):
        origin = GeoPoint(19.07, 72.87)
        destination = GeoPoint(19.08, 72.88)
        request = RouteRequest(
            origin,
            destination,
            NOW,
            "simulated-ambulance",
            (),
            "network-sha",
            RouteProvider.SUMO_SIMULATED,
        )
        result = RouteResult(
            RouteProvider.SUMO_SIMULATED,
            (origin, destination),
            1200.0,
            180.0,
            ("edge-a", "edge-b"),
            origin,
            destination,
            NOW,
            "network-sha",
            "step-10",
            5.0,
        )
        return build_route_plan(
            route_id="route-1",
            incident_id="incident-1",
            assignment_id="assignment-1",
            leg=leg,
            version=1,
            request=request,
            result=result,
        )

    def test_leg_b_cannot_activate_without_pickup_and_destination(self) -> None:
        plan = self.route_plan(RouteLeg.TO_HOSPITAL)
        with self.assertRaises(AuthorizationRequired):
            activate_route(
                plan,
                RouteActivationContext(
                    expected_version=1,
                    assignment_authorized=True,
                    pickup_confirmed=False,
                    destination_accepted=True,
                ),
            )
        active = activate_route(
            plan,
            RouteActivationContext(
                expected_version=1,
                assignment_authorized=True,
                pickup_confirmed=True,
                destination_accepted=True,
            ),
        )
        self.assertEqual(active.status.value, "ACTIVE")

    def test_discretionary_eta_replan_is_rate_limited_but_closure_is_not(self) -> None:
        too_soon = assess_reroute(
            previous_eta_s=100,
            new_eta_s=170,
            last_planned_at=NOW,
            now=NOW + timedelta(seconds=5),
        )
        self.assertFalse(too_soon.required)
        closure = assess_reroute(
            blocked_edge=True,
            last_planned_at=NOW,
            now=NOW + timedelta(seconds=1),
        )
        self.assertEqual(closure.reason, RerouteReason.BLOCKED_EDGE)
        self.assertTrue(closure.safety_trigger)


class SignalPriorityTests(unittest.TestCase):
    def request(self) -> PriorityRequest:
        return PriorityRequest(
            "priority-1",
            "incident-1",
            "assignment-1",
            "amb-1",
            "tls-1",
            "northbound",
            4,
            "policy-v1",
            PriorityState.REQUESTED,
            NOW,
        )

    def eligibility(self, **changes) -> PriorityEligibility:
        values = dict(
            simulation_mode=True,
            kill_switch_active=False,
            crew_acknowledged_assignment=True,
            incident_phase_eligible=True,
            telemetry_fresh=True,
            observed_route_version=4,
            movement_map_valid=True,
            conflicting_green=False,
            clearance_policy_valid=True,
            predicted_opposing_red_s=30.0,
            predicted_civilian_delay_s=10.0,
            requested_green_extension_s=10.0,
            requested_override_s=20.0,
        )
        values.update(changes)
        return PriorityEligibility(**values)

    def test_live_or_conflicting_priority_is_denied(self) -> None:
        decision = evaluate_priority_eligibility(
            self.request(),
            self.eligibility(simulation_mode=False, conflicting_green=True),
            SignalPriorityPolicy("policy-v1"),
        )
        self.assertFalse(decision.allowed)
        self.assertIn(PriorityDenialCode.NOT_SIMULATION, decision.denial_codes)
        self.assertIn(PriorityDenialCode.CONFLICT, decision.denial_codes)

    def test_policy_version_mismatch_is_denied(self) -> None:
        decision = evaluate_priority_eligibility(
            self.request(),
            self.eligibility(),
            SignalPriorityPolicy("different-policy-version"),
        )
        self.assertFalse(decision.allowed)
        self.assertIn(PriorityDenialCode.POLICY_VERSION_MISMATCH, decision.denial_codes)

    def test_safe_clearance_and_restoration_are_mandatory(self) -> None:
        request = self.request()
        eligibility = evaluate_priority_eligibility(
            request, self.eligibility(), SignalPriorityPolicy("policy-v1")
        )
        snapshot = SignalControllerSnapshot("program-1", "phase-2", 5.0, "10", "hash")
        clearance, _ = transition_priority(
            request,
            PriorityTransitionCommand(
                PriorityState.CLEARANCE,
                0,
                "controller-policy",
                "ELIGIBLE",
                NOW,
                preapproved_experiment_policy=True,
                original_snapshot=snapshot,
            ),
            eligibility_decision=eligibility,
        )
        with self.assertRaises(InvariantViolation):
            transition_priority(
                clearance,
                PriorityTransitionCommand(
                    PriorityState.PRIORITY_GREEN,
                    1,
                    "controller-policy",
                    "CLEARANCE",
                    NOW,
                ),
            )
        green, _ = transition_priority(
            clearance,
            PriorityTransitionCommand(
                PriorityState.PRIORITY_GREEN,
                1,
                "controller-policy",
                "CLEARANCE_COMPLETE",
                NOW,
                clearance_complete=True,
            ),
        )
        with self.assertRaises(InvariantViolation):
            transition_priority(
                green,
                PriorityTransitionCommand(
                    PriorityState.CLEARANCE_TO_RESTORE,
                    2,
                    "controller-policy",
                    "PASS",
                    NOW,
                ),
            )
        clearing, _ = transition_priority(
            green,
            PriorityTransitionCommand(
                PriorityState.CLEARANCE_TO_RESTORE,
                2,
                "controller-policy",
                "TTL_REACHED",
                NOW,
                termination_condition_met=True,
            ),
        )
        recovering, _ = transition_priority(
            clearing,
            PriorityTransitionCommand(
                PriorityState.RECOVERY,
                3,
                "controller-policy",
                "SAFE_RESTORE_TRANSITION",
                NOW,
                restore_transition_complete=True,
            ),
        )
        with self.assertRaises(InvariantViolation):
            transition_priority(
                recovering,
                PriorityTransitionCommand(
                    PriorityState.NORMAL, 4, "controller-policy", "RESTORE", NOW
                ),
            )
        normal, _ = transition_priority(
            recovering,
            PriorityTransitionCommand(
                PriorityState.NORMAL,
                4,
                "controller-policy",
                "RESTORE_VERIFIED",
                NOW,
                restoration_verified=True,
            ),
        )
        self.assertEqual(normal.state, PriorityState.NORMAL)
        self.assertIsNotNone(normal.restored_at)


if __name__ == "__main__":
    unittest.main()
