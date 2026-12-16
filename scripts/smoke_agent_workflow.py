"""Offline viva smoke for the durable exactly-five-agent workflow.

The script uses a temporary SQLite database, project-authored synthetic state,
and no network/model call. It exercises every named agent through proposal,
deterministic safety evaluation, a role-correct human gate, durable command
authorization, and a separate idempotent orchestration commit.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from backend.app.agent_runtime import ProposalContext, ProposalParameters
from backend.app.agents.hospital import HospitalResponse
from backend.app.application.service import LastMileService
from backend.app.persistence.database import Database
from backend.app.persistence.models import (
    AgentDecisionRecord,
    AmbulanceRecord,
    AssignmentRecord,
    EventRecord,
    HospitalRecord,
    IncidentRecord,
    OutboxRecord,
    PriorityRequestRecord,
    ReservationRecord,
    RoutePlanRecord,
    SystemStateRecord,
    WorkflowCheckpointRecord,
    WorkflowCommandRecord,
    WorkflowTimerRecord,
)
from backend.app.settings import Settings
from backend.app.workflow import HumanRole


async def _run_step(
    service: LastMileService,
    *,
    incident_id: str,
    owner: str,
    version: int,
    role: HumanRole,
    now: datetime,
    parameters: ProposalParameters | None = None,
) -> tuple[int, dict[str, Any]]:
    proposal = await service.agent_runtime.propose_current(
        incident_id,
        owner,
        version,
        context=ProposalContext("offline-viva-supervisor", now),
        parameters=parameters,
    )
    if proposal["safety"]["allowed"] is not True:
        raise RuntimeError(f"{owner} safety denial: {proposal['safety']['reason_codes']}")
    gate = proposal.get("gate")
    if not isinstance(gate, dict) or gate.get("state") != "PENDING":
        raise RuntimeError(f"{owner} did not produce the expected human interrupt")
    approved = await service.agent_runtime.decide_gate(
        str(proposal["id"]),
        approve=True,
        actor_id="offline-viva-supervisor",
        actor_role=role,
        expected_incident_version=version,
        reason_code="FROZEN_SYNTHETIC_SMOKE_APPROVED",
        decided_at=now + timedelta(milliseconds=10),
    )
    command_id = approved.get("authorized_command_id")
    if not isinstance(command_id, str):
        raise RuntimeError(f"{owner} approval did not authorize a durable command")
    committed = await service.agent_runtime.commit_command(
        command_id,
        expected_incident_version=version,
        actor_id="offline-viva-supervisor",
        actor_role=role.value,
        reason_code="FROZEN_SYNTHETIC_SMOKE_COMMIT",
        committed_at=now + timedelta(milliseconds=20),
    )
    if committed["state"] != "COMMITTED":
        raise RuntimeError(f"{owner} command ended in {committed['state']}")
    replay = await service.agent_runtime.commit_command(
        command_id,
        expected_incident_version=version,
        actor_id="offline-viva-supervisor",
        actor_role=role.value,
        reason_code="FROZEN_SYNTHETIC_SMOKE_COMMIT",
        committed_at=now + timedelta(milliseconds=30),
    )
    if replay["record_version"] != committed["record_version"]:
        raise RuntimeError(f"{owner} duplicate commit was not idempotent")
    return version + 1, {
        "owner": owner,
        "decision_id": proposal["id"],
        "action": proposal["action"],
        "gate_kind": gate["kind"],
        "command_id": command_id,
        "resulting_incident_version": committed["resulting_incident_version"],
    }


async def run_smoke() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="last-mile-agent-smoke-") as temporary:
        root = Path(temporary)
        settings = Settings(
            _env_file=None,
            app_env="test",
            database_url=f"sqlite+aiosqlite:///{(root / 'workflow.sqlite3').as_posix()}",
            database_url_file=None,
            intake_llm_provider="ollama",
            intake_llm_allowed_providers=["ollama"],
            remote_llm_allowed=False,
            audio_quarantine_dir=root / "quarantine",
            audio_promoted_dir=root / "audio",
        )
        database = Database(settings)
        service = LastMileService(settings, database)
        await service.initialize()
        now = datetime.now(UTC)
        created = await service.create_incident(
            source_mode="text",
            scenario_id="sim-offline-five-agent-smoke",
            client_timezone="Asia/Kolkata",
            actor="offline-viva-supervisor",
        )
        incident_id = str(created["id"])
        ready = await service.add_text_input(
            incident_id,
            text="Synthetic caller at the fictional Central Market north gate.",
            expected_version=1,
            actor="offline-viva-supervisor",
        )
        version = int(ready["version"])
        async with database.sessions.begin() as session:
            incident = await session.get(IncidentRecord, incident_id)
            assert incident is not None
            incident.extraction = {
                "reported_problem_category": {
                    "value": "GENERAL_EMERGENCY",
                    "confidence": 0.95,
                },
                "operational_urgency": {"value": "P1", "confidence": 0.95},
                "location_phrase": {
                    "value": "fictional Central Market north gate",
                    "confidence": 0.95,
                },
                "missing_required_fields": [],
                "contradictions": [],
                "provenance": {
                    "selected_provider": "deterministic-smoke",
                    "provider_model": "none",
                    "provider_status": "SYNTHETIC_FIXTURE",
                },
            }
            incident.confirmed_intake = {
                "category": "GENERAL_EMERGENCY",
                "urgency": "P1",
                "location": {"candidate_id": "demo-landmark-central-market"},
            }
            incident.scene_latitude = 19.0117
            incident.scene_longitude = 72.8394

        steps: list[dict[str, Any]] = []
        version, result = await _run_step(
            service,
            incident_id=incident_id,
            owner="INTAKE",
            version=version,
            role=HumanRole.DISPATCHER,
            now=now + timedelta(seconds=1),
        )
        steps.append(result)
        version, result = await _run_step(
            service,
            incident_id=incident_id,
            owner="ALLOCATION",
            version=version,
            role=HumanRole.DISPATCHER,
            now=now + timedelta(seconds=2),
        )
        steps.append(result)

        async with database.sessions.begin() as session:
            incident = await session.get(IncidentRecord, incident_id)
            ambulance = await session.scalar(
                select(AmbulanceRecord).order_by(AmbulanceRecord.code).limit(1)
            )
            hospital = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            simulation = await session.get(SystemStateRecord, "simulation")
            assert incident is not None and ambulance is not None
            assert hospital is not None and simulation is not None
            assignment_id = str(uuid.uuid4())
            reservation_id = str(uuid.uuid4())
            route_id = str(uuid.uuid4())
            priority_id = str(uuid.uuid4())
            assignment = AssignmentRecord(
                id=assignment_id,
                incident_id=incident_id,
                ambulance_id=ambulance.id,
                hospital_id=hospital.id,
                state="EN_ROUTE_SCENE",
                acknowledged_at=now,
            )
            session.add(assignment)
            await session.flush()
            session.add_all(
                [
                    ReservationRecord(
                        id=reservation_id,
                        incident_id=incident_id,
                        hospital_id=hospital.id,
                        assignment_id=assignment_id,
                        state="PROPOSED",
                        resource_code="SIM_ED",
                        units=1,
                        expires_at=now + timedelta(minutes=10),
                    ),
                    RoutePlanRecord(
                        id=route_id,
                        incident_id=incident_id,
                        assignment_id=assignment_id,
                        leg="A",
                        version=1,
                        provider="SYNTHETIC_SMOKE_ROUTE",
                        geometry={"type": "LineString", "coordinates": []},
                        distance_m=1_000,
                        duration_s=300,
                        stale=False,
                        reason="FROZEN_SYNTHETIC_SMOKE",
                        network_hash="synthetic-smoke-network-v1",
                    ),
                    PriorityRequestRecord(
                        id=priority_id,
                        incident_id=incident_id,
                        assignment_id=assignment_id,
                        signal_code="SIM-SIGNAL-SMOKE-01",
                        state="REQUESTED",
                        policy_version="signal-priority-v1",
                        original_phase="SIM_RED",
                        requested_at=now,
                    ),
                ]
            )
            incident.active_assignment_id = assignment_id
            incident.active_reservation_id = reservation_id
            ambulance.status = "BUSY"
            ambulance.current_assignment_id = assignment_id
            ambulance.telemetry_at = now
            simulation.value = dict(simulation.value) | {
                "running": True,
                "controller_configured": True,
                "priority_enabled": True,
            }

        version, result = await _run_step(
            service,
            incident_id=incident_id,
            owner="HOSPITAL",
            version=version,
            role=HumanRole.DISPATCHER,
            now=now + timedelta(seconds=3),
            parameters=ProposalParameters(
                hospital_response=HospitalResponse.HOLD,
                proposed_hold_expiry=now + timedelta(minutes=5),
            ),
        )
        steps.append(result)
        version, result = await _run_step(
            service,
            incident_id=incident_id,
            owner="MOBILITY",
            version=version,
            role=HumanRole.CREW,
            now=now + timedelta(seconds=4),
        )
        steps.append(result)
        version, result = await _run_step(
            service,
            incident_id=incident_id,
            owner="TRAFFIC",
            version=version,
            role=HumanRole.DISPATCHER,
            now=now + timedelta(seconds=5),
            parameters=ProposalParameters(priority_request_id=priority_id),
        )
        steps.append(result)

        async with database.sessions() as session:
            owners = list(
                (
                    await session.scalars(
                        select(AgentDecisionRecord.owner).order_by(AgentDecisionRecord.created_at)
                    )
                ).all()
            )
            command_states = list(
                (
                    await session.scalars(
                        select(WorkflowCommandRecord.state).order_by(
                            WorkflowCommandRecord.created_at
                        )
                    )
                ).all()
            )
            checkpoint_states = list(
                (
                    await session.scalars(
                        select(WorkflowCheckpointRecord.status).order_by(
                            WorkflowCheckpointRecord.created_at
                        )
                    )
                ).all()
            )
            timer_states = list(
                (
                    await session.scalars(
                        select(WorkflowTimerRecord.state).order_by(WorkflowTimerRecord.created_at)
                    )
                ).all()
            )
            event_types = list(
                (
                    await session.scalars(
                        select(EventRecord.event_type)
                        .where(EventRecord.incident_id == incident_id)
                        .order_by(EventRecord.incident_sequence)
                    )
                ).all()
            )
            event_count = int(
                await session.scalar(
                    select(func.count()).select_from(EventRecord).where(
                        EventRecord.incident_id == incident_id
                    )
                )
                or 0
            )
            outbox_count = int(
                await session.scalar(select(func.count()).select_from(OutboxRecord)) or 0
            )
            final_incident = await session.get(IncidentRecord, incident_id)
            assert final_incident is not None

        expected_owners = ["INTAKE", "ALLOCATION", "HOSPITAL", "MOBILITY", "TRAFFIC"]
        if owners != expected_owners:
            raise RuntimeError(f"exactly-five owner trace mismatch: {owners}")
        if command_states != ["COMMITTED"] * 5 or checkpoint_states != ["ACTIVE"] * 5:
            raise RuntimeError("durable command/checkpoint terminal-state mismatch")
        if any(state != "CANCELLED" for state in timer_states):
            raise RuntimeError(f"a workflow timer remained live after commit: {timer_states}")
        if outbox_count != event_count:
            raise RuntimeError("every domain event must have one transactional outbox twin")
        await database.close()
        return {
            "status": "ok",
            "network_calls": 0,
            "decision_agent_count": len(owners),
            "owners": owners,
            "steps": steps,
            "final_incident_version": final_incident.version,
            "command_states": command_states,
            "checkpoint_states": checkpoint_states,
            "timer_states": timer_states,
            "event_count": event_count,
            "outbox_count": outbox_count,
            "event_types": event_types,
            "effect_scope": "ORCHESTRATION_STATE_ONLY",
            "external_actuator_performed": False,
        }


def main() -> None:
    print(json.dumps(asyncio.run(run_smoke()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
