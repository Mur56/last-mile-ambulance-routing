"""Typed port for the non-sensitive object store.

The port deliberately accepts only the two participant-free data classes used
by the ordinary store. A separate research boundary is required for any future
participant or sensitive data.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Literal, Protocol

OrdinaryDataClass = Literal[
    "PARTICIPANT_FREE_SYNTHETIC",
    "NON_SENSITIVE_EXPERIMENT_ARTIFACT",
]

_OPAQUE_KEY_PATTERN = re.compile(r"objects/v1/[0-9a-f]{32}\Z")


class ObjectStoreFailure(RuntimeError):
    """A stable, non-secret failure crossing the storage boundary."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ObjectMetadata:
    bucket: str
    key: str
    byte_count: int
    sha256: str
    mime_type: str
    etag: str
    backend: str
    provenance: dict[str, object]


class ObjectStorePort(Protocol):
    backend_name: str

    async def put_verified_immutable(
        self,
        *,
        bucket: str,
        key: str,
        content: bytes,
        expected_sha256: str,
        mime_type: str,
        data_class: OrdinaryDataClass,
    ) -> ObjectMetadata: ...

    async def head(self, *, bucket: str, key: str) -> ObjectMetadata | None: ...

    async def read(self, *, bucket: str, key: str) -> bytes: ...

    async def read_range(self, *, bucket: str, key: str, start: int, end: int) -> bytes: ...

    async def delete(self, *, bucket: str, key: str) -> None: ...

    async def presign_get(self, *, bucket: str, key: str, ttl_s: int) -> str: ...


def new_opaque_object_key() -> str:
    """Generate a key with no incident, participant, content, or hash semantics."""

    return f"objects/v1/{uuid.uuid4().hex}"


def validate_opaque_key(key: str) -> None:
    if not _OPAQUE_KEY_PATTERN.fullmatch(key):
        raise ObjectStoreFailure("OBJECT_KEY_NOT_OPAQUE")


def validate_sha256(value: str) -> None:
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ObjectStoreFailure("OBJECT_SHA256_INVALID")


def validate_data_class(value: str) -> None:
    if value not in {
        "PARTICIPANT_FREE_SYNTHETIC",
        "NON_SENSITIVE_EXPERIMENT_ARTIFACT",
    }:
        raise ObjectStoreFailure("OBJECT_DATA_CLASS_OUTSIDE_ORDINARY_BOUNDARY")
