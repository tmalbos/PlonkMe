"""endpoints.py — HTTP routes of the mapmaking tools.

Flow:  POST /technical/mapmaking   -> raw JSON file in the body; parsed and kept in memory, returns tags + points
       POST /technical/mapmaking/country/{code} -> same, but only the locations inside that country are kept
                                      (used by the clue editor)
       POST /technical/polygonize  -> {token, tags, link_km, pad_km, curve} -> one GeoJSON feature per selected tag
       POST /technical/polygonize/base -> {.., code?} -> countries spanned, or that country + the shapes cut to it
                                      (image export). With `code` it also returns `spread_km` (see _spread_km),
                                      used by the clue editor to rate the frequency of a mapmaking region.
Datasets live in memory only (last few uploads); a server restart means loading the file again (410).
"""

import threading
from collections import OrderedDict
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.i18n.errors import LocalizedHTTPException

from .parser import _NotMapmaking, _parse, _parse_in_country
from .polygonizer import BaseBody, PolyBody, _base, _run

router = APIRouter()

MAX_DATASETS = 3

_DATASETS: OrderedDict[str, dict] = OrderedDict()
_LOCK = threading.Lock()


@router.post("/technical/mapmaking")
async def load_mapmaking(request: Request):
    """Raw file bytes in the body (same style as the clue uploads)."""
    raw = await request.body()
    if not raw:
        raise LocalizedHTTPException(422, "empty_file")
    ds = await run_in_threadpool(_parse, raw)
    token = uuid4().hex
    with _LOCK:
        _DATASETS[token] = ds
        while len(_DATASETS) > MAX_DATASETS:
            _DATASETS.popitem(last=False)
    return {k: ds[k] for k in ("name", "total", "tags", "points")} | {"token": token}


@router.post("/technical/mapmaking/country/{code}")
async def load_mapmaking_for_country(code: str, request: Request, path: str | None = None):
    """Like /technical/mapmaking, but only the locations inside country `code` are kept, and only the tags that
    still have locations are listed. `total` = locations in the file, `outside` = the ones that were dropped.
    Raw bytes in the body, or `?path=` for a file on this machine. A file that is not a mapmaking export
    answers {"mapmaking": false} so the caller can treat it as a normal geometry file.
    """
    if len(code) != 2 or not code.isalpha():
        raise LocalizedHTTPException(422, "invalid_country")
    if path is not None:
        p = Path(path.strip().strip('"'))
        if not p.is_file():
            raise LocalizedHTTPException(404, "no_file_at", path=p)
        raw = await run_in_threadpool(p.read_bytes)
    else:
        raw = await request.body()
    if not raw:
        raise LocalizedHTTPException(422, "empty_file")
    try:
        ds = await run_in_threadpool(
            _parse_in_country, raw, get_ctx(request).local_geo, code.upper()
        )
    except _NotMapmaking:
        return {"mapmaking": False}
    token = uuid4().hex
    with _LOCK:
        _DATASETS[token] = ds
        while len(_DATASETS) > MAX_DATASETS:
            _DATASETS.popitem(last=False)
    return {k: ds[k] for k in ("name", "total", "outside", "tags")} | {
        "token": token,
        "mapmaking": True,
    }


# ── polygonizing ───────────────────────────────────────────────────────────


@router.post("/technical/polygonize")
async def polygonize(body: PolyBody, request: Request):
    ds = _DATASETS.get(body.token)
    if ds is None:
        raise LocalizedHTTPException(410, "file_upload_expired")
    missing = [t for t in body.tags if t not in ds["xy"]]
    if missing:
        raise LocalizedHTTPException(422, "unknown_tags", tags=", ".join(missing[:3]))
    local = get_ctx(request).local_geo
    warning = "" if local is not None else "Geo layers aren't loaded yet, so nothing was clipped."
    ds["gen"] += 1
    feats, unclipped = await run_in_threadpool(_run, ds, body, local, ds["gen"])
    if unclipped:
        warning = f"No local country outline covers: {', '.join(unclipped[:3])}. Not clipped."
    return {"geojson": {"type": "FeatureCollection", "features": feats}, "warning": warning}


@router.post("/technical/polygonize/base")
async def polygonize_base(body: BaseBody, request: Request):
    """Without `code`: the countries the shapes span. With `code`: that country's outline plus the shapes cut to it."""
    ds = _DATASETS.get(body.token)
    if ds is None:
        raise LocalizedHTTPException(410, "file_upload_expired")
    missing = [t for t in body.tags if t not in ds["xy"]]
    if missing:
        raise LocalizedHTTPException(422, "unknown_tags", tags=", ".join(missing[:3]))
    local = get_ctx(request).local_geo
    if local is None:
        raise LocalizedHTTPException(503, "geo_layers_settings")
    return await run_in_threadpool(_base, ds, body, local)
