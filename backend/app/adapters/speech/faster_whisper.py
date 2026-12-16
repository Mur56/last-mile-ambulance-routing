"""Offline faster-whisper adapter that refuses implicit model downloads."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class _Segment(Protocol):
    start: float
    end: float
    text: str


class _Model(Protocol):
    def transcribe(self, audio: str, **kwargs: Any) -> tuple[Iterable[_Segment], Any]: ...


@dataclass(frozen=True, slots=True)
class ASRReadiness:
    ready: bool
    reason_code: str
    model_path: str
    local_only: bool = True


@dataclass(frozen=True, slots=True)
class LocalTranscriptSegment:
    index: int
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True, slots=True)
class LocalTranscript:
    text: str
    segments: tuple[LocalTranscriptSegment, ...]
    language: str | None
    language_probability: float | None
    model_artifact_sha256: str
    local_only: bool = True


class FasterWhisperAdapter:
    """Load only a pre-provisioned local model directory and run off the event loop."""

    def __init__(
        self,
        model_path: Path,
        *,
        device: str = "cpu",
        compute_type: str = "int8",
        model_factory: Callable[..., _Model] | None = None,
    ) -> None:
        self.model_path = model_path.resolve()
        self.device = device
        self.compute_type = compute_type
        self._model_factory = model_factory
        self._model: _Model | None = None

    def readiness(self) -> ASRReadiness:
        if not self.model_path.is_dir():
            return ASRReadiness(False, "LOCAL_MODEL_DIRECTORY_MISSING", str(self.model_path))
        required = ("config.json", "model.bin", "tokenizer.json")
        if any(not (self.model_path / name).is_file() for name in required):
            return ASRReadiness(False, "LOCAL_MODEL_ARTIFACT_INCOMPLETE", str(self.model_path))
        return ASRReadiness(True, "READY", str(self.model_path))

    async def transcribe(self, audio_path: Path, *, language: str | None = None) -> LocalTranscript:
        readiness = self.readiness()
        if not readiness.ready:
            raise RuntimeError(readiness.reason_code)
        resolved_audio = await asyncio.to_thread(self._validated_audio_path, audio_path)
        return await asyncio.to_thread(self._transcribe_sync, resolved_audio, language)

    @staticmethod
    def _validated_audio_path(audio_path: Path) -> Path:
        resolved_audio = audio_path.resolve()
        if not resolved_audio.is_file():
            raise FileNotFoundError(resolved_audio)
        return resolved_audio

    def _transcribe_sync(self, audio_path: Path, language: str | None) -> LocalTranscript:
        model = self._load_model()
        raw_segments, info = model.transcribe(
            str(audio_path),
            language=language,
            beam_size=1,
            best_of=1,
            temperature=0.0,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        segments = tuple(
            LocalTranscriptSegment(
                index=index,
                start_ms=max(0, round(segment.start * 1_000)),
                end_ms=max(0, round(segment.end * 1_000)),
                text=segment.text.strip(),
            )
            for index, segment in enumerate(raw_segments)
            if segment.text.strip()
        )
        return LocalTranscript(
            text=" ".join(segment.text for segment in segments),
            segments=segments,
            language=getattr(info, "language", language),
            language_probability=getattr(info, "language_probability", None),
            model_artifact_sha256=self._model_manifest_hash(),
        )

    def _load_model(self) -> _Model:
        if self._model is not None:
            return self._model
        factory = self._model_factory
        if factory is None:
            from faster_whisper import WhisperModel  # type: ignore[import-untyped]

            factory = WhisperModel
        self._model = factory(
            str(self.model_path),
            device=self.device,
            compute_type=self.compute_type,
            local_files_only=True,
        )
        return self._model

    def _model_manifest_hash(self) -> str:
        digest = hashlib.sha256()
        for path in sorted(item for item in self.model_path.rglob("*") if item.is_file()):
            relative = path.relative_to(self.model_path).as_posix().encode("utf-8")
            digest.update(len(relative).to_bytes(4, "big"))
            digest.update(relative)
            digest.update(path.stat().st_size.to_bytes(8, "big"))
            with path.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    digest.update(block)
        return digest.hexdigest()
