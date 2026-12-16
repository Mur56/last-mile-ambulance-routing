"""Contract tests for the local-only OSRM adapter."""

from __future__ import annotations

import httpx
import pytest

from backend.app.adapters.routing import Coordinate, OSRMClient
from backend.app.adapters.routing.osrm import RoutingAdapterError


@pytest.mark.asyncio
async def test_osrm_route_is_validated_and_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "osrm"
        assert request.url.path.startswith("/route/v1/driving/")
        return httpx.Response(
            200,
            json={
                "code": "Ok",
                "routes": [
                    {
                        "distance": 1234.4,
                        "duration": 302.6,
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [[72.84, 19.01], [72.86, 19.03]],
                        },
                        "weight": 302.6,
                        "weight_name": "routability",
                        "legs": [],
                    }
                ],
                "waypoints": [],
            },
        )

    client = OSRMClient("http://osrm:5000", transport=httpx.MockTransport(handler))
    route = await client.route(Coordinate(19.01, 72.84), Coordinate(19.03, 72.86))

    assert route.distance_m == 1234
    assert route.duration_s == 303
    assert route.geometry["type"] == "LineString"
    assert route.provider == "OSRM_SELF_HOSTED"


@pytest.mark.parametrize(
    "url",
    (
        "https://example.com",
        "http://user:secret@osrm:5000",
        "file:///tmp/osrm",
        "http://osrm:5000?target=other",
    ),
)
def test_osrm_origin_is_fail_closed(url: str) -> None:
    with pytest.raises(ValueError):
        OSRMClient(url)


@pytest.mark.asyncio
async def test_osrm_no_route_is_normalized() -> None:
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(200, json={"code": "NoRoute", "routes": []})
    )
    client = OSRMClient("http://localhost:5000", transport=transport)
    with pytest.raises(RoutingAdapterError, match="OSRM_NO_ROUTE"):
        await client.route(Coordinate(19.01, 72.84), Coordinate(19.03, 72.86))
