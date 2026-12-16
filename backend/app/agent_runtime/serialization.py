"""Canonical, bounded serialization for proposal provenance and persistence."""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, TypeAlias

JsonValue: TypeAlias = bool | int | float | str | None | list["JsonValue"] | dict[str, "JsonValue"]


def to_json_value(value: object) -> JsonValue:
    """Serialize domain records without repr strings or hidden model reasoning."""

    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, datetime):
        normalized = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return normalized.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, timedelta):
        return {"duration_seconds": value.total_seconds()}
    if isinstance(value, Enum):
        return to_json_value(value.value)
    if is_dataclass(value) and not isinstance(value, type):
        return {item.name: to_json_value(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, dict):
        return {
            str(key): to_json_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, list | tuple):
        return [to_json_value(item) for item in value]
    if isinstance(value, set | frozenset):
        serialized = [to_json_value(item) for item in value]
        return sorted(serialized, key=canonical_json)
    raise TypeError(f"Unsupported proposal provenance value: {type(value).__name__}")


def canonical_json(value: object) -> str:
    return json.dumps(
        to_json_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_json(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def require_json_object(value: object) -> dict[str, Any]:
    serialized = to_json_value(value)
    if not isinstance(serialized, dict):
        raise TypeError("proposal payload must serialize to an object")
    return serialized
