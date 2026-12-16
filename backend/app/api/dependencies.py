"""Demo-safe identity, authorization, and optimistic concurrency helpers."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, cast

from fastapi import Depends, Header, Request

from backend.app.application.errors import ApplicationError
from backend.app.application.service import LastMileService
from backend.app.audio.service import SyntheticAudioService
from backend.app.persistence.events import (
    bind_event_correlation_id,
    reset_event_correlation_id,
)
from backend.app.security import OIDCValidationError, OIDCValidator
from backend.app.settings import Settings


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str
    roles: frozenset[str]
    hospital_code: str | None
    ambulance_code: str | None
    token_expires_at: datetime | None = None

    @property
    def role(self) -> str:
        """Compatibility view, preferring a resource-scoped role when present."""

        if "hospital" in self.roles and self.hospital_code:
            return "hospital"
        if "crew" in self.roles and self.ambulance_code:
            return "crew"
        for candidate in ("admin", "dispatcher", "researcher", "auditor", "hospital", "crew"):
            if candidate in self.roles:
                return candidate
        return "unauthorized"


def service(request: Request) -> LastMileService:
    return cast(LastMileService, request.app.state.service)


def settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def synthetic_audio_service(request: Request) -> SyntheticAudioService:
    return cast(SyntheticAudioService, request.app.state.synthetic_audio_service)


async def principal(
    request: Request,
    x_demo_subject: Annotated[str | None, Header()] = None,
    x_demo_role: Annotated[str | None, Header()] = None,
    x_demo_hospital: Annotated[str | None, Header()] = None,
    x_demo_ambulance: Annotated[str | None, Header()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    cached = getattr(request.state, "principal", None)
    if isinstance(cached, Principal):
        return cached
    config: Settings = request.app.state.settings
    if not config.demo_auth_enabled:
        validator = cast(OIDCValidator, request.app.state.oidc_validator)
        try:
            validated = await validator.validate_authorization(authorization)
        except OIDCValidationError as exc:
            raise ApplicationError(
                "OIDC_SESSION_REQUIRED",
                "A valid, unexpired Keycloak bearer token is required.",
                status_code=401,
                extra={"reason_code": exc.code},
            ) from exc
        result = Principal(
            subject=validated.subject,
            roles=validated.roles,
            hospital_code=validated.hospital_code,
            ambulance_code=validated.ambulance_code,
            token_expires_at=validated.token_expires_at,
        )
        request.state.principal = result
        return result
    role = (x_demo_role or "admin").lower()
    if role not in {"dispatcher", "hospital", "crew", "researcher", "admin", "auditor"}:
        raise ApplicationError("INVALID_DEMO_ROLE", "Unknown demo role.", status_code=401)
    result = Principal(
        subject=x_demo_subject or f"demo-{role}",
        roles=frozenset({role}),
        hospital_code=x_demo_hospital,
        ambulance_code=x_demo_ambulance,
    )
    request.state.principal = result
    return result


def require_roles(*allowed: str) -> Callable[[Principal], Awaitable[Principal]]:
    async def dependency(identity: Annotated[Principal, Depends(principal)]) -> Principal:
        if identity.roles.isdisjoint(set(allowed) | {"admin"}):
            raise ApplicationError(
                "ROLE_FORBIDDEN",
                "The current role cannot perform this action.",
                status_code=403,
            )
        return identity

    return dependency


async def mutation_key(
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AsyncIterator[str]:
    config: Settings = request.app.state.settings
    if config.enforce_idempotency and not idempotency_key:
        raise ApplicationError(
            "IDEMPOTENCY_KEY_REQUIRED",
            "This mutation requires an Idempotency-Key header.",
            status_code=400,
        )
    value = idempotency_key or f"demo-unenforced-{request.state.correlation_id}"
    if len(value) > 200:
        raise ApplicationError(
            "INVALID_IDEMPOTENCY_KEY", "Idempotency-Key is too long.", status_code=400
        )
    token = bind_event_correlation_id(str(request.state.correlation_id))
    try:
        yield value
    finally:
        if token is not None:
            reset_event_correlation_id(token)


def parse_if_match(value: str | None) -> int | None:
    if value is None:
        return None
    match = re.fullmatch(r'(?:W/)?"?(\d+)"?', value.strip())
    if not match:
        raise ApplicationError(
            "INVALID_IF_MATCH",
            'If-Match must contain an integer version, such as "4".',
            status_code=400,
        )
    return int(match.group(1))
