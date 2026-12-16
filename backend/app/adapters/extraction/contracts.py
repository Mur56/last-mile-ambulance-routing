"""One conservative schema shared by OpenAI, Ollama, and the baseline."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProblemCategory(StrEnum):
    CARDIAC = "CARDIAC_LIKE_SYMPTOMS"
    STROKE = "STROKE_LIKE_SYMPTOMS"
    TRAUMA = "MAJOR_TRAUMA_SCENARIO"
    RESPIRATORY = "RESPIRATORY_DISTRESS_SCENARIO"
    OBSTETRIC = "OBSTETRIC_SCENARIO"
    PEDIATRIC = "PEDIATRIC_SCENARIO"
    BURN = "BURN_SCENARIO"
    GENERAL = "GENERAL_EMERGENCY"
    NON_EMERGENCY = "NON_EMERGENCY_OR_OUT_OF_SCOPE"
    UNKNOWN = "UNKNOWN_OR_AMBIGUOUS"


class Urgency(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    UNKNOWN = "UNKNOWN"


class FieldStatus(StrEnum):
    PROPOSED = "PROPOSED"
    UNKNOWN = "UNKNOWN"


class ProviderStatus(StrEnum):
    SUCCESS = "SUCCESS"
    REFUSAL = "REFUSAL"
    INCOMPLETE = "INCOMPLETE"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    BUDGET_BLOCKED = "BUDGET_BLOCKED"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    PROVIDER_ERROR = "PROVIDER_ERROR"


class LanguageProbability(StrictModel):
    code: Literal["en", "hi", "mr", "mixed", "unknown"]
    probability: float = Field(ge=0, le=1)


class CategoryField(StrictModel):
    value: ProblemCategory
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[int]
    status: FieldStatus


class UrgencyField(StrictModel):
    value: Urgency
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[int]
    status: FieldStatus


class AgeField(StrictModel):
    value: int | None = Field(ge=0, le=125)
    unit: Literal["years"]
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[int]


class GenderField(StrictModel):
    value: Literal["female", "male", "non_binary", "unknown"]
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[int]


class LocationField(StrictModel):
    value: str = Field(max_length=240)
    confidence: float = Field(ge=0, le=1)
    evidence_segment_ids: list[int]


class ExtractionPayload(StrictModel):
    schema_version: Literal[1]
    languages: list[LanguageProbability]
    reported_problem_category: CategoryField
    operational_urgency: UrgencyField
    age: AgeField
    reported_gender: GenderField
    special_operational_needs: list[
        Literal[
            "SIM_OXYGEN_SUPPORT",
            "SIM_MOBILITY_SUPPORT",
            "SIM_PEDIATRIC_SUPPORT",
            "SIM_BARIATRIC_SUPPORT",
        ]
    ]
    location_phrase: LocationField
    missing_required_fields: list[str]
    contradictions: list[str]
    clarification_questions: list[str]
    overall_confidence: float = Field(ge=0, le=1)


class TranscriptSegment(StrictModel):
    segment_id: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=1_000)


class ExtractionRequest(StrictModel):
    invocation_id: str
    scenario_id: str
    transcript: str = Field(min_length=1)
    segments: list[TranscriptSegment]
    data_class: Literal["FULLY_SYNTHETIC", "UNVERIFIED_OPERATOR_INPUT"] = (
        "UNVERIFIED_OPERATOR_INPUT"
    )
    remote_processing_acknowledged: bool = False
    attempt_kind: Literal["INITIAL", "SCHEMA_REPAIR"] = "INITIAL"
    prior_json: str | None = Field(default=None, exclude=True)
    validation_errors: list[str] = Field(default_factory=list)


class UsageRecord(StrictModel):
    uncached_input_tokens: int = Field(default=0, ge=0)
    cached_read_input_tokens: int = Field(default=0, ge=0)
    cache_write_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_output_tokens: int = Field(default=0, ge=0)


class AttemptRecord(StrictModel):
    attempt_no: int = Field(ge=1)
    kind: Literal["INITIAL", "TRANSIENT_RETRY", "SCHEMA_REPAIR"]
    started_at: datetime
    finished_at: datetime
    status: ProviderStatus
    latency_ms: int = Field(ge=0)
    external_request_id_hash: str | None = None
    input_hash: str
    output_hash: str | None = None
    validation_errors: list[str] = Field(default_factory=list)
    usage: UsageRecord = Field(default_factory=UsageRecord)
    error_code: str | None = None


class ProviderResult(StrictModel):
    status: ProviderStatus
    provider: Literal["openai", "ollama", "baseline"]
    model: str
    local: bool
    payload: ExtractionPayload | None = None
    attempts: list[AttemptRecord] = Field(default_factory=list)
    raw_json: str | None = Field(default=None, exclude=True)
    reason_code: str | None = None


class RoutedExtraction(StrictModel):
    selected_provider: Literal["openai", "ollama"]
    provider_status: ProviderStatus
    provider_model: str
    payload: ExtractionPayload
    fallback_used: bool
    fallback_reason: str | None
    attempts: list[AttemptRecord]


class ProviderReadiness(StrictModel):
    provider: Literal["openai", "ollama"]
    ready: bool
    selected: bool
    local: bool
    model: str
    reason_code: str | None = None


class ExtractionAdapter(Protocol):
    provider: Literal["openai", "ollama"]

    async def readiness(self) -> ProviderReadiness: ...

    async def extract(self, request: ExtractionRequest) -> ProviderResult: ...
