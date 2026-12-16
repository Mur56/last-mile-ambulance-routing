"""Security-boundary integration tests for idempotency and event streaming."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from starlette.websockets import WebSocketDisconnect

from backend.app.api.dependencies import Principal
from backend.app.main import _idempotency_authorization_fingerprint, create_app
from backend.app.persistence.models import IdempotencyRecord, IncidentRecord
from backend.app.settings import Settings


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "app_env": "test",
        "database_url": f"sqlite+aiosqlite:///{(tmp_path / 'security.sqlite3').as_posix()}",
        "database_url_file": None,
        "demo_auth_enabled": True,
        "enforce_idempotency": True,
        "intake_llm_provider": "ollama",
        "intake_llm_allowed_providers": ["ollama"],
        "remote_llm_allowed": False,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.asyncio
async def test_stale_idempotency_lease_requires_reconciliation(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, idempotency_pending_ttl_s=1))
    body = json.dumps(
        {
            "source_mode": "text",
            "scenario_id": "sim-stale-idempotency-001",
            "client_timezone": "Asia/Kolkata",
        },
        separators=(",", ":"),
    ).encode()
    subject = "stale-lease-dispatcher"
    request_hash = hashlib.sha256(
        b"\n".join(
            (
                b"POST",
                b"/api/v1/incidents",
                b"",
                body,
                _idempotency_authorization_fingerprint(
                    Principal(
                        subject=subject,
                        roles=frozenset({"dispatcher"}),
                        hospital_code=None,
                        ambulance_code=None,
                    )
                ),
            )
        )
    ).hexdigest()
    principal = f"demo:{hashlib.sha256(subject.encode()).hexdigest()}"

    async with app.router.lifespan_context(app):
        async with app.state.database.sessions.begin() as session:
            session.add(
                IdempotencyRecord(
                    id="stale-idempotency-record-000000001",
                    principal=principal,
                    key="stale-lease-1",
                    request_hash=request_hash,
                    response_status=0,
                    response_body={},
                    created_at=datetime.now(UTC) - timedelta(seconds=5),
                )
            )

        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = {
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": subject,
                "Idempotency-Key": "stale-lease-1",
                "Content-Type": "application/json",
            }
            response = await client.post("/api/v1/incidents", headers=headers, content=body)
            assert response.status_code == 409, response.text
            assert response.json()["code"] == "IDEMPOTENT_COMMAND_OUTCOME_UNKNOWN"
            assert response.headers["Idempotency-Replayed"] == "true"

            replay = await client.post("/api/v1/incidents", headers=headers, content=body)
            assert replay.status_code == 409
            assert replay.json()["code"] == "IDEMPOTENT_COMMAND_OUTCOME_UNKNOWN"
            assert replay.headers["Idempotency-Replayed"] == "true"

        async with app.state.database.sessions() as session:
            incident_count = await session.scalar(select(func.count()).select_from(IncidentRecord))
            assert incident_count == 0


def test_websocket_checks_origin_message_size_and_incident_scope(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, websocket_max_message_bytes=256))
    dispatcher = {
        "X-Demo-Role": "dispatcher",
        "X-Demo-Subject": "ws-dispatcher",
        "Idempotency-Key": "ws-create-incident-1",
    }
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/incidents",
            headers=dispatcher,
            json={
                "source_mode": "text",
                "scenario_id": "sim-websocket-security-001",
                "client_timezone": "Asia/Kolkata",
            },
        )
        assert created.status_code == 201, created.text
        incident_id = created.json()["id"]

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                "/ws/v1/events",
                headers={"Origin": "https://untrusted.example.test"},
            ):
                pass

        with client.websocket_connect(
            "/ws/v1/events",
            headers={
                "Origin": "http://localhost:5173",
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "ws-dispatcher",
            },
        ) as websocket:
            websocket.send_json(
                {"type": "subscribe", "incident_id": incident_id, "after_sequence": 0}
            )
            subscribed = websocket.receive_json()
            assert subscribed["type"] == "subscribed"
            assert subscribed["incident_id"] == incident_id

        # The handler must consume the disconnect and finish its in-flight event
        # poll before the application lifespan disposes the async engine.  A
        # checked-out connection here used to be abandoned later by GC.
        pool = app.state.database.engine.sync_engine.pool
        deadline = time.monotonic() + 2.0
        while pool.checkedout() and time.monotonic() < deadline:  # type: ignore[attr-defined]
            time.sleep(0.01)
        assert pool.checkedout() == 0  # type: ignore[attr-defined]

        with client.websocket_connect(
            "/ws/v1/events",
            headers={
                "Origin": "http://localhost:5173",
                "X-Demo-Role": "hospital",
                "X-Demo-Hospital": "SIM-HOSP-WRONG",
            },
        ) as websocket:
            websocket.send_json(
                {"type": "subscribe", "incident_id": incident_id, "after_sequence": 0}
            )
            forbidden = websocket.receive_json()
            assert forbidden == {"type": "error", "code": "INCIDENT_SCOPE_FORBIDDEN"}

        with client.websocket_connect(
            "/ws/v1/events",
            headers={
                "Origin": "http://localhost:5173",
                "X-Demo-Role": "researcher",
            },
        ) as websocket:
            websocket.send_json(
                {"type": "subscribe", "incident_id": incident_id, "after_sequence": 0}
            )
            forbidden = websocket.receive_json()
            assert forbidden == {"type": "error", "code": "INCIDENT_SCOPE_FORBIDDEN"}

        with client.websocket_connect(
            "/ws/v1/events",
            headers={
                "Origin": "http://localhost:5173",
                "X-Demo-Role": "dispatcher",
            },
        ) as websocket:
            websocket.send_text("x" * 257)
            too_large = websocket.receive_json()
            assert too_large == {"type": "error", "code": "MESSAGE_TOO_LARGE"}


@pytest.mark.asyncio
async def test_idempotency_replay_is_bound_to_current_authorization(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    body = {
        "source_mode": "text",
        "scenario_id": "sim-idempotency-authz-001",
        "client_timezone": "Asia/Kolkata",
    }
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            dispatcher_headers = {
                "X-Demo-Role": "dispatcher",
                "X-Demo-Subject": "same-operator",
                "Idempotency-Key": "authz-bound-key-1",
            }
            created = await client.post("/api/v1/incidents", headers=dispatcher_headers, json=body)
            assert created.status_code == 201, created.text

            downgraded = await client.post(
                "/api/v1/incidents",
                headers=dispatcher_headers | {"X-Demo-Role": "researcher"},
                json=body,
            )
            assert downgraded.status_code == 409
            assert downgraded.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
            assert "Idempotency-Replayed" not in downgraded.headers

            forbidden_headers = {
                "X-Demo-Role": "researcher",
                "X-Demo-Subject": "eventual-dispatcher",
                "Idempotency-Key": "forbidden-not-cached-1",
            }
            forbidden = await client.post("/api/v1/incidents", headers=forbidden_headers, json=body)
            assert forbidden.status_code == 403
            authorized = await client.post(
                "/api/v1/incidents",
                headers=forbidden_headers | {"X-Demo-Role": "dispatcher"},
                json=body | {"scenario_id": "sim-idempotency-authz-002"},
            )
            assert authorized.status_code == 201, authorized.text


@pytest.mark.asyncio
async def test_read_endpoints_apply_role_and_resource_scope(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            dispatcher = {"X-Demo-Role": "dispatcher", "X-Demo-Subject": "scope-dispatcher"}
            created = await client.post(
                "/api/v1/incidents",
                headers=dispatcher | {"Idempotency-Key": "scope-create-1"},
                json={
                    "source_mode": "text",
                    "scenario_id": "sim-read-scope-001",
                    "client_timezone": "Asia/Kolkata",
                },
            )
            assert created.status_code == 201, created.text
            incident_id = created.json()["id"]

            researcher = {"X-Demo-Role": "researcher"}
            assert (await client.get("/api/v1/incidents", headers=researcher)).status_code == 403
            assert (
                await client.get("/api/v1/research/experiment-runs", headers=researcher)
            ).status_code == 200
            assert (
                await client.get("/api/v1/research/experiment-runs", headers=dispatcher)
            ).status_code == 403

            hospital_without_scope = {"X-Demo-Role": "hospital"}
            hospital_list = await client.get("/api/v1/incidents", headers=hospital_without_scope)
            assert hospital_list.status_code == 403
            assert hospital_list.json()["code"] == "HOSPITAL_SCOPE_REQUIRED"

            scoped_hospital = {
                "X-Demo-Role": "hospital",
                "X-Demo-Hospital": "SIM-HOSP-SOUTH",
            }
            scoped_list = await client.get("/api/v1/incidents", headers=scoped_hospital)
            assert scoped_list.status_code == 200
            assert scoped_list.json()["items"] == []
            unrelated = await client.get(
                f"/api/v1/incidents/{incident_id}/snapshot", headers=scoped_hospital
            )
            assert unrelated.status_code == 403
            assert unrelated.json()["code"] == "HOSPITAL_SCOPE_FORBIDDEN"

            assert (await client.get("/api/v1/resources", headers=dispatcher)).status_code == 200
            assert (
                await client.get("/api/v1/resources", headers=scoped_hospital)
            ).status_code == 403
