from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx

from backend.app.adapters.extraction.baseline import extract_with_baseline
from backend.app.adapters.extraction.contracts import (
    AttemptRecord,
    ExtractionRequest,
    ProviderReadiness,
    ProviderResult,
    ProviderStatus,
)
from backend.app.adapters.extraction.ollama_adapter import OllamaAdapter
from backend.app.adapters.extraction.openai_responses_adapter import OpenAIResponsesAdapter
from backend.app.adapters.extraction.prompt import intake_extraction_prompt
from backend.app.adapters.extraction.router import ExtractionRouter, segment_transcript
from backend.app.settings import Settings


def _request(*, repair: bool = False) -> ExtractionRequest:
    transcript = "A woman reports chest pain at Fictional South Library."
    return ExtractionRequest(
        invocation_id="invocation-test",
        scenario_id="sim-int-002",
        transcript=transcript,
        segments=segment_transcript(transcript),
        data_class="FULLY_SYNTHETIC",
        remote_processing_acknowledged=True,
        attempt_kind="SCHEMA_REPAIR" if repair else "INITIAL",
        prior_json="{}" if repair else None,
        validation_errors=["schema mismatch"] if repair else [],
    )


def _payload_json() -> str:
    request = _request()
    return extract_with_baseline(request.transcript, request.segments).model_dump_json()


def _synthetic_key_file(directory: str) -> Path:
    path = Path(directory, "key")
    path.write_text("sk-synthetic-not-real", encoding="utf-8")
    return path


class _HttpResponse:
    def __init__(self, value: dict[str, Any]) -> None:
        self.value = value

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self.value


class _HttpClient:
    def __init__(
        self,
        *,
        get_value: dict[str, Any] | None = None,
        post_value: dict[str, Any] | None = None,
        error: BaseException | None = None,
        post_error: BaseException | None = None,
    ) -> None:
        self.get_value = get_value or {}
        self.post_value = post_value or {}
        self.error = error
        self.post_error = post_error

    async def __aenter__(self) -> _HttpClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def get(self, _url: str) -> _HttpResponse:
        if self.error:
            raise self.error
        return _HttpResponse(self.get_value)

    async def post(self, _url: str, *, json: dict[str, Any]) -> _HttpResponse:
        self.last_body = json
        if self.post_error:
            raise self.post_error
        if self.error:
            raise self.error
        return _HttpResponse(self.post_value)


class _OpenAIResponse:
    def __init__(
        self,
        output_text: str,
        *,
        status: str = "completed",
        refusal: bool = False,
        usage: object | None = None,
    ) -> None:
        self.output_text = output_text
        self.status = status
        self.id = "resp_synthetic_test"
        self.usage = usage
        self._refusal = refusal

    def model_dump(self, *, mode: str) -> dict[str, Any]:
        assert mode == "json"
        content = [{"type": "refusal"}] if self._refusal else [{"type": "output_text"}]
        return {"output": [{"content": content}]}


class _Responses:
    def __init__(self, outcomes: list[object]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class _OpenAIClient:
    def __init__(self, outcomes: list[object]) -> None:
        self.responses = _Responses(outcomes)
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class ExtractionAdapterTests(unittest.IsolatedAsyncioTestCase):
    def _ollama_settings(self) -> Settings:
        return Settings(
            _env_file=None,
            app_env="test",
            intake_llm_provider="ollama",
            intake_llm_allowed_providers=["ollama"],
            remote_llm_allowed=False,
            ollama_model="test-model:latest",
            ollama_model_digest="a" * 64,
            ollama_model_license_sha256="b" * 64,
        )

    async def test_ollama_readiness_is_explicit_about_model_and_connectivity(self) -> None:
        adapter = OllamaAdapter(self._ollama_settings())

        installed = _HttpClient(
            get_value={"models": [{"name": "test-model:latest", "digest": "a" * 64}]}
        )
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=installed,
        ):
            ready = await adapter.readiness()
        self.assertTrue(ready.ready)
        self.assertIsNone(ready.reason_code)

        missing = _HttpClient(get_value={"models": [{"name": "other-model"}]})
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=missing,
        ):
            not_installed = await adapter.readiness()
        self.assertEqual(not_installed.reason_code, "OLLAMA_MODEL_NOT_INSTALLED")

        offline = _HttpClient(error=httpx.ConnectError("synthetic offline"))
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=offline,
        ):
            unavailable = await adapter.readiness()
        self.assertEqual(unavailable.reason_code, "OLLAMA_UNREACHABLE")

        digest_mismatch = _HttpClient(
            get_value={"models": [{"name": "test-model:latest", "digest": "c" * 64}]}
        )
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=digest_mismatch,
        ):
            mismatch = await adapter.readiness()
        self.assertEqual(mismatch.reason_code, "OLLAMA_MODEL_DIGEST_MISMATCH")

    async def test_ollama_extract_validates_schema_and_normalizes_failures(self) -> None:
        adapter = OllamaAdapter(self._ollama_settings())
        installed = {"models": [{"name": "test-model:latest", "digest": "a" * 64}]}
        valid = _HttpClient(
            get_value=installed,
            post_value={"message": {"content": _payload_json()}},
        )
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=valid,
        ):
            success = await adapter.extract(_request())
        self.assertEqual(success.status, ProviderStatus.SUCCESS)
        self.assertIsNotNone(success.payload)
        self.assertEqual(valid.last_body["options"]["temperature"], 0)
        prompt = intake_extraction_prompt()
        self.assertEqual(valid.last_body["messages"][0]["content"], prompt.text)
        self.assertEqual(
            prompt.sha256,
            "5ec974916d2535ab11f06bcd9f00bbf35688706ef7b4b124d2983b4276564d18",
        )

        invalid = _HttpClient(get_value=installed, post_value={"message": {"content": "not-json"}})
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=invalid,
        ):
            rejected = await adapter.extract(_request())
        self.assertEqual(rejected.status, ProviderStatus.INVALID_OUTPUT)
        self.assertEqual(rejected.reason_code, "SCHEMA_VALIDATION_FAILED")
        self.assertEqual(rejected.attempts[0].validation_errors, ["json_invalid"])

        timeout = _HttpClient(
            get_value=installed,
            post_error=TimeoutError("synthetic timeout"),
        )
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=timeout,
        ):
            timed_out = await adapter.extract(_request())
        self.assertEqual(timed_out.status, ProviderStatus.TIMEOUT)

        malformed = _HttpClient(get_value=installed, post_value={"unexpected": True})
        with patch(
            "backend.app.adapters.extraction.ollama_adapter.httpx.AsyncClient",
            return_value=malformed,
        ):
            provider_error = await adapter.extract(_request())
        self.assertEqual(provider_error.status, ProviderStatus.PROVIDER_ERROR)

    async def test_openai_policy_readiness_and_budget_fences_precede_client_creation(self) -> None:
        blocked_settings = self._ollama_settings()
        blocked = await OpenAIResponsesAdapter(blocked_settings).extract(_request())
        self.assertEqual(blocked.status, ProviderStatus.POLICY_BLOCKED)
        self.assertEqual(blocked.reason_code, "REMOTE_LLM_DISABLED")

        missing = OpenAIResponsesAdapter(
            Settings(
                _env_file=None,
                app_env="test",
                intake_llm_provider="openai",
                intake_llm_allowed_providers=["openai"],
                remote_llm_allowed=True,
                openai_api_key_file=Path("does-not-exist-test-key"),
            )
        )
        readiness = await missing.readiness()
        self.assertFalse(readiness.ready)
        self.assertEqual(readiness.reason_code, "OPENAI_KEY_FILE_MISSING")
        no_key = await missing.extract(_request())
        self.assertEqual(no_key.status, ProviderStatus.PROVIDER_ERROR)

        with tempfile.TemporaryDirectory() as directory:
            key_path = _synthetic_key_file(directory)
            daily = OpenAIResponsesAdapter(
                Settings(
                    _env_file=None,
                    app_env="test",
                    intake_llm_provider="openai",
                    intake_llm_allowed_providers=["openai"],
                    remote_llm_allowed=True,
                    openai_api_key_file=key_path,
                    openai_daily_budget_microusd=1,
                )
            )
            daily_result = await daily.extract(_request())
            self.assertEqual(daily_result.reason_code, "MAX_REQUEST_EXCEEDS_DAILY_BUDGET")

            project = OpenAIResponsesAdapter(
                Settings(
                    _env_file=None,
                    app_env="test",
                    intake_llm_provider="openai",
                    intake_llm_allowed_providers=["openai"],
                    remote_llm_allowed=True,
                    openai_api_key_file=key_path,
                    openai_daily_budget_microusd=10_000_000,
                    openai_project_budget_microusd=1,
                )
            )
            project_result = await project.extract(_request())
            self.assertEqual(project_result.reason_code, "MAX_REQUEST_EXCEEDS_PROJECT_BUDGET")

    async def test_openai_success_incomplete_refusal_invalid_and_retry_are_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            key_path = _synthetic_key_file(directory)
            settings = Settings(
                _env_file=None,
                app_env="test",
                intake_llm_provider="openai",
                intake_llm_allowed_providers=["openai"],
                remote_llm_allowed=True,
                openai_api_key_file=key_path,
                openai_base_url="https://us.api.openai.com/v1",
                openai_daily_budget_microusd=10_000_000,
                openai_project_budget_microusd=10_000_000,
            )
            usage = SimpleNamespace(
                input_tokens=12,
                input_tokens_details=SimpleNamespace(cached_tokens=3),
                output_tokens=10,
                output_tokens_details=SimpleNamespace(reasoning_tokens=4),
            )
            cases = (
                (_OpenAIResponse(_payload_json(), usage=usage), ProviderStatus.SUCCESS),
                (_OpenAIResponse("", status="incomplete"), ProviderStatus.INCOMPLETE),
                (_OpenAIResponse("", refusal=True), ProviderStatus.REFUSAL),
                (_OpenAIResponse("not-json"), ProviderStatus.INVALID_OUTPUT),
            )
            for response, expected in cases:
                with self.subTest(expected=expected):
                    client = _OpenAIClient([response])
                    with patch(
                        "backend.app.adapters.extraction.openai_responses_adapter.AsyncOpenAI",
                        return_value=client,
                    ) as client_factory:
                        result = await OpenAIResponsesAdapter(settings).extract(_request())
                    self.assertEqual(result.status, expected)
                    self.assertTrue(client.closed)
                    self.assertEqual(
                        client_factory.call_args.kwargs["base_url"],
                        "https://us.api.openai.com/v1",
                    )
                    sent = client.responses.calls[0]
                    self.assertFalse(sent["store"])
                    self.assertEqual(sent["instructions"], intake_extraction_prompt().text)
                    self.assertTrue(sent["text"]["format"]["strict"])
                    self.assertNotIn("tools", sent)
                    if expected is ProviderStatus.SUCCESS:
                        self.assertEqual(result.attempts[0].usage.uncached_input_tokens, 9)
                        self.assertEqual(result.attempts[0].usage.output_tokens, 6)
                        self.assertEqual(result.attempts[0].usage.reasoning_output_tokens, 4)

            retry_settings = settings.model_copy(update={"openai_app_max_retries": 1})
            retry_client = _OpenAIClient(
                [TimeoutError("synthetic timeout"), TimeoutError("synthetic timeout")]
            )
            with patch(
                "backend.app.adapters.extraction.openai_responses_adapter.AsyncOpenAI",
                return_value=retry_client,
            ):
                timeout_result = await OpenAIResponsesAdapter(retry_settings).extract(_request())
            self.assertEqual(timeout_result.status, ProviderStatus.TIMEOUT)
            self.assertEqual(len(timeout_result.attempts), 2)
            self.assertEqual(timeout_result.attempts[1].kind, "TRANSIENT_RETRY")
            self.assertTrue(retry_client.closed)

            repair_text = OpenAIResponsesAdapter._render_input(_request(repair=True))
            self.assertIn("Repair only these validation errors", repair_text)
            self.assertFalse(OpenAIResponsesAdapter._has_refusal(object()))
            empty_usage = OpenAIResponsesAdapter._usage(object())
            self.assertEqual(
                empty_usage.model_dump(),
                {
                    "uncached_input_tokens": 0,
                    "cached_read_input_tokens": 0,
                    "cache_write_input_tokens": 0,
                    "output_tokens": 0,
                    "reasoning_output_tokens": 0,
                },
            )

    async def test_router_repairs_once_then_falls_back_without_provider_switching(self) -> None:
        settings = self._ollama_settings()
        router = ExtractionRouter(settings)
        now = datetime.now(UTC)
        failed_attempt = AttemptRecord(
            attempt_no=1,
            kind="INITIAL",
            started_at=now,
            finished_at=now,
            status=ProviderStatus.INVALID_OUTPUT,
            latency_ms=0,
            input_hash="input",
            validation_errors=["invalid_json"],
        )
        repaired_attempt = failed_attempt.model_copy(
            update={"kind": "SCHEMA_REPAIR", "status": ProviderStatus.SUCCESS}
        )

        class Adapter:
            def __init__(self, results: list[ProviderResult]) -> None:
                self.results = list(results)
                self.requests: list[ExtractionRequest] = []
                self.readiness_calls = 0

            async def readiness(self) -> ProviderReadiness:
                self.readiness_calls += 1
                return ProviderReadiness(
                    provider="ollama",
                    ready=True,
                    selected=True,
                    local=True,
                    model="test-model",
                )

            async def extract(self, request: ExtractionRequest) -> ProviderResult:
                self.requests.append(request)
                return self.results.pop(0)

        invalid = ProviderResult(
            status=ProviderStatus.INVALID_OUTPUT,
            provider="ollama",
            model="test-model",
            local=True,
            attempts=[failed_attempt],
            raw_json="{}",
            reason_code="SCHEMA_VALIDATION_FAILED",
        )
        success = ProviderResult(
            status=ProviderStatus.SUCCESS,
            provider="ollama",
            model="test-model",
            local=True,
            payload=extract_with_baseline(_request().transcript, _request().segments),
            attempts=[repaired_attempt],
        )
        adapter = Adapter([invalid, success])
        router.adapters["ollama"] = adapter  # type: ignore[assignment]
        repaired = await router.extract(
            invocation_id="invocation-router",
            scenario_id="sim-router",
            transcript=_request().transcript,
            data_class="UNVERIFIED_OPERATOR_INPUT",
            provider=None,
            remote_processing_acknowledged=False,
        )
        self.assertFalse(repaired.fallback_used)
        self.assertEqual([item.attempt_no for item in repaired.attempts], [1, 2])
        self.assertEqual(adapter.requests[1].attempt_kind, "SCHEMA_REPAIR")

        failing = Adapter(
            [
                ProviderResult(
                    status=ProviderStatus.PROVIDER_ERROR,
                    provider="ollama",
                    model="test-model",
                    local=True,
                    reason_code="SYNTHETIC_FAILURE",
                )
            ]
        )
        router.adapters["ollama"] = failing  # type: ignore[assignment]
        fallback = await router.extract(
            invocation_id="invocation-router-failure",
            scenario_id="sim-router",
            transcript=_request().transcript,
            data_class="UNVERIFIED_OPERATOR_INPUT",
            provider="ollama",
            remote_processing_acknowledged=False,
        )
        self.assertTrue(fallback.fallback_used)
        self.assertEqual(fallback.fallback_reason, "SYNTHETIC_FAILURE")

        statuses = await router.readiness()
        self.assertEqual(statuses[0].reason_code, "PROVIDER_NOT_ALLOWED")
        self.assertEqual(statuses[1].reason_code, None)
        self.assertEqual(failing.readiness_calls, 1)


if __name__ == "__main__":
    unittest.main()
