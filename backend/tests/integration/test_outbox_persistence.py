from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from backend.app.events import canonical_json, canonical_sha256
from backend.app.main import create_app
from backend.app.persistence.events import append_domain_event
from backend.app.persistence.models import EventRecord, IncidentRecord, OutboxRecord
from backend.app.settings import Settings


def _settings(tmp_path: Path, *, valkey_events_url: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'outbox.sqlite3').as_posix()}",
        database_url_file=None,
        demo_auth_enabled=True,
        enforce_idempotency=False,
        valkey_events_url=valkey_events_url,
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
        audio_quarantine_dir=tmp_path / "quarantine",
        audio_promoted_dir=tmp_path / "promoted",
    )


@pytest.mark.integration
async def test_event_outbox_commit_is_content_minimal_and_rollback_is_atomic(
    tmp_path: Path,
) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        service = app.state.service
        database = app.state.database
        canary = "sim-outbox-payload-CONTENT-MUST-NOT-ENTER-VALKEY"

        created = await service.create_incident(
            source_mode="text",
            scenario_id=canary,
            client_timezone="Asia/Kolkata",
            actor="outbox-persistence-test",
        )
        incident_id = str(created["id"])

        async with database.sessions() as session:
            event = await session.scalar(
                select(EventRecord).where(EventRecord.incident_id == incident_id)
            )
            assert event is not None
            outbox = await session.scalar(
                select(OutboxRecord).where(OutboxRecord.event_id == event.id)
            )
            assert outbox is not None
            assert outbox.state == "PENDING"
            assert outbox.attempt_count == 0
            assert outbox.envelope_sha256 == canonical_sha256(outbox.envelope)
            assert outbox.envelope["payload_sha256"] == canonical_sha256(event.payload)
            assert outbox.envelope["event_id"] == event.id
            assert outbox.envelope["incident_sequence"] == 1
            assert set(outbox.envelope) == {
                "envelope_version",
                "event_id",
                "incident_id",
                "incident_sequence",
                "event_schema_version",
                "event_type",
                "aggregate_type",
                "aggregate_id",
                "aggregate_sequence",
                "payload_sha256",
            }
            assert canary in canonical_json(event.payload)
            assert canary not in canonical_json(outbox.envelope)
            assert event.actor not in canonical_json(outbox.envelope)

        with pytest.raises(RuntimeError, match="force transaction rollback"):
            async with database.sessions.begin() as session:
                incident = await session.get(IncidentRecord, incident_id, with_for_update=True)
                assert incident is not None
                incident.status = "ROLLBACK_SENTINEL"
                await append_domain_event(
                    session,
                    incident,
                    "rollback_probe",
                    {"content_canary": "ROLLBACK-CONTENT-MUST-NOT-PERSIST"},
                    "outbox-persistence-test",
                )
                raise RuntimeError("force transaction rollback")

        async with database.sessions() as session:
            incident = await session.get(IncidentRecord, incident_id)
            event_count = await session.scalar(
                select(func.count())
                .select_from(EventRecord)
                .where(EventRecord.incident_id == incident_id)
            )
            outbox_count = await session.scalar(
                select(func.count())
                .select_from(OutboxRecord)
                .join(EventRecord, OutboxRecord.event_id == EventRecord.id)
                .where(EventRecord.incident_id == incident_id)
            )

            assert incident is not None
            assert incident.status == "DRAFT"
            assert incident.last_event_sequence == 1
            assert event_count == 1
            assert outbox_count == 1


@pytest.mark.integration
async def test_api_commits_to_database_when_valkey_is_unreachable(tmp_path: Path) -> None:
    settings = _settings(tmp_path, valkey_events_url="valkey://127.0.0.1:1/0")
    app = create_app(settings)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/api/v1/incidents",
                headers={
                    "X-Demo-Role": "dispatcher",
                    "X-Demo-Subject": "degraded-mode-dispatcher",
                },
                json={
                    "source_mode": "text",
                    "scenario_id": "sim-valkey-unreachable",
                    "client_timezone": "Asia/Kolkata",
                },
            )

        assert response.status_code == 201, response.text
        response_correlation_id = response.headers["X-Correlation-ID"]
        incident_id = str(response.json()["id"])
        async with app.state.database.sessions() as session:
            event = await session.scalar(
                select(EventRecord).where(EventRecord.incident_id == incident_id)
            )
            assert event is not None
            assert event.correlation_id == response_correlation_id
            outbox = await session.scalar(
                select(OutboxRecord).where(OutboxRecord.event_id == event.id)
            )
            assert outbox is not None
            assert outbox.state == "PENDING"
            assert outbox.stream_id is None


@pytest.mark.integration
async def test_causal_event_inherits_correlation_and_incident_aggregate_sequence(
    tmp_path: Path,
) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        created = await app.state.service.create_incident(
            source_mode="text",
            scenario_id="sim-causal-event-chain",
            client_timezone="Asia/Kolkata",
            actor="causal-event-test",
        )
        incident_id = str(created["id"])
        async with app.state.database.sessions.begin() as session:
            incident = await session.get(IncidentRecord, incident_id, with_for_update=True)
            cause = await session.scalar(
                select(EventRecord).where(EventRecord.incident_id == incident_id)
            )
            assert incident is not None
            assert cause is not None
            effect = await append_domain_event(
                session,
                incident,
                "causal_followup_probe",
                {"participant_free": True},
                "causal-event-test",
                causation_id=cause.id,
            )

        assert effect.causation_id == cause.id
        assert effect.correlation_id == cause.correlation_id
        assert effect.incident_sequence == 2
        assert effect.aggregate_type == "incident"
        assert effect.aggregate_sequence == 2


@pytest.mark.integration
async def test_public_audio_flow_persists_content_free_event_outbox_twins(
    tmp_path: Path,
) -> None:
    app = create_app(_settings(tmp_path))
    headers = {
        "X-Demo-Role": "dispatcher",
        "X-Demo-Subject": "outbox-audio-test-dispatcher",
    }

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            listing_response = await client.get("/api/v1/synthetic-audio-assets", headers=headers)
            assert listing_response.status_code == 200, listing_response.text
            asset = listing_response.json()["items"][0]
            content_response = await client.get(asset["content_endpoint"], headers=headers)
            assert content_response.status_code == 200, content_response.text
            content = content_response.content

            incident_response = await client.post(
                "/api/v1/incidents",
                headers=headers,
                json={
                    "source_mode": "audio",
                    "scenario_id": asset["scenario_id"],
                    "client_timezone": "Asia/Kolkata",
                },
            )
            assert incident_response.status_code == 201, incident_response.text
            incident = incident_response.json()

            audio_session_response = await client.post(
                f"/api/v1/incidents/{incident['id']}/audio-sessions",
                headers=headers | {"If-Match": '"1"'},
                json={
                    "expected_incident_version": 1,
                    "source_mode": "SYNTHETIC_OPERATIONAL",
                    "asset_key": asset["key"],
                    "asset_version": asset["version"],
                    "chunk_plan_version": asset["chunk_plan"]["version"],
                },
            )
            assert audio_session_response.status_code == 201, audio_session_response.text
            audio_session = audio_session_response.json()

            for item in audio_session["chunk_plan"]["chunks"]:
                start = int(item["offset"])
                chunk = content[start : start + int(item["length"])]
                chunk_response = await client.put(
                    f"/api/v1/audio-sessions/{audio_session['id']}/chunks/{item['sequence']}",
                    headers=headers
                    | {
                        "Content-Type": asset["mime_type"],
                        "X-Content-SHA256": hashlib.sha256(chunk).hexdigest(),
                    },
                    content=chunk,
                )
                assert chunk_response.status_code == 200, chunk_response.text

            status_response = await client.get(
                f"/api/v1/audio-sessions/{audio_session['id']}", headers=headers
            )
            assert status_response.status_code == 200, status_response.text
            status = status_response.json()
            assert status["missing_sequences"] == []

            finalized_response = await client.post(
                f"/api/v1/audio-sessions/{audio_session['id']}/finalize",
                headers=headers | {"If-Match": f'"{status["version"]}"'},
                json={
                    "expected_session_version": status["version"],
                    "expected_incident_version": status["incident_version"],
                },
            )
            assert finalized_response.status_code == 200, finalized_response.text
            finalized = finalized_response.json()
            assert finalized["state"] == "FINALIZED"
            transcript_text = finalized["transcript"]["text"]
            assert transcript_text

        async with app.state.database.sessions() as session:
            events = list(
                (
                    await session.scalars(
                        select(EventRecord)
                        .where(EventRecord.incident_id == incident["id"])
                        .order_by(EventRecord.incident_sequence)
                    )
                ).all()
            )
            outboxes = list(
                (
                    await session.scalars(
                        select(OutboxRecord)
                        .join(EventRecord, OutboxRecord.event_id == EventRecord.id)
                        .where(EventRecord.incident_id == incident["id"])
                    )
                ).all()
            )

        assert [event.event_type for event in events] == [
            "incident_created",
            "audio_session_created",
            "audio_finalized",
            "transcript_finalized",
        ]
        assert [event.incident_sequence for event in events] == [1, 2, 3, 4]
        assert events[0].aggregate_sequence == 1
        assert events[1].aggregate_sequence == 1
        assert events[2].aggregate_type == "audio_session"
        assert events[2].aggregate_id == audio_session["id"]
        assert events[3].aggregate_type == "operational_transcript"
        assert events[3].aggregate_id == finalized["transcript"]["id"]
        assert events[3].aggregate_sequence == 1
        assert events[3].causation_id == events[2].id
        assert events[3].correlation_id == events[2].correlation_id
        assert len(outboxes) == len(events)
        outbox_by_event_id = {outbox.event_id: outbox for outbox in outboxes}
        assert set(outbox_by_event_id) == {event.id for event in events}

        for event in events:
            outbox = outbox_by_event_id[event.id]
            assert outbox.state == "PENDING"
            assert outbox.envelope == {
                "envelope_version": 1,
                "event_id": event.id,
                "incident_id": event.incident_id,
                "incident_sequence": event.incident_sequence,
                "event_schema_version": event.schema_version,
                "event_type": event.event_type,
                "aggregate_type": event.aggregate_type,
                "aggregate_id": event.aggregate_id,
                "aggregate_sequence": event.aggregate_sequence,
                "payload_sha256": canonical_sha256(event.payload),
            }
            assert outbox.envelope_sha256 == canonical_sha256(outbox.envelope)
            assert "payload" not in outbox.envelope

        serialized_envelopes = canonical_json([outbox.envelope for outbox in outboxes])
        assert transcript_text not in serialized_envelopes
        assert base64.b64encode(content).decode("ascii") not in serialized_envelopes
