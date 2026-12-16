"""Committed API/event artifacts must describe the executable vertical slices."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator


def _root() -> Path:
    return Path(__file__).resolve().parents[3]


def test_openapi_contains_safety_critical_vertical_slices() -> None:
    schema = json.loads((_root() / "contracts" / "openapi.json").read_text(encoding="utf-8"))
    paths = schema["paths"]
    required = {
        "/api/v1/incidents",
        "/api/v1/incidents/{incident_id}/audio-sessions",
        "/api/v1/audio-sessions/{session_id}/finalize",
        "/api/v1/incidents/{incident_id}/allocation-plans",
        "/api/v1/incidents/{incident_id}/dispatch-decisions",
        "/api/v1/incidents/{incident_id}/manual-assignments",
        "/api/v1/incidents/{incident_id}/destination-decisions",
        "/api/v1/hospital/checklist-items/{item_id}",
        "/api/v1/hospital/reservations/{reservation_id}/actions/release",
        "/api/v1/agent-runtime/manifest",
        "/api/v1/incidents/{incident_id}/agent-proposals",
        "/api/v1/agent-proposals/{decision_id}/gate-decisions",
        "/api/v1/research/experiment-runs",
        "/api/v1/simulation/actions/emergency-stop-priority",
    }
    assert required <= set(paths)
    assert schema["info"]["title"] == "Last Mile Mumbai API"


def test_event_schema_is_valid_draft_2020_12() -> None:
    schema = json.loads(
        (_root() / "contracts" / "events" / "incident-event.schema.json").read_text(
            encoding="utf-8"
        )
    )
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    validator.validate(
        {
            "event_id": "fcb06f53-ad97-4f8b-ac20-c79ea2924671",
            "incident_id": "d00a9308-f7e2-4676-b61d-a6ea63d256ef",
            "incident_sequence": 1,
            "aggregate_type": "incident",
            "aggregate_id": "d00a9308-f7e2-4676-b61d-a6ea63d256ef",
            "aggregate_sequence": 1,
            "event_type": "incident_created",
            "schema_version": 1,
            "payload": {"synthetic": True},
            "correlation_id": "76bc4093-0eaf-4127-a496-c1128bf8756d",
            "causation_id": None,
            "actor": "test-dispatcher",
            "occurred_at": "2026-08-01T12:00:00Z",
        }
    )


def test_asyncapi_uses_websocket_and_embeds_event_contract() -> None:
    contract = json.loads((_root() / "contracts" / "asyncapi.json").read_text(encoding="utf-8"))
    assert contract["asyncapi"] == "3.0.0"
    assert contract["servers"]["local"]["protocol"] == "ws"
    payload = contract["components"]["messages"]["incidentEvent"]["payload"]
    assert payload["$id"].endswith("incident-event.schema.json")
