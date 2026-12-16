"""route.py — A walking or driving route between two points (see src/geo/routing.py)."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from src.api.deps import get_ctx
from src.geo import routing
from src.i18n.errors import LocalizedHTTPException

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
        raise LocalizedHTTPException(503, "starting")
    try:
        points = await routing.fetch_route(client, lat1, lng1, lat2, lng2, mode)
    except routing.NoRouteError as e:
        raise LocalizedHTTPException(404, "route_missing") from e
    except Exception as e:
        logger.exception("Route failed for %s,%s -> %s,%s", lat1, lng1, lat2, lng2)
        raise LocalizedHTTPException(502, "route_fetch_failed") from e
    return {"points": points}
