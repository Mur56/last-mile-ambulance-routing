"""Deterministic, non-agentic safety policy for workflow proposals and commands.

The kernel is intentionally pure: it receives a bounded authoritative context and
a typed proposal, returns stable reason codes, and owns no database or actuator.
Application services must re-run it while holding the relevant database locks
before authorizing and before committing a command.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from ..agents.types import DecisionOwner, ProposedAction
from ..domain.common import require_utc
from .models import SafetyVerdict

SAFETY_POLICY_VERSION = "deterministic-safety-kernel-v1"

_OWNER_ACTIONS: dict[DecisionOwner, frozenset[str]] = {
    DecisionOwner.INTAKE: frozenset(
        {"intake_assessment_proposed", "clarification_required", "manual_intervention_required"}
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

_MANDATORY_GATE_ACTIONS = frozenset(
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

_TERMINAL_INCIDENT_STATES = frozenset({"CANCELLED", "CLOSED"})
_ACTIVE_TRAFFIC_ASSIGNMENT_STATES = frozenset(
    {"EN_ROUTE_SCENE", "EN_ROUTE_TO_SCENE", "TRANSPORTING"}
)
_TRAFFIC_TRANSITIONS = frozenset(
    {
        ("NORMAL", "NORMAL"),
        ("NORMAL", "REQUESTED"),
        ("REQUESTED", "CLEARANCE"),
        ("REQUESTED", "DENIED"),
        ("CLEARANCE", "RECOVERY"),
        ("PRIORITY_GREEN", "RECOVERY"),
        ("CLEARANCE", "CLEARANCE"),
        ("PRIORITY_GREEN", "PRIORITY_GREEN"),
        ("RECOVERY", "RECOVERY"),
        ("DENIED", "DENIED"),
    }
)


@dataclass(frozen=True, slots=True)
class SafetyContext:
    incident_id: str
    incident_version: int
    incident_status: str
    has_nonempty_input: bool
    intake_revision: int
    scene_confirmed: bool
    active_assignment_id: str | None
    assignment_state: str | None
    assignment_acknowledged: bool
    active_reservation_id: str | None
    reservation_state: str | None
    reservation_expires_at: datetime | None
    simulation_running: bool
    simulation_controller_configured: bool
    simulation_priority_enabled: bool


@dataclass(frozen=True, slots=True)
class SafetyEvaluation:
    verdict: SafetyVerdict
    policy_version: str
    evaluated_at: datetime
    passed_checks: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "evaluated_at", require_utc(self.evaluated_at, "evaluated_at")
        )


def _plain(value: object) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return value


def _as_object(value: object) -> dict[str, Any]:
    plain = _plain(value)
    return plain if isinstance(plain, dict) else {}


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _sequence(value: object) -> list[object]:
    return list(value) if isinstance(value, list | tuple) else []


class DeterministicSafetyKernel:
    """Evaluate invariant-oriented rules without hidden reasoning or model calls."""

    policy_version = SAFETY_POLICY_VERSION

    def evaluate(
        self,
        proposed: ProposedAction[object],
        context: SafetyContext,
        *,
        evaluated_at: datetime,
    ) -> SafetyEvaluation:
        failures: list[str] = []
        passed: list[str] = []

        def require(condition: bool, failure: str, success: str) -> None:
            if condition:
                passed.append(success)
            else:
                failures.append(failure)

        require(
            proposed.incident_id == context.incident_id,
            "SAFETY_INCIDENT_MISMATCH",
            "INCIDENT_ID_MATCH",
        )
        require(
            proposed.expected_incident_version == context.incident_version,
            "SAFETY_INCIDENT_VERSION_STALE",
            "INCIDENT_VERSION_MATCH",
        )
        require(
            context.incident_status not in _TERMINAL_INCIDENT_STATES,
            "SAFETY_INCIDENT_TERMINAL",
            "INCIDENT_NONTERMINAL",
        )
        require(
            proposed.action in _OWNER_ACTIONS.get(proposed.owner, frozenset()),
            "SAFETY_AGENT_ACTION_OWNERSHIP",
            "AGENT_ACTION_OWNED",
        )
        require(
            proposed.action not in _MANDATORY_GATE_ACTIONS or proposed.requires_human_gate,
            "SAFETY_REQUIRED_HUMAN_GATE_MISSING",
            "HUMAN_GATE_POLICY_MATCH",
        )
        require(bool(proposed.evidence), "SAFETY_EVIDENCE_MISSING", "EVIDENCE_PRESENT")

        payload = _as_object(proposed.payload)
        if proposed.owner is DecisionOwner.INTAKE:
            self._check_intake(proposed, payload, context, require)
        elif proposed.owner is DecisionOwner.ALLOCATION:
            self._check_allocation(proposed, payload, context, require)
        elif proposed.owner is DecisionOwner.HOSPITAL:
            self._check_hospital(proposed, payload, context, evaluated_at, require)
        elif proposed.owner is DecisionOwner.MOBILITY:
            self._check_mobility(proposed, payload, context, require)
        elif proposed.owner is DecisionOwner.TRAFFIC:
            self._check_traffic(proposed, payload, context, require)

        reason_codes = tuple(dict.fromkeys(failures))
        verdict = SafetyVerdict(not reason_codes, reason_codes)
        return SafetyEvaluation(
            verdict=verdict,
            policy_version=self.policy_version,
            evaluated_at=evaluated_at,
            passed_checks=tuple(dict.fromkeys(passed)),
        )

    @staticmethod
    def _check_intake(
        proposed: ProposedAction[object],
        payload: dict[str, Any],
        context: SafetyContext,
        require: Any,
    ) -> None:
        require(
            payload.get("intake_revision") == context.intake_revision,
            "SAFETY_INTAKE_REVISION_STALE",
            "INTAKE_REVISION_MATCH",
        )
        require(context.has_nonempty_input, "SAFETY_INPUT_MISSING", "INPUT_PRESENT")
        if proposed.action == "intake_assessment_proposed":
            require(
                not _sequence(payload.get("unresolved_fields")),
                "SAFETY_INTAKE_FIELDS_UNRESOLVED",
                "INTAKE_FIELDS_RESOLVED",
            )
            require(
                not _sequence(payload.get("contradictions")),
                "SAFETY_INTAKE_CONTRADICTION",
                "INTAKE_NO_CONTRADICTION",
            )
            require(
                bool(_sequence(payload.get("candidate_location_ids"))),
                "SAFETY_SCENE_CANDIDATE_MISSING",
                "SCENE_CANDIDATE_PRESENT",
            )

    @staticmethod
    def _check_allocation(
        proposed: ProposedAction[object],
        payload: dict[str, Any],
        context: SafetyContext,
        require: Any,
    ) -> None:
        require(context.scene_confirmed, "SAFETY_SCENE_UNCONFIRMED", "SCENE_CONFIRMED")
        selected = _sequence(payload.get("recommended_pairs"))
        if proposed.action == "allocation_plan_proposed":
            require(bool(selected), "SAFETY_ALLOCATION_EMPTY", "ALLOCATION_NONEMPTY")
            keys: list[tuple[str | None, str | None]] = []
            versions_valid = True
            scores_valid = True
            for raw in selected:
                item = _as_object(raw)
                keys.append((_text(item.get("ambulance_id")), _text(item.get("hospital_id"))))
                versions_valid = versions_valid and all(
                    isinstance(item.get(field), int) and int(item[field]) >= 0
                    for field in ("ambulance_version", "hospital_version", "capacity_version")
                )
                score = item.get("display_score")
                cost = item.get("total_cost")
                scores_valid = scores_valid and isinstance(score, int | float) and (
                    0 <= float(score) <= 100
                )
                scores_valid = scores_valid and isinstance(cost, int | float) and (
                    0 <= float(cost) <= 1
                )
            require(
                all(ambulance and hospital for ambulance, hospital in keys),
                "SAFETY_ALLOCATION_RESOURCE_ID_MISSING",
                "ALLOCATION_RESOURCE_IDS_PRESENT",
            )
            require(
                len(keys) == len(set(keys)),
                "SAFETY_ALLOCATION_DUPLICATE_PAIR",
                "ALLOCATION_PAIRS_UNIQUE",
            )
            require(versions_valid, "SAFETY_RESOURCE_VERSION_INVALID", "RESOURCE_VERSIONS_VALID")
            require(scores_valid, "SAFETY_ALLOCATION_SCORE_RANGE", "ALLOCATION_SCORES_VALID")

    @staticmethod
    def _check_hospital(
        proposed: ProposedAction[object],
        payload: dict[str, Any],
        context: SafetyContext,
        evaluated_at: datetime,
        require: Any,
    ) -> None:
        reservation_id = _text(payload.get("reservation_id"))
        if context.active_reservation_id is not None:
            require(
                reservation_id == context.active_reservation_id,
                "SAFETY_RESERVATION_NOT_ACTIVE",
                "RESERVATION_ACTIVE_MATCH",
            )
        action_map = {
            "reservation_hold_proposed": "HOLD",
            "reservation_rejection_proposed": "REJECT",
            "reservation_withdrawal_proposed": "WITHDRAW",
            "reservation_acceptance_proposed": "ACCEPT",
            "reservation_renewal_proposed": "RENEW",
            "reservation_expiry_proposed": "EXPIRE",
        }
        expected_action = action_map.get(proposed.action)
        if expected_action is not None:
            require(
                payload.get("action") == expected_action,
                "SAFETY_RESERVATION_ACTION_MISMATCH",
                "RESERVATION_ACTION_MATCH",
            )
        if proposed.action == "reservation_acceptance_proposed":
            require(
                context.reservation_state == "HELD",
                "SAFETY_ACCEPT_REQUIRES_HOLD",
                "RESERVATION_HELD",
            )
            require(
                context.reservation_expires_at is not None
                and context.reservation_expires_at > evaluated_at,
                "SAFETY_HOSPITAL_HOLD_EXPIRED",
                "HOSPITAL_HOLD_VALID",
            )
        if proposed.action in {"reservation_hold_proposed", "reservation_renewal_proposed"}:
            expiry = _text(payload.get("proposed_expiry"))
            valid_expiry = expiry is not None
            if expiry is not None:
                try:
                    valid_expiry = (
                        datetime.fromisoformat(expiry.replace("Z", "+00:00")) > evaluated_at
                    )
                except ValueError:
                    valid_expiry = False
            require(valid_expiry, "SAFETY_HOLD_EXPIRY_INVALID", "HOLD_EXPIRY_VALID")
        if proposed.action == "reservation_expiry_proposed":
            require(
                context.reservation_expires_at is not None
                and context.reservation_expires_at <= evaluated_at,
                "SAFETY_RESERVATION_NOT_EXPIRED",
                "RESERVATION_EXPIRY_CONFIRMED",
            )

    @staticmethod
    def _check_mobility(
        proposed: ProposedAction[object],
        payload: dict[str, Any],
        context: SafetyContext,
        require: Any,
    ) -> None:
        assignment_id = _text(payload.get("assignment_id"))
        if context.active_assignment_id is not None:
            require(
                assignment_id == context.active_assignment_id,
                "SAFETY_ASSIGNMENT_NOT_ACTIVE",
                "ASSIGNMENT_ACTIVE_MATCH",
            )
        if proposed.action in {"route_plan_proposed", "route_replan_proposed"}:
            require(
                payload.get("may_activate_after_gate") is True,
                "SAFETY_ROUTE_ACTIVATION_NOT_ALLOWED",
                "ROUTE_ACTIVATION_ELIGIBLE",
            )
        if payload.get("leg") == "TO_HOSPITAL":
            require(
                context.assignment_state == "TRANSPORTING",
                "SAFETY_ROUTE_LEG_STATE_MISMATCH",
                "ROUTE_LEG_STATE_MATCH",
            )
            require(
                context.reservation_state == "ACCEPTED",
                "SAFETY_DESTINATION_NOT_ACCEPTED",
                "DESTINATION_ACCEPTED",
            )

    @staticmethod
    def _check_traffic(
        proposed: ProposedAction[object],
        payload: dict[str, Any],
        context: SafetyContext,
        require: Any,
    ) -> None:
        require(
            payload.get("simulation_label") == "SUMO SIMULATION - NO REAL SIGNAL CONTROL",
            "SAFETY_REAL_SIGNAL_BOUNDARY",
            "SIMULATION_LABEL_PRESENT",
        )
        transition = (payload.get("from_state"), payload.get("proposed_state"))
        require(
            transition in _TRAFFIC_TRANSITIONS,
            "SAFETY_SIGNAL_TRANSITION_ILLEGAL",
            "SIGNAL_TRANSITION_LEGAL",
        )
        if proposed.action == "priority_clearance_proposed":
            require(
                context.simulation_running and context.simulation_controller_configured,
                "SAFETY_SIMULATION_CONTROLLER_UNAVAILABLE",
                "SIMULATION_CONTROLLER_READY",
            )
            require(
                context.simulation_priority_enabled,
                "SAFETY_SIGNAL_PRIORITY_DISABLED",
                "SIGNAL_PRIORITY_ENABLED",
            )
            require(
                context.active_assignment_id is not None
                and context.assignment_state in _ACTIVE_TRAFFIC_ASSIGNMENT_STATES,
                "SAFETY_SIGNAL_ASSIGNMENT_INACTIVE",
                "SIGNAL_ASSIGNMENT_ACTIVE",
            )
            require(
                context.assignment_acknowledged,
                "SAFETY_SIGNAL_ASSIGNMENT_UNACKNOWLEDGED",
                "SIGNAL_ASSIGNMENT_ACKNOWLEDGED",
            )
