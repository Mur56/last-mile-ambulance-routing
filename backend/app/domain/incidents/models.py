"""Incident aggregate and authoritative lifecycle states."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from ..common import DomainValidationError, TransitionRecord, require_nonempty, require_utc


class IncidentState(StrEnum):
    DRAFT = "DRAFT"
    INPUT_RECEIVED = "INPUT_RECEIVED"
    TRANSCRIBING = "TRANSCRIBING"
    MANUAL_INPUT_REQUIRED = "MANUAL_INPUT_REQUIRED"
    INTAKE_PROPOSED = "INTAKE_PROPOSED"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    INTAKE_CONFIRMED = "INTAKE_CONFIRMED"
    ALLOCATION_PLANNING = "ALLOCATION_PLANNING"
    DISPATCH_APPROVAL_REQUIRED = "DISPATCH_APPROVAL_REQUIRED"
    MANUAL_ALLOCATION_REQUIRED = "MANUAL_ALLOCATION_REQUIRED"
    AMBULANCE_RESERVED = "AMBULANCE_RESERVED"
    AWAITING_DRIVER_ACK = "AWAITING_DRIVER_ACK"
    EN_ROUTE_TO_SCENE = "EN_ROUTE_TO_SCENE"
    AT_SCENE = "AT_SCENE"
    DESTINATION_REQUIRED = "DESTINATION_REQUIRED"
    READY_FOR_TRANSPORT = "READY_FOR_TRANSPORT"
    TRANSPORTING = "TRANSPORTING"
    ARRIVED_HOSPITAL = "ARRIVED_HOSPITAL"
    MANUAL_INTERVENTION = "MANUAL_INTERVENTION"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELLED = "CANCELLED"
    CLOSED = "CLOSED"


TERMINAL_INCIDENT_STATES = frozenset({IncidentState.CANCELLED, IncidentState.CLOSED})


@dataclass(frozen=True, slots=True)
class Incident:
    incident_id: str
    state: IncidentState = IncidentState.DRAFT
    version: int = 0
    resume_state: IncidentState | None = None
    last_transition_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "incident_id", require_nonempty(self.incident_id, "incident_id"))
        if self.version < 0:
            raise DomainValidationError("incident version must be non-negative")
        if self.last_transition_at is not None:
            object.__setattr__(
                self,
                "last_transition_at",
                require_utc(self.last_transition_at, "last_transition_at"),
            )
        if self.state is IncidentState.MANUAL_INTERVENTION and self.resume_state is None:
            raise DomainValidationError("manual intervention requires an exact resume_state")
        if self.state is not IncidentState.MANUAL_INTERVENTION and self.resume_state is not None:
            raise DomainValidationError("resume_state is only valid during manual intervention")

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_INCIDENT_STATES

    def _apply(
        self,
        target: IncidentState,
        *,
        actor_id: str,
        reason_code: str,
        occurred_at: datetime,
        resume_state: IncidentState | None,
    ) -> tuple[Incident, TransitionRecord]:
        """Internal mutation hook used only by the transition command handler."""

        next_version = self.version + 1
        next_incident = replace(
            self,
            state=target,
            version=next_version,
            resume_state=resume_state,
            last_transition_at=occurred_at,
        )
        record = TransitionRecord(
            aggregate_id=self.incident_id,
            from_state=self.state.value,
            to_state=target.value,
            actor_id=actor_id,
            reason_code=reason_code,
            occurred_at=occurred_at,
            resulting_version=next_version,
        )
        return next_incident, record
