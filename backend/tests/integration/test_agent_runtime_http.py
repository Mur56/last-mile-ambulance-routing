from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, cast

import httpx
from sqlalchemy import func, select

from backend.app.main import create_app
from backend.app.persistence.models import (
    AssignmentRecord,
    PriorityRequestRecord,
    ReservationRecord,
    RoutePlanRecord,
)
from backend.app.settings import Settings


class AgentRuntimeHttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        temporary_root = Path(self._temporary_directory.name)
        settings = Settings(
            _env_file=None,
            app_env="test",
            database_url=(
                f"sqlite+aiosqlite:///{(temporary_root / 'agent-http.sqlite3').as_posix()}"
            ),
            database_url_file=None,
            demo_auth_enabled=True,
            enforce_idempotency=False,
            intake_llm_provider="ollama",
            intake_llm_allowed_providers=["ollama"],
            remote_llm_allowed=False,
            audio_quarantine_dir=temporary_root / "quarantine",
            audio_promoted_dir=temporary_root / "promoted",
        )
        self.app = create_app(settings)
        self._lifespan = self.app.router.lifespan_context(self.app)
        await self._lifespan.__aenter__()
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        self.dispatcher = {
            "X-Demo-Role": "dispatcher",
            "X-Demo-Subject": "agent-test-dispatcher",
        }

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self._lifespan.__aexit__(None, None, None)
        self._temporary_directory.cleanup()

    async def _json(
        self,
        method: str,
        path: str,
        *,
        status: int,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        response = await self.client.request(method, path, json=body, headers=headers)
        self.assertEqual(response.status_code, status, response.text)
        payload = response.json()
        self.assertIsInstance(payload, dict)
        return cast(dict[str, Any], payload)

    async def test_propose_approve_and_separately_commit_durable_command(self) -> None:
        manifest = await self._json(
            "GET",
            "/api/v1/agent-runtime/manifest",
            status=200,
            headers=self.dispatcher,
        )
        self.assertEqual(manifest["decision_agent_count"], 5)
        self.assertEqual(len(manifest["agent_types"]), 5)
        self.assertTrue(manifest["proposal_only"])
        self.assertTrue(manifest["durable_workflow_checkpoints"])
        self.assertTrue(manifest["separate_command_commit_required"])

        created = await self._json(
            "POST",
            "/api/v1/incidents",
            status=201,
            headers=self.dispatcher,
            body={
                "source_mode": "text",
                "scenario_id": "sim-agent-http",
                "client_timezone": "Asia/Kolkata",
            },
        )
        incident_id = str(created["id"])
        ready = await self._json(
            "POST",
            f"/api/v1/incidents/{incident_id}/text-input",
            status=200,
            headers=self.dispatcher | {"If-Match": '"1"'},
            body={
                "text": "Synthetic caller near a fictional Mumbai landmark.",
                "expected_incident_version": 1,
            },
        )
        before = await self._json("GET", f"/api/v1/incidents/{incident_id}/snapshot", status=200)

        proposal = await self._json(
            "POST",
            f"/api/v1/incidents/{incident_id}/agent-proposals",
            status=201,
            headers=self.dispatcher | {"If-Match": f'"{ready["version"]}"'},
            body={
                "expected_incident_version": ready["version"],
                "owner": "INTAKE",
            },
        )
        self.assertEqual(proposal["owner"], "INTAKE")
        self.assertEqual(proposal["gate"]["state"], "PENDING")
        self.assertEqual(proposal["execution_state"], "WAITING_HUMAN")

        approved = await self._json(
            "POST",
            f"/api/v1/agent-proposals/{proposal['id']}/gate-decisions",
            status=200,
            headers=self.dispatcher | {"If-Match": f'"{ready["version"]}"'},
            body={
                "expected_incident_version": ready["version"],
                "decision": "approve",
                "reason_code": "SYNTHETIC_PROPOSAL_REVIEWED",
            },
        )
        self.assertEqual(approved["gate"]["state"], "APPROVED")
        self.assertEqual(approved["execution_state"], "COMMAND_AUTHORIZED_AWAITING_COMMIT")
        self.assertTrue(approved["safety"]["allowed"])
        self.assertTrue(approved["execution_contract"]["command_authorized"])
        self.assertFalse(approved["execution_contract"]["command_committed"])
        self.assertFalse(approved["execution_contract"]["dispatch_committed"])
        self.assertFalse(approved["execution_contract"]["hospital_action_committed"])
        self.assertFalse(approved["execution_contract"]["route_activated"])
        self.assertFalse(approved["execution_contract"]["signal_actuated"])

        after_approval = await self._json(
            "GET", f"/api/v1/incidents/{incident_id}/snapshot", status=200
        )
        self.assertEqual(after_approval["incident"]["version"], before["incident"]["version"])
        self.assertGreater(after_approval["last_event_sequence"], before["last_event_sequence"])
        command_id = str(approved["authorized_command_id"])
        committed = await self._json(
            "POST",
            f"/api/v1/workflow-commands/{command_id}/commit",
            status=200,
            headers=self.dispatcher | {"If-Match": f'"{ready["version"]}"'},
            body={
                "expected_incident_version": ready["version"],
                "reason_code": "AUTHORIZED_SYNTHETIC_WORKFLOW_COMMIT",
            },
        )
        self.assertEqual(committed["state"], "COMMITTED")
        self.assertFalse(committed["result"]["external_actuator_performed"])
        after_commit = await self._json(
            "GET", f"/api/v1/incidents/{incident_id}/snapshot", status=200
        )
        self.assertEqual(after_commit["incident"]["version"], ready["version"] + 1)
        listed = await self._json(
            "GET",
            f"/api/v1/incidents/{incident_id}/agent-proposals",
            status=200,
            headers=self.dispatcher,
        )
        self.assertEqual(len(listed["items"]), 1)
        self.assertEqual(listed["items"][0]["execution_state"], "COMMAND_COMMITTED")
        commands = await self._json(
            "GET",
            f"/api/v1/incidents/{incident_id}/workflow-commands",
            status=200,
            headers=self.dispatcher,
        )
        self.assertEqual(commands["items"][0]["state"], "COMMITTED")

        async with self.app.state.database.sessions() as session:
            for model in (
                AssignmentRecord,
                ReservationRecord,
                RoutePlanRecord,
                PriorityRequestRecord,
            ):
                count = await session.scalar(select(func.count()).select_from(model))
                self.assertEqual(count, 0)


if __name__ == "__main__":
    unittest.main()
