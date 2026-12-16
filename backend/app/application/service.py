"""End-to-end application service for the executable FYP reference system."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Any, Literal, TypedDict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.adapters.extraction.baseline import extract_with_baseline
from backend.app.adapters.extraction.contracts import (
    ProviderStatus,
    RoutedExtraction,
)
from backend.app.adapters.extraction.prompt import intake_extraction_prompt
from backend.app.adapters.extraction.rate_card import LoadedRateCard
from backend.app.adapters.extraction.router import ExtractionRouter, segment_transcript
from backend.app.adapters.extraction.schema_compiler import schema_hash
from backend.app.adapters.routing import Coordinate, OSRMClient
from backend.app.adapters.routing.osrm import RoutingAdapterError
from backend.app.adapters.speech import FasterWhisperAdapter
from backend.app.agent_runtime import AgentRuntimeService
from backend.app.operational_metrics import (
    CROSS_PROVIDER_FALLBACK,
    MODEL_BUDGET,
    MODEL_BUDGET_OVERSPEND,
    observe_model_invocation,
)
from backend.app.persistence.database import Database
from backend.app.persistence.events import append_domain_event
from backend.app.persistence.models import (
    AllocationPlanRecord,
    AmbulanceRecord,
    AssignmentRecord,
    BudgetLedgerRecord,
    EventRecord,
    ExperimentRunRecord,
    HospitalChecklistItemRecord,
    HospitalRecord,
    HumanDecisionRecord,
    IncidentRecord,
    ModelAttemptRecord,
    ModelInvocationRecord,
    PriorityRequestRecord,
    ReservationRecord,
    RoutePlanRecord,
    SystemStateRecord,
    utc_now,
)
from backend.app.research import run_synthetic_experiment
from backend.app.settings import Settings
from backend.app.synthetic_inputs import classify_input

from .allocation import (
    AllocationContext,
    build_candidates,
    haversine_km,
    required_capabilities,
    required_capability,
)
from .errors import ApplicationError, not_found, version_conflict

ProviderName = Literal["openai", "ollama"]


class GazetteerEntry(TypedDict):
    id: str
    display_label: str
    latitude: float
    longitude: float
    feature_type: str
    aliases: list[str]


_MUMBAI_BOUNDS = {"min_lat": 18.85, "max_lat": 19.35, "min_lon": 72.75, "max_lon": 73.10}
_TERMINAL_ASSIGNMENT_STATES = ("RELEASED", "CANCELLED", "HANDOFF_COMPLETE")
_GAZETTEER: tuple[GazetteerEntry, ...] = (
    {
        "id": "demo-landmark-south-station-east",
        "display_label": "Fictional South Station — east entrance",
        "latitude": 18.9531,
        "longitude": 72.8296,
        "feature_type": "fictional_landmark_entrance",
        "aliases": ["south station east", "दक्षिण स्टेशन पूर्व"],
    },
    {
        "id": "demo-landmark-central-market",
        "display_label": "Fictional Central Market — north gate",
        "latitude": 19.0117,
        "longitude": 72.8394,
        "feature_type": "fictional_landmark_entrance",
        "aliases": ["central market", "मध्य बाजार"],
    },
    {
        "id": "demo-landmark-east-library",
        "display_label": "Fictional East Community Library",
        "latitude": 19.0712,
        "longitude": 72.8891,
        "feature_type": "fictional_landmark",
        "aliases": ["east library", "पूर्व पुस्तकालय"],
    },
    {
        "id": "demo-landmark-west-sports-ground",
        "display_label": "Fictional West Sports Ground — main gate",
        "latitude": 19.0586,
        "longitude": 72.8325,
        "feature_type": "fictional_landmark_entrance",
        "aliases": ["west sports ground", "पश्चिम मैदान"],
    },
    {
        "id": "demo-landmark-north-bus-hub",
        "display_label": "Fictional North Bus Hub — bay 4",
        "latitude": 19.1451,
        "longitude": 72.8612,
        "feature_type": "fictional_transport_landmark",
        "aliases": ["north bus hub", "उत्तर बस"],
    },
)


def _hash_json(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class LastMileService:
    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database
        self.extraction = ExtractionRouter(settings)
        self.agent_runtime = AgentRuntimeService(settings, database)
        self.local_asr = FasterWhisperAdapter(
            settings.faster_whisper_model_path,
            device=settings.faster_whisper_device,
            compute_type=settings.faster_whisper_compute_type,
        )
        self.osrm = (
            OSRMClient(
                settings.osrm_url,
                timeout_s=settings.osrm_timeout_s,
                allowed_hosts=frozenset(settings.osrm_allowed_hosts),
            )
            if settings.osrm_url
            else None
        )

    async def initialize(self) -> None:
        await self.database.initialize()
        await self.agent_runtime.recover_due_work(now=datetime.now(UTC))

    async def create_incident(
        self,
        *,
        source_mode: str,
        scenario_id: str | None,
        client_timezone: str,
        actor: str,
    ) -> dict[str, Any]:
        if source_mode not in {"text", "audio"}:
            raise ApplicationError(
                "INVALID_SOURCE_MODE", "source_mode must be text or audio", status_code=422
            )
        incident_id = str(uuid.uuid4())
        scenario = scenario_id or f"demo-freeform-{incident_id[:8]}"
        if not scenario.startswith(("sim-", "demo-")):
            raise ApplicationError(
                "SYNTHETIC_SCENARIO_REQUIRED",
                "Operational incidents accept only explicitly fictional scenario identifiers.",
                status_code=422,
            )
        reference = f"LMM-{datetime.now(UTC):%Y%m%d}-{incident_id[:6].upper()}"
        async with self.database.sessions.begin() as session:
            incident = IncidentRecord(
                id=incident_id,
                public_reference=reference,
                status="DRAFT",
                source_mode=source_mode,
                scenario_id=scenario,
                client_timezone=client_timezone,
            )
            session.add(incident)
            await session.flush()
            await self._append_event(
                session,
                incident,
                "incident_created",
                {
                    "source_mode": source_mode,
                    "scenario_id": scenario,
                    "simulation_intent": True,
                    "input_data_class": "NOT_YET_SUBMITTED",
                },
                actor,
            )
        return {
            "id": incident_id,
            "public_reference": reference,
            "status": "DRAFT",
            "version": 1,
            "scenario_id": scenario,
            "upload_limits": {
                "mode": "SYNTHETIC_OPERATIONAL_ONLY",
                "max_audio_bytes": 15_000_000,
                "max_duration_s": 180,
            },
        }

    async def list_incidents(
        self,
        status: str | None = None,
        *,
        hospital_code: str | None = None,
        ambulance_code: str | None = None,
    ) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            statement = select(IncidentRecord).order_by(IncidentRecord.created_at.desc()).limit(100)
            if hospital_code is not None:
                statement = (
                    statement.join(
                        ReservationRecord,
                        ReservationRecord.id == IncidentRecord.active_reservation_id,
                    )
                    .join(HospitalRecord, HospitalRecord.id == ReservationRecord.hospital_id)
                    .where(HospitalRecord.code == hospital_code)
                )
            if ambulance_code is not None:
                statement = (
                    statement.join(
                        AssignmentRecord,
                        AssignmentRecord.id == IncidentRecord.active_assignment_id,
                    )
                    .join(AmbulanceRecord, AmbulanceRecord.id == AssignmentRecord.ambulance_id)
                    .where(AmbulanceRecord.code == ambulance_code)
                )
            if status:
                statement = statement.where(IncidentRecord.status == status)
            incidents = list((await session.scalars(statement)).all())
            return [self._incident_summary(incident) for incident in incidents]

    async def incident_snapshot(self, incident_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            incident = await session.get(IncidentRecord, incident_id)
            if incident is None:
                raise not_found("incident")
            assignment = (
                await session.get(AssignmentRecord, incident.active_assignment_id)
                if incident.active_assignment_id
                else None
            )
            reservation = (
                await session.get(ReservationRecord, incident.active_reservation_id)
                if incident.active_reservation_id
                else None
            )
            latest_plan = await session.scalar(
                select(AllocationPlanRecord)
                .where(AllocationPlanRecord.incident_id == incident_id)
                .order_by(AllocationPlanRecord.created_at.desc())
                .limit(1)
            )
            routes = list(
                (
                    await session.scalars(
                        select(RoutePlanRecord)
                        .where(RoutePlanRecord.incident_id == incident_id)
                        .order_by(RoutePlanRecord.leg)
                    )
                ).all()
            )
            return {
                "incident": self._incident_detail(incident),
                "assignment": self._assignment(assignment) if assignment else None,
                "reservation": self._reservation(reservation) if reservation else None,
                "allocation_plan": self._plan(latest_plan) if latest_plan else None,
                "routes": [self._route(route) for route in routes],
                "last_event_sequence": incident.last_event_sequence,
                "safety_notice": "SIMULATION ONLY — not for real emergency or clinical use",
            }

    async def incident_events(
        self, incident_id: str, after_sequence: int = 0
    ) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            if await session.get(IncidentRecord, incident_id) is None:
                raise not_found("incident")
            rows = list(
                (
                    await session.scalars(
                        select(EventRecord)
                        .where(
                            EventRecord.incident_id == incident_id,
                            EventRecord.incident_sequence > after_sequence,
                        )
                        .order_by(EventRecord.incident_sequence)
                        .limit(500)
                    )
                ).all()
            )
            return [self._event(row) for row in rows]

    async def add_text_input(
        self,
        incident_id: str,
        *,
        text: str,
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        normalized = text.strip()
        if not 5 <= len(normalized) <= self.settings.openai_max_input_chars:
            raise ApplicationError(
                "INVALID_TRANSCRIPT_LENGTH",
                "Synthetic transcript length is outside the configured bounds.",
                status_code=422,
            )
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status in {"CANCELLED", "CLOSED"}:
                raise ApplicationError("INCIDENT_TERMINAL", "The incident is already terminal.")
            incident.text_input = normalized
            data_class = classify_input(incident.scenario_id, normalized)
            incident.intake_revision += 1
            incident.extraction = None
            incident.confirmed_intake = None
            incident.status = "INTAKE_READY"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                "intake_text_added",
                {
                    "intake_revision": incident.intake_revision,
                    "text_sha256": hashlib.sha256(normalized.encode()).hexdigest(),
                    "data_class": data_class,
                },
                actor,
            )
            result = self._incident_detail(incident)
            result["input_data_class"] = data_class
            return result

    async def analyze_intake(
        self,
        incident_id: str,
        *,
        expected_incident_version: int,
        expected_intake_revision: int,
        provider: ProviderName | None,
        remote_processing_acknowledged: bool,
        actor: str,
    ) -> dict[str, Any]:
        selected: ProviderName = provider or self.settings.intake_llm_provider
        invocation_id = str(uuid.uuid4())
        ledger_ids: list[str] = []
        budget_block_reason: str | None = None
        budget_reservation_microusd = 0
        settled_cost: int | None = None

        readiness_ready = False
        if selected in self.settings.intake_llm_allowed_providers:
            readiness_ready = (await self.extraction.adapters[selected].readiness()).ready
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_incident_version)
            if incident.intake_revision != expected_intake_revision:
                raise ApplicationError(
                    "INTAKE_REVISION_CONFLICT",
                    "The intake revision changed after the analysis request was prepared.",
                    status_code=409,
                    extra={"current_intake_revision": incident.intake_revision},
                )
            if incident.status != "INTAKE_READY" or not incident.text_input:
                raise ApplicationError(
                    "FINAL_SYNTHETIC_INPUT_REQUIRED",
                    "A final typed or verified synthetic transcript is required.",
                    status_code=409,
                )
            transcript = incident.text_input
            scenario_id = incident.scenario_id
            data_class = classify_input(scenario_id, transcript)
            captured_version = incident.version

            if selected == "openai" and readiness_ready and data_class == "FULLY_SYNTHETIC":
                maximum_attempts = 2 * (1 + self.settings.openai_app_max_retries)
                invocation_reservation = (
                    self.extraction.openai_adapter.maximum_reservation_microusd()
                )
                attempt_reservation = (
                    invocation_reservation + maximum_attempts - 1
                ) // maximum_attempts
                reservation = attempt_reservation * maximum_attempts
                allowed, budget_block_reason = await self._admit_openai_budget(session, reservation)
                if allowed:
                    budget_reservation_microusd = reservation
                    for attempt_no in range(1, maximum_attempts + 1):
                        ledger_id = str(uuid.uuid4())
                        ledger_ids.append(ledger_id)
                        session.add(
                            BudgetLedgerRecord(
                                id=ledger_id,
                                invocation_id=invocation_id,
                                attempt_no=attempt_no,
                                provider="openai",
                                model=self.settings.openai_model,
                                budget_date=datetime.now(UTC).date().isoformat(),
                                reserved_microusd=attempt_reservation,
                                actual_microusd=None,
                                state="RESERVED",
                                rate_card_sha256=self.settings.openai_rate_card_sha256,
                            )
                        )
        model_started = perf_counter()
        if budget_block_reason:
            segments = segment_transcript(transcript)
            routed = RoutedExtraction(
                selected_provider=selected,
                provider_status=ProviderStatus.BUDGET_BLOCKED,
                provider_model=self.settings.openai_model,
                payload=extract_with_baseline(transcript, segments),
                fallback_used=True,
                fallback_reason=budget_block_reason,
                attempts=[],
            )
        else:
            routed = await self.extraction.extract(
                invocation_id=invocation_id,
                scenario_id=scenario_id,
                transcript=transcript,
                data_class=data_class,
                provider=selected,
                remote_processing_acknowledged=remote_processing_acknowledged,
            )

        if routed.selected_provider != selected:
            CROSS_PROVIDER_FALLBACK.inc()
        token_counts = {
            "uncached_input": sum(
                attempt.usage.uncached_input_tokens for attempt in routed.attempts
            ),
            "cached_read_input": sum(
                attempt.usage.cached_read_input_tokens for attempt in routed.attempts
            ),
            "cache_write_input": sum(
                attempt.usage.cache_write_input_tokens for attempt in routed.attempts
            ),
            "output": sum(attempt.usage.output_tokens for attempt in routed.attempts),
            "reasoning_output": sum(
                attempt.usage.reasoning_output_tokens for attempt in routed.attempts
            ),
        }
        observe_model_invocation(
            provider=selected,
            model_code=routed.provider_model,
            outcome=routed.provider_status.value,
            duration_seconds=perf_counter() - model_started,
            token_counts=token_counts,
        )
        if budget_reservation_microusd:
            MODEL_BUDGET.labels("openai", "reserve").inc(budget_reservation_microusd)

        result_json = routed.payload.model_dump(mode="json")
        async with self.database.sessions() as session:
            incident = await self._locked_incident(session, incident_id)
            if (
                incident.version != captured_version
                or incident.intake_revision != expected_intake_revision
            ):
                if ledger_ids:
                    await self._mark_openai_budget_stale(
                        session,
                        ledger_ids,
                        attempted_count=len(routed.attempts),
                    )
                await session.commit()
                if budget_reservation_microusd:
                    MODEL_BUDGET.labels("openai", "usage_unconfirmed").inc(
                        budget_reservation_microusd
                    )
                raise ApplicationError(
                    "ANALYSIS_RESULT_STALE",
                    (
                        "The incident changed while extraction was running; "
                        "the result was not applied."
                    ),
                    status_code=409,
                )

            extraction_prompt = intake_extraction_prompt()
            invocation = ModelInvocationRecord(
                id=invocation_id,
                incident_id=incident.id,
                intake_revision=incident.intake_revision,
                provider=selected,
                model=routed.provider_model,
                local=selected == "ollama",
                data_class=data_class,
                input_hash=hashlib.sha256(transcript.encode()).hexdigest(),
                prompt_version=extraction_prompt.version,
                prompt_hash=extraction_prompt.sha256,
                schema_hash=schema_hash(),
                final_status=routed.provider_status.value,
                fallback_used=routed.fallback_used,
                fallback_reason=routed.fallback_reason,
                result_hash=_hash_json(result_json),
                estimated_cost_microusd=0,
            )
            session.add(invocation)
            # No ORM relationship is declared between the provenance records, so
            # SQLAlchemy cannot infer their unit-of-work insert order.  Flush the
            # parent explicitly before adding FK-constrained attempt rows.
            await session.flush()
            for attempt in routed.attempts:
                session.add(
                    ModelAttemptRecord(
                        id=str(uuid.uuid4()),
                        invocation_id=invocation_id,
                        attempt_no=attempt.attempt_no,
                        kind=attempt.kind,
                        status=attempt.status.value,
                        input_hash=attempt.input_hash,
                        output_hash=attempt.output_hash,
                        external_request_id_hash=attempt.external_request_id_hash,
                        latency_ms=attempt.latency_ms,
                        usage=attempt.usage.model_dump(mode="json"),
                        validation_errors=attempt.validation_errors,
                        error_code=attempt.error_code,
                        started_at=attempt.started_at,
                        finished_at=attempt.finished_at,
                    )
                )
            if ledger_ids:
                settled_cost = await self._settle_openai_budget(session, ledger_ids, routed)
                if settled_cost is not None:
                    invocation.estimated_cost_microusd = settled_cost

            incident.extraction = {
                **result_json,
                "provenance": {
                    "invocation_id": invocation_id,
                    "selected_provider": selected,
                    "provider_model": routed.provider_model,
                    "provider_status": routed.provider_status.value,
                    "fallback_used": routed.fallback_used,
                    "fallback_reason": routed.fallback_reason,
                    "prompt_version": extraction_prompt.version,
                    "prompt_hash": extraction_prompt.sha256,
                    "schema_hash": schema_hash(),
                    "data_class": "FULLY_SYNTHETIC",
                },
            }
            incident.status = "INTAKE_ANALYZED"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                "intake_analyzed",
                {
                    "intake_revision": incident.intake_revision,
                    "selected_provider": selected,
                    "provider_status": routed.provider_status.value,
                    "fallback_used": routed.fallback_used,
                    "result_hash": _hash_json(result_json),
                },
                actor,
            )
            await session.commit()
            if settled_cost is not None:
                MODEL_BUDGET.labels("openai", "commit").inc(settled_cost)
                if settled_cost > budget_reservation_microusd:
                    MODEL_BUDGET_OVERSPEND.inc()
            return {
                "incident_id": incident.id,
                "incident_version": incident.version,
                "intake_revision": incident.intake_revision,
                "selected_provider": selected,
                "provider_status": routed.provider_status.value,
                "fallback_used": routed.fallback_used,
                "fallback_reason": routed.fallback_reason,
                "extraction": result_json,
                "requires_human_confirmation": True,
            }

    async def location_candidates(self, phrase: str) -> list[dict[str, Any]]:
        tokens = set(phrase.casefold().split())
        scored: list[dict[str, Any]] = []
        for item in _GAZETTEER:
            haystack = " ".join(
                [str(item["display_label"]), *(str(alias) for alias in item["aliases"])]
            ).casefold()
            overlap = sum(token in haystack for token in tokens)
            score = overlap / max(1, len(tokens))
            scored.append(
                {key: value for key, value in item.items() if key != "aliases"}
                | {
                    "score": round(score, 3),
                    "bounds_result": "INSIDE_STUDY_BOUNDARY",
                    "provenance": "reviewed-fictional-gazetteer-v1",
                }
            )
        scored.sort(key=lambda item: (-float(item["score"]), str(item["id"])))
        return scored[:5]

    async def update_intake_draft(
        self,
        incident_id: str,
        *,
        patch: dict[str, Any],
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        allowed = {
            "reported_problem_category",
            "operational_urgency",
            "age",
            "reported_gender",
            "special_operational_needs",
            "location_phrase",
        }
        if not set(patch).issubset(allowed):
            raise ApplicationError(
                "UNSUPPORTED_INTAKE_FIELD",
                "The patch contains an unsupported field.",
                status_code=422,
            )
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status != "INTAKE_ANALYZED" or incident.extraction is None:
                raise ApplicationError(
                    "INTAKE_NOT_ANALYZED", "There is no analyzed draft to correct."
                )
            extraction = dict(incident.extraction)
            for key, value in patch.items():
                extraction[key] = value
            extraction["operator_corrected"] = True
            incident.extraction = extraction
            incident.version += 1
            await self._append_decision(
                session,
                incident,
                "INTAKE_CORRECTION",
                patch,
                "CORRECTED",
                "OPERATOR_EVIDENCE_REVIEW",
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "intake_draft_corrected",
                {"fields": sorted(patch), "revision": incident.intake_revision},
                actor,
            )
            return self._incident_detail(incident)

    async def request_clarification(
        self,
        incident_id: str,
        *,
        expected_version: int,
        question: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status not in {"INTAKE_ANALYZED", "INTAKE_READY"}:
                raise ApplicationError(
                    "CLARIFICATION_NOT_ALLOWED", "Clarification is not valid in the current state."
                )
            incident.status = "CLARIFICATION_REQUIRED"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                "intake_clarification_requested",
                {"question": question, "intake_revision": incident.intake_revision},
                actor,
            )
            return self._incident_detail(incident)

    async def confirm_intake(
        self,
        incident_id: str,
        *,
        expected_version: int,
        category: str,
        urgency: str,
        location_candidate_id: str | None,
        latitude: float | None,
        longitude: float | None,
        location_label: str | None,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        if category not in {
            "CARDIAC_LIKE_SYMPTOMS",
            "STROKE_LIKE_SYMPTOMS",
            "MAJOR_TRAUMA_SCENARIO",
            "RESPIRATORY_DISTRESS_SCENARIO",
            "OBSTETRIC_SCENARIO",
            "PEDIATRIC_SCENARIO",
            "BURN_SCENARIO",
            "GENERAL_EMERGENCY",
            "NON_EMERGENCY_OR_OUT_OF_SCOPE",
            "UNKNOWN_OR_AMBIGUOUS",
        } or urgency not in {"P1", "P2", "P3", "UNKNOWN"}:
            raise ApplicationError(
                "INVALID_CONFIRMED_INTAKE",
                "Category or urgency is outside policy.",
                status_code=422,
            )

        candidate = next((item for item in _GAZETTEER if item["id"] == location_candidate_id), None)
        if candidate:
            latitude = float(candidate["latitude"])
            longitude = float(candidate["longitude"])
            location_label = str(candidate["display_label"])
        if latitude is None or longitude is None or not location_label:
            raise ApplicationError(
                "CONFIRMED_LOCATION_REQUIRED",
                "Select a fictional gazetteer candidate or provide a reviewed manual pin.",
                status_code=422,
            )
        if not (
            _MUMBAI_BOUNDS["min_lat"] <= latitude <= _MUMBAI_BOUNDS["max_lat"]
            and _MUMBAI_BOUNDS["min_lon"] <= longitude <= _MUMBAI_BOUNDS["max_lon"]
        ):
            raise ApplicationError(
                "LOCATION_OUTSIDE_STUDY_BOUNDARY",
                "The scene pin is outside the Mumbai synthetic study boundary.",
                status_code=422,
            )

        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status != "INTAKE_ANALYZED":
                raise ApplicationError(
                    "INTAKE_CONFIRMATION_NOT_ALLOWED", "Analyze the current final input first."
                )
            location_source = "FICTIONAL_GAZETTEER" if candidate else "MANUAL_SIMULATION_PIN"
            confirmed: dict[str, Any] = {
                "category": category,
                "urgency": urgency,
                "location": {
                    "label": location_label,
                    "latitude": latitude,
                    "longitude": longitude,
                    "candidate_id": location_candidate_id,
                    "source": location_source,
                },
                "confirmed_by": actor,
                "confirmed_at": _iso(utc_now()),
                "reason_code": reason_code,
                "medical_disclaimer": "Operational simulation category; not a diagnosis.",
            }
            incident.confirmed_intake = confirmed
            incident.scene_latitude = latitude
            incident.scene_longitude = longitude
            incident.status = "CONFIRMED"
            incident.version += 1
            await self._append_decision(
                session,
                incident,
                "INTAKE_CONFIRMATION",
                confirmed,
                "CONFIRMED",
                reason_code,
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "intake_confirmed",
                {
                    "category": category,
                    "urgency": urgency,
                    "location_source": location_source,
                },
                actor,
            )
            return self._incident_detail(incident)

    async def create_allocation_plan(
        self,
        incident_id: str,
        *,
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        started = perf_counter()
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status not in {"CONFIRMED", "AWAITING_DISPATCH"}:
                raise ApplicationError(
                    "ALLOCATION_NOT_ALLOWED",
                    "A human-confirmed current intake is required before allocation.",
                )
            if incident.scene_latitude is None or incident.scene_longitude is None:
                raise ApplicationError(
                    "SCENE_LOCATION_MISSING", "The confirmed scene has no valid coordinate."
                )
            ambulances = list((await session.scalars(select(AmbulanceRecord))).all())
            hospitals = list((await session.scalars(select(HospitalRecord))).all())
            confirmed = incident.confirmed_intake or {}
            plan_id = str(uuid.uuid4())
            candidates = build_candidates(
                AllocationContext(
                    plan_id=plan_id,
                    scene_latitude=incident.scene_latitude,
                    scene_longitude=incident.scene_longitude,
                    category=str(confirmed.get("category", "UNKNOWN_OR_AMBIGUOUS")),
                    urgency=str(confirmed.get("urgency", "UNKNOWN")),
                ),
                ambulances,
                hospitals,
            )
            feasible_count = sum(bool(candidate["feasible"]) for candidate in candidates)
            incident.status = "AWAITING_DISPATCH"
            incident.version += 1
            plan = AllocationPlanRecord(
                id=plan_id,
                incident_id=incident.id,
                incident_version=incident.version,
                policy_version="joint-allocation-policy-v1",
                solver_status="FEASIBLE" if feasible_count else "NO_FEASIBLE_SOLUTION",
                candidates=candidates,
                selected_candidate_id=None,
                explanation={
                    "objective": "eta_scene + 0.72*eta_hospital + coverage + capacity + fairness",
                    "candidate_count": len(candidates),
                    "feasible_count": feasible_count,
                    "human_approval_required": True,
                    "static_distance_warning": (
                        "Local demo uses geodesic estimates; OSRM/SUMO provenance "
                        "is required for experiments."
                    ),
                },
                duration_ms=int((perf_counter() - started) * 1_000),
            )
            session.add(plan)
            await self._append_event(
                session,
                incident,
                "allocation_plan_generated",
                {
                    "allocation_plan_id": plan_id,
                    "solver_status": plan.solver_status,
                    "candidate_count": len(candidates),
                    "feasible_count": feasible_count,
                },
                actor,
            )
            return self._plan(plan)

    async def latest_allocation_plan(self, incident_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            if await session.get(IncidentRecord, incident_id) is None:
                raise not_found("incident")
            plan = await session.scalar(
                select(AllocationPlanRecord)
                .where(AllocationPlanRecord.incident_id == incident_id)
                .order_by(AllocationPlanRecord.created_at.desc())
                .limit(1)
            )
            if plan is None:
                raise not_found("allocation_plan")
            return self._plan(plan)

    async def approve_dispatch(
        self,
        incident_id: str,
        *,
        allocation_plan_id: str,
        candidate_id: str,
        plan_version: int,
        ambulance_version: int,
        hospital_snapshot_version: int,
        decision: str,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        if decision != "approve":
            async with self.database.sessions.begin() as session:
                incident = await self._locked_incident(session, incident_id)
                self._expect_version(incident, plan_version)
                await self._append_decision(
                    session,
                    incident,
                    "DISPATCH_DECISION",
                    {"allocation_plan_id": allocation_plan_id, "candidate_id": candidate_id},
                    "REJECTED",
                    reason_code,
                    actor,
                    "dispatcher",
                )
                await self._append_event(
                    session,
                    incident,
                    "dispatch_recommendation_rejected",
                    {"allocation_plan_id": allocation_plan_id, "reason_code": reason_code},
                    actor,
                )
                return {
                    "incident_id": incident_id,
                    "decision": "rejected",
                    "version": incident.version,
                }

        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, plan_version)
            if incident.status != "AWAITING_DISPATCH" or incident.active_assignment_id:
                raise ApplicationError(
                    "DISPATCH_NOT_ALLOWED", "The incident cannot accept a new active assignment."
                )
            await self._guard_no_active_assignment(session, incident_id=incident.id)
            plan = await session.get(AllocationPlanRecord, allocation_plan_id)
            if plan is None or plan.incident_id != incident.id:
                raise not_found("allocation_plan")
            if plan.incident_version != incident.version:
                raise ApplicationError(
                    "STALE_ALLOCATION_PLAN",
                    "Recompute the allocation plan for the current incident version.",
                )
            candidate = next(
                (item for item in plan.candidates if item.get("id") == candidate_id), None
            )
            if candidate is None or not candidate.get("feasible"):
                raise ApplicationError(
                    "INFEASIBLE_CANDIDATE",
                    "Only a feasible candidate can be approved.",
                    status_code=422,
                )
            ambulance = await session.get(
                AmbulanceRecord, str(candidate["ambulance_id"]), with_for_update=True
            )
            hospital = await session.get(
                HospitalRecord, str(candidate["hospital_id"]), with_for_update=True
            )
            if ambulance is None or hospital is None:
                raise ApplicationError(
                    "RESOURCE_DISAPPEARED", "A selected resource no longer exists."
                )
            if (
                ambulance.version != ambulance_version
                or ambulance.version != candidate["ambulance_version"]
            ):
                raise version_conflict(ambulance.version)
            if (
                hospital.version != hospital_snapshot_version
                or hospital.version != candidate["hospital_version"]
            ):
                raise version_conflict(hospital.version)
            if ambulance.status != "AVAILABLE":
                raise ApplicationError(
                    "AMBULANCE_ALREADY_ASSIGNED", "The ambulance was assigned concurrently."
                )
            await self._guard_no_active_assignment(session, ambulance_id=ambulance.id)

            assignment_id = str(uuid.uuid4())
            reservation_id = str(uuid.uuid4())
            assignment = AssignmentRecord(
                id=assignment_id,
                incident_id=incident.id,
                ambulance_id=ambulance.id,
                hospital_id=hospital.id,
                state="DISPATCHED",
            )
            category = str((incident.confirmed_intake or {}).get("category", "GENERAL_EMERGENCY"))
            reservation = ReservationRecord(
                id=reservation_id,
                incident_id=incident.id,
                hospital_id=hospital.id,
                assignment_id=assignment_id,
                state="PROPOSED",
                resource_code=required_capability(category),
                units=1,
                expires_at=utc_now() + timedelta(minutes=7),
            )
            session.add_all([assignment, reservation])
            ambulance.status = "ASSIGNED"
            ambulance.current_assignment_id = assignment_id
            ambulance.version += 1
            incident.active_assignment_id = assignment_id
            incident.active_reservation_id = reservation_id
            incident.status = "DISPATCHED"
            incident.version += 1
            plan.selected_candidate_id = candidate_id
            await self._create_initial_routes(session, incident, assignment, ambulance, hospital)
            await self._create_priority_requests(session, incident, assignment)
            await self._append_decision(
                session,
                incident,
                "DISPATCH_DECISION",
                candidate,
                "APPROVED",
                reason_code,
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "ambulance_dispatched",
                {
                    "assignment_id": assignment_id,
                    "ambulance_code": ambulance.code,
                    "reservation_id": reservation_id,
                    "hospital_code": hospital.code,
                    "hospital_acceptance_required_before_transport": True,
                },
                actor,
            )
            return {
                "incident_id": incident.id,
                "incident_version": incident.version,
                "assignment": self._assignment(assignment),
                "reservation": self._reservation(reservation),
                "atomic_commit": True,
            }

    async def create_manual_assignment(
        self,
        incident_id: str,
        *,
        expected_incident_version: int,
        ambulance_id: str,
        ambulance_version: int,
        hospital_id: str,
        hospital_version: int,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_incident_version)
            if incident.status != "AWAITING_DISPATCH" or incident.active_assignment_id:
                raise ApplicationError(
                    "MANUAL_ASSIGNMENT_NOT_ALLOWED",
                    "Manual assignment requires an unassigned incident awaiting dispatch.",
                )
            await self._guard_no_active_assignment(session, incident_id=incident.id)
            ambulance = await session.get(AmbulanceRecord, ambulance_id, with_for_update=True)
            hospital = await session.get(HospitalRecord, hospital_id, with_for_update=True)
            if ambulance is None or hospital is None:
                raise ApplicationError(
                    "RESOURCE_NOT_FOUND",
                    "The selected fictional ambulance or hospital does not exist.",
                    status_code=404,
                )
            if ambulance.version != ambulance_version:
                raise version_conflict(ambulance.version)
            if hospital.version != hospital_version:
                raise version_conflict(hospital.version)
            await self._guard_no_active_assignment(session, ambulance_id=ambulance.id)
            if incident.scene_latitude is None or incident.scene_longitude is None:
                raise ApplicationError(
                    "SCENE_NOT_CONFIRMED", "A confirmed fictional scene is required."
                )
            context = AllocationContext(
                plan_id=str(uuid.uuid4()),
                scene_latitude=incident.scene_latitude,
                scene_longitude=incident.scene_longitude,
                category=str(
                    (incident.confirmed_intake or {}).get("category", "GENERAL_EMERGENCY")
                ),
                urgency=str((incident.confirmed_intake or {}).get("urgency", "UNKNOWN")),
            )
            candidate = build_candidates(context, [ambulance], [hospital])[0]
            if not candidate["feasible"]:
                raise ApplicationError(
                    "MANUAL_ASSIGNMENT_POLICY_REJECTED",
                    "The manual pair violates deterministic feasibility policy.",
                    status_code=422,
                    extra={"exclusion_codes": candidate["exclusion_codes"]},
                )
            assignment_id = str(uuid.uuid4())
            reservation_id = str(uuid.uuid4())
            assignment = AssignmentRecord(
                id=assignment_id,
                incident_id=incident.id,
                ambulance_id=ambulance.id,
                hospital_id=hospital.id,
                state="DISPATCHED",
            )
            reservation = ReservationRecord(
                id=reservation_id,
                incident_id=incident.id,
                hospital_id=hospital.id,
                assignment_id=assignment.id,
                state="PROPOSED",
                resource_code=required_capability(context.category),
                units=1,
                expires_at=utc_now() + timedelta(minutes=7),
            )
            session.add_all([assignment, reservation])
            ambulance.status = "ASSIGNED"
            ambulance.current_assignment_id = assignment.id
            ambulance.version += 1
            incident.active_assignment_id = assignment.id
            incident.active_reservation_id = reservation.id
            incident.status = "DISPATCHED"
            incident.version += 1
            await self._create_initial_routes(session, incident, assignment, ambulance, hospital)
            await self._create_priority_requests(session, incident, assignment)
            await self._append_decision(
                session,
                incident,
                "MANUAL_ASSIGNMENT",
                candidate,
                "APPROVED",
                reason_code,
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "manual_assignment_committed",
                {
                    "assignment_id": assignment.id,
                    "ambulance_code": ambulance.code,
                    "reservation_id": reservation.id,
                    "hospital_code": hospital.code,
                    "reason_code": reason_code,
                    "policy_validated": True,
                },
                actor,
            )
            return {
                "incident_id": incident.id,
                "incident_version": incident.version,
                "assignment": self._assignment(assignment),
                "reservation": self._reservation(reservation),
                "atomic_commit": True,
                "manual_override": True,
                "policy_candidate": candidate,
            }

    async def resources(self) -> dict[str, Any]:
        async with self.database.sessions() as session:
            ambulances = list(
                (
                    await session.scalars(select(AmbulanceRecord).order_by(AmbulanceRecord.code))
                ).all()
            )
            hospitals = list(
                (await session.scalars(select(HospitalRecord).order_by(HospitalRecord.code))).all()
            )
            return {
                "ambulances": [self._ambulance(item) for item in ambulances],
                "hospitals": [self._hospital(item) for item in hospitals],
                "fictional": True,
            }

    async def hospital_offers(
        self, *, state: str | None = None, hospital_code: str | None = None
    ) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            statement = (
                select(ReservationRecord, HospitalRecord, IncidentRecord, AssignmentRecord)
                .join(HospitalRecord, HospitalRecord.id == ReservationRecord.hospital_id)
                .join(IncidentRecord, IncidentRecord.id == ReservationRecord.incident_id)
                .join(AssignmentRecord, AssignmentRecord.id == ReservationRecord.assignment_id)
                .order_by(ReservationRecord.created_at.desc())
            )
            if state:
                normalized = "PROPOSED" if state.lower() == "pending" else state.upper()
                statement = statement.where(ReservationRecord.state == normalized)
            if hospital_code:
                statement = statement.where(HospitalRecord.code == hospital_code)
            rows = (await session.execute(statement)).all()
            return [
                {
                    **self._reservation(reservation),
                    "hospital": self._hospital(hospital),
                    "incident": {
                        "id": incident.id,
                        "public_reference": incident.public_reference,
                        "category": (incident.confirmed_intake or {}).get("category"),
                        "urgency": (incident.confirmed_intake or {}).get("urgency"),
                        "location_area": (incident.confirmed_intake or {})
                        .get("location", {})
                        .get("label"),
                    },
                    "assignment_state": assignment.state,
                    "privacy_minimized": True,
                }
                for reservation, hospital, incident, assignment in rows
            ]

    async def create_destination_offer(
        self,
        incident_id: str,
        *,
        expected_incident_version: int,
        assignment_id: str,
        assignment_version: int,
        hospital_id: str,
        hospital_version: int,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_incident_version)
            assignment = await session.get(AssignmentRecord, assignment_id, with_for_update=True)
            if assignment is None or assignment.incident_id != incident.id:
                raise not_found("assignment")
            if assignment.version != assignment_version:
                raise version_conflict(assignment.version)
            if assignment.state not in {
                "DISPATCHED",
                "EN_ROUTE_SCENE",
                "AT_SCENE",
                "TRANSPORTING",
                "MANUAL_INTERVENTION",
            }:
                raise ApplicationError(
                    "DESTINATION_CHANGE_NOT_ALLOWED",
                    f"A destination offer is not allowed from {assignment.state}.",
                )
            hospital = await session.get(HospitalRecord, hospital_id, with_for_update=True)
            if hospital is None:
                raise not_found("hospital")
            if hospital.version != hospital_version:
                raise version_conflict(hospital.version)
            category = str((incident.confirmed_intake or {}).get("category", "GENERAL_EMERGENCY"))
            missing = required_capabilities(category) - set(hospital.capabilities)
            consumed = hospital.unavailable_units + hospital.held_units + hospital.reserved_units
            exclusion_codes: list[str] = []
            if hospital.status != "OPERATING":
                exclusion_codes.append("HOSPITAL_NOT_OPERATING")
            if missing:
                exclusion_codes.append("REQUIRED_SIMULATED_CAPABILITY_MISSING")
            if consumed >= hospital.total_units:
                exclusion_codes.append("SIMULATED_CAPACITY_UNAVAILABLE")
            if assignment.hospital_id == hospital.id:
                exclusion_codes.append("DESTINATION_UNCHANGED")
            duplicate = await session.scalar(
                select(ReservationRecord).where(
                    ReservationRecord.assignment_id == assignment.id,
                    ReservationRecord.hospital_id == hospital.id,
                    ReservationRecord.state.in_(["PROPOSED", "HELD", "ACCEPTED"]),
                )
            )
            if duplicate is not None:
                exclusion_codes.append("ACTIVE_DESTINATION_OFFER_EXISTS")
            if exclusion_codes:
                raise ApplicationError(
                    "DESTINATION_OFFER_POLICY_REJECTED",
                    "The proposed destination violates deterministic feasibility policy.",
                    status_code=422,
                    extra={
                        "exclusion_codes": exclusion_codes,
                        "missing_capabilities": sorted(missing),
                    },
                )
            reservation = ReservationRecord(
                id=str(uuid.uuid4()),
                incident_id=incident.id,
                hospital_id=hospital.id,
                assignment_id=assignment.id,
                state="PROPOSED",
                resource_code=required_capability(category),
                units=1,
                expires_at=utc_now() + timedelta(minutes=7),
                reason_code=reason_code,
            )
            session.add(reservation)
            incident.version += 1
            await self._append_event(
                session,
                incident,
                "replacement_destination_offered",
                {
                    "assignment_id": assignment.id,
                    "reservation_id": reservation.id,
                    "hospital_code": hospital.code,
                    "reason_code": reason_code,
                    "requires_hospital_acceptance": True,
                    "requires_dispatcher_destination_decision": True,
                },
                actor,
            )
            return self._reservation(reservation) | {
                "incident_version": incident.version,
                "hospital_code": hospital.code,
            }

    async def decide_destination(
        self,
        incident_id: str,
        *,
        expected_incident_version: int,
        assignment_id: str,
        assignment_version: int,
        replacement_reservation_id: str,
        reservation_version: int,
        decision: str,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_incident_version)
            assignment = await session.get(AssignmentRecord, assignment_id, with_for_update=True)
            replacement = await session.get(
                ReservationRecord, replacement_reservation_id, with_for_update=True
            )
            if assignment is None or assignment.incident_id != incident.id:
                raise not_found("assignment")
            if replacement is None or replacement.incident_id != incident.id:
                raise not_found("hospital_reservation")
            if replacement.assignment_id != assignment.id:
                raise ApplicationError(
                    "DESTINATION_RESERVATION_MISBOUND",
                    "The replacement reservation belongs to another assignment.",
                )
            if assignment.version != assignment_version:
                raise version_conflict(assignment.version)
            if replacement.version != reservation_version:
                raise version_conflict(replacement.version)
            replacement_hospital = await session.get(
                HospitalRecord, replacement.hospital_id, with_for_update=True
            )
            assert replacement_hospital is not None
            if decision == "decline":
                if replacement.state == "HELD":
                    replacement_hospital.held_units = max(
                        0, replacement_hospital.held_units - replacement.units
                    )
                elif replacement.state == "ACCEPTED":
                    replacement_hospital.reserved_units = max(
                        0, replacement_hospital.reserved_units - replacement.units
                    )
                replacement_hospital.version += 1
                replacement.state = "RELEASED"
                replacement.reason_code = reason_code
                replacement.released_at = utc_now()
                replacement.version += 1
                incident.version += 1
                await self._append_decision(
                    session,
                    incident,
                    "DESTINATION_DECISION",
                    {"replacement_reservation_id": replacement.id},
                    "DECLINED",
                    reason_code,
                    actor,
                    "dispatcher",
                )
                await self._append_event(
                    session,
                    incident,
                    "replacement_destination_declined",
                    {"reservation_id": replacement.id, "reason_code": reason_code},
                    actor,
                )
                return {
                    "decision": "declined",
                    "incident_version": incident.version,
                    "reservation": self._reservation(replacement),
                }
            if replacement.state != "ACCEPTED":
                raise ApplicationError(
                    "ACCEPTED_REPLACEMENT_REQUIRED",
                    "Dispatcher approval requires an already accepted replacement reservation.",
                )
            old_reservation = (
                await session.get(
                    ReservationRecord, incident.active_reservation_id, with_for_update=True
                )
                if incident.active_reservation_id
                else None
            )
            if old_reservation and old_reservation.id != replacement.id:
                old_hospital = await session.get(
                    HospitalRecord, old_reservation.hospital_id, with_for_update=True
                )
                assert old_hospital is not None
                if old_reservation.state == "HELD":
                    old_hospital.held_units = max(
                        0, old_hospital.held_units - old_reservation.units
                    )
                elif old_reservation.state == "ACCEPTED":
                    old_hospital.reserved_units = max(
                        0, old_hospital.reserved_units - old_reservation.units
                    )
                old_hospital.version += 1
                old_reservation.state = "RELEASED"
                old_reservation.reason_code = "DESTINATION_REPLACED"
                old_reservation.released_at = utc_now()
                old_reservation.version += 1
            assignment.hospital_id = replacement.hospital_id
            assignment.version += 1
            incident.active_reservation_id = replacement.id
            if incident.status == "MANUAL_INTERVENTION":
                incident.status = {
                    "AT_SCENE": "AT_SCENE",
                    "TRANSPORTING": "TRANSPORTING",
                }.get(assignment.state, "DISPATCHED")
            incident.version += 1
            route = await session.scalar(
                select(RoutePlanRecord)
                .where(RoutePlanRecord.assignment_id == assignment.id, RoutePlanRecord.leg == "B")
                .with_for_update()
            )
            if route is not None:
                assert incident.scene_latitude is not None
                assert incident.scene_longitude is not None
                distance_km = haversine_km(
                    incident.scene_latitude,
                    incident.scene_longitude,
                    replacement_hospital.latitude,
                    replacement_hospital.longitude,
                )
                route.version += 1
                route.provider = "GEODESIC_DEMO_FALLBACK"
                route.geometry = {
                    "type": "LineString",
                    "coordinates": [
                        [incident.scene_longitude, incident.scene_latitude],
                        [replacement_hospital.longitude, replacement_hospital.latitude],
                    ],
                }
                route.distance_m = int(distance_km * 1_000)
                route.duration_s = int((distance_km / 27.0) * 3_600 + 90)
                route.stale = False
                route.reason = "DESTINATION_REPLACED"
                route.network_hash = "synthetic-geodesic-fallback-v1"
                route.updated_at = utc_now()
            await self._append_decision(
                session,
                incident,
                "DESTINATION_DECISION",
                {
                    "replacement_reservation_id": replacement.id,
                    "hospital_id": replacement.hospital_id,
                },
                "APPROVED",
                reason_code,
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "replacement_destination_approved",
                {
                    "assignment_id": assignment.id,
                    "reservation_id": replacement.id,
                    "hospital_code": replacement_hospital.code,
                    "route_b_version": route.version if route else None,
                    "reason_code": reason_code,
                },
                actor,
            )
            return {
                "decision": "approved",
                "incident_version": incident.version,
                "assignment": self._assignment(assignment),
                "reservation": self._reservation(replacement),
                "route_b": self._route(route) if route else None,
            }

    async def hospital_offer(self, reservation_id: str) -> dict[str, Any]:
        offers = await self.hospital_offers()
        for offer in offers:
            if offer["id"] == reservation_id:
                async with self.database.sessions() as session:
                    items = list(
                        (
                            await session.scalars(
                                select(HospitalChecklistItemRecord)
                                .where(HospitalChecklistItemRecord.reservation_id == reservation_id)
                                .order_by(HospitalChecklistItemRecord.item_code)
                            )
                        ).all()
                    )
                return offer | {
                    "checklist_items": [self._hospital_checklist_item(item) for item in items]
                }
        raise not_found("hospital_offer")

    async def update_hospital_checklist_item(
        self,
        item_id: str,
        *,
        expected_version: int,
        acknowledged: bool,
        reason_code: str,
        actor: str,
        hospital_code: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            item = await session.get(HospitalChecklistItemRecord, item_id, with_for_update=True)
            if item is None:
                raise not_found("hospital_checklist_item")
            hospital = await session.get(HospitalRecord, item.hospital_id)
            assert hospital is not None
            if hospital.code != hospital_code:
                raise ApplicationError(
                    "HOSPITAL_SCOPE_FORBIDDEN",
                    "The checklist item belongs to another hospital scope.",
                    status_code=403,
                )
            if item.version != expected_version:
                raise version_conflict(item.version)
            reservation = await session.get(ReservationRecord, item.reservation_id)
            assert reservation is not None
            if reservation.state != "ACCEPTED":
                raise ApplicationError(
                    "ACCEPTED_RESERVATION_REQUIRED",
                    "Readiness checklist updates require an accepted reservation.",
                )
            incident = await self._locked_incident(session, reservation.incident_id)
            item.acknowledged = acknowledged
            item.reason_code = reason_code
            item.acknowledged_by = actor if acknowledged else None
            item.acknowledged_at = utc_now() if acknowledged else None
            item.version += 1
            await self._append_event(
                session,
                incident,
                "hospital_readiness_item_updated",
                {
                    "checklist_item_id": item.id,
                    "item_code": item.item_code,
                    "acknowledged": item.acknowledged,
                    "reason_code": reason_code,
                },
                actor,
                aggregate_type="hospital_checklist_item",
                aggregate_id=item.id,
                aggregate_sequence=item.version,
            )
            return self._hospital_checklist_item(item)

    async def hold_offer(
        self,
        reservation_id: str,
        *,
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions() as session:
            reservation = await session.get(ReservationRecord, reservation_id, with_for_update=True)
            if reservation is None:
                raise not_found("hospital_offer")
            if reservation.version != expected_version:
                raise version_conflict(reservation.version)
            incident = await self._locked_incident(session, reservation.incident_id)
            hospital = await session.get(
                HospitalRecord, reservation.hospital_id, with_for_update=True
            )
            assert hospital is not None
            if reservation.state != "PROPOSED":
                raise ApplicationError("OFFER_STATE_CONFLICT", "Only a proposed offer can be held.")
            if _as_utc(reservation.expires_at) <= utc_now():
                reservation.state = "EXPIRED"
                reservation.version += 1
                await self._append_event(
                    session,
                    incident,
                    "hospital_offer_expired",
                    {"reservation_id": reservation.id},
                    "system:reservation-ttl",
                    aggregate_type="hospital_reservation",
                    aggregate_id=reservation.id,
                    aggregate_sequence=reservation.version,
                )
                await session.commit()
                raise ApplicationError("OFFER_EXPIRED", "The capacity offer has expired.")
            consumed = hospital.unavailable_units + hospital.held_units + hospital.reserved_units
            if consumed + reservation.units > hospital.total_units:
                raise ApplicationError(
                    "SIMULATED_CAPACITY_UNAVAILABLE", "No simulated unit remains for this hold."
                )
            hospital.held_units += reservation.units
            hospital.version += 1
            reservation.state = "HELD"
            reservation.held_at = utc_now()
            reservation.version += 1
            await self._append_event(
                session,
                incident,
                "hospital_offer_held",
                {"reservation_id": reservation.id, "hospital_id": hospital.id},
                actor,
                aggregate_type="hospital_reservation",
                aggregate_id=reservation.id,
                aggregate_sequence=reservation.version,
            )
            result = self._reservation(reservation)
            await session.commit()
            return result

    async def accept_offer(
        self,
        reservation_id: str,
        *,
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions() as session:
            reservation = await session.get(ReservationRecord, reservation_id, with_for_update=True)
            if reservation is None:
                raise not_found("hospital_offer")
            if reservation.version != expected_version:
                raise version_conflict(reservation.version)
            incident = await self._locked_incident(session, reservation.incident_id)
            hospital = await session.get(
                HospitalRecord, reservation.hospital_id, with_for_update=True
            )
            assert hospital is not None
            if reservation.state != "HELD":
                raise ApplicationError(
                    "HOLD_REQUIRED", "Accept is allowed only after a valid hold."
                )
            if _as_utc(reservation.expires_at) <= utc_now():
                hospital.held_units = max(0, hospital.held_units - reservation.units)
                hospital.version += 1
                reservation.state = "EXPIRED"
                reservation.version += 1
                await self._append_event(
                    session,
                    incident,
                    "hospital_hold_expired",
                    {
                        "reservation_id": reservation.id,
                        "released_units": reservation.units,
                    },
                    "system:reservation-ttl",
                    aggregate_type="hospital_reservation",
                    aggregate_id=reservation.id,
                    aggregate_sequence=reservation.version,
                )
                await session.commit()
                raise ApplicationError("OFFER_EXPIRED", "The held offer expired before acceptance.")
            hospital.held_units -= reservation.units
            hospital.reserved_units += reservation.units
            hospital.version += 1
            reservation.state = "ACCEPTED"
            reservation.accepted_at = utc_now()
            reservation.version += 1
            for item_code in (
                "SIMULATED_CAPACITY_CONFIRMED",
                "PREALERT_CHANNEL_READY",
                "HANDOFF_AREA_READY",
            ):
                session.add(
                    HospitalChecklistItemRecord(
                        id=str(uuid.uuid4()),
                        reservation_id=reservation.id,
                        hospital_id=hospital.id,
                        item_code=item_code,
                        acknowledged=item_code == "SIMULATED_CAPACITY_CONFIRMED",
                        reason_code=(
                            "CAPACITY_ACCEPTANCE_RECORDED"
                            if item_code == "SIMULATED_CAPACITY_CONFIRMED"
                            else None
                        ),
                        acknowledged_by=(
                            actor if item_code == "SIMULATED_CAPACITY_CONFIRMED" else None
                        ),
                        acknowledged_at=(
                            utc_now() if item_code == "SIMULATED_CAPACITY_CONFIRMED" else None
                        ),
                    )
                )
            await self._append_event(
                session,
                incident,
                "hospital_reservation_accepted",
                {
                    "reservation_id": reservation.id,
                    "hospital_id": hospital.id,
                    "resource_code": reservation.resource_code,
                },
                actor,
                aggregate_type="hospital_reservation",
                aggregate_id=reservation.id,
                aggregate_sequence=reservation.version,
            )
            result = self._reservation(reservation)
            await session.commit()
            return result

    async def reject_or_withdraw_offer(
        self,
        reservation_id: str,
        *,
        expected_version: int,
        reason_code: str,
        actor: str,
        withdrawal: bool = False,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            reservation = await session.get(ReservationRecord, reservation_id, with_for_update=True)
            if reservation is None:
                raise not_found("hospital_reservation")
            if reservation.version != expected_version:
                raise version_conflict(reservation.version)
            incident = await self._locked_incident(session, reservation.incident_id)
            hospital = await session.get(
                HospitalRecord, reservation.hospital_id, with_for_update=True
            )
            assert hospital is not None
            if reservation.state in {"RELEASED", "REJECTED", "WITHDRAWN", "EXPIRED"}:
                raise ApplicationError(
                    "RESERVATION_TERMINAL", "The reservation is already terminal."
                )
            if reservation.state == "HELD":
                hospital.held_units = max(0, hospital.held_units - reservation.units)
            elif reservation.state == "ACCEPTED":
                hospital.reserved_units = max(0, hospital.reserved_units - reservation.units)
            hospital.version += 1
            reservation.state = "WITHDRAWN" if withdrawal else "REJECTED"
            reservation.reason_code = reason_code
            reservation.version += 1
            incident.status = "MANUAL_INTERVENTION"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                "hospital_reservation_withdrawn" if withdrawal else "hospital_offer_rejected",
                {
                    "reservation_id": reservation.id,
                    "reason_code": reason_code,
                    "manual_destination_review_required": withdrawal,
                },
                actor,
                aggregate_type="hospital_reservation",
                aggregate_id=reservation.id,
                aggregate_sequence=reservation.version,
            )
            return self._reservation(reservation)

    async def release_reservation(
        self,
        reservation_id: str,
        *,
        expected_version: int,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            reservation = await session.get(ReservationRecord, reservation_id, with_for_update=True)
            if reservation is None:
                raise not_found("hospital_reservation")
            if reservation.version != expected_version:
                raise version_conflict(reservation.version)
            if reservation.state in {"REJECTED", "WITHDRAWN", "EXPIRED"}:
                raise ApplicationError(
                    "RESERVATION_TERMINAL",
                    "A rejected, withdrawn, or expired reservation cannot be released.",
                )
            incident = await self._locked_incident(session, reservation.incident_id)
            if reservation.state != "RELEASED":
                hospital = await session.get(
                    HospitalRecord, reservation.hospital_id, with_for_update=True
                )
                assert hospital is not None
                if reservation.state == "HELD":
                    hospital.held_units = max(0, hospital.held_units - reservation.units)
                elif reservation.state == "ACCEPTED":
                    hospital.reserved_units = max(0, hospital.reserved_units - reservation.units)
                hospital.version += 1
                reservation.state = "RELEASED"
                reservation.reason_code = reason_code
                reservation.released_at = utc_now()
                reservation.version += 1
                if incident.active_reservation_id == reservation.id:
                    incident.active_reservation_id = None
                    incident.version += 1
                await self._append_event(
                    session,
                    incident,
                    "hospital_reservation_released",
                    {"reservation_id": reservation.id, "reason_code": reason_code},
                    actor,
                    aggregate_type="hospital_reservation",
                    aggregate_id=reservation.id,
                    aggregate_sequence=reservation.version,
                )
            return self._reservation(reservation)

    async def acknowledge_prealert(
        self,
        reservation_id: str,
        *,
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            reservation = await session.get(ReservationRecord, reservation_id, with_for_update=True)
            if reservation is None:
                raise not_found("hospital_reservation")
            if reservation.version != expected_version:
                raise version_conflict(reservation.version)
            if reservation.state != "ACCEPTED":
                raise ApplicationError(
                    "ACCEPTED_RESERVATION_REQUIRED",
                    "The pre-alert can be acknowledged only for an accepted reservation.",
                )
            incident = await self._locked_incident(session, reservation.incident_id)
            reservation.version += 1
            await self._append_event(
                session,
                incident,
                "hospital_prealert_acknowledged",
                {"reservation_id": reservation.id, "checklist_version": "readiness-v1"},
                actor,
                aggregate_type="hospital_reservation",
                aggregate_id=reservation.id,
                aggregate_sequence=reservation.version,
            )
            return self._reservation(reservation) | {"prealert_acknowledged": True}

    async def crew_mission(
        self, *, assignment_id: str | None = None, ambulance_code: str | None = None
    ) -> dict[str, Any] | None:
        async with self.database.sessions() as session:
            statement = (
                select(AssignmentRecord, IncidentRecord, AmbulanceRecord, HospitalRecord)
                .join(IncidentRecord, IncidentRecord.id == AssignmentRecord.incident_id)
                .join(AmbulanceRecord, AmbulanceRecord.id == AssignmentRecord.ambulance_id)
                .join(HospitalRecord, HospitalRecord.id == AssignmentRecord.hospital_id)
                .where(AssignmentRecord.state.not_in(["RELEASED", "CANCELLED", "HANDOFF_COMPLETE"]))
                .order_by(AssignmentRecord.created_at.desc())
            )
            if assignment_id:
                statement = statement.where(AssignmentRecord.id == assignment_id)
            if ambulance_code:
                statement = statement.where(AmbulanceRecord.code == ambulance_code)
            row = (await session.execute(statement.limit(1))).first()
            if row is None:
                return None
            assignment, incident, ambulance, hospital = row
            routes = list(
                (
                    await session.scalars(
                        select(RoutePlanRecord)
                        .where(RoutePlanRecord.assignment_id == assignment.id)
                        .order_by(RoutePlanRecord.leg)
                    )
                ).all()
            )
            reservation = await session.scalar(
                select(ReservationRecord).where(ReservationRecord.assignment_id == assignment.id)
            )
            return {
                "assignment": self._assignment(assignment),
                "incident": {
                    "id": incident.id,
                    "public_reference": incident.public_reference,
                    "urgency": (incident.confirmed_intake or {}).get("urgency"),
                    "category": (incident.confirmed_intake or {}).get("category"),
                    "scene": (incident.confirmed_intake or {}).get("location"),
                    "medical_disclaimer": (
                        "Simulation category only; follow approved human protocols."
                    ),
                },
                "ambulance": self._ambulance(ambulance),
                "hospital": self._hospital(hospital),
                "reservation_state": reservation.state if reservation else None,
                "routes": [self._route(route) for route in routes],
            }

    async def assignment_action(
        self,
        assignment_id: str,
        *,
        action: str,
        expected_version: int,
        actor: str,
        reason_code: str | None = None,
    ) -> dict[str, Any]:
        transitions: dict[str, tuple[set[str], str, str]] = {
            "acknowledge": ({"DISPATCHED"}, "EN_ROUTE_SCENE", "dispatch_acknowledged"),
            "arrived-scene": ({"EN_ROUTE_SCENE", "DISPATCHED"}, "AT_SCENE", "arrived_scene"),
            "pickup-complete": ({"AT_SCENE"}, "TRANSPORTING", "pickup_completed"),
            "arrived-hospital": (
                {"TRANSPORTING"},
                "ARRIVED_HOSPITAL",
                "arrived_hospital",
            ),
            "confirm-handoff": (
                {"ARRIVED_HOSPITAL"},
                "HANDOFF_COMPLETE",
                "handoff_confirmed",
            ),
            "report-problem": (
                {"DISPATCHED", "EN_ROUTE_SCENE", "AT_SCENE", "TRANSPORTING"},
                "MANUAL_INTERVENTION",
                "crew_problem_reported",
            ),
        }
        if action not in transitions:
            raise ApplicationError(
                "UNKNOWN_ASSIGNMENT_ACTION", "Unsupported assignment action.", status_code=422
            )
        allowed_states, target, event_type = transitions[action]
        async with self.database.sessions.begin() as session:
            assignment = await session.get(AssignmentRecord, assignment_id, with_for_update=True)
            if assignment is None:
                raise not_found("assignment")
            if assignment.version != expected_version:
                raise version_conflict(assignment.version)
            if assignment.state not in allowed_states:
                raise ApplicationError(
                    "ASSIGNMENT_STATE_CONFLICT",
                    f"Action {action} is not allowed from {assignment.state}.",
                )
            incident = await self._locked_incident(session, assignment.incident_id)
            reservation = await session.scalar(
                select(ReservationRecord)
                .where(ReservationRecord.assignment_id == assignment.id)
                .with_for_update()
            )
            if action == "pickup-complete" and (
                reservation is None or reservation.state != "ACCEPTED"
            ):
                raise ApplicationError(
                    "DESTINATION_NOT_ACCEPTED",
                    "Transport cannot start until a simulated destination is accepted.",
                )
            if action == "report-problem" and not reason_code:
                raise ApplicationError(
                    "PROBLEM_REASON_REQUIRED",
                    "A stable problem reason code is required.",
                    status_code=422,
                )
            now = utc_now()
            assignment.state = target
            assignment.version += 1
            if action == "acknowledge":
                assignment.acknowledged_at = now
            elif action == "arrived-scene":
                assignment.arrived_scene_at = now
                incident.status = "AT_SCENE"
            elif action == "pickup-complete":
                assignment.pickup_at = now
                incident.status = "TRANSPORTING"
            elif action == "arrived-hospital":
                assignment.arrived_hospital_at = now
                incident.status = "ARRIVED_HOSPITAL"
            elif action == "confirm-handoff":
                assignment.handoff_at = now
                incident.status = "HANDOFF_COMPLETE"
            elif action == "report-problem":
                assignment.problem_code = reason_code
                incident.status = "MANUAL_INTERVENTION"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                event_type,
                {
                    "assignment_id": assignment.id,
                    "state": assignment.state,
                    "reason_code": reason_code,
                    "human_action_required": True,
                },
                actor,
                aggregate_type="assignment",
                aggregate_id=assignment.id,
                aggregate_sequence=assignment.version,
            )
            return self._assignment(assignment) | {"incident_status": incident.status}

    async def update_telemetry(
        self,
        assignment_id: str,
        *,
        latitude: float,
        longitude: float,
        speed_kmh: float,
        actor: str,
    ) -> dict[str, Any]:
        if not (
            _MUMBAI_BOUNDS["min_lat"] <= latitude <= _MUMBAI_BOUNDS["max_lat"]
            and _MUMBAI_BOUNDS["min_lon"] <= longitude <= _MUMBAI_BOUNDS["max_lon"]
            and 0 <= speed_kmh <= 160
        ):
            raise ApplicationError(
                "INVALID_SIMULATED_TELEMETRY",
                "Telemetry is outside configured bounds.",
                status_code=422,
            )
        async with self.database.sessions.begin() as session:
            assignment = await session.get(AssignmentRecord, assignment_id)
            if assignment is None:
                raise not_found("assignment")
            ambulance = await session.get(
                AmbulanceRecord, assignment.ambulance_id, with_for_update=True
            )
            assert ambulance is not None
            incident = await self._locked_incident(session, assignment.incident_id)
            ambulance.latitude = latitude
            ambulance.longitude = longitude
            ambulance.telemetry_at = utc_now()
            ambulance.version += 1
            await self._append_event(
                session,
                incident,
                "simulated_vehicle_telemetry_updated",
                {
                    "assignment_id": assignment.id,
                    "latitude": latitude,
                    "longitude": longitude,
                    "speed_kmh": speed_kmh,
                    "source": "SIMULATOR",
                },
                actor,
                aggregate_type="ambulance",
                aggregate_id=ambulance.id,
                aggregate_sequence=ambulance.version,
            )
            return self._ambulance(ambulance)

    async def release_assignment(
        self,
        assignment_id: str,
        *,
        expected_version: int,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            assignment = await session.get(AssignmentRecord, assignment_id, with_for_update=True)
            if assignment is None:
                raise not_found("assignment")
            if assignment.version != expected_version:
                raise version_conflict(assignment.version)
            if assignment.state in {"CANCELLED", "HANDOFF_COMPLETE"}:
                raise ApplicationError(
                    "ASSIGNMENT_RELEASE_NOT_ALLOWED",
                    f"Assignment release is not allowed from {assignment.state}.",
                )
            incident = await self._locked_incident(session, assignment.incident_id)
            if assignment.state != "RELEASED":
                ambulance = await session.get(
                    AmbulanceRecord, assignment.ambulance_id, with_for_update=True
                )
                assert ambulance is not None
                ambulance.status = "AVAILABLE"
                ambulance.current_assignment_id = None
                ambulance.version += 1
                reservation = await session.scalar(
                    select(ReservationRecord)
                    .where(ReservationRecord.assignment_id == assignment.id)
                    .with_for_update()
                )
                if reservation and reservation.state not in {
                    "RELEASED",
                    "REJECTED",
                    "WITHDRAWN",
                    "EXPIRED",
                }:
                    hospital = await session.get(
                        HospitalRecord, reservation.hospital_id, with_for_update=True
                    )
                    assert hospital is not None
                    if reservation.state == "HELD":
                        hospital.held_units = max(0, hospital.held_units - reservation.units)
                    elif reservation.state == "ACCEPTED":
                        hospital.reserved_units = max(
                            0, hospital.reserved_units - reservation.units
                        )
                    hospital.version += 1
                    reservation.state = "RELEASED"
                    reservation.reason_code = reason_code
                    reservation.released_at = utc_now()
                    reservation.version += 1
                assignment.state = "RELEASED"
                assignment.released_at = utc_now()
                assignment.version += 1
                incident.active_assignment_id = None
                incident.active_reservation_id = None
                if incident.status not in {"CANCELLED", "CLOSED"}:
                    incident.status = "MANUAL_INTERVENTION"
                incident.version += 1
                requests = list(
                    (
                        await session.scalars(
                            select(PriorityRequestRecord)
                            .where(
                                PriorityRequestRecord.assignment_id == assignment.id,
                                PriorityRequestRecord.state.in_(["REQUESTED", "GRANTED"]),
                            )
                            .with_for_update()
                        )
                    ).all()
                )
                for priority in requests:
                    priority.state = "RESTORED"
                    priority.restored_at = utc_now()
                await self._append_event(
                    session,
                    incident,
                    "assignment_released",
                    {
                        "assignment_id": assignment.id,
                        "reason_code": reason_code,
                        "priority_requests_restored": len(requests),
                    },
                    actor,
                    aggregate_type="assignment",
                    aggregate_id=assignment.id,
                    aggregate_sequence=assignment.version,
                )
            return self._assignment(assignment) | {"incident_status": incident.status}

    async def incident_routes(self, incident_id: str) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            if await session.get(IncidentRecord, incident_id) is None:
                raise not_found("incident")
            routes = list(
                (
                    await session.scalars(
                        select(RoutePlanRecord)
                        .where(RoutePlanRecord.incident_id == incident_id)
                        .order_by(RoutePlanRecord.leg)
                    )
                ).all()
            )
            return [self._route(route) for route in routes]

    async def route_scope(self, route_id: str) -> dict[str, str]:
        async with self.database.sessions() as session:
            row = (
                await session.execute(
                    select(RoutePlanRecord, AssignmentRecord, AmbulanceRecord, HospitalRecord)
                    .join(AssignmentRecord, AssignmentRecord.id == RoutePlanRecord.assignment_id)
                    .join(AmbulanceRecord, AmbulanceRecord.id == AssignmentRecord.ambulance_id)
                    .join(HospitalRecord, HospitalRecord.id == AssignmentRecord.hospital_id)
                    .where(RoutePlanRecord.id == route_id)
                )
            ).first()
            if row is None:
                raise not_found("route")
            route, assignment, ambulance, hospital = row
            return {
                "route_id": route.id,
                "assignment_id": assignment.id,
                "ambulance_code": ambulance.code,
                "hospital_code": hospital.code,
            }

    async def replan_route(
        self,
        route_id: str,
        *,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        allowed = {"TELEMETRY_DEVIATION", "ROAD_CLOSURE_SIMULATION", "ETA_DRIFT", "MANUAL_REQUEST"}
        if reason_code not in allowed:
            raise ApplicationError(
                "INVALID_REPLAN_REASON", "Unknown route replan trigger.", status_code=422
            )
        async with self.database.sessions.begin() as session:
            route = await session.get(RoutePlanRecord, route_id, with_for_update=True)
            if route is None:
                raise not_found("route")
            incident = await self._locked_incident(session, route.incident_id)
            route.version += 1
            route.reason = reason_code
            coordinates = route.geometry.get("coordinates", [])
            routed = None
            if self.osrm is not None and isinstance(coordinates, list) and len(coordinates) >= 2:
                first, last = coordinates[0], coordinates[-1]
                if (
                    isinstance(first, list)
                    and isinstance(last, list)
                    and len(first) >= 2
                    and len(last) >= 2
                ):
                    try:
                        routed = await self.osrm.route(
                            Coordinate(latitude=float(first[1]), longitude=float(first[0])),
                            Coordinate(latitude=float(last[1]), longitude=float(last[0])),
                        )
                    except (RoutingAdapterError, TypeError, ValueError):
                        routed = None
            if routed is None:
                route.duration_s = int(route.duration_s * 1.05)
                route.provider = "GEODESIC_DEMO_FALLBACK"
            else:
                route.distance_m = routed.distance_m
                route.duration_s = routed.duration_s
                route.geometry = routed.geometry
                route.provider = routed.provider
                route.network_hash = self.settings.osrm_network_hash
            route.stale = False
            route.updated_at = utc_now()
            await self._append_event(
                session,
                incident,
                "route_replanned",
                {"route_id": route.id, "route_version": route.version, "reason": reason_code},
                actor,
                aggregate_type="route",
                aggregate_id=route.id,
                aggregate_sequence=route.version,
            )
            return self._route(route)

    async def simulation_status(self) -> dict[str, Any]:
        async with self.database.sessions() as session:
            state = await session.get(SystemStateRecord, "simulation")
            if state is None:
                raise ApplicationError(
                    "SIMULATION_UNAVAILABLE", "Simulation state is unavailable.", status_code=503
                )
            active_priority = await session.scalar(
                select(func.count())
                .select_from(PriorityRequestRecord)
                .where(PriorityRequestRecord.state.in_(["REQUESTED", "GRANTED"]))
            )
            return {
                **state.value,
                "seed": self.settings.simulation_seed,
                "active_priority_requests": int(active_priority or 0),
                "mode": "SYNTHETIC_DIGITAL_TWIN",
                "real_signals_connected": False,
                "version": state.version,
            }

    async def emergency_stop_priority(self, *, actor: str, reason_code: str) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            state = await session.get(SystemStateRecord, "simulation", with_for_update=True)
            if state is None:
                raise ApplicationError(
                    "SIMULATION_UNAVAILABLE", "Simulation state is unavailable.", status_code=503
                )
            value = dict(state.value)
            value["priority_enabled"] = False
            value["kill_switch_reason"] = reason_code
            value["kill_switch_actor"] = actor
            value["kill_switch_at"] = _iso(utc_now())
            state.value = value
            state.version += 1
            requests = list(
                (
                    await session.scalars(
                        select(PriorityRequestRecord)
                        .where(PriorityRequestRecord.state.in_(["REQUESTED", "GRANTED"]))
                        .with_for_update()
                    )
                ).all()
            )
            affected_incidents: set[str] = set()
            for request in requests:
                request.state = "RESTORED"
                request.restored_at = utc_now()
                affected_incidents.add(request.incident_id)
            for incident_id in affected_incidents:
                incident = await self._locked_incident(session, incident_id)
                await self._append_event(
                    session,
                    incident,
                    "traffic_priority_emergency_stopped",
                    {"reason_code": reason_code, "restored_request_count": len(requests)},
                    actor,
                )
            return {
                "priority_enabled": False,
                "restored_request_count": len(requests),
                "simulation_only": True,
                "version": state.version,
            }

    async def cancel_incident(
        self,
        incident_id: str,
        *,
        expected_version: int,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status in {"CANCELLED", "CLOSED"}:
                return self._incident_detail(incident)
            await self._compensate_active_resources(session, incident, cancelled=True)
            incident.status = "CANCELLED"
            incident.cancelled_reason = reason_code
            incident.version += 1
            await self._append_decision(
                session,
                incident,
                "INCIDENT_CANCELLATION",
                {"reason_code": reason_code},
                "APPROVED",
                reason_code,
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "incident_cancelled",
                {"reason_code": reason_code, "compensation_complete": True},
                actor,
            )
            return self._incident_detail(incident)

    async def close_incident(
        self,
        incident_id: str,
        *,
        expected_version: int,
        actor: str,
    ) -> dict[str, Any]:
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status != "HANDOFF_COMPLETE":
                raise ApplicationError(
                    "HANDOFF_EVIDENCE_REQUIRED",
                    "A confirmed simulated handoff is required before close.",
                )
            await self._compensate_active_resources(session, incident, cancelled=False)
            incident.status = "CLOSED"
            incident.version += 1
            await self._append_event(
                session,
                incident,
                "incident_closed",
                {"resource_release_complete": True},
                actor,
            )
            return self._incident_detail(incident)

    async def resolve_manual_intervention(
        self,
        incident_id: str,
        *,
        expected_version: int,
        resume_status: str,
        reason_code: str,
        actor: str,
    ) -> dict[str, Any]:
        allowed = {"DISPATCHED", "AT_SCENE", "TRANSPORTING", "AWAITING_DISPATCH"}
        if resume_status not in allowed:
            raise ApplicationError(
                "INVALID_RESUME_STATE", "Resume state is not policy-approved.", status_code=422
            )
        async with self.database.sessions.begin() as session:
            incident = await self._locked_incident(session, incident_id)
            self._expect_version(incident, expected_version)
            if incident.status != "MANUAL_INTERVENTION":
                raise ApplicationError(
                    "MANUAL_GATE_NOT_ACTIVE", "No manual intervention gate is active."
                )
            incident.status = resume_status
            incident.version += 1
            await self._append_decision(
                session,
                incident,
                "MANUAL_INTERVENTION_RESOLUTION",
                {"resume_status": resume_status},
                "RESOLVED",
                reason_code,
                actor,
                "dispatcher",
            )
            await self._append_event(
                session,
                incident,
                "manual_intervention_resolved",
                {"resume_status": resume_status, "reason_code": reason_code},
                actor,
            )
            return self._incident_detail(incident)

    async def create_experiment_run(
        self,
        *,
        experiment_type: str,
        seed: int,
        repetitions: int,
        manifest: dict[str, Any],
    ) -> dict[str, Any]:
        supported = {
            "intake",
            "allocation",
            "routing_priority",
            "orchestration_faults",
            "usability",
        }
        if experiment_type not in supported:
            raise ApplicationError(
                "UNKNOWN_EXPERIMENT_TYPE", "Experiment type is not pre-registered.", status_code=422
            )
        if not 1 <= repetitions <= 10_000:
            raise ApplicationError(
                "INVALID_REPETITION_COUNT",
                "repetitions must be between 1 and 10000.",
                status_code=422,
            )
        frozen_manifest = {
            "schema_version": 1,
            "experiment_type": experiment_type,
            "seed": seed,
            "repetitions": repetitions,
            "user_manifest": manifest,
            "app_version": self.settings.app_version,
            "synthetic_only": True,
        }
        manifest_hash = _hash_json(frozen_manifest)
        metrics = run_synthetic_experiment(experiment_type, seed, repetitions)
        run = ExperimentRunRecord(
            id=str(uuid.uuid4()),
            experiment_type=experiment_type,
            seed=seed,
            repetitions=repetitions,
            status="COMPLETED",
            manifest_hash=manifest_hash,
            metrics=metrics,
            participant_free=True,
            completed_at=utc_now(),
        )
        async with self.database.sessions.begin() as session:
            session.add(run)
        return self._experiment(run)

    async def experiment_run(self, run_id: str) -> dict[str, Any]:
        async with self.database.sessions() as session:
            run = await session.get(ExperimentRunRecord, run_id)
            if run is None:
                raise not_found("experiment_run")
            return self._experiment(run)

    async def list_experiment_runs(self) -> list[dict[str, Any]]:
        async with self.database.sessions() as session:
            runs = list(
                (
                    await session.scalars(
                        select(ExperimentRunRecord).order_by(ExperimentRunRecord.created_at.desc())
                    )
                ).all()
            )
            return [self._experiment(run) for run in runs]

    async def create_research_export(self, run_ids: list[str]) -> dict[str, Any]:
        async with self.database.sessions() as session:
            runs = list(
                (
                    await session.scalars(
                        select(ExperimentRunRecord).where(ExperimentRunRecord.id.in_(run_ids))
                    )
                ).all()
            )
            if len(runs) != len(set(run_ids)):
                raise not_found("experiment_run")
            if not all(run.participant_free for run in runs):
                raise ApplicationError(
                    "ROW_LEVEL_PARTICIPANT_EXPORT_FORBIDDEN",
                    (
                        "Only participant-free synthetic or reviewed aggregate "
                        "results can be exported."
                    ),
                    status_code=403,
                )
            payload = {
                "schema_version": 1,
                "study": self.settings.study_name,
                "participant_free": True,
                "contains_row_level_participant_data": False,
                "runs": [self._experiment(run) for run in runs],
                "generated_at": _iso(utc_now()),
            }
            return payload | {"export_sha256": _hash_json(payload)}

    async def provider_status(self) -> dict[str, Any]:
        readiness = await self.extraction.readiness()
        return {
            "selected_provider": self.settings.intake_llm_provider,
            "allowed_providers": self.settings.intake_llm_allowed_providers,
            "providers": [item.model_dump(mode="json") for item in readiness],
            "automatic_cross_provider_fallback": False,
            "fallback": "deterministic_baseline_only",
            "remote_data_policy": self.settings.remote_data_policy_version,
        }

    async def readiness(self) -> dict[str, Any]:
        database_ready = False
        database_reason: str | None = None
        try:
            async with self.database.sessions() as session:
                await session.scalar(select(func.count()).select_from(SystemStateRecord))
            database_ready = True
        except Exception as exc:  # readiness normalizes details; never expose connection strings
            database_reason = type(exc).__name__.upper()
        provider = await self.provider_status()
        local_asr = self.local_asr.readiness()
        selected = next(
            item
            for item in provider["providers"]
            if item["provider"] == provider["selected_provider"]
        )
        # The API is operational with the deterministic path even if the selected
        # model provider awaits a local secret/model installation.
        return {
            "ready": database_ready,
            "database": {"ready": database_ready, "reason_code": database_reason},
            "selected_provider": selected,
            "deterministic_fallback_ready": True,
            "external_model_required_for_liveness": False,
            "local_asr": {
                "ready": local_asr.ready,
                "reason_code": local_asr.reason_code,
                "local_only": local_asr.local_only,
            },
            "config": self.settings.safe_summary(),
        }

    async def _admit_openai_budget(
        self, session: AsyncSession, requested_microusd: int
    ) -> tuple[bool, str | None]:
        control = await session.get(
            SystemStateRecord, "openai_budget_control", with_for_update=True
        )
        if control is None:
            raise ApplicationError(
                "BUDGET_CONTROL_UNAVAILABLE",
                "The atomic OpenAI budget admission control is unavailable.",
                status_code=503,
            )
        rows = list(
            (
                await session.scalars(
                    select(BudgetLedgerRecord).where(BudgetLedgerRecord.provider == "openai")
                )
            ).all()
        )
        today = datetime.now(UTC).date().isoformat()

        def counted(row: BudgetLedgerRecord) -> int:
            if row.state == "COMMITTED" and row.actual_microusd is not None:
                return row.actual_microusd
            if row.state in {"RESERVED", "USAGE_UNCONFIRMED"}:
                return row.reserved_microusd
            return 0

        project_total = sum(counted(row) for row in rows)
        daily_total = sum(counted(row) for row in rows if row.budget_date == today)
        if daily_total + requested_microusd > self.settings.openai_daily_budget_microusd:
            return False, "DAILY_BUDGET_EXHAUSTED"
        if project_total + requested_microusd > self.settings.openai_project_budget_microusd:
            return False, "PROJECT_BUDGET_EXHAUSTED"
        control.value = {
            **control.value,
            "last_admission_at": _iso(utc_now()),
            "last_reservation_microusd": requested_microusd,
        }
        control.version += 1
        return True, None

    async def _settle_openai_budget(
        self,
        session: AsyncSession,
        ledger_ids: list[str],
        routed: RoutedExtraction,
    ) -> int | None:
        ledgers = list(
            (
                await session.scalars(
                    select(BudgetLedgerRecord)
                    .where(BudgetLedgerRecord.id.in_(ledger_ids))
                    .order_by(BudgetLedgerRecord.attempt_no)
                    .with_for_update()
                )
            ).all()
        )
        if not ledgers:
            return None
        card = LoadedRateCard.load(
            self.settings.openai_rate_card_path,
            self.settings.openai_rate_card_sha256,
        )
        counted_total = 0
        for index, ledger in enumerate(ledgers):
            if index >= len(routed.attempts):
                ledger.state = "RELEASED"
                ledger.actual_microusd = 0
                ledger.settled_at = utc_now()
                continue
            usage = routed.attempts[index].usage
            total_tokens = sum(usage.model_dump().values())
            if total_tokens == 0:
                # A network attempt with absent usage may still be billable. Keep
                # its full reservation for a named provider-usage reconciliation.
                ledger.state = "USAGE_UNCONFIRMED"
                ledger.actual_microusd = None
                counted_total += ledger.reserved_microusd
            else:
                ledger.actual_microusd = card.actual_cost(usage)
                ledger.state = "COMMITTED"
                counted_total += ledger.actual_microusd
            ledger.settled_at = utc_now()
        return counted_total

    async def _mark_openai_budget_stale(
        self,
        session: AsyncSession,
        ledger_ids: list[str],
        *,
        attempted_count: int,
    ) -> None:
        """Retain attempted reservations and release only provably unused slots."""

        ledgers = list(
            (
                await session.scalars(
                    select(BudgetLedgerRecord)
                    .where(BudgetLedgerRecord.id.in_(ledger_ids))
                    .order_by(BudgetLedgerRecord.attempt_no)
                    .with_for_update()
                )
            ).all()
        )
        for index, ledger in enumerate(ledgers):
            if index < attempted_count:
                ledger.state = "USAGE_UNCONFIRMED"
                ledger.actual_microusd = None
            else:
                ledger.state = "RELEASED"
                ledger.actual_microusd = 0
            ledger.settled_at = utc_now()

    async def _create_initial_routes(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        assignment: AssignmentRecord,
        ambulance: AmbulanceRecord,
        hospital: HospitalRecord,
    ) -> None:
        assert incident.scene_latitude is not None and incident.scene_longitude is not None
        await self._add_route(
            session,
            incident,
            assignment,
            "A",
            (ambulance.latitude, ambulance.longitude),
            (incident.scene_latitude, incident.scene_longitude),
            32.0,
        )
        await self._add_route(
            session,
            incident,
            assignment,
            "B",
            (incident.scene_latitude, incident.scene_longitude),
            (hospital.latitude, hospital.longitude),
            27.0,
        )

    async def _add_route(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        assignment: AssignmentRecord,
        leg: str,
        start: tuple[float, float],
        end: tuple[float, float],
        speed_kmh: float,
    ) -> None:
        routed = None
        if self.osrm is not None:
            try:
                routed = await self.osrm.route(
                    Coordinate(latitude=start[0], longitude=start[1]),
                    Coordinate(latitude=end[0], longitude=end[1]),
                )
            except RoutingAdapterError:
                routed = None
        if routed is None:
            distance_km = haversine_km(start[0], start[1], end[0], end[1])
            provider = "GEODESIC_DEMO_FALLBACK"
            geometry = {
                "type": "LineString",
                "coordinates": [[start[1], start[0]], [end[1], end[0]]],
            }
            distance_m = int(distance_km * 1_000)
            duration_s = int((distance_km / speed_kmh) * 3_600 + 90)
            network_hash = "synthetic-geodesic-fallback-v1"
        else:
            provider = routed.provider
            geometry = routed.geometry
            distance_m = routed.distance_m
            duration_s = routed.duration_s
            network_hash = self.settings.osrm_network_hash
        route = RoutePlanRecord(
            id=str(uuid.uuid4()),
            incident_id=incident.id,
            assignment_id=assignment.id,
            leg=leg,
            version=1,
            provider=provider,
            geometry=geometry,
            distance_m=distance_m,
            duration_s=duration_s,
            stale=False,
            reason="INITIAL_DISPATCH",
            network_hash=network_hash,
        )
        session.add(route)

    async def _create_priority_requests(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        assignment: AssignmentRecord,
    ) -> None:
        state = await session.get(SystemStateRecord, "simulation")
        priority_enabled = bool(
            state
            and state.value.get("running")
            and state.value.get("controller_configured")
            and state.value.get("priority_enabled")
        )
        for index in range(1, 4):
            session.add(
                PriorityRequestRecord(
                    id=str(uuid.uuid4()),
                    incident_id=incident.id,
                    assignment_id=assignment.id,
                    signal_code=f"SIM-SIGNAL-{index:03d}",
                    state="REQUESTED" if priority_enabled else "BLOCKED",
                    policy_version="simulated-priority-policy-v1",
                    original_phase="NORMAL_PROGRAM",
                )
            )

    async def _compensate_active_resources(
        self, session: AsyncSession, incident: IncidentRecord, *, cancelled: bool
    ) -> None:
        assignment = (
            await session.get(AssignmentRecord, incident.active_assignment_id, with_for_update=True)
            if incident.active_assignment_id
            else None
        )
        reservation = (
            await session.get(
                ReservationRecord, incident.active_reservation_id, with_for_update=True
            )
            if incident.active_reservation_id
            else None
        )
        if assignment and assignment.state not in {"RELEASED", "CANCELLED"}:
            ambulance = await session.get(
                AmbulanceRecord, assignment.ambulance_id, with_for_update=True
            )
            if ambulance:
                ambulance.status = "AVAILABLE"
                ambulance.current_assignment_id = None
                ambulance.version += 1
            assignment.state = "CANCELLED" if cancelled else "RELEASED"
            assignment.released_at = utc_now()
            assignment.version += 1
        if reservation and reservation.state not in {
            "RELEASED",
            "REJECTED",
            "WITHDRAWN",
            "EXPIRED",
        }:
            hospital = await session.get(
                HospitalRecord, reservation.hospital_id, with_for_update=True
            )
            if hospital:
                if reservation.state == "HELD":
                    hospital.held_units = max(0, hospital.held_units - reservation.units)
                if reservation.state == "ACCEPTED":
                    hospital.reserved_units = max(0, hospital.reserved_units - reservation.units)
                hospital.version += 1
            reservation.state = "RELEASED"
            reservation.released_at = utc_now()
            reservation.version += 1
        requests = list(
            (
                await session.scalars(
                    select(PriorityRequestRecord)
                    .where(
                        PriorityRequestRecord.incident_id == incident.id,
                        PriorityRequestRecord.state.in_(["REQUESTED", "GRANTED"]),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for request in requests:
            request.state = "RESTORED"
            request.restored_at = utc_now()

    async def _locked_incident(self, session: AsyncSession, incident_id: str) -> IncidentRecord:
        incident = await session.get(IncidentRecord, incident_id, with_for_update=True)
        if incident is None:
            raise not_found("incident")
        return incident

    async def _guard_no_active_assignment(
        self,
        session: AsyncSession,
        *,
        incident_id: str | None = None,
        ambulance_id: str | None = None,
    ) -> None:
        """Portable preflight guard; PostgreSQL partial indexes remain authoritative."""

        if (incident_id is None) == (ambulance_id is None):
            raise ValueError("exactly one assignment scope is required")
        statement = select(AssignmentRecord.id).where(
            AssignmentRecord.state.not_in(_TERMINAL_ASSIGNMENT_STATES)
        )
        if incident_id is not None:
            statement = statement.where(AssignmentRecord.incident_id == incident_id)
            code = "INCIDENT_ALREADY_ASSIGNED"
            message = "The incident already has an active assignment."
        else:
            statement = statement.where(AssignmentRecord.ambulance_id == ambulance_id)
            code = "AMBULANCE_ALREADY_ASSIGNED"
            message = "The ambulance already has an active assignment."
        if await session.scalar(statement.limit(1)) is not None:
            raise ApplicationError(code, message)

    @staticmethod
    def _expect_version(incident: IncidentRecord, expected: int) -> None:
        if incident.version != expected:
            raise version_conflict(incident.version)

    async def _append_event(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        event_type: str,
        payload: dict[str, Any],
        actor: str,
        *,
        aggregate_type: str = "incident",
        aggregate_id: str | None = None,
        aggregate_sequence: int | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
    ) -> EventRecord:
        return await append_domain_event(
            session,
            incident,
            event_type,
            payload,
            actor,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            aggregate_sequence=aggregate_sequence,
            correlation_id=correlation_id,
            causation_id=causation_id,
        )

    async def _append_decision(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        decision_type: str,
        proposed_payload: object,
        choice: str,
        reason_code: str,
        actor: str,
        actor_role: str,
    ) -> None:
        session.add(
            HumanDecisionRecord(
                id=str(uuid.uuid4()),
                incident_id=incident.id,
                decision_type=decision_type,
                proposed_payload_hash=_hash_json(proposed_payload),
                choice=choice,
                reason_code=reason_code,
                actor=actor,
                actor_role=actor_role,
            )
        )

    @staticmethod
    def _incident_summary(incident: IncidentRecord) -> dict[str, Any]:
        return {
            "id": incident.id,
            "public_reference": incident.public_reference,
            "status": incident.status,
            "source_mode": incident.source_mode,
            "scenario_id": incident.scenario_id,
            "version": incident.version,
            "intake_revision": incident.intake_revision,
            "category": (incident.confirmed_intake or {}).get("category"),
            "urgency": (incident.confirmed_intake or {}).get("urgency"),
            "created_at": _iso(incident.created_at),
            "updated_at": _iso(incident.updated_at),
        }

    @classmethod
    def _incident_detail(cls, incident: IncidentRecord) -> dict[str, Any]:
        return cls._incident_summary(incident) | {
            "client_timezone": incident.client_timezone,
            "extraction": incident.extraction,
            "confirmed_intake": incident.confirmed_intake,
            "scene": (
                {
                    "type": "Point",
                    "coordinates": [incident.scene_longitude, incident.scene_latitude],
                }
                if incident.scene_latitude is not None and incident.scene_longitude is not None
                else None
            ),
            "active_assignment_id": incident.active_assignment_id,
            "active_reservation_id": incident.active_reservation_id,
            "last_event_sequence": incident.last_event_sequence,
            "cancelled_reason": incident.cancelled_reason,
        }

    @staticmethod
    def _ambulance(item: AmbulanceRecord) -> dict[str, Any]:
        return {
            "id": item.id,
            "code": item.code,
            "vehicle_type": item.vehicle_type,
            "status": item.status,
            "location": {"type": "Point", "coordinates": [item.longitude, item.latitude]},
            "capabilities": item.capabilities,
            "home_zone": item.home_zone,
            "telemetry_at": _iso(item.telemetry_at),
            "version": item.version,
            "current_assignment_id": item.current_assignment_id,
            "fictional": True,
        }

    @staticmethod
    def _hospital(item: HospitalRecord) -> dict[str, Any]:
        consumed = item.unavailable_units + item.held_units + item.reserved_units
        return {
            "id": item.id,
            "code": item.code,
            "name": item.name,
            "status": item.status,
            "location": {"type": "Point", "coordinates": [item.longitude, item.latitude]},
            "capabilities": item.capabilities,
            "simulated_capacity": {
                "total_units": item.total_units,
                "available_units": max(0, item.total_units - consumed),
                "held_units": item.held_units,
                "reserved_units": item.reserved_units,
                "observed_at": _iso(item.observed_at),
            },
            "version": item.version,
            "fictional": True,
        }

    @staticmethod
    def _plan(plan: AllocationPlanRecord) -> dict[str, Any]:
        return {
            "id": plan.id,
            "incident_id": plan.incident_id,
            "incident_version": plan.incident_version,
            "policy_version": plan.policy_version,
            "solver_status": plan.solver_status,
            "candidates": plan.candidates,
            "selected_candidate_id": plan.selected_candidate_id,
            "explanation": plan.explanation,
            "duration_ms": plan.duration_ms,
            "created_at": _iso(plan.created_at),
        }

    @staticmethod
    def _assignment(item: AssignmentRecord) -> dict[str, Any]:
        return {
            "id": item.id,
            "incident_id": item.incident_id,
            "ambulance_id": item.ambulance_id,
            "hospital_id": item.hospital_id,
            "state": item.state,
            "version": item.version,
            "acknowledged_at": _iso(item.acknowledged_at),
            "arrived_scene_at": _iso(item.arrived_scene_at),
            "pickup_at": _iso(item.pickup_at),
            "arrived_hospital_at": _iso(item.arrived_hospital_at),
            "handoff_at": _iso(item.handoff_at),
            "released_at": _iso(item.released_at),
            "problem_code": item.problem_code,
        }

    @staticmethod
    def _reservation(item: ReservationRecord) -> dict[str, Any]:
        return {
            "id": item.id,
            "incident_id": item.incident_id,
            "hospital_id": item.hospital_id,
            "assignment_id": item.assignment_id,
            "state": item.state,
            "resource_code": item.resource_code,
            "units": item.units,
            "expires_at": _iso(item.expires_at),
            "held_at": _iso(item.held_at),
            "accepted_at": _iso(item.accepted_at),
            "released_at": _iso(item.released_at),
            "reason_code": item.reason_code,
            "version": item.version,
        }

    @staticmethod
    def _hospital_checklist_item(item: HospitalChecklistItemRecord) -> dict[str, Any]:
        return {
            "id": item.id,
            "reservation_id": item.reservation_id,
            "hospital_id": item.hospital_id,
            "item_code": item.item_code,
            "acknowledged": item.acknowledged,
            "reason_code": item.reason_code,
            "acknowledged_by": item.acknowledged_by,
            "acknowledged_at": _iso(item.acknowledged_at),
            "version": item.version,
        }

    @staticmethod
    def _route(item: RoutePlanRecord) -> dict[str, Any]:
        return {
            "id": item.id,
            "incident_id": item.incident_id,
            "assignment_id": item.assignment_id,
            "leg": item.leg,
            "version": item.version,
            "provider": item.provider,
            "geometry": item.geometry,
            "distance_m": item.distance_m,
            "duration_s": item.duration_s,
            "stale": item.stale,
            "reason": item.reason,
            "network_hash": item.network_hash,
            "warning": (
                "Development fallback route; not a live-traffic estimate."
                if item.provider == "GEODESIC_DEMO_FALLBACK"
                else None
            ),
            "created_at": _iso(item.created_at),
            "updated_at": _iso(item.updated_at),
        }

    @staticmethod
    def _event(item: EventRecord) -> dict[str, Any]:
        return {
            "event_id": item.id,
            "event_type": item.event_type,
            "schema_version": item.schema_version,
            "aggregate_type": item.aggregate_type,
            "aggregate_id": item.aggregate_id,
            "aggregate_sequence": item.aggregate_sequence,
            "incident_id": item.incident_id,
            "incident_sequence": item.incident_sequence,
            "payload": item.payload,
            "correlation_id": item.correlation_id,
            "causation_id": item.causation_id,
            "actor": item.actor,
            "occurred_at": _iso(item.occurred_at),
        }

    @staticmethod
    def _experiment(item: ExperimentRunRecord) -> dict[str, Any]:
        return {
            "id": item.id,
            "experiment_type": item.experiment_type,
            "seed": item.seed,
            "repetitions": item.repetitions,
            "status": item.status,
            "manifest_hash": item.manifest_hash,
            "metrics": item.metrics,
            "participant_free": item.participant_free,
            "created_at": _iso(item.created_at),
            "completed_at": _iso(item.completed_at),
        }
