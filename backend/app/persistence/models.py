"""Compact operational schema used by the executable reference implementation.

The master specification remains the normative production schema. These tables
cover the end-to-end demo and research experiments while retaining immutable
events, human decisions, model-attempt provenance, and optimistic versions.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class TimestampVersionMixin:
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class IncidentRecord(TimestampVersionMixin, Base):
    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    public_reference: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(48), index=True)
    source_mode: Mapped[str] = mapped_column(String(24))
    scenario_id: Mapped[str] = mapped_column(String(120), index=True)
    client_timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    intake_revision: Mapped[int] = mapped_column(Integer, default=0)
    text_input: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    confirmed_intake: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    scene_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    scene_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    active_assignment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    active_reservation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_event_sequence: Mapped[int] = mapped_column(Integer, default=0)
    cancelled_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)


class AmbulanceRecord(TimestampVersionMixin, Base):
    __tablename__ = "ambulances"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    vehicle_type: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32), index=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    capabilities: Mapped[list[str]] = mapped_column(JSON)
    home_zone: Mapped[str] = mapped_column(String(64))
    telemetry_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    current_assignment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class HospitalRecord(TimestampVersionMixin, Base):
    __tablename__ = "hospitals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), index=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    capabilities: Mapped[list[str]] = mapped_column(JSON)
    total_units: Mapped[int] = mapped_column(Integer, default=2)
    unavailable_units: Mapped[int] = mapped_column(Integer, default=0)
    held_units: Mapped[int] = mapped_column(Integer, default=0)
    reserved_units: Mapped[int] = mapped_column(Integer, default=0)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AllocationPlanRecord(Base):
    __tablename__ = "allocation_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    incident_version: Mapped[int] = mapped_column(Integer)
    policy_version: Mapped[str] = mapped_column(String(64))
    solver_status: Mapped[str] = mapped_column(String(32))
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    selected_candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    explanation: Mapped[dict[str, Any]] = mapped_column(JSON)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AssignmentRecord(TimestampVersionMixin, Base):
    __tablename__ = "assignments"
    __table_args__ = (
        Index(
            "uq_assignments_active_incident",
            "incident_id",
            unique=True,
            postgresql_where=text("state NOT IN ('RELEASED', 'CANCELLED', 'HANDOFF_COMPLETE')"),
            sqlite_where=text("state NOT IN ('RELEASED', 'CANCELLED', 'HANDOFF_COMPLETE')"),
        ),
        Index(
            "uq_assignments_active_ambulance",
            "ambulance_id",
            unique=True,
            postgresql_where=text("state NOT IN ('RELEASED', 'CANCELLED', 'HANDOFF_COMPLETE')"),
            sqlite_where=text("state NOT IN ('RELEASED', 'CANCELLED', 'HANDOFF_COMPLETE')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    ambulance_id: Mapped[str] = mapped_column(ForeignKey("ambulances.id"), index=True)
    hospital_id: Mapped[str] = mapped_column(ForeignKey("hospitals.id"), index=True)
    state: Mapped[str] = mapped_column(String(40), index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arrived_scene_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pickup_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arrived_hospital_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    problem_code: Mapped[str | None] = mapped_column(String(100), nullable=True)


class ReservationRecord(TimestampVersionMixin, Base):
    __tablename__ = "hospital_reservations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    hospital_id: Mapped[str] = mapped_column(ForeignKey("hospitals.id"), index=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id"), index=True)
    state: Mapped[str] = mapped_column(String(24), index=True)
    resource_code: Mapped[str] = mapped_column(String(64), default="SIM_ED")
    units: Mapped[int] = mapped_column(Integer, default=1)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_code: Mapped[str | None] = mapped_column(String(100), nullable=True)


class HospitalChecklistItemRecord(TimestampVersionMixin, Base):
    __tablename__ = "hospital_checklist_items"
    __table_args__ = (
        UniqueConstraint("reservation_id", "item_code", name="uq_reservation_checklist_item"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reservation_id: Mapped[str] = mapped_column(ForeignKey("hospital_reservations.id"), index=True)
    hospital_id: Mapped[str] = mapped_column(ForeignKey("hospitals.id"), index=True)
    item_code: Mapped[str] = mapped_column(String(80))
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    reason_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RoutePlanRecord(Base):
    __tablename__ = "route_plans"
    __table_args__ = (UniqueConstraint("assignment_id", "leg", name="uq_route_assignment_leg"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id"), index=True)
    leg: Mapped[str] = mapped_column(String(8))
    version: Mapped[int] = mapped_column(Integer, default=1)
    provider: Mapped[str] = mapped_column(String(32))
    geometry: Mapped[dict[str, Any]] = mapped_column(JSON)
    distance_m: Mapped[int] = mapped_column(Integer)
    duration_s: Mapped[int] = mapped_column(Integer)
    stale: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(String(100))
    network_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class PriorityRequestRecord(Base):
    __tablename__ = "traffic_priority_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id"), index=True)
    signal_code: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(24), index=True)
    policy_version: Mapped[str] = mapped_column(String(64))
    original_phase: Mapped[str] = mapped_column(String(24))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EventRecord(Base):
    __tablename__ = "domain_events"
    __table_args__ = (
        UniqueConstraint("incident_id", "incident_sequence", name="uq_incident_sequence"),
        UniqueConstraint(
            "aggregate_type",
            "aggregate_id",
            "aggregate_sequence",
            name="uq_event_aggregate_sequence",
        ),
        Index("ix_events_incident_sequence", "incident_id", "incident_sequence"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    incident_sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    aggregate_type: Mapped[str] = mapped_column(String(40), default="incident")
    aggregate_id: Mapped[str] = mapped_column(String(36))
    aggregate_sequence: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    correlation_id: Mapped[str] = mapped_column(String(36))
    causation_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor: Mapped[str] = mapped_column(String(100))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class OutboxRecord(Base):
    """Minimal, PostgreSQL-authoritative delivery work for one domain event."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_outbox_event"),
        CheckConstraint(
            "state IN ('PENDING', 'PUBLISHED')",
            name="ck_outbox_delivery_state",
        ),
        CheckConstraint(
            "destination = 'VALKEY_EVENTS'",
            name="ck_outbox_destination",
        ),
        Index("ix_outbox_pending_due", "state", "next_attempt_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_id: Mapped[str] = mapped_column(ForeignKey("domain_events.id"), nullable=False)
    destination: Mapped[str] = mapped_column(String(32), default="VALKEY_EVENTS")
    envelope: Mapped[dict[str, Any]] = mapped_column(JSON)
    envelope_sha256: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(24), default="PENDING", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    stream_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HumanDecisionRecord(Base):
    __tablename__ = "human_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    decision_type: Mapped[str] = mapped_column(String(80))
    proposed_payload_hash: Mapped[str] = mapped_column(String(64))
    choice: Mapped[str] = mapped_column(String(40))
    reason_code: Mapped[str] = mapped_column(String(100))
    actor: Mapped[str] = mapped_column(String(100))
    actor_role: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ModelInvocationRecord(Base):
    __tablename__ = "model_invocations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    intake_revision: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(100))
    local: Mapped[bool] = mapped_column(Boolean)
    data_class: Mapped[str] = mapped_column(String(40))
    input_hash: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    prompt_hash: Mapped[str] = mapped_column(String(64))
    schema_hash: Mapped[str] = mapped_column(String(64))
    final_status: Mapped[str] = mapped_column(String(40))
    fallback_used: Mapped[bool] = mapped_column(Boolean)
    fallback_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    result_hash: Mapped[str] = mapped_column(String(64))
    estimated_cost_microusd: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ModelAttemptRecord(Base):
    __tablename__ = "model_invocation_attempts"
    __table_args__ = (
        UniqueConstraint("invocation_id", "attempt_no", name="uq_invocation_attempt"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invocation_id: Mapped[str] = mapped_column(ForeignKey("model_invocations.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(40))
    input_hash: Mapped[str] = mapped_column(String(64))
    output_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    external_request_id_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer)
    usage: Mapped[dict[str, Any]] = mapped_column(JSON)
    validation_errors: Mapped[list[str]] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BudgetLedgerRecord(Base):
    __tablename__ = "model_budget_ledger"
    __table_args__ = (
        UniqueConstraint("invocation_id", "attempt_no", name="uq_budget_invocation_attempt"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invocation_id: Mapped[str] = mapped_column(String(36), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(100))
    budget_date: Mapped[str] = mapped_column(String(10), index=True)
    reserved_microusd: Mapped[int] = mapped_column(Integer)
    actual_microusd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(32))
    rate_card_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExperimentRunRecord(Base):
    __tablename__ = "experiment_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    experiment_type: Mapped[str] = mapped_column(String(40), index=True)
    seed: Mapped[int] = mapped_column(Integer)
    repetitions: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), index=True)
    manifest_hash: Mapped[str] = mapped_column(String(64))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON)
    participant_free: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SyntheticAudioAssetRecord(Base):
    """Immutable allowlist entry; only APPROVED versions admit new sessions."""

    __tablename__ = "synthetic_audio_assets"
    __table_args__ = (
        UniqueConstraint("asset_key", "asset_version", name="uq_synthetic_asset_version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    asset_key: Mapped[str] = mapped_column(String(120), index=True)
    asset_version: Mapped[int] = mapped_column(Integer)
    scenario_id: Mapped[str] = mapped_column(String(120), index=True)
    display_name: Mapped[str] = mapped_column(String(160))
    approval_status: Mapped[str] = mapped_column(String(24), index=True)
    expected_size: Mapped[int] = mapped_column(Integer)
    expected_sha256: Mapped[str] = mapped_column(String(64))
    mime_type: Mapped[str] = mapped_column(String(100))
    codec: Mapped[str] = mapped_column(String(100))
    duration_ms: Mapped[int] = mapped_column(Integer)
    transcript_text: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(16))
    generator: Mapped[str] = mapped_column(String(120))
    generator_config_sha256: Mapped[str] = mapped_column(String(64))
    script_sha256: Mapped[str] = mapped_column(String(64))
    source_license: Mapped[str] = mapped_column(String(160))
    source_license_sha256: Mapped[str] = mapped_column(String(64))
    approved_by: Mapped[str] = mapped_column(String(100))
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SyntheticAudioChunkPlanRecord(Base):
    __tablename__ = "synthetic_audio_chunk_plans"
    __table_args__ = (UniqueConstraint("asset_id", "plan_version", name="uq_synthetic_asset_plan"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("synthetic_audio_assets.id"), index=True)
    plan_version: Mapped[int] = mapped_column(Integer)
    chunk_size_bytes: Mapped[int] = mapped_column(Integer)
    chunk_count: Mapped[int] = mapped_column(Integer)
    chunks: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    plan_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AudioSessionRecord(TimestampVersionMixin, Base):
    __tablename__ = "audio_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    source_mode: Mapped[str] = mapped_column(String(32))
    asset_id: Mapped[str] = mapped_column(ForeignKey("synthetic_audio_assets.id"), index=True)
    asset_version: Mapped[int] = mapped_column(Integer)
    chunk_plan_id: Mapped[str] = mapped_column(
        ForeignKey("synthetic_audio_chunk_plans.id"), index=True
    )
    chunk_plan_sha256: Mapped[str] = mapped_column(String(64))
    expected_size: Mapped[int] = mapped_column(Integer)
    expected_sha256: Mapped[str] = mapped_column(String(64))
    expected_mime_type: Mapped[str] = mapped_column(String(100))
    duration_ms: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(32), index=True)
    quarantine_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    actual_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_manifest_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    transcript_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    asr_status: Mapped[str] = mapped_column(String(40), default="NOT_SCHEDULED")
    retention_classification: Mapped[str] = mapped_column(
        String(64), default="PARTICIPANT_FREE_SYNTHETIC"
    )
    rejection_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    aborted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AudioChunkRecord(Base):
    __tablename__ = "audio_chunks"
    __table_args__ = (UniqueConstraint("session_id", "sequence", name="uq_audio_chunk_sequence"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("audio_sessions.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    byte_count: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    mime_type: Mapped[str] = mapped_column(String(100))
    quarantine_handle: Mapped[str] = mapped_column(String(36))
    state: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class OperationalAudioObjectManifestRecord(Base):
    __tablename__ = "operational_audio_object_manifests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    bucket_class: Mapped[str] = mapped_column(String(40))
    opaque_key: Mapped[str] = mapped_column(String(180), unique=True)
    purpose: Mapped[str] = mapped_column(String(64))
    data_class: Mapped[str] = mapped_column(String(64))
    byte_count: Mapped[int] = mapped_column(Integer)
    mime_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64))
    backend: Mapped[str] = mapped_column(String(40))
    etag: Mapped[str] = mapped_column(String(160))
    storage_provenance: Mapped[dict[str, Any]] = mapped_column(JSON)
    retention_classification: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class OperationalTranscriptRecord(Base):
    __tablename__ = "operational_transcripts"
    __table_args__ = (
        UniqueConstraint("session_id", "revision", name="uq_audio_transcript_revision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("audio_sessions.id"), index=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text)
    language_spans: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    segments: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    normalization: Mapped[dict[str, Any]] = mapped_column(JSON)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AgentDecisionRecord(TimestampVersionMixin, Base):
    """Durable proposal, safety verdict, gate, and command-link audit record."""

    __tablename__ = "agent_decisions"
    __table_args__ = (
        UniqueConstraint("proposal_key", name="uq_agent_decision_proposal_key"),
        Index("ix_agent_decisions_incident_created", "incident_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    incident_version: Mapped[int] = mapped_column(Integer)
    owner: Mapped[str] = mapped_column(String(24), index=True)
    agent_name: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(100), index=True)
    proposal_key: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    reason_codes: Mapped[list[str]] = mapped_column(JSON)
    requires_human_gate: Mapped[bool] = mapped_column(Boolean)
    config_version: Mapped[str] = mapped_column(String(100))
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)
    requested_by: Mapped[str] = mapped_column(String(100))
    execution_state: Mapped[str] = mapped_column(String(48), index=True)
    safety_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    safety_policy_version: Mapped[str] = mapped_column(String(80))
    safety_reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    safety_evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    authorized_command_id: Mapped[str | None] = mapped_column(
        String(36), unique=True, nullable=True
    )
    gate_id: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    gate_kind: Mapped[str | None] = mapped_column(String(48), nullable=True)
    gate_state: Mapped[str] = mapped_column(String(24), index=True)
    gate_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    gate_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gate_decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    gate_decided_role: Mapped[str | None] = mapped_column(String(48), nullable=True)
    gate_decision_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)


class WorkflowCheckpointRecord(TimestampVersionMixin, Base):
    """Compact recoverable cursor; business aggregates remain authoritative."""

    __tablename__ = "workflow_checkpoints"
    __table_args__ = (
        UniqueConstraint("decision_id", name="uq_workflow_checkpoint_decision"),
        Index("ix_workflow_checkpoint_incident_status", "incident_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(36), index=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    decision_id: Mapped[str] = mapped_column(ForeignKey("agent_decisions.id"), index=True)
    owner: Mapped[str] = mapped_column(String(24))
    node: Mapped[str] = mapped_column(String(80))
    incident_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), index=True)
    pending_gate_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_proposal_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_command_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    failure_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    state_sha256: Mapped[str] = mapped_column(String(64))
    resumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowCommandRecord(TimestampVersionMixin, Base):
    """Authorized command inbox committed separately from agent proposal generation."""

    __tablename__ = "workflow_commands"
    __table_args__ = (
        UniqueConstraint("decision_id", name="uq_workflow_command_decision"),
        UniqueConstraint("idempotency_key", name="uq_workflow_command_idempotency"),
        CheckConstraint(
            "state IN ('AUTHORIZED', 'RECOVERY_REQUIRED', 'COMMITTED', "
            "'SAFETY_BLOCKED', 'STALE', 'CANCELLED')",
            name="ck_workflow_commands_workflow_command_state",
        ),
        Index("ix_workflow_commands_incident_state", "incident_id", "state"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    decision_id: Mapped[str] = mapped_column(ForeignKey("agent_decisions.id"), index=True)
    checkpoint_id: Mapped[str] = mapped_column(ForeignKey("workflow_checkpoints.id"), index=True)
    owner: Mapped[str] = mapped_column(String(24))
    command_type: Mapped[str] = mapped_column(String(100), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(80))
    expected_incident_version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    human_gate_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    state: Mapped[str] = mapped_column(String(32), index=True)
    safety_policy_version: Mapped[str] = mapped_column(String(80))
    safety_evaluation_sha256: Mapped[str] = mapped_column(String(64))
    authorized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    authorized_by: Mapped[str] = mapped_column(String(100))
    commit_attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    committed_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    commit_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resulting_incident_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(100), nullable=True)


class WorkflowTimerRecord(TimestampVersionMixin, Base):
    """Server-time workflow timer with a deterministic deduplication key."""

    __tablename__ = "workflow_timers"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_workflow_timer_dedupe"),
        CheckConstraint(
            "state IN ('PENDING', 'FIRED', 'CANCELLED')",
            name="ck_workflow_timers_workflow_timer_state",
        ),
        Index("ix_workflow_timers_due", "state", "due_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    decision_id: Mapped[str] = mapped_column(ForeignKey("agent_decisions.id"), index=True)
    checkpoint_id: Mapped[str] = mapped_column(ForeignKey("workflow_checkpoints.id"), index=True)
    command_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_commands.id"), index=True, nullable=True
    )
    timer_type: Mapped[str] = mapped_column(String(48), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    state: Mapped[str] = mapped_column(String(24), index=True)
    fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SystemStateRecord(Base):
    __tablename__ = "system_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (UniqueConstraint("principal", "key", name="uq_principal_idempotency"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    principal: Mapped[str] = mapped_column(String(100))
    key: Mapped[str] = mapped_column(String(200))
    request_hash: Mapped[str] = mapped_column(String(64))
    response_status: Mapped[int] = mapped_column(Integer)
    response_body: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
