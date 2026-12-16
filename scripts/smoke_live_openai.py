"""Opt-in live OpenAI smoke through the running Last Mile Mumbai API.

The script submits only an explicitly fictional scenario. It never reads or
accepts an OpenAI key; the backend obtains its mounted server-side secret and
applies its normal policy, idempotency, concurrency, and budget controls.
"""

from __future__ import annotations

import argparse
import json
import secrets
from typing import Any

import httpx


def _json(response: httpx.Response, expected_status: int) -> dict[str, Any]:
    if response.status_code != expected_status:
        raise RuntimeError(  # noqa: TRY003 - command-line diagnostic
            f"expected HTTP {expected_status}, received {response.status_code}: "
            f"{response.text[:1000]}"
        )
    value = response.json()
    if not isinstance(value, dict):
        raise RuntimeError("expected a JSON object from the application API")  # noqa: TRY003
    return value


def run(base_url: str) -> dict[str, Any]:
    run_id = secrets.token_hex(6)
    identity = {
        "Accept": "application/json",
        "X-Demo-Role": "dispatcher",
        "X-Demo-Subject": "live-openai-smoke",
    }
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=90.0) as client:
        incident = _json(
            client.post(
                "/api/v1/incidents",
                headers={**identity, "Idempotency-Key": f"openai-{run_id}-create"},
                json={
                    "source_mode": "text",
                    "scenario_id": "sim-int-001",
                    "client_timezone": "Asia/Kolkata",
                },
            ),
            201,
        )
        incident_id = str(incident["id"])
        intake = _json(
            client.post(
                f"/api/v1/incidents/{incident_id}/text-input",
                headers={
                    **identity,
                    "Idempotency-Key": f"openai-{run_id}-text",
                    "If-Match": f'"{incident["version"]}"',
                },
                json={
                    "text": (
                        "A 54 year old man has chest pain and collapsed near Fictional West "
                        "Sports Ground."
                    ),
                    "expected_incident_version": incident["version"],
                },
            ),
            200,
        )
        analysis = _json(
            client.post(
                f"/api/v1/incidents/{incident_id}/intake/actions/analyze",
                headers={
                    **identity,
                    "Idempotency-Key": f"openai-{run_id}-analyze",
                    "If-Match": f'"{intake["version"]}"',
                },
                json={
                    "expected_incident_version": intake["version"],
                    "expected_intake_revision": intake["intake_revision"],
                    "provider": "openai",
                    "remote_processing_acknowledged": True,
                },
            ),
            200,
        )

    if analysis.get("provider_status") != "SUCCESS" or analysis.get("fallback_used"):
        raise RuntimeError(  # noqa: TRY003 - command-line diagnostic
            "live OpenAI extraction was not accepted: "
            f"status={analysis.get('provider_status')}, "
            f"reason={analysis.get('fallback_reason')}"
        )
    extraction = analysis.get("extraction")
    extraction = extraction if isinstance(extraction, dict) else {}
    category = extraction.get("reported_problem_category")
    category = category if isinstance(category, dict) else {}
    urgency = extraction.get("operational_urgency")
    urgency = urgency if isinstance(urgency, dict) else {}
    return {
        "incident_id": incident_id,
        "scenario_id": incident["scenario_id"],
        "provider": analysis["selected_provider"],
        "provider_status": analysis["provider_status"],
        "fallback_used": analysis["fallback_used"],
        "requires_human_confirmation": analysis["requires_human_confirmation"],
        "schema_version": extraction.get("schema_version"),
        "category": category.get("value"),
        "urgency": urgency.get("value"),
        "overall_confidence": extraction.get("overall_confidence"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    print(json.dumps(run(args.base_url), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
