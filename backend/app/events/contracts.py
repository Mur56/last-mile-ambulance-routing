"""Canonical Valkey delivery envelopes that never contain domain payload content."""

from __future__ import annotations

import hashlib
import json
from typing import Any, TypedDict


class EventEnvelope(TypedDict):
    envelope_version: int
    event_id: str
    incident_id: str
    incident_sequence: int
    event_schema_version: int
    event_type: str
    aggregate_type: str
    aggregate_id: str
    aggregate_sequence: int
    payload_sha256: str


def canonical_json(value: object) -> str:
    """Serialize a JSON value identically for hashing and delivery."""

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def canonical_sha256(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def make_event_envelope(
    *,
    event_id: str,
    incident_id: str,
    incident_sequence: int,
    event_schema_version: int,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    aggregate_sequence: int,
    payload: dict[str, Any],
) -> EventEnvelope:
    """Reduce a durable event to routing identifiers and a payload integrity hash."""

    return EventEnvelope(
        envelope_version=1,
        event_id=event_id,
        incident_id=incident_id,
        incident_sequence=incident_sequence,
        event_schema_version=event_schema_version,
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        aggregate_sequence=aggregate_sequence,
        payload_sha256=canonical_sha256(payload),
    )
