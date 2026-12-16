"""Compile and hash the canonical strict structured-output schema."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Any

from .contracts import ExtractionPayload


@lru_cache
def canonical_schema() -> dict[str, Any]:
    schema = ExtractionPayload.model_json_schema(mode="validation")
    schema["title"] = "last_mile_intake_extraction_v1"
    schema["additionalProperties"] = False
    return schema


@lru_cache
def schema_hash() -> str:
    value = json.dumps(canonical_schema(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
