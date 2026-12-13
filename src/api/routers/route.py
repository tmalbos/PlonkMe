"""route.py — A walking or driving route between two points, from the selected map source.

With a source that can't make routes (see src/geo/map_providers.py), every request answers 404 and
the UI hides the route tool.
"""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from src.api.deps import get_ctx
from src.geo import map_providers as mp

logger = logging.getLogger("uvicorn.error")
router = APIRouter()


@router.get("/route")
async def get_route(
    request: Request,
    lat1: Annotated[float, Query(ge=-90, le=90)],
    lng1: Annotated[float, Query(ge=-180, le=180)],
    lat2: Annotated[float, Query(ge=-90, le=90)],
    lng2: Annotated[float, Query(ge=-180, le=180)],
    mode: Literal["walking", "driving"] = "walking",
):
    """The route as `points`: [[lng, lat], ...] from the first point to the second."""
    client = get_ctx(request).http_client
    if client is None:
        raise HTTPException(503, "The app is still starting. Try again in a moment.")
    try:
        points = await mp.fetch_route(client, lat1, lng1, lat2, lng2, mode)
    except mp.RouteUnavailableError as e:
        raise HTTPException(404, "Routes aren't available with the selected map source.") from e
    except mp.NoRouteError as e:
        raise HTTPException(404, "No route found between those two points.") from e
    except Exception as e:
        logger.exception("Route failed for %s,%s -> %s,%s", lat1, lng1, lat2, lng2)
        raise HTTPException(502, "Could not fetch the route.") from e
    return {"points": [[lng, lat] for lat, lng in points]}
