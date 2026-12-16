"""Build bounded agent observations from authoritative operational read models."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..agents.allocation import (
    AllocationObservation,
    NormalizedPairMetrics,
    ObjectiveWeights,
    PairObservation,
)
from ..agents.hospital import HospitalObservation, HospitalResponse
from ..agents.intake import FieldConfidence, IntakeObservation
from ..agents.mobility import MobilityObservation
from ..agents.traffic import TrafficObservation
from ..agents.types import DecisionOwner
from ..application.allocation import haversine_km
from ..application.errors import ApplicationError
from ..domain.common import EvidenceRef, GeoPoint
from ..domain.reservations import HospitalReservation, ReservationState
from ..domain.resources import (
    AmbulanceSnapshot,
    AmbulanceStatus,
    HospitalCapacity,
    HospitalOperationalStatus,
    HospitalSnapshot,
)
from ..domain.routing import RerouteAssessment, RerouteReason, RouteLeg
from ..domain.signals import (
    PriorityEligibility,
    PriorityRequest,
    PriorityState,
    SignalPriorityPolicy,
)
from ..persistence.models import (
    AmbulanceRecord,
    AssignmentRecord,
    HospitalRecord,
    IncidentRecord,
    PriorityRequestRecord,
    ReservationRecord,
    RoutePlanRecord,
    SystemStateRecord,
)
from .registry import AgentObservation
from .serialization import sha256_json

_CATEGORY_CAPABILITIES: dict[str, frozenset[str]] = {
    "CARDIAC_LIKE_SYMPTOMS": frozenset({"SIM_ED", "SIM_CARDIAC_SERVICE"}),
    "STROKE_LIKE_SYMPTOMS": frozenset({"SIM_ED", "SIM_CT", "SIM_STROKE_SERVICE"}),
    "MAJOR_TRAUMA_SCENARIO": frozenset({"SIM_ED", "SIM_TRAUMA_SERVICE"}),
    "RESPIRATORY_DISTRESS_SCENARIO": frozenset({"SIM_ED", "SIM_RESPIRATORY_SUPPORT"}),
    "OBSTETRIC_SCENARIO": frozenset({"SIM_OBSTETRIC_SERVICE"}),
    "PEDIATRIC_SCENARIO": frozenset({"SIM_PEDIATRIC_EMERGENCY"}),
    "BURN_SCENARIO": frozenset({"SIM_ED", "SIM_BURN_SERVICE"}),
    "GENERAL_EMERGENCY": frozenset({"SIM_ED"}),
}


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _bounded(value: float) -> float:
    return max(0.0, min(1.0, value))


def _field(extraction: dict[str, Any], name: str) -> dict[str, Any]:
    value = extraction.get(name)
    return value if isinstance(value, dict) else {}


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(str(item) for item in value if str(item).strip())


@dataclass(frozen=True, slots=True)
class ProposalParameters:
    hospital_response: HospitalResponse = HospitalResponse.NONE
    response_reason_code: str | None = None
    proposed_hold_expiry: datetime | None = None
    mobility_leg: RouteLeg | None = None
    request_replan: bool = False
    priority_request_id: str | None = None


class OperationalObservationBuilder:
    """Maps database snapshots to agent inputs without granting mutation capability."""

    def __init__(self, *, config_version: str) -> None:
        self.config_version = config_version

    async def build(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        owner: DecisionOwner,
        *,
        now: datetime,
        parameters: ProposalParameters,
    ) -> AgentObservation:
        current = _utc(now)
        if owner is DecisionOwner.INTAKE:
            return self._intake(incident, current)
        if owner is DecisionOwner.ALLOCATION:
            return await self._allocation(session, incident, current)
        if owner is DecisionOwner.HOSPITAL:
            return await self._hospital(session, incident, current, parameters)
        if owner is DecisionOwner.MOBILITY:
            return await self._mobility(session, incident, current, parameters)
        if owner is DecisionOwner.TRAFFIC:
            return await self._traffic(session, incident, current, parameters)
        raise ApplicationError(
            "UNKNOWN_AGENT_OWNER", "Unknown decision-agent owner.", status_code=422
        )

    def _intake(self, incident: IncidentRecord, now: datetime) -> IntakeObservation:
        extraction = incident.extraction or {}
        confirmed = incident.confirmed_intake or {}
        category_field = _field(extraction, "reported_problem_category")
        urgency_field = _field(extraction, "operational_urgency")
        location_field = _field(extraction, "location_phrase")
        category = confirmed.get("category") or category_field.get("value")
        urgency = confirmed.get("urgency") or urgency_field.get("value")
        confirmed_location = confirmed.get("location")
        candidate_ids: tuple[str, ...] = ()
        if isinstance(confirmed_location, dict) and confirmed_location.get("candidate_id"):
            candidate_ids = (str(confirmed_location["candidate_id"]),)
        confidences: list[FieldConfidence] = []
        for name, value in (
            ("scenario_category", category_field.get("confidence")),
            ("urgency_band", urgency_field.get("confidence")),
            ("location_phrase", location_field.get("confidence")),
        ):
            if isinstance(value, int | float):
                confidences.append(FieldConfidence(name, float(value)))
        provenance = extraction.get("provenance")
        if isinstance(provenance, dict):
            provider_provenance = ":".join(
                str(provenance.get(key, "unknown"))
                for key in ("selected_provider", "provider_model", "provider_status")
            )
        else:
            provider_provenance = "UNANALYZED:provider-not-invoked"
        evidence_payload = {
            "incident_id": incident.id,
            "incident_version": incident.version,
            "intake_revision": incident.intake_revision,
            "text_input_sha256": (
                hashlib.sha256(incident.text_input.encode("utf-8")).hexdigest()
                if incident.text_input
                else None
            ),
            "extraction": extraction,
            "confirmed_intake": confirmed,
        }
        evidence = self._evidence(
            "incident_intake",
            incident.id,
            incident.intake_revision,
            _utc(incident.updated_at),
            evidence_payload,
        )
        return IntakeObservation(
            incident_id=incident.id,
            incident_version=incident.version,
            intake_revision=incident.intake_revision,
            has_nonempty_input=bool(incident.text_input and incident.text_input.strip()),
            scenario_category=str(category) if category else None,
            urgency_band=str(urgency) if urgency else None,
            candidate_location_ids=candidate_ids,
            missing_critical_fields=_string_tuple(extraction.get("missing_required_fields")),
            critical_contradictions=_string_tuple(extraction.get("contradictions")),
            field_confidences=tuple(confidences),
            evidence=(evidence,),
            config_version=f"{self.config_version}:intake-v1",
            provider_provenance=provider_provenance,
        )

    async def _allocation(
        self, session: AsyncSession, incident: IncidentRecord, now: datetime
    ) -> AllocationObservation:
        ambulances = list((await session.scalars(select(AmbulanceRecord))).all())
        hospitals = list((await session.scalars(select(HospitalRecord))).all())
        confirmed = incident.confirmed_intake or {}
        category = str(confirmed.get("category", "UNKNOWN_OR_AMBIGUOUS"))
        urgency = str(confirmed.get("urgency", "UNKNOWN"))
        scene_confirmed = (
            incident.scene_latitude is not None and incident.scene_longitude is not None
        )
        scene = GeoPoint(
            incident.scene_latitude if incident.scene_latitude is not None else 0.0,
            incident.scene_longitude if incident.scene_longitude is not None else 0.0,
        )
        hospital_capabilities = _CATEGORY_CAPABILITIES.get(category, frozenset({"SIM_ED"}))
        vehicle_capabilities = frozenset({"ALS"}) if urgency == "P1" else frozenset()
        resource_code = sorted(hospital_capabilities)[0]
        pairs: list[PairObservation] = []
        for ambulance in ambulances:
            ambulance_snapshot = self._ambulance_snapshot(ambulance)
            for hospital in hospitals:
                hospital_snapshot = self._hospital_snapshot(hospital, resource_code)
                scene_distance = haversine_km(
                    ambulance.latitude, ambulance.longitude, scene.latitude, scene.longitude
                )
                hospital_distance = haversine_km(
                    scene.latitude, scene.longitude, hospital.latitude, hospital.longitude
                )
                capacity = hospital_snapshot.capacity_for(resource_code)
                assert capacity is not None
                metrics = NormalizedPairMetrics(
                    scene_time=_bounded(scene_distance / 30.0),
                    hospital_time=_bounded(hospital_distance / 40.0),
                    capability_penalty=(
                        0.0
                        if hospital_snapshot.supports(hospital_capabilities)
                        and ambulance_snapshot.supports(vehicle_capabilities)
                        else 1.0
                    ),
                    capacity_risk=(
                        1.0 - (capacity.free_units / capacity.total_units)
                        if capacity.total_units
                        else 1.0
                    ),
                    workload=0.0 if ambulance.status == "AVAILABLE" else 1.0,
                    uncertainty=0.0 if scene_confirmed else 1.0,
                    civilian_disruption=0.0,
                    reliability=0.0,
                )
                pair_payload = {
                    "ambulance_id": ambulance.id,
                    "ambulance_version": ambulance.version,
                    "hospital_id": hospital.id,
                    "hospital_version": hospital.version,
                    "scene_distance_km": round(scene_distance, 3),
                    "hospital_distance_km": round(hospital_distance, 3),
                    "metrics": metrics,
                }
                pairs.append(
                    PairObservation(
                        ambulance=ambulance_snapshot,
                        hospital=hospital_snapshot,
                        resource_code=resource_code,
                        required_units=1,
                        required_vehicle_capabilities=vehicle_capabilities,
                        required_hospital_capabilities=hospital_capabilities,
                        route_to_scene_exists=scene_confirmed,
                        route_to_hospital_exists=scene_confirmed,
                        conflicting_assignment_or_hold=ambulance.current_assignment_id is not None,
                        metrics=metrics,
                        evidence=(
                            self._evidence(
                                "allocation_pair_snapshot",
                                f"{ambulance.id}:{hospital.id}",
                                max(ambulance.version, hospital.version),
                                now,
                                pair_payload,
                            ),
                        ),
                    )
                )
        observation_evidence = self._evidence(
            "confirmed_scene",
            incident.id,
            incident.version,
            _utc(incident.updated_at),
            {
                "scene_confirmed": scene_confirmed,
                "scene": scene,
                "category": category,
                "urgency": urgency,
            },
        )
        return AllocationObservation(
            incident_id=incident.id,
            incident_version=incident.version,
            scene_confirmed=scene_confirmed,
            scene_in_study_polygon=(
                scene_confirmed
                and 18.85 <= scene.latitude <= 19.35
                and 72.75 <= scene.longitude <= 73.10
            ),
            now=now,
            ambulance_max_age=timedelta(minutes=15),
            hospital_max_age=timedelta(minutes=15),
            pairs=tuple(pairs),
            weights=ObjectiveWeights(0.3, 0.25, 0.15, 0.1, 0.05, 0.1, 0.03, 0.02),
            policy_version="joint-allocation-runtime-v1",
            config_version=f"{self.config_version}:allocation-v1",
            evidence=(observation_evidence,),
        )

    async def _hospital(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        now: datetime,
        parameters: ProposalParameters,
    ) -> HospitalObservation:
        reservation = await self._reservation(session, incident)
        other_hospitals = list(
            (
                await session.scalars(
                    select(HospitalRecord)
                    .where(
                        HospitalRecord.id != reservation.hospital_id,
                        HospitalRecord.status == "OPERATING",
                    )
                    .order_by(HospitalRecord.code)
                )
            ).all()
        )
        domain_reservation = HospitalReservation(
            reservation_id=reservation.id,
            incident_id=reservation.incident_id,
            hospital_id=reservation.hospital_id,
            resource_code=reservation.resource_code,
            units=reservation.units,
            state=ReservationState(reservation.state),
            expires_at=_utc(reservation.expires_at),
            version=reservation.version,
            reason_code=reservation.reason_code,
            accepted_at=_utc(reservation.accepted_at) if reservation.accepted_at else None,
            released_at=_utc(reservation.released_at) if reservation.released_at else None,
        )
        evidence = self._evidence(
            "hospital_reservation",
            reservation.id,
            reservation.version,
            _utc(reservation.updated_at),
            {
                "state": reservation.state,
                "resource_code": reservation.resource_code,
                "units": reservation.units,
                "expires_at": reservation.expires_at,
                "hospital_id": reservation.hospital_id,
            },
        )
        return HospitalObservation(
            incident_id=incident.id,
            incident_version=incident.version,
            reservation=domain_reservation,
            response=parameters.hospital_response,
            response_reason_code=parameters.response_reason_code,
            proposed_hold_expiry=parameters.proposed_hold_expiry,
            alternative_hospital_ids=tuple(item.id for item in other_hospitals),
            approved_readiness_items=(),
            now=now,
            evidence=(evidence,),
            config_version=f"{self.config_version}:hospital-v1",
        )

    async def _mobility(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        now: datetime,
        parameters: ProposalParameters,
    ) -> MobilityObservation:
        assignment = await self._assignment(session, incident)
        reservation = await session.scalar(
            select(ReservationRecord).where(ReservationRecord.assignment_id == assignment.id)
        )
        leg = parameters.mobility_leg or (
            RouteLeg.TO_HOSPITAL
            if assignment.state in {"TRANSPORTING", "ARRIVED_HOSPITAL", "HANDOFF_COMPLETE"}
            else RouteLeg.TO_SCENE
        )
        route_leg = "B" if leg is RouteLeg.TO_HOSPITAL else "A"
        route = await session.scalar(
            select(RoutePlanRecord).where(
                RoutePlanRecord.assignment_id == assignment.id,
                RoutePlanRecord.leg == route_leg,
            )
        )
        reroute_required = parameters.request_replan or bool(route and route.stale)
        reroute_reason = RerouteReason.EXPLICIT_REQUEST if reroute_required else RerouteReason.NONE
        evidence = self._evidence(
            "route_assignment_snapshot",
            assignment.id,
            assignment.version,
            _utc(assignment.updated_at),
            {
                "assignment_state": assignment.state,
                "leg": leg,
                "route_id": route.id if route else None,
                "route_version": route.version if route else None,
                "route_stale": route.stale if route else None,
                "reservation_state": reservation.state if reservation else None,
            },
        )
        return MobilityObservation(
            incident_id=incident.id,
            incident_version=incident.version,
            assignment_id=assignment.id,
            leg=leg,
            route_result_available=route is not None,
            pickup_confirmed=bool(assignment.pickup_at),
            destination_accepted=bool(reservation and reservation.state == "ACCEPTED"),
            manual_destination_override_authorized=False,
            replan=RerouteAssessment(reroute_required, reroute_reason, bool(route and route.stale)),
            current_route_version=route.version if route else None,
            evidence=(evidence,),
            config_version=f"{self.config_version}:mobility-v1",
        )

    async def _traffic(
        self,
        session: AsyncSession,
        incident: IncidentRecord,
        now: datetime,
        parameters: ProposalParameters,
    ) -> TrafficObservation:
        assignment = await self._assignment(session, incident)
        statement = select(PriorityRequestRecord).where(
            PriorityRequestRecord.incident_id == incident.id
        )
        if parameters.priority_request_id:
            statement = statement.where(PriorityRequestRecord.id == parameters.priority_request_id)
        request = await session.scalar(
            statement.order_by(PriorityRequestRecord.requested_at).limit(1)
        )
        if request is None:
            raise ApplicationError(
                "PRIORITY_REQUEST_NOT_FOUND",
                "The traffic agent requires an existing simulated priority request.",
                status_code=404,
            )
        route = await session.scalar(
            select(RoutePlanRecord)
            .where(RoutePlanRecord.assignment_id == assignment.id)
            .order_by(RoutePlanRecord.version.desc())
            .limit(1)
        )
        ambulance = await session.get(AmbulanceRecord, assignment.ambulance_id)
        system = await session.get(SystemStateRecord, "simulation")
        route_version = route.version if route else 1
        request_state = (
            PriorityState.REQUESTED
            if request.state in {"REQUESTED", "GRANTED"}
            else PriorityState.NORMAL
        )
        domain_request = PriorityRequest(
            request_id=request.id,
            incident_id=incident.id,
            assignment_id=assignment.id,
            vehicle_id=assignment.ambulance_id,
            signal_id=request.signal_code,
            approach_id="SIMULATED_APPROACH",
            route_version=route_version,
            policy_version=request.policy_version,
            state=request_state,
            requested_at=_utc(request.requested_at),
        )
        simulation_value = system.value if system else {}
        telemetry_fresh = bool(
            ambulance and timedelta(0) <= now - _utc(ambulance.telemetry_at) <= timedelta(minutes=2)
        )
        eligibility = PriorityEligibility(
            simulation_mode=bool(simulation_value.get("running", False)),
            kill_switch_active=not bool(simulation_value.get("priority_enabled", False)),
            crew_acknowledged_assignment=assignment.acknowledged_at is not None,
            incident_phase_eligible=assignment.state in {"EN_ROUTE_SCENE", "TRANSPORTING"},
            telemetry_fresh=telemetry_fresh,
            observed_route_version=route_version,
            movement_map_valid=route is not None,
            conflicting_green=False,
            clearance_policy_valid=True,
            predicted_opposing_red_s=0.0,
            predicted_civilian_delay_s=0.0,
            requested_green_extension_s=10.0,
            requested_override_s=20.0,
        )
        evidence = self._evidence(
            "simulated_priority_snapshot",
            request.id,
            0,
            _utc(request.requested_at),
            {
                "request_state": request.state,
                "signal_code": request.signal_code,
                "route_version": route_version,
                "assignment_state": assignment.state,
                "simulation_state": simulation_value,
                "eligibility": eligibility,
            },
        )
        return TrafficObservation(
            incident_version=incident.version,
            request=domain_request,
            eligibility=eligibility,
            policy=SignalPriorityPolicy(request.policy_version),
            evidence=(evidence,),
            config_version=f"{self.config_version}:traffic-v1",
        )

    @staticmethod
    def _ambulance_snapshot(item: AmbulanceRecord) -> AmbulanceSnapshot:
        if item.status == "AVAILABLE":
            status = AmbulanceStatus.AVAILABLE
        elif item.status == "OUT_OF_SERVICE":
            status = AmbulanceStatus.OUT_OF_SERVICE
        else:
            status = AmbulanceStatus.IN_MISSION
        return AmbulanceSnapshot(
            ambulance_id=item.id,
            status=status,
            version=item.version,
            capabilities=frozenset(item.capabilities),
            location=GeoPoint(item.latitude, item.longitude),
            observed_at=_utc(item.telemetry_at),
        )

    @staticmethod
    def _hospital_snapshot(item: HospitalRecord, resource_code: str) -> HospitalSnapshot:
        return HospitalSnapshot(
            hospital_id=item.id,
            operational_status=(
                HospitalOperationalStatus.ACCEPTING
                if item.status == "OPERATING"
                else HospitalOperationalStatus.NOT_ACCEPTING
            ),
            version=item.version,
            capabilities=frozenset(item.capabilities),
            capacities=(
                HospitalCapacity(
                    resource_code=resource_code,
                    total_units=item.total_units,
                    unavailable_units=item.unavailable_units,
                    held_units=item.held_units,
                    reserved_units=item.reserved_units,
                    version=item.version,
                ),
            ),
            location=GeoPoint(item.latitude, item.longitude),
            observed_at=_utc(item.observed_at),
        )

    @staticmethod
    async def _reservation(session: AsyncSession, incident: IncidentRecord) -> ReservationRecord:
        reservation = (
            await session.get(ReservationRecord, incident.active_reservation_id)
            if incident.active_reservation_id
            else await session.scalar(
                select(ReservationRecord)
                .where(ReservationRecord.incident_id == incident.id)
                .order_by(ReservationRecord.created_at.desc())
                .limit(1)
            )
        )
        if reservation is None:
            raise ApplicationError(
                "HOSPITAL_RESERVATION_NOT_FOUND",
                "The hospital agent requires an existing reservation.",
                status_code=404,
            )
        return reservation

    @staticmethod
    async def _assignment(session: AsyncSession, incident: IncidentRecord) -> AssignmentRecord:
        assignment = (
            await session.get(AssignmentRecord, incident.active_assignment_id)
            if incident.active_assignment_id
            else await session.scalar(
                select(AssignmentRecord)
                .where(AssignmentRecord.incident_id == incident.id)
                .order_by(AssignmentRecord.created_at.desc())
                .limit(1)
            )
        )
        if assignment is None:
            raise ApplicationError(
                "ASSIGNMENT_NOT_FOUND",
                "This agent requires an existing simulated assignment.",
                status_code=404,
            )
        return assignment

    @staticmethod
    def _evidence(
        source_type: str,
        source_id: str,
        source_version: int,
        observed_at: datetime,
        payload: object,
    ) -> EvidenceRef:
        return EvidenceRef(
            source_type=source_type,
            source_id=source_id,
            source_version=max(0, source_version),
            observed_at=_utc(observed_at),
            digest=f"sha256:{sha256_json(payload)}",
        )
