"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, cast

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import Counter, Histogram, make_asgi_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.api.dependencies import Principal
from backend.app.api.v1.router import router as v1_router
from backend.app.application.errors import ApplicationError
from backend.app.application.service import LastMileService
from backend.app.audio.service import SyntheticAudioService
from backend.app.observability import TelemetryRuntime, safe_code, safe_http_route
from backend.app.operational_metrics import observe_websocket
from backend.app.persistence.database import Database
from backend.app.persistence.models import IdempotencyRecord
from backend.app.security import (
    TICKET_PROTOCOL_PREFIX,
    EventStreamTicketError,
    EventStreamTicketStore,
    OIDCConfig,
    OIDCValidationError,
    OIDCValidator,
    origin_is_allowed,
)
from backend.app.settings import Settings, get_settings
from backend.app.storage import build_ordinary_object_store

REQUESTS = Counter(
    "last_mile_http_requests_total",
    "HTTP request count",
    ["method", "route", "status"],
)
LATENCY = Histogram(
    "last_mile_http_request_duration_seconds",
    "HTTP request duration",
    ["method", "route"],
)


def _problem(
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
    correlation_id: str,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "type": f"https://last-mile.local/problems/{code.lower().replace('_', '-')}",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
        "correlation_id": correlation_id,
        **(extra or {}),
    }


def _apply_safety_headers(response: Response, correlation_id: str) -> Response:
    response.headers["X-Correlation-ID"] = correlation_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "microphone=(), camera=(), geolocation=(self)"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'"
    )
    response.headers["X-Simulation-Only"] = "true"
    return response


def _idempotency_authorization_fingerprint(identity: Principal) -> bytes:
    """Bind a replay to the current granted roles and fictional resource scopes."""

    return json.dumps(
        {
            "policy": "idempotency-authorization-v1",
            "roles": sorted(identity.roles),
            "hospital_code": identity.hospital_code,
            "ambulance_code": identity.ambulance_code,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


async def _websocket_incident_allowed(
    service: LastMileService, identity: Principal, incident_id: str
) -> bool:
    """Apply the same fictional resource scopes to event subscriptions."""

    if not identity.roles.isdisjoint({"admin", "dispatcher", "auditor"}):
        return True
    try:
        snapshot = await service.incident_snapshot(incident_id)
        resources = await service.resources()
    except ApplicationError:
        return False

    if "hospital" in identity.roles and identity.hospital_code:
        reservation = snapshot.get("reservation")
        hospital_id = reservation.get("hospital_id") if isinstance(reservation, dict) else None
        if any(
            item.get("id") == hospital_id and item.get("code") == identity.hospital_code
            for item in resources.get("hospitals", [])
        ):
            return True

    if "crew" in identity.roles and identity.ambulance_code:
        assignment = snapshot.get("assignment")
        ambulance_id = assignment.get("ambulance_id") if isinstance(assignment, dict) else None
        if any(
            item.get("id") == ambulance_id and item.get("code") == identity.ambulance_code
            for item in resources.get("ambulances", [])
        ):
            return True
    return False


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()
    database = Database(config)
    service = LastMileService(config, database)
    ordinary_object_store = build_ordinary_object_store(config)
    synthetic_audio = SyntheticAudioService(config, database, ordinary_object_store)
    telemetry = TelemetryRuntime(config)
    oidc_validator = OIDCValidator(
        OIDCConfig(
            issuer=config.oidc_issuer,
            audience=config.oidc_audience,
            jwks_url=config.oidc_internal_jwks_url,
            client_id=config.oidc_client_id,
        ),
        allowed_jwks_hosts=frozenset(config.oidc_allowed_jwks_hosts),
    )
    event_stream_tickets = (
        EventStreamTicketStore.from_settings(config)
        if config.valkey_ephemeral_url is not None
        else None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = config
        app.state.database = database
        app.state.service = service
        app.state.synthetic_audio_service = synthetic_audio
        app.state.oidc_validator = oidc_validator
        app.state.event_stream_tickets = event_stream_tickets
        app.state.telemetry = telemetry
        await service.initialize()
        telemetry.emit_operational_event(
            "application.started",
            operation="application.lifecycle",
            component="api",
            outcome="success",
        )
        yield
        telemetry.emit_operational_event(
            "application.stopping",
            operation="application.lifecycle",
            component="api",
            outcome="success",
        )
        await database.close()
        if event_stream_tickets is not None:
            await event_stream_tickets.close()
        await asyncio.to_thread(telemetry.shutdown)

    app = FastAPI(
        title="Last Mile Mumbai API",
        summary="Five-agent, human-authorized emergency-response simulation",
        description=(
            "Academic simulation only. This API is not a medical device, emergency service, "
            "diagnostic system, or real signal-control interface."
        ),
        version=config.app_version,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
    )
    app.state.settings = config
    app.state.database = database
    app.state.service = service
    app.state.synthetic_audio_service = synthetic_audio
    app.state.oidc_validator = oidc_validator
    app.state.event_stream_tickets = event_stream_tickets
    app.state.telemetry = telemetry
    websocket_active = 0
    websocket_lock = asyncio.Lock()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Accept",
            "Authorization",
            "Cache-Control",
            "Content-Type",
            "Idempotency-Key",
            "If-Match",
            "X-CSRF-Token",
            "X-Demo-Role",
            "X-Demo-Subject",
            "X-Demo-Hospital",
            "X-Demo-Ambulance",
            "X-Content-SHA256",
            "traceparent",
        ],
        expose_headers=["ETag", "Idempotency-Replayed", "X-Correlation-ID", "traceparent"],
    )

    @app.middleware("http")
    async def safety_and_observability(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        correlation_id = (
            getattr(request.state, "correlation_id", None)
            or request.headers.get("X-Correlation-ID")
            or str(uuid.uuid4())
        )
        request.state.correlation_id = correlation_id
        clock = perf_counter()
        status_code = 500
        route_path = "unmatched"
        method = safe_code(request.method, fallback="other").upper()
        exemplar: dict[str, str] | None = None
        with telemetry.start_http_span(request.headers) as span:
            try:
                response = await call_next(request)
                status_code = response.status_code
                route = request.scope.get("route")
                route_path = safe_http_route(getattr(route, "path", None))
                telemetry.finish_http_span(
                    span,
                    method=method,
                    status_code=status_code,
                )
                exemplar = telemetry.metric_exemplar()
                if telemetry.enabled:
                    traceparent = telemetry.response_traceparent()
                    if traceparent is not None:
                        response.headers["traceparent"] = traceparent
                return _apply_safety_headers(response, correlation_id)
            except Exception as exc:
                telemetry.finish_http_span(span, method=method, status_code=500)
                telemetry.emit_operational_event(
                    "http.request.failed",
                    operation=f"http.{method.lower()}",
                    component="api",
                    outcome="error",
                    error_code=type(exc).__name__,
                )
                exemplar = telemetry.metric_exemplar()
                raise
            finally:
                REQUESTS.labels(method, route_path, str(status_code)).inc(
                    exemplar=exemplar
                )
                LATENCY.labels(method, route_path).observe(
                    perf_counter() - clock,
                    exemplar=exemplar,
                )

    @app.middleware("http")
    async def idempotency_replay(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        request.state.correlation_id = correlation_id
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return await call_next(request)
        if (
            request.method == "PUT"
            and request.url.path.startswith(f"{config.api_prefix}/audio-sessions/")
            and "/chunks/" in request.url.path
        ):
            # Chunk replay is content-addressed and enforced by the audio domain.
            # Bypassing generic response caching preserves bounded streaming: the
            # middleware must never buffer an attacker-sized media body first.
            return await call_next(request)
        key = request.headers.get("Idempotency-Key")
        if not key:
            return await call_next(request)
        if len(key) > 200:
            return _apply_safety_headers(
                JSONResponse(
                    status_code=400,
                    media_type="application/problem+json",
                    content=_problem(
                        status=400,
                        code="INVALID_IDEMPOTENCY_KEY",
                        title="Invalid idempotency key",
                        detail="Idempotency-Key is too long.",
                        correlation_id=correlation_id,
                    ),
                ),
                correlation_id,
            )

        if config.demo_auth_enabled:
            role = request.headers.get("X-Demo-Role", "admin").lower()
            if role not in {"dispatcher", "hospital", "crew", "researcher", "admin", "auditor"}:
                return await call_next(request)
            identity = Principal(
                subject=request.headers.get("X-Demo-Subject", f"demo-{role}"),
                roles=frozenset({role}),
                hospital_code=request.headers.get("X-Demo-Hospital"),
                ambulance_code=request.headers.get("X-Demo-Ambulance"),
            )
            principal_namespace = f"demo:{hashlib.sha256(identity.subject.encode()).hexdigest()}"
        else:
            try:
                request_validator = cast(OIDCValidator, request.app.state.oidc_validator)
                validated = await request_validator.validate_authorization(
                    request.headers.get("Authorization")
                )
            except OIDCValidationError:
                # The route dependency returns the normalized authentication
                # problem.  Never allocate an idempotency row to an unverified
                # bearer value.
                return await call_next(request)
            identity = Principal(
                subject=validated.subject,
                roles=validated.roles,
                hospital_code=validated.hospital_code,
                ambulance_code=validated.ambulance_code,
                token_expires_at=validated.token_expires_at,
            )
            namespace_material = f"{config.oidc_issuer}\0{validated.subject}".encode()
            principal_namespace = f"oidc:{hashlib.sha256(namespace_material).hexdigest()}"
        request.state.principal = identity

        content_length = request.headers.get("Content-Length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = -1
            if declared_length < 0 or declared_length > config.idempotency_max_body_bytes:
                return _apply_safety_headers(
                    JSONResponse(
                        status_code=413,
                        media_type="application/problem+json",
                        content=_problem(
                            status=413,
                            code="REQUEST_BODY_TOO_LARGE",
                            title="Request body too large",
                            detail="The mutation body exceeds the configured bounded size.",
                            correlation_id=correlation_id,
                        ),
                    ),
                    correlation_id,
                )

        body = await request.body()
        if len(body) > config.idempotency_max_body_bytes:
            return _apply_safety_headers(
                JSONResponse(
                    status_code=413,
                    media_type="application/problem+json",
                    content=_problem(
                        status=413,
                        code="REQUEST_BODY_TOO_LARGE",
                        title="Request body too large",
                        detail="The mutation body exceeds the configured bounded size.",
                        correlation_id=correlation_id,
                    ),
                ),
                correlation_id,
            )
        material = b"\n".join(
            (
                request.method.encode(),
                request.url.path.encode(),
                request.url.query.encode(),
                body,
                _idempotency_authorization_fingerprint(identity),
            )
        )
        request_hash = hashlib.sha256(material).hexdigest()
        pending_id = str(uuid.uuid4())

        async def existing_record() -> IdempotencyRecord | None:
            async with database.sessions() as session:
                return cast(
                    IdempotencyRecord | None,
                    await session.scalar(
                        select(IdempotencyRecord).where(
                            IdempotencyRecord.principal == principal_namespace,
                            IdempotencyRecord.key == key,
                        )
                    ),
                )

        existing = await existing_record()
        if existing is None:
            try:
                async with database.sessions.begin() as session:
                    session.add(
                        IdempotencyRecord(
                            id=pending_id,
                            principal=principal_namespace,
                            key=key,
                            request_hash=request_hash,
                            response_status=0,
                            response_body={},
                        )
                    )
            except IntegrityError:
                existing = await existing_record()

        if existing is not None:
            if existing.request_hash != request_hash:
                return _apply_safety_headers(
                    JSONResponse(
                        status_code=409,
                        media_type="application/problem+json",
                        content=_problem(
                            status=409,
                            code="IDEMPOTENCY_KEY_REUSED",
                            title="Idempotency key reused",
                            detail="The same key was already used for a different request.",
                            correlation_id=correlation_id,
                        ),
                    ),
                    correlation_id,
                )
            if existing.response_status == 0:
                created_at = existing.created_at
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=UTC)
                pending_age = (datetime.now(UTC) - created_at).total_seconds()
                if pending_age >= config.idempotency_pending_ttl_s:
                    unknown_body = _problem(
                        status=409,
                        code="IDEMPOTENT_COMMAND_OUTCOME_UNKNOWN",
                        title="Command outcome requires reconciliation",
                        detail=(
                            "The prior command lease expired without a recorded response. "
                            "Do not retry automatically; refresh authoritative state and "
                            "request operator review."
                        ),
                        correlation_id=correlation_id,
                    )
                    terminal_status = 409
                    terminal_body = unknown_body
                    async with database.sessions.begin() as session:
                        stale = await session.get(
                            IdempotencyRecord, existing.id, with_for_update=True
                        )
                        if stale is not None and stale.response_status == 0:
                            stale.response_status = 409
                            stale.response_body = unknown_body
                        elif stale is not None:
                            terminal_status = stale.response_status
                            terminal_body = stale.response_body
                    terminal = JSONResponse(
                        status_code=terminal_status,
                        media_type=("application/problem+json" if terminal_status == 409 else None),
                        content=terminal_body,
                    )
                    terminal.headers["Idempotency-Replayed"] = "true"
                    return _apply_safety_headers(terminal, correlation_id)
                return _apply_safety_headers(
                    JSONResponse(
                        status_code=423,
                        media_type="application/problem+json",
                        content=_problem(
                            status=423,
                            code="IDEMPOTENT_COMMAND_IN_PROGRESS",
                            title="Command in progress",
                            detail="An identical command is already being processed.",
                            correlation_id=correlation_id,
                        ),
                    ),
                    correlation_id,
                )
            replay = JSONResponse(
                status_code=existing.response_status,
                content=existing.response_body,
            )
            replay.headers["Idempotency-Replayed"] = "true"
            return _apply_safety_headers(replay, correlation_id)

        try:
            response = await call_next(request)
            chunks = [chunk async for chunk in response.body_iterator]  # type: ignore[attr-defined]
            response_bytes = b"".join(
                chunk.encode("utf-8") if isinstance(chunk, str) else chunk for chunk in chunks
            )
            try:
                parsed = json.loads(response_bytes) if response_bytes else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                parsed = {"raw_text": response_bytes.decode("utf-8", errors="replace")}
            stored = parsed if isinstance(parsed, dict) else {"value": parsed}
            if response.status_code in {401, 403}:
                async with database.sessions.begin() as session:
                    record = await session.get(IdempotencyRecord, pending_id, with_for_update=True)
                    if record is not None:
                        await session.delete(record)
            else:
                async with database.sessions.begin() as session:
                    record = await session.get(IdempotencyRecord, pending_id, with_for_update=True)
                    if record is not None:
                        record.response_status = response.status_code
                        record.response_body = stored
            headers = {
                name: value
                for name, value in response.headers.items()
                if name.lower() != "content-length"
            }
            return Response(
                content=response_bytes,
                status_code=response.status_code,
                headers=headers,
                media_type=response.media_type,
            )
        except Exception:
            async with database.sessions.begin() as session:
                record = await session.get(IdempotencyRecord, pending_id, with_for_update=True)
                if record is not None:
                    record.response_status = 500
                    record.response_body = {
                        "code": "IDEMPOTENT_COMMAND_FAILED",
                        "detail": "The command failed and requires operator review before retry.",
                    }
            raise

    @app.exception_handler(ApplicationError)
    async def application_error(request: Request, exc: ApplicationError) -> JSONResponse:
        correlation_id = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        return JSONResponse(
            status_code=exc.status_code,
            media_type="application/problem+json",
            content=_problem(
                status=exc.status_code,
                code=exc.code,
                title=exc.code.replace("_", " ").title(),
                detail=exc.detail,
                correlation_id=correlation_id,
                extra=exc.extra,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        correlation_id = getattr(request.state, "correlation_id", str(uuid.uuid4()))
        fields = [
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "code": error["type"],
                "message": error["msg"],
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            media_type="application/problem+json",
            content=_problem(
                status=422,
                code="REQUEST_VALIDATION_FAILED",
                title="Request validation failed",
                detail="One or more request fields are invalid.",
                correlation_id=correlation_id,
                extra={"field_errors": fields},
            ),
        )

    app.include_router(v1_router, prefix=config.api_prefix)
    app.mount("/metrics", make_asgi_app())

    @app.get("/", include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "name": config.app_name,
            "version": config.app_version,
            "mode": "academic-simulation-only",
            "docs": "/api/docs",
        }

    @app.get("/health/live", include_in_schema=False)
    async def root_live() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/health/ready", include_in_schema=False)
    async def root_ready() -> dict[str, Any]:
        return await service.readiness()

    @app.websocket("/ws/v1/events")
    async def events(websocket: WebSocket) -> None:
        nonlocal websocket_active
        origin = websocket.headers.get("origin")
        if not origin_is_allowed(origin, config.cors_origins):
            observe_websocket("rejected_origin")
            await websocket.close(code=4403)
            return

        accepted_subprotocol: str | None = None
        connection_expires_at: datetime | None = None
        bound_incident_id: str | None = None
        bound_after_sequence: int | None = None
        if config.demo_auth_enabled:
            role = websocket.headers.get("x-demo-role", "admin").lower()
            if role not in {"dispatcher", "hospital", "crew", "researcher", "admin", "auditor"}:
                await websocket.close(code=4401)
                return
            identity = Principal(
                subject=websocket.headers.get("x-demo-subject", f"demo-{role}"),
                roles=frozenset({role}),
                hospital_code=websocket.headers.get("x-demo-hospital"),
                ambulance_code=websocket.headers.get("x-demo-ambulance"),
            )
        else:
            offered_subprotocols = list(websocket.scope.get("subprotocols", []))
            if (
                len(offered_subprotocols) != 1
                or not offered_subprotocols[0].startswith(TICKET_PROTOCOL_PREFIX)
            ):
                observe_websocket("rejected_ticket")
                await websocket.close(code=4401)
                return
            tickets = getattr(websocket.app.state, "event_stream_tickets", None)
            if not isinstance(tickets, EventStreamTicketStore):
                observe_websocket("ticket_store_unavailable")
                await websocket.close(code=4401)
                return
            try:
                redeemed = await tickets.consume(
                    offered_subprotocols[0],
                    origin=origin,
                )
            except EventStreamTicketError:
                observe_websocket("ticket_store_unavailable")
                await websocket.close(code=4401)
                return
            if redeemed is None:
                observe_websocket("rejected_ticket")
                await websocket.close(code=4401)
                return
            identity = Principal(
                subject=redeemed.subject,
                roles=redeemed.roles,
                hospital_code=redeemed.hospital_code,
                ambulance_code=redeemed.ambulance_code,
                token_expires_at=redeemed.token_expires_at,
            )
            bound_incident_id = redeemed.incident_id
            bound_after_sequence = redeemed.after_sequence
            connection_expires_at = redeemed.expires_at
            if not await _websocket_incident_allowed(service, identity, bound_incident_id):
                observe_websocket("rejected_scope")
                await websocket.close(code=4403)
                return
            accepted_subprotocol = offered_subprotocols[0]

        async with websocket_lock:
            if websocket_active >= config.websocket_max_connections:
                observe_websocket("rejected_capacity")
                await websocket.close(code=4429)
                return
            websocket_active += 1

        counted = True
        try:
            await websocket.accept(subprotocol=accepted_subprotocol)
            observe_websocket("connected")
            raw_message = await asyncio.wait_for(websocket.receive_text(), timeout=10)
            if len(raw_message.encode("utf-8")) > config.websocket_max_message_bytes:
                await websocket.send_json({"type": "error", "code": "MESSAGE_TOO_LARGE"})
                await websocket.close(code=1009)
                return
            try:
                message = json.loads(raw_message)
            except json.JSONDecodeError:
                message = None
            if not isinstance(message, dict):
                await websocket.send_json({"type": "error", "code": "INVALID_MESSAGE"})
                await websocket.close(code=1008)
                return
            if message.get("type") != "subscribe" or not message.get("incident_id"):
                await websocket.send_json({"type": "error", "code": "SUBSCRIPTION_REQUIRED"})
                await websocket.close(code=1008)
                return
            incident_id = str(message["incident_id"])
            try:
                sequence = int(message.get("after_sequence", 0))
            except (TypeError, ValueError):
                await websocket.send_json({"type": "error", "code": "INVALID_SEQUENCE"})
                await websocket.close(code=1008)
                return
            if (
                not config.demo_auth_enabled
                and (
                    incident_id != bound_incident_id
                    or sequence != bound_after_sequence
                )
            ):
                await websocket.close(code=4403)
                return
            if not await _websocket_incident_allowed(service, identity, incident_id):
                await websocket.send_json({"type": "error", "code": "INCIDENT_SCOPE_FORBIDDEN"})
                await websocket.close(code=1008)
                return
            if sequence < 0:
                await websocket.send_json({"type": "error", "code": "INVALID_SEQUENCE"})
                await websocket.close(code=1008)
                return
            await websocket.send_json(
                {
                    "type": "subscribed",
                    "incident_id": incident_id,
                    "after_sequence": sequence,
                    "stream_cursor": f"demo:{incident_id}:{sequence}",
                }
            )
            observe_websocket("subscribed")
            heartbeat_tick = 0
            receive_timeout_s = 0.05
            while True:
                # Wait for peer state before opening a database session.  Some
                # ASGI servers and test transports cancel the handler as soon as
                # a disconnect is delivered; keeping that cancellation point
                # ahead of polling prevents an async DB checkout from being
                # interrupted and abandoned.
                try:
                    inbound = await asyncio.wait_for(websocket.receive(), timeout=receive_timeout_s)
                except TimeoutError:
                    pass
                else:
                    if inbound.get("type") == "websocket.disconnect":
                        return
                    await websocket.send_json({"type": "error", "code": "UNEXPECTED_MESSAGE"})
                    await websocket.close(code=1008)
                    return
                receive_timeout_s = 1.0
                if not await _websocket_incident_allowed(service, identity, incident_id):
                    await websocket.send_json({"type": "error", "code": "INCIDENT_SCOPE_REVOKED"})
                    await websocket.close(code=4403)
                    return
                if not config.demo_auth_enabled and connection_expires_at is not None:
                    if datetime.now(UTC) >= connection_expires_at:
                        await websocket.close(code=4001)
                        return
                rows = await service.incident_events(incident_id, sequence)
                for event in rows:
                    sequence = int(event["incident_sequence"])
                    await websocket.send_json(
                        {
                            "type": "event",
                            "stream_cursor": f"demo:{incident_id}:{sequence}",
                            "event": event,
                        }
                    )
                    observe_websocket("event_sent")
                heartbeat_tick += 1
                if heartbeat_tick >= 10:
                    await websocket.send_json(
                        {
                            "type": "heartbeat",
                            "stream_cursor": f"demo:{incident_id}:{sequence}",
                        }
                    )
                    observe_websocket("heartbeat_sent")
                    heartbeat_tick = 0
        except (TimeoutError, WebSocketDisconnect):
            return
        except ApplicationError as exc:
            await websocket.send_json({"type": "error", "code": exc.code})
            await websocket.close(code=1008)
        finally:
            if counted:
                async with websocket_lock:
                    websocket_active = max(0, websocket_active - 1)
                observe_websocket("disconnected")

    return app


app = create_app()


def run() -> None:
    config = get_settings()
    uvicorn.run(
        "backend.app.main:app",
        host="127.0.0.1",
        port=8000,
        reload=False,
        log_level=config.log_level.lower(),
        ws_max_size=config.websocket_max_message_bytes,
    )


if __name__ == "__main__":
    run()
