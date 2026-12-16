"""Fail-closed policy checks performed before any remote egress."""

from __future__ import annotations

import re
from dataclasses import dataclass

from backend.app.settings import Settings
from backend.app.synthetic_inputs import is_manifest_approved

from .contracts import ExtractionRequest

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\d)(?:\+?91[-\s]?)?[6-9]\d{9}(?!\d)")
_COORDINATES = re.compile(r"(?<!\d)(?:1[89]|[12]?\d)\.\d{4,}\s*[,/]\s*7[2-3]\.\d{4,}")


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    reason_code: str | None = None


def validate_remote_request(request: ExtractionRequest, settings: Settings) -> PolicyDecision:
    if not settings.remote_llm_allowed:
        return PolicyDecision(False, "REMOTE_LLM_DISABLED")
    if settings.remote_data_policy_version != "fully-synthetic-only-v1":
        return PolicyDecision(False, "UNAPPROVED_REMOTE_DATA_POLICY")
    if request.data_class != "FULLY_SYNTHETIC":
        return PolicyDecision(False, "PARTICIPANT_OR_REAL_DATA_FORBIDDEN")
    if not request.remote_processing_acknowledged:
        return PolicyDecision(False, "REMOTE_PROCESSING_ACK_REQUIRED")
    if len(request.transcript) > settings.openai_max_input_chars:
        return PolicyDecision(False, "INPUT_CHARACTER_LIMIT_EXCEEDED")
    estimated_material = request.transcript
    if request.attempt_kind == "SCHEMA_REPAIR":
        estimated_material += request.prior_json or ""
        estimated_material += " ".join(request.validation_errors)
    estimated_tokens = (len(estimated_material) + 3) // 4
    if estimated_tokens > settings.openai_max_estimated_input_tokens:
        return PolicyDecision(False, "ESTIMATED_INPUT_TOKEN_LIMIT_EXCEEDED")
    if _EMAIL.search(request.transcript) or _PHONE.search(request.transcript):
        return PolicyDecision(False, "DIRECT_IDENTIFIER_DETECTED")
    if _COORDINATES.search(request.transcript):
        return PolicyDecision(False, "COORDINATES_FORBIDDEN")
    if not is_manifest_approved(request.scenario_id, request.transcript):
        return PolicyDecision(False, "SYNTHETIC_MANIFEST_MATCH_REQUIRED")
    return PolicyDecision(True)
