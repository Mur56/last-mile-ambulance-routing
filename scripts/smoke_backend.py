"""Offline end-to-end smoke test for the executable demo profile.

This deliberately points OpenAI at a missing key file. The selected-provider
attempt therefore takes the documented deterministic baseline path and cannot
make a billable network request.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import Settings


def expect(response: object, status: int = 200) -> dict[str, object]:
    actual = response.status_code  # type: ignore[attr-defined]
    if actual != status:
        raise RuntimeError(  # noqa: TRY003 - command-line diagnostic
            f"expected HTTP {status}, received {actual}: {response.text}"  # type: ignore[attr-defined]
        )
    return response.json()  # type: ignore[no-any-return,attr-defined]


def mutation(client: TestClient, method: str, path: str, payload: dict[str, object]):
    return client.request(
        method,
        path,
        json=payload,
        headers={"Idempotency-Key": f"smoke-{path}-{payload.get('expected_version', 'na')}"},
    )


def run() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="last-mile-smoke-") as temp_dir:
        directory = Path(temp_dir)
        settings = Settings(
            app_env="test",
            database_url=f"sqlite+aiosqlite:///{(directory / 'smoke.db').as_posix()}",
            openai_api_key_file=directory / "missing-openai-key",
            intake_llm_provider="openai",
            intake_llm_allowed_providers=["openai", "ollama"],
            remote_llm_allowed=True,
        )
        with TestClient(create_app(settings)) as client:
            incident = expect(
                mutation(
                    client,
                    "POST",
                    "/api/v1/incidents",
                    {
                        "source_mode": "text",
                        "scenario_id": "sim-int-005",
                        "client_timezone": "Asia/Kolkata",
                    },
                ),
                201,
            )
            incident_id = str(incident["id"])
            intake = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/incidents/{incident_id}/text-input",
                    {
                        "text": "A person cannot breathe near Fictional North Market.",
                        "expected_incident_version": incident["version"],
                    },
                )
            )
            analysis = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/incidents/{incident_id}/intake/actions/analyze",
                    {
                        "expected_incident_version": intake["version"],
                        "expected_intake_revision": intake["intake_revision"],
                        "provider": "openai",
                        "remote_processing_acknowledged": True,
                    },
                )
            )
            if analysis["provider_status"] != "PROVIDER_ERROR" or not analysis["fallback_used"]:
                raise RuntimeError("offline smoke expected explicit deterministic fallback")

            confirmation = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/incidents/{incident_id}/intake/actions/confirm",
                    {
                        "expected_incident_version": analysis["incident_version"],
                        "category": "RESPIRATORY_DISTRESS_SCENARIO",
                        "urgency": "P2",
                        "location_candidate_id": "demo-landmark-central-market",
                        "reason_code": "SMOKE_HUMAN_CONFIRMED",
                    },
                )
            )
            plan = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/incidents/{incident_id}/allocation-plans",
                    {"expected_incident_version": confirmation["version"]},
                ),
                201,
            )
            candidate = next(item for item in plan["candidates"] if item["feasible"])
            dispatch = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/incidents/{incident_id}/dispatch-decisions",
                    {
                        "allocation_plan_id": plan["id"],
                        "candidate_id": candidate["id"],
                        "plan_version": plan["incident_version"],
                        "ambulance_version": candidate["ambulance_version"],
                        "hospital_snapshot_version": candidate["hospital_version"],
                        "decision": "approve",
                        "reason_code": "SMOKE_RECOMMENDATION_ACCEPTED",
                    },
                )
            )
            reservation = dispatch["reservation"]
            held = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/hospital/offers/{reservation['id']}/actions/hold",
                    {"expected_version": reservation["version"]},
                )
            )
            accepted = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/hospital/offers/{reservation['id']}/actions/accept",
                    {"expected_version": held["version"]},
                )
            )
            if accepted["state"] != "ACCEPTED":
                raise RuntimeError("hospital reservation did not reach ACCEPTED")

            assignment = dispatch["assignment"]
            assignment_id = str(assignment["id"])
            assignment_version = int(assignment["version"])
            for action in (
                "acknowledge",
                "arrived-scene",
                "pickup-complete",
                "arrived-hospital",
                "confirm-handoff",
            ):
                progressed = expect(
                    mutation(
                        client,
                        "POST",
                        f"/api/v1/assignments/{assignment_id}/actions/{action}",
                        {"expected_version": assignment_version},
                    )
                )
                assignment_version = int(progressed["version"])

            snapshot = expect(client.get(f"/api/v1/incidents/{incident_id}/snapshot"))
            closed = expect(
                mutation(
                    client,
                    "POST",
                    f"/api/v1/incidents/{incident_id}/actions/close",
                    {
                        "expected_incident_version": snapshot["incident"]["version"],
                        "reason_code": "SMOKE_HANDOFF_COMPLETE",
                    },
                )
            )
            events = expect(client.get(f"/api/v1/incidents/{incident_id}/events"))
            return {
                "incident_id": incident_id,
                "final_status": closed["status"],
                "event_count": len(events["items"]),
                "provider_status": analysis["provider_status"],
                "fallback_used": analysis["fallback_used"],
                "external_api_calls": 0,
            }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
