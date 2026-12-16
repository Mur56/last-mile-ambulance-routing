"""HTTP integration checks for the production-like bearer-token branch."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.main import create_app
from backend.app.security import EventStreamTicketStore, OIDCPrincipal, OIDCValidationError
from backend.app.settings import Settings


class _ValidatorDouble:
    async def validate_authorization(self, authorization: str | None) -> OIDCPrincipal:
        if authorization not in {"Bearer integration-token", "Bearer refreshed-token"}:
            raise OIDCValidationError("TOKEN_CLAIMS_INVALID")
        return OIDCPrincipal(
            subject="oidc-dispatcher-1",
            roles=frozenset({"dispatcher", "auditor"}),
            token_expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )


class _TicketValkeyDouble:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.rates: dict[str, int] = {}

    async def eval(self, script: str, numkeys: int, *keys_and_args: str) -> int:
        assert "INCR" in script and numkeys == 1
        key = keys_and_args[0]
        self.rates[key] = self.rates.get(key, 0) + 1
        return self.rates[key]

    async def set(
        self, name: str, value: str, *, ex: int, nx: bool
    ) -> bool:
        assert ex <= 30 and nx
        if name in self.values:
            return False
        self.values[name] = value
        return True

    async def getdel(self, name: str) -> str | None:
        return self.values.pop(name, None)

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_oidc_principal_reaches_role_dependency(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'oidc.sqlite3').as_posix()}",
        database_url_file=None,
        demo_auth_enabled=False,
        enforce_idempotency=True,
        idempotency_max_body_bytes=1_024,
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        app.state.oidc_validator = _ValidatorDouble()
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer integration-token"},
            )
            assert response.status_code == 200, response.text
            payload: dict[str, Any] = response.json()
            assert payload["user_id"] == "oidc-dispatcher-1"
            assert payload["roles"] == ["auditor", "dispatcher"]
            assert payload["demo_auth"] is False

            rejected = await client.get("/api/v1/auth/me")
            assert rejected.status_code == 401
            assert rejected.json()["code"] == "OIDC_SESSION_REQUIRED"

            protected_read = await client.get("/api/v1/resources")
            assert protected_read.status_code == 401
            assert protected_read.json()["code"] == "OIDC_SESSION_REQUIRED"

            incident_body = {
                "source_mode": "text",
                "scenario_id": "sim-oidc-idempotency-001",
                "client_timezone": "Asia/Kolkata",
            }
            first = await client.post(
                "/api/v1/incidents",
                headers={
                    "Authorization": "Bearer integration-token",
                    "Idempotency-Key": "oidc-stable-subject-1",
                },
                json=incident_body,
            )
            assert first.status_code == 201, first.text
            replay = await client.post(
                "/api/v1/incidents",
                headers={
                    "Authorization": "Bearer refreshed-token",
                    "Idempotency-Key": "oidc-stable-subject-1",
                },
                json=incident_body,
            )
            assert replay.status_code == 201, replay.text
            assert replay.headers["Idempotency-Replayed"] == "true"
            assert replay.json()["id"] == first.json()["id"]

            oversized = await client.post(
                "/api/v1/incidents",
                headers={
                    "Authorization": "Bearer integration-token",
                    "Idempotency-Key": "oidc-oversized-1",
                    "Content-Type": "application/json",
                },
                content=b"x" * 1_025,
            )
            assert oversized.status_code == 413
            assert oversized.json()["code"] == "REQUEST_BODY_TOO_LARGE"


def test_oidc_browser_websocket_ticket_is_scoped_echoed_and_single_use(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'oidc-ws.sqlite3').as_posix()}",
        database_url_file=None,
        demo_auth_enabled=False,
        enforce_idempotency=True,
        valkey_ephemeral_url="valkey://127.0.0.1:6379/0",
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        app.state.oidc_validator = _ValidatorDouble()
        app.state.event_stream_tickets = EventStreamTicketStore(
            settings,
            _TicketValkeyDouble(),
        )
        authorization = {"Authorization": "Bearer integration-token"}
        created = client.post(
            "/api/v1/incidents",
            headers=authorization | {"Idempotency-Key": "oidc-ws-incident-1"},
            json={
                "source_mode": "text",
                "scenario_id": "sim-oidc-ws-001",
                "client_timezone": "Asia/Kolkata",
            },
        )
        assert created.status_code == 201, created.text
        incident_id = created.json()["id"]

        ticket_response = client.post(
            "/api/v1/event-stream-tickets",
            headers=authorization | {"Origin": "http://localhost:5173"},
            json={"incident_id": incident_id, "after_sequence": 0},
        )
        assert ticket_response.status_code == 201, ticket_response.text
        assert ticket_response.headers["Cache-Control"] == "no-store"
        ticket = ticket_response.json()["websocket_subprotocol"]
        assert ticket not in str(ticket_response.request.url)

        with client.websocket_connect(
            "/ws/v1/events",
            headers={"Origin": "http://localhost:5173"},
            subprotocols=[ticket],
        ) as websocket:
            assert websocket.accepted_subprotocol == ticket
            websocket.send_json(
                {"type": "subscribe", "incident_id": incident_id, "after_sequence": 0}
            )
            subscribed = websocket.receive_json()
            assert subscribed["type"] == "subscribed"
            assert subscribed["incident_id"] == incident_id

        with pytest.raises(WebSocketDisconnect) as replay:
            with client.websocket_connect(
                "/ws/v1/events",
                headers={"Origin": "http://localhost:5173"},
                subprotocols=[ticket],
            ):
                pass
        assert replay.value.code == 4401

        forbidden_origin = client.post(
            "/api/v1/event-stream-tickets",
            headers=authorization | {"Origin": "https://untrusted.example.test"},
            json={"incident_id": incident_id, "after_sequence": 0},
        )
        assert forbidden_origin.status_code == 403
        assert forbidden_origin.json()["code"] == "EVENT_STREAM_ORIGIN_FORBIDDEN"
