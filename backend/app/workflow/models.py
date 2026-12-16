"""Compact workflow/checkpoint records; business aggregates stay authoritative."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..agents.types import DecisionOwner
from ..domain.common import DomainValidationError, EvidenceRef, require_nonempty
from .gates import HumanGateRequest


class WorkflowStatus(StrEnum):
    ACTIVE = "ACTIVE"
    WAITING_HUMAN = "WAITING_HUMAN"
    READY_TO_COMMIT = "READY_TO_COMMIT"
    WAITING_EXTERNAL = "WAITING_EXTERNAL"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    COMPENSATING = "COMPENSATING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class CancellationStep(StrEnum):
    STOP_NEW_PROPOSALS = "STOP_NEW_PROPOSALS"
    RELEASE_ASSIGNMENT = "RELEASE_ASSIGNMENT"
    RELEASE_RESERVATION = "RELEASE_RESERVATION"
    CANCEL_ROUTES = "CANCEL_ROUTES"
    RESTORE_SIGNAL_CONTROLLER = "RESTORE_SIGNAL_CONTROLLER"
    NOTIFY_ROLES = "NOTIFY_ROLES"
    VERIFY_COMPENSATION = "VERIFY_COMPENSATION"


CANCELLATION_ORDER = tuple(CancellationStep)


@dataclass(frozen=True, slots=True)
class WorkflowState:
    incident_id: str
    incident_version: int
    status: WorkflowStatus = WorkflowStatus.ACTIVE
    pending_gate_id: str | None = None
    last_proposal_key: str | None = None
    last_command_key: str | None = None
    failure_codes: tuple[str, ...] = ()
    completed_cancellation_steps: tuple[CancellationStep, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "incident_id", require_nonempty(self.incident_id, "incident_id"))
        if self.incident_version < 0:
            raise DomainValidationError("incident version must be non-negative")
        if self.status is WorkflowStatus.WAITING_HUMAN and self.pending_gate_id is None:
            raise DomainValidationError("WAITING_HUMAN requires a pending gate")
        if self.status is not WorkflowStatus.WAITING_HUMAN and self.pending_gate_id is not None:
            raise DomainValidationError("pending gate is valid only while WAITING_HUMAN")
        expected_prefix = CANCELLATION_ORDER[: len(self.completed_cancellation_steps)]
        if self.completed_cancellation_steps != expected_prefix:
            raise DomainValidationError("cancellation steps must be recorded in declared order")


@dataclass(frozen=True, slots=True)
class SafetyVerdict:
    allowed: bool
    reason_codes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.allowed and self.reason_codes:
            raise DomainValidationError("allowed safety verdict cannot contain denial codes")
        if not self.allowed and not self.reason_codes:
            raise DomainValidationError("denied safety verdict requires reason codes")


@dataclass(frozen=True, slots=True)
class CommandIntent:
    command_type: str
    incident_id: str
    expected_incident_version: int
    idempotency_key: str
    owner: DecisionOwner
    payload: object
    evidence: tuple[EvidenceRef, ...]
    human_gate_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("command_type", "incident_id", "idempotency_key"):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))


@dataclass(frozen=True, slots=True)
class CoordinationResult:
    state: WorkflowState
    command: CommandIntent | None = None
    interrupt: HumanGateRequest | None = None
    reason_codes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.command is not None and self.interrupt is not None:
            raise DomainValidationError("coordination cannot command and interrupt simultaneously")
