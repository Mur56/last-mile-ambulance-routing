"""Typed HTTP command bodies."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateIncident(ApiModel):
    source_mode: Literal["text", "audio"] = "text"
    scenario_id: str | None = Field(default=None, max_length=120)
    client_timezone: str = Field(default="Asia/Kolkata", max_length=64)


class CreateEventStreamTicket(ApiModel):
    incident_id: str = Field(min_length=1, max_length=120)
    after_sequence: int = Field(default=0, ge=0)


class EventStreamTicketResponse(ApiModel):
    websocket_subprotocol: str = Field(
        pattern=r"^last-mile\.events\.v1\.ticket\.[A-Za-z0-9_-]{32,128}$"
    )
    incident_id: str = Field(min_length=1, max_length=120)
    after_sequence: int = Field(ge=0)
    expires_at: datetime


class CreateSyntheticAudioSession(ApiModel):
    expected_incident_version: int = Field(ge=1)
    source_mode: Literal["SYNTHETIC_OPERATIONAL"]
    asset_key: str = Field(min_length=1, max_length=120)
    asset_version: int = Field(default=1, ge=1)
    chunk_plan_version: int = Field(default=1, ge=1)


class FinalizeSyntheticAudioSession(ApiModel):
    expected_session_version: int = Field(ge=1)
    expected_incident_version: int = Field(ge=1)


class AbortSyntheticAudioSession(ApiModel):
    expected_session_version: int = Field(ge=1)
    reason_code: str = Field(default="DISPATCHER_ABORT", min_length=3, max_length=100)


class TextInput(ApiModel):
    text: str = Field(min_length=5, max_length=4_000)
    expected_incident_version: int = Field(ge=1)


class AnalyzeIntake(ApiModel):
    expected_incident_version: int = Field(ge=1)
    expected_intake_revision: int = Field(ge=1)
    provider: Literal["openai", "ollama"] | None = None
    remote_processing_acknowledged: bool = False


class IntakePatch(ApiModel):
    expected_incident_version: int = Field(ge=1)
    fields: dict[str, Any]


class ConfirmIntake(ApiModel):
    expected_incident_version: int = Field(ge=1)
    category: str
    urgency: Literal["P1", "P2", "P3", "UNKNOWN"]
    location_candidate_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_label: str | None = None
    reason_code: str = "DISPATCHER_EVIDENCE_CONFIRMED"

    @model_validator(mode="after")
    def location_choice(self) -> ConfirmIntake:
        manual = (
            self.latitude is not None
            or self.longitude is not None
            or self.location_label is not None
        )
        if self.location_candidate_id is None and not manual:
            raise ValueError("A fictional location candidate or a complete manual pin is required")
        if manual and (
            self.latitude is None or self.longitude is None or self.location_label is None
        ):
            raise ValueError("Manual pin requires latitude, longitude, and location_label")
        return self


class Clarification(ApiModel):
    expected_incident_version: int = Field(ge=1)
    question: str = Field(min_length=3, max_length=300)


class CreateAllocationPlan(ApiModel):
    expected_incident_version: int = Field(ge=1)


class DispatchDecision(ApiModel):
    allocation_plan_id: str
    candidate_id: str
    plan_version: int = Field(ge=1)
    ambulance_version: int = Field(ge=1)
    hospital_snapshot_version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    reason_code: str = Field(min_length=3, max_length=100)


class ManualAssignment(ApiModel):
    expected_incident_version: int = Field(ge=1)
    ambulance_id: str = Field(min_length=1, max_length=64)
    ambulance_version: int = Field(ge=1)
    hospital_id: str = Field(min_length=1, max_length=64)
    hospital_version: int = Field(ge=1)
    reason_code: str = Field(min_length=3, max_length=100)


class CreateDestinationOffer(ApiModel):
    expected_incident_version: int = Field(ge=1)
    assignment_id: str = Field(min_length=1, max_length=64)
    assignment_version: int = Field(ge=1)
    hospital_id: str = Field(min_length=1, max_length=64)
    hospital_version: int = Field(ge=1)
    reason_code: str = Field(min_length=3, max_length=100)


class DestinationDecision(ApiModel):
    expected_incident_version: int = Field(ge=1)
    assignment_id: str = Field(min_length=1, max_length=64)
    assignment_version: int = Field(ge=1)
    replacement_reservation_id: str = Field(min_length=1, max_length=64)
    reservation_version: int = Field(ge=1)
    decision: Literal["approve", "decline"]
    reason_code: str = Field(min_length=3, max_length=100)


class VersionedAction(ApiModel):
    expected_version: int = Field(ge=1)
    reason_code: str | None = Field(default=None, max_length=100)


class HospitalChecklistPatch(ApiModel):
    expected_version: int = Field(ge=1)
    acknowledged: bool
    reason_code: str = Field(min_length=3, max_length=100)


class IncidentAction(ApiModel):
    expected_incident_version: int = Field(ge=1)
    reason_code: str = Field(min_length=3, max_length=100)


class ResolveManualIntervention(ApiModel):
    expected_incident_version: int = Field(ge=1)
    resume_status: Literal["DISPATCHED", "AT_SCENE", "TRANSPORTING", "AWAITING_DISPATCH"]
    reason_code: str = Field(min_length=3, max_length=100)


class Telemetry(ApiModel):
    latitude: float
    longitude: float
    speed_kmh: float = Field(ge=0, le=160)


class RouteReplan(ApiModel):
    reason_code: Literal[
        "TELEMETRY_DEVIATION", "ROAD_CLOSURE_SIMULATION", "ETA_DRIFT", "MANUAL_REQUEST"
    ]


class PriorityStop(ApiModel):
    reason_code: str = Field(default="OPERATOR_KILL_SWITCH", min_length=3, max_length=100)


class ExperimentRunCreate(ApiModel):
    experiment_type: Literal[
        "intake", "allocation", "routing_priority", "orchestration_faults", "usability"
    ]
    seed: int = 20260801
    repetitions: int = Field(default=100, ge=1, le=10_000)
    manifest: dict[str, Any] = Field(default_factory=dict)


class ResearchExport(ApiModel):
    run_ids: list[str] = Field(min_length=1, max_length=100)


class CreateAgentProposal(ApiModel):
    """Bounded parameters for one of the five proposal-only agents."""

    expected_incident_version: int = Field(ge=1)
    owner: Literal["INTAKE", "ALLOCATION", "HOSPITAL", "MOBILITY", "TRAFFIC"]
    hospital_response: Literal["NONE", "HOLD", "ACCEPT", "REJECT", "WITHDRAW", "RENEW"] = "NONE"
    response_reason_code: str | None = Field(default=None, min_length=3, max_length=100)
    proposed_hold_expiry: datetime | None = None
    mobility_leg: Literal["TO_SCENE", "TO_HOSPITAL"] | None = None
    request_replan: bool = False
    priority_request_id: str | None = Field(default=None, min_length=1, max_length=80)

    @model_validator(mode="after")
    def parameters_match_owner(self) -> CreateAgentProposal:
        if self.proposed_hold_expiry is not None and self.proposed_hold_expiry.tzinfo is None:
            raise ValueError("proposed_hold_expiry must include a timezone offset")
        if self.owner != "HOSPITAL" and (
            self.hospital_response != "NONE"
            or self.response_reason_code is not None
            or self.proposed_hold_expiry is not None
        ):
            raise ValueError("hospital response fields are valid only for owner HOSPITAL")
        if self.owner != "MOBILITY" and (self.mobility_leg is not None or self.request_replan):
            raise ValueError("mobility fields are valid only for owner MOBILITY")
        if self.owner != "TRAFFIC" and self.priority_request_id is not None:
            raise ValueError("priority_request_id is valid only for owner TRAFFIC")
        return self


class DecideAgentGate(ApiModel):
    expected_incident_version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    reason_code: str = Field(min_length=3, max_length=100)
    acting_role: (
        Literal["DISPATCHER", "HOSPITAL_COORDINATOR", "CREW", "EXPERIMENT_SUPERVISOR"] | None
    ) = None


class CommitWorkflowCommand(ApiModel):
    """Explicit second step after safety evaluation and any required human gate."""

    expected_incident_version: int = Field(ge=1)
    reason_code: str = Field(min_length=3, max_length=100)
