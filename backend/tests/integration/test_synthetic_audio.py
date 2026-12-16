"""HTTP and persistence tests for the synthetic-only audio safety boundary."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select

from backend.app.main import create_app
from backend.app.persistence.models import (
    AudioChunkRecord,
    AudioSessionRecord,
    OperationalAudioObjectManifestRecord,
    OperationalTranscriptRecord,
    utc_now,
)
from backend.app.settings import Settings
from backend.app.storage import ObjectStoreFailure


class _UnavailableObjectStore:
    async def put_verified_immutable(self, **_kwargs: object) -> object:
        raise ObjectStoreFailure("OBJECT_STORE_REQUEST_FAILED")


class SyntheticAudioIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        database_path = self.root / "audio.sqlite3"
        settings = Settings(
            _env_file=None,
            app_env="test",
            database_url=f"sqlite+aiosqlite:///{database_path.as_posix()}",
            database_url_file=None,
            demo_auth_enabled=True,
            enforce_idempotency=False,
            intake_llm_provider="ollama",
            intake_llm_allowed_providers=["ollama"],
            remote_llm_allowed=False,
            audio_quarantine_dir=self.root / "quarantine",
            audio_promoted_dir=self.root / "promoted",
            audio_quarantine_ttl_s=120,
        )
        self.app = create_app(settings)
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
            base_url="http://testserver",
        )
        self.headers = {
            "X-Demo-Role": "dispatcher",
            "X-Demo-Subject": "synthetic-audio-test-dispatcher",
        }

    async def asyncTearDown(self) -> None:
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)
        self.temporary_directory.cleanup()

    async def _json(
        self,
        method: str,
        path: str,
        expected_status: int,
        *,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> dict[str, Any]:
        response = await self.client.request(
            method,
            path,
            json=body,
            content=content,
            headers=self.headers | (headers or {}),
        )
        if response.status_code != expected_status:
            self.fail(
                f"{method} {path} returned {response.status_code}, expected "
                f"{expected_status}: {response.text}"
            )
        payload = response.json()
        self.assertIsInstance(payload, dict)
        return payload

    async def _asset(self) -> tuple[dict[str, Any], bytes]:
        listing = await self._json("GET", "/api/v1/synthetic-audio-assets", 200)
        self.assertEqual(len(listing["items"]), 1)
        asset = listing["items"][0]
        response = await self.client.get(asset["content_endpoint"], headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], asset["mime_type"])
        self.assertEqual(hashlib.sha256(response.content).hexdigest(), asset["sha256"])
        self.assertEqual(len(response.content), asset["byte_count"])
        return asset, response.content

    async def _incident_and_session(
        self,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], bytes]:
        asset, content = await self._asset()
        incident = await self._json(
            "POST",
            "/api/v1/incidents",
            201,
            body={
                "source_mode": "audio",
                "scenario_id": asset["scenario_id"],
                "client_timezone": "Asia/Kolkata",
            },
        )
        audio_session = await self._json(
            "POST",
            f"/api/v1/incidents/{incident['id']}/audio-sessions",
            201,
            headers={"If-Match": '"1"'},
            body={
                "expected_incident_version": 1,
                "source_mode": "SYNTHETIC_OPERATIONAL",
                "asset_key": asset["key"],
                "asset_version": asset["version"],
                "chunk_plan_version": asset["chunk_plan"]["version"],
            },
        )
        self.assertEqual(audio_session["state"], "CREATED")
        self.assertEqual(audio_session["incident_status"], "INPUT_RECEIVED")
        self.assertEqual(audio_session["incident_version"], 2)
        self.assertFalse(audio_session["safety"]["microphone_supported"])
        return asset, incident, audio_session, content

    async def _upload_all(self, audio_session: dict[str, Any], content: bytes) -> dict[str, Any]:
        latest: dict[str, Any] = audio_session
        for item in audio_session["chunk_plan"]["chunks"]:
            start = int(item["offset"])
            end = start + int(item["length"])
            chunk = content[start:end]
            latest = await self._json(
                "PUT",
                f"/api/v1/audio-sessions/{audio_session['id']}/chunks/{item['sequence']}",
                200,
                headers={
                    "Content-Type": audio_session["asset"]["mime_type"],
                    "X-Content-SHA256": hashlib.sha256(chunk).hexdigest(),
                },
                content=chunk,
            )
        return latest

    async def test_byte_exact_upload_finalizes_to_reviewable_intake(self) -> None:
        _, incident, audio_session, content = await self._incident_and_session()
        first_plan = audio_session["chunk_plan"]["chunks"][0]
        first = content[: int(first_plan["length"])]
        first_response = await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{audio_session['id']}/chunks/0",
            200,
            headers={
                "Content-Type": audio_session["asset"]["mime_type"],
                "X-Content-SHA256": hashlib.sha256(first).hexdigest(),
            },
            content=first,
        )
        replay = await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{audio_session['id']}/chunks/0",
            200,
            headers={
                "Content-Type": audio_session["asset"]["mime_type"],
                "X-Content-SHA256": hashlib.sha256(first).hexdigest(),
            },
            content=first,
        )
        self.assertFalse(first_response["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])

        for item in audio_session["chunk_plan"]["chunks"][1:]:
            start = int(item["offset"])
            chunk = content[start : start + int(item["length"])]
            await self._json(
                "PUT",
                f"/api/v1/audio-sessions/{audio_session['id']}/chunks/{item['sequence']}",
                200,
                headers={
                    "Content-Type": audio_session["asset"]["mime_type"],
                    "X-Content-SHA256": hashlib.sha256(chunk).hexdigest(),
                },
                content=chunk,
            )

        status = await self._json("GET", f"/api/v1/audio-sessions/{audio_session['id']}", 200)
        self.assertEqual(status["missing_sequences"], [])
        finalized = await self._json(
            "POST",
            f"/api/v1/audio-sessions/{audio_session['id']}/finalize",
            200,
            headers={"If-Match": f'"{status["version"]}"'},
            body={
                "expected_session_version": status["version"],
                "expected_incident_version": status["incident_version"],
            },
        )
        self.assertEqual(finalized["state"], "FINALIZED")
        self.assertEqual(finalized["actual_sha256"], finalized["asset"]["sha256"])
        self.assertEqual(finalized["incident_status"], "INTAKE_READY")
        self.assertEqual(finalized["asr_status"], "NOT_RUN_MANIFEST_REFERENCE")
        self.assertEqual(finalized["transcript"]["status"], "FINAL")
        provenance = finalized["transcript"]["provenance"]
        self.assertEqual(provenance["cloud_calls"], 0)
        self.assertFalse(provenance["asr_executed"])
        self.assertFalse(provenance["human_or_participant_data"])
        self.assertFalse((self.root / "quarantine" / audio_session["id"]).exists())
        promoted = [path for path in (self.root / "promoted").rglob("*") if path.is_file()]
        self.assertEqual(len(promoted), 1)
        self.assertEqual(
            hashlib.sha256(promoted[0].read_bytes()).hexdigest(), finalized["actual_sha256"]
        )
        manifest = finalized["object_manifest"]
        self.assertEqual(manifest["backend"], "FILESYSTEM_ORDINARY_V1")
        self.assertEqual(manifest["etag"], f"sha256:{finalized['actual_sha256']}")
        self.assertRegex(manifest["opaque_key"], r"^objects/v1/[0-9a-f]{32}$")
        self.assertEqual(
            manifest["storage_provenance"]["verification"],
            "EXCLUSIVE_CREATE_AND_FULL_SHA256",
        )
        self.assertNotIn(audio_session["id"], manifest["opaque_key"])
        self.assertEqual(
            provenance["ordinary_object_store"]["backend"],
            "FILESYSTEM_ORDINARY_V1",
        )

        transcript = await self._json(
            "GET", f"/api/v1/audio-sessions/{audio_session['id']}/transcript", 200
        )
        self.assertEqual(transcript["artifact_sha256"], finalized["transcript"]["artifact_sha256"])
        snapshot = await self._json("GET", f"/api/v1/incidents/{incident['id']}/snapshot", 200)
        self.assertEqual(snapshot["incident"]["status"], "INTAKE_READY")
        self.assertEqual(snapshot["incident"]["intake_revision"], 1)

    async def test_wrong_bytes_reject_and_purge_without_transcript_or_manifest(self) -> None:
        _, _, audio_session, content = await self._incident_and_session()
        first = bytearray(content[: int(audio_session["chunk_plan"]["chunks"][0]["length"])])
        first[-1] ^= 1
        problem = await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{audio_session['id']}/chunks/0",
            422,
            headers={"Content-Type": audio_session["asset"]["mime_type"]},
            content=bytes(first),
        )
        self.assertEqual(problem["code"], "AUDIO_CHUNK_HASH_MISMATCH")
        status = await self._json("GET", f"/api/v1/audio-sessions/{audio_session['id']}", 200)
        self.assertEqual(status["state"], "REJECTED")
        self.assertEqual(status["incident_status"], "DRAFT")
        self.assertEqual(status["received_sequences"], [])
        self.assertFalse((self.root / "quarantine" / audio_session["id"]).exists())
        transcript_problem = await self._json(
            "GET", f"/api/v1/audio-sessions/{audio_session['id']}/transcript", 409
        )
        self.assertEqual(transcript_problem["code"], "FINAL_TRANSCRIPT_NOT_AVAILABLE")
        async with self.app.state.database.sessions() as database_session:
            manifests = await database_session.scalar(
                select(func.count()).select_from(OperationalAudioObjectManifestRecord)
            )
            transcripts = await database_session.scalar(
                select(func.count()).select_from(OperationalTranscriptRecord)
            )
        self.assertEqual(manifests, 0)
        self.assertEqual(transcripts, 0)

    async def test_object_store_failure_rolls_back_finalization_and_keeps_quarantine(self) -> None:
        _, _, audio_session, content = await self._incident_and_session()
        await self._upload_all(audio_session, content)
        uploaded = await self._json("GET", f"/api/v1/audio-sessions/{audio_session['id']}", 200)
        self.app.state.synthetic_audio_service.object_store = _UnavailableObjectStore()
        problem = await self._json(
            "POST",
            f"/api/v1/audio-sessions/{audio_session['id']}/finalize",
            503,
            headers={"If-Match": f'"{uploaded["version"]}"'},
            body={
                "expected_session_version": uploaded["version"],
                "expected_incident_version": uploaded["incident_version"],
            },
        )
        self.assertEqual(problem["code"], "ORDINARY_OBJECT_STORE_WRITE_FAILED")
        self.assertEqual(problem["reason_code"], "OBJECT_STORE_REQUEST_FAILED")
        status = await self._json("GET", f"/api/v1/audio-sessions/{audio_session['id']}", 200)
        self.assertEqual(status["state"], "UPLOADING")
        self.assertIsNone(status["object_manifest_id"])
        self.assertTrue((self.root / "quarantine" / audio_session["id"]).is_dir())
        async with self.app.state.database.sessions() as database_session:
            manifests = await database_session.scalar(
                select(func.count()).select_from(OperationalAudioObjectManifestRecord)
            )
            transcripts = await database_session.scalar(
                select(func.count()).select_from(OperationalTranscriptRecord)
            )
        self.assertEqual(manifests, 0)
        self.assertEqual(transcripts, 0)

    async def test_out_of_order_is_resumable_and_abort_purges_partial_chunk(self) -> None:
        _, _, audio_session, content = await self._incident_and_session()
        second = audio_session["chunk_plan"]["chunks"][1]
        start = int(second["offset"])
        problem = await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{audio_session['id']}/chunks/1",
            409,
            headers={"Content-Type": audio_session["asset"]["mime_type"]},
            content=content[start : start + int(second["length"])],
        )
        self.assertEqual(problem["code"], "AUDIO_CHUNK_OUT_OF_ORDER")

        first = audio_session["chunk_plan"]["chunks"][0]
        await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{audio_session['id']}/chunks/0",
            200,
            headers={"Content-Type": audio_session["asset"]["mime_type"]},
            content=content[: int(first["length"])],
        )
        status = await self._json("GET", f"/api/v1/audio-sessions/{audio_session['id']}", 200)
        aborted = await self._json(
            "POST",
            f"/api/v1/audio-sessions/{audio_session['id']}/abort",
            200,
            headers={"If-Match": f'"{status["version"]}"'},
            body={
                "expected_session_version": status["version"],
                "reason_code": "TEST_OPERATOR_ABORT",
            },
        )
        self.assertEqual(aborted["state"], "ABORTED")
        self.assertEqual(aborted["received_sequences"], [])
        self.assertEqual(aborted["incident_status"], "DRAFT")
        self.assertFalse((self.root / "quarantine" / audio_session["id"]).exists())
        async with self.app.state.database.sessions() as database_session:
            chunk_count = await database_session.scalar(
                select(func.count())
                .select_from(AudioChunkRecord)
                .where(AudioChunkRecord.session_id == audio_session["id"])
            )
        self.assertEqual(chunk_count, 0)

    async def test_expiry_cleanup_and_arbitrary_sources_are_fail_closed(self) -> None:
        asset, incident, audio_session, content = await self._incident_and_session()
        first = audio_session["chunk_plan"]["chunks"][0]
        await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{audio_session['id']}/chunks/0",
            200,
            headers={"Content-Type": audio_session["asset"]["mime_type"]},
            content=content[: int(first["length"])],
        )
        async with self.app.state.database.sessions.begin() as database_session:
            row = await database_session.get(AudioSessionRecord, audio_session["id"])
            assert row is not None
            row.quarantine_expires_at = utc_now() - timedelta(seconds=1)
        expired = await self._json("GET", f"/api/v1/audio-sessions/{audio_session['id']}", 200)
        self.assertEqual(expired["state"], "EXPIRED")
        self.assertEqual(expired["received_sequences"], [])
        self.assertFalse((self.root / "quarantine" / audio_session["id"]).exists())

        rejected = await self._json(
            "POST",
            f"/api/v1/incidents/{incident['id']}/audio-sessions",
            422,
            body={
                "expected_incident_version": expired["incident_version"],
                "source_mode": "CONSENTED_RESEARCH",
                "asset_key": asset["key"],
                "asset_version": 1,
                "chunk_plan_version": 1,
            },
        )
        self.assertEqual(rejected["code"], "REQUEST_VALIDATION_FAILED")

        oversized_incident = await self._json(
            "POST",
            "/api/v1/incidents",
            201,
            body={
                "source_mode": "audio",
                "scenario_id": asset["scenario_id"],
                "client_timezone": "Asia/Kolkata",
            },
        )
        oversized_session = await self._json(
            "POST",
            f"/api/v1/incidents/{oversized_incident['id']}/audio-sessions",
            201,
            body={
                "expected_incident_version": 1,
                "source_mode": "SYNTHETIC_OPERATIONAL",
                "asset_key": asset["key"],
                "asset_version": 1,
                "chunk_plan_version": 1,
            },
        )
        too_large = await self._json(
            "PUT",
            f"/api/v1/audio-sessions/{oversized_session['id']}/chunks/0",
            413,
            headers={"Content-Type": asset["mime_type"]},
            content=b"x" * (int(asset["chunk_plan"]["chunk_size_bytes"]) + 1),
        )
        self.assertEqual(too_large["code"], "AUDIO_CHUNK_TOO_LARGE")
        oversized_status = await self._json(
            "GET", f"/api/v1/audio-sessions/{oversized_session['id']}", 200
        )
        self.assertEqual(oversized_status["state"], "REJECTED")
        self.assertEqual(oversized_status["received_sequences"], [])

        unknown_incident = await self._json(
            "POST",
            "/api/v1/incidents",
            201,
            body={
                "source_mode": "audio",
                "scenario_id": asset["scenario_id"],
                "client_timezone": "Asia/Kolkata",
            },
        )
        unknown = await self._json(
            "POST",
            f"/api/v1/incidents/{unknown_incident['id']}/audio-sessions",
            404,
            body={
                "expected_incident_version": 1,
                "source_mode": "SYNTHETIC_OPERATIONAL",
                "asset_key": "client-invented.wav",
                "asset_version": 1,
                "chunk_plan_version": 1,
            },
        )
        self.assertEqual(unknown["code"], "APPROVED_SYNTHETIC_ASSET_NOT_FOUND")
