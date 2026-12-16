"""Master-spec HTTP routes backed by the application service."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from backend.app.agent_runtime import ProposalContext, ProposalParameters
from backend.app.agents.hospital import HospitalResponse
from backend.app.application.errors import ApplicationError
from backend.app.application.service import LastMileService
from backend.app.audio.service import SyntheticAudioService
from backend.app.domain.routing import RouteLeg
from backend.app.operational_metrics import observe_websocket
from backend.app.security import (
    EventStreamTicketError,
    EventStreamTicketStore,
    origin_is_allowed,
    safe_ticket_response,
)
from backend.app.workflow import HumanRole

from ..dependencies import (
    Principal,
    mutation_key,
    parse_if_match,
    require_roles,
    service,
    synthetic_audio_service,
)
from ..schemas import (
    AbortSyntheticAudioSession,
    AnalyzeIntake,
    Clarification,
    CommitWorkflowCommand,
    ConfirmIntake,
    CreateAgentProposal,
    CreateAllocationPlan,
    CreateDestinationOffer,
    CreateEventStreamTicket,
    CreateIncident,
    CreateSyntheticAudioSession,
    DecideAgentGate,
    DestinationDecision,
    DispatchDecision,
    EventStreamTicketResponse,
    ExperimentRunCreate,
    FinalizeSyntheticAudioSession,
    HospitalChecklistPatch,
    IncidentAction,
    IntakePatch,
    ManualAssignment,
    PriorityStop,
    ResearchExport,
    ResolveManualIntervention,
    RouteReplan,
    Telemetry,
    TextInput,
    VersionedAction,
)

router = APIRouter(
    dependencies=[
        Depends(
            require_roles(
                "dispatcher",
                "hospital",
                "crew",
                "researcher",
                "auditor",
            )
        )
    ]
)
Service = Annotated[LastMileService, Depends(service)]
AudioService = Annotated[SyntheticAudioService, Depends(synthetic_audio_service)]
MutationKey = Annotated[str, Depends(mutation_key)]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _check_header(if_match: str | None, body_version: int) -> None:
    header_version = parse_if_match(if_match)
    if header_version is not None and header_version != body_version:
        raise ApplicationError(
            "VERSION_HEADER_BODY_MISMATCH",
            "If-Match and the command's expected version differ.",
            status_code=400,
        )


async def _require_hospital_scope(
    svc: LastMileService,
    identity: Principal,
    reservation_id: str,
    *,
    allow_dispatcher: bool = False,
) -> None:
    if "admin" in identity.roles or (allow_dispatcher and "dispatcher" in identity.roles):
        return
    if "hospital" not in identity.roles:
        raise ApplicationError(
            "HOSPITAL_ROLE_REQUIRED",
            "Hospital scope is required for this reservation action.",
            status_code=403,
        )
    if not identity.hospital_code:
        raise ApplicationError(
            "HOSPITAL_SCOPE_REQUIRED",
            "A hospital demo identity must include X-Demo-Hospital.",
            status_code=403,
        )
    offer = await svc.hospital_offer(reservation_id)
    if offer["hospital"]["code"] != identity.hospital_code:
        raise ApplicationError(
            "HOSPITAL_SCOPE_FORBIDDEN",
            "The reservation belongs to another hospital scope.",
            status_code=403,
        )


async def _require_assignment_scope(
    svc: LastMileService,
    identity: Principal,
    assignment_id: str,
    scope_role: str,
) -> None:
    if "admin" in identity.roles:
        return
    if scope_role not in {"crew", "hospital"} or scope_role not in identity.roles:
        raise ApplicationError(
            "ASSIGNMENT_ROLE_REQUIRED",
            "The required scoped role is not present for this assignment action.",
            status_code=403,
        )
    mission = await svc.crew_mission(assignment_id=assignment_id)
    if mission is None:
        raise ApplicationError(
            "ASSIGNMENT_SCOPE_FORBIDDEN",
            "No active mission is visible in this scope.",
            status_code=403,
        )
    if scope_role == "crew":
        if not identity.ambulance_code:
            raise ApplicationError(
                "AMBULANCE_SCOPE_REQUIRED",
                "A crew demo identity must include X-Demo-Ambulance.",
                status_code=403,
            )
        if mission["ambulance"]["code"] != identity.ambulance_code:
            raise ApplicationError(
                "AMBULANCE_SCOPE_FORBIDDEN",
                "The assignment belongs to another ambulance scope.",
                status_code=403,
            )
    if scope_role == "hospital":
        if not identity.hospital_code:
            raise ApplicationError(
                "HOSPITAL_SCOPE_REQUIRED",
                "A hospital demo identity must include X-Demo-Hospital.",
                status_code=403,
            )
        if mission["hospital"]["code"] != identity.hospital_code:
            raise ApplicationError(
                "HOSPITAL_SCOPE_FORBIDDEN",
                "The assignment destination belongs to another hospital scope.",
                status_code=403,
            )


_AGENT_OWNER_ROLES: dict[str, frozenset[str]] = {
    "INTAKE": frozenset({"dispatcher"}),
    "ALLOCATION": frozenset({"dispatcher"}),
    "HOSPITAL": frozenset({"dispatcher", "hospital"}),
    "MOBILITY": frozenset({"dispatcher", "crew"}),
    "TRAFFIC": frozenset({"dispatcher", "researcher"}),
}

_PRINCIPAL_HUMAN_ROLE: dict[str, HumanRole] = {
    "dispatcher": HumanRole.DISPATCHER,
    "hospital": HumanRole.HOSPITAL_COORDINATOR,
    "crew": HumanRole.CREW,
    "researcher": HumanRole.EXPERIMENT_SUPERVISOR,
}


def _require_agent_owner_role(identity: Principal, owner: str) -> None:
    if "admin" in identity.roles:
        return
    if identity.roles.isdisjoint(_AGENT_OWNER_ROLES[owner]):
        raise ApplicationError(
            "AGENT_OWNER_ROLE_FORBIDDEN",
            f"The current role cannot invoke the {owner} proposal agent.",
            status_code=403,
        )


def _human_role(identity: Principal, acting_role: str | None) -> HumanRole:
    if "admin" in identity.roles:
        if acting_role is None:
            raise ApplicationError(
                "ACTING_ROLE_REQUIRED",
                "An admin must declare an auditable acting_role for a human gate.",
                status_code=400,
            )
        return HumanRole(acting_role)
    available = {
        human_role for role, human_role in _PRINCIPAL_HUMAN_ROLE.items() if role in identity.roles
    }
    if not available:
        raise ApplicationError(
            "AGENT_GATE_ROLE_FORBIDDEN",
            "The current role cannot decide an agent proposal gate.",
            status_code=403,
        )
    if acting_role is not None:
        selected = HumanRole(acting_role)
        if selected in available:
            return selected
        raise ApplicationError(
            "ACTING_ROLE_MISMATCH",
            "acting_role must be granted to the authenticated principal.",
            status_code=403,
        )
    if len(available) != 1:
        raise ApplicationError(
            "ACTING_ROLE_REQUIRED",
            "A multi-role principal must declare the acting_role for a human gate.",
            status_code=400,
        )
    return next(iter(available))


async def _require_agent_incident_scope(
    svc: LastMileService, identity: Principal, incident_id: str
) -> None:
    if not identity.roles.isdisjoint({"admin", "dispatcher", "researcher", "auditor"}):
        return
    await _require_operational_incident_scope(svc, identity, incident_id)


async def _require_operational_incident_scope(
    svc: LastMileService, identity: Principal, incident_id: str
) -> None:
    """Authorize a read against a linked fictional hospital or ambulance."""

    if not identity.roles.isdisjoint({"admin", "dispatcher", "auditor"}):
        return
    snapshot = await svc.incident_snapshot(incident_id)
    resources = await svc.resources()
    missing_hospital_scope = False
    missing_ambulance_scope = False
    if "hospital" in identity.roles:
        if not identity.hospital_code:
            missing_hospital_scope = True
        else:
            reservation = snapshot["reservation"]
            hospital_id = reservation["hospital_id"] if reservation else None
            hospital = next(
                (item for item in resources["hospitals"] if item["id"] == hospital_id),
                None,
            )
            if hospital is not None and hospital["code"] == identity.hospital_code:
                return
    if "crew" in identity.roles:
        if not identity.ambulance_code:
            missing_ambulance_scope = True
        else:
            assignment = snapshot["assignment"]
            ambulance_id = assignment["ambulance_id"] if assignment else None
            ambulance = next(
                (item for item in resources["ambulances"] if item["id"] == ambulance_id),
                None,
            )
            if ambulance is not None and ambulance["code"] == identity.ambulance_code:
                return
    if missing_hospital_scope:
        raise ApplicationError(
            "HOSPITAL_SCOPE_REQUIRED",
            "A hospital identity must include an authorized hospital scope.",
            status_code=403,
        )
    if missing_ambulance_scope:
        raise ApplicationError(
            "AMBULANCE_SCOPE_REQUIRED",
            "A crew identity must include an authorized ambulance scope.",
            status_code=403,
        )
    if "hospital" in identity.roles:
        raise ApplicationError(
            "HOSPITAL_SCOPE_FORBIDDEN",
            "The incident belongs to another hospital scope.",
            status_code=403,
        )
    if "crew" in identity.roles:
        raise ApplicationError(
            "AMBULANCE_SCOPE_FORBIDDEN",
            "The incident belongs to another ambulance scope.",
            status_code=403,
        )
    raise ApplicationError(
        "OPERATIONAL_READ_FORBIDDEN",
        "The current role cannot read operational incident data.",
        status_code=403,
    )


def _scoped_incident_list_filters(identity: Principal) -> tuple[str | None, str | None]:
    if not identity.roles.isdisjoint({"admin", "dispatcher", "auditor"}):
        return None, None
    if "hospital" in identity.roles and not identity.hospital_code:
        raise ApplicationError(
            "HOSPITAL_SCOPE_REQUIRED",
            "A hospital identity must include an authorized hospital scope.",
            status_code=403,
        )
    if "crew" in identity.roles and not identity.ambulance_code:
        raise ApplicationError(
            "AMBULANCE_SCOPE_REQUIRED",
            "A crew identity must include an authorized ambulance scope.",
            status_code=403,
        )
    if identity.roles.isdisjoint({"hospital", "crew"}):
        raise ApplicationError(
            "OPERATIONAL_READ_FORBIDDEN",
            "The current role cannot enumerate operational incidents.",
            status_code=403,
        )
    return (
        identity.hospital_code if "hospital" in identity.roles else None,
        identity.ambulance_code if "crew" in identity.roles else None,
    )


@router.get("/health/live", tags=["health"])
async def live() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/health/ready", tags=["health"])
async def ready(svc: Service) -> dict[str, Any]:
    return await svc.readiness()


@router.get("/auth/me", tags=["auth"])
async def me(
    request: Request,
    identity: Annotated[
        Principal, Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor"))
    ],
) -> dict[str, Any]:
    return {
        "user_id": identity.subject,
        "roles": sorted(identity.roles),
        "hospital_scope": identity.hospital_code,
        "ambulance_scope": identity.ambulance_code,
        "csrf_token": (
            "demo-header-not-required"
            if request.app.state.settings.demo_auth_enabled
            else "not-applicable-to-bearer-token"
        ),
        "demo_auth": bool(request.app.state.settings.demo_auth_enabled),
    }


@router.post(
    "/event-stream-tickets",
    status_code=201,
    response_model=EventStreamTicketResponse,
    tags=["events"],
)
async def create_event_stream_ticket(
    body: CreateEventStreamTicket,
    request: Request,
    response: Response,
    svc: Service,
    identity: Annotated[
        Principal, Depends(require_roles("dispatcher", "hospital", "crew", "auditor"))
    ],
    origin: Annotated[str | None, Header(alias="Origin")] = None,
) -> dict[str, object]:
    """Mint an OIDC-only, origin-bound browser WebSocket handshake ticket."""

    config = request.app.state.settings
    if config.demo_auth_enabled:
        observe_websocket("ticket_issue_oidc_required")
        raise ApplicationError(
            "EVENT_STREAM_TICKETS_REQUIRE_OIDC",
            "Handshake tickets are available only when OIDC authentication is enabled.",
            status_code=403,
        )
    if not origin_is_allowed(origin, config.cors_origins):
        observe_websocket("ticket_issue_rejected_origin")
        raise ApplicationError(
            "EVENT_STREAM_ORIGIN_FORBIDDEN",
            "The browser origin is not permitted to mint event-stream tickets.",
            status_code=403,
        )
    await _require_operational_incident_scope(svc, identity, body.incident_id)
    # Privileged identities bypass resource linking in the helper, so perform
    # an explicit existence read before creating an incident-bound capability.
    await svc.incident_snapshot(body.incident_id)
    tickets = getattr(request.app.state, "event_stream_tickets", None)
    if not isinstance(tickets, EventStreamTicketStore):
        observe_websocket("ticket_issue_store_unavailable")
        raise ApplicationError(
            "EVENT_STREAM_TICKET_STORE_UNAVAILABLE",
            "The event-stream ticket service is unavailable.",
            status_code=503,
        )
    try:
        ticket = await tickets.issue(
            subject=identity.subject,
            roles=identity.roles,
            hospital_code=identity.hospital_code,
            ambulance_code=identity.ambulance_code,
            incident_id=body.incident_id,
            after_sequence=body.after_sequence,
            allowed_origin=origin or "",
            token_expires_at=identity.token_expires_at,
        )
    except EventStreamTicketError as exc:
        status_code = {
            "EVENT_STREAM_TICKET_RATE_LIMITED": 429,
            "OIDC_TOKEN_EXPIRY_REQUIRED": 401,
            "OIDC_TOKEN_EXPIRED": 401,
        }.get(exc.code, 503)
        outcome = {
            "EVENT_STREAM_TICKET_RATE_LIMITED": "ticket_issue_rate_limited",
            "OIDC_TOKEN_EXPIRY_REQUIRED": "ticket_issue_token_rejected",
            "OIDC_TOKEN_EXPIRED": "ticket_issue_token_rejected",
        }.get(exc.code, "ticket_issue_store_unavailable")
        observe_websocket(outcome)
        raise ApplicationError(
            exc.code,
            "The event-stream ticket could not be issued.",
            status_code=status_code,
        ) from exc
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    observe_websocket("ticket_issued")
    return dict(safe_ticket_response(ticket))


@router.get("/providers", tags=["intake"])
async def providers(
    svc: Service,
    _: Annotated[Principal, Depends(require_roles("dispatcher", "researcher", "auditor"))],
) -> dict[str, Any]:
    return await svc.provider_status()


@router.get("/research/providers", tags=["research"])
async def research_providers(
    svc: Service,
    _: Annotated[Principal, Depends(require_roles("researcher", "auditor"))],
) -> list[dict[str, Any]]:
    status = await svc.provider_status()
    return [dict(item) for item in status["providers"]]


@router.get("/resources", tags=["resources"])
async def resources(
    svc: Service,
    _: Annotated[Principal, Depends(require_roles("dispatcher", "auditor"))],
) -> dict[str, Any]:
    return await svc.resources()


@router.get("/synthetic-audio-assets", tags=["audio"])
async def synthetic_audio_assets(
    audio: AudioService,
    _: Annotated[Principal, Depends(require_roles("dispatcher"))],
) -> dict[str, Any]:
    return {"items": await audio.list_assets(), "source_mode": "SYNTHETIC_OPERATIONAL"}


@router.get("/synthetic-audio-assets/{asset_key}/content", tags=["audio"])
async def synthetic_audio_content(
    asset_key: str,
    audio: AudioService,
    _: Annotated[Principal, Depends(require_roles("dispatcher"))],
    version: Annotated[int, Query(ge=1)] = 1,
) -> Response:
    content, headers = await audio.asset_content(asset_key, version)
    return Response(content=content, headers=headers)


@router.post("/incidents", status_code=201, tags=["incidents"])
async def create_incident(
    body: CreateIncident,
    svc: Service,
    _: MutationKey,
    identity: Annotated[Principal, Depends(require_roles("dispatcher"))],
) -> dict[str, Any]:
    return await svc.create_incident(
        source_mode=body.source_mode,
        scenario_id=body.scenario_id,
        client_timezone=body.client_timezone,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/audio-sessions", status_code=201, tags=["audio"])
async def create_synthetic_audio_session(
    incident_id: str,
    body: CreateSyntheticAudioSession,
    audio: AudioService,
    _: MutationKey,
    identity: Annotated[Principal, Depends(require_roles("dispatcher"))],
    if_match: IfMatch = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    return await audio.create_session(
        incident_id,
        expected_incident_version=body.expected_incident_version,
        source_mode=body.source_mode,
        asset_key=body.asset_key,
        asset_version=body.asset_version,
        chunk_plan_version=body.chunk_plan_version,
        actor=identity.subject,
    )


@router.put("/audio-sessions/{session_id}/chunks/{sequence}", tags=["audio"])
async def upload_synthetic_audio_chunk(
    session_id: str,
    sequence: Annotated[int, Path(ge=0)],
    request: Request,
    audio: AudioService,
    _: MutationKey,
    identity: Annotated[Principal, Depends(require_roles("dispatcher"))],
    content_type: Annotated[str | None, Header(alias="Content-Type")] = None,
    content_sha256: Annotated[str | None, Header(alias="X-Content-SHA256")] = None,
) -> dict[str, Any]:
    limit = audio.maximum_approved_chunk_bytes
    declared_length = request.headers.get("Content-Length")
    if declared_length is not None:
        try:
            content_length = int(declared_length)
        except ValueError as exc:
            raise ApplicationError(
                "INVALID_CONTENT_LENGTH",
                "Content-Length must be a non-negative integer.",
                status_code=400,
            ) from exc
        if content_length < 0:
            raise ApplicationError(
                "INVALID_CONTENT_LENGTH",
                "Content-Length must be a non-negative integer.",
                status_code=400,
            )
        if content_length > limit:
            await audio.reject_oversized_upload(session_id, actor=identity.subject)
            raise ApplicationError(
                "AUDIO_CHUNK_TOO_LARGE",
                "The request exceeds every approved deterministic chunk size and was purged.",
                status_code=413,
            )
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        if len(body) > limit:
            await audio.reject_oversized_upload(session_id, actor=identity.subject)
            raise ApplicationError(
                "AUDIO_CHUNK_TOO_LARGE",
                "The request exceeds every approved deterministic chunk size and was purged.",
                status_code=413,
            )
    return await audio.put_chunk(
        session_id,
        sequence,
        content=bytes(body),
        mime_type=content_type or "",
        declared_sha256=content_sha256,
        actor=identity.subject,
    )


@router.get("/audio-sessions/{session_id}", tags=["audio"])
async def synthetic_audio_session_status(
    session_id: str,
    audio: AudioService,
    _: Annotated[Principal, Depends(require_roles("dispatcher"))],
) -> dict[str, Any]:
    return await audio.get_session(session_id)


@router.post("/audio-sessions/{session_id}/finalize", tags=["audio"])
async def finalize_synthetic_audio_session(
    session_id: str,
    body: FinalizeSyntheticAudioSession,
    audio: AudioService,
    _: MutationKey,
    identity: Annotated[Principal, Depends(require_roles("dispatcher"))],
    if_match: IfMatch = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_session_version)
    return await audio.finalize(
        session_id,
        expected_session_version=body.expected_session_version,
        expected_incident_version=body.expected_incident_version,
        actor=identity.subject,
    )


@router.post("/audio-sessions/{session_id}/abort", tags=["audio"])
async def abort_synthetic_audio_session(
    session_id: str,
    body: AbortSyntheticAudioSession,
    audio: AudioService,
    _: MutationKey,
    identity: Annotated[Principal, Depends(require_roles("dispatcher"))],
    if_match: IfMatch = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_session_version)
    return await audio.abort(
        session_id,
        expected_session_version=body.expected_session_version,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.get("/audio-sessions/{session_id}/transcript", tags=["audio"])
async def synthetic_audio_transcript(
    session_id: str,
    audio: AudioService,
    _: Annotated[Principal, Depends(require_roles("dispatcher"))],
) -> dict[str, Any]:
    return await audio.transcript(session_id)


@router.get("/incidents", tags=["incidents"])
async def list_incidents(
    svc: Service,
    identity: Annotated[
        Principal, Depends(require_roles("dispatcher", "hospital", "crew", "auditor"))
    ],
    status: str | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> dict[str, Any]:
    normalized = None if status in {None, "active"} else status
    hospital_code, ambulance_code = _scoped_incident_list_filters(identity)
    items = await svc.list_incidents(
        normalized,
        hospital_code=hospital_code,
        ambulance_code=ambulance_code,
    )
    if status == "active":
        items = [item for item in items if item["status"] not in {"CANCELLED", "CLOSED"}]
    return {"items": items[:limit], "next_cursor": None, "requested_cursor": cursor}


@router.get("/incidents/{incident_id}/snapshot", tags=["incidents"])
async def incident_snapshot(
    incident_id: str,
    svc: Service,
    identity: Annotated[
        Principal, Depends(require_roles("dispatcher", "hospital", "crew", "auditor"))
    ],
) -> dict[str, Any]:
    await _require_operational_incident_scope(svc, identity, incident_id)
    return await svc.incident_snapshot(incident_id)


@router.get("/incidents/{incident_id}/events", tags=["events"])
async def incident_events(
    incident_id: str,
    svc: Service,
    identity: Annotated[
        Principal, Depends(require_roles("dispatcher", "hospital", "crew", "auditor"))
    ],
    after_sequence: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    await _require_operational_incident_scope(svc, identity, incident_id)
    return {
        "items": await svc.incident_events(incident_id, after_sequence),
        "after_sequence": after_sequence,
    }


@router.get("/locations/candidates", tags=["intake"])
async def location_candidates(
    svc: Service,
    _: Annotated[Principal, Depends(require_roles("dispatcher"))],
    phrase: Annotated[str, Query(min_length=1, max_length=240)],
) -> dict[str, Any]:
    return {"items": await svc.location_candidates(phrase)}


@router.post("/incidents/{incident_id}/text-input", tags=["intake"])
async def add_text_input(
    incident_id: str,
    body: TextInput,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.add_text_input(
        incident_id,
        text=body.text,
        expected_version=body.expected_incident_version,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/intake/actions/analyze", tags=["intake"])
async def analyze_intake(
    incident_id: str,
    body: AnalyzeIntake,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.analyze_intake(
        incident_id,
        expected_incident_version=body.expected_incident_version,
        expected_intake_revision=body.expected_intake_revision,
        provider=body.provider,
        remote_processing_acknowledged=body.remote_processing_acknowledged,
        actor=identity.subject,
    )


@router.patch("/incidents/{incident_id}/intake-draft", tags=["intake"])
async def patch_intake(
    incident_id: str,
    body: IntakePatch,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.update_intake_draft(
        incident_id,
        patch=body.fields,
        expected_version=body.expected_incident_version,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/intake/actions/request-clarification", tags=["intake"])
async def request_clarification(
    incident_id: str,
    body: Clarification,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.request_clarification(
        incident_id,
        expected_version=body.expected_incident_version,
        question=body.question,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/intake/actions/confirm", tags=["intake"])
async def confirm_intake(
    incident_id: str,
    body: ConfirmIntake,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.confirm_intake(
        incident_id,
        expected_version=body.expected_incident_version,
        category=body.category,
        urgency=body.urgency,
        location_candidate_id=body.location_candidate_id,
        latitude=body.latitude,
        longitude=body.longitude,
        location_label=body.location_label,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/allocation-plans", status_code=201, tags=["allocation"])
async def create_allocation_plan(
    incident_id: str,
    body: CreateAllocationPlan,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.create_allocation_plan(
        incident_id, expected_version=body.expected_incident_version, actor=identity.subject
    )


@router.get("/incidents/{incident_id}/allocation-plans/latest", tags=["allocation"])
async def latest_plan(
    incident_id: str,
    svc: Service,
    identity: Annotated[Principal, Depends(require_roles("dispatcher", "auditor"))],
) -> dict[str, Any]:
    await _require_operational_incident_scope(svc, identity, incident_id)
    return await svc.latest_allocation_plan(incident_id)


@router.post("/incidents/{incident_id}/dispatch-decisions", tags=["allocation"])
async def dispatch_decision(
    incident_id: str,
    body: DispatchDecision,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.plan_version)
    assert identity is not None
    return await svc.approve_dispatch(
        incident_id,
        allocation_plan_id=body.allocation_plan_id,
        candidate_id=body.candidate_id,
        plan_version=body.plan_version,
        ambulance_version=body.ambulance_version,
        hospital_snapshot_version=body.hospital_snapshot_version,
        decision=body.decision,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/manual-assignments", tags=["allocation"])
async def manual_assignment(
    incident_id: str,
    body: ManualAssignment,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.create_manual_assignment(
        incident_id,
        expected_incident_version=body.expected_incident_version,
        ambulance_id=body.ambulance_id,
        ambulance_version=body.ambulance_version,
        hospital_id=body.hospital_id,
        hospital_version=body.hospital_version,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/destination-offers", tags=["allocation"])
async def destination_offer(
    incident_id: str,
    body: CreateDestinationOffer,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.create_destination_offer(
        incident_id,
        expected_incident_version=body.expected_incident_version,
        assignment_id=body.assignment_id,
        assignment_version=body.assignment_version,
        hospital_id=body.hospital_id,
        hospital_version=body.hospital_version,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/destination-decisions", tags=["allocation"])
async def destination_decision(
    incident_id: str,
    body: DestinationDecision,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.decide_destination(
        incident_id,
        expected_incident_version=body.expected_incident_version,
        assignment_id=body.assignment_id,
        assignment_version=body.assignment_version,
        replacement_reservation_id=body.replacement_reservation_id,
        reservation_version=body.reservation_version,
        decision=body.decision,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.get("/hospital/me/offers", tags=["hospital"])
async def hospital_offers(
    svc: Service,
    identity: Annotated[Principal, Depends(require_roles("hospital", "dispatcher"))],
    state: str | None = None,
) -> dict[str, Any]:
    global_operator = not identity.roles.isdisjoint({"admin", "dispatcher"})
    if not global_operator and "hospital" in identity.roles and not identity.hospital_code:
        raise ApplicationError(
            "HOSPITAL_SCOPE_REQUIRED",
            "A hospital demo identity must include X-Demo-Hospital.",
            status_code=403,
        )
    return {
        "items": await svc.hospital_offers(
            state=state,
            hospital_code=None if global_operator else identity.hospital_code,
        )
    }


@router.get("/hospital/offers/{offer_id}", tags=["hospital"])
async def hospital_offer(
    offer_id: str,
    svc: Service,
    identity: Annotated[Principal, Depends(require_roles("hospital", "dispatcher"))],
) -> dict[str, Any]:
    await _require_hospital_scope(svc, identity, offer_id, allow_dispatcher=True)
    return await svc.hospital_offer(offer_id)


async def _offer_action(
    action: str,
    offer_id: str,
    body: VersionedAction,
    svc: LastMileService,
    identity: Principal,
) -> dict[str, Any]:
    await _require_hospital_scope(svc, identity, offer_id)
    if action == "hold":
        return await svc.hold_offer(
            offer_id, expected_version=body.expected_version, actor=identity.subject
        )
    if action == "accept":
        return await svc.accept_offer(
            offer_id, expected_version=body.expected_version, actor=identity.subject
        )
    return await svc.reject_or_withdraw_offer(
        offer_id,
        expected_version=body.expected_version,
        reason_code=body.reason_code or "HOSPITAL_REJECTED",
        actor=identity.subject,
    )


@router.post("/hospital/offers/{offer_id}/actions/{action}", tags=["hospital"])
async def hospital_offer_action(
    offer_id: str,
    action: str,
    body: VersionedAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("hospital"))] = None,
) -> dict[str, Any]:
    if action not in {"hold", "accept", "reject"}:
        raise ApplicationError(
            "UNKNOWN_HOSPITAL_ACTION", "Unsupported hospital offer action.", status_code=404
        )
    _check_header(if_match, body.expected_version)
    assert identity is not None
    return await _offer_action(action, offer_id, body, svc, identity)


@router.post("/hospital/reservations/{reservation_id}/actions/withdraw", tags=["hospital"])
async def withdraw_reservation(
    reservation_id: str,
    body: VersionedAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("hospital"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_version)
    assert identity is not None
    await _require_hospital_scope(svc, identity, reservation_id)
    return await svc.reject_or_withdraw_offer(
        reservation_id,
        expected_version=body.expected_version,
        reason_code=body.reason_code or "SIMULATED_CAPACITY_CHANGE",
        actor=identity.subject,
        withdrawal=True,
    )


@router.post("/hospital/reservations/{reservation_id}/actions/release", tags=["hospital"])
async def release_reservation(
    reservation_id: str,
    body: VersionedAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_version)
    if not body.reason_code:
        raise ApplicationError(
            "RELEASE_REASON_REQUIRED",
            "A stable reason code is required to release a reservation.",
            status_code=422,
        )
    assert identity is not None
    return await svc.release_reservation(
        reservation_id,
        expected_version=body.expected_version,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post(
    "/hospital/reservations/{reservation_id}/actions/acknowledge-prealert", tags=["hospital"]
)
async def acknowledge_prealert(
    reservation_id: str,
    body: VersionedAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("hospital"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_version)
    assert identity is not None
    await _require_hospital_scope(svc, identity, reservation_id)
    return await svc.acknowledge_prealert(
        reservation_id, expected_version=body.expected_version, actor=identity.subject
    )


@router.patch("/hospital/checklist-items/{item_id}", tags=["hospital"])
async def update_hospital_checklist_item(
    item_id: str,
    body: HospitalChecklistPatch,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("hospital"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_version)
    assert identity is not None
    if not identity.hospital_code:
        raise ApplicationError(
            "HOSPITAL_SCOPE_REQUIRED",
            "A hospital demo identity must include X-Demo-Hospital.",
            status_code=403,
        )
    return await svc.update_hospital_checklist_item(
        item_id,
        expected_version=body.expected_version,
        acknowledged=body.acknowledged,
        reason_code=body.reason_code,
        actor=identity.subject,
        hospital_code=identity.hospital_code,
    )


@router.get("/crew/me/mission", tags=["crew"])
async def crew_mission(
    svc: Service,
    identity: Annotated[Principal, Depends(require_roles("crew", "dispatcher"))],
) -> dict[str, Any] | None:
    global_operator = not identity.roles.isdisjoint({"admin", "dispatcher"})
    if not global_operator and "crew" in identity.roles and not identity.ambulance_code:
        raise ApplicationError(
            "AMBULANCE_SCOPE_REQUIRED",
            "A crew demo identity must include X-Demo-Ambulance.",
            status_code=403,
        )
    return await svc.crew_mission(
        ambulance_code=None if global_operator else identity.ambulance_code
    )


@router.post("/assignments/{assignment_id}/actions/{action}", tags=["crew"])
async def assignment_action(
    assignment_id: str,
    action: str,
    body: VersionedAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[
        Principal | None, Depends(require_roles("crew", "hospital", "dispatcher"))
    ] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_version)
    assert identity is not None
    if action == "release":
        if identity.roles.isdisjoint({"dispatcher", "admin"}):
            raise ApplicationError(
                "DISPATCHER_RELEASE_REQUIRED",
                "Only dispatcher scope can release an active assignment.",
                status_code=403,
            )
        if not body.reason_code:
            raise ApplicationError(
                "RELEASE_REASON_REQUIRED",
                "A stable reason code is required to release an assignment.",
                status_code=422,
            )
        return await svc.release_assignment(
            assignment_id,
            expected_version=body.expected_version,
            reason_code=body.reason_code,
            actor=identity.subject,
        )
    if action == "confirm-handoff":
        if identity.roles.isdisjoint({"hospital", "admin"}):
            raise ApplicationError(
                "HOSPITAL_CONFIRMATION_REQUIRED",
                "Only hospital scope confirms handoff.",
                status_code=403,
            )
        scope_role = "hospital"
    elif action in {
        "acknowledge",
        "arrived-scene",
        "pickup-complete",
        "arrived-hospital",
        "report-problem",
    }:
        if identity.roles.isdisjoint({"crew", "admin"}):
            raise ApplicationError(
                "CREW_ACTION_REQUIRED",
                "Only the assigned crew scope may perform this mission action.",
                status_code=403,
            )
        scope_role = "crew"
    else:
        raise ApplicationError(
            "UNKNOWN_ASSIGNMENT_ACTION",
            "Unsupported assignment action.",
            status_code=404,
        )
    await _require_assignment_scope(svc, identity, assignment_id, scope_role)
    return await svc.assignment_action(
        assignment_id,
        action=action,
        expected_version=body.expected_version,
        actor=identity.subject,
        reason_code=body.reason_code,
    )


@router.post("/hospital/assignments/{assignment_id}/actions/confirm-handoff", tags=["hospital"])
async def hospital_confirm_handoff(
    assignment_id: str,
    body: VersionedAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("hospital"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_version)
    assert identity is not None
    await _require_assignment_scope(svc, identity, assignment_id, "hospital")
    return await svc.assignment_action(
        assignment_id,
        action="confirm-handoff",
        expected_version=body.expected_version,
        actor=identity.subject,
        reason_code=body.reason_code,
    )


@router.post("/assignments/{assignment_id}/telemetry", tags=["crew"])
async def telemetry(
    assignment_id: str,
    body: Telemetry,
    svc: Service,
    _: MutationKey,
    identity: Annotated[Principal | None, Depends(require_roles("crew"))] = None,
) -> dict[str, Any]:
    assert identity is not None
    await _require_assignment_scope(svc, identity, assignment_id, "crew")
    return await svc.update_telemetry(
        assignment_id,
        latitude=body.latitude,
        longitude=body.longitude,
        speed_kmh=body.speed_kmh,
        actor=identity.subject,
    )


@router.get("/incidents/{incident_id}/routes", tags=["routing"])
async def routes(
    incident_id: str,
    svc: Service,
    identity: Annotated[
        Principal, Depends(require_roles("dispatcher", "hospital", "crew", "auditor"))
    ],
) -> dict[str, Any]:
    await _require_operational_incident_scope(svc, identity, incident_id)
    return {"items": await svc.incident_routes(incident_id)}


@router.post("/routes/{route_id}/actions/request-replan", tags=["routing"])
async def replan_route(
    route_id: str,
    body: RouteReplan,
    svc: Service,
    _: MutationKey,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher", "crew"))] = None,
) -> dict[str, Any]:
    assert identity is not None
    if "crew" in identity.roles and identity.roles.isdisjoint({"dispatcher", "admin"}):
        scope = await svc.route_scope(route_id)
        if not identity.ambulance_code:
            raise ApplicationError(
                "AMBULANCE_SCOPE_REQUIRED",
                "A crew demo identity must include X-Demo-Ambulance.",
                status_code=403,
            )
        if scope["ambulance_code"] != identity.ambulance_code:
            raise ApplicationError(
                "AMBULANCE_SCOPE_FORBIDDEN",
                "The route belongs to another ambulance scope.",
                status_code=403,
            )
    return await svc.replan_route(route_id, reason_code=body.reason_code, actor=identity.subject)


@router.get("/simulation/status", tags=["simulation"])
async def simulation_status(
    svc: Service,
    _: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor")),
    ],
) -> dict[str, Any]:
    return await svc.simulation_status()


@router.post("/simulation/actions/emergency-stop-priority", tags=["simulation"])
async def stop_priority(
    body: PriorityStop,
    svc: Service,
    _: MutationKey,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    assert identity is not None
    return await svc.emergency_stop_priority(actor=identity.subject, reason_code=body.reason_code)


@router.post("/incidents/{incident_id}/actions/cancel", tags=["incidents"])
async def cancel_incident(
    incident_id: str,
    body: IncidentAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.cancel_incident(
        incident_id,
        expected_version=body.expected_incident_version,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post("/incidents/{incident_id}/actions/close", tags=["incidents"])
async def close_incident(
    incident_id: str,
    body: IncidentAction,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.close_incident(
        incident_id, expected_version=body.expected_incident_version, actor=identity.subject
    )


@router.post("/incidents/{incident_id}/manual-intervention/actions/resolve", tags=["incidents"])
async def resolve_manual_intervention(
    incident_id: str,
    body: ResolveManualIntervention,
    svc: Service,
    _: MutationKey,
    if_match: IfMatch = None,
    identity: Annotated[Principal | None, Depends(require_roles("dispatcher"))] = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    assert identity is not None
    return await svc.resolve_manual_intervention(
        incident_id,
        expected_version=body.expected_incident_version,
        resume_status=body.resume_status,
        reason_code=body.reason_code,
        actor=identity.subject,
    )


@router.post("/research/experiment-runs", status_code=201, tags=["research"])
async def create_experiment(
    body: ExperimentRunCreate,
    svc: Service,
    _: MutationKey,
    identity: Annotated[Principal | None, Depends(require_roles("researcher"))] = None,
) -> dict[str, Any]:
    return await svc.create_experiment_run(
        experiment_type=body.experiment_type,
        seed=body.seed,
        repetitions=body.repetitions,
        manifest=body.manifest,
    )


@router.get("/research/experiment-runs", tags=["research"])
async def list_experiments(
    svc: Service,
    _: Annotated[Principal, Depends(require_roles("researcher", "auditor"))],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    return {"items": (await svc.list_experiment_runs())[:limit]}


@router.get("/research/experiment-runs/{run_id}", tags=["research"])
async def get_experiment(
    run_id: str,
    svc: Service,
    _: Annotated[Principal, Depends(require_roles("researcher", "auditor"))],
) -> dict[str, Any]:
    return await svc.experiment_run(run_id)


@router.post("/research/exports", status_code=201, tags=["research"])
async def create_export(
    body: ResearchExport,
    svc: Service,
    _: MutationKey,
    identity: Annotated[Principal | None, Depends(require_roles("researcher"))] = None,
) -> dict[str, Any]:
    return await svc.create_research_export(body.run_ids)


@router.get("/agent-runtime/manifest", tags=["agents"])
async def agent_runtime_manifest(
    svc: Service,
    _: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor")),
    ],
) -> dict[str, object]:
    return svc.agent_runtime.manifest()


@router.post(
    "/incidents/{incident_id}/agent-proposals",
    status_code=201,
    tags=["agents"],
)
async def create_agent_proposal(
    incident_id: str,
    body: CreateAgentProposal,
    svc: Service,
    _: MutationKey,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher")),
    ],
    if_match: IfMatch = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    _require_agent_owner_role(identity, body.owner)
    await _require_agent_incident_scope(svc, identity, incident_id)
    parameters = ProposalParameters(
        hospital_response=HospitalResponse(body.hospital_response),
        response_reason_code=body.response_reason_code,
        proposed_hold_expiry=body.proposed_hold_expiry,
        mobility_leg=RouteLeg(body.mobility_leg) if body.mobility_leg else None,
        request_replan=body.request_replan,
        priority_request_id=body.priority_request_id,
    )
    return await svc.agent_runtime.propose_current(
        incident_id,
        body.owner,
        body.expected_incident_version,
        context=ProposalContext(identity.subject, datetime.now(UTC)),
        parameters=parameters,
    )


@router.get("/incidents/{incident_id}/agent-proposals", tags=["agents"])
async def list_agent_proposals(
    incident_id: str,
    svc: Service,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor")),
    ],
) -> dict[str, Any]:
    await _require_agent_incident_scope(svc, identity, incident_id)
    return {"items": await svc.agent_runtime.list_decisions(incident_id)}


@router.get("/agent-proposals/{decision_id}", tags=["agents"])
async def get_agent_proposal(
    decision_id: str,
    svc: Service,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor")),
    ],
) -> dict[str, Any]:
    decision = await svc.agent_runtime.get_decision(decision_id)
    await _require_agent_incident_scope(svc, identity, str(decision["incident_id"]))
    return decision


@router.post("/agent-proposals/{decision_id}/gate-decisions", tags=["agents"])
async def decide_agent_proposal_gate(
    decision_id: str,
    body: DecideAgentGate,
    svc: Service,
    _: MutationKey,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher")),
    ],
    if_match: IfMatch = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    decision = await svc.agent_runtime.get_decision(decision_id)
    await _require_agent_incident_scope(svc, identity, str(decision["incident_id"]))
    return await svc.agent_runtime.decide_gate(
        decision_id,
        approve=body.decision == "approve",
        actor_id=identity.subject,
        actor_role=_human_role(identity, body.acting_role),
        expected_incident_version=body.expected_incident_version,
        reason_code=body.reason_code,
        decided_at=datetime.now(UTC),
    )


@router.get("/incidents/{incident_id}/workflow-commands", tags=["agents"])
async def list_workflow_commands(
    incident_id: str,
    svc: Service,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor")),
    ],
) -> dict[str, Any]:
    await _require_agent_incident_scope(svc, identity, incident_id)
    return {"items": await svc.agent_runtime.list_commands(incident_id)}


@router.get("/workflow-commands/{command_id}", tags=["agents"])
async def get_workflow_command(
    command_id: str,
    svc: Service,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher", "auditor")),
    ],
) -> dict[str, Any]:
    command = await svc.agent_runtime.get_command(command_id)
    await _require_agent_incident_scope(svc, identity, str(command["incident_id"]))
    return command


@router.post("/workflow-commands/{command_id}/commit", tags=["agents"])
async def commit_workflow_command(
    command_id: str,
    body: CommitWorkflowCommand,
    svc: Service,
    _: MutationKey,
    identity: Annotated[
        Principal,
        Depends(require_roles("dispatcher", "hospital", "crew", "researcher")),
    ],
    if_match: IfMatch = None,
) -> dict[str, Any]:
    _check_header(if_match, body.expected_incident_version)
    command = await svc.agent_runtime.get_command(command_id)
    _require_agent_owner_role(identity, str(command["owner"]))
    await _require_agent_incident_scope(svc, identity, str(command["incident_id"]))
    return await svc.agent_runtime.commit_command(
        command_id,
        expected_incident_version=body.expected_incident_version,
        actor_id=identity.subject,
        actor_role=next(iter(sorted(identity.roles))),
        reason_code=body.reason_code,
        committed_at=datetime.now(UTC),
    )
