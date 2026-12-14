"""routing.py — A walking or driving route between two points, from the public FOSSGIS OSRM servers.

No API key and independent of the selected map source. Their policy: about 1 request per second,
reasonable non-commercial use, and a User-Agent that identifies the app (the shared http client sets one).
Route data is © OpenStreetMap contributors (ODbL).
"""

import httpx

BASE = "https://routing.openstreetmap.de"
PROFILES = {"walking": "routed-foot", "driving": "routed-car"}  # one server per profile
TIMEOUT_S = 20


class NoRouteError(Exception):
    """OSRM found no route between the two points."""


async def fetch_route(
    client: httpx.AsyncClient, lat1: float, lng1: float, lat2: float, lng2: float, mode: str
) -> list[list[float]]:
    """The route as [[lng, lat], ...] from the first point to the second."""
    # The profile segment of the path is ignored by these servers: the host path picks it.
    url = f"{BASE}/{PROFILES[mode]}/route/v1/driving/{lng1},{lat1};{lng2},{lat2}"
    r = await client.get(
        url, params={"overview": "full", "geometries": "geojson"}, timeout=TIMEOUT_S
    )
    try:
        data = r.json()
    except ValueError:
        data = {}
    if data.get("code") in {"NoRoute", "NoSegment"}:
        raise NoRouteError
    r.raise_for_status()
    return data["routes"][0]["geometry"]["coordinates"]
