"""Agent 1: deterministic review/clarification policy over extracted facts."""

from __future__ import annotations

from dataclasses import dataclass

from ...domain.common import DomainValidationError, EvidenceRef, require_nonempty
from ..types import DecisionOwner, ProposedAction, proposal


@dataclass(frozen=True, slots=True)
class FieldConfidence:
    field_name: str
    confidence: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "field_name", require_nonempty(self.field_name, "field_name"))
        if not 0.0 <= self.confidence <= 1.0:
            raise DomainValidationError("confidence must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class IntakeObservation:
    incident_id: str
    incident_version: int
    intake_revision: int
    has_nonempty_input: bool
    scenario_category: str | None
    urgency_band: str | None
    candidate_location_ids: tuple[str, ...]
    missing_critical_fields: tuple[str, ...]
    critical_contradictions: tuple[str, ...]
    field_confidences: tuple[FieldConfidence, ...]
    evidence: tuple[EvidenceRef, ...]
    config_version: str
    provider_provenance: str

    def __post_init__(self) -> None:
        require_nonempty(self.incident_id, "incident_id")
        require_nonempty(self.config_version, "config_version")
        if self.incident_version < 0 or self.intake_revision < 0:
            raise DomainValidationError("versions must be non-negative")
        require_nonempty(self.provider_provenance, "provider_provenance")
        if not self.evidence:
            raise DomainValidationError("intake observation requires evidence")
        if any(not candidate.strip() for candidate in self.candidate_location_ids):
            raise DomainValidationError("candidate location IDs must not be empty")


@dataclass(frozen=True, slots=True)
class IntakeProposalPayload:
    intake_revision: int
    scenario_category: str | None
    urgency_band: str | None
    candidate_location_ids: tuple[str, ...]
    unresolved_fields: tuple[str, ...]
    contradictions: tuple[str, ...]
    field_confidences: tuple[FieldConfidence, ...]
    provider_provenance: str


class IntakeUncertaintyAgent:
    """Produces a reviewable proposal; never confirms facts or diagnoses."""

    owner = DecisionOwner.INTAKE

    def propose(self, observation: IntakeObservation) -> ProposedAction[IntakeProposalPayload]:
        payload = IntakeProposalPayload(
            intake_revision=observation.intake_revision,
            scenario_category=observation.scenario_category,
            urgency_band=observation.urgency_band,
            candidate_location_ids=observation.candidate_location_ids,
            unresolved_fields=observation.missing_critical_fields,
            contradictions=observation.critical_contradictions,
            field_confidences=observation.field_confidences,
            provider_provenance=observation.provider_provenance,
        )
        reasons: tuple[str, ...]
        if not observation.has_nonempty_input:
            action = "manual_intervention_required"
            reasons = ("EMPTY_OR_UNAVAILABLE_INPUT",)
        else:
            reasons_list = list(observation.missing_critical_fields)
            reasons_list.extend(observation.critical_contradictions)
            if not observation.candidate_location_ids:
                reasons_list.append("UNRESOLVED_LOCATION")
            if observation.scenario_category is None:
                reasons_list.append("UNKNOWN_CATEGORY")
            if observation.urgency_band is None:
                reasons_list.append("UNKNOWN_URGENCY")
            if reasons_list:
                action = "clarification_required"
                reasons = tuple(dict.fromkeys(reasons_list))
            else:
                action = "intake_assessment_proposed"
                reasons = ("REVIEW_REQUIRED",)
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
