"""Safety boundary for manifest-approved synthetic operational audio."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.application.errors import ApplicationError, not_found, version_conflict
from backend.app.persistence.database import Database
from backend.app.persistence.events import append_domain_event
from backend.app.persistence.models import (
    AudioChunkRecord,
    AudioSessionRecord,
    EventRecord,
    IncidentRecord,
    OperationalAudioObjectManifestRecord,
    OperationalTranscriptRecord,
    SyntheticAudioAssetRecord,
    SyntheticAudioChunkPlanRecord,
    utc_now,
)
from backend.app.settings import Settings
from backend.app.storage import (
    ObjectStoreFailure,
    ObjectStorePort,
    new_opaque_object_key,
)

from .assets import APPROVED_ASSETS, ApprovedSyntheticAsset, asset_by_key, sha256_bytes

ACTIVE_STATES = {"CREATED", "UPLOADING"}
TERMINAL_FAILURE_STATES = {"ABORTED", "EXPIRED", "REJECTED"}


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def _write_atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4()}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _purge_directory(path: Path) -> None:
    if not path.exists():
        return
    for child in path.iterdir():
        if child.is_file() or child.is_symlink():
            child.unlink(missing_ok=True)
        else:
            raise RuntimeError("Unexpected nested entry in bounded audio quarantine")
    path.rmdir()


class SyntheticAudioService:
    """Admit only byte-exact copies of pre-approved project fixtures."""

    def __init__(
        self,
        settings: Settings,
        database: Database,
        object_store: ObjectStorePort,
    ) -> None:
        self.settings = settings
        self.database = database
        self.object_store = object_store
        self.quarantine_root = settings.audio_quarantine_dir.resolve()

    @property
    def maximum_approved_chunk_bytes(self) -> int:
        return max(int(chunk["length"]) for asset in APPROVED_ASSETS for chunk in asset.chunks)

    async def list_assets(self) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            assets = list(
                (
                    await session.scalars(
                        select(SyntheticAudioAssetRecord)
                        .where(SyntheticAudioAssetRecord.approval_status == "APPROVED")
                        .order_by(
                            SyntheticAudioAssetRecord.asset_key,
                            SyntheticAudioAssetRecord.asset_version,
                        )
                    )
                ).all()
            )
            result: list[dict[str, Any]] = []
            for asset in assets:
                plan = await session.scalar(
                    select(SyntheticAudioChunkPlanRecord)
                    .where(SyntheticAudioChunkPlanRecord.asset_id == asset.id)
                    .order_by(SyntheticAudioChunkPlanRecord.plan_version.desc())
                    .limit(1)
                )
                if plan is None:
                    continue
                fixture = self._validated_fixture(asset, plan)
                result.append(self._asset_payload(asset, plan, fixture))
            return result

    async def asset_content(self, asset_key: str, version: int) -> tuple[bytes, dict[str, str]]:
        async with self.database.sessions() as session:
            asset = await self._approved_asset(session, asset_key, version)
            plan = await self._plan(session, asset.id, None)
            fixture = self._validated_fixture(asset, plan)
            return fixture.content, {
                "Content-Type": fixture.mime_type,
                "Content-Length": str(len(fixture.content)),
                "X-Content-SHA256": fixture.sha256,
                "ETag": f'"sha256:{fixture.sha256}"',
                "Cache-Control": "private, max-age=300, immutable",
            }

    async def create_session(
        self,
        incident_id: str,
        *,
        expected_incident_version: int,
        source_mode: str,
        asset_key: str,
        asset_version: int,
        chunk_plan_version: int,
        actor: str,
    ) -> dict[str, Any]:
        if source_mode != "SYNTHETIC_OPERATIONAL":
            raise ApplicationError(
                "SYNTHETIC_OPERATIONAL_ONLY",
                "Operational audio accepts only the server-known synthetic source mode.",
                status_code=422,
            )
        now = utc_now()
        async with self.database.sessions.begin() as session:
            incident = await self._incident(session, incident_id)
            self._expect_incident_version(incident, expected_incident_version)
            if incident.source_mode != "audio":
                raise ApplicationError(
                    "AUDIO_INCIDENT_REQUIRED",
                    "An audio session can be attached only to an audio-mode incident.",
                    status_code=409,
                )
            if incident.status != "DRAFT":
                raise ApplicationError(
                    "INCIDENT_NOT_AUDIO_DRAFT",
                    "The incident is not available for a new synthetic audio session.",
                    status_code=409,
                )
            asset = await self._approved_asset(session, asset_key, asset_version)
            plan = await self._plan(session, asset.id, chunk_plan_version)
            self._validated_fixture(asset, plan)
            if incident.scenario_id != asset.scenario_id:
                raise ApplicationError(
                    "SYNTHETIC_SCENARIO_ASSET_MISMATCH",
                    "The approved asset belongs to a different fictional scenario.",
                    status_code=422,
                )
            if asset.expected_size > self.settings.max_audio_bytes:
                raise ApplicationError(
                    "APPROVED_ASSET_EXCEEDS_LIMIT",
                    "The registry asset exceeds the configured operational limit.",
                    status_code=503,
                )
            if asset.duration_ms > self.settings.max_audio_duration_s * 1_000:
                raise ApplicationError(
                    "APPROVED_ASSET_EXCEEDS_DURATION",
                    "The registry asset exceeds the configured duration limit.",
                    status_code=503,
                )
            active = await session.scalar(
                select(AudioSessionRecord).where(
                    AudioSessionRecord.incident_id == incident.id,
                    AudioSessionRecord.state.in_(ACTIVE_STATES),
                )
            )
            if active is not None:
                raise ApplicationError(
                    "ACTIVE_AUDIO_SESSION_EXISTS",
                    "The incident already has an active audio session.",
                    status_code=409,
                    extra={"audio_session_id": active.id},
                )

            audio_session = AudioSessionRecord(
                id=str(uuid.uuid4()),
                incident_id=incident.id,
                source_mode="SYNTHETIC_OPERATIONAL",
                asset_id=asset.id,
                asset_version=asset.asset_version,
                chunk_plan_id=plan.id,
                chunk_plan_sha256=plan.plan_sha256,
                expected_size=asset.expected_size,
                expected_sha256=asset.expected_sha256,
                expected_mime_type=asset.mime_type,
                duration_ms=asset.duration_ms,
                state="CREATED",
                quarantine_expires_at=now + timedelta(seconds=self.settings.audio_quarantine_ttl_s),
                asr_status="NOT_SCHEDULED",
                retention_classification="PARTICIPANT_FREE_SYNTHETIC",
            )
            session.add(audio_session)
            await session.flush()
            incident.status = "INPUT_RECEIVED"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                audio_session,
                "audio_session_created",
                {
                    "source_mode": "SYNTHETIC_OPERATIONAL",
                    "asset_key": asset.asset_key,
                    "asset_version": asset.asset_version,
                    "asset_sha256": asset.expected_sha256,
                    "chunk_plan_sha256": plan.plan_sha256,
                    "participant_free": True,
                },
                actor,
            )
            await session.flush()
            return await self._session_payload(session, audio_session, incident, asset, plan)

    async def put_chunk(
        self,
        session_id: str,
        sequence: int,
        *,
        content: bytes,
        mime_type: str,
        declared_sha256: str | None,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions() as session:
            audio_session = await self._audio_session(session, session_id)
            incident = await self._incident(session, audio_session.incident_id)
            asset = await self._asset_by_id(session, audio_session.asset_id)
            plan = await self._plan_by_id(session, audio_session.chunk_plan_id)
            if await self._expire_if_needed(session, audio_session, incident):
                await session.commit()
                raise ApplicationError(
                    "AUDIO_SESSION_EXPIRED",
                    "The bounded quarantine window expired; create a new session.",
                    status_code=410,
                )
            if audio_session.state not in ACTIVE_STATES:
                raise self._terminal_state_error(audio_session)
            try:
                fixture = self._validated_session_binding(audio_session, asset, plan)
                expected = self._expected_chunk(plan, sequence)
            except ApplicationError as exc:
                await self._reject_and_purge(
                    session,
                    audio_session,
                    incident,
                    reason_code=exc.code,
                    actor=actor,
                )
                await session.commit()
                raise

            actual_sha256 = sha256_bytes(content)
            normalized_mime = mime_type.split(";", 1)[0].strip().lower()
            mismatch_code: str | None = None
            if normalized_mime != fixture.mime_type:
                mismatch_code = "AUDIO_CHUNK_MIME_MISMATCH"
            elif len(content) != int(expected["length"]):
                mismatch_code = "AUDIO_CHUNK_SIZE_MISMATCH"
            elif actual_sha256 != str(expected["sha256"]):
                mismatch_code = "AUDIO_CHUNK_HASH_MISMATCH"
            elif declared_sha256 is not None and declared_sha256.lower() != actual_sha256:
                mismatch_code = "DECLARED_CHUNK_HASH_MISMATCH"
            if mismatch_code is not None:
                await self._reject_and_purge(
                    session,
                    audio_session,
                    incident,
                    reason_code=mismatch_code,
                    actor=actor,
                )
                await session.commit()
                raise ApplicationError(
                    mismatch_code,
                    "Chunk bytes did not match the immutable synthetic chunk plan; all partial "
                    "bytes were purged.",
                    status_code=422,
                )

            existing = await session.scalar(
                select(AudioChunkRecord).where(
                    AudioChunkRecord.session_id == audio_session.id,
                    AudioChunkRecord.sequence == sequence,
                )
            )
            path = self._chunk_path(audio_session.id, sequence)
            if existing is not None:
                disk_content = (
                    await asyncio.to_thread(_read_bytes, path) if path.is_file() else None
                )
                if (
                    existing.sha256 == actual_sha256
                    and existing.byte_count == len(content)
                    and disk_content is not None
                    and sha256_bytes(disk_content) == actual_sha256
                ):
                    return {
                        "session_id": audio_session.id,
                        "sequence": sequence,
                        "state": "STORED",
                        "byte_count": len(content),
                        "sha256": actual_sha256,
                        "idempotent_replay": True,
                    }
                await self._reject_and_purge(
                    session,
                    audio_session,
                    incident,
                    reason_code="CONFLICTING_CHUNK_REPLAY",
                    actor=actor,
                )
                await session.commit()
                raise ApplicationError(
                    "CONFLICTING_CHUNK_REPLAY",
                    "A conflicting chunk replay invalidated the session and purged quarantine.",
                    status_code=409,
                )

            received_sequences = set(
                (
                    await session.scalars(
                        select(AudioChunkRecord.sequence).where(
                            AudioChunkRecord.session_id == audio_session.id
                        )
                    )
                ).all()
            )
            next_sequence = next(
                (
                    int(item["sequence"])
                    for item in plan.chunks
                    if int(item["sequence"]) not in received_sequences
                ),
                plan.chunk_count,
            )
            if sequence != next_sequence:
                raise ApplicationError(
                    "AUDIO_CHUNK_OUT_OF_ORDER",
                    "Upload the next deterministic chunk sequence before this one.",
                    status_code=409,
                    extra={"next_sequence": next_sequence},
                )

            await asyncio.to_thread(_write_atomic, path, content)
            session.add(
                AudioChunkRecord(
                    id=str(uuid.uuid4()),
                    session_id=audio_session.id,
                    sequence=sequence,
                    byte_count=len(content),
                    sha256=actual_sha256,
                    mime_type=fixture.mime_type,
                    quarantine_handle=str(uuid.uuid4()),
                    state="STORED",
                    expires_at=audio_session.quarantine_expires_at,
                )
            )
            audio_session.state = "UPLOADING"
            audio_session.version += 1
            await session.commit()
            return {
                "session_id": audio_session.id,
                "sequence": sequence,
                "state": "STORED",
                "byte_count": len(content),
                "sha256": actual_sha256,
                "session_version": audio_session.version,
                "idempotent_replay": False,
            }

    async def get_session(self, session_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            audio_session = await self._audio_session(session, session_id)
            incident = await self._incident(session, audio_session.incident_id)
            asset = await self._asset_by_id(session, audio_session.asset_id)
            plan = await self._plan_by_id(session, audio_session.chunk_plan_id)
            if await self._expire_if_needed(session, audio_session, incident):
                await session.commit()
            return await self._session_payload(session, audio_session, incident, asset, plan)

    async def reject_oversized_upload(self, session_id: str, *, actor: str) -> None:
        """Terminalize a session without retaining bytes from an oversized request."""

        async with self.database.sessions() as session:
            audio_session = await self._audio_session(session, session_id, lock=True)
            if audio_session.state not in ACTIVE_STATES:
                return
            incident = await self._incident(session, audio_session.incident_id)
            await self._reject_and_purge(
                session,
                audio_session,
                incident,
                reason_code="AUDIO_CHUNK_TOO_LARGE",
                actor=actor,
            )
            await session.commit()

    async def finalize(
        self,
        session_id: str,
        *,
        expected_session_version: int,
        expected_incident_version: int,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions() as session:
            audio_session = await self._audio_session(session, session_id, lock=True)
            incident = await self._incident(session, audio_session.incident_id)
            if audio_session.state == "FINALIZED":
                return await self._finalized_payload(session, audio_session, incident)
            self._expect_session_version(audio_session, expected_session_version)
            self._expect_incident_version(incident, expected_incident_version)
            if await self._expire_if_needed(session, audio_session, incident):
                await session.commit()
                raise ApplicationError(
                    "AUDIO_SESSION_EXPIRED",
                    "The bounded quarantine window expired; create a new session.",
                    status_code=410,
                )
            if audio_session.state not in ACTIVE_STATES:
                raise self._terminal_state_error(audio_session)
            asset = await self._asset_by_id(session, audio_session.asset_id)
            plan = await self._plan_by_id(session, audio_session.chunk_plan_id)
            try:
                self._validated_session_binding(audio_session, asset, plan)
            except ApplicationError as exc:
                await self._reject_and_purge(
                    session,
                    audio_session,
                    incident,
                    reason_code=exc.code,
                    actor=actor,
                )
                await session.commit()
                raise

            rows = list(
                (
                    await session.scalars(
                        select(AudioChunkRecord)
                        .where(AudioChunkRecord.session_id == audio_session.id)
                        .order_by(AudioChunkRecord.sequence)
                    )
                ).all()
            )
            by_sequence = {row.sequence: row for row in rows}
            missing = [
                int(item["sequence"])
                for item in plan.chunks
                if int(item["sequence"]) not in by_sequence
            ]
            if missing:
                raise ApplicationError(
                    "AUDIO_CHUNKS_INCOMPLETE",
                    "All deterministic chunks must be present before finalization.",
                    status_code=409,
                    extra={"missing_sequences": missing},
                )

            parts: list[bytes] = []
            integrity_failure: str | None = None
            for expected in plan.chunks:
                sequence = int(expected["sequence"])
                row = by_sequence[sequence]
                path = self._chunk_path(audio_session.id, sequence)
                if not path.is_file():
                    integrity_failure = "QUARANTINE_CHUNK_MISSING"
                    break
                content = await asyncio.to_thread(_read_bytes, path)
                if (
                    len(content) != int(expected["length"])
                    or sha256_bytes(content) != str(expected["sha256"])
                    or row.sha256 != str(expected["sha256"])
                    or row.byte_count != int(expected["length"])
                ):
                    integrity_failure = "QUARANTINE_INTEGRITY_FAILURE"
                    break
                parts.append(content)
            combined = b"".join(parts)
            if integrity_failure is None and (
                len(combined) != audio_session.expected_size
                or sha256_bytes(combined) != audio_session.expected_sha256
            ):
                integrity_failure = "FINAL_AUDIO_INTEGRITY_FAILURE"
            if integrity_failure is not None:
                await self._reject_and_purge(
                    session,
                    audio_session,
                    incident,
                    reason_code=integrity_failure,
                    actor=actor,
                )
                await session.commit()
                raise ApplicationError(
                    integrity_failure,
                    "Final byte verification failed; quarantine was purged and ASR was not run.",
                    status_code=422,
                )

            object_manifest_id = str(uuid.uuid4())
            opaque_key = new_opaque_object_key()
            transcript_id = str(uuid.uuid4())
            transcript_artifact = {
                "text": asset.transcript_text,
                "language": asset.language,
                "asset_sha256": asset.expected_sha256,
                "script_sha256": asset.script_sha256,
                "method": "APPROVED_MANIFEST_AUTHORED_REFERENCE",
            }
            transcript_artifact_sha256 = hashlib.sha256(
                json.dumps(transcript_artifact, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            provenance = {
                "source_mode": "SYNTHETIC_OPERATIONAL",
                "asset_key": asset.asset_key,
                "asset_version": asset.asset_version,
                "asset_sha256": asset.expected_sha256,
                "script_sha256": asset.script_sha256,
                "generator": asset.generator,
                "generator_config_sha256": asset.generator_config_sha256,
                "source_license": asset.source_license,
                "source_license_sha256": asset.source_license_sha256,
                "transcript_method": "APPROVED_MANIFEST_AUTHORED_REFERENCE",
                "asr_executed": False,
                "cloud_calls": 0,
                "human_or_participant_data": False,
            }
            transcript_record = OperationalTranscriptRecord(
                id=transcript_id,
                session_id=audio_session.id,
                incident_id=incident.id,
                revision=1,
                text=asset.transcript_text,
                language_spans=[
                    {"start_ms": 0, "end_ms": asset.duration_ms, "language": asset.language}
                ],
                segments=[
                    {
                        "segment_id": 0,
                        "start_ms": 0,
                        "end_ms": asset.duration_ms,
                        "text": asset.transcript_text,
                        "confidence": None,
                        "evidence_type": "AUTHORED_SYNTHETIC_SCRIPT",
                    }
                ],
                normalization={"applied": False, "translation_applied": False},
                provenance=provenance,
                artifact_sha256=transcript_artifact_sha256,
            )
            session.add(transcript_record)
            audio_session.state = "FINALIZED"
            audio_session.version += 1
            audio_session.actual_sha256 = audio_session.expected_sha256
            audio_session.object_manifest_id = object_manifest_id
            audio_session.transcript_id = transcript_id
            audio_session.asr_status = "NOT_RUN_MANIFEST_REFERENCE"
            audio_session.finalized_at = utc_now()
            incident.text_input = asset.transcript_text
            incident.intake_revision += 1
            incident.extraction = None
            incident.confirmed_intake = None
            incident.status = "INTAKE_READY"
            incident.version += 1
            audio_finalized_event = await self._append_event(
                session,
                incident,
                audio_session,
                "audio_finalized",
                {
                    "object_manifest_id": object_manifest_id,
                    "byte_count": len(combined),
                    "sha256": audio_session.expected_sha256,
                    "mime_type": audio_session.expected_mime_type,
                    "participant_free": True,
                },
                actor,
            )
            await self._append_event(
                session,
                incident,
                audio_session,
                "transcript_finalized",
                {
                    "transcript_id": transcript_id,
                    "artifact_sha256": transcript_artifact_sha256,
                    "method": "APPROVED_MANIFEST_AUTHORED_REFERENCE",
                    "asr_executed": False,
                    "cloud_calls": 0,
                },
                actor,
                aggregate_type="operational_transcript",
                aggregate_id=transcript_id,
                aggregate_sequence=1,
                correlation_id=audio_finalized_event.correlation_id,
                causation_id=audio_finalized_event.id,
            )
            try:
                stored_object = await self.object_store.put_verified_immutable(
                    bucket=self.settings.object_store_operational_audio_bucket,
                    key=opaque_key,
                    content=combined,
                    expected_sha256=audio_session.expected_sha256,
                    mime_type=audio_session.expected_mime_type,
                    data_class="PARTICIPANT_FREE_SYNTHETIC",
                )
            except ObjectStoreFailure as exc:
                raise ApplicationError(
                    "ORDINARY_OBJECT_STORE_WRITE_FAILED",
                    "The verified participant-free object could not be durably stored.",
                    status_code=503,
                    extra={"reason_code": exc.code},
                ) from exc

            transcript_record.provenance = provenance | {
                "ordinary_object_store": {
                    "backend": stored_object.backend,
                    "etag": stored_object.etag,
                    "verification": stored_object.provenance.get("verification"),
                }
            }
            session.add(
                OperationalAudioObjectManifestRecord(
                    id=object_manifest_id,
                    bucket_class=self.settings.object_store_operational_audio_bucket,
                    opaque_key=stored_object.key,
                    purpose="SYNTHETIC_OPERATIONAL_INTAKE",
                    data_class="PARTICIPANT_FREE_SYNTHETIC",
                    byte_count=stored_object.byte_count,
                    mime_type=stored_object.mime_type,
                    sha256=stored_object.sha256,
                    backend=stored_object.backend,
                    etag=stored_object.etag,
                    storage_provenance=stored_object.provenance,
                    retention_classification="PARTICIPANT_FREE_SYNTHETIC",
                )
            )
            try:
                await session.commit()
            except (Exception, asyncio.CancelledError):
                await session.rollback()
                try:
                    await asyncio.shield(
                        self.object_store.delete(
                            bucket=stored_object.bucket,
                            key=stored_object.key,
                        )
                    )
                except ObjectStoreFailure as cleanup_exc:
                    raise ApplicationError(
                        "OBJECT_STORE_ROLLBACK_CLEANUP_FAILED",
                        "A failed finalization requires storage reconciliation before retry.",
                        status_code=503,
                        extra={"reason_code": cleanup_exc.code},
                    ) from cleanup_exc
                raise
            await self._purge_quarantine(audio_session.id)
            return await self._finalized_payload(session, audio_session, incident)

    async def abort(
        self,
        session_id: str,
        *,
        expected_session_version: int,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions() as session:
            audio_session = await self._audio_session(session, session_id, lock=True)
            incident = await self._incident(session, audio_session.incident_id)
            if audio_session.state in TERMINAL_FAILURE_STATES:
                asset = await self._asset_by_id(session, audio_session.asset_id)
                plan = await self._plan_by_id(session, audio_session.chunk_plan_id)
                return await self._session_payload(session, audio_session, incident, asset, plan)
            if audio_session.state == "FINALIZED":
                raise ApplicationError(
                    "FINALIZED_AUDIO_IMMUTABLE",
                    "A finalized verified synthetic object cannot be aborted.",
                    status_code=409,
                )
            self._expect_session_version(audio_session, expected_session_version)
            await self._terminalize_and_purge(
                session,
                audio_session,
                incident,
                state="ABORTED",
                reason_code=reason_code,
                event_type="audio_session_aborted",
                actor=actor,
            )
            await session.commit()
            asset = await self._asset_by_id(session, audio_session.asset_id)
            plan = await self._plan_by_id(session, audio_session.chunk_plan_id)
            return await self._session_payload(session, audio_session, incident, asset, plan)

    async def transcript(self, session_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            audio_session = await self._audio_session(session, session_id)
            if audio_session.state != "FINALIZED" or not audio_session.transcript_id:
                raise ApplicationError(
                    "FINAL_TRANSCRIPT_NOT_AVAILABLE",
                    "A transcript is available only after byte-exact finalization.",
                    status_code=409,
                )
            transcript = await session.get(OperationalTranscriptRecord, audio_session.transcript_id)
            if transcript is None:
                raise ApplicationError(
                    "TRANSCRIPT_PROVENANCE_MISSING",
                    "The finalized transcript provenance is unavailable.",
                    status_code=503,
                )
            return self._transcript_payload(transcript)

    async def _approved_asset(
        self, session: AsyncSession, asset_key: str, version: int
    ) -> SyntheticAudioAssetRecord:
        asset = await session.scalar(
            select(SyntheticAudioAssetRecord).where(
                SyntheticAudioAssetRecord.asset_key == asset_key,
                SyntheticAudioAssetRecord.asset_version == version,
                SyntheticAudioAssetRecord.approval_status == "APPROVED",
            )
        )
        if asset is None:
            raise ApplicationError(
                "APPROVED_SYNTHETIC_ASSET_NOT_FOUND",
                "No approved server-known synthetic asset matches that identity.",
                status_code=404,
            )
        return asset

    async def _asset_by_id(self, session: AsyncSession, asset_id: str) -> SyntheticAudioAssetRecord:
        asset = await session.get(SyntheticAudioAssetRecord, asset_id)
        if asset is None:
            raise ApplicationError(
                "SYNTHETIC_ASSET_PROVENANCE_MISSING",
                "The bound immutable synthetic asset is unavailable.",
                status_code=503,
            )
        return asset

    async def _plan(
        self, session: AsyncSession, asset_id: str, version: int | None
    ) -> SyntheticAudioChunkPlanRecord:
        statement = select(SyntheticAudioChunkPlanRecord).where(
            SyntheticAudioChunkPlanRecord.asset_id == asset_id
        )
        if version is not None:
            statement = statement.where(SyntheticAudioChunkPlanRecord.plan_version == version)
        else:
            statement = statement.order_by(SyntheticAudioChunkPlanRecord.plan_version.desc()).limit(
                1
            )
        plan = await session.scalar(statement)
        if plan is None:
            raise ApplicationError(
                "SYNTHETIC_CHUNK_PLAN_NOT_FOUND",
                "The immutable synthetic chunk plan was not found.",
                status_code=404,
            )
        return plan

    async def _plan_by_id(
        self, session: AsyncSession, plan_id: str
    ) -> SyntheticAudioChunkPlanRecord:
        plan = await session.get(SyntheticAudioChunkPlanRecord, plan_id)
        if plan is None:
            raise ApplicationError(
                "SYNTHETIC_CHUNK_PLAN_PROVENANCE_MISSING",
                "The bound immutable chunk plan is unavailable.",
                status_code=503,
            )
        return plan

    async def _audio_session(
        self, session: AsyncSession, session_id: str, *, lock: bool = False
    ) -> AudioSessionRecord:
        audio_session = await session.get(AudioSessionRecord, session_id, with_for_update=lock)
        if audio_session is None:
            raise not_found("audio_session")
        return audio_session

    async def _incident(self, session: AsyncSession, incident_id: str) -> IncidentRecord:
        incident = await session.get(IncidentRecord, incident_id, with_for_update=True)
        if incident is None:
            raise not_found("incident")
        return incident

    def _validated_fixture(
        self, asset: SyntheticAudioAssetRecord, plan: SyntheticAudioChunkPlanRecord
    ) -> ApprovedSyntheticAsset:
        fixture = asset_by_key(asset.asset_key, asset.asset_version)
        if fixture is None:
            raise ApplicationError(
                "SYNTHETIC_ASSET_REGISTRY_DRIFT",
                "The database asset is absent from the executable allowlist.",
                status_code=503,
            )
        asset_matches = (
            asset.expected_size == len(fixture.content)
            and asset.expected_sha256 == fixture.sha256
            and asset.mime_type == fixture.mime_type
            and asset.duration_ms == fixture.duration_ms
            and asset.script_sha256 == fixture.script_sha256
            and asset.generator_config_sha256 == fixture.generator_config_sha256
            and asset.source_license_sha256 == fixture.source_license_sha256
        )
        plan_matches = (
            plan.asset_id == asset.id
            and plan.plan_version == fixture.plan_version
            and plan.plan_sha256 == fixture.plan_sha256
            and plan.chunk_count == len(fixture.chunks)
            and plan.chunks == fixture.chunks
        )
        if not asset_matches or not plan_matches:
            raise ApplicationError(
                "SYNTHETIC_ASSET_REGISTRY_DRIFT",
                "The immutable database registry and executable fixture hashes disagree.",
                status_code=503,
            )
        return fixture

    def _validated_session_binding(
        self,
        audio_session: AudioSessionRecord,
        asset: SyntheticAudioAssetRecord,
        plan: SyntheticAudioChunkPlanRecord,
    ) -> ApprovedSyntheticAsset:
        fixture = self._validated_fixture(asset, plan)
        matches = (
            audio_session.source_mode == "SYNTHETIC_OPERATIONAL"
            and audio_session.asset_id == asset.id
            and audio_session.asset_version == asset.asset_version
            and audio_session.chunk_plan_id == plan.id
            and audio_session.chunk_plan_sha256 == plan.plan_sha256
            and audio_session.expected_size == asset.expected_size
            and audio_session.expected_sha256 == asset.expected_sha256
            and audio_session.expected_mime_type == asset.mime_type
            and audio_session.duration_ms == asset.duration_ms
        )
        if not matches:
            raise ApplicationError(
                "AUDIO_SESSION_BINDING_DRIFT",
                "The session no longer matches its frozen synthetic registry binding.",
                status_code=503,
            )
        return fixture

    @staticmethod
    def _expected_chunk(plan: SyntheticAudioChunkPlanRecord, sequence: int) -> dict[str, Any]:
        expected = next(
            (item for item in plan.chunks if int(item["sequence"]) == sequence),
            None,
        )
        if expected is None:
            raise ApplicationError(
                "AUDIO_CHUNK_SEQUENCE_INVALID",
                "The sequence is not present in the immutable chunk plan.",
                status_code=422,
            )
        return expected

    async def _expire_if_needed(
        self,
        session: AsyncSession,
        audio_session: AudioSessionRecord,
        incident: IncidentRecord,
    ) -> bool:
        if (
            audio_session.state in ACTIVE_STATES
            and _as_utc(audio_session.quarantine_expires_at) <= utc_now()
        ):
            await self._terminalize_and_purge(
                session,
                audio_session,
                incident,
                state="EXPIRED",
                reason_code="QUARANTINE_TTL_EXPIRED",
                event_type="audio_session_expired",
                actor="system-audio-retention",
            )
            return True
        return False

    async def _reject_and_purge(
        self,
        session: AsyncSession,
        audio_session: AudioSessionRecord,
        incident: IncidentRecord,
        *,
        reason_code: str,
        actor: str,
    ) -> None:
        await self._terminalize_and_purge(
            session,
            audio_session,
            incident,
            state="REJECTED",
            reason_code=reason_code,
            event_type="audio_session_rejected",
            actor=actor,
        )

    async def _terminalize_and_purge(
        self,
        session: AsyncSession,
        audio_session: AudioSessionRecord,
        incident: IncidentRecord,
        *,
        state: str,
        reason_code: str,
        event_type: str,
        actor: str,
    ) -> None:
        await self._purge_quarantine(audio_session.id)
        await session.execute(
            delete(AudioChunkRecord).where(AudioChunkRecord.session_id == audio_session.id)
        )
        audio_session.state = state
        audio_session.rejection_reason = reason_code
        audio_session.aborted_at = utc_now()
        audio_session.version += 1
        if incident.status == "INPUT_RECEIVED":
            incident.status = "DRAFT"
            incident.version += 1
        await self._append_event(
            session,
            incident,
            audio_session,
            event_type,
            {
                "reason_code": reason_code,
                "quarantine_purged": True,
                "asr_scheduled": False,
            },
            actor,
        )

    async def _append_event(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        audio_session: AudioSessionRecord,
        event_type: str,
        payload: dict[str, Any],
        actor: str,
        *,
        aggregate_type: str = "audio_session",
        aggregate_id: str | None = None,
        aggregate_sequence: int | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
    ) -> EventRecord:
        return await append_domain_event(
            session,
            incident,
            event_type,
            payload,
            actor,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id or audio_session.id,
            aggregate_sequence=(
                audio_session.version if aggregate_sequence is None else aggregate_sequence
            ),
            correlation_id=correlation_id,
            causation_id=causation_id,
        )

    async def _session_payload(
        self,
        session: AsyncSession,
        audio_session: AudioSessionRecord,
        incident: IncidentRecord,
        asset: SyntheticAudioAssetRecord,
        plan: SyntheticAudioChunkPlanRecord,
    ) -> dict[str, Any]:
        chunks = list(
            (
                await session.scalars(
                    select(AudioChunkRecord)
                    .where(AudioChunkRecord.session_id == audio_session.id)
                    .order_by(AudioChunkRecord.sequence)
                )
            ).all()
        )
        received = [row.sequence for row in chunks]
        missing = [
            int(item["sequence"]) for item in plan.chunks if int(item["sequence"]) not in received
        ]
        return {
            "id": audio_session.id,
            "incident_id": audio_session.incident_id,
            "incident_status": incident.status,
            "incident_version": incident.version,
            "source_mode": audio_session.source_mode,
            "state": audio_session.state,
            "version": audio_session.version,
            "asset": {
                "key": asset.asset_key,
                "version": asset.asset_version,
                "sha256": audio_session.expected_sha256,
                "byte_count": audio_session.expected_size,
                "mime_type": audio_session.expected_mime_type,
                "duration_ms": audio_session.duration_ms,
            },
            "chunk_plan": {
                "version": plan.plan_version,
                "sha256": plan.plan_sha256,
                "chunk_count": plan.chunk_count,
                "chunks": plan.chunks,
            },
            "received_sequences": received,
            "missing_sequences": missing,
            "quarantine_expires_at": _iso(audio_session.quarantine_expires_at),
            "actual_sha256": audio_session.actual_sha256,
            "object_manifest_id": audio_session.object_manifest_id,
            "transcript_id": audio_session.transcript_id,
            "asr_status": audio_session.asr_status,
            "retention_classification": audio_session.retention_classification,
            "rejection_reason": audio_session.rejection_reason,
            "finalized_at": _iso(audio_session.finalized_at),
            "aborted_at": _iso(audio_session.aborted_at),
            "created_at": _iso(audio_session.created_at),
            "updated_at": _iso(audio_session.updated_at),
            "safety": {
                "synthetic_only": True,
                "participant_data": False,
                "microphone_supported": False,
                "cloud_calls": 0,
            },
        }

    async def _finalized_payload(
        self,
        session: AsyncSession,
        audio_session: AudioSessionRecord,
        incident: IncidentRecord,
    ) -> dict[str, Any]:
        asset = await self._asset_by_id(session, audio_session.asset_id)
        plan = await self._plan_by_id(session, audio_session.chunk_plan_id)
        result = await self._session_payload(session, audio_session, incident, asset, plan)
        if audio_session.object_manifest_id:
            manifest = await session.get(
                OperationalAudioObjectManifestRecord,
                audio_session.object_manifest_id,
            )
            if manifest is not None:
                result["object_manifest"] = {
                    "id": manifest.id,
                    "bucket_class": manifest.bucket_class,
                    "opaque_key": manifest.opaque_key,
                    "purpose": manifest.purpose,
                    "data_class": manifest.data_class,
                    "byte_count": manifest.byte_count,
                    "mime_type": manifest.mime_type,
                    "sha256": manifest.sha256,
                    "backend": manifest.backend,
                    "etag": manifest.etag,
                    "storage_provenance": manifest.storage_provenance,
                    "retention_classification": manifest.retention_classification,
                    "created_at": _iso(manifest.created_at),
                }
        if audio_session.transcript_id:
            transcript = await session.get(OperationalTranscriptRecord, audio_session.transcript_id)
            if transcript is not None:
                result["transcript"] = self._transcript_payload(transcript)
        return result

    @staticmethod
    def _transcript_payload(transcript: OperationalTranscriptRecord) -> dict[str, Any]:
        return {
            "id": transcript.id,
            "session_id": transcript.session_id,
            "incident_id": transcript.incident_id,
            "revision": transcript.revision,
            "status": "FINAL",
            "text": transcript.text,
            "language_spans": transcript.language_spans,
            "segments": transcript.segments,
            "normalization": transcript.normalization,
            "provenance": transcript.provenance,
            "artifact_sha256": transcript.artifact_sha256,
            "created_at": _iso(transcript.created_at),
        }

    @staticmethod
    def _asset_payload(
        asset: SyntheticAudioAssetRecord,
        plan: SyntheticAudioChunkPlanRecord,
        fixture: ApprovedSyntheticAsset,
    ) -> dict[str, Any]:
        return {
            "key": asset.asset_key,
            "version": asset.asset_version,
            "scenario_id": asset.scenario_id,
            "display_name": asset.display_name,
            "approval_status": asset.approval_status,
            "byte_count": asset.expected_size,
            "sha256": asset.expected_sha256,
            "mime_type": asset.mime_type,
            "codec": asset.codec,
            "duration_ms": asset.duration_ms,
            "chunk_plan": {
                "version": plan.plan_version,
                "sha256": plan.plan_sha256,
                "chunk_size_bytes": plan.chunk_size_bytes,
                "chunk_count": plan.chunk_count,
                "chunks": plan.chunks,
            },
            "provenance": {
                "generator": asset.generator,
                "generator_config_sha256": asset.generator_config_sha256,
                "script_sha256": asset.script_sha256,
                "source_license": asset.source_license,
                "source_license_sha256": asset.source_license_sha256,
                "waveform_is_speech": False,
                "transcript_method": "APPROVED_MANIFEST_AUTHORED_REFERENCE",
            },
            "content_endpoint": (
                f"/api/v1/synthetic-audio-assets/{fixture.key}/content?version={fixture.version}"
            ),
        }

    def _chunk_path(self, session_id: str, sequence: int) -> Path:
        directory = self._bounded_session_directory(self.quarantine_root, session_id)
        return directory / f"{sequence:06d}.part"

    @staticmethod
    def _bounded_session_directory(root: Path, session_id: str) -> Path:
        session_uuid = str(uuid.UUID(session_id))
        directory = (root / session_uuid).resolve()
        if directory.parent != root:
            raise RuntimeError("Audio quarantine path escaped its bounded root")
        return directory

    async def _purge_quarantine(self, session_id: str) -> None:
        directory = self._bounded_session_directory(self.quarantine_root, session_id)
        await asyncio.to_thread(_purge_directory, directory)

    @staticmethod
    def _expect_incident_version(incident: IncidentRecord, expected: int) -> None:
        if incident.version != expected:
            raise version_conflict(incident.version)

    @staticmethod
    def _expect_session_version(audio_session: AudioSessionRecord, expected: int) -> None:
        if audio_session.version != expected:
            raise ApplicationError(
                "AUDIO_SESSION_VERSION_CONFLICT",
                "The audio session changed after the client snapshot was created.",
                status_code=409,
                extra={"current_version": audio_session.version},
            )

    @staticmethod
    def _terminal_state_error(audio_session: AudioSessionRecord) -> ApplicationError:
        return ApplicationError(
            "AUDIO_SESSION_NOT_UPLOADABLE",
            f"The audio session is terminal ({audio_session.state}).",
            status_code=409,
        )
