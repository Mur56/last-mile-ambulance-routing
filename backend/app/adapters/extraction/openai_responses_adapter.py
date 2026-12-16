"""Strict, stateless OpenAI Responses API adapter.

No API call is made by construction until ``extract`` is explicitly invoked.
The adapter has no tools, files, conversation state, background mode, or
provider fallback. Its API origin is configurable only within the exact
official-host allow-list enforced by ``Settings`` and the egress proxy.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, Literal

import openai
from openai import AsyncOpenAI
from pydantic import ValidationError

from backend.app.settings import Settings

from .contracts import (
    AttemptRecord,
    ExtractionPayload,
    ExtractionRequest,
    ProviderReadiness,
    ProviderResult,
    ProviderStatus,
    UsageRecord,
)
from .policy import validate_remote_request
from .prompt import intake_extraction_prompt
from .rate_card import LoadedRateCard
from .schema_compiler import canonical_schema


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_error_code(exc: BaseException) -> str:
    return type(exc).__name__.upper()


class OpenAIResponsesAdapter:
    provider: Literal["openai"] = "openai"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._concurrency = asyncio.Semaphore(settings.openai_max_concurrency)

    def _rate_card(self) -> LoadedRateCard:
        return LoadedRateCard.load(
            self.settings.openai_rate_card_path,
            self.settings.openai_rate_card_sha256,
        )

    async def readiness(self) -> ProviderReadiness:
        reason: str | None = None
        try:
            self._rate_card()
        except (OSError, ValueError, json.JSONDecodeError):
            reason = "RATE_CARD_INVALID"
        if not self.settings.remote_llm_allowed:
            reason = reason or "REMOTE_LLM_DISABLED"
        if self.settings.read_openai_api_key() is None:
            reason = reason or "OPENAI_KEY_FILE_MISSING"
        return ProviderReadiness(
            provider="openai",
            ready=reason is None,
            selected=self.settings.intake_llm_provider == "openai",
            local=False,
            model=self.settings.openai_model,
            reason_code=reason,
        )

    def maximum_reservation_microusd(self) -> int:
        conservative_input_tokens = max(
            self.settings.openai_max_estimated_input_tokens,
            self.settings.openai_max_input_chars * 4,
        )
        maximum_single_call = self._rate_card().maximum_cost(
            conservative_input_tokens,
            self.settings.openai_max_output_tokens,
        )
        # The router may make one initial call and one schema-repair call;
        # either call may use the explicitly bounded transient retry. Reserve
        # the entire worst case atomically before the first egress.
        maximum_calls = 2 * (1 + self.settings.openai_app_max_retries)
        return maximum_single_call * maximum_calls

    async def extract(self, request: ExtractionRequest) -> ProviderResult:
        async with self._concurrency:
            return await self._extract_bounded(request)

    async def _extract_bounded(self, request: ExtractionRequest) -> ProviderResult:
        policy = validate_remote_request(request, self.settings)
        if not policy.allowed:
            return ProviderResult(
                status=ProviderStatus.POLICY_BLOCKED,
                provider="openai",
                model=self.settings.openai_model,
                local=False,
                reason_code=policy.reason_code,
            )

        readiness = await self.readiness()
        if not readiness.ready:
            return ProviderResult(
                status=ProviderStatus.PROVIDER_ERROR,
                provider="openai",
                model=self.settings.openai_model,
                local=False,
                reason_code=readiness.reason_code,
            )

        reservation = self.maximum_reservation_microusd()
        if reservation > self.settings.openai_daily_budget_microusd:
            return ProviderResult(
                status=ProviderStatus.BUDGET_BLOCKED,
                provider="openai",
                model=self.settings.openai_model,
                local=False,
                reason_code="MAX_REQUEST_EXCEEDS_DAILY_BUDGET",
            )
        if reservation > self.settings.openai_project_budget_microusd:
            return ProviderResult(
                status=ProviderStatus.BUDGET_BLOCKED,
                provider="openai",
                model=self.settings.openai_model,
                local=False,
                reason_code="MAX_REQUEST_EXCEEDS_PROJECT_BUDGET",
            )

        key = self.settings.read_openai_api_key()
        assert key is not None  # guarded by readiness; value never enters an error message
        client = AsyncOpenAI(
            api_key=key.get_secret_value(),
            project=self.settings.openai_project_id,
            base_url=self.settings.openai_base_url,
            timeout=self.settings.openai_timeout_s,
            max_retries=0,
        )

        attempts: list[AttemptRecord] = []
        max_attempts = 1 + self.settings.openai_app_max_retries
        input_text = self._render_input(request)
        input_hash = _sha256(input_text)
        prompt = intake_extraction_prompt()
        try:
            for attempt_index in range(max_attempts):
                kind = request.attempt_kind if attempt_index == 0 else "TRANSIENT_RETRY"
                started_at = datetime.now(UTC)
                started_clock = perf_counter()
                try:
                    async with asyncio.timeout(self.settings.openai_timeout_s):
                        response = await client.responses.create(
                            model=self.settings.openai_model,
                            instructions=prompt.text,
                            input=input_text,
                            text={
                                "format": {
                                    "type": "json_schema",
                                    "name": "last_mile_intake_extraction_v1",
                                    "strict": True,
                                    "schema": canonical_schema(),
                                }
                            },
                            reasoning={"effort": self.settings.openai_reasoning_effort},
                            max_output_tokens=self.settings.openai_max_output_tokens,
                            store=False,
                            safety_identifier=f"synthetic-{_sha256(request.scenario_id)[:24]}",
                        )
                    finished_at = datetime.now(UTC)
                    latency = int((perf_counter() - started_clock) * 1_000)
                    raw = response.output_text or ""
                    usage = self._usage(response)
                    external_hash = _sha256(response.id) if getattr(response, "id", None) else None

                    if getattr(response, "status", None) == "incomplete":
                        attempts.append(
                            AttemptRecord(
                                attempt_no=len(attempts) + 1,
                                kind=kind,
                                started_at=started_at,
                                finished_at=finished_at,
                                status=ProviderStatus.INCOMPLETE,
                                latency_ms=latency,
                                external_request_id_hash=external_hash,
                                input_hash=input_hash,
                                output_hash=_sha256(raw) if raw else None,
                                usage=usage,
                                error_code="RESPONSE_INCOMPLETE",
                            )
                        )
                        return ProviderResult(
                            status=ProviderStatus.INCOMPLETE,
                            provider="openai",
                            model=self.settings.openai_model,
                            local=False,
                            attempts=attempts,
                            raw_json=raw or None,
                            reason_code="RESPONSE_INCOMPLETE",
                        )

                    if self._has_refusal(response):
                        attempts.append(
                            AttemptRecord(
                                attempt_no=len(attempts) + 1,
                                kind=kind,
                                started_at=started_at,
                                finished_at=finished_at,
                                status=ProviderStatus.REFUSAL,
                                latency_ms=latency,
                                external_request_id_hash=external_hash,
                                input_hash=input_hash,
                                output_hash=_sha256(raw) if raw else None,
                                usage=usage,
                                error_code="MODEL_REFUSAL",
                            )
                        )
                        return ProviderResult(
                            status=ProviderStatus.REFUSAL,
                            provider="openai",
                            model=self.settings.openai_model,
                            local=False,
                            attempts=attempts,
                            reason_code="MODEL_REFUSAL",
                        )

                    try:
                        payload = ExtractionPayload.model_validate_json(raw)
                    except (ValidationError, ValueError) as exc:
                        errors = self._validation_errors(exc)
                        attempts.append(
                            AttemptRecord(
                                attempt_no=len(attempts) + 1,
                                kind=kind,
                                started_at=started_at,
                                finished_at=finished_at,
                                status=ProviderStatus.INVALID_OUTPUT,
                                latency_ms=latency,
                                external_request_id_hash=external_hash,
                                input_hash=input_hash,
                                output_hash=_sha256(raw) if raw else None,
                                validation_errors=errors,
                                usage=usage,
                                error_code="SCHEMA_VALIDATION_FAILED",
                            )
                        )
                        return ProviderResult(
                            status=ProviderStatus.INVALID_OUTPUT,
                            provider="openai",
                            model=self.settings.openai_model,
                            local=False,
                            attempts=attempts,
                            raw_json=raw,
                            reason_code="SCHEMA_VALIDATION_FAILED",
                        )

                    attempts.append(
                        AttemptRecord(
                            attempt_no=len(attempts) + 1,
                            kind=kind,
                            started_at=started_at,
                            finished_at=finished_at,
                            status=ProviderStatus.SUCCESS,
                            latency_ms=latency,
                            external_request_id_hash=external_hash,
                            input_hash=input_hash,
                            output_hash=_sha256(raw),
                            usage=usage,
                        )
                    )
                    return ProviderResult(
                        status=ProviderStatus.SUCCESS,
                        provider="openai",
                        model=self.settings.openai_model,
                        local=False,
                        payload=payload,
                        attempts=attempts,
                    )
                except openai.RateLimitError as exc:
                    attempts.append(
                        self._failed_attempt(
                            request,
                            input_hash,
                            started_at,
                            started_clock,
                            len(attempts) + 1,
                            kind,
                            ProviderStatus.RATE_LIMITED,
                            exc,
                        )
                    )
                    return ProviderResult(
                        status=ProviderStatus.RATE_LIMITED,
                        provider="openai",
                        model=self.settings.openai_model,
                        local=False,
                        attempts=attempts,
                        reason_code="RATE_LIMITED",
                    )
                except (openai.APITimeoutError, TimeoutError) as exc:
                    attempts.append(
                        self._failed_attempt(
                            request,
                            input_hash,
                            started_at,
                            started_clock,
                            len(attempts) + 1,
                            kind,
                            ProviderStatus.TIMEOUT,
                            exc,
                        )
                    )
                    if attempt_index + 1 >= max_attempts:
                        return ProviderResult(
                            status=ProviderStatus.TIMEOUT,
                            provider="openai",
                            model=self.settings.openai_model,
                            local=False,
                            attempts=attempts,
                            reason_code="PROVIDER_TIMEOUT",
                        )
                except openai.APIConnectionError as exc:
                    attempts.append(
                        self._failed_attempt(
                            request,
                            input_hash,
                            started_at,
                            started_clock,
                            len(attempts) + 1,
                            kind,
                            ProviderStatus.PROVIDER_ERROR,
                            exc,
                        )
                    )
                    if attempt_index + 1 >= max_attempts:
                        return ProviderResult(
                            status=ProviderStatus.PROVIDER_ERROR,
                            provider="openai",
                            model=self.settings.openai_model,
                            local=False,
                            attempts=attempts,
                            reason_code="CONNECTION_ERROR",
                        )
                except openai.APIStatusError as exc:
                    attempts.append(
                        self._failed_attempt(
                            request,
                            input_hash,
                            started_at,
                            started_clock,
                            len(attempts) + 1,
                            kind,
                            ProviderStatus.PROVIDER_ERROR,
                            exc,
                        )
                    )
                    return ProviderResult(
                        status=ProviderStatus.PROVIDER_ERROR,
                        provider="openai",
                        model=self.settings.openai_model,
                        local=False,
                        attempts=attempts,
                        reason_code=f"HTTP_{exc.status_code}",
                    )
        finally:
            await client.close()

        return ProviderResult(
            status=ProviderStatus.PROVIDER_ERROR,
            provider="openai",
            model=self.settings.openai_model,
            local=False,
            attempts=attempts,
            reason_code="UNEXPECTED_PROVIDER_STATE",
        )

    @staticmethod
    def _render_input(request: ExtractionRequest) -> str:
        segments = "\n".join(
            f"[{segment.segment_id}] {segment.text}" for segment in request.segments
        )
        value = f"Scenario: {request.scenario_id}\nSynthetic transcript segments:\n{segments}"
        if request.attempt_kind == "SCHEMA_REPAIR":
            errors = "; ".join(request.validation_errors)[:1_000]
            prior = (request.prior_json or "")[:8_000]
            value += f"\nRepair only these validation errors: {errors}\nPrior JSON: {prior}"
        return value

    @staticmethod
    def _has_refusal(response: Any) -> bool:
        try:
            dumped = response.model_dump(mode="json")
        except AttributeError:
            return False
        return any(
            content.get("type") == "refusal"
            for item in dumped.get("output", [])
            for content in item.get("content", [])
            if isinstance(content, dict)
        )

    @staticmethod
    def _usage(response: Any) -> UsageRecord:
        usage = getattr(response, "usage", None)
        if usage is None:
            return UsageRecord()
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        input_details = getattr(usage, "input_tokens_details", None)
        cached = int(getattr(input_details, "cached_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        output_details = getattr(usage, "output_tokens_details", None)
        reasoning = int(getattr(output_details, "reasoning_tokens", 0) or 0)
        # Provider output tokens include reasoning tokens; separate them to avoid
        # double charging when applying the category ledger.
        visible_output = max(0, output_tokens - reasoning)
        return UsageRecord(
            uncached_input_tokens=max(0, input_tokens - cached),
            cached_read_input_tokens=cached,
            output_tokens=visible_output,
            reasoning_output_tokens=reasoning,
        )

    @staticmethod
    def _validation_errors(exc: BaseException) -> list[str]:
        if isinstance(exc, ValidationError):
            return [
                f"{'.'.join(str(part) for part in error['loc'])}: {error['type']}"
                for error in exc.errors(include_url=False)
            ][:20]
        return ["invalid_json"]

    @staticmethod
    def _failed_attempt(
        request: ExtractionRequest,
        input_hash: str,
        started_at: datetime,
        started_clock: float,
        attempt_no: int,
        kind: Literal["INITIAL", "TRANSIENT_RETRY", "SCHEMA_REPAIR"],
        status: ProviderStatus,
        exc: BaseException,
    ) -> AttemptRecord:
        return AttemptRecord(
            attempt_no=attempt_no,
            kind=kind,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            status=status,
            latency_ms=int((perf_counter() - started_clock) * 1_000),
            input_hash=input_hash,
            error_code=_safe_error_code(exc),
        )
