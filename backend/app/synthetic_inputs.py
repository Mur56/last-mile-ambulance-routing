"""Server-owned allowlist for inputs permitted to leave the local trust boundary.

Client-provided scenario identifiers and attestations are never sufficient to
classify text as synthetic.  A remote-model request is eligible only when its
scenario/text pair exactly matches a reviewed, hash-pinned repository fixture.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Final, Literal

from .audio.assets import APPROVED_ASSETS

InputDataClass = Literal["FULLY_SYNTHETIC", "UNVERIFIED_OPERATOR_INPUT"]

_BENCHMARK_SHA256: Final = "da947853fe744cb6eeb968c94e7afaa2ac6c575833f0d938cacfbf0487d4fbc6"
_BENCHMARK_BYTES: Final = 1971
_BENCHMARK_RECORDS: Final = 10


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def approved_synthetic_pairs() -> frozenset[tuple[str, str]]:
    """Load and integrity-check all reviewed scenario/transcript pairs."""

    path = _repository_root() / "data" / "synthetic" / "intake_benchmark_v1.jsonl"
    payload = path.read_bytes()
    if len(payload) != _BENCHMARK_BYTES:
        raise ValueError("SYNTHETIC_INPUT_REGISTRY_SIZE_MISMATCH")
    if hashlib.sha256(payload).hexdigest() != _BENCHMARK_SHA256:
        raise ValueError("SYNTHETIC_INPUT_REGISTRY_HASH_MISMATCH")

    pairs: set[tuple[str, str]] = set()
    for raw_line in payload.decode("utf-8").splitlines():
        row = json.loads(raw_line)
        case_id = row.get("case_id")
        text = row.get("text")
        if (
            not isinstance(case_id, str)
            or not isinstance(text, str)
            or row.get("participant_free") is not True
        ):
            raise ValueError("SYNTHETIC_INPUT_REGISTRY_ROW_INVALID")
        pairs.add((f"sim-{case_id.lower()}", text))

    if len(pairs) != _BENCHMARK_RECORDS:
        raise ValueError("SYNTHETIC_INPUT_REGISTRY_COUNT_MISMATCH")

    for asset in APPROVED_ASSETS:
        pairs.add((asset.scenario_id, asset.transcript_text))
    return frozenset(pairs)


def classify_input(scenario_id: str, transcript: str) -> InputDataClass:
    """Fail closed when the registry is unavailable, changed, or unmatched."""

    try:
        approved = (scenario_id, transcript.strip()) in approved_synthetic_pairs()
    except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
        approved = False
    return "FULLY_SYNTHETIC" if approved else "UNVERIFIED_OPERATOR_INPUT"


def is_manifest_approved(scenario_id: str, transcript: str) -> bool:
    return classify_input(scenario_id, transcript) == "FULLY_SYNTHETIC"
