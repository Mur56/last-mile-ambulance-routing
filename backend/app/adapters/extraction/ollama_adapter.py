"""Local Ollama structured-output adapter using the shared schema."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from backend.app.operational_metrics import UNAUTHORIZED_REMOTE_EGRESS
from backend.app.settings import Settings

from .contracts import (
    AttemptRecord,
    ExtractionPayload,
    ExtractionRequest,
    ProviderReadiness,
    ProviderResult,
    ProviderStatus,
)
from .prompt import intake_extraction_prompt
from .schema_compiler import canonical_schema


class OllamaAdapter:
    provider: Literal["ollama"] = "ollama"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        parsed = urlparse(settings.ollama_url)
        allowed_hosts = {host.lower() for host in settings.ollama_allowed_hosts}
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("OLLAMA_URL must be an absolute HTTP(S) URL")
        if parsed.hostname.lower() not in allowed_hosts:
            UNAUTHORIZED_REMOTE_EGRESS.inc()
            raise ValueError("OLLAMA_URL host is outside OLLAMA_ALLOWED_HOSTS")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("OLLAMA_URL must not contain credentials, a query, or a fragment")
        self.base_url = settings.ollama_url.rstrip("/")

    async def readiness(self) -> ProviderReadiness:
        reason: str | None = None
        expected_digest = self._expected_digest()
        if expected_digest is None:
            reason = "OLLAMA_MODEL_DIGEST_UNVERIFIED"
        elif re.fullmatch(r"[0-9a-f]{64}", self.settings.ollama_model_license_sha256) is None:
            reason = "OLLAMA_MODEL_LICENSE_UNVERIFIED"
        else:
            try:
                async with httpx.AsyncClient(
                    timeout=1.5, follow_redirects=False, trust_env=False
                ) as client:
                    response = await client.get(f"{self.base_url}/api/tags")
                    response.raise_for_status()
                    models = response.json().get("models", [])
                    installed = next(
                        (
                            item
                            for item in models
                            if str(item.get("name")) == self.settings.ollama_model
                        ),
                        None,
                    )
                    if installed is None:
                        reason = "OLLAMA_MODEL_NOT_INSTALLED"
                    elif (
                        not str(installed.get("digest", ""))
                        .lower()
                        .removeprefix("sha256:")
                        .startswith(expected_digest)
                    ):
                        reason = "OLLAMA_MODEL_DIGEST_MISMATCH"
            except (httpx.HTTPError, TypeError, ValueError, KeyError):
                reason = "OLLAMA_UNREACHABLE"
        return ProviderReadiness(
            provider="ollama",
            ready=reason is None,
            selected=self.settings.intake_llm_provider == "ollama",
            local=True,
            model=self._model_reference(),
            reason_code=reason,
        )

    async def extract(self, request: ExtractionRequest) -> ProviderResult:
        readiness = await self.readiness()
        if not readiness.ready:
            return ProviderResult(
                status=ProviderStatus.PROVIDER_ERROR,
                provider="ollama",
                model=self._model_reference(),
                local=True,
                reason_code=readiness.reason_code,
            )
        started_at = datetime.now(UTC)
        clock = perf_counter()
        input_text = "\n".join(f"[{s.segment_id}] {s.text}" for s in request.segments)
        input_hash = hashlib.sha256(input_text.encode()).hexdigest()
        prompt = intake_extraction_prompt()
        body = {
            "model": self.settings.ollama_model,
            "stream": False,
            "format": canonical_schema(),
            "messages": [
                {"role": "system", "content": prompt.text},
                {"role": "user", "content": input_text},
            ],
            "options": {"temperature": 0, "seed": self.settings.simulation_seed},
        }
        try:
            async with httpx.AsyncClient(
                timeout=self.settings.ollama_timeout_s,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=body)
                response.raise_for_status()
            raw = str(response.json()["message"]["content"])
            try:
                payload = ExtractionPayload.model_validate_json(raw)
            except (ValidationError, ValueError) as exc:
                errors = (
                    [error["type"] for error in exc.errors(include_url=False)]
                    if isinstance(exc, ValidationError)
                    else ["invalid_json"]
                )
                attempt = AttemptRecord(
                    attempt_no=1,
                    kind=request.attempt_kind,
                    started_at=started_at,
                    finished_at=datetime.now(UTC),
                    status=ProviderStatus.INVALID_OUTPUT,
                    latency_ms=int((perf_counter() - clock) * 1_000),
                    input_hash=input_hash,
                    output_hash=hashlib.sha256(raw.encode()).hexdigest(),
                    validation_errors=errors,
                    error_code="SCHEMA_VALIDATION_FAILED",
                )
                return ProviderResult(
                    status=ProviderStatus.INVALID_OUTPUT,
                    provider="ollama",
                    model=self._model_reference(),
                    local=True,
                    attempts=[attempt],
                    raw_json=raw,
                    reason_code="SCHEMA_VALIDATION_FAILED",
                )
            attempt = AttemptRecord(
                attempt_no=1,
                kind=request.attempt_kind,
                started_at=started_at,
                finished_at=datetime.now(UTC),
                status=ProviderStatus.SUCCESS,
                latency_ms=int((perf_counter() - clock) * 1_000),
                input_hash=input_hash,
                output_hash=hashlib.sha256(raw.encode()).hexdigest(),
            )
            return ProviderResult(
                status=ProviderStatus.SUCCESS,
                provider="ollama",
                model=self._model_reference(),
                local=True,
                payload=payload,
                attempts=[attempt],
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            status, reason = ProviderStatus.TIMEOUT, type(exc).__name__.upper()
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            status, reason = ProviderStatus.PROVIDER_ERROR, type(exc).__name__.upper()
        attempt = AttemptRecord(
            attempt_no=1,
            kind=request.attempt_kind,
            started_at=started_at,
            finished_at=datetime.now(UTC),
            status=status,
            latency_ms=int((perf_counter() - clock) * 1_000),
            input_hash=input_hash,
            error_code=reason,
        )
        return ProviderResult(
            status=status,
            provider="ollama",
            model=self._model_reference(),
            local=True,
            attempts=[attempt],
            reason_code=reason,
        )

    def _expected_digest(self) -> str | None:
        value = self.settings.ollama_model_digest.lower().removeprefix("sha256:")
        return value if re.fullmatch(r"[0-9a-f]{12,64}", value) else None

    def _model_reference(self) -> str:
        digest = self._expected_digest()
        return (
            f"{self.settings.ollama_model}@sha256:{digest}"
            if digest
            else self.settings.ollama_model
        )
