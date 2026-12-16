"""Generate deterministic OpenAPI, AsyncAPI, and event JSON Schema artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from backend.app.main import create_app
from backend.app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
OPENAPI_PATH = ROOT / "contracts" / "openapi.json"
ASYNCAPI_PATH = ROOT / "contracts" / "asyncapi.json"
EVENT_PATH = ROOT / "contracts" / "events" / "incident-event.schema.json"


def event_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://last-mile.local/schemas/incident-event.schema.json",
        "title": "Incident event envelope",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "event_id",
            "incident_id",
            "incident_sequence",
            "aggregate_type",
            "aggregate_id",
            "aggregate_sequence",
            "event_type",
            "schema_version",
            "payload",
            "correlation_id",
            "causation_id",
            "actor",
            "occurred_at",
        ],
        "properties": {
            "event_id": {"type": "string", "format": "uuid"},
            "incident_id": {"type": "string", "format": "uuid"},
            "incident_sequence": {"type": "integer", "minimum": 1},
            "aggregate_type": {"type": "string", "minLength": 1},
            "aggregate_id": {"type": "string", "minLength": 1},
            "aggregate_sequence": {"type": "integer", "minimum": 1},
            "event_type": {"type": "string", "minLength": 1},
            "schema_version": {"const": 1},
            "payload": {"type": "object"},
            "correlation_id": {"type": "string", "format": "uuid"},
            "causation_id": {"type": ["string", "null"]},
            "actor": {"type": "string", "minLength": 1},
            "occurred_at": {"type": "string", "format": "date-time"},
        },
    }


def asyncapi_contract() -> dict[str, Any]:
    return {
        "asyncapi": "3.0.0",
        "info": {
            "title": "Last Mile Mumbai event replay",
            "version": "0.1.0",
            "description": (
                "Authenticated WebSocket replay for fictional academic-simulation events only."
            ),
        },
        "servers": {
            "local": {
                "host": "localhost:8000",
                "protocol": "ws",
                "pathname": "/ws/v1/events",
            }
        },
        "channels": {
            "incidentEvents": {
                "address": "/ws/v1/events",
                "messages": {"incidentEvent": {"$ref": "#/components/messages/incidentEvent"}},
            }
        },
        "operations": {
            "receiveIncidentEvents": {
                "action": "receive",
                "channel": {"$ref": "#/channels/incidentEvents"},
                "messages": [{"$ref": "#/channels/incidentEvents/messages/incidentEvent"}],
            }
        },
        "components": {
            "messages": {
                "incidentEvent": {
                    "name": "incidentEvent",
                    "payload": event_schema(),
                }
            }
        },
    }


def openapi_contract() -> dict[str, Any]:
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url="sqlite+aiosqlite:///:memory:",
        database_url_file=None,
        intake_llm_provider="ollama",
        intake_llm_allowed_providers=["ollama"],
        remote_llm_allowed=False,
    )
    return create_app(settings).openapi()


def render(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def generated_files() -> dict[Path, str]:
    return {
        OPENAPI_PATH: render(openapi_contract()),
        ASYNCAPI_PATH: render(asyncapi_contract()),
        EVENT_PATH: render(event_schema()),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail when committed generated artifacts differ instead of writing them.",
    )
    args = parser.parse_args()
    mismatches: list[str] = []
    for path, content in generated_files().items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                mismatches.append(str(path.relative_to(ROOT)))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    if mismatches:
        joined = ", ".join(mismatches)
        raise SystemExit(f"Generated contracts are stale: {joined}")


if __name__ == "__main__":
    main()
