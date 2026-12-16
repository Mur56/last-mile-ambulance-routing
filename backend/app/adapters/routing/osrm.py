"""Minimal, validated OSRM route adapter for the self-hosted simulation profile."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app.operational_metrics import UNAUTHORIZED_REMOTE_EGRESS


class RoutingAdapterError(RuntimeError):
    """Normalized adapter failure that is safe for deterministic fallback."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Geometry(_StrictModel):
    type: str
    coordinates: list[list[float]]


class _Route(_StrictModel):
    distance: float = Field(ge=0)
    duration: float = Field(ge=0)
    geometry: _Geometry
    weight: float | None = None
    weight_name: str | None = None
    legs: list[dict[str, Any]] = Field(default_factory=list)


class _OSRMResponse(_StrictModel):
    code: str
    routes: list[_Route] = Field(default_factory=list)
    waypoints: list[dict[str, Any]] = Field(default_factory=list)
    message: str | None = None


@dataclass(frozen=True, slots=True)
class Coordinate:
    latitude: float
    longitude: float

    def __post_init__(self) -> None:
        if not -90 <= self.latitude <= 90:
            raise ValueError("latitude must be between -90 and 90")
        if not -180 <= self.longitude <= 180:
            raise ValueError("longitude must be between -180 and 180")


@dataclass(frozen=True, slots=True)
class OSRMRoute:
    distance_m: int
    duration_s: int
    geometry: dict[str, Any]
    provider: str = "OSRM_SELF_HOSTED"


class OSRMClient:
    """Calls only a configured self-hosted OSRM origin, with no redirect following."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
        allowed_hosts: frozenset[str] = frozenset({"127.0.0.1", "localhost", "osrm"}),
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("OSRM URL must be an absolute HTTP(S) origin")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("OSRM URL must not contain credentials, a query, or a fragment")
        if parsed.hostname.lower() not in allowed_hosts:
            UNAUTHORIZED_REMOTE_EGRESS.inc()
            raise ValueError("OSRM host is outside the local allow-list")
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport

    async def route(self, start: Coordinate, end: Coordinate) -> OSRMRoute:
        coordinates = (
            f"{start.longitude:.6f},{start.latitude:.6f};{end.longitude:.6f},{end.latitude:.6f}"
        )
        path = f"/route/v1/driving/{coordinates}"
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout_s,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = await client.get(
                    path,
                    params={
                        "alternatives": "false",
                        "steps": "false",
                        "overview": "full",
                        "geometries": "geojson",
                    },
                )
                response.raise_for_status()
                payload = _OSRMResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError, ValidationError) as exc:
            raise RoutingAdapterError("OSRM_REQUEST_FAILED") from exc
        if payload.code != "Ok" or not payload.routes:
            raise RoutingAdapterError("OSRM_NO_ROUTE")
        selected = payload.routes[0]
        if selected.geometry.type != "LineString" or len(selected.geometry.coordinates) < 2:
            raise RoutingAdapterError("OSRM_INVALID_GEOMETRY")
        return OSRMRoute(
            distance_m=round(selected.distance),
            duration_s=round(selected.duration),
            geometry=selected.geometry.model_dump(mode="json"),
        )
