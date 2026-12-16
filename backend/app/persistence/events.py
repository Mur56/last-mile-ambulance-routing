"""Atomic domain-event and delivery-outbox persistence."""

from __future__ import annotations

import uuid
from contextvars import ContextVar, Token
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.events import canonical_sha256, make_event_envelope

from .models import EventRecord, IncidentRecord, OutboxRecord

_request_correlation_id: ContextVar[str | None] = ContextVar(
    "domain_event_request_correlation_id", default=None
)


def bind_event_correlation_id(value: str) -> Token[str | None] | None:
    """Bind a valid request UUID to events created in the current request task."""

    try:
        normalized = str(uuid.UUID(value))
    except (ValueError, AttributeError):
        return None
    return _request_correlation_id.set(normalized)


def reset_event_correlation_id(token: Token[str | None]) -> None:
    """Restore the prior task-local correlation binding after a request."""

    _request_correlation_id.reset(token)


async def append_domain_event(
    session: AsyncSession,
    incident: IncidentRecord,
    event_type: str,
    payload: dict[str, Any],
    actor: str,
    *,
    aggregate_type: str = "incident",
    aggregate_id: str | None = None,
    aggregate_sequence: int | None = None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
) -> EventRecord:
    """Stage one event and its minimal Valkey outbox twin in the caller transaction.

    Incident aggregate events use the durable incident event sequence rather than
    the optimistic row version.  A supplied causal event also supplies the
    correlation ID, preventing a causal chain from being silently split.
    """

    if causation_id is not None:
        cause = await session.get(EventRecord, causation_id)
        if cause is None or cause.incident_id != incident.id:
            raise ValueError("causation event must exist and belong to the same incident")
        if correlation_id is not None and correlation_id != cause.correlation_id:
            raise ValueError("correlation_id must match the causation event")
        correlation_id = cause.correlation_id

    incident.last_event_sequence += 1
    event = EventRecord(
        id=str(uuid.uuid4()),
        incident_id=incident.id,
        incident_sequence=incident.last_event_sequence,
        event_type=event_type,
        schema_version=1,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id or incident.id,
        aggregate_sequence=(
            incident.last_event_sequence if aggregate_sequence is None else aggregate_sequence
        ),
        payload=payload,
        correlation_id=correlation_id or _request_correlation_id.get() or str(uuid.uuid4()),
        causation_id=causation_id,
        actor=actor,
    )
    session.add(event)
    # The ORM models intentionally have no relationship graph. Persist the FK
    # parent first so PostgreSQL and SQLite both enforce the same ordering.
    await session.flush()

    envelope = make_event_envelope(
        event_id=event.id,
        incident_id=event.incident_id,
        incident_sequence=event.incident_sequence,
        event_schema_version=event.schema_version,
        event_type=event.event_type,
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        aggregate_sequence=event.aggregate_sequence,
        payload=event.payload,
    )
    session.add(
        OutboxRecord(
            id=str(uuid.uuid4()),
            event_id=event.id,
            destination="VALKEY_EVENTS",
            envelope=dict(envelope),
            envelope_sha256=canonical_sha256(envelope),
            state="PENDING",
            attempt_count=0,
        )
    )
    await session.flush()
    return event
