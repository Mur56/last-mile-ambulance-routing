"""Short-lived, single-use browser WebSocket handshake tickets.

OIDC access tokens never enter a WebSocket URL or subprotocol.  An authenticated
REST request exchanges the current principal for an opaque, incident-scoped
ticket.  Only its SHA-256 digest is stored, and redemption uses Valkey GETDEL so
two handshakes cannot successfully consume the same ticket.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, cast
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from valkey.asyncio import Valkey

from backend.app.settings import Settings

TICKET_PROTOCOL_PREFIX = "last-mile.events.v1.ticket."
_TICKET_KEY_PREFIX = "event-stream-ticket:v1:"
_RATE_KEY_PREFIX = "event-stream-ticket-rate:v1:"
_ALLOWED_ROLES = frozenset(
    {"dispatcher", "hospital", "crew", "researcher", "auditor", "admin"}
)
_RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
  redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


class EventStreamTicketError(RuntimeError):
    """Stable, non-secret failure code for ticket issuance or storage."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class TicketValkeyClient(Protocol):
    async def eval(self, script: str, numkeys: int, *keys_and_args: str) -> Any: ...

    async def set(
        self,
        name: str,
        value: str,
        *,
        ex: int,
        nx: bool,
    ) -> Any: ...

    async def getdel(self, name: str) -> Any: ...

    async def aclose(self) -> None: ...


@dataclass(frozen=True, slots=True)
class IssuedEventStreamTicket:
    websocket_subprotocol: str
    incident_id: str
    after_sequence: int
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class RedeemedEventStreamTicket:
    subject: str
    roles: frozenset[str]
    hospital_code: str | None
    ambulance_code: str | None
    incident_id: str
    after_sequence: int
    expires_at: datetime
    token_expires_at: datetime


class _StoredTicket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(ge=1, le=1)
    subject: str = Field(min_length=1, max_length=512)
    roles: list[str] = Field(min_length=1, max_length=6)
    hospital_code: str | None = Field(default=None, max_length=120)
    ambulance_code: str | None = Field(default=None, max_length=120)
    scope_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    incident_id: str = Field(min_length=1, max_length=120)
    after_sequence: int = Field(ge=0)
    allowed_origin: str = Field(min_length=1, max_length=512)
    issued_at: datetime
    expires_at: datetime
    token_expires_at: datetime

    @field_validator("roles")
    @classmethod
    def validate_roles(cls, value: list[str]) -> list[str]:
        if value != sorted(set(value)) or not set(value).issubset(_ALLOWED_ROLES):
            raise ValueError("ticket roles must be normalized and allow-listed")
        return value


class EventStreamTicketStore:
    """Valkey-backed issuer and atomic ticket redeemer."""

    def __init__(
        self,
        settings: Settings,
        client: TicketValkeyClient,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._clock = clock or (lambda: datetime.now(UTC))

    @classmethod
    def from_settings(cls, settings: Settings) -> EventStreamTicketStore:
        if settings.valkey_ephemeral_url is None:
            raise EventStreamTicketError("EVENT_STREAM_TICKET_STORE_NOT_CONFIGURED")
        client = Valkey.from_url(
            settings.valkey_ephemeral_url,
            decode_responses=True,
            socket_connect_timeout=settings.valkey_connect_timeout_s,
            socket_timeout=settings.valkey_socket_timeout_s,
            health_check_interval=30,
        )
        return cls(settings, cast(TicketValkeyClient, client))

    async def issue(
        self,
        *,
        subject: str,
        roles: frozenset[str],
        hospital_code: str | None,
        ambulance_code: str | None,
        incident_id: str,
        after_sequence: int,
        allowed_origin: str,
        token_expires_at: datetime | None,
    ) -> IssuedEventStreamTicket:
        now = _as_utc(self._clock())
        if token_expires_at is None:
            raise EventStreamTicketError("OIDC_TOKEN_EXPIRY_REQUIRED")
        token_expiry = _as_utc(token_expires_at)
        expires_at = min(
            now + timedelta(seconds=self._settings.websocket_ticket_ttl_s),
            token_expiry,
        )
        if after_sequence < 0:
            raise EventStreamTicketError("EVENT_STREAM_SEQUENCE_INVALID")
        if expires_at <= now:
            raise EventStreamTicketError("OIDC_TOKEN_EXPIRED")
        normalized_origin = normalize_browser_origin(allowed_origin)
        normalized_roles = sorted(set(roles))
        if not normalized_roles or not set(normalized_roles).issubset(_ALLOWED_ROLES):
            raise EventStreamTicketError("EVENT_STREAM_PRINCIPAL_INVALID")

        rate_key = _rate_key(subject, incident_id)
        try:
            count_value = await self._client.eval(
                _RATE_LIMIT_SCRIPT,
                1,
                rate_key,
                str(self._settings.websocket_ticket_rate_window_s),
            )
            count = int(count_value)
        except Exception as exc:
            raise EventStreamTicketError("EVENT_STREAM_TICKET_STORE_UNAVAILABLE") from exc
        if count > self._settings.websocket_ticket_rate_limit:
            raise EventStreamTicketError("EVENT_STREAM_TICKET_RATE_LIMITED")

        record = _StoredTicket(
            schema_version=1,
            subject=subject,
            roles=normalized_roles,
            hospital_code=hospital_code,
            ambulance_code=ambulance_code,
            scope_fingerprint=_scope_fingerprint(
                normalized_roles, hospital_code, ambulance_code
            ),
            incident_id=incident_id,
            after_sequence=after_sequence,
            allowed_origin=normalized_origin,
            issued_at=now,
            expires_at=expires_at,
            token_expires_at=token_expiry,
        )
        ttl = max(1, math.ceil((expires_at - now).total_seconds()))
        serialized = record.model_dump_json()
        for _ in range(3):
            opaque = secrets.token_urlsafe(32)
            digest = hashlib.sha256(opaque.encode("ascii")).hexdigest()
            try:
                stored = await self._client.set(
                    f"{_TICKET_KEY_PREFIX}{digest}",
                    serialized,
                    ex=ttl,
                    nx=True,
                )
            except Exception as exc:
                raise EventStreamTicketError("EVENT_STREAM_TICKET_STORE_UNAVAILABLE") from exc
            if stored:
                return IssuedEventStreamTicket(
                    websocket_subprotocol=f"{TICKET_PROTOCOL_PREFIX}{opaque}",
                    incident_id=incident_id,
                    after_sequence=after_sequence,
                    expires_at=expires_at,
                )
        raise EventStreamTicketError("EVENT_STREAM_TICKET_COLLISION")

    async def consume(
        self,
        websocket_subprotocol: str,
        *,
        origin: str | None,
    ) -> RedeemedEventStreamTicket | None:
        opaque = _opaque_ticket(websocket_subprotocol)
        if opaque is None:
            return None
        digest = hashlib.sha256(opaque.encode("ascii")).hexdigest()
        try:
            raw = await self._client.getdel(f"{_TICKET_KEY_PREFIX}{digest}")
        except Exception as exc:
            raise EventStreamTicketError("EVENT_STREAM_TICKET_STORE_UNAVAILABLE") from exc
        if raw is None:
            return None
        try:
            record = _StoredTicket.model_validate_json(
                raw.decode("utf-8") if isinstance(raw, bytes) else raw
            )
            normalized_origin = normalize_browser_origin(origin or "")
        except (UnicodeDecodeError, ValidationError, EventStreamTicketError):
            return None

        now = _as_utc(self._clock())
        expires_at = _as_utc(record.expires_at)
        token_expires_at = _as_utc(record.token_expires_at)
        expected_scope = _scope_fingerprint(
            record.roles, record.hospital_code, record.ambulance_code
        )
        if (
            not hmac.compare_digest(record.scope_fingerprint, expected_scope)
            or not hmac.compare_digest(record.allowed_origin, normalized_origin)
            or expires_at <= now
            or token_expires_at <= now
            or expires_at > token_expires_at
        ):
            return None
        return RedeemedEventStreamTicket(
            subject=record.subject,
            roles=frozenset(record.roles),
            hospital_code=record.hospital_code,
            ambulance_code=record.ambulance_code,
            incident_id=record.incident_id,
            after_sequence=record.after_sequence,
            expires_at=expires_at,
            token_expires_at=token_expires_at,
        )

    async def close(self) -> None:
        await self._client.aclose()


def normalize_browser_origin(value: str) -> str:
    """Validate and canonicalize an HTTP Origin header without accepting paths."""

    try:
        parsed = urlparse(value.strip())
        _ = parsed.port
    except ValueError as exc:
        raise EventStreamTicketError("EVENT_STREAM_ORIGIN_FORBIDDEN") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.params
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise EventStreamTicketError("EVENT_STREAM_ORIGIN_FORBIDDEN")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def origin_is_allowed(origin: str | None, configured_origins: list[str]) -> bool:
    if origin is None:
        return False
    try:
        normalized = normalize_browser_origin(origin)
        allowed = {normalize_browser_origin(item) for item in configured_origins}
    except EventStreamTicketError:
        return False
    return normalized in allowed


def _opaque_ticket(websocket_subprotocol: str) -> str | None:
    if not websocket_subprotocol.startswith(TICKET_PROTOCOL_PREFIX):
        return None
    opaque = websocket_subprotocol.removeprefix(TICKET_PROTOCOL_PREFIX)
    if not 32 <= len(opaque) <= 128:
        return None
    if any(
        character not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        for character in opaque
    ):
        return None
    return opaque


def _scope_fingerprint(
    roles: list[str], hospital_code: str | None, ambulance_code: str | None
) -> str:
    canonical = json.dumps(
        {
            "policy": "event-stream-scope-v1",
            "roles": sorted(set(roles)),
            "hospital_code": hospital_code,
            "ambulance_code": ambulance_code,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _rate_key(subject: str, incident_id: str) -> str:
    digest = hashlib.sha256(
        json.dumps(
            {"subject": subject, "incident_id": incident_id},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return f"{_RATE_KEY_PREFIX}{digest}"


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def safe_ticket_response(ticket: IssuedEventStreamTicket) -> Mapping[str, object]:
    """Serialize only the one response in which the opaque ticket may appear."""

    return {
        "websocket_subprotocol": ticket.websocket_subprotocol,
        "incident_id": ticket.incident_id,
        "after_sequence": ticket.after_sequence,
        "expires_at": ticket.expires_at.isoformat().replace("+00:00", "Z"),
    }
