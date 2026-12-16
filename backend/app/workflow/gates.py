"""Authenticated, version-bound human interrupt records."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from hashlib import sha256

from ..agents.types import ProposedAction
from ..domain.common import (
    AuthorizationRequired,
    DomainValidationError,
    IllegalTransition,
    VersionConflict,
    require_nonempty,
    require_utc,
)


class HumanRole(StrEnum):
    DISPATCHER = "DISPATCHER"
    HOSPITAL_COORDINATOR = "HOSPITAL_COORDINATOR"
    CREW = "CREW"
    EXPERIMENT_SUPERVISOR = "EXPERIMENT_SUPERVISOR"


class HumanGateKind(StrEnum):
    INTAKE_CONFIRMATION = "INTAKE_CONFIRMATION"
    DISPATCH_APPROVAL = "DISPATCH_APPROVAL"
    DESTINATION_DECISION = "DESTINATION_DECISION"
    READINESS_ACKNOWLEDGEMENT = "READINESS_ACKNOWLEDGEMENT"
    CREW_ROUTE_ACKNOWLEDGEMENT = "CREW_ROUTE_ACKNOWLEDGEMENT"
    TRANSPORT_AUTHORIZATION = "TRANSPORT_AUTHORIZATION"
    SIGNAL_PRIORITY_POLICY = "SIGNAL_PRIORITY_POLICY"
    CANCEL_OR_CLOSE = "CANCEL_OR_CLOSE"
    MANUAL_RESOLUTION = "MANUAL_RESOLUTION"


class GateState(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


_ALLOWED_ROLES: dict[HumanGateKind, frozenset[HumanRole]] = {
    HumanGateKind.INTAKE_CONFIRMATION: frozenset({HumanRole.DISPATCHER}),
    HumanGateKind.DISPATCH_APPROVAL: frozenset({HumanRole.DISPATCHER}),
    HumanGateKind.DESTINATION_DECISION: frozenset(
        {HumanRole.HOSPITAL_COORDINATOR, HumanRole.DISPATCHER}
    ),
    HumanGateKind.READINESS_ACKNOWLEDGEMENT: frozenset({HumanRole.HOSPITAL_COORDINATOR}),
    HumanGateKind.CREW_ROUTE_ACKNOWLEDGEMENT: frozenset({HumanRole.CREW}),
    HumanGateKind.TRANSPORT_AUTHORIZATION: frozenset({HumanRole.CREW, HumanRole.DISPATCHER}),
    HumanGateKind.SIGNAL_PRIORITY_POLICY: frozenset(
        {HumanRole.EXPERIMENT_SUPERVISOR, HumanRole.DISPATCHER}
    ),
    HumanGateKind.CANCEL_OR_CLOSE: frozenset({HumanRole.DISPATCHER}),
    HumanGateKind.MANUAL_RESOLUTION: frozenset({HumanRole.DISPATCHER}),
}


@dataclass(frozen=True, slots=True)
class HumanGateRequest:
    gate_id: str
    incident_id: str
    expected_incident_version: int
    kind: HumanGateKind
    proposal_idempotency_key: str
    proposed_action: str
    state: GateState
    requested_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    decided_role: HumanRole | None = None
    decision_reason: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "gate_id",
            "incident_id",
            "proposal_idempotency_key",
            "proposed_action",
        ):
            object.__setattr__(self, name, require_nonempty(getattr(self, name), name))
        if self.expected_incident_version < 0:
            raise DomainValidationError("expected incident version must be non-negative")
        object.__setattr__(self, "requested_at", require_utc(self.requested_at, "requested_at"))
        if self.decided_at is not None:
            object.__setattr__(self, "decided_at", require_utc(self.decided_at, "decided_at"))
        if self.state is GateState.PENDING:
            if any(
                value is not None
                for value in (
                    self.decided_at,
                    self.decided_by,
                    self.decided_role,
                    self.decision_reason,
                )
            ):
                raise DomainValidationError("pending gate cannot contain a decision")
        elif self.decided_at is None or self.decided_by is None or self.decided_role is None:
            raise DomainValidationError("terminal gate requires decision identity and time")


@dataclass(frozen=True, slots=True)
class HumanGateDecision:
    approve: bool
    actor_id: str
    actor_role: HumanRole
    expected_incident_version: int
    decided_at: datetime
    reason_code: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "actor_id", require_nonempty(self.actor_id, "actor_id"))
        object.__setattr__(self, "reason_code", require_nonempty(self.reason_code, "reason_code"))
        object.__setattr__(self, "decided_at", require_utc(self.decided_at, "decided_at"))


def open_human_gate(
    proposed: ProposedAction[object], kind: HumanGateKind, requested_at: datetime
) -> HumanGateRequest:
    if not proposed.requires_human_gate:
        raise IllegalTransition("proposal does not require a human gate")
    material = f"{proposed.idempotency_key}|{kind.value}"
    gate_id = f"gate:{sha256(material.encode('utf-8')).hexdigest()}"
    return HumanGateRequest(
        gate_id=gate_id,
        incident_id=proposed.incident_id,
        expected_incident_version=proposed.expected_incident_version,
        kind=kind,
        proposal_idempotency_key=proposed.idempotency_key,
        proposed_action=proposed.action,
        state=GateState.PENDING,
        requested_at=requested_at,
    )


def decide_human_gate(
    request: HumanGateRequest,
    decision: HumanGateDecision,
    *,
    current_incident_version: int,
) -> HumanGateRequest:
    if request.state is not GateState.PENDING:
        raise IllegalTransition("human gate has already been decided")
    if current_incident_version != request.expected_incident_version:
        raise VersionConflict("incident changed while awaiting human input")
    if decision.expected_incident_version != current_incident_version:
        raise VersionConflict("human decision used a stale incident version")
    if decision.actor_role not in _ALLOWED_ROLES[request.kind]:
        raise AuthorizationRequired(
            f"{decision.actor_role.value} cannot decide {request.kind.value}"
        )
    return replace(
        request,
        state=GateState.APPROVED if decision.approve else GateState.REJECTED,
        decided_at=decision.decided_at,
        decided_by=decision.actor_id,
        decided_role=decision.actor_role,
        decision_reason=decision.reason_code,
    )
