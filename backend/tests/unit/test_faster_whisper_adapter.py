"""The ASR adapter is tested without downloading or loading a real model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from backend.app.adapters.speech import FasterWhisperAdapter


@dataclass
class _Segment:
    start: float
    end: float
    text: str


@dataclass
class _Info:
    language: str = "en"
    language_probability: float = 0.98


class _Model:
    def transcribe(self, audio: str, **kwargs: Any) -> tuple[list[_Segment], _Info]:
        assert Path(audio).is_file()
        assert kwargs["beam_size"] == 1
        return [
            _Segment(0.0, 0.8, " synthetic call "),
            _Segment(0.8, 1.5, " near fictional station "),
        ], _Info()


def _model_directory(tmp_path: Path) -> Path:
    model = tmp_path / "model"
    model.mkdir()
    (model / "config.json").write_text("{}", encoding="utf-8")
    (model / "model.bin").write_bytes(b"synthetic-model-placeholder")
    (model / "tokenizer.json").write_text("{}", encoding="utf-8")
    return model


def test_missing_model_is_not_downloaded(tmp_path: Path) -> None:
    adapter = FasterWhisperAdapter(tmp_path / "missing")
    readiness = adapter.readiness()
    assert readiness.ready is False
    assert readiness.reason_code == "LOCAL_MODEL_DIRECTORY_MISSING"
    assert readiness.local_only is True


@pytest.mark.asyncio
async def test_local_transcript_has_frozen_provenance(tmp_path: Path) -> None:
    model_path = _model_directory(tmp_path)
    audio_path = tmp_path / "fixture.wav"
    audio_path.write_bytes(b"RIFF-synthetic-test")
    calls: list[dict[str, Any]] = []

    def factory(*args: Any, **kwargs: Any) -> _Model:
        calls.append({"args": args, "kwargs": kwargs})
        return _Model()

    adapter = FasterWhisperAdapter(model_path, model_factory=factory)
    transcript = await adapter.transcribe(audio_path)

    assert transcript.text == "synthetic call near fictional station"
    assert transcript.language == "en"
    assert transcript.language_probability == 0.98
    assert len(transcript.model_artifact_sha256) == 64
    assert calls[0]["kwargs"]["local_files_only"] is True
