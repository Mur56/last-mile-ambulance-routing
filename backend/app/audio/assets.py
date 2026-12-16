"""Deterministic, server-known synthetic audio fixtures.

The operational API never registers client-provided media.  Every accepted byte
must match one of the immutable fixtures declared here and its database copy.
The initial fixture is a short conformance waveform rather than human speech;
its associated text is an authored synthetic scenario script and is labelled as
such in transcript provenance (it is not represented as an ASR result).
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from typing import Final


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return sha256_bytes(value.encode("utf-8"))


def _conformance_wav() -> bytes:
    """Return a byte-stable one-second, mono, 8 kHz, 8-bit PCM waveform."""

    sample_rate = 8_000
    # An integer-only stepped waveform keeps the fixture reproducible across
    # Python/platform versions.  It is intentionally not claimed to be speech.
    cycle = bytes((96, 104, 112, 120, 128, 136, 144, 152, 160, 152, 144, 136, 128, 120, 112, 104))
    samples = (cycle * ((sample_rate + len(cycle) - 1) // len(cycle)))[:sample_rate]
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(samples),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate,
        1,
        8,
        b"data",
        len(samples),
    )
    return header + samples


@dataclass(frozen=True, slots=True)
class ApprovedSyntheticAsset:
    key: str
    version: int
    scenario_id: str
    display_name: str
    mime_type: str
    codec: str
    duration_ms: int
    chunk_size_bytes: int
    plan_version: int
    transcript_text: str
    language: str
    generator: str
    generator_config: str
    source_license: str
    content: bytes

    @property
    def sha256(self) -> str:
        return sha256_bytes(self.content)

    @property
    def script_sha256(self) -> str:
        return sha256_text(self.transcript_text)

    @property
    def generator_config_sha256(self) -> str:
        return sha256_text(self.generator_config)

    @property
    def source_license_sha256(self) -> str:
        return sha256_text(self.source_license)

    @property
    def chunks(self) -> list[dict[str, int | str]]:
        result: list[dict[str, int | str]] = []
        for sequence, offset in enumerate(range(0, len(self.content), self.chunk_size_bytes)):
            chunk = self.content[offset : offset + self.chunk_size_bytes]
            result.append(
                {
                    "sequence": sequence,
                    "offset": offset,
                    "length": len(chunk),
                    "sha256": sha256_bytes(chunk),
                }
            )
        return result

    @property
    def plan_sha256(self) -> str:
        encoded = json.dumps(
            self.chunks,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return sha256_bytes(encoded)


CONFORMANCE_ASSET: Final = ApprovedSyntheticAsset(
    key="sim-mumbai-cardiac-conformance-wav",
    version=1,
    scenario_id="sim-audio-cardiac-001",
    display_name="Synthetic cardiac intake conformance waveform",
    mime_type="audio/wav",
    codec="PCM_U8_MONO_8000HZ",
    duration_ms=1_000,
    chunk_size_bytes=2_048,
    plan_version=1,
    transcript_text=(
        "A synthetic adult reports chest pain and collapse near the fictional West Sports Ground."
    ),
    language="en",
    generator="integer-step-waveform-v1",
    generator_config="mono=1;sample_rate=8000;bits=8;duration_ms=1000;cycle=v1",
    source_license="CC0-1.0 project-authored synthetic fixture",
    content=_conformance_wav(),
)

APPROVED_ASSETS: Final = (CONFORMANCE_ASSET,)


def asset_by_key(key: str, version: int) -> ApprovedSyntheticAsset | None:
    return next(
        (asset for asset in APPROVED_ASSETS if asset.key == key and asset.version == version), None
    )
