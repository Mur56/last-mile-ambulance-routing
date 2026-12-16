"""Common immutable proposal envelope used by all five decision agents."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from typing import Generic, TypeVar

from ..domain.common import DomainValidationError, EvidenceRef, require_nonempty


class DecisionOwner(StrEnum):
    INTAKE = "INTAKE"
    ALLOCATION = "ALLOCATION"
    HOSPITAL = "HOSPITAL"
    MOBILITY = "MOBILITY"
    TRAFFIC = "TRAFFIC"


PayloadT_co = TypeVar("PayloadT_co", covariant=True)
PayloadT = TypeVar("PayloadT")


@dataclass(frozen=True, slots=True)
class ProposedAction(Generic[PayloadT_co]):
    """A recommendation only; it has no commit or external-effect method."""

    owner: DecisionOwner
    incident_id: str
    expected_incident_version: int
    action: str
    payload: PayloadT_co
    evidence: tuple[EvidenceRef, ...]
    reason_codes: tuple[str, ...]
    requires_human_gate: bool
    config_version: str
    idempotency_key: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "incident_id", require_nonempty(self.incident_id, "incident_id"))
        object.__setattr__(self, "action", require_nonempty(self.action, "action"))
        object.__setattr__(
            self, "config_version", require_nonempty(self.config_version, "config_version")
        )
        object.__setattr__(
            self, "idempotency_key", require_nonempty(self.idempotency_key, "idempotency_key")
        )
        if self.expected_incident_version < 0:
            raise DomainValidationError("expected_incident_version must be non-negative")
        if not self.evidence:
            raise DomainValidationError("agent proposals require evidence references")
        if not self.reason_codes:
            raise DomainValidationError("agent proposals require at least one reason code")
        if any(not code.strip() for code in self.reason_codes):
            raise DomainValidationError("reason codes must not be empty")


def deterministic_proposal_key(
    *,
    owner: DecisionOwner,
    incident_id: str,
    incident_version: int,
    action: str,
    config_version: str,
    evidence: tuple[EvidenceRef, ...],
) -> str:
    material = "|".join(
        (
            owner.value,
            incident_id,
            str(incident_version),
            action,
            config_version,
            *(f"{item.source_type}:{item.source_id}:{item.source_version}" for item in evidence),
        )
    )
    return f"proposal:{sha256(material.encode('utf-8')).hexdigest()}"


def proposal(
    *,
    owner: DecisionOwner,
    incident_id: str,
    incident_version: int,
    action: str,
    payload: PayloadT,
    evidence: tuple[EvidenceRef, ...],
    reason_codes: tuple[str, ...],
    requires_human_gate: bool,
    config_version: str,
) -> ProposedAction[PayloadT]:
    return ProposedAction(
        owner=owner,
        incident_id=incident_id,
        expected_incident_version=incident_version,
        action=action,
        payload=payload,
        evidence=evidence,
        reason_codes=reason_codes,
        requires_human_gate=requires_human_gate,
        config_version=config_version,
        idempotency_key=deterministic_proposal_key(
            owner=owner,
            incident_id=incident_id,
            incident_version=incident_version,
            action=action,
            config_version=config_version,
            evidence=evidence,
        ),
    )
