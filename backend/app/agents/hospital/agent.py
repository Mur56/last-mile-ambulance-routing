"""Agent 3: reservation negotiation and allowlisted readiness proposals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from ...domain.common import DomainValidationError, EvidenceRef, require_nonempty, require_utc
from ...domain.reservations import HospitalReservation, ReservationAction, ReservationState
from ..types import DecisionOwner, ProposedAction, proposal


class HospitalResponse(StrEnum):
    NONE = "NONE"
    HOLD = "HOLD"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"
    RENEW = "RENEW"


_PROHIBITED_READINESS_TERMS = frozenset(
    {
        "medication",
        "dosage",
        "dose",
        "blood product",
        "thrombolysis",
        "diagnosis",
        "treatment",
        "procedure",
    }
)


@dataclass(frozen=True, slots=True)
class ReadinessItem:
    item_code: str
    catalogue_version: str
    text: str
    adviser_approved: bool

    def __post_init__(self) -> None:
        for name in ("item_code", "catalogue_version", "text"):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        lowered = self.text.casefold()
        if any(term in lowered for term in _PROHIBITED_READINESS_TERMS):
            raise DomainValidationError("readiness item contains prohibited clinical content")
        if not self.adviser_approved:
            raise DomainValidationError("readiness item must come from an approved catalogue")


@dataclass(frozen=True, slots=True)
class HospitalObservation:
    incident_id: str
    incident_version: int
    reservation: HospitalReservation
    response: HospitalResponse
    response_reason_code: str | None
    proposed_hold_expiry: datetime | None
    alternative_hospital_ids: tuple[str, ...]
    approved_readiness_items: tuple[ReadinessItem, ...]
    now: datetime
    evidence: tuple[EvidenceRef, ...]
    config_version: str

    def __post_init__(self) -> None:
        require_nonempty(self.incident_id, "incident_id")
        require_nonempty(self.config_version, "config_version")
        if self.incident_version < 0:
            raise DomainValidationError("incident_version must be non-negative")
        if self.reservation.incident_id != self.incident_id:
            raise DomainValidationError("reservation belongs to another incident")
        if not self.evidence:
            raise DomainValidationError("hospital observation requires evidence")
        object.__setattr__(self, "now", require_utc(self.now, "now"))
        if self.proposed_hold_expiry is not None:
            object.__setattr__(
                self,
                "proposed_hold_expiry",
                require_utc(self.proposed_hold_expiry, "proposed_hold_expiry"),
            )


@dataclass(frozen=True, slots=True)
class ReservationIntentPayload:
    reservation_id: str
    action: ReservationAction | None
    target_hospital_id: str
    reason_code: str | None
    proposed_expiry: datetime | None
    next_alternative_id: str | None
    readiness_items: tuple[ReadinessItem, ...]


class HospitalNegotiationReadinessAgent:
    """Proposes lifecycle intents; never fabricates acceptance or clinical orders."""

    owner = DecisionOwner.HOSPITAL

    def propose(self, observation: HospitalObservation) -> ProposedAction[ReservationIntentPayload]:
        reservation = observation.reservation
        action: ReservationAction | None = None
        action_name = "reservation_waiting"
        reasons: tuple[str, ...] = ("AWAITING_HOSPITAL_RESPONSE",)
        requires_gate = False
        next_alternative: str | None = None
        readiness: tuple[ReadinessItem, ...] = ()

        if reservation.state in {
            ReservationState.REJECTED,
            ReservationState.EXPIRED,
            ReservationState.WITHDRAWN,
            ReservationState.RELEASED,
        }:
            if observation.alternative_hospital_ids:
                action_name = "try_next_destination_proposed"
                next_alternative = observation.alternative_hospital_ids[0]
                reasons = ("TERMINAL_RESERVATION_REPLAN",)
                requires_gate = True
            else:
                action_name = "manual_intervention_required"
                reasons = ("DESTINATION_ALTERNATIVES_EXHAUSTED",)
                requires_gate = True
        elif reservation.state in {
            ReservationState.PROPOSED,
            ReservationState.HELD,
        } and reservation.is_expired_at(observation.now):
            action = ReservationAction.EXPIRE
            action_name = "reservation_expiry_proposed"
            reasons = ("SERVER_TTL_ELAPSED",)
        elif reservation.state is ReservationState.PROPOSED:
            if observation.response is HospitalResponse.HOLD:
                if (
                    observation.proposed_hold_expiry is None
                    or observation.proposed_hold_expiry <= observation.now
                ):
                    action_name = "manual_intervention_required"
                    reasons = ("INVALID_HOLD_EXPIRY",)
                else:
                    action = ReservationAction.HOLD
                    action_name = "reservation_hold_proposed"
                    reasons = ("HOSPITAL_HOLD_RESPONSE",)
                requires_gate = True
            elif observation.response is HospitalResponse.REJECT:
                if observation.response_reason_code is None:
                    action_name = "manual_intervention_required"
                    reasons = ("REJECTION_REASON_REQUIRED",)
                else:
                    action = ReservationAction.REJECT
                    action_name = "reservation_rejection_proposed"
                    reasons = (observation.response_reason_code,)
                requires_gate = True
            elif observation.response is HospitalResponse.WITHDRAW:
                if observation.response_reason_code is None:
                    action_name = "manual_intervention_required"
                    reasons = ("WITHDRAWAL_REASON_REQUIRED",)
                else:
                    action = ReservationAction.WITHDRAW
                    action_name = "reservation_withdrawal_proposed"
                    reasons = (observation.response_reason_code,)
                requires_gate = True
            elif observation.response is HospitalResponse.ACCEPT:
                action_name = "manual_intervention_required"
                reasons = ("HOLD_REQUIRED_BEFORE_ACCEPTANCE",)
                requires_gate = True
        elif reservation.state is ReservationState.HELD:
            if observation.response is HospitalResponse.ACCEPT:
                action = ReservationAction.ACCEPT
                action_name = "reservation_acceptance_proposed"
                reasons = ("HOSPITAL_ACCEPT_RESPONSE",)
                requires_gate = True
            elif observation.response is HospitalResponse.REJECT:
                if observation.response_reason_code is None:
                    action_name = "manual_intervention_required"
                    reasons = ("REJECTION_REASON_REQUIRED",)
                else:
                    action = ReservationAction.REJECT
                    action_name = "reservation_rejection_proposed"
                    reasons = (observation.response_reason_code,)
                requires_gate = True
            elif observation.response is HospitalResponse.WITHDRAW:
                if observation.response_reason_code is None:
                    action_name = "manual_intervention_required"
                    reasons = ("WITHDRAWAL_REASON_REQUIRED",)
                else:
                    action = ReservationAction.WITHDRAW
                    action_name = "reservation_withdrawal_proposed"
                    reasons = (observation.response_reason_code,)
                requires_gate = True
            elif observation.response is HospitalResponse.RENEW:
                if (
                    observation.proposed_hold_expiry is None
                    or observation.proposed_hold_expiry <= reservation.expires_at
                ):
                    action_name = "manual_intervention_required"
                    reasons = ("INVALID_RENEWAL_EXPIRY",)
                else:
                    action = ReservationAction.RENEW
                    action_name = "reservation_renewal_proposed"
                    reasons = ("EXPLICIT_RENEWAL_RESPONSE",)
                requires_gate = True
        elif reservation.state is ReservationState.ACCEPTED:
            if observation.response is HospitalResponse.WITHDRAW:
                if observation.response_reason_code is None:
                    action_name = "manual_intervention_required"
                    reasons = ("WITHDRAWAL_REASON_REQUIRED",)
                else:
                    action = ReservationAction.WITHDRAW
                    action_name = "reservation_withdrawal_proposed"
                    reasons = (observation.response_reason_code,)
                requires_gate = True
            else:
                readiness = observation.approved_readiness_items
                action_name = "readiness_coordination_proposed"
                reasons = ("ACCEPTED_DESTINATION",)
                requires_gate = bool(readiness)

        payload = ReservationIntentPayload(
            reservation_id=reservation.reservation_id,
            action=action,
            target_hospital_id=reservation.hospital_id,
            reason_code=observation.response_reason_code,
            proposed_expiry=observation.proposed_hold_expiry,
            next_alternative_id=next_alternative,
            readiness_items=readiness,
        )
        return proposal(
            owner=self.owner,
            incident_id=observation.incident_id,
            incident_version=observation.incident_version,
            action=action_name,
            payload=payload,
            evidence=observation.evidence,
            reason_codes=reasons,
            requires_human_gate=requires_gate,
            config_version=observation.config_version,
        )
