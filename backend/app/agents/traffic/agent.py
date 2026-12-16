"""Agent 5: deterministic priority grant/deny/recovery proposals."""

from __future__ import annotations

from dataclasses import dataclass

from ...domain.common import DomainValidationError, EvidenceRef, require_nonempty
from ...domain.signals import (
    PriorityEligibility,
    PriorityRequest,
    PriorityState,
    SignalPriorityPolicy,
    evaluate_priority_eligibility,
)
from ..types import DecisionOwner, ProposedAction, proposal


@dataclass(frozen=True, slots=True)
class TrafficObservation:
    incident_version: int
    request: PriorityRequest
    eligibility: PriorityEligibility
    policy: SignalPriorityPolicy
    evidence: tuple[EvidenceRef, ...]
    config_version: str

    def __post_init__(self) -> None:
        require_nonempty(self.config_version, "config_version")
        if self.incident_version < 0:
            raise DomainValidationError("incident_version must be non-negative")
        if not self.evidence:
            raise DomainValidationError("traffic observation requires evidence")


@dataclass(frozen=True, slots=True)
class PriorityIntentPayload:
    request_id: str
    from_state: PriorityState
    proposed_state: PriorityState
    denial_codes: tuple[str, ...]
    simulation_label: str = "SUMO SIMULATION - NO REAL SIGNAL CONTROL"


class TrafficPriorityCoordinationAgent:
    """Never owns a TraCI client; it emits a proposed safe next state only."""

    owner = DecisionOwner.TRAFFIC

    def propose(self, observation: TrafficObservation) -> ProposedAction[PriorityIntentPayload]:
        request = observation.request
        decision = evaluate_priority_eligibility(
            request, observation.eligibility, observation.policy
        )
        reasons: tuple[str, ...]
        if request.state is PriorityState.NORMAL and decision.allowed:
            proposed_state = PriorityState.REQUESTED
            action = "priority_request_proposed"
            reasons = ("UPCOMING_ELIGIBLE_SIGNAL_REQUIRES_RECHECK",)
            requires_gate = False
        elif request.state is PriorityState.NORMAL:
            proposed_state = PriorityState.NORMAL
            action = "priority_request_suppressed"
            reasons = tuple(code.value for code in decision.denial_codes)
            requires_gate = False
        elif request.state is PriorityState.REQUESTED and decision.allowed:
            proposed_state = PriorityState.CLEARANCE
            action = "priority_clearance_proposed"
            reasons = ("PREAPPROVED_POLICY_AND_SAFETY_RECHECK_REQUIRED",)
            requires_gate = True
        elif request.state is PriorityState.REQUESTED:
            proposed_state = PriorityState.DENIED
            action = "priority_denial_proposed"
            reasons = tuple(code.value for code in decision.denial_codes)
            requires_gate = False
        elif request.state in {PriorityState.CLEARANCE, PriorityState.PRIORITY_GREEN} and (
            not decision.allowed
        ):
            proposed_state = PriorityState.RECOVERY
            action = "priority_recovery_proposed"
            reasons = tuple(code.value for code in decision.denial_codes)
            requires_gate = False
        else:
            proposed_state = request.state
            action = "priority_wait"
            reasons = ("NO_SAFE_STATE_CHANGE_PROPOSED",)
            requires_gate = False
        payload = PriorityIntentPayload(
            request_id=request.request_id,
            from_state=request.state,
            proposed_state=proposed_state,
            denial_codes=tuple(code.value for code in decision.denial_codes),
        )
        return proposal(
            owner=self.owner,
            incident_id=request.incident_id,
            incident_version=observation.incident_version,
            action=action,
            payload=payload,
            evidence=observation.evidence,
            reason_codes=reasons,
            requires_human_gate=requires_gate,
            config_version=observation.config_version,
        )
