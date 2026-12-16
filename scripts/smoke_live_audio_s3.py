"""Finalize the approved synthetic audio fixture through the live API and S3 store."""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from typing import Any

import httpx


def _headers(*, mutation: bool = False) -> dict[str, str]:
    headers = {
        "X-Demo-Role": "dispatcher",
        "X-Demo-Subject": "live-audio-s3-smoke",
    }
    if mutation:
        headers["Idempotency-Key"] = str(uuid.uuid4())
    return headers


def _expect(response: httpx.Response, status: int) -> dict[str, Any]:
    if response.status_code != status:
        raise RuntimeError(  # noqa: TRY003 - bounded command-line diagnostic
            f"live audio smoke failed: HTTP_{response.status_code}"
        )
    value = response.json()
    if not isinstance(value, dict):
        raise RuntimeError("live audio smoke returned a non-object response")  # noqa: TRY003
    return value


def run(base_url: str) -> dict[str, object]:
    base = base_url.rstrip("/")
    with httpx.Client(base_url=base, timeout=20, trust_env=False) as client:
        assets = _expect(client.get("/api/v1/synthetic-audio-assets", headers=_headers()), 200)
        items = assets.get("items")
        if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
            raise RuntimeError("approved synthetic asset registry is not singular")  # noqa: TRY003
        asset = items[0]
        content_endpoint = str(asset["content_endpoint"])
        content_response = client.get(content_endpoint, headers=_headers())
        if content_response.status_code != 200:
            raise RuntimeError(  # noqa: TRY003
                f"approved synthetic asset fetch failed: HTTP_{content_response.status_code}"
            )
        content = content_response.content
        expected_sha256 = str(asset["sha256"])
        if hashlib.sha256(content).hexdigest() != expected_sha256:
            raise RuntimeError("approved synthetic asset hash mismatch")  # noqa: TRY003

        incident = _expect(
            client.post(
                "/api/v1/incidents",
                headers=_headers(mutation=True),
                json={
                    "source_mode": "audio",
                    "scenario_id": asset["scenario_id"],
                    "client_timezone": "Asia/Kolkata",
                },
            ),
            201,
        )
        incident_id = str(incident["id"])
        session_headers = _headers(mutation=True) | {"If-Match": '"1"'}
        audio_session = _expect(
            client.post(
                f"/api/v1/incidents/{incident_id}/audio-sessions",
                headers=session_headers,
                json={
                    "expected_incident_version": 1,
                    "source_mode": "SYNTHETIC_OPERATIONAL",
                    "asset_key": asset["key"],
                    "asset_version": asset["version"],
                    "chunk_plan_version": asset["chunk_plan"]["version"],
                },
            ),
            201,
        )
        session_id = str(audio_session["id"])
        for chunk_spec in audio_session["chunk_plan"]["chunks"]:
            offset = int(chunk_spec["offset"])
            chunk = content[offset : offset + int(chunk_spec["length"])]
            response = client.put(
                f"/api/v1/audio-sessions/{session_id}/chunks/{chunk_spec['sequence']}",
                headers=_headers(mutation=True)
                | {
                    "Content-Type": str(asset["mime_type"]),
                    "X-Content-SHA256": hashlib.sha256(chunk).hexdigest(),
                },
                content=chunk,
            )
            _expect(response, 200)

        status = _expect(
            client.get(f"/api/v1/audio-sessions/{session_id}", headers=_headers()),
            200,
        )
        if status.get("missing_sequences") != []:
            raise RuntimeError("synthetic audio chunks did not converge")  # noqa: TRY003
        version = int(status["version"])
        finalized = _expect(
            client.post(
                f"/api/v1/audio-sessions/{session_id}/finalize",
                headers=_headers(mutation=True) | {"If-Match": f'"{version}"'},
                json={
                    "expected_session_version": version,
                    "expected_incident_version": int(status["incident_version"]),
                },
            ),
            200,
        )

    manifest = finalized.get("object_manifest")
    if not isinstance(manifest, dict):
        raise RuntimeError("finalization did not return an object manifest")  # noqa: TRY003
    provenance = manifest.get("storage_provenance")
    if not isinstance(provenance, dict):
        raise RuntimeError("object-store provenance is missing")  # noqa: TRY003
    if manifest.get("sha256") != expected_sha256:
        raise RuntimeError("final object hash differs from the approved fixture")  # noqa: TRY003
    if manifest.get("backend") != "SEAWEEDFS_S3_ORDINARY_V1":
        raise RuntimeError("live audio did not use the SeaweedFS S3 adapter")  # noqa: TRY003
    if provenance.get("verification") != "PRE_HEAD_POST_HEAD_AND_FULL_SHA256":
        raise RuntimeError("live audio lacks full object verification provenance")  # noqa: TRY003
    return {
        "state": finalized.get("state"),
        "backend": manifest.get("backend"),
        "participant_data": finalized.get("safety", {}).get("participant_data"),
        "asr_status": finalized.get("asr_status"),
        "object_hash_verified": True,
        "storage_verification": provenance.get("verification"),
        "cloud_calls": finalized.get("safety", {}).get("cloud_calls"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    print(json.dumps(run(args.base_url), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
