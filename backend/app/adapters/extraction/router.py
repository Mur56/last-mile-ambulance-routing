"""Explicit provider router with schema repair and deterministic fallback."""

from __future__ import annotations

import re
from typing import Literal

from backend.app.settings import Settings
from backend.app.synthetic_inputs import InputDataClass

from .baseline import extract_with_baseline
from .contracts import (
    ExtractionRequest,
    ProviderReadiness,
    ProviderStatus,
    RoutedExtraction,
    TranscriptSegment,
)
from .ollama_adapter import OllamaAdapter
from .openai_responses_adapter import OpenAIResponsesAdapter


def segment_transcript(transcript: str) -> list[TranscriptSegment]:
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", transcript) if part.strip()]
    return [TranscriptSegment(segment_id=index, text=text) for index, text in enumerate(parts)]


class ExtractionRouter:
    """A logical invocation stays on exactly one model provider."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.openai_adapter = OpenAIResponsesAdapter(settings)
        self.ollama_adapter = OllamaAdapter(settings)
        self.adapters: dict[Literal["openai", "ollama"], OpenAIResponsesAdapter | OllamaAdapter] = {
            "openai": self.openai_adapter,
            "ollama": self.ollama_adapter,
        }

    async def readiness(self) -> list[ProviderReadiness]:
        # A disallowed provider must cause no network or credential access merely
        # because an operator opens the status page.
        result: list[ProviderReadiness] = []
        for provider in ("openai", "ollama"):
            selected = provider == self.settings.intake_llm_provider
            if provider not in self.settings.intake_llm_allowed_providers:
                result.append(
                    ProviderReadiness(
                        provider=provider,
                        ready=False,
                        selected=selected,
                        local=provider == "ollama",
                        model=self._model(provider),
                        reason_code="PROVIDER_NOT_ALLOWED",
                    )
                )
                continue
            result.append(await self.adapters[provider].readiness())
        return result

    async def extract(
        self,
        *,
        invocation_id: str,
        scenario_id: str,
        transcript: str,
        data_class: InputDataClass,
        provider: Literal["openai", "ollama"] | None,
        remote_processing_acknowledged: bool,
    ) -> RoutedExtraction:
        selected = provider or self.settings.intake_llm_provider
        segments = segment_transcript(transcript)
        if selected not in self.settings.intake_llm_allowed_providers:
            payload = extract_with_baseline(transcript, segments)
            return RoutedExtraction(
                selected_provider=selected,
                provider_status=ProviderStatus.POLICY_BLOCKED,
                provider_model=self._model(selected),
                payload=payload,
                fallback_used=True,
                fallback_reason="PROVIDER_NOT_ALLOWED",
                attempts=[],
            )

        request = ExtractionRequest(
            invocation_id=invocation_id,
            scenario_id=scenario_id,
            transcript=transcript,
            segments=segments,
            data_class=data_class,
            remote_processing_acknowledged=remote_processing_acknowledged,
        )
        adapter = self.adapters[selected]
        result = await adapter.extract(request)
        attempts = list(result.attempts)

        if result.status is ProviderStatus.INVALID_OUTPUT and result.raw_json:
            errors = result.attempts[-1].validation_errors if result.attempts else ["invalid"]
            repair = request.model_copy(
                update={
                    "attempt_kind": "SCHEMA_REPAIR",
                    "prior_json": result.raw_json,
                    "validation_errors": errors,
                }
            )
            repaired = await adapter.extract(repair)
            # Renumber a separate adapter call so the logical ledger remains monotonic.
            for attempt in repaired.attempts:
                attempts.append(attempt.model_copy(update={"attempt_no": len(attempts) + 1}))
            result = repaired

        if result.status is ProviderStatus.SUCCESS and result.payload is not None:
            return RoutedExtraction(
                selected_provider=selected,
                provider_status=result.status,
                provider_model=result.model,
                payload=result.payload,
                fallback_used=False,
                fallback_reason=None,
                attempts=attempts,
            )

        return RoutedExtraction(
            selected_provider=selected,
            provider_status=result.status,
            provider_model=result.model,
            payload=extract_with_baseline(transcript, segments),
            fallback_used=True,
            fallback_reason=result.reason_code or result.status.value,
            attempts=attempts,
        )

    def _model(self, provider: Literal["openai", "ollama"]) -> str:
        return self.settings.openai_model if provider == "openai" else self.settings.ollama_model
