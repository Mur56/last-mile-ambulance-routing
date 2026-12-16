"""Persistence boundary for proposal-only agents and version-bound human gates."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..agent_prompts import PromptCatalog
from ..agents.types import DecisionOwner, ProposedAction
from ..application.errors import ApplicationError, version_conflict
from ..domain.common import (
    AuthorizationRequired,
    EvidenceRef,
    IllegalTransition,
    VersionConflict,
)
from ..operational_metrics import observe_agent_proposal, observe_human_gate
from ..persistence.database import Database
from ..persistence.events import append_domain_event
from ..persistence.models import (
    AgentDecisionRecord,
    AssignmentRecord,
    HumanDecisionRecord,
    IncidentRecord,
    ReservationRecord,
    SystemStateRecord,
    WorkflowCheckpointRecord,
    WorkflowCommandRecord,
    WorkflowTimerRecord,
)
from ..settings import Settings
from ..workflow import (
    CommandIntent,
    DeterministicSafetyKernel,
    GateState,
    HumanGateDecision,
    HumanGateKind,
    HumanGateRequest,
    HumanRole,
    SafetyContext,
    SafetyEvaluation,
    WorkflowCoordinator,
    WorkflowState,
    WorkflowStatus,
    decide_human_gate,
)
from .observations import OperationalObservationBuilder, ProposalParameters
from .registry import AgentObservation, FiveAgentRegistry
from .serialization import require_json_object, sha256_json, to_json_value

_RUNTIME_VERSION = "five-agent-durable-runtime-v2"


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class ProposalContext:
    requested_by: str
    requested_at: datetime

    def __post_init__(self) -> None:
        if not self.requested_by.strip():
            raise ValueError("requested_by must not be empty")
        if self.requested_at.tzinfo is None:
            raise ValueError("requested_at must be timezone-aware")


class AgentRuntimeService:
    """Durable proposal, safety, human-gate, and command lifecycle for five agents."""

    def __init__(
        self,
        settings: Settings,
        database: Database,
        registry: FiveAgentRegistry | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.registry = registry or FiveAgentRegistry()
        self.prompt_catalog = PromptCatalog()
        self.coordinator = WorkflowCoordinator()
        self.safety_kernel = DeterministicSafetyKernel()
        self.observations = OperationalObservationBuilder(config_version=settings.app_version)

    def manifest(self) -> dict[str, object]:
        prompt_artifacts = [
            {
                "agent": template.provenance.agent.value,
                "version": template.provenance.version,
                "template_sha256": template.provenance.template_sha256,
                "relative_path": template.provenance.relative_path,
                "executed_by_model": False,
            }
            for template in self.prompt_catalog.load_all()
        ]
        return self.registry.manifest() | {
            "runtime_version": _RUNTIME_VERSION,
            "human_gate_state_persisted": True,
            "approved_proposals_auto_execute": False,
            "safety_kernel": self.safety_kernel.policy_version,
            "durable_workflow_checkpoints": True,
            "durable_authorized_commands": True,
            "durable_gate_and_command_timers": True,
            "separate_command_commit_required": True,
            "decision_policy": "DETERMINISTIC_TYPED_POLICY",
            "prompt_artifacts": prompt_artifacts,
            "generative_model_boundary": "INTAKE_EXTRACTION_TOOL_ONLY",
            "command_effect_scope": "ORCHESTRATION_STATE_ONLY",
        }

    async def propose_current(
        self,
        incident_id: str,
        owner: str,
        expected_incident_version: int,
        *,
        context: ProposalContext,
        parameters: ProposalParameters | None = None,
    ) -> dict[str, Any]:
        from ..agents.types import DecisionOwner

        try:
            decision_owner = DecisionOwner(owner.upper())
        except ValueError as exc:
            raise ApplicationError(
                "UNKNOWN_AGENT_OWNER",
                "owner must be one of INTAKE, ALLOCATION, HOSPITAL, MOBILITY, or TRAFFIC.",
                status_code=422,
            ) from exc
        async with self.database.sessions() as session:
            incident = await session.get(IncidentRecord, incident_id)
            if incident is None:
                raise ApplicationError(
                    "INCIDENT_NOT_FOUND", "The requested incident was not found.", status_code=404
                )
            if incident.version != expected_incident_version:
                raise version_conflict(incident.version)
            observation = await self.observations.build(
                session,
                incident,
                decision_owner,
                now=context.requested_at,
                parameters=parameters or ProposalParameters(),
            )
        return await self.propose(observation, context=context)

    async def propose(
        self,
        observation: AgentObservation,
        *,
        context: ProposalContext,
    ) -> dict[str, Any]:
        proposal_started = perf_counter()
        proposed = self.registry.propose(observation)
        agent_name = self.registry.agent_name_for(observation)
        prompt = self.prompt_catalog.load(agent_name)
        prompt_provenance = prompt.provenance
        effective_config_version = (
            f"{proposed.config_version}:policy-prompt-{prompt_provenance.template_sha256[:12]}"
        )
        now = context.requested_at.astimezone(UTC)
        payload = require_json_object(proposed.payload)
        evidence_values = [require_json_object(item) for item in proposed.evidence]
        observation_value = require_json_object(observation)
        proposal_value = {
            "owner": proposed.owner.value,
            "incident_id": proposed.incident_id,
            "incident_version": proposed.expected_incident_version,
            "action": proposed.action,
            "payload": payload,
            "evidence": evidence_values,
            "reason_codes": list(proposed.reason_codes),
            "requires_human_gate": proposed.requires_human_gate,
            "config_version": effective_config_version,
            "policy_prompt_sha256": prompt_provenance.template_sha256,
            "proposal_key": proposed.idempotency_key,
        }
        proposal_digest = sha256_json(proposal_value)
        proposal_key_material = {
            "agent_key": proposed.idempotency_key,
            "content": proposal_digest,
        }
        runtime_proposal_key = f"proposal:{sha256_json(proposal_key_material)}"
        provenance: dict[str, Any] = {
            "runtime_version": _RUNTIME_VERSION,
            "agent_class": agent_name,
            "agent_idempotency_key": proposed.idempotency_key,
            "observation_type": type(observation).__name__,
            "observation_sha256": sha256_json(observation_value),
            "proposal_sha256": proposal_digest,
            "generated_at": to_json_value(now),
            "generated_by": context.requested_by,
            "proposal_only": True,
            "hidden_reasoning_persisted": False,
            "operational_actuator_access": False,
            "decision_policy": "DETERMINISTIC_TYPED_POLICY",
            "prompt_artifact": {
                "version": prompt_provenance.version,
                "template_sha256": prompt_provenance.template_sha256,
                "relative_path": prompt_provenance.relative_path,
                "executed_by_model": False,
            },
        }
        record: AgentDecisionRecord
        try:
            async with self.database.sessions.begin() as session:
                current = await session.get(
                    IncidentRecord, proposed.incident_id, with_for_update=True
                )
                if current is None:
                    raise ApplicationError(
                        "INCIDENT_NOT_FOUND",
                        "The proposal references an incident that does not exist.",
                        status_code=404,
                    )
                if current.version != proposed.expected_incident_version:
                    raise version_conflict(current.version)
                existing = await session.scalar(
                    select(AgentDecisionRecord).where(
                        AgentDecisionRecord.proposal_key == runtime_proposal_key
                    )
                )
                if existing is not None:
                    result = self._replay_or_conflict(existing, proposal_digest)
                    observe_agent_proposal(
                        agent=agent_name,
                        outcome="replay",
                        duration_seconds=perf_counter() - proposal_started,
                    )
                    return result
                safety = await self._evaluate_safety(session, current, proposed, now=now)
                coordination = self.coordinator.consider(
                    WorkflowState(proposed.incident_id, proposed.expected_incident_version),
                    proposed,
                    safety.verdict,
                    now=now,
                )
                interrupt = coordination.interrupt
                gate_id = interrupt.gate_id if interrupt else None
                if not safety.verdict.allowed:
                    execution_state = "SAFETY_BLOCKED"
                elif interrupt is not None:
                    execution_state = "WAITING_HUMAN"
                elif coordination.command is not None:
                    execution_state = "COMMAND_AUTHORIZED_AWAITING_COMMIT"
                else:
                    execution_state = "OBSERVATION_RECORDED_NO_COMMAND"
                safety_value = self._safety_value(safety)
                record = AgentDecisionRecord(
                    id=str(uuid.uuid4()),
                    incident_id=proposed.incident_id,
                    incident_version=proposed.expected_incident_version,
                    owner=proposed.owner.value,
                    agent_name=agent_name,
                    action=proposed.action,
                    proposal_key=runtime_proposal_key,
                    payload=payload,
                    evidence=evidence_values,
                    reason_codes=list(proposed.reason_codes),
                    requires_human_gate=proposed.requires_human_gate,
                    config_version=effective_config_version,
                    provenance=provenance
                    | {
                        "coordinator_status": coordination.state.status.value,
                        "safety_evaluation": safety_value,
                        "command_intent_discarded": False,
                    },
                    requested_by=context.requested_by,
                    execution_state=execution_state,
                    safety_allowed=safety.verdict.allowed,
                    safety_policy_version=safety.policy_version,
                    safety_reason_codes=list(safety.verdict.reason_codes),
                    safety_evaluated_at=safety.evaluated_at,
                    gate_id=gate_id,
                    gate_kind=interrupt.kind.value if interrupt else None,
                    gate_state=interrupt.state.value if interrupt else "NOT_REQUIRED",
                    gate_requested_at=interrupt.requested_at if interrupt else None,
                )
                session.add(record)
                await session.flush()

                checkpoint = self._new_checkpoint(record, coordination.state)
                if gate_id is not None:
                    checkpoint.pending_gate_id = gate_id
                session.add(checkpoint)
                await session.flush()

                command: WorkflowCommandRecord | None = None
                if coordination.command is not None:
                    command = self._new_authorized_command(
                        record,
                        checkpoint,
                        coordination.command,
                        safety_value,
                        authorized_by="safety-kernel:automatic",
                        authorized_at=now,
                    )
                    session.add(command)
                    await session.flush()
                    record.authorized_command_id = command.id
                    checkpoint.last_command_key = command.idempotency_key
                    checkpoint.state_sha256 = self._checkpoint_sha256(checkpoint)
                    session.add(
                        self._new_command_watchdog(record, checkpoint, command, now=now)
                    )
                elif interrupt is not None:
                    session.add(self._new_gate_timer(record, checkpoint, now=now))

                await append_domain_event(
                    session,
                    current,
                    "agent_proposal_recorded",
                    {
                        "decision_id": record.id,
                        "owner": record.owner,
                        "action": record.action,
                        "safety_allowed": record.safety_allowed,
                        "safety_policy_version": record.safety_policy_version,
                        "checkpoint_id": checkpoint.id,
                        "gate_id": record.gate_id,
                        "command_id": record.authorized_command_id,
                    },
                    context.requested_by,
                    aggregate_type="agent_decision",
                    aggregate_id=record.id,
                    aggregate_sequence=record.version,
                )
                if command is not None:
                    await self._append_command_authorized_event(
                        session, current, command, actor=context.requested_by
                    )
        except IntegrityError:
            async with self.database.sessions() as session:
                existing = await session.scalar(
                    select(AgentDecisionRecord).where(
                        AgentDecisionRecord.proposal_key == runtime_proposal_key
                    )
                )
            if existing is None:
                raise
            result = self._replay_or_conflict(existing, proposal_digest)
            observe_agent_proposal(
                agent=agent_name,
                outcome="replay",
                duration_seconds=perf_counter() - proposal_started,
            )
            return result
        result = self._record(record)
        observe_agent_proposal(
            agent=agent_name,
            outcome="success",
            duration_seconds=perf_counter() - proposal_started,
        )
        return result

    async def list_decisions(self, incident_id: str) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            if await session.get(IncidentRecord, incident_id) is None:
                raise ApplicationError(
                    "INCIDENT_NOT_FOUND", "The requested incident was not found.", status_code=404
                )
            rows = list(
                (
                    await session.scalars(
                        select(AgentDecisionRecord)
                        .where(AgentDecisionRecord.incident_id == incident_id)
                        .order_by(AgentDecisionRecord.created_at, AgentDecisionRecord.id)
                    )
                ).all()
            )
        return [self._record(row) for row in rows]

    async def get_decision(self, decision_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            row = await session.get(AgentDecisionRecord, decision_id)
            if row is None:
                raise ApplicationError(
                    "AGENT_DECISION_NOT_FOUND",
                    "The requested agent proposal was not found.",
                    status_code=404,
                )
            return self._record(row)

    async def list_commands(self, incident_id: str) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            if await session.get(IncidentRecord, incident_id) is None:
                raise ApplicationError(
                    "INCIDENT_NOT_FOUND", "The requested incident was not found.", status_code=404
                )
            rows = list(
                (
                    await session.scalars(
                        select(WorkflowCommandRecord)
                        .where(WorkflowCommandRecord.incident_id == incident_id)
                        .order_by(WorkflowCommandRecord.created_at, WorkflowCommandRecord.id)
                    )
                ).all()
            )
        return [self._command_record(row) for row in rows]

    async def get_command(self, command_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            row = await session.get(WorkflowCommandRecord, command_id)
            if row is None:
                raise ApplicationError(
                    "WORKFLOW_COMMAND_NOT_FOUND",
                    "The requested workflow command was not found.",
                    status_code=404,
                )
            return self._command_record(row)

    async def commit_command(
        self,
        command_id: str,
        *,
        expected_incident_version: int,
        actor_id: str,
        actor_role: str,
        reason_code: str,
        committed_at: datetime,
    ) -> dict[str, Any]:
        """Commit only the durable orchestration command; external actuators remain absent."""

        now = _as_utc(committed_at)
        async with self.database.sessions.begin() as session:
            command = await session.get(WorkflowCommandRecord, command_id, with_for_update=True)
            if command is None:
                raise ApplicationError(
                    "WORKFLOW_COMMAND_NOT_FOUND",
                    "The requested workflow command was not found.",
                    status_code=404,
                )
            if command.state == "COMMITTED":
                return self._command_record(command)
            if command.state not in {"AUTHORIZED", "RECOVERY_REQUIRED"}:
                raise ApplicationError(
                    "WORKFLOW_COMMAND_NOT_COMMITTABLE",
                    f"The workflow command is {command.state} and cannot be committed.",
                    status_code=409,
                )
            decision = await session.get(
                AgentDecisionRecord, command.decision_id, with_for_update=True
            )
            checkpoint = await session.get(
                WorkflowCheckpointRecord, command.checkpoint_id, with_for_update=True
            )
            incident = await session.get(
                IncidentRecord, command.incident_id, with_for_update=True
            )
            if decision is None or checkpoint is None or incident is None:
                raise ApplicationError(
                    "WORKFLOW_RECOVERY_RECORD_MISSING",
                    "A required decision, checkpoint, or incident record is missing.",
                    status_code=409,
                )
            if (
                expected_incident_version != command.expected_incident_version
                or incident.version != command.expected_incident_version
            ):
                command.state = "STALE"
                command.failure_code = "INCIDENT_VERSION_STALE"
                command.commit_attempt_count += 1
                command.version += 1
                decision.execution_state = "COMMAND_STALE_MANUAL_REVIEW"
                decision.version += 1
                self._mark_checkpoint_manual(
                    checkpoint, "INCIDENT_VERSION_STALE", resumed_at=now
                )
                await self._cancel_pending_timer(
                    session,
                    decision_id=decision.id,
                    timer_type="COMMAND_COMMIT_WATCHDOG",
                    now=now,
                )
                await append_domain_event(
                    session,
                    incident,
                    "agent_command_stale",
                    {
                        "command_id": command.id,
                        "decision_id": decision.id,
                        "expected_incident_version": command.expected_incident_version,
                        "current_incident_version": incident.version,
                    },
                    actor_id,
                    aggregate_type="workflow_command",
                    aggregate_id=command.id,
                    aggregate_sequence=command.version,
                )
                return self._command_record(command)

            proposed = self._proposal_from_record(decision)
            safety = await self._evaluate_safety(session, incident, proposed, now=now)
            decision.safety_allowed = safety.verdict.allowed
            decision.safety_policy_version = safety.policy_version
            decision.safety_reason_codes = list(safety.verdict.reason_codes)
            decision.safety_evaluated_at = safety.evaluated_at
            decision.provenance = dict(decision.provenance) | {
                "commit_safety_recheck": self._safety_value(safety)
            }
            command.commit_attempt_count += 1
            safety_codes: tuple[str, ...]
            if command.human_gate_id is not None and decision.gate_state != "APPROVED":
                safety_codes = ("SAFETY_APPROVED_GATE_MISSING",)
            else:
                safety_codes = safety.verdict.reason_codes
            if safety_codes:
                command.state = "SAFETY_BLOCKED"
                command.failure_code = safety_codes[0]
                command.version += 1
                decision.execution_state = "COMMAND_SAFETY_BLOCKED"
                decision.version += 1
                self._mark_checkpoint_manual(checkpoint, *safety_codes, resumed_at=now)
                await self._cancel_pending_timer(
                    session,
                    decision_id=decision.id,
                    timer_type="COMMAND_COMMIT_WATCHDOG",
                    now=now,
                )
                await append_domain_event(
                    session,
                    incident,
                    "agent_command_safety_blocked",
                    {
                        "command_id": command.id,
                        "decision_id": decision.id,
                        "reason_codes": list(safety_codes),
                        "safety_policy_version": safety.policy_version,
                    },
                    actor_id,
                    aggregate_type="workflow_command",
                    aggregate_id=command.id,
                    aggregate_sequence=command.version,
                )
                return self._command_record(command)

            incident.version += 1
            resulting_version = incident.version
            committed_state = self.coordinator.record_committed(
                self._workflow_state(checkpoint),
                command_key=command.idempotency_key,
                resulting_incident_version=resulting_version,
            )
            command.state = "COMMITTED"
            command.committed_at = now
            command.committed_by = actor_id
            command.commit_reason = reason_code
            command.resulting_incident_version = resulting_version
            command.result = {
                "effect_scope": "ORCHESTRATION_STATE_ONLY",
                "incident_workflow_version_advanced": True,
                "external_actuator_performed": False,
                "business_aggregate_transition_performed": False,
                "actor_role": actor_role,
            }
            command.failure_code = None
            command.version += 1
            decision.execution_state = "COMMAND_COMMITTED"
            decision.version += 1
            decision.provenance = dict(decision.provenance) | {
                "operational_mutation_performed": True,
                "operational_mutation_scope": "INCIDENT_WORKFLOW_VERSION_AND_EVENT",
                "external_actuator_performed": False,
                "command_commit_sha256": sha256_json(
                    {
                        "command_id": command.id,
                        "actor_id": actor_id,
                        "actor_role": actor_role,
                        "reason_code": reason_code,
                        "resulting_incident_version": resulting_version,
                        "committed_at": now,
                    }
                ),
            }
            self._apply_checkpoint_state(checkpoint, committed_state, resumed_at=now)
            await self._cancel_pending_timer(
                session,
                decision_id=decision.id,
                timer_type="COMMAND_COMMIT_WATCHDOG",
                now=now,
            )
            await append_domain_event(
                session,
                incident,
                "agent_command_committed",
                {
                    "command_id": command.id,
                    "decision_id": decision.id,
                    "owner": command.owner,
                    "command_type": command.command_type,
                    "resulting_incident_version": resulting_version,
                    "effect_scope": "ORCHESTRATION_STATE_ONLY",
                    "external_actuator_performed": False,
                },
                actor_id,
                aggregate_type="workflow_command",
                aggregate_id=command.id,
                aggregate_sequence=command.version,
            )
        return self._command_record(command)

    async def recover_due_work(
        self, *, now: datetime, limit: int | None = None
    ) -> dict[str, int]:
        """Claim due timers and converge them to safe, replayable states."""

        recovered_at = _as_utc(now)
        batch_size = min(limit or self.settings.agent_recovery_batch_size, 1_000)
        counts = {"gate_expired": 0, "command_recoverable": 0, "timer_cancelled": 0}
        async with self.database.sessions.begin() as session:
            timers = list(
                (
                    await session.scalars(
                        select(WorkflowTimerRecord)
                        .where(
                            WorkflowTimerRecord.state == "PENDING",
                            WorkflowTimerRecord.due_at <= recovered_at,
                        )
                        .order_by(WorkflowTimerRecord.due_at, WorkflowTimerRecord.id)
                        .limit(batch_size)
                        .with_for_update(skip_locked=True)
                    )
                ).all()
            )
            for timer in timers:
                decision = await session.get(
                    AgentDecisionRecord, timer.decision_id, with_for_update=True
                )
                checkpoint = await session.get(
                    WorkflowCheckpointRecord, timer.checkpoint_id, with_for_update=True
                )
                incident = await session.get(
                    IncidentRecord, timer.incident_id, with_for_update=True
                )
                if decision is None or checkpoint is None or incident is None:
                    timer.state = "CANCELLED"
                    timer.cancelled_at = recovered_at
                    timer.version += 1
                    counts["timer_cancelled"] += 1
                    continue
                if timer.timer_type == "HUMAN_GATE_EXPIRY" and decision.gate_state == "PENDING":
                    decision.gate_state = "EXPIRED"
                    decision.gate_decided_at = recovered_at
                    decision.gate_decided_by = "workflow-timer-worker"
                    decision.gate_decided_role = "SYSTEM_TIMER"
                    decision.gate_decision_reason = "HUMAN_GATE_TTL_ELAPSED"
                    decision.execution_state = "GATE_EXPIRED_MANUAL_REVIEW"
                    decision.version += 1
                    incident.version += 1
                    self._mark_checkpoint_manual(
                        checkpoint, "HUMAN_GATE_TTL_ELAPSED", resumed_at=recovered_at
                    )
                    timer.state = "FIRED"
                    timer.fired_at = recovered_at
                    timer.version += 1
                    await append_domain_event(
                        session,
                        incident,
                        "agent_gate_expired",
                        {
                            "decision_id": decision.id,
                            "gate_id": decision.gate_id,
                            "checkpoint_id": checkpoint.id,
                            "resulting_incident_version": incident.version,
                        },
                        "workflow-timer-worker",
                        aggregate_type="agent_decision",
                        aggregate_id=decision.id,
                        aggregate_sequence=decision.version,
                    )
                    counts["gate_expired"] += 1
                    continue
                if timer.timer_type == "COMMAND_COMMIT_WATCHDOG" and timer.command_id:
                    command = await session.get(
                        WorkflowCommandRecord, timer.command_id, with_for_update=True
                    )
                    if command is not None and command.state == "AUTHORIZED":
                        command.state = "RECOVERY_REQUIRED"
                        command.failure_code = "COMMAND_COMMIT_WATCHDOG_ELAPSED"
                        command.version += 1
                        decision.execution_state = "COMMAND_RECOVERY_REQUIRED"
                        decision.version += 1
                        checkpoint.resumed_at = recovered_at
                        checkpoint.version += 1
                        checkpoint.state_sha256 = self._checkpoint_sha256(checkpoint)
                        timer.state = "FIRED"
                        timer.fired_at = recovered_at
                        timer.version += 1
                        await append_domain_event(
                            session,
                            incident,
                            "agent_command_recovery_required",
                            {
                                "command_id": command.id,
                                "decision_id": decision.id,
                                "checkpoint_id": checkpoint.id,
                                "auto_execution": False,
                            },
                            "workflow-timer-worker",
                            aggregate_type="workflow_command",
                            aggregate_id=command.id,
                            aggregate_sequence=command.version,
                        )
                        counts["command_recoverable"] += 1
                        continue
                timer.state = "CANCELLED"
                timer.cancelled_at = recovered_at
                timer.version += 1
                counts["timer_cancelled"] += 1
        return counts

    async def decide_gate(
        self,
        decision_id: str,
        *,
        approve: bool,
        actor_id: str,
        actor_role: HumanRole,
        expected_incident_version: int,
        reason_code: str,
        decided_at: datetime,
    ) -> dict[str, Any]:
        now = _as_utc(decided_at)
        async with self.database.sessions.begin() as session:
            row = await session.get(AgentDecisionRecord, decision_id, with_for_update=True)
            if row is None:
                raise ApplicationError(
                    "AGENT_DECISION_NOT_FOUND",
                    "The requested agent proposal was not found.",
                    status_code=404,
                )
            incident = await session.get(IncidentRecord, row.incident_id, with_for_update=True)
            if incident is None:
                raise ApplicationError(
                    "INCIDENT_NOT_FOUND", "The proposal incident was not found.", status_code=404
                )
            if incident.version != expected_incident_version:
                raise version_conflict(incident.version)
            target_state = "APPROVED" if approve else "REJECTED"
            if row.gate_id is None or row.gate_kind is None or row.gate_requested_at is None:
                raise ApplicationError(
                    "AGENT_GATE_NOT_REQUIRED",
                    "This proposal has no human gate to decide.",
                )
            if row.gate_state != "PENDING":
                if (
                    row.gate_state == target_state
                    and row.gate_decided_by == actor_id
                    and row.gate_decision_reason == reason_code
                ):
                    return self._record(row)
                raise ApplicationError(
                    "AGENT_GATE_ALREADY_DECIDED",
                    "The proposal gate already has a terminal decision.",
                )
            checkpoint = await session.scalar(
                select(WorkflowCheckpointRecord)
                .where(WorkflowCheckpointRecord.decision_id == row.id)
                .with_for_update()
            )
            if checkpoint is None:
                raise ApplicationError(
                    "WORKFLOW_CHECKPOINT_MISSING",
                    "The durable workflow checkpoint is missing; manual recovery is required.",
                    status_code=409,
                )
            proposed = self._proposal_from_record(row)
            safety = await self._evaluate_safety(session, incident, proposed, now=now)
            request = HumanGateRequest(
                gate_id=row.gate_id,
                incident_id=row.incident_id,
                expected_incident_version=row.incident_version,
                kind=HumanGateKind(row.gate_kind),
                proposal_idempotency_key=str(row.provenance["agent_idempotency_key"]),
                proposed_action=row.action,
                state=self._gate_state(row.gate_state),
                requested_at=_as_utc(row.gate_requested_at),
            )
            decision = HumanGateDecision(
                approve=approve,
                actor_id=actor_id,
                actor_role=actor_role,
                expected_incident_version=expected_incident_version,
                decided_at=now,
                reason_code=reason_code,
            )
            try:
                coordination = self.coordinator.resume_after_gate(
                    self._workflow_state(checkpoint),
                    proposed,
                    request,
                    decision,
                    safety.verdict,
                    current_incident_version=incident.version,
                )
                decided = decide_human_gate(
                    request,
                    decision,
                    current_incident_version=incident.version,
                )
            except AuthorizationRequired as exc:
                raise ApplicationError(
                    "AGENT_GATE_ROLE_FORBIDDEN", str(exc), status_code=403
                ) from exc
            except VersionConflict as exc:
                raise version_conflict(incident.version) from exc
            except IllegalTransition as exc:
                raise ApplicationError("AGENT_GATE_STATE_CONFLICT", str(exc)) from exc

            row.gate_state = decided.state.value
            row.gate_decided_at = decided.decided_at
            row.gate_decided_by = decided.decided_by
            row.gate_decided_role = decided.decided_role.value if decided.decided_role else None
            row.gate_decision_reason = decided.decision_reason
            if not approve:
                row.execution_state = "HUMAN_REJECTED"
            elif not safety.verdict.allowed:
                row.execution_state = "SAFETY_BLOCKED_AFTER_GATE"
            else:
                row.execution_state = "COMMAND_AUTHORIZED_AWAITING_COMMIT"
            row.safety_allowed = safety.verdict.allowed
            row.safety_policy_version = safety.policy_version
            row.safety_reason_codes = list(safety.verdict.reason_codes)
            row.safety_evaluated_at = safety.evaluated_at
            row.version += 1
            safety_value = self._safety_value(safety)
            row.provenance = dict(row.provenance) | {
                "gate_decision_sha256": sha256_json(
                    {
                        "approve": approve,
                        "actor_id": actor_id,
                        "actor_role": actor_role.value,
                        "expected_incident_version": expected_incident_version,
                        "reason_code": reason_code,
                        "decided_at": now,
                    }
                ),
                "gate_safety_recheck": safety_value,
                "operational_mutation_performed": False,
            }
            self._apply_checkpoint_state(checkpoint, coordination.state, resumed_at=now)
            await self._cancel_pending_timer(
                session, decision_id=row.id, timer_type="HUMAN_GATE_EXPIRY", now=now
            )

            command: WorkflowCommandRecord | None = None
            if coordination.command is not None:
                command = self._new_authorized_command(
                    row,
                    checkpoint,
                    coordination.command,
                    safety_value,
                    authorized_by=actor_id,
                    authorized_at=now,
                )
                session.add(command)
                await session.flush()
                row.authorized_command_id = command.id
                checkpoint.last_command_key = command.idempotency_key
                checkpoint.state_sha256 = self._checkpoint_sha256(checkpoint)
                session.add(self._new_command_watchdog(row, checkpoint, command, now=now))

            session.add(
                HumanDecisionRecord(
                    id=str(uuid.uuid4()),
                    incident_id=row.incident_id,
                    decision_type=f"AGENT_GATE:{row.gate_kind}",
                    proposed_payload_hash=str(row.provenance["proposal_sha256"]),
                    choice=target_state,
                    reason_code=reason_code,
                    actor=actor_id,
                    actor_role=actor_role.value,
                )
            )
            await append_domain_event(
                session,
                incident,
                "agent_gate_decided",
                {
                    "decision_id": row.id,
                    "gate_id": row.gate_id,
                    "gate_kind": row.gate_kind,
                    "decision": target_state,
                    "safety_allowed": safety.verdict.allowed,
                    "command_id": row.authorized_command_id,
                },
                actor_id,
                aggregate_type="agent_decision",
                aggregate_id=row.id,
                aggregate_sequence=row.version,
            )
            if command is not None:
                await self._append_command_authorized_event(
                    session, incident, command, actor=actor_id
                )
        observe_human_gate(
            gate=row.gate_kind or "unknown_gate",
            decision="approved" if approve else "rejected",
        )
        return self._record(row)

    async def _evaluate_safety(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        proposed: ProposedAction[object],
        *,
        now: datetime,
    ) -> SafetyEvaluation:
        assignment = (
            await session.get(AssignmentRecord, incident.active_assignment_id)
            if incident.active_assignment_id
            else None
        )
        reservation = (
            await session.get(ReservationRecord, incident.active_reservation_id)
            if incident.active_reservation_id
            else None
        )
        simulation = await session.get(SystemStateRecord, "simulation")
        simulation_value = (
            dict(simulation.value)
            if simulation is not None and isinstance(simulation.value, dict)
            else {}
        )
        context = SafetyContext(
            incident_id=incident.id,
            incident_version=incident.version,
            incident_status=incident.status,
            has_nonempty_input=bool(incident.text_input and incident.text_input.strip()),
            intake_revision=incident.intake_revision,
            scene_confirmed=bool(
                incident.confirmed_intake
                and incident.scene_latitude is not None
                and incident.scene_longitude is not None
            ),
            active_assignment_id=incident.active_assignment_id,
            assignment_state=assignment.state if assignment is not None else None,
            assignment_acknowledged=bool(
                assignment is not None and assignment.acknowledged_at is not None
            ),
            active_reservation_id=incident.active_reservation_id,
            reservation_state=reservation.state if reservation is not None else None,
            reservation_expires_at=(
                _as_utc(reservation.expires_at) if reservation is not None else None
            ),
            simulation_running=simulation_value.get("running") is True,
            simulation_controller_configured=(
                simulation_value.get("controller_configured") is True
            ),
            simulation_priority_enabled=simulation_value.get("priority_enabled") is True,
        )
        return self.safety_kernel.evaluate(proposed, context, evaluated_at=now)

    @staticmethod
    def _safety_value(safety: SafetyEvaluation) -> dict[str, Any]:
        value: dict[str, Any] = {
            "allowed": safety.verdict.allowed,
            "reason_codes": list(safety.verdict.reason_codes),
            "passed_checks": list(safety.passed_checks),
            "policy_version": safety.policy_version,
            "evaluated_at": to_json_value(safety.evaluated_at),
        }
        value["evaluation_sha256"] = sha256_json(value)
        return value

    @staticmethod
    def _new_checkpoint(
        decision: AgentDecisionRecord, state: WorkflowState
    ) -> WorkflowCheckpointRecord:
        checkpoint = WorkflowCheckpointRecord(
            id=str(uuid.uuid4()),
            thread_id=decision.incident_id,
            incident_id=decision.incident_id,
            decision_id=decision.id,
            owner=decision.owner,
            node=f"agent:{decision.owner.lower()}",
            incident_version=state.incident_version,
            status=state.status.value,
            pending_gate_id=state.pending_gate_id,
            last_proposal_key=state.last_proposal_key,
            last_command_key=state.last_command_key,
            failure_codes=list(state.failure_codes),
            state_sha256="pending",
        )
        checkpoint.state_sha256 = AgentRuntimeService._checkpoint_sha256(checkpoint)
        return checkpoint

    @staticmethod
    def _checkpoint_sha256(checkpoint: WorkflowCheckpointRecord) -> str:
        return sha256_json(
            {
                "thread_id": checkpoint.thread_id,
                "incident_id": checkpoint.incident_id,
                "decision_id": checkpoint.decision_id,
                "owner": checkpoint.owner,
                "node": checkpoint.node,
                "incident_version": checkpoint.incident_version,
                "status": checkpoint.status,
                "pending_gate_id": checkpoint.pending_gate_id,
                "last_proposal_key": checkpoint.last_proposal_key,
                "last_command_key": checkpoint.last_command_key,
                "failure_codes": checkpoint.failure_codes,
            }
        )

    @staticmethod
    def _workflow_state(checkpoint: WorkflowCheckpointRecord) -> WorkflowState:
        return WorkflowState(
            incident_id=checkpoint.incident_id,
            incident_version=checkpoint.incident_version,
            status=WorkflowStatus(checkpoint.status),
            pending_gate_id=checkpoint.pending_gate_id,
            last_proposal_key=checkpoint.last_proposal_key,
            last_command_key=checkpoint.last_command_key,
            failure_codes=tuple(checkpoint.failure_codes),
        )

    @staticmethod
    def _apply_checkpoint_state(
        checkpoint: WorkflowCheckpointRecord,
        state: WorkflowState,
        *,
        resumed_at: datetime,
    ) -> None:
        checkpoint.incident_version = state.incident_version
        checkpoint.status = state.status.value
        checkpoint.pending_gate_id = state.pending_gate_id
        checkpoint.last_proposal_key = state.last_proposal_key
        checkpoint.last_command_key = state.last_command_key
        checkpoint.failure_codes = list(state.failure_codes)
        checkpoint.resumed_at = resumed_at
        checkpoint.version += 1
        checkpoint.state_sha256 = AgentRuntimeService._checkpoint_sha256(checkpoint)

    @staticmethod
    def _mark_checkpoint_manual(
        checkpoint: WorkflowCheckpointRecord,
        *reason_codes: str,
        resumed_at: datetime,
    ) -> None:
        checkpoint.status = WorkflowStatus.MANUAL_REVIEW.value
        checkpoint.pending_gate_id = None
        checkpoint.failure_codes = list(reason_codes) or ["WORKFLOW_RECOVERY_REQUIRED"]
        checkpoint.resumed_at = resumed_at
        checkpoint.version += 1
        checkpoint.state_sha256 = AgentRuntimeService._checkpoint_sha256(checkpoint)

    @staticmethod
    def _new_authorized_command(
        decision: AgentDecisionRecord,
        checkpoint: WorkflowCheckpointRecord,
        intent: CommandIntent,
        safety_value: dict[str, Any],
        *,
        authorized_by: str,
        authorized_at: datetime,
    ) -> WorkflowCommandRecord:
        command_material = {
            "decision_id": decision.id,
            "intent": intent.idempotency_key,
        }
        command_key = f"command:{sha256_json(command_material)}"
        return WorkflowCommandRecord(
            id=str(uuid.uuid4()),
            incident_id=decision.incident_id,
            decision_id=decision.id,
            checkpoint_id=checkpoint.id,
            owner=intent.owner.value,
            command_type=intent.command_type,
            idempotency_key=command_key,
            expected_incident_version=intent.expected_incident_version,
            payload=require_json_object(intent.payload),
            evidence=[require_json_object(item) for item in intent.evidence],
            human_gate_id=intent.human_gate_id,
            state="AUTHORIZED",
            safety_policy_version=str(safety_value["policy_version"]),
            safety_evaluation_sha256=str(safety_value["evaluation_sha256"]),
            authorized_at=authorized_at,
            authorized_by=authorized_by,
            commit_attempt_count=0,
        )

    def _new_gate_timer(
        self,
        decision: AgentDecisionRecord,
        checkpoint: WorkflowCheckpointRecord,
        *,
        now: datetime,
    ) -> WorkflowTimerRecord:
        return WorkflowTimerRecord(
            id=str(uuid.uuid4()),
            incident_id=decision.incident_id,
            decision_id=decision.id,
            checkpoint_id=checkpoint.id,
            command_id=None,
            timer_type="HUMAN_GATE_EXPIRY",
            dedupe_key=f"gate-expiry:{decision.id}",
            payload={"gate_id": decision.gate_id, "auto_approve": False},
            due_at=now + timedelta(seconds=self.settings.agent_gate_timeout_s),
            state="PENDING",
        )

    def _new_command_watchdog(
        self,
        decision: AgentDecisionRecord,
        checkpoint: WorkflowCheckpointRecord,
        command: WorkflowCommandRecord,
        *,
        now: datetime,
    ) -> WorkflowTimerRecord:
        return WorkflowTimerRecord(
            id=str(uuid.uuid4()),
            incident_id=decision.incident_id,
            decision_id=decision.id,
            checkpoint_id=checkpoint.id,
            command_id=command.id,
            timer_type="COMMAND_COMMIT_WATCHDOG",
            dedupe_key=f"command-watchdog:{command.id}",
            payload={"command_id": command.id, "auto_execute": False},
            due_at=now + timedelta(seconds=self.settings.agent_command_watchdog_s),
            state="PENDING",
        )

    @staticmethod
    async def _cancel_pending_timer(
        session: AsyncSession,
        *,
        decision_id: str,
        timer_type: str,
        now: datetime,
    ) -> None:
        timers = list(
            (
                await session.scalars(
                    select(WorkflowTimerRecord)
                    .where(
                        WorkflowTimerRecord.decision_id == decision_id,
                        WorkflowTimerRecord.timer_type == timer_type,
                        WorkflowTimerRecord.state == "PENDING",
                    )
                    .with_for_update()
                )
            ).all()
        )
        for timer in timers:
            timer.state = "CANCELLED"
            timer.cancelled_at = now
            timer.version += 1

    @staticmethod
    async def _append_command_authorized_event(
        session: AsyncSession,
        incident: IncidentRecord,
        command: WorkflowCommandRecord,
        *,
        actor: str,
    ) -> None:
        await append_domain_event(
            session,
            incident,
            "agent_command_authorized",
            {
                "command_id": command.id,
                "decision_id": command.decision_id,
                "owner": command.owner,
                "command_type": command.command_type,
                "human_gate_id": command.human_gate_id,
                "auto_execute": False,
            },
            actor,
            aggregate_type="workflow_command",
            aggregate_id=command.id,
            aggregate_sequence=command.version,
        )

    @staticmethod
    def _proposal_from_record(row: AgentDecisionRecord) -> ProposedAction[object]:
        evidence: list[EvidenceRef] = []
        for item in row.evidence:
            observed = item.get("observed_at")
            if not isinstance(observed, str):
                raise ApplicationError(
                    "WORKFLOW_EVIDENCE_INVALID",
                    "Persisted proposal evidence is missing its observation time.",
                    status_code=409,
                )
            evidence.append(
                EvidenceRef(
                    source_type=str(item["source_type"]),
                    source_id=str(item["source_id"]),
                    source_version=int(item["source_version"]),
                    observed_at=datetime.fromisoformat(observed.replace("Z", "+00:00")),
                    digest=(str(item["digest"]) if item.get("digest") is not None else None),
                )
            )
        return ProposedAction(
            owner=DecisionOwner(row.owner),
            incident_id=row.incident_id,
            expected_incident_version=row.incident_version,
            action=row.action,
            payload=dict(row.payload),
            evidence=tuple(evidence),
            reason_codes=tuple(row.reason_codes),
            requires_human_gate=row.requires_human_gate,
            config_version=row.config_version,
            idempotency_key=str(row.provenance["agent_idempotency_key"]),
        )

    @staticmethod
    def _command_record(row: WorkflowCommandRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "decision_id": row.decision_id,
            "checkpoint_id": row.checkpoint_id,
            "owner": row.owner,
            "command_type": row.command_type,
            "idempotency_key": row.idempotency_key,
            "expected_incident_version": row.expected_incident_version,
            "payload": row.payload,
            "evidence": row.evidence,
            "human_gate_id": row.human_gate_id,
            "state": row.state,
            "safety_policy_version": row.safety_policy_version,
            "safety_evaluation_sha256": row.safety_evaluation_sha256,
            "authorized_at": to_json_value(row.authorized_at),
            "authorized_by": row.authorized_by,
            "commit_attempt_count": row.commit_attempt_count,
            "committed_at": to_json_value(row.committed_at),
            "committed_by": row.committed_by,
            "commit_reason": row.commit_reason,
            "resulting_incident_version": row.resulting_incident_version,
            "result": row.result,
            "failure_code": row.failure_code,
            "record_version": row.version,
            "created_at": to_json_value(row.created_at),
            "updated_at": to_json_value(row.updated_at),
        }

    @staticmethod
    def _gate_state(value: str) -> GateState:
        return GateState(value)

    @classmethod
    def _replay_or_conflict(cls, row: AgentDecisionRecord, proposal_digest: str) -> dict[str, Any]:
        if row.provenance.get("proposal_sha256") != proposal_digest:
            raise ApplicationError(
                "AGENT_PROPOSAL_KEY_COLLISION",
                "The deterministic proposal key matched different proposal content.",
                status_code=409,
            )
        return cls._record(row)

    @staticmethod
    def _record(row: AgentDecisionRecord) -> dict[str, Any]:
        gate = None
        if row.gate_id is not None:
            gate = {
                "id": row.gate_id,
                "kind": row.gate_kind,
                "state": row.gate_state,
                "requested_at": to_json_value(row.gate_requested_at),
                "decided_at": to_json_value(row.gate_decided_at),
                "decided_by": row.gate_decided_by,
                "decided_role": row.gate_decided_role,
                "decision_reason": row.gate_decision_reason,
            }
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "incident_version": row.incident_version,
            "owner": row.owner,
            "agent_name": row.agent_name,
            "action": row.action,
            "proposal_key": row.proposal_key,
            "payload": row.payload,
            "evidence": row.evidence,
            "reason_codes": row.reason_codes,
            "requires_human_gate": row.requires_human_gate,
            "config_version": row.config_version,
            "provenance": row.provenance,
            "requested_by": row.requested_by,
            "execution_state": row.execution_state,
            "safety": {
                "allowed": row.safety_allowed,
                "policy_version": row.safety_policy_version,
                "reason_codes": row.safety_reason_codes,
                "evaluated_at": to_json_value(row.safety_evaluated_at),
            },
            "gate": gate,
            "authorized_command_id": row.authorized_command_id,
            "record_version": row.version,
            "created_at": to_json_value(row.created_at),
            "updated_at": to_json_value(row.updated_at),
            "execution_contract": {
                "proposal_only": True,
                "approved_proposals_auto_execute": False,
                "separate_command_commit_required": True,
                "command_authorized": row.authorized_command_id is not None,
                "command_committed": row.execution_state == "COMMAND_COMMITTED",
                "orchestration_state_committed": row.execution_state == "COMMAND_COMMITTED",
                "dispatch_committed": False,
                "hospital_action_committed": False,
                "route_activated": False,
                "signal_actuated": False,
            },
        }
