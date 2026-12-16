from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from backend.app.security.event_stream_tickets import (
    EventStreamTicketError,
    EventStreamTicketStore,
)
from backend.app.settings import Settings


class _FakeValkey:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.rates: dict[str, int] = {}
        self.closed = False

    async def eval(self, script: str, numkeys: int, *keys_and_args: str) -> int:
        assert "INCR" in script
        assert numkeys == 1
        key = keys_and_args[0]
        self.rates[key] = self.rates.get(key, 0) + 1
        return self.rates[key]

    async def set(
        self,
        name: str,
        value: str,
        *,
        ex: int,
        nx: bool,
    ) -> bool:
        assert 1 <= ex <= 30
        assert nx is True
        if name in self.values:
            return False
        self.values[name] = value
        return True

    async def getdel(self, name: str) -> str | None:
        return self.values.pop(name, None)

    async def aclose(self) -> None:
        self.closed = True


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "intake_llm_provider": "ollama",
        "intake_llm_allowed_providers": ["ollama"],
        "remote_llm_allowed": False,
        "websocket_ticket_ttl_s": 30,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.asyncio
async def test_ticket_is_hashed_at_rest_and_consumed_exactly_once() -> None:
    now = datetime(2026, 8, 2, 1, 2, 3, tzinfo=UTC)
    client = _FakeValkey()
    store = EventStreamTicketStore(_settings(), client, clock=lambda: now)

    issued = await store.issue(
        subject="oidc-dispatcher",
        roles=frozenset({"dispatcher", "auditor"}),
        hospital_code=None,
        ambulance_code=None,
        incident_id="incident-1",
        after_sequence=7,
        allowed_origin="https://app.example.test",
        token_expires_at=now + timedelta(minutes=5),
    )

    opaque = issued.websocket_subprotocol.rsplit(".", 1)[1]
    assert opaque not in " ".join(client.values)
    assert opaque not in " ".join(client.values.values())
    redeemed = await store.consume(
        issued.websocket_subprotocol,
        origin="https://app.example.test",
    )
    assert redeemed is not None
    assert redeemed.subject == "oidc-dispatcher"
    assert redeemed.roles == frozenset({"dispatcher", "auditor"})
    assert redeemed.incident_id == "incident-1"
    assert redeemed.after_sequence == 7
    assert await store.consume(
        issued.websocket_subprotocol,
        origin="https://app.example.test",
    ) is None


@pytest.mark.asyncio
async def test_origin_mismatch_invalidates_ticket_without_revealing_property() -> None:
    now = datetime(2026, 8, 2, tzinfo=UTC)
    store = EventStreamTicketStore(_settings(), _FakeValkey(), clock=lambda: now)
    issued = await store.issue(
        subject="operator",
        roles=frozenset({"dispatcher"}),
        hospital_code=None,
        ambulance_code=None,
        incident_id="incident-2",
        after_sequence=0,
        allowed_origin="https://app.example.test",
        token_expires_at=now + timedelta(minutes=1),
    )

    assert await store.consume(
        issued.websocket_subprotocol,
        origin="https://evil.example.test",
    ) is None
    assert await store.consume(
        issued.websocket_subprotocol,
        origin="https://app.example.test",
    ) is None


@pytest.mark.asyncio
async def test_ticket_rate_limit_is_atomic_per_subject_and_incident() -> None:
    now = datetime(2026, 8, 2, tzinfo=UTC)
    store = EventStreamTicketStore(
        _settings(websocket_ticket_rate_limit=1),
        _FakeValkey(),
        clock=lambda: now,
    )
    arguments = {
        "subject": "operator",
        "roles": frozenset({"dispatcher"}),
        "hospital_code": None,
        "ambulance_code": None,
        "incident_id": "incident-3",
        "after_sequence": 0,
        "allowed_origin": "https://app.example.test",
        "token_expires_at": now + timedelta(minutes=1),
    }
    await store.issue(**arguments)
    with pytest.raises(EventStreamTicketError, match="EVENT_STREAM_TICKET_RATE_LIMITED"):
        await store.issue(**arguments)
