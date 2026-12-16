"""Agent 4: two-leg route proposal and replan policy."""

from __future__ import annotations

from dataclasses import dataclass

from ...domain.common import DomainValidationError, EvidenceRef, require_nonempty
from ...domain.routing import RerouteAssessment, RerouteReason, RouteLeg
from ..types import DecisionOwner, ProposedAction, proposal


@dataclass(frozen=True, slots=True)
class MobilityObservation:
    incident_id: str
    incident_version: int
    assignment_id: str
    leg: RouteLeg
    route_result_available: bool
    pickup_confirmed: bool
    destination_accepted: bool
    manual_destination_override_authorized: bool
    replan: RerouteAssessment
    current_route_version: int | None
    evidence: tuple[EvidenceRef, ...]
    config_version: str

    def __post_init__(self) -> None:
        require_nonempty(self.incident_id, "incident_id")
        require_nonempty(self.assignment_id, "assignment_id")
        require_nonempty(self.config_version, "config_version")
        if self.incident_version < 0:
            raise DomainValidationError("incident_version must be non-negative")
        if self.current_route_version is not None and self.current_route_version <= 0:
            raise DomainValidationError("current_route_version must be positive")
        if not self.evidence:
            raise DomainValidationError("mobility observation requires evidence")


@dataclass(frozen=True, slots=True)
class RouteIntentPayload:
    assignment_id: str
    leg: RouteLeg
    previous_route_version: int | None
    replan_reason: RerouteReason
    may_activate_after_gate: bool


class TwoLegMobilityAgent:
    """Proposes route work only; an adapter/handler performs no hidden actuation."""

    owner = DecisionOwner.MOBILITY

    def propose(self, observation: MobilityObservation) -> ProposedAction[RouteIntentPayload]:
        leg_b_ready = observation.pickup_confirmed and (
            observation.destination_accepted or observation.manual_destination_override_authorized
        )
        if observation.leg is RouteLeg.TO_HOSPITAL and not leg_b_ready:
            action = "manual_intervention_required"
            reasons = ("LEG_B_HUMAN_OR_DESTINATION_GATE_MISSING",)
            may_activate = False
        elif not observation.route_result_available:
            action = "route_unavailable"
            reasons = ("NO_VALID_ROUTE_PROVIDER_RESULT",)
            may_activate = False
        elif observation.replan.required:
            action = "route_replan_proposed"
            reasons = (observation.replan.reason.value,)
            may_activate = True
        else:
            action = "route_plan_proposed"
            reasons = ("ACTIVE_LEG_ROUTE_REQUIRED",)
            may_activate = True
        payload = RouteIntentPayload(
            assignment_id=observation.assignment_id,
            leg=observation.leg,
            previous_route_version=observation.current_route_version,
            replan_reason=observation.replan.reason,
            may_activate_after_gate=may_activate,
        )
        return proposal(
            owner=self.owner,
            incident_id=observation.incident_id,
            incident_version=observation.incident_version,
            action=action,
            payload=payload,
            evidence=observation.evidence,
            reason_codes=reasons,
            requires_human_gate=True,
            config_version=observation.config_version,
        )
