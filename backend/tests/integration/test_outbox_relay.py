from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.app.application.service import LastMileService
from backend.app.events.relay import ValkeyOutboxRelay
from backend.app.persistence.database import Database
from backend.app.persistence.events import append_domain_event
from backend.app.persistence.models import EventRecord, IncidentRecord, OutboxRecord, utc_now
from backend.app.settings import Settings


class _FakeStreamClient:
    def __init__(self, outcomes: list[str | bytes | Exception]) -> None:
        self.outcomes = outcomes
        self.calls: list[dict[str, object]] = []
        self.closed = False

    async def xadd(
        self,
        name: str,
        fields: Mapping[str, str],
        *,
        maxlen: int,
        approximate: bool,
    ) -> str | bytes:
        self.calls.append(
            {
                "name": name,
                "fields": dict(fields),
                "maxlen": maxlen,
                "approximate": approximate,
            }
        )
        if not self.outcomes:
            raise AssertionError("Unexpected XADD call")
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def aclose(self) -> None:
        self.closed = True


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'relay.sqlite3').as_posix()}",
        database_url_file=None,
        demo_auth_enabled=True,
        enforce_idempotency=False,
        valkey_events_url="valkey://127.0.0.1:6379/0",
        valkey_retry_base_s=2.0,
        valkey_retry_max_s=8.0,
        valkey_outbox_batch_size=10,
        valkey_stream_maxlen=100,
        valkey_stream_key="domain-events:v1:test",
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
        audio_quarantine_dir=tmp_path / "quarantine",
        audio_promoted_dir=tmp_path / "promoted",
    )


@asynccontextmanager
async def _runtime(
    tmp_path: Path,
) -> AsyncIterator[tuple[Settings, Database, LastMileService]]:
    settings = _settings(tmp_path)
    database = Database(settings)
    await database.initialize()
    try:
        yield settings, database, LastMileService(settings, database)
    finally:
        await database.close()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def _event_and_outbox(
    database: Database, incident_id: str, incident_sequence: int
) -> tuple[EventRecord, OutboxRecord]:
    async with database.sessions() as session:
        event = await session.scalar(
            select(EventRecord).where(
                EventRecord.incident_id == incident_id,
                EventRecord.incident_sequence == incident_sequence,
            )
        )
        assert event is not None
        outbox = await session.scalar(select(OutboxRecord).where(OutboxRecord.event_id == event.id))
        assert outbox is not None
        return event, outbox


@pytest.mark.integration
async def test_relay_retries_with_backoff_and_keeps_stable_duplicate_event_id(
    tmp_path: Path,
) -> None:
    async with _runtime(tmp_path) as (settings, database, service):
        created = await service.create_incident(
            source_mode="text",
            scenario_id="sim-relay-retry",
            client_timezone="Asia/Kolkata",
            actor="relay-retry-test",
        )
        incident_id = str(created["id"])
        event, original = await _event_and_outbox(database, incident_id, 1)

        # The first XADD may have reached Valkey, but an invalid response leaves
        # PostgreSQL pending. The retry must carry the same logical event ID.
        client = _FakeStreamClient(["invalid-stream-id", "1700000000000-0"])
        relay = ValkeyOutboxRelay(settings, database, client)
        before_attempt = utc_now()
        first = await relay.publish_once(limit=1)
        after_attempt = utc_now()

        assert first.published == 0
        assert first.failed == 1
        _, failed = await _event_and_outbox(database, incident_id, 1)
        assert failed.id == original.id
        assert failed.state == "PENDING"
        assert failed.attempt_count == 1
        assert failed.stream_id is None
        assert failed.last_error_code == "VALUEERROR"
        due_at = _aware(failed.next_attempt_at)
        assert _aware(before_attempt) + timedelta(seconds=1.9) <= due_at
        assert due_at <= _aware(after_attempt) + timedelta(seconds=2.1)

        async with database.sessions.begin() as session:
            due = await session.get(OutboxRecord, failed.id, with_for_update=True)
            assert due is not None
            due.next_attempt_at = utc_now() - timedelta(seconds=1)

        second = await relay.publish_once(limit=1)
        assert second.published == 1
        assert second.failed == 0
        _, published = await _event_and_outbox(database, incident_id, 1)
        assert published.state == "PUBLISHED"
        assert published.attempt_count == 2
        assert published.stream_id == "1700000000000-0"
        assert published.published_at is not None
        assert published.last_error_code is None

        assert [call["fields"]["event_id"] for call in client.calls] == [event.id, event.id]  # type: ignore[index]
        assert all(call["name"] == settings.valkey_stream_key for call in client.calls)
        assert all(call["maxlen"] == settings.valkey_stream_maxlen for call in client.calls)
        assert all(call["approximate"] is True for call in client.calls)


@pytest.mark.integration
async def test_relay_blocks_later_sequence_for_failed_incident_but_allows_another_incident(
    tmp_path: Path,
) -> None:
    async with _runtime(tmp_path) as (settings, database, service):
        incident_a = await service.create_incident(
            source_mode="text",
            scenario_id="sim-relay-order-a",
            client_timezone="Asia/Kolkata",
            actor="relay-order-test",
        )
        incident_a_id = str(incident_a["id"])
        async with database.sessions.begin() as session:
            aggregate = await session.get(IncidentRecord, incident_a_id, with_for_update=True)
            assert aggregate is not None
            event_a2 = await append_domain_event(
                session,
                aggregate,
                "relay_order_probe",
                {"sequence": 2},
                "relay-order-test",
            )

        incident_b = await service.create_incident(
            source_mode="text",
            scenario_id="sim-relay-order-b",
            client_timezone="Asia/Kolkata",
            actor="relay-order-test",
        )
        incident_b_id = str(incident_b["id"])
        event_a1, outbox_a1 = await _event_and_outbox(database, incident_a_id, 1)
        event_b1, _ = await _event_and_outbox(database, incident_b_id, 1)

        client = _FakeStreamClient(
            [
                RuntimeError("VALKEY_TEMPORARILY_UNAVAILABLE"),
                "1700000000100-0",
                "1700000000200-0",
                "1700000000300-0",
            ]
        )
        relay = ValkeyOutboxRelay(settings, database, client)

        failed = await relay.publish_once(limit=1)
        assert failed.failed == 1
        assert client.calls[0]["fields"]["event_id"] == event_a1.id  # type: ignore[index]

        while_a_is_backing_off = await relay.publish_once(limit=2)
        assert while_a_is_backing_off.published == 1
        assert while_a_is_backing_off.failed == 0
        assert [call["fields"]["event_id"] for call in client.calls] == [  # type: ignore[index]
            event_a1.id,
            event_b1.id,
        ]

        _, still_blocking = await _event_and_outbox(database, incident_a_id, 1)
        _, blocked_later = await _event_and_outbox(database, incident_a_id, 2)
        _, other_incident = await _event_and_outbox(database, incident_b_id, 1)
        assert still_blocking.state == "PENDING"
        assert blocked_later.state == "PENDING"
        assert other_incident.state == "PUBLISHED"

        async with database.sessions.begin() as session:
            due = await session.get(OutboxRecord, outbox_a1.id, with_for_update=True)
            assert due is not None
            due.next_attempt_at = utc_now() - timedelta(seconds=1)

        resumed = await relay.publish_once(limit=2)
        assert resumed.published == 2
        assert resumed.failed == 0
        assert [call["fields"]["event_id"] for call in client.calls] == [  # type: ignore[index]
            event_a1.id,
            event_b1.id,
            event_a1.id,
            event_a2.id,
        ]
