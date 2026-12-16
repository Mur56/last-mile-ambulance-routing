"""Shared, dependency-free domain primitives.

The core deliberately uses only Python's standard library.  Adapters may map
these errors and immutable records to HTTP, persistence, or event contracts,
but the domain never imports those layers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite


class DomainError(Exception):
    """Base class for an expected domain rejection."""


class DomainValidationError(DomainError, ValueError):
    """A value cannot be represented safely in the domain."""


class IllegalTransition(DomainError):
    """A requested state transition is not in the authoritative graph."""


class VersionConflict(DomainError):
    """A command was based on a stale aggregate version."""


class InvariantViolation(DomainError):
    """A hard resource or safety invariant would be broken."""


class AuthorizationRequired(DomainError):
    """A named human gate is required before the transition may proceed."""


def require_utc(value: datetime, field_name: str = "timestamp") -> datetime:
    """Reject naive timestamps and normalize aware values to UTC."""

    if value.tzinfo is None or value.utcoffset() is None:
        raise DomainValidationError(f"{field_name} must be timezone-aware")
    return value.astimezone(UTC)


def require_nonempty(value: str, field_name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise DomainValidationError(f"{field_name} must not be empty")
    return normalized


def check_expected_version(actual: int, expected: int) -> None:
    if expected < 0:
        raise DomainValidationError("expected_version must be non-negative")
    if actual != expected:
        raise VersionConflict(f"expected version {expected}, found {actual}")


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """A bounded reference to evidence, never raw audio or hidden reasoning."""

    source_type: str
    source_id: str
    source_version: int
    observed_at: datetime
    digest: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_type", require_nonempty(self.source_type, "source_type"))
        object.__setattr__(self, "source_id", require_nonempty(self.source_id, "source_id"))
        if self.source_version < 0:
            raise DomainValidationError("source_version must be non-negative")
        object.__setattr__(self, "observed_at", require_utc(self.observed_at, "observed_at"))
        if self.digest is not None:
            object.__setattr__(self, "digest", require_nonempty(self.digest, "digest"))


@dataclass(frozen=True, slots=True)
class TransitionRecord:
    aggregate_id: str
    from_state: str
    to_state: str
    actor_id: str
    reason_code: str
    occurred_at: datetime
    resulting_version: int

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "aggregate_id", require_nonempty(self.aggregate_id, "aggregate_id")
        )
        object.__setattr__(self, "actor_id", require_nonempty(self.actor_id, "actor_id"))
        object.__setattr__(self, "reason_code", require_nonempty(self.reason_code, "reason_code"))
        object.__setattr__(self, "occurred_at", require_utc(self.occurred_at, "occurred_at"))
        if self.resulting_version <= 0:
            raise DomainValidationError("resulting_version must be positive")


@dataclass(frozen=True, slots=True)
class GeoPoint:
    """WGS84 point used at domain boundaries."""

    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not isfinite(self.latitude) or not -90.0 <= self.latitude <= 90.0:
            raise DomainValidationError("latitude must be finite and in [-90, 90]")
        if not isfinite(self.longitude) or not -180.0 <= self.longitude <= 180.0:
            raise DomainValidationError("longitude must be finite and in [-180, 180]")
