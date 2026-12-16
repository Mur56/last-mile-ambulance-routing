"""End-to-end HTTP workflow tests against a temporary SQLite database.

The application dependencies are optional in the lightweight repository test
environment.  The suite therefore skips cleanly until the declared backend
dependencies are installed; with those dependencies present, every test uses
the real FastAPI application and persistence layer.
"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

_STACK_AVAILABLE = False
_STACK_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    import httpx
    from sqlalchemy import select

    from backend.app.adapters.extraction.baseline import extract_with_baseline
    from backend.app.adapters.extraction.contracts import (
        AttemptRecord,
        ProviderReadiness,
        ProviderResult,
        ProviderStatus,
        UsageRecord,
    )
    from backend.app.application.errors import ApplicationError
    from backend.app.main import create_app
    from backend.app.persistence.models import (
        AmbulanceRecord,
        AssignmentRecord,
        BudgetLedgerRecord,
        HospitalRecord,
        IncidentRecord,
        ModelAttemptRecord,
        ModelInvocationRecord,
        PriorityRequestRecord,
        ReservationRecord,
        RoutePlanRecord,
        SystemStateRecord,
    )
    from backend.app.settings import Settings

    _STACK_AVAILABLE = True
except ModuleNotFoundError as exc:
    # Only declared third-party packages may make this suite optional.  A bad
    # project import should still fail collection instead of becoming a skip.
    if (exc.name or "").split(".")[0] not in {
        "aiosqlite",
        "fastapi",
        "greenlet",
        "openai",
        "prometheus_client",
        "pydantic_settings",
        "sqlalchemy",
        "uvicorn",
    }:
        raise
    _STACK_IMPORT_ERROR = exc


class _NoNetworkAdapter:
    """Provider double that proves the HTTP workflow cannot make model calls."""

    def __init__(self, provider: str, *, selected: bool) -> None:
        self.provider = provider
        self.selected = selected
        self.readiness_calls = 0
        self.extract_calls = 0

    async def readiness(self) -> Any:
        self.readiness_calls += 1
        return ProviderReadiness(
            provider=self.provider,
            ready=False,
            selected=self.selected,
            local=self.provider == "ollama",
            model=f"test-disabled-{self.provider}",
            reason_code="TEST_NETWORK_DISABLED",
        )

    async def extract(self, request: Any) -> Any:
        self.extract_calls += 1
        raise AssertionError(f"Unexpected external-provider extraction attempt: {self.provider}")


class _SuccessfulAttemptAdapter:
    """Local provider double that emits one persisted provenance attempt."""

    provider = "ollama"

    async def readiness(self) -> Any:
        return ProviderReadiness(
            provider="ollama",
            ready=True,
            selected=True,
            local=True,
            model="test-success-ollama",
        )

    async def extract(self, request: Any) -> Any:
        now = datetime.now(UTC)
        payload = extract_with_baseline(request.transcript, request.segments)
        return ProviderResult(
            status=ProviderStatus.SUCCESS,
            provider="ollama",
            model="test-success-ollama",
            local=True,
            payload=payload,
            attempts=[
                AttemptRecord(
                    attempt_no=1,
                    kind="INITIAL",
                    started_at=now,
                    finished_at=now,
                    status=ProviderStatus.SUCCESS,
                    latency_ms=1,
                    input_hash=hashlib.sha256(request.transcript.encode()).hexdigest(),
                    output_hash=hashlib.sha256(payload.model_dump_json().encode()).hexdigest(),
                )
            ],
        )


class _SuccessfulOpenAIAttemptAdapter(_SuccessfulAttemptAdapter):
    """Remote-provider double with metered usage and a bounded reservation."""

    provider = "openai"

    async def readiness(self) -> Any:
        return ProviderReadiness(
            provider="openai",
            ready=True,
            selected=True,
            local=False,
            model="gpt-5.6-luna",
        )

    def maximum_reservation_microusd(self) -> int:
        return 10_000

    async def extract(self, request: Any) -> Any:
        result = await super().extract(request)
        attempt = result.attempts[0].model_copy(
            update={
                "usage": UsageRecord(
                    uncached_input_tokens=100,
                    output_tokens=20,
                )
            }
        )
        return result.model_copy(
            update={
                "provider": "openai",
                "model": "gpt-5.6-luna",
                "local": False,
                "attempts": [attempt],
            }
        )


@unittest.skipUnless(
    _STACK_AVAILABLE,
    f"backend integration dependencies are not installed: {_STACK_IMPORT_ERROR}",
)
class HttpWorkflowIntegrationTests(unittest.IsolatedAsyncioTestCase):
    """Exercise API, application service, and SQLite as one boundary."""

    async def asyncSetUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        database_path = Path(self._temporary_directory.name, "workflow.sqlite3")
        database_url = f"sqlite+aiosqlite:///{database_path.as_posix()}"
        settings = Settings(
            _env_file=None,
            app_env="test",
            database_url=database_url,
            database_url_file=None,
            demo_auth_enabled=True,
            enforce_idempotency=False,
            intake_llm_provider="ollama",
            intake_llm_allowed_providers=["ollama"],
            remote_llm_allowed=False,
        )
        self.app = create_app(settings)

        # The tested fallback is caused by the provider allow-list.  Replacing
        # both adapters makes accidental OpenAI/Ollama I/O a hard test failure.
        self.provider_doubles = {
            "openai": _NoNetworkAdapter("openai", selected=False),
            "ollama": _NoNetworkAdapter("ollama", selected=True),
        }
        self.app.state.service.extraction.adapters = self.provider_doubles

        self._lifespan = self.app.router.lifespan_context(self.app)
        await self._lifespan.__aenter__()
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://testserver")

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self._lifespan.__aexit__(None, None, None)
        self._temporary_directory.cleanup()

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        expected_status: int,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        response = await self.client.request(method, path, json=json, headers=headers)
        if response.status_code != expected_status:
            self.fail(
                f"{method} {path} returned {response.status_code}, "
                f"expected {expected_status}: {response.text}"
            )
        payload = response.json()
        self.assertIsInstance(payload, dict)
        return payload

    async def _create_text_ready_incident(self) -> tuple[str, dict[str, Any]]:
        dispatcher = {"X-Demo-Role": "dispatcher", "X-Demo-Subject": "test-dispatcher"}
        created = await self._request_json(
            "POST",
            "/api/v1/incidents",
            expected_status=201,
            headers=dispatcher,
            json={
                "source_mode": "text",
                "scenario_id": "sim-int-001",
                "client_timezone": "Asia/Kolkata",
            },
        )
        incident_id = str(created["id"])
        ready = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/text-input",
            expected_status=200,
            headers=dispatcher | {"If-Match": '"1"'},
            json={
                "text": (
                    "A 54 year old man has chest pain and collapsed near "
                    "Fictional West Sports Ground."
                ),
                "expected_incident_version": 1,
            },
        )
        self.assertEqual(ready["status"], "INTAKE_READY")
        self.assertEqual(ready["version"], 2)
        self.assertEqual(ready["intake_revision"], 1)
        return incident_id, ready

    async def test_provider_attempt_is_persisted_after_its_invocation_parent(self) -> None:
        dispatcher = {"X-Demo-Role": "dispatcher", "X-Demo-Subject": "test-dispatcher"}
        incident_id, ready = await self._create_text_ready_incident()
        self.app.state.service.extraction.adapters["ollama"] = _SuccessfulAttemptAdapter()

        analysis = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/intake/actions/analyze",
            expected_status=200,
            headers=dispatcher | {"If-Match": '"2"'},
            json={
                "expected_incident_version": ready["version"],
                "expected_intake_revision": ready["intake_revision"],
                "provider": "ollama",
                "remote_processing_acknowledged": False,
            },
        )
        self.assertEqual(analysis["provider_status"], "SUCCESS")
        self.assertFalse(analysis["fallback_used"])

        async with self.app.state.service.database.sessions() as session:
            invocations = (
                await session.scalars(
                    select(ModelInvocationRecord).where(
                        ModelInvocationRecord.incident_id == incident_id
                    )
                )
            ).all()
            self.assertEqual(len(invocations), 1)
            attempts = (
                await session.scalars(
                    select(ModelAttemptRecord).where(
                        ModelAttemptRecord.invocation_id == invocations[0].id
                    )
                )
            ).all()

        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0].invocation_id, invocations[0].id)
        self.assertEqual(attempts[0].attempt_no, 1)
        self.assertEqual(attempts[0].status, "SUCCESS")
        self.assertEqual(invocations[0].prompt_version, "1.0.0")
        self.assertEqual(
            invocations[0].prompt_hash,
            "5ec974916d2535ab11f06bcd9f00bbf35688706ef7b4b124d2983b4276564d18",
        )

    async def test_openai_usage_cost_is_persisted_on_ledger_and_invocation(self) -> None:
        dispatcher = {"X-Demo-Role": "dispatcher", "X-Demo-Subject": "test-dispatcher"}
        incident_id, ready = await self._create_text_ready_incident()
        service = self.app.state.service
        adapter = _SuccessfulOpenAIAttemptAdapter()
        service.settings.intake_llm_allowed_providers = ["openai"]
        service.settings.remote_llm_allowed = True
        service.settings.openai_daily_budget_microusd = 1_000_000
        service.settings.openai_project_budget_microusd = 1_000_000
        service.extraction.adapters["openai"] = adapter
        service.extraction.openai_adapter = adapter

        analysis = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/intake/actions/analyze",
            expected_status=200,
            headers=dispatcher | {"If-Match": '"2"'},
            json={
                "expected_incident_version": ready["version"],
                "expected_intake_revision": ready["intake_revision"],
                "provider": "openai",
                "remote_processing_acknowledged": True,
            },
        )
        self.assertEqual(analysis["provider_status"], "SUCCESS")

        async with service.database.sessions() as session:
            invocation = await session.scalar(
                select(ModelInvocationRecord).where(
                    ModelInvocationRecord.incident_id == incident_id
                )
            )
            assert invocation is not None
            ledgers = list(
                (
                    await session.scalars(
                        select(BudgetLedgerRecord)
                        .where(BudgetLedgerRecord.invocation_id == invocation.id)
                        .order_by(BudgetLedgerRecord.attempt_no)
                    )
                ).all()
            )
            ledger = ledgers[0] if ledgers else None
            assert ledger is not None

        expected_attempt_slots = 2 * (1 + service.settings.openai_app_max_retries)
        self.assertEqual(
            [row.attempt_no for row in ledgers],
            list(range(1, expected_attempt_slots + 1)),
        )
        self.assertEqual(ledger.state, "COMMITTED")
        self.assertIsNotNone(ledger.actual_microusd)
        self.assertGreater(ledger.actual_microusd or 0, 0)
        self.assertTrue(all(row.state == "RELEASED" for row in ledgers[1:]))
        self.assertTrue(all(row.actual_microusd == 0 for row in ledgers[1:]))
        self.assertEqual(invocation.estimated_cost_microusd, ledger.actual_microusd)

    async def test_complete_baseline_dispatch_handoff_and_close_flow(self) -> None:
        dispatcher = {"X-Demo-Role": "dispatcher", "X-Demo-Subject": "test-dispatcher"}
        incident_id, ready = await self._create_text_ready_incident()

        analysis = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/intake/actions/analyze",
            expected_status=200,
            headers=dispatcher | {"If-Match": '"2"'},
            json={
                "expected_incident_version": ready["version"],
                "expected_intake_revision": ready["intake_revision"],
                "provider": "openai",
                "remote_processing_acknowledged": False,
            },
        )
        self.assertTrue(analysis["fallback_used"])
        self.assertEqual(analysis["provider_status"], "POLICY_BLOCKED")
        self.assertEqual(analysis["fallback_reason"], "PROVIDER_NOT_ALLOWED")
        self.assertEqual(
            analysis["extraction"]["reported_problem_category"]["value"],
            "CARDIAC_LIKE_SYMPTOMS",
        )
        self.assertEqual(analysis["extraction"]["operational_urgency"]["value"], "P1")
        self.assertTrue(analysis["requires_human_confirmation"])
        self.assertEqual(self.provider_doubles["openai"].extract_calls, 0)
        self.assertEqual(self.provider_doubles["ollama"].extract_calls, 0)
        self.assertEqual(self.provider_doubles["openai"].readiness_calls, 0)
        self.assertEqual(self.provider_doubles["ollama"].readiness_calls, 0)

        confirmed = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/intake/actions/confirm",
            expected_status=200,
            headers=dispatcher | {"If-Match": f'"{analysis["incident_version"]}"'},
            json={
                "expected_incident_version": analysis["incident_version"],
                "category": "CARDIAC_LIKE_SYMPTOMS",
                "urgency": "P1",
                "location_candidate_id": "demo-landmark-west-sports-ground",
                "reason_code": "DISPATCHER_SYNTHETIC_EVIDENCE_CONFIRMED",
            },
        )
        self.assertEqual(confirmed["status"], "CONFIRMED")
        self.assertEqual(
            confirmed["confirmed_intake"]["location"]["source"],
            "FICTIONAL_GAZETTEER",
        )

        plan = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/allocation-plans",
            expected_status=201,
            headers=dispatcher | {"If-Match": f'"{confirmed["version"]}"'},
            json={"expected_incident_version": confirmed["version"]},
        )
        self.assertEqual(plan["solver_status"], "FEASIBLE")
        candidate = next(item for item in plan["candidates"] if item["feasible"])

        dispatch = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/dispatch-decisions",
            expected_status=200,
            headers=dispatcher | {"If-Match": f'"{plan["incident_version"]}"'},
            json={
                "allocation_plan_id": plan["id"],
                "candidate_id": candidate["id"],
                "plan_version": plan["incident_version"],
                "ambulance_version": candidate["ambulance_version"],
                "hospital_snapshot_version": candidate["hospital_version"],
                "decision": "approve",
                "reason_code": "HUMAN_REVIEWED_TOP_FEASIBLE",
            },
        )
        self.assertTrue(dispatch["atomic_commit"])
        self.assertEqual(dispatch["assignment"]["state"], "DISPATCHED")
        self.assertEqual(dispatch["reservation"]["state"], "PROPOSED")

        # A committed snapshot must expose both halves of the atomic decision.
        snapshot = await self._request_json(
            "GET",
            f"/api/v1/incidents/{incident_id}/snapshot",
            expected_status=200,
        )
        self.assertEqual(snapshot["assignment"]["id"], dispatch["assignment"]["id"])
        self.assertEqual(snapshot["reservation"]["id"], dispatch["reservation"]["id"])
        self.assertEqual(snapshot["incident"]["status"], "DISPATCHED")

        hospital = {
            "X-Demo-Role": "hospital",
            "X-Demo-Subject": "test-hospital-operator",
            "X-Demo-Hospital": candidate["hospital_code"],
        }
        scoped_hospital_incidents = await self._request_json(
            "GET", "/api/v1/incidents?status=active", expected_status=200, headers=hospital
        )
        self.assertEqual([item["id"] for item in scoped_hospital_incidents["items"]], [incident_id])
        reservation = dispatch["reservation"]
        wrong_hospital = hospital | {"X-Demo-Hospital": "SIM-HOSP-NOT-THE-DESTINATION"}
        wrong_hospital_incidents = await self._request_json(
            "GET",
            "/api/v1/incidents?status=active",
            expected_status=200,
            headers=wrong_hospital,
        )
        self.assertEqual(wrong_hospital_incidents["items"], [])
        forbidden_offer = await self._request_json(
            "POST",
            f"/api/v1/hospital/offers/{reservation['id']}/actions/hold",
            expected_status=403,
            headers=wrong_hospital | {"If-Match": f'"{reservation["version"]}"'},
            json={"expected_version": reservation["version"], "reason_code": "WRONG_SCOPE"},
        )
        self.assertEqual(forbidden_offer["code"], "HOSPITAL_SCOPE_FORBIDDEN")

        reservation = await self._request_json(
            "POST",
            f"/api/v1/hospital/offers/{reservation['id']}/actions/hold",
            expected_status=200,
            headers=hospital | {"If-Match": f'"{reservation["version"]}"'},
            json={"expected_version": reservation["version"], "reason_code": "CAPACITY_HELD"},
        )
        self.assertEqual(reservation["state"], "HELD")
        reservation = await self._request_json(
            "POST",
            f"/api/v1/hospital/offers/{reservation['id']}/actions/accept",
            expected_status=200,
            headers=hospital | {"If-Match": f'"{reservation["version"]}"'},
            json={
                "expected_version": reservation["version"],
                "reason_code": "SIMULATED_DESTINATION_ACCEPTED",
            },
        )
        self.assertEqual(reservation["state"], "ACCEPTED")

        offer_detail = await self._request_json(
            "GET",
            f"/api/v1/hospital/offers/{reservation['id']}",
            expected_status=200,
            headers=hospital,
        )
        pending_checklist = next(
            item for item in offer_detail["checklist_items"] if not item["acknowledged"]
        )
        checklist = await self._request_json(
            "PATCH",
            f"/api/v1/hospital/checklist-items/{pending_checklist['id']}",
            expected_status=200,
            headers=hospital | {"If-Match": f'"{pending_checklist["version"]}"'},
            json={
                "expected_version": pending_checklist["version"],
                "acknowledged": True,
                "reason_code": "SIMULATED_READINESS_CONFIRMED",
            },
        )
        self.assertTrue(checklist["acknowledged"])

        crew = {
            "X-Demo-Role": "crew",
            "X-Demo-Subject": "test-crew",
            "X-Demo-Ambulance": candidate["ambulance_code"],
        }
        scoped_crew_incidents = await self._request_json(
            "GET", "/api/v1/incidents?status=active", expected_status=200, headers=crew
        )
        self.assertEqual([item["id"] for item in scoped_crew_incidents["items"]], [incident_id])
        assignment = dispatch["assignment"]
        wrong_crew = crew | {"X-Demo-Ambulance": "SIM-AMB-NOT-ASSIGNED"}
        forbidden_assignment = await self._request_json(
            "POST",
            f"/api/v1/assignments/{assignment['id']}/actions/acknowledge",
            expected_status=403,
            headers=wrong_crew | {"If-Match": f'"{assignment["version"]}"'},
            json={"expected_version": assignment["version"]},
        )
        self.assertEqual(forbidden_assignment["code"], "AMBULANCE_SCOPE_FORBIDDEN")

        for action, expected_state in (
            ("acknowledge", "EN_ROUTE_SCENE"),
            ("arrived-scene", "AT_SCENE"),
            ("pickup-complete", "TRANSPORTING"),
            ("arrived-hospital", "ARRIVED_HOSPITAL"),
        ):
            assignment = await self._request_json(
                "POST",
                f"/api/v1/assignments/{assignment['id']}/actions/{action}",
                expected_status=200,
                headers=crew | {"If-Match": f'"{assignment["version"]}"'},
                json={"expected_version": assignment["version"]},
            )
            self.assertEqual(assignment["state"], expected_state)

        assignment = await self._request_json(
            "POST",
            f"/api/v1/assignments/{assignment['id']}/actions/confirm-handoff",
            expected_status=200,
            headers=hospital | {"If-Match": f'"{assignment["version"]}"'},
            json={
                "expected_version": assignment["version"],
                "reason_code": "HOSPITAL_HANDOFF_CONFIRMED",
            },
        )
        self.assertEqual(assignment["state"], "HANDOFF_COMPLETE")
        self.assertEqual(assignment["incident_status"], "HANDOFF_COMPLETE")

        pre_close = await self._request_json(
            "GET",
            f"/api/v1/incidents/{incident_id}/snapshot",
            expected_status=200,
        )
        closed = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/actions/close",
            expected_status=200,
            headers=dispatcher | {"If-Match": f'"{pre_close["incident"]["version"]}"'},
            json={
                "expected_incident_version": pre_close["incident"]["version"],
                "reason_code": "HANDOFF_EVIDENCE_REVIEWED",
            },
        )
        self.assertEqual(closed["status"], "CLOSED")

        final_snapshot = await self._request_json(
            "GET",
            f"/api/v1/incidents/{incident_id}/snapshot",
            expected_status=200,
        )
        self.assertEqual(final_snapshot["assignment"]["state"], "RELEASED")
        self.assertEqual(final_snapshot["reservation"]["state"], "RELEASED")

        resources = await self._request_json("GET", "/api/v1/resources", expected_status=200)
        ambulance = next(
            item for item in resources["ambulances"] if item["id"] == candidate["ambulance_id"]
        )
        destination = next(
            item for item in resources["hospitals"] if item["id"] == candidate["hospital_id"]
        )
        self.assertEqual(ambulance["status"], "AVAILABLE")
        self.assertIsNone(ambulance["current_assignment_id"])
        self.assertEqual(destination["simulated_capacity"]["held_units"], 0)
        self.assertEqual(destination["simulated_capacity"]["reserved_units"], 0)

        events = await self._request_json(
            "GET",
            f"/api/v1/incidents/{incident_id}/events",
            expected_status=200,
        )
        event_types = [item["event_type"] for item in events["items"]]
        for required_event in (
            "intake_analyzed",
            "intake_confirmed",
            "allocation_plan_generated",
            "ambulance_dispatched",
            "hospital_offer_held",
            "hospital_reservation_accepted",
            "pickup_completed",
            "handoff_confirmed",
            "incident_closed",
        ):
            self.assertIn(required_event, event_types)
        sequences = [item["incident_sequence"] for item in events["items"]]
        self.assertEqual(sequences, list(range(1, len(sequences) + 1)))

    async def test_stale_incident_version_is_rejected_without_partial_mutation(self) -> None:
        dispatcher = {"X-Demo-Role": "dispatcher", "X-Demo-Subject": "test-dispatcher"}
        incident_id, _ = await self._create_text_ready_incident()

        conflict = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/text-input",
            expected_status=409,
            headers=dispatcher | {"If-Match": '"1"'},
            json={
                "text": "A different stale synthetic update near the fictional library.",
                "expected_incident_version": 1,
            },
        )
        self.assertEqual(conflict["code"], "RESOURCE_VERSION_CONFLICT")
        self.assertEqual(conflict["current_version"], 2)

        snapshot = await self._request_json(
            "GET",
            f"/api/v1/incidents/{incident_id}/snapshot",
            expected_status=200,
        )
        self.assertEqual(snapshot["incident"]["version"], 2)
        self.assertEqual(snapshot["incident"]["status"], "INTAKE_READY")
        self.assertEqual(snapshot["incident"]["intake_revision"], 1)
        self.assertEqual(snapshot["last_event_sequence"], 2)

    async def test_idempotency_replays_once_and_rejects_key_reuse(self) -> None:
        headers = {
            "X-Demo-Role": "dispatcher",
            "X-Demo-Subject": "idempotency-dispatcher",
            "Idempotency-Key": "create-synthetic-incident-001",
        }
        body = {
            "source_mode": "text",
            "scenario_id": "sim-idempotency-001",
            "client_timezone": "Asia/Kolkata",
        }
        first_response = await self.client.post("/api/v1/incidents", headers=headers, json=body)
        self.assertEqual(first_response.status_code, 201, first_response.text)
        first = first_response.json()

        replay_response = await self.client.post("/api/v1/incidents", headers=headers, json=body)
        self.assertEqual(replay_response.status_code, 201, replay_response.text)
        self.assertEqual(replay_response.headers.get("Idempotency-Replayed"), "true")
        self.assertEqual(replay_response.headers.get("X-Simulation-Only"), "true")
        self.assertIsNotNone(replay_response.headers.get("X-Correlation-ID"))
        self.assertEqual(replay_response.json(), first)

        conflict_response = await self.client.post(
            "/api/v1/incidents",
            headers=headers,
            json=body | {"scenario_id": "sim-idempotency-different"},
        )
        self.assertEqual(conflict_response.status_code, 409, conflict_response.text)
        self.assertEqual(conflict_response.json()["code"], "IDEMPOTENCY_KEY_REUSED")

        listed = await self._request_json("GET", "/api/v1/incidents", expected_status=200)
        matching = [item for item in listed["items"] if item["id"] == first["id"]]
        self.assertEqual(len(matching), 1)

    async def test_expired_offer_state_is_committed_before_error_response(self) -> None:
        incident_id = str(uuid.uuid4())
        assignment_id = str(uuid.uuid4())
        reservation_id = str(uuid.uuid4())
        async with self.app.state.database.sessions.begin() as session:
            ambulance = await session.scalar(
                select(AmbulanceRecord).order_by(AmbulanceRecord.code).limit(1)
            )
            hospital = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            assert ambulance is not None
            assert hospital is not None
            incident = IncidentRecord(
                id=incident_id,
                public_reference=f"SIM-EXP-{incident_id[:8]}",
                status="DISPATCHED",
                source_mode="text",
                scenario_id="sim-expired-offer-001",
                confirmed_intake={
                    "category": "OTHER",
                    "urgency": "P2",
                    "location": {"label": "Fictional test location"},
                },
                scene_latitude=19.0,
                scene_longitude=72.85,
                active_assignment_id=assignment_id,
                active_reservation_id=reservation_id,
            )
            assignment = AssignmentRecord(
                id=assignment_id,
                incident_id=incident_id,
                ambulance_id=ambulance.id,
                hospital_id=hospital.id,
                state="DISPATCHED",
            )
            reservation = ReservationRecord(
                id=reservation_id,
                incident_id=incident_id,
                hospital_id=hospital.id,
                assignment_id=assignment_id,
                state="PROPOSED",
                resource_code="SIM_ED",
                units=1,
                expires_at=datetime.now(UTC) - timedelta(minutes=1),
            )
            session.add(incident)
            await session.flush()
            session.add(assignment)
            await session.flush()
            session.add(reservation)
            hospital_code = hospital.code

        headers = {
            "X-Demo-Role": "hospital",
            "X-Demo-Subject": "expiry-test-hospital",
            "X-Demo-Hospital": hospital_code,
            "If-Match": '"1"',
        }
        expired = await self._request_json(
            "POST",
            f"/api/v1/hospital/offers/{reservation_id}/actions/hold",
            expected_status=409,
            headers=headers,
            json={"expected_version": 1, "reason_code": "TEST_EXPIRED"},
        )
        self.assertEqual(expired["code"], "OFFER_EXPIRED")

        persisted = await self._request_json(
            "GET",
            f"/api/v1/hospital/offers/{reservation_id}",
            expected_status=200,
            headers={key: value for key, value in headers.items() if key != "If-Match"},
        )
        self.assertEqual(persisted["state"], "EXPIRED")
        self.assertEqual(persisted["version"], 2)

        events = await self._request_json(
            "GET",
            f"/api/v1/incidents/{incident_id}/events",
            expected_status=200,
        )
        self.assertIn(
            "hospital_offer_expired",
            [item["event_type"] for item in events["items"]],
        )

    async def test_research_endpoint_runs_computed_synthetic_benchmark(self) -> None:
        run = await self._request_json(
            "POST",
            "/api/v1/research/experiment-runs",
            expected_status=201,
            headers={
                "X-Demo-Role": "researcher",
                "X-Demo-Subject": "benchmark-researcher",
            },
            json={
                "experiment_type": "intake",
                "seed": 20260801,
                "repetitions": 20,
                "manifest": {"dataset": "frozen-synthetic-intake-v1"},
            },
        )
        self.assertEqual(run["status"], "COMPLETED")
        self.assertTrue(run["participant_free"])
        self.assertEqual(run["metrics"]["status"], "SYNTHETIC_COMPUTED_RESULT")
        self.assertEqual(run["metrics"]["sample_count"], 20)
        self.assertEqual(
            run["metrics"]["dataset_sha256"],
            "da947853fe744cb6eeb968c94e7afaa2ac6c575833f0d938cacfbf0487d4fbc6",
        )

    async def test_dispatcher_release_atomically_compensates_active_resources(self) -> None:
        incident_id = str(uuid.uuid4())
        assignment_id = str(uuid.uuid4())
        reservation_id = str(uuid.uuid4())
        priority_id = str(uuid.uuid4())
        async with self.app.state.database.sessions.begin() as session:
            ambulance = await session.scalar(
                select(AmbulanceRecord).order_by(AmbulanceRecord.code).limit(1)
            )
            hospital = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            assert ambulance is not None
            assert hospital is not None
            incident = IncidentRecord(
                id=incident_id,
                public_reference=f"SIM-REL-{incident_id[:8]}",
                status="DISPATCHED",
                source_mode="text",
                scenario_id="sim-release-compensation-001",
                confirmed_intake={
                    "category": "GENERAL_EMERGENCY",
                    "urgency": "P2",
                    "location": {"label": "Fictional release test"},
                },
                scene_latitude=19.0,
                scene_longitude=72.85,
                active_assignment_id=assignment_id,
                active_reservation_id=reservation_id,
            )
            session.add(incident)
            await session.flush()
            assignment = AssignmentRecord(
                id=assignment_id,
                incident_id=incident_id,
                ambulance_id=ambulance.id,
                hospital_id=hospital.id,
                state="DISPATCHED",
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
                        state="HELD",
                        resource_code="SIM_ED",
                        units=1,
                        expires_at=datetime.now(UTC) + timedelta(minutes=5),
                    ),
                    PriorityRequestRecord(
                        id=priority_id,
                        incident_id=incident_id,
                        assignment_id=assignment_id,
                        signal_code="SIM-SIGNAL-RELEASE",
                        state="REQUESTED",
                        policy_version="simulated-priority-policy-v1",
                        original_phase="NORMAL_PROGRAM",
                    ),
                ]
            )
            ambulance.status = "ASSIGNED"
            ambulance.current_assignment_id = assignment_id
            hospital.held_units += 1

        released = await self._request_json(
            "POST",
            f"/api/v1/assignments/{assignment_id}/actions/release",
            expected_status=200,
            headers={
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "release-dispatcher",
                "If-Match": '"1"',
            },
            json={
                "expected_version": 1,
                "reason_code": "AUTHORIZED_RESOURCE_REPLACEMENT",
            },
        )
        self.assertEqual(released["state"], "RELEASED")
        self.assertEqual(released["incident_status"], "MANUAL_INTERVENTION")

        snapshot = await self._request_json(
            "GET", f"/api/v1/incidents/{incident_id}/snapshot", expected_status=200
        )
        self.assertIsNone(snapshot["incident"]["active_assignment_id"])
        self.assertIsNone(snapshot["incident"]["active_reservation_id"])
        resources = await self._request_json("GET", "/api/v1/resources", expected_status=200)
        released_ambulance = next(
            item for item in resources["ambulances"] if item["id"] == ambulance.id
        )
        released_hospital = next(
            item for item in resources["hospitals"] if item["id"] == hospital.id
        )
        self.assertEqual(released_ambulance["status"], "AVAILABLE")
        self.assertIsNone(released_ambulance["current_assignment_id"])
        self.assertEqual(released_hospital["simulated_capacity"]["held_units"], 0)

        resolved = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/manual-intervention/actions/resolve",
            expected_status=200,
            headers={
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "release-dispatcher",
                "If-Match": '"2"',
            },
            json={
                "expected_incident_version": 2,
                "resume_status": "AWAITING_DISPATCH",
                "reason_code": "AUTHORIZED_REDISPATCH_AFTER_RELEASE",
            },
        )
        self.assertEqual(resolved["version"], 3)

        redispatched = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/manual-assignments",
            expected_status=200,
            headers={
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "release-dispatcher",
                "If-Match": '"3"',
            },
            json={
                "expected_incident_version": 3,
                "ambulance_id": ambulance.id,
                "ambulance_version": released_ambulance["version"],
                "hospital_id": hospital.id,
                "hospital_version": released_hospital["version"],
                "reason_code": "AUTHORIZED_REDISPATCH_AFTER_RELEASE",
            },
        )
        self.assertNotEqual(redispatched["assignment"]["id"], assignment_id)
        self.assertEqual(redispatched["assignment"]["state"], "DISPATCHED")
        async with self.app.state.database.sessions() as session:
            assignment_history = list(
                (
                    await session.scalars(
                        select(AssignmentRecord)
                        .where(AssignmentRecord.incident_id == incident_id)
                        .order_by(AssignmentRecord.created_at)
                    )
                ).all()
            )
            redispatch_priorities = list(
                (
                    await session.scalars(
                        select(PriorityRequestRecord).where(
                            PriorityRequestRecord.assignment_id == redispatched["assignment"]["id"]
                        )
                    )
                ).all()
            )
        self.assertEqual([item.state for item in assignment_history], ["RELEASED", "DISPATCHED"])
        self.assertEqual(len(redispatch_priorities), 3)
        self.assertEqual({item.state for item in redispatch_priorities}, {"BLOCKED"})

    async def test_manual_assignment_is_policy_validated_and_atomic(self) -> None:
        incident_id = str(uuid.uuid4())
        async with self.app.state.database.sessions.begin() as session:
            ambulance = await session.scalar(
                select(AmbulanceRecord)
                .where(AmbulanceRecord.vehicle_type == "ALS")
                .order_by(AmbulanceRecord.code)
                .limit(1)
            )
            hospital = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            assert ambulance is not None
            assert hospital is not None
            session.add(
                IncidentRecord(
                    id=incident_id,
                    public_reference=f"SIM-MAN-{incident_id[:8]}",
                    status="AWAITING_DISPATCH",
                    source_mode="text",
                    scenario_id="sim-manual-assignment-001",
                    confirmed_intake={
                        "category": "GENERAL_EMERGENCY",
                        "urgency": "P2",
                        "location": {"label": "Fictional manual assignment scene"},
                    },
                    scene_latitude=19.01,
                    scene_longitude=72.85,
                )
            )
            ambulance_id = ambulance.id
            ambulance_version = ambulance.version
            hospital_id = hospital.id
            hospital_version = hospital.version

        result = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/manual-assignments",
            expected_status=200,
            headers={
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "manual-dispatcher",
                "If-Match": '"1"',
            },
            json={
                "expected_incident_version": 1,
                "ambulance_id": ambulance_id,
                "ambulance_version": ambulance_version,
                "hospital_id": hospital_id,
                "hospital_version": hospital_version,
                "reason_code": "DISPATCHER_DOCUMENTED_MANUAL_SELECTION",
            },
        )
        self.assertTrue(result["atomic_commit"])
        self.assertTrue(result["manual_override"])
        self.assertTrue(result["policy_candidate"]["feasible"])
        self.assertEqual(result["assignment"]["state"], "DISPATCHED")
        self.assertEqual(result["reservation"]["state"], "PROPOSED")

        events = await self._request_json(
            "GET", f"/api/v1/incidents/{incident_id}/events", expected_status=200
        )
        self.assertIn(
            "manual_assignment_committed",
            [item["event_type"] for item in events["items"]],
        )

    async def test_manual_assignment_guard_rejects_stale_available_ambulance(self) -> None:
        assigned_incident_id = str(uuid.uuid4())
        waiting_incident_id = str(uuid.uuid4())
        existing_assignment_id = str(uuid.uuid4())
        async with self.app.state.database.sessions.begin() as session:
            ambulance = await session.scalar(
                select(AmbulanceRecord)
                .where(AmbulanceRecord.vehicle_type == "ALS")
                .order_by(AmbulanceRecord.code)
                .limit(1)
            )
            hospital = await session.scalar(
                select(HospitalRecord).order_by(HospitalRecord.code).limit(1)
            )
            assert ambulance is not None
            assert hospital is not None
            session.add_all(
                [
                    IncidentRecord(
                        id=assigned_incident_id,
                        public_reference=f"SIM-GUARD-A-{assigned_incident_id[:6]}",
                        status="DISPATCHED",
                        source_mode="text",
                        scenario_id="sim-assignment-guard-active",
                        confirmed_intake={"category": "GENERAL_EMERGENCY", "urgency": "P2"},
                        scene_latitude=19.01,
                        scene_longitude=72.85,
                        active_assignment_id=existing_assignment_id,
                    ),
                    IncidentRecord(
                        id=waiting_incident_id,
                        public_reference=f"SIM-GUARD-B-{waiting_incident_id[:6]}",
                        status="AWAITING_DISPATCH",
                        source_mode="text",
                        scenario_id="sim-assignment-guard-waiting",
                        confirmed_intake={"category": "GENERAL_EMERGENCY", "urgency": "P2"},
                        scene_latitude=19.02,
                        scene_longitude=72.86,
                    ),
                ]
            )
            await session.flush()
            session.add(
                AssignmentRecord(
                    id=existing_assignment_id,
                    incident_id=assigned_incident_id,
                    ambulance_id=ambulance.id,
                    hospital_id=hospital.id,
                    state="DISPATCHED",
                )
            )
            # Deliberately stale denormalized state: the portable assignment
            # query must still reject reuse before the database index is hit.
            ambulance.status = "AVAILABLE"
            ambulance.current_assignment_id = None
            ambulance_id = ambulance.id
            ambulance_version = ambulance.version
            hospital_id = hospital.id
            hospital_version = hospital.version

        conflict = await self._request_json(
            "POST",
            f"/api/v1/incidents/{waiting_incident_id}/manual-assignments",
            expected_status=409,
            headers={
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "assignment-guard-dispatcher",
                "If-Match": '"1"',
            },
            json={
                "expected_incident_version": 1,
                "ambulance_id": ambulance_id,
                "ambulance_version": ambulance_version,
                "hospital_id": hospital_id,
                "hospital_version": hospital_version,
                "reason_code": "TEST_STALE_DENORMALIZED_AMBULANCE",
            },
        )
        self.assertEqual(conflict["code"], "AMBULANCE_ALREADY_ASSIGNED")

    async def test_destination_change_requires_hospital_acceptance_then_dispatcher_decision(
        self,
    ) -> None:
        incident_id = str(uuid.uuid4())
        assignment_id = str(uuid.uuid4())
        old_reservation_id = str(uuid.uuid4())
        route_id = str(uuid.uuid4())
        async with self.app.state.database.sessions.begin() as session:
            ambulance = await session.scalar(
                select(AmbulanceRecord).order_by(AmbulanceRecord.code).limit(1)
            )
            hospitals = list(
                (
                    await session.scalars(
                        select(HospitalRecord).order_by(HospitalRecord.code).limit(2)
                    )
                ).all()
            )
            assert ambulance is not None
            assert len(hospitals) == 2
            old_hospital, replacement_hospital = hospitals
            incident = IncidentRecord(
                id=incident_id,
                public_reference=f"SIM-DST-{incident_id[:8]}",
                status="MANUAL_INTERVENTION",
                source_mode="text",
                scenario_id="sim-destination-change-001",
                confirmed_intake={
                    "category": "GENERAL_EMERGENCY",
                    "urgency": "P2",
                    "location": {"label": "Fictional destination test scene"},
                },
                scene_latitude=19.01,
                scene_longitude=72.85,
                active_assignment_id=assignment_id,
                active_reservation_id=old_reservation_id,
            )
            session.add(incident)
            await session.flush()
            assignment = AssignmentRecord(
                id=assignment_id,
                incident_id=incident_id,
                ambulance_id=ambulance.id,
                hospital_id=old_hospital.id,
                state="DISPATCHED",
            )
            session.add(assignment)
            await session.flush()
            session.add_all(
                [
                    ReservationRecord(
                        id=old_reservation_id,
                        incident_id=incident_id,
                        hospital_id=old_hospital.id,
                        assignment_id=assignment_id,
                        state="ACCEPTED",
                        resource_code="SIM_ED",
                        units=1,
                        expires_at=datetime.now(UTC) + timedelta(minutes=5),
                        accepted_at=datetime.now(UTC),
                    ),
                    RoutePlanRecord(
                        id=route_id,
                        incident_id=incident_id,
                        assignment_id=assignment_id,
                        leg="B",
                        version=1,
                        provider="GEODESIC_DEMO_FALLBACK",
                        geometry={
                            "type": "LineString",
                            "coordinates": [
                                [72.85, 19.01],
                                [old_hospital.longitude, old_hospital.latitude],
                            ],
                        },
                        distance_m=1000,
                        duration_s=180,
                        stale=False,
                        reason="INITIAL_DISPATCH",
                        network_hash="synthetic-geodesic-fallback-v1",
                    ),
                ]
            )
            ambulance.status = "ASSIGNED"
            ambulance.current_assignment_id = assignment_id
            old_hospital.reserved_units += 1
            replacement_hospital_id = replacement_hospital.id
            replacement_hospital_code = replacement_hospital.code
            replacement_hospital_version = replacement_hospital.version

        dispatcher = {
            "X-Demo-Role": "dispatcher",
            "X-Demo-Subject": "destination-dispatcher",
        }
        offer = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/destination-offers",
            expected_status=200,
            headers=dispatcher | {"If-Match": '"1"'},
            json={
                "expected_incident_version": 1,
                "assignment_id": assignment_id,
                "assignment_version": 1,
                "hospital_id": replacement_hospital_id,
                "hospital_version": replacement_hospital_version,
                "reason_code": "ORIGINAL_DESTINATION_WITHDREW",
            },
        )
        self.assertEqual(offer["state"], "PROPOSED")
        self.assertEqual(offer["incident_version"], 2)

        hospital_headers = {
            "X-Demo-Role": "hospital",
            "X-Demo-Subject": "replacement-hospital",
            "X-Demo-Hospital": replacement_hospital_code,
        }
        held = await self._request_json(
            "POST",
            f"/api/v1/hospital/offers/{offer['id']}/actions/hold",
            expected_status=200,
            headers=hospital_headers | {"If-Match": '"1"'},
            json={"expected_version": 1, "reason_code": "SIMULATED_CAPACITY_HELD"},
        )
        accepted = await self._request_json(
            "POST",
            f"/api/v1/hospital/offers/{offer['id']}/actions/accept",
            expected_status=200,
            headers=hospital_headers | {"If-Match": f'"{held["version"]}"'},
            json={
                "expected_version": held["version"],
                "reason_code": "SIMULATED_REPLACEMENT_ACCEPTED",
            },
        )
        decision = await self._request_json(
            "POST",
            f"/api/v1/incidents/{incident_id}/destination-decisions",
            expected_status=200,
            headers=dispatcher | {"If-Match": '"2"'},
            json={
                "expected_incident_version": 2,
                "assignment_id": assignment_id,
                "assignment_version": 1,
                "replacement_reservation_id": accepted["id"],
                "reservation_version": accepted["version"],
                "decision": "approve",
                "reason_code": "HUMAN_REVIEWED_ACCEPTED_REPLACEMENT",
            },
        )
        self.assertEqual(decision["decision"], "approved")
        self.assertEqual(decision["assignment"]["hospital_id"], replacement_hospital_id)
        self.assertEqual(decision["reservation"]["state"], "ACCEPTED")
        self.assertEqual(decision["route_b"]["version"], 2)
        self.assertEqual(
            decision["route_b"]["geometry"]["coordinates"][-1],
            [replacement_hospital.longitude, replacement_hospital.latitude],
        )

        old_offer = await self._request_json(
            "GET",
            f"/api/v1/hospital/offers/{old_reservation_id}",
            expected_status=200,
        )
        self.assertEqual(old_offer["state"], "RELEASED")

    async def test_openai_budget_admission_uses_persistent_singleton_fence(self) -> None:
        service = self.app.state.service
        service.settings.openai_daily_budget_microusd = 100
        service.settings.openai_project_budget_microusd = 100
        async with self.app.state.database.sessions.begin() as session:
            allowed, reason = await service._admit_openai_budget(session, 60)
            self.assertTrue(allowed)
            self.assertIsNone(reason)
            session.add(
                BudgetLedgerRecord(
                    id=str(uuid.uuid4()),
                    invocation_id=str(uuid.uuid4()),
                    attempt_no=1,
                    provider="openai",
                    model="test-model",
                    budget_date=datetime.now(UTC).date().isoformat(),
                    reserved_microusd=60,
                    actual_microusd=None,
                    state="RESERVED",
                    rate_card_sha256="0" * 64,
                )
            )
        async with self.app.state.database.sessions.begin() as session:
            allowed, reason = await service._admit_openai_budget(session, 50)
            self.assertFalse(allowed)
            self.assertEqual(reason, "DAILY_BUDGET_EXHAUSTED")
            control = await session.get(SystemStateRecord, "openai_budget_control")
            assert control is not None
            self.assertGreaterEqual(control.version, 2)

    async def test_service_read_models_and_fail_closed_boundaries(self) -> None:
        """Read models work offline and invalid commands leave no partial side effects."""

        service = self.app.state.service
        actor = "boundary-test-dispatcher"

        with self.assertRaises(ApplicationError) as invalid_source:
            await service.create_incident(
                source_mode="fax",
                scenario_id="sim-invalid-source",
                client_timezone="Asia/Kolkata",
                actor=actor,
            )
        self.assertEqual(invalid_source.exception.code, "INVALID_SOURCE_MODE")

        with self.assertRaises(ApplicationError) as real_scenario:
            await service.create_incident(
                source_mode="text",
                scenario_id="real-incident-forbidden",
                client_timezone="Asia/Kolkata",
                actor=actor,
            )
        self.assertEqual(real_scenario.exception.code, "SYNTHETIC_SCENARIO_REQUIRED")

        created = await service.create_incident(
            source_mode="text",
            scenario_id=None,
            client_timezone="Asia/Kolkata",
            actor=actor,
        )
        incident_id = str(created["id"])
        self.assertTrue(str(created["scenario_id"]).startswith("demo-freeform-"))

        summaries = await service.list_incidents(status="DRAFT")
        self.assertEqual([item["id"] for item in summaries], [incident_id])
        snapshot = await service.incident_snapshot(incident_id)
        self.assertIsNone(snapshot["assignment"])
        self.assertIsNone(snapshot["reservation"])
        self.assertIsNone(snapshot["allocation_plan"])
        self.assertEqual(snapshot["routes"], [])
        events = await service.incident_events(incident_id)
        self.assertEqual(events[0]["event_type"], "incident_created")
        self.assertEqual(await service.incident_events(incident_id, after_sequence=1), [])

        with self.assertRaises(ApplicationError) as missing_snapshot:
            await service.incident_snapshot("missing-incident")
        self.assertEqual(missing_snapshot.exception.code, "INCIDENT_NOT_FOUND")
        with self.assertRaises(ApplicationError) as missing_events:
            await service.incident_events("missing-incident")
        self.assertEqual(missing_events.exception.code, "INCIDENT_NOT_FOUND")

        with self.assertRaises(ApplicationError) as short_text:
            await service.add_text_input(
                incident_id,
                text="bad",
                expected_version=1,
                actor=actor,
            )
        self.assertEqual(short_text.exception.code, "INVALID_TRANSCRIPT_LENGTH")

        candidates = await service.location_candidates("central market")
        self.assertEqual(candidates[0]["id"], "demo-landmark-central-market")
        self.assertEqual(len(candidates), 5)

        with self.assertRaises(ApplicationError) as unsupported_patch:
            await service.update_intake_draft(
                incident_id,
                patch={"diagnosis": "forbidden"},
                expected_version=1,
                actor=actor,
            )
        self.assertEqual(unsupported_patch.exception.code, "UNSUPPORTED_INTAKE_FIELD")
        with self.assertRaises(ApplicationError) as draft_not_analyzed:
            await service.update_intake_draft(
                incident_id,
                patch={"location_phrase": {"value": "fictional market"}},
                expected_version=1,
                actor=actor,
            )
        self.assertEqual(draft_not_analyzed.exception.code, "INTAKE_NOT_ANALYZED")

        with self.assertRaises(ApplicationError) as invalid_confirmation:
            await service.confirm_intake(
                incident_id,
                expected_version=1,
                category="CLINICAL_DIAGNOSIS_FORBIDDEN",
                urgency="P1",
                location_candidate_id="demo-landmark-central-market",
                latitude=None,
                longitude=None,
                location_label=None,
                reason_code="TEST",
                actor=actor,
            )
        self.assertEqual(invalid_confirmation.exception.code, "INVALID_CONFIRMED_INTAKE")

        with self.assertRaises(ApplicationError) as missing_location:
            await service.confirm_intake(
                incident_id,
                expected_version=1,
                category="GENERAL_EMERGENCY",
                urgency="P2",
                location_candidate_id=None,
                latitude=None,
                longitude=None,
                location_label=None,
                reason_code="TEST",
                actor=actor,
            )
        self.assertEqual(missing_location.exception.code, "CONFIRMED_LOCATION_REQUIRED")

        with self.assertRaises(ApplicationError) as out_of_bounds:
            await service.confirm_intake(
                incident_id,
                expected_version=1,
                category="GENERAL_EMERGENCY",
                urgency="P2",
                location_candidate_id=None,
                latitude=10.0,
                longitude=10.0,
                location_label="fictional out-of-bounds point",
                reason_code="TEST",
                actor=actor,
            )
        self.assertEqual(out_of_bounds.exception.code, "LOCATION_OUTSIDE_STUDY_BOUNDARY")

        ready = await service.add_text_input(
            incident_id,
            text="Synthetic caller near the fictional central market.",
            expected_version=1,
            actor=actor,
        )
        clarification = await service.request_clarification(
            incident_id,
            expected_version=int(ready["version"]),
            question="Which fictional gate is closest?",
            actor=actor,
        )
        self.assertEqual(clarification["status"], "CLARIFICATION_REQUIRED")

        with self.assertRaises(ApplicationError) as allocation_not_allowed:
            await service.create_allocation_plan(
                incident_id,
                expected_version=int(clarification["version"]),
                actor=actor,
            )
        self.assertEqual(allocation_not_allowed.exception.code, "ALLOCATION_NOT_ALLOWED")
        with self.assertRaises(ApplicationError) as no_plan:
            await service.latest_allocation_plan(incident_id)
        self.assertEqual(no_plan.exception.code, "ALLOCATION_PLAN_NOT_FOUND")

        resources = await service.resources()
        self.assertGreater(len(resources["ambulances"]), 0)
        self.assertGreater(len(resources["hospitals"]), 0)
        self.assertEqual(await service.hospital_offers(state="pending", hospital_code="NONE"), [])
        with self.assertRaises(ApplicationError) as no_offer:
            await service.hospital_offer("missing-offer")
        self.assertEqual(no_offer.exception.code, "HOSPITAL_OFFER_NOT_FOUND")
        with self.assertRaises(ApplicationError) as no_checklist:
            await service.update_hospital_checklist_item(
                "missing-item",
                expected_version=1,
                acknowledged=True,
                reason_code="TEST",
                actor=actor,
                hospital_code="SIM-HOSP-01",
            )
        self.assertEqual(no_checklist.exception.code, "HOSPITAL_CHECKLIST_ITEM_NOT_FOUND")
        self.assertIsNone(await service.crew_mission(ambulance_code="NONE"))

        self.assertEqual(await service.incident_routes(incident_id), [])
        with self.assertRaises(ApplicationError) as no_route:
            await service.route_scope("missing-route")
        self.assertEqual(no_route.exception.code, "ROUTE_NOT_FOUND")
        with self.assertRaises(ApplicationError) as bad_replan:
            await service.replan_route("missing-route", reason_code="UNSAFE_REASON", actor=actor)
        self.assertEqual(bad_replan.exception.code, "INVALID_REPLAN_REASON")

        simulation = await service.simulation_status()
        self.assertTrue(simulation["mode"].startswith("SYNTHETIC"))
        self.assertFalse(simulation["running"])
        self.assertFalse(simulation["priority_enabled"])
        self.assertFalse(simulation["controller_configured"])
        self.assertEqual(simulation["traffic_health"], "CONTROLLER_NOT_CONFIGURED")
        stopped = await service.emergency_stop_priority(
            actor=actor,
            reason_code="SYNTHETIC_TEST_KILL_SWITCH",
        )
        self.assertFalse(stopped["priority_enabled"])
        self.assertEqual(stopped["restored_request_count"], 0)

        with self.assertRaises(ApplicationError) as close_without_handoff:
            await service.close_incident(
                incident_id,
                expected_version=int(clarification["version"]),
                actor=actor,
            )
        self.assertEqual(close_without_handoff.exception.code, "HANDOFF_EVIDENCE_REQUIRED")
        with self.assertRaises(ApplicationError) as invalid_resume:
            await service.resolve_manual_intervention(
                incident_id,
                expected_version=int(clarification["version"]),
                resume_status="CLOSED",
                reason_code="TEST",
                actor=actor,
            )
        self.assertEqual(invalid_resume.exception.code, "INVALID_RESUME_STATE")
        with self.assertRaises(ApplicationError) as no_manual_gate:
            await service.resolve_manual_intervention(
                incident_id,
                expected_version=int(clarification["version"]),
                resume_status="AWAITING_DISPATCH",
                reason_code="TEST",
                actor=actor,
            )
        self.assertEqual(no_manual_gate.exception.code, "MANUAL_GATE_NOT_ACTIVE")

        cancelled = await service.cancel_incident(
            incident_id,
            expected_version=int(clarification["version"]),
            reason_code="SYNTHETIC_TEST_CANCEL",
            actor=actor,
        )
        repeated = await service.cancel_incident(
            incident_id,
            expected_version=int(cancelled["version"]),
            reason_code="SYNTHETIC_TEST_CANCEL",
            actor=actor,
        )
        self.assertEqual(repeated["status"], "CANCELLED")
        with self.assertRaises(ApplicationError) as terminal_text:
            await service.add_text_input(
                incident_id,
                text="Another synthetic transcript update.",
                expected_version=int(cancelled["version"]),
                actor=actor,
            )
        self.assertEqual(terminal_text.exception.code, "INCIDENT_TERMINAL")

        with self.assertRaises(ApplicationError) as unknown_experiment:
            await service.create_experiment_run(
                experiment_type="clinical_trial",
                seed=1,
                repetitions=1,
                manifest={},
            )
        self.assertEqual(unknown_experiment.exception.code, "UNKNOWN_EXPERIMENT_TYPE")
        with self.assertRaises(ApplicationError) as bad_repetitions:
            await service.create_experiment_run(
                experiment_type="intake",
                seed=1,
                repetitions=0,
                manifest={},
            )
        self.assertEqual(bad_repetitions.exception.code, "INVALID_REPETITION_COUNT")
        with self.assertRaises(ApplicationError) as no_run:
            await service.experiment_run("missing-run")
        self.assertEqual(no_run.exception.code, "EXPERIMENT_RUN_NOT_FOUND")
        self.assertEqual(await service.list_experiment_runs(), [])
        with self.assertRaises(ApplicationError) as invalid_export:
            await service.create_research_export(["missing-run"])
        self.assertEqual(invalid_export.exception.code, "EXPERIMENT_RUN_NOT_FOUND")

        provider_status = await service.provider_status()
        self.assertEqual(provider_status["fallback"], "deterministic_baseline_only")
        readiness = await service.readiness()
        self.assertTrue(readiness["ready"])
        self.assertTrue(readiness["deterministic_fallback_ready"])
