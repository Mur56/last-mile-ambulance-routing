"""Reviewed rate-card integrity and integer cost contracts."""

from __future__ import annotations

import unittest
from pathlib import Path

_STACK_AVAILABLE = False
_STACK_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    from backend.app.adapters.extraction.contracts import UsageRecord
    from backend.app.adapters.extraction.rate_card import LoadedRateCard

    _STACK_AVAILABLE = True
except ModuleNotFoundError as exc:
    if (exc.name or "").split(".")[0] not in {
        "httpx",
        "openai",
        "pydantic_settings",
    }:
        raise
    _STACK_IMPORT_ERROR = exc


@unittest.skipUnless(
    _STACK_AVAILABLE,
    f"rate-card contract dependencies are not installed: {_STACK_IMPORT_ERROR}",
)
class RateCardContractTests(unittest.TestCase):
    EXPECTED_SHA256 = "698bddfae2040ff59360597c6d3fdc6cbbe4c7aac1279c3fe48404130bd688ba"

    @classmethod
    def _path(cls) -> Path:
        repository_root = Path(__file__).resolve().parents[3]
        return repository_root / "config/openai-rate-cards/gpt-5.6-luna-2026-08-01.json"

    def test_reviewed_file_requires_an_exact_sha256_match(self) -> None:
        loaded = LoadedRateCard.load(self._path(), self.EXPECTED_SHA256)
        self.assertEqual(loaded.sha256, self.EXPECTED_SHA256)
        with self.assertRaisesRegex(ValueError, "SHA256"):
            LoadedRateCard.load(self._path(), "0" * 64)

    def test_costs_use_integer_ceiling_for_every_token_category(self) -> None:
        loaded = LoadedRateCard.load(self._path(), self.EXPECTED_SHA256)

        # Admission uses the larger explicit-cache-write input price even
        # though explicit caching is disabled: 2,500 + 7,200 micro-USD.
        self.assertEqual(loaded.maximum_cost(input_tokens=2_000, output_tokens=1_200), 9_700)

        usage = UsageRecord(
            uncached_input_tokens=1_001,
            cached_read_input_tokens=1,
            cache_write_input_tokens=1,
            output_tokens=1,
            reasoning_output_tokens=1,
        )
        # 1001 + ceil(.1) + ceil(1.25) + 6 + 6 = 1016 micro-USD.
        self.assertEqual(loaded.actual_cost(usage), 1_016)
