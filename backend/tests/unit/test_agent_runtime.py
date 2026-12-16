from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from sqlalchemy import func, select

from backend.app.agent_runtime import (
    AgentObservation,
    AgentRuntimeService,
    FiveAgentRegistry,
    ProposalContext,
    ProposalParameters,
)
from backend.app.agent_runtime.observations import OperationalObservationBuilder
from backend.app.agents.allocation import (
    AllocationObservation,
    NormalizedPairMetrics,
    ObjectiveWeights,
    PairObservation,
)
from backend.app.agents.hospital import HospitalObservation, HospitalResponse
from backend.app.agents.intake import IntakeObservation
from backend.app.agents.mobility import MobilityObservation
from backend.app.agents.traffic import TrafficObservation
from backend.app.agents.types import DecisionOwner
from backend.app.application.errors import ApplicationError
from backend.app.domain.reservations import create_proposal
from backend.app.domain.routing import RerouteAssessment, RerouteReason, RouteLeg
from backend.app.domain.signals import (
    PriorityEligibility,
    PriorityRequest,
    PriorityState,
    SignalPriorityPolicy,
)
from backend.app.persistence.database import Database
from backend.app.persistence.models import (
    AgentDecisionRecord,
    AmbulanceRecord,
    AssignmentRecord,
    HospitalRecord,
    HumanDecisionRecord,
    IncidentRecord,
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
from backend.tests.unit.fixtures import NOW, ambulance, evidence, hospital


class AgentRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self._temporary_directory.name, "agent-runtime.sqlite3")
        settings = Settings(
            _env_file=None,
            app_env="test",
            database_url=f"sqlite+aiosqlite:///{database_path.as_posix()}",
            database_url_file=None,
            intake_llm_provider="ollama",
            intake_llm_allowed_providers=["ollama"],
            remote_llm_allowed=False,
        )
        self.database = Database(settings)
        await self.database.initialize()
        self.runtime = AgentRuntimeService(settings, self.database)
        self.incident_id = "00000000-0000-0000-0000-000000000101"
        async with self.database.sessions.begin() as session:
            session.add(
                IncidentRecord(
                    id=self.incident_id,
                    public_reference="LMM-AGENT-TEST",
                    status="INTAKE_READY",
                    source_mode="text",
                    scenario_id="sim-agent-runtime",
                    client_timezone="Asia/Kolkata",
                    intake_revision=1,
                    text_input="Synthetic incident near a fictional Mumbai landmark.",
                )
            )

    async def asyncTearDown(self) -> None:
        await self.database.close()
        self._temporary_directory.cleanup()

    def _observations(self) -> list[AgentObservation]:
        pair = PairObservation(
            ambulance(),
            hospital(),
            "BAY",
            1,
            frozenset({"ALS"}),
            frozenset({"TRAUMA_RECEIVING"}),
            True,
            True,
            False,
            NormalizedPairMetrics(0.2, 0.3, 0.0, 0.2, 0.1, 0.1, 0.05, 0.05),
            (evidence("allocation-pair"),),
        )
        reservation = create_proposal(
            reservation_id="reservation-proposal",
            incident_id=self.incident_id,
            hospital_id="hospital-1",
            resource_code="BAY",
            units=1,
            expires_at=NOW + timedelta(minutes=7),
            now=NOW,
        )
        request = PriorityRequest(
            "priority-1",
            self.incident_id,
            "assignment-1",
            "amb-1",
            "signal-1",
            "northbound",
            1,
            "policy-v1",
            PriorityState.REQUESTED,
            NOW,
        )
        return [
            IntakeObservation(
                self.incident_id,
                1,
                1,
                True,
                "GENERAL_EMERGENCY",
                "P2",
                (),
                (),
                (),
                (),
                (evidence("intake"),),
                "intake-v1",
                "DETERMINISTIC_BASELINE:test",
            ),
            AllocationObservation(
                self.incident_id,
                1,
                True,
                True,
                NOW,
                timedelta(minutes=5),
                timedelta(minutes=5),
                (pair,),
                ObjectiveWeights(0.3, 0.25, 0.15, 0.1, 0.05, 0.1, 0.03, 0.02),
                "allocation-policy-v1",
                "allocation-v1",
                (evidence("scene"),),
            ),
            HospitalObservation(
                self.incident_id,
                1,
                reservation,
                HospitalResponse.NONE,
                None,
                None,
                (),
                (),
                NOW,
                (evidence("hospital"),),
                "hospital-v1",
            ),
            MobilityObservation(
                self.incident_id,
                1,
                "assignment-1",
                RouteLeg.TO_SCENE,
                True,
                False,
                False,
                False,
                RerouteAssessment(False, RerouteReason.NONE, False),
                1,
                (evidence("route"),),
                "mobility-v1",
            ),
            TrafficObservation(
                1,
                request,
                PriorityEligibility(
                    True,
                    False,
                    True,
                    True,
                    True,
                    1,
                    True,
                    False,
                    True,
                    0.0,
                    0.0,
                    10.0,
                    20.0,
                ),
                SignalPriorityPolicy("policy-v1"),
                (evidence("traffic"),),
                "traffic-v1",
            ),
        ]

    async def test_exactly_five_agents_persist_bounded_proposals(self) -> None:
        manifest = self.runtime.manifest()
        self.assertEqual(manifest["decision_agent_count"], 5)
        self.assertEqual(len(FiveAgentRegistry().owners), 5)
        self.assertTrue(manifest["proposal_only"])
        self.assertFalse(manifest["operational_actuators_exposed"])
        self.assertFalse(manifest["approved_proposals_auto_execute"])
        self.assertEqual(manifest["decision_policy"], "DETERMINISTIC_TYPED_POLICY")
        self.assertEqual(manifest["generative_model_boundary"], "INTAKE_EXTRACTION_TOOL_ONLY")
        self.assertEqual(len(manifest["prompt_artifacts"]), 5)

        context = ProposalContext("test-dispatcher", NOW)
        decisions = [
            await self.runtime.propose(observation, context=context)
            for observation in self._observations()
        ]
        self.assertEqual(
            {item["owner"] for item in decisions},
            {"INTAKE", "ALLOCATION", "HOSPITAL", "MOBILITY", "TRAFFIC"},
        )
        self.assertEqual(len({item["agent_name"] for item in decisions}), 5)
        for item in decisions:
            self.assertTrue(item["provenance"]["proposal_only"])
            self.assertFalse(item["provenance"]["hidden_reasoning_persisted"])
            self.assertFalse(item["provenance"]["operational_actuator_access"])
            self.assertEqual(
                item["provenance"]["decision_policy"], "DETERMINISTIC_TYPED_POLICY"
            )
            self.assertFalse(item["provenance"]["prompt_artifact"]["executed_by_model"])
            self.assertEqual(len(item["provenance"]["prompt_artifact"]["template_sha256"]), 64)
            self.assertIn(":policy-prompt-", item["config_version"])
            self.assertEqual(item["record_version"], 1)

        replay = await self.runtime.propose(self._observations()[0], context=context)
        self.assertEqual(replay["id"], decisions[0]["id"])
        async with self.database.sessions() as session:
            count = await session.scalar(select(func.count()).select_from(AgentDecisionRecord))
        self.assertEqual(count, 5)

    async def test_gate_approval_authorizes_separate_audited_command_commit(self) -> None:
        proposal = await self.runtime.propose(
            self._observations()[0],
            context=ProposalContext("test-dispatcher", NOW),
        )
        self.assertEqual(proposal["gate"]["state"], "PENDING")

        async with self.database.sessions() as session:
            before = await session.get(IncidentRecord, self.incident_id)
            assert before is not None
            before_state = (before.status, before.version, before.active_assignment_id)

        approved = await self.runtime.decide_gate(
            str(proposal["id"]),
            approve=True,
            actor_id="test-dispatcher",
            actor_role=HumanRole.DISPATCHER,
            expected_incident_version=1,
            reason_code="SYNTHETIC_EVIDENCE_REVIEWED",
            decided_at=NOW + timedelta(seconds=1),
        )
        self.assertEqual(approved["gate"]["state"], "APPROVED")
        self.assertEqual(approved["execution_state"], "COMMAND_AUTHORIZED_AWAITING_COMMIT")
        self.assertTrue(approved["safety"]["allowed"])
        self.assertIsNotNone(approved["authorized_command_id"])
        self.assertFalse(approved["provenance"]["operational_mutation_performed"])
        contract = approved["execution_contract"]
        self.assertTrue(contract["proposal_only"])
        self.assertTrue(contract["command_authorized"])
        self.assertFalse(contract["command_committed"])

        async with self.database.sessions() as session:
            incident = await session.get(IncidentRecord, self.incident_id)
            assert incident is not None
            self.assertEqual(
                (incident.status, incident.version, incident.active_assignment_id),
                before_state,
            )
            for model in (
                AssignmentRecord,
                ReservationRecord,
                RoutePlanRecord,
                PriorityRequestRecord,
            ):
                count = await session.scalar(select(func.count()).select_from(model))
                self.assertEqual(count, 0)
            human_count = await session.scalar(
                select(func.count()).select_from(HumanDecisionRecord)
            )
            self.assertEqual(human_count, 1)
            command = await session.scalar(select(WorkflowCommandRecord))
            checkpoint = await session.scalar(select(WorkflowCheckpointRecord))
            pending_timer = await session.scalar(
                select(WorkflowTimerRecord).where(WorkflowTimerRecord.state == "PENDING")
            )
            assert command is not None and checkpoint is not None and pending_timer is not None
            self.assertEqual(command.state, "AUTHORIZED")
            self.assertEqual(checkpoint.status, "READY_TO_COMMIT")
            self.assertEqual(pending_timer.timer_type, "COMMAND_COMMIT_WATCHDOG")

        committed = await self.runtime.commit_command(
            str(approved["authorized_command_id"]),
            expected_incident_version=1,
            actor_id="test-dispatcher",
            actor_role="dispatcher",
            reason_code="AUTHORIZED_SYNTHETIC_WORKFLOW_COMMIT",
            committed_at=NOW + timedelta(seconds=2),
        )
        self.assertEqual(committed["state"], "COMMITTED")
        self.assertEqual(committed["resulting_incident_version"], 2)
        self.assertEqual(committed["result"]["effect_scope"], "ORCHESTRATION_STATE_ONLY")
        self.assertFalse(committed["result"]["external_actuator_performed"])
        replay = await self.runtime.commit_command(
            str(approved["authorized_command_id"]),
            expected_incident_version=1,
            actor_id="test-dispatcher",
            actor_role="dispatcher",
            reason_code="AUTHORIZED_SYNTHETIC_WORKFLOW_COMMIT",
            committed_at=NOW + timedelta(seconds=3),
        )
        self.assertEqual(replay["record_version"], committed["record_version"])
        async with self.database.sessions() as session:
            incident = await session.get(IncidentRecord, self.incident_id)
            decision = await session.get(AgentDecisionRecord, str(proposal["id"]))
            checkpoint = await session.scalar(select(WorkflowCheckpointRecord))
            timer = await session.scalar(select(WorkflowTimerRecord))
            assert incident is not None and decision is not None
            assert checkpoint is not None and timer is not None
            self.assertEqual(incident.version, 2)
            self.assertEqual(decision.execution_state, "COMMAND_COMMITTED")
            self.assertEqual(checkpoint.status, "ACTIVE")
            self.assertEqual(timer.state, "CANCELLED")

    async def test_gate_rejects_wrong_human_role(self) -> None:
        proposal = await self.runtime.propose(
            self._observations()[0],
            context=ProposalContext("test-dispatcher", NOW),
        )
        with self.assertRaises(ApplicationError) as captured:
            await self.runtime.decide_gate(
                str(proposal["id"]),
                approve=True,
                actor_id="test-crew",
                actor_role=HumanRole.CREW,
                expected_incident_version=1,
                reason_code="WRONG_ROLE",
                decided_at=NOW + timedelta(seconds=1),
            )
        self.assertEqual(captured.exception.code, "AGENT_GATE_ROLE_FORBIDDEN")

    async def test_safety_kernel_blocks_traffic_clearance_without_controller(self) -> None:
        proposal = await self.runtime.propose(
            self._observations()[4],
            context=ProposalContext("test-dispatcher", NOW),
        )
        self.assertFalse(proposal["safety"]["allowed"])
        self.assertIn(
            "SAFETY_SIMULATION_CONTROLLER_UNAVAILABLE",
            proposal["safety"]["reason_codes"],
        )
        self.assertEqual(proposal["execution_state"], "SAFETY_BLOCKED")
        self.assertIsNone(proposal["gate"])
        self.assertIsNone(proposal["authorized_command_id"])
        async with self.database.sessions() as session:
            checkpoint = await session.scalar(select(WorkflowCheckpointRecord))
            command_count = await session.scalar(
                select(func.count()).select_from(WorkflowCommandRecord)
            )
            assert checkpoint is not None
            self.assertEqual(checkpoint.status, "MANUAL_REVIEW")
            self.assertEqual(command_count, 0)

    async def test_command_watchdog_recovers_after_runtime_recreation(self) -> None:
        proposal = await self.runtime.propose(
            self._observations()[0],
            context=ProposalContext("test-dispatcher", NOW),
        )
        approved = await self.runtime.decide_gate(
            str(proposal["id"]),
            approve=True,
            actor_id="test-dispatcher",
            actor_role=HumanRole.DISPATCHER,
            expected_incident_version=1,
            reason_code="SYNTHETIC_EVIDENCE_REVIEWED",
            decided_at=NOW + timedelta(seconds=1),
        )
        command_id = str(approved["authorized_command_id"])
        restarted = AgentRuntimeService(self.runtime.settings, self.database)
        recovered = await restarted.recover_due_work(now=NOW + timedelta(minutes=3))
        self.assertEqual(recovered["command_recoverable"], 1)
        command = await restarted.get_command(command_id)
        self.assertEqual(command["state"], "RECOVERY_REQUIRED")
        committed = await restarted.commit_command(
            command_id,
            expected_incident_version=1,
            actor_id="test-dispatcher",
            actor_role="dispatcher",
            reason_code="RECOVERED_AFTER_SYNTHETIC_RESTART",
            committed_at=NOW + timedelta(minutes=3, seconds=1),
        )
        self.assertEqual(committed["state"], "COMMITTED")
        repeated = await restarted.recover_due_work(now=NOW + timedelta(minutes=4))
        self.assertEqual(repeated["command_recoverable"], 0)

    async def test_gate_expiry_enters_manual_review_and_invalidates_stale_decision(self) -> None:
        proposal = await self.runtime.propose(
            self._observations()[0],
            context=ProposalContext("test-dispatcher", NOW),
        )
        restarted = AgentRuntimeService(self.runtime.settings, self.database)
        recovered = await restarted.recover_due_work(now=NOW + timedelta(minutes=16))
        self.assertEqual(recovered["gate_expired"], 1)
        expired = await restarted.get_decision(str(proposal["id"]))
        self.assertEqual(expired["gate"]["state"], "EXPIRED")
        self.assertEqual(expired["execution_state"], "GATE_EXPIRED_MANUAL_REVIEW")
        with self.assertRaises(ApplicationError) as stale:
            await restarted.decide_gate(
                str(proposal["id"]),
                approve=True,
                actor_id="test-dispatcher",
                actor_role=HumanRole.DISPATCHER,
                expected_incident_version=1,
                reason_code="TOO_LATE",
                decided_at=NOW + timedelta(minutes=16, seconds=1),
            )
        self.assertEqual(stale.exception.code, "RESOURCE_VERSION_CONFLICT")
        async with self.database.sessions() as session:
            incident = await session.get(IncidentRecord, self.incident_id)
            checkpoint = await session.scalar(select(WorkflowCheckpointRecord))
            assert incident is not None and checkpoint is not None
            self.assertEqual(incident.version, 2)
            self.assertEqual(checkpoint.status, "MANUAL_REVIEW")

    async def test_all_five_agents_use_one_durable_gate_command_commit_contract(self) -> None:
        """A prepared synthetic scenario exercises every named agent through commit."""

        async with self.database.sessions.begin() as session:
            incident = await session.get(IncidentRecord, self.incident_id)
            assert incident is not None
            incident.confirmed_intake = {
                "category": "GENERAL_EMERGENCY",
                "urgency": "P1",
                "location": {"candidate_id": "fictional-candidate"},
            }
            incident.scene_latitude = 19.05
            incident.scene_longitude = 72.86

        base = self._observations()
        intake = replace(
            base[0],
            candidate_location_ids=("fictional-candidate",),
            missing_critical_fields=(),
            critical_contradictions=(),
            scenario_category="GENERAL_EMERGENCY",
            urgency_band="P1",
        )
        allocation = replace(base[1], incident_version=2)
        owners_and_roles: list[tuple[AgentObservation, HumanRole]] = [
            (intake, HumanRole.DISPATCHER),
            (allocation, HumanRole.DISPATCHER),
        ]

        command_ids: list[str] = []
        version = 1
        for observation, role in owners_and_roles:
            proposed = await self.runtime.propose(
                observation,
                context=ProposalContext("synthetic-supervisor", NOW + timedelta(seconds=version)),
            )
            self.assertTrue(proposed["safety"]["allowed"], proposed["safety"])
            approved = await self.runtime.decide_gate(
                str(proposed["id"]),
                approve=True,
                actor_id="synthetic-supervisor",
                actor_role=role,
                expected_incident_version=version,
                reason_code="FROZEN_SYNTHETIC_SCENARIO_APPROVED",
                decided_at=NOW + timedelta(seconds=version, milliseconds=100),
            )
            command_id = str(approved["authorized_command_id"])
            command_ids.append(command_id)
            committed = await self.runtime.commit_command(
                command_id,
                expected_incident_version=version,
                actor_id="synthetic-supervisor",
                actor_role=role.value,
                reason_code="FROZEN_SYNTHETIC_SCENARIO_COMMIT",
                committed_at=NOW + timedelta(seconds=version, milliseconds=200),
            )
            version += 1
            self.assertEqual(committed["resulting_incident_version"], version)

        async with self.database.sessions.begin() as session:
            incident = await session.get(IncidentRecord, self.incident_id)
            ambulance_record = await session.scalar(
                select(AmbulanceRecord).order_by(AmbulanceRecord.code).limit(1)
            )
            hospital_record = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            simulation = await session.get(SystemStateRecord, "simulation")
            assert incident is not None and ambulance_record is not None
            assert hospital_record is not None and simulation is not None
            assignment = AssignmentRecord(
                id="00000000-0000-0000-0000-000000000301",
                incident_id=incident.id,
                ambulance_id=ambulance_record.id,
                hospital_id=hospital_record.id,
                state="EN_ROUTE_SCENE",
                acknowledged_at=NOW,
            )
            session.add(assignment)
            await session.flush()
            reservation = ReservationRecord(
                id="00000000-0000-0000-0000-000000000302",
                incident_id=incident.id,
                hospital_id=hospital_record.id,
                assignment_id=assignment.id,
                state="PROPOSED",
                resource_code="SIM_ED",
                units=1,
                expires_at=NOW + timedelta(minutes=10),
            )
            session.add(reservation)
            incident.active_assignment_id = assignment.id
            incident.active_reservation_id = reservation.id
            simulation.value = dict(simulation.value) | {
                "running": True,
                "controller_configured": True,
                "priority_enabled": True,
            }

        reservation_domain = create_proposal(
            reservation_id="00000000-0000-0000-0000-000000000302",
            incident_id=self.incident_id,
            hospital_id="hospital-1",
            resource_code="SIM_ED",
            units=1,
            expires_at=NOW + timedelta(minutes=10),
            now=NOW,
        )
        hospital_observation = HospitalObservation(
            self.incident_id,
            version,
            reservation_domain,
            HospitalResponse.HOLD,
            None,
            NOW + timedelta(minutes=5),
            (),
            (),
            NOW,
            (evidence("hospital-durable"),),
            "hospital-v1",
        )
        mobility_observation = replace(
            base[3],
            incident_version=version + 1,
            assignment_id="00000000-0000-0000-0000-000000000301",
        )
        traffic_request = PriorityRequest(
            "priority-durable-1",
            self.incident_id,
            "00000000-0000-0000-0000-000000000301",
            "amb-1",
            "signal-1",
            "northbound",
            1,
            "policy-v1",
            PriorityState.REQUESTED,
            NOW,
        )
        traffic_observation = replace(
            base[4],
            incident_version=version + 2,
            request=traffic_request,
        )
        remaining: list[tuple[AgentObservation, HumanRole]] = [
            (hospital_observation, HumanRole.DISPATCHER),
            (mobility_observation, HumanRole.CREW),
            (traffic_observation, HumanRole.DISPATCHER),
        ]
        for observation, role in remaining:
            proposed = await self.runtime.propose(
                observation,
                context=ProposalContext("synthetic-supervisor", NOW + timedelta(seconds=version)),
            )
            self.assertTrue(proposed["safety"]["allowed"], proposed["safety"])
            approved = await self.runtime.decide_gate(
                str(proposed["id"]),
                approve=True,
                actor_id="synthetic-supervisor",
                actor_role=role,
                expected_incident_version=version,
                reason_code="FROZEN_SYNTHETIC_SCENARIO_APPROVED",
                decided_at=NOW + timedelta(seconds=version, milliseconds=100),
            )
            command_id = str(approved["authorized_command_id"])
            command_ids.append(command_id)
            committed = await self.runtime.commit_command(
                command_id,
                expected_incident_version=version,
                actor_id="synthetic-supervisor",
                actor_role=role.value,
                reason_code="FROZEN_SYNTHETIC_SCENARIO_COMMIT",
                committed_at=NOW + timedelta(seconds=version, milliseconds=200),
            )
            version += 1
            self.assertEqual(committed["state"], "COMMITTED")

        async with self.database.sessions() as session:
            decisions = list((await session.scalars(select(AgentDecisionRecord))).all())
            commands = list((await session.scalars(select(WorkflowCommandRecord))).all())
            checkpoints = list((await session.scalars(select(WorkflowCheckpointRecord))).all())
            incident = await session.get(IncidentRecord, self.incident_id)
            assert incident is not None
            self.assertEqual(
                {item.owner for item in decisions},
                {item.value for item in DecisionOwner},
            )
            self.assertEqual(len(command_ids), 5)
            self.assertEqual(len(commands), 5)
            self.assertTrue(all(item.state == "COMMITTED" for item in commands))
            self.assertEqual(len(checkpoints), 5)
            self.assertTrue(all(item.status == "ACTIVE" for item in checkpoints))
            self.assertEqual(incident.version, 6)

    async def test_authoritative_observation_builder_covers_all_five_bounded_views(self) -> None:
        """The runtime reads operational state but never receives mutation capability."""

        builder = OperationalObservationBuilder(config_version="test-runtime")
        async with self.database.sessions.begin() as session:
            incident = await session.get(IncidentRecord, self.incident_id)
            assert incident is not None
            incident.extraction = {
                "reported_problem_category": {
                    "value": "GENERAL_EMERGENCY",
                    "confidence": 0.8,
                },
                "operational_urgency": {"value": "P1", "confidence": 0.7},
                "location_phrase": {"value": "fictional market", "confidence": 0.9},
                "missing_required_fields": ["", "caller_confirmation"],
                "contradictions": ["synthetic contradiction"],
                "provenance": {
                    "selected_provider": "ollama",
                    "provider_model": "test-model",
                    "provider_status": "SUCCESS",
                },
            }
            incident.confirmed_intake = {
                "category": "GENERAL_EMERGENCY",
                "urgency": "P1",
                "location": {"candidate_id": "fictional-candidate"},
            }
            incident.scene_latitude = 19.05
            incident.scene_longitude = 72.86
            await session.flush()

            intake = await builder.build(
                session,
                incident,
                DecisionOwner.INTAKE,
                now=NOW.replace(tzinfo=None),
                parameters=ProposalParameters(),
            )
            self.assertEqual(intake.candidate_location_ids, ("fictional-candidate",))
            self.assertEqual(len(intake.field_confidences), 3)
            self.assertIn("ollama:test-model:SUCCESS", intake.provider_provenance)

            allocation = await builder.build(
                session,
                incident,
                DecisionOwner.ALLOCATION,
                now=NOW,
                parameters=ProposalParameters(),
            )
            self.assertTrue(allocation.scene_confirmed)
            self.assertTrue(allocation.scene_in_study_polygon)
            self.assertGreater(len(allocation.pairs), 0)

            with self.assertRaises(ApplicationError) as missing_reservation:
                await builder.build(
                    session,
                    incident,
                    DecisionOwner.HOSPITAL,
                    now=NOW,
                    parameters=ProposalParameters(),
                )
            self.assertEqual(missing_reservation.exception.code, "HOSPITAL_RESERVATION_NOT_FOUND")

            with self.assertRaises(ApplicationError) as missing_assignment:
                await builder.build(
                    session,
                    incident,
                    DecisionOwner.MOBILITY,
                    now=NOW,
                    parameters=ProposalParameters(),
                )
            self.assertEqual(missing_assignment.exception.code, "ASSIGNMENT_NOT_FOUND")

            ambulance_record = await session.scalar(
                select(AmbulanceRecord).order_by(AmbulanceRecord.code).limit(1)
            )
            hospital_record = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            assert ambulance_record is not None and hospital_record is not None
            ambulance_record.telemetry_at = NOW
            assignment = AssignmentRecord(
                id="00000000-0000-0000-0000-000000000201",
                incident_id=incident.id,
                ambulance_id=ambulance_record.id,
                hospital_id=hospital_record.id,
                state="TRANSPORTING",
                acknowledged_at=NOW - timedelta(minutes=3),
                arrived_scene_at=NOW - timedelta(minutes=2),
                pickup_at=NOW - timedelta(minutes=1),
            )
            reservation = ReservationRecord(
                id="00000000-0000-0000-0000-000000000202",
                incident_id=incident.id,
                hospital_id=hospital_record.id,
                assignment_id=assignment.id,
                state="ACCEPTED",
                resource_code="SIM_ED",
                units=1,
                expires_at=NOW + timedelta(minutes=5),
                accepted_at=NOW - timedelta(minutes=1),
            )
            route = RoutePlanRecord(
                id="00000000-0000-0000-0000-000000000203",
                incident_id=incident.id,
                assignment_id=assignment.id,
                leg="B",
                version=3,
                provider="GEODESIC_FALLBACK",
                geometry={"type": "LineString", "coordinates": []},
                distance_m=1200,
                duration_s=300,
                stale=True,
                reason="SYNTHETIC_CLOSURE",
                network_hash="synthetic-network",
            )
            priority = PriorityRequestRecord(
                id="00000000-0000-0000-0000-000000000204",
                incident_id=incident.id,
                assignment_id=assignment.id,
                signal_code="SIM_SIGNAL_01",
                state="GRANTED",
                policy_version="signal-priority-v1",
                original_phase="SIM_RED",
                requested_at=NOW - timedelta(seconds=20),
            )
            session.add_all([assignment, reservation, route, priority])
            incident.active_assignment_id = assignment.id
            incident.active_reservation_id = reservation.id
            ambulance_record.current_assignment_id = assignment.id
            await session.flush()

            hospital_observation = await builder.build(
                session,
                incident,
                DecisionOwner.HOSPITAL,
                now=NOW,
                parameters=ProposalParameters(
                    hospital_response=HospitalResponse.WITHDRAW,
                    response_reason_code="SIMULATED_OUTAGE",
                ),
            )
            self.assertEqual(hospital_observation.reservation.state.value, "ACCEPTED")
            self.assertGreater(len(hospital_observation.alternative_hospital_ids), 0)

            mobility = await builder.build(
                session,
                incident,
                DecisionOwner.MOBILITY,
                now=NOW,
                parameters=ProposalParameters(request_replan=True),
            )
            self.assertEqual(mobility.leg, RouteLeg.TO_HOSPITAL)
            self.assertTrue(mobility.pickup_confirmed)
            self.assertTrue(mobility.destination_accepted)
            self.assertTrue(mobility.replan.required)

            traffic = await builder.build(
                session,
                incident,
                DecisionOwner.TRAFFIC,
                now=NOW,
                parameters=ProposalParameters(priority_request_id=priority.id),
            )
            self.assertEqual(traffic.request.state, PriorityState.REQUESTED)
            self.assertTrue(traffic.eligibility.telemetry_fresh)
            self.assertEqual(traffic.request.route_version, 3)

            with self.assertRaises(ApplicationError) as missing_priority:
                await builder.build(
                    session,
                    incident,
                    DecisionOwner.TRAFFIC,
                    now=NOW,
                    parameters=ProposalParameters(priority_request_id="missing-priority"),
                )
            self.assertEqual(missing_priority.exception.code, "PRIORITY_REQUEST_NOT_FOUND")

            ambulance_record.status = "OUT_OF_SERVICE"
            self.assertEqual(
                builder._ambulance_snapshot(ambulance_record).status.value,
                "OUT_OF_SERVICE",
            )
            ambulance_record.status = "BUSY"
            self.assertEqual(
                builder._ambulance_snapshot(ambulance_record).status.value, "IN_MISSION"
            )
            hospital_record.status = "DIVERTING"
            self.assertEqual(
                builder._hospital_snapshot(hospital_record, "SIM_ED").operational_status.value,
                "NOT_ACCEPTING",
            )


if __name__ == "__main__":
    unittest.main()
