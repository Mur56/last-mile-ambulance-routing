"""Integrity-checked prompt used by both intake extraction providers."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path

_PROMPT_PATH = (
    Path(__file__).resolve().parents[4]
    / "config"
    / "extraction-prompts"
    / "v1"
    / "intake-structured-extraction.md"
)
_PROMPT_VERSION = "1.0.0"
_EXPECTED_SHA256 = "5ec974916d2535ab11f06bcd9f00bbf35688706ef7b4b124d2983b4276564d18"


@dataclass(frozen=True, slots=True)
class ExtractionPrompt:
    version: str
    text: str
    sha256: str
    relative_path: str


@lru_cache
def intake_extraction_prompt() -> ExtractionPrompt:
    try:
        raw = _PROMPT_PATH.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError("unable to load the reviewed intake extraction prompt") from exc
    if text.startswith("\ufeff"):
        raise RuntimeError("the intake extraction prompt must not contain a UTF-8 BOM")
    canonical = text.replace("\r\n", "\n").replace("\r", "\n")
    if not canonical.strip():
        raise RuntimeError("the intake extraction prompt must not be empty")
    actual = sha256(canonical.encode("utf-8")).hexdigest()
    if not compare_digest(actual, _EXPECTED_SHA256):
        raise RuntimeError("the reviewed intake extraction prompt failed its SHA-256 check")
    return ExtractionPrompt(
        version=_PROMPT_VERSION,
        text=canonical,
        sha256=actual,
        relative_path="config/extraction-prompts/v1/intake-structured-extraction.md",
    )
