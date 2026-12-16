"""Safety and routing contracts for structured intake extraction."""

from __future__ import annotations

import unittest
from pathlib import Path
from typing import Any

_STACK_AVAILABLE = False
_STACK_IMPORT_ERROR: ModuleNotFoundError | None = None

try:
    from backend.app.adapters.extraction.contracts import (
        ExtractionRequest,
        ProviderResult,
        ProviderStatus,
        TranscriptSegment,
    )
    from backend.app.adapters.extraction.openai_responses_adapter import (
        OpenAIResponsesAdapter,
    )
    from backend.app.adapters.extraction.policy import validate_remote_request
    from backend.app.adapters.extraction.router import ExtractionRouter
    from backend.app.settings import Settings

    _STACK_AVAILABLE = True
except ModuleNotFoundError as exc:
    if (exc.name or "").split(".")[0] not in {
        "httpx",
        "openai",
        "pydantic_settings",
    }:
        raise
    _STACK_IMPORT_ERROR = exc

_OpenAIAdapterBase = OpenAIResponsesAdapter if _STACK_AVAILABLE else object


def _settings(**overrides: Any) -> Any:
    values: dict[str, Any] = {
        "_env_file": None,
        "app_env": "test",
        "intake_llm_provider": "openai",
        "intake_llm_allowed_providers": ["openai", "ollama"],
        "remote_llm_allowed": True,
        "openai_rate_card_path": Path("config/openai-rate-cards/gpt-5.6-luna-2026-08-01.json"),
    }
    values.update(overrides)
    return Settings(**values)


def _request(
    transcript: str = "A woman reports chest pain at Fictional South Library.",
) -> Any:
    return ExtractionRequest(
        invocation_id="contract-invocation-001",
        scenario_id="sim-int-002",
        transcript=transcript,
        segments=[TranscriptSegment(segment_id=0, text=transcript)],
        data_class="FULLY_SYNTHETIC",
        remote_processing_acknowledged=True,
    )


class _PolicyProbeOpenAIAdapter(_OpenAIAdapterBase):  # type: ignore[misc, valid-type]
    """Fails if policy-blocked input reaches any readiness/egress preparation."""

    async def readiness(self) -> Any:
        raise AssertionError("Policy validation must run before provider readiness or egress")


class _ResultAdapter:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls = 0

    async def extract(self, request: Any) -> Any:
        self.calls += 1
        return self.result


class _ForbiddenAdapter:
    def __init__(self) -> None:
        self.calls = 0

    async def extract(self, request: Any) -> Any:
        self.calls += 1
        raise AssertionError("The router crossed to a provider that was not selected")


@unittest.skipUnless(
    _STACK_AVAILABLE,
    f"extraction contract dependencies are not installed: {_STACK_IMPORT_ERROR}",
)
class ExtractionSafetyContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_participant_or_real_data_is_blocked_before_provider_readiness(self) -> None:
        request_data = _request().model_dump()
        request_data["data_class"] = "PARTICIPANT_OR_REAL_DATA"
        participant_request = ExtractionRequest.model_construct(**request_data)

        decision = validate_remote_request(participant_request, _settings())
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "PARTICIPANT_OR_REAL_DATA_FORBIDDEN")

        result = await _PolicyProbeOpenAIAdapter(_settings()).extract(participant_request)
        self.assertEqual(result.status, ProviderStatus.POLICY_BLOCKED)
        self.assertEqual(result.reason_code, "PARTICIPANT_OR_REAL_DATA_FORBIDDEN")

    async def test_direct_identifier_and_coordinates_are_fail_closed(self) -> None:
        cases = (
            ("Call 9876543210 about synthetic chest pain.", "DIRECT_IDENTIFIER_DETECTED"),
            ("Synthetic incident at 19.0760, 72.8777.", "COORDINATES_FORBIDDEN"),
        )
        adapter = _PolicyProbeOpenAIAdapter(_settings())
        for transcript, expected_reason in cases:
            with self.subTest(expected_reason=expected_reason):
                result = await adapter.extract(_request(transcript))
                self.assertEqual(result.status, ProviderStatus.POLICY_BLOCKED)
                self.assertEqual(result.reason_code, expected_reason)

    async def test_client_controlled_simulation_prefix_cannot_authorize_remote_egress(self) -> None:
        transcript = "An unreviewed operator string near a fictional place."
        request = ExtractionRequest(
            invocation_id="manifest-boundary-001",
            scenario_id="sim-client-controlled",
            transcript=transcript,
            segments=[TranscriptSegment(segment_id=0, text=transcript)],
            data_class="FULLY_SYNTHETIC",
            remote_processing_acknowledged=True,
        )

        decision = validate_remote_request(request, _settings())
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, "SYNTHETIC_MANIFEST_MATCH_REQUIRED")
        result = await _PolicyProbeOpenAIAdapter(_settings()).extract(request)
        self.assertEqual(result.status, ProviderStatus.POLICY_BLOCKED)
        self.assertEqual(result.reason_code, "SYNTHETIC_MANIFEST_MATCH_REQUIRED")

    async def test_provider_failure_falls_back_only_to_deterministic_baseline(self) -> None:
        router = ExtractionRouter(_settings())
        selected = _ResultAdapter(
            ProviderResult(
                status=ProviderStatus.TIMEOUT,
                provider="openai",
                model="test-openai",
                local=False,
                reason_code="TEST_TIMEOUT",
            )
        )
        alternate = _ForbiddenAdapter()
        router.adapters = {"openai": selected, "ollama": alternate}

        routed = await router.extract(
            invocation_id="contract-router-001",
            scenario_id="sim-contract-router-001",
            transcript="A synthetic patient collapsed near the fictional central market.",
            data_class="UNVERIFIED_OPERATOR_INPUT",
            provider="openai",
            remote_processing_acknowledged=True,
        )

        self.assertEqual(selected.calls, 1)
        self.assertEqual(alternate.calls, 0)
        self.assertEqual(routed.selected_provider, "openai")
        self.assertEqual(routed.provider_status, ProviderStatus.TIMEOUT)
        self.assertTrue(routed.fallback_used)
        self.assertEqual(routed.fallback_reason, "TEST_TIMEOUT")
        self.assertEqual(routed.payload.schema_version, 1)
