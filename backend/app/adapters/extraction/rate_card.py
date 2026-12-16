"""Reviewed integer-only OpenAI price calculations and budget admission."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import UsageRecord


class RateCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int
    provider: str
    model: str
    currency: str
    service_tier: str
    effective_date: str
    retrieved_at: str
    source_url: str
    token_quantum: int = Field(gt=0)
    rates_micro_usd: dict[str, int]
    conditions: dict[str, object]

    @model_validator(mode="after")
    def complete_categories(self) -> RateCard:
        required = {
            "uncached_input",
            "cached_read_input",
            "explicit_cache_write_input",
            "output",
            "reasoning_output",
        }
        if self.currency != "USD" or required - self.rates_micro_usd.keys():
            raise ValueError("Rate card is not a complete reviewed USD card")
        if any(value < 0 for value in self.rates_micro_usd.values()):
            raise ValueError("Rates cannot be negative")
        return self


@dataclass(frozen=True, slots=True)
class LoadedRateCard:
    card: RateCard
    sha256: str

    @classmethod
    def load(cls, path: Path, expected_sha256: str) -> LoadedRateCard:
        raw = path.read_bytes()
        actual = hashlib.sha256(raw).hexdigest()
        if actual.lower() != expected_sha256.lower():
            raise ValueError("OPENAI_RATE_CARD_SHA256 does not match the reviewed file")
        return cls(RateCard.model_validate_json(raw), actual)

    @staticmethod
    def _ceil_cost(tokens: int, numerator: int, quantum: int) -> int:
        return (tokens * numerator + quantum - 1) // quantum

    def maximum_cost(self, input_tokens: int, output_tokens: int) -> int:
        rates = self.card.rates_micro_usd
        # Explicit caching is disabled, but conservative admission uses the higher
        # input/cache-write rate as required by the master specification.
        input_rate = max(rates["uncached_input"], rates["explicit_cache_write_input"])
        return self._ceil_cost(input_tokens, input_rate, self.card.token_quantum) + self._ceil_cost(
            output_tokens, rates["output"], self.card.token_quantum
        )

    def actual_cost(self, usage: UsageRecord) -> int:
        mapping: Mapping[str, int] = {
            "uncached_input": usage.uncached_input_tokens,
            "cached_read_input": usage.cached_read_input_tokens,
            "explicit_cache_write_input": usage.cache_write_input_tokens,
            "output": usage.output_tokens,
            "reasoning_output": usage.reasoning_output_tokens,
        }
        return sum(
            self._ceil_cost(
                tokens,
                self.card.rates_micro_usd[category],
                self.card.token_quantum,
            )
            for category, tokens in mapping.items()
        )
