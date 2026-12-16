"""Stable imports for the dependency-free domain core."""

from .common import (
    AuthorizationRequired,
    DomainError,
    DomainValidationError,
    EvidenceRef,
    GeoPoint,
    IllegalTransition,
    InvariantViolation,
    TransitionRecord,
    VersionConflict,
)

__all__ = [
    "AuthorizationRequired",
    "DomainError",
    "DomainValidationError",
    "EvidenceRef",
    "GeoPoint",
    "IllegalTransition",
    "InvariantViolation",
    "TransitionRecord",
    "VersionConflict",
]
