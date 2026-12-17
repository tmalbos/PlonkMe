"""toponyms.py — Technical tool: index the named place / admin-level nodes of an .osm.pbf, search them by name.

    POST /technical/toponyms/open    {path}                   -> token + how many toponyms were indexed
    POST /technical/toponyms/upload  (raw body, ?filename=)  -> the same, for a file sent from the browser
    POST /technical/toponyms/query   {token, mode, strings}   -> matches as binary (see _pack), sorted by longitude
    GET  /technical/toponyms/point?token=&i=                  -> names of one point (for the map tooltip)
    POST /technical/toponyms/export  {token, mode, strings, country} -> the mapmaking JSON

Opening (a path on this machine, or an upload) reads only the nodes that carry place=* (city, town, hamlet...) or admin_level=10..13. osmium-tool pulls them
into a small file first when it is installed; without it the file is read directly (slower, same result). Every name
variant is folded (case and accents removed) once and kept in memory, so a query is one pass over those strings and
the map receives plain arrays instead of JSON.
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
import threading
import unicodedata
from array import array
from collections import OrderedDict
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from src.geo import osmium_tool
from src.i18n.errors import LocalizedHTTPException

log = logging.getLogger("uvicorn.error")
router = APIRouter()

CACHE_DIR = Path(tempfile.gettempdir()) / "geoguessr-toponyms"
MAX_DATASETS = 2
MAX_HIT_CACHE = 8
ADMIN_LEVELS = ("10", "11", "12", "13")
PLACES = (
    "state",
    "province",
    "region",
    "county",
    "district",
    "municipality",
    "borough",
    "city",
    "town",
    "village",
    "hamlet",
    "suburb",
    "quarter",
    "neighbourhood",
    "locality",
    "isolated_dwelling",
)
NAME_KEYS = frozenset(
    {
        "name",
        "alt_name",
        "official_name",
        "short_name",
        "old_name",
        "loc_name",
        "int_name",
        "reg_name",
    }
)

_DATASETS: OrderedDict[str, dict] = OrderedDict()
_LOCK = threading.Lock()


def _oneline(e: Exception) -> str:
    text = f"{type(e).__name__}: {e}".replace("\n", " ").replace("Exception", "Error")
    return text[:140]


def fold(value: str) -> str:
    """Case-insensitive and accent-insensitive comparison key."""
    value = unicodedata.normalize("NFKD", value).casefold()
    return "".join(ch for ch in value if not unicodedata.combining(ch))


def _variants(tags) -> list[str]:
    """Every name of a node, `name` first, split on ';'."""
    out: list[str] = []

    def add(value: str) -> None:
        for part in value.split(";"):
            part = part.strip()
            if part and part not in out:
                out.append(part)

    name = tags.get("name")
    if name:
        add(name)
    for tag in tags:
        if tag.k != "name" and (tag.k in NAME_KEYS or tag.k.startswith("name:")):
            add(tag.v)
    return out


# ── opening ─────────────────────────────────────────────────────────────────


def _filtered(path: Path) -> Path:
    """A small copy with only the wanted nodes (osmium-tool, one fast pass), or the original without it."""
    try:
        osmium_tool.require()
    except osmium_tool.OsmiumMissingError:
        return path
    out = CACHE_DIR / f"toponyms-{uuid4().hex}.osm.pbf"
    try:
        osmium_tool.run(
            [
                "tags-filter",
                str(path),
                "n/place=" + ",".join(PLACES),
                "n/admin_level=" + ",".join(ADMIN_LEVELS),
                "--output",
                str(out),
                "--overwrite",
            ]
        )
    except osmium_tool.OsmiumError:
        log.warning("osmium tags-filter failed; reading the file directly", exc_info=True)
        out.unlink(missing_ok=True)
        return path
    return out


def _read(path: Path) -> dict:
    import osmium

    fp = osmium.FileProcessor(str(path), osmium.osm.NODE)
    try:
        fp = fp.with_filter(osmium.filter.KeyFilter("place", "admin_level"))
    except Exception:  # older pyosmium: slower, same result
        log.warning("osmium filters unavailable, reading without them", exc_info=True)

    lon, lat, ids, kind, start = array("d"), array("d"), array("q"), array("H"), array("q")
    owner = array("i")
    kinds: dict[str, int] = {}
    raw: list[str] = []
    folded: list[str] = []
    for o in fp:
        if not o.is_node():
            continue
        place = o.tags.get("place")
        level = o.tags.get("admin_level")
        if place not in PLACES and level not in ADMIN_LEVELS:
            continue
        if not o.location.valid():
            continue
        names = _variants(o.tags)
        if not names:
            continue
        label = place or f"admin_level_{level}"
        point = len(ids)
        lon.append(o.location.lon)
        lat.append(o.location.lat)
        ids.append(o.id)
        kind.append(kinds.setdefault(label, len(kinds)))
        start.append(len(raw))
        for n in names:
            f = fold(n)
            raw.append(n)
            folded.append(n if f == n else f)
            owner.append(point)
    start.append(len(raw))
    return {
        "lon": np.frombuffer(lon, dtype=np.float64),
        "lat": np.frombuffer(lat, dtype=np.float64),
        "osm_id": np.frombuffer(ids, dtype=np.int64),
        "kind": np.frombuffer(kind, dtype=np.uint16),
        "kinds": list(kinds),
        "start": np.frombuffer(start, dtype=np.int64),
        "owner": np.frombuffer(owner, dtype=np.int32),
        "raw": raw,
        "folded": folded,
        "hits": OrderedDict(),
    }


def _open(path: Path, name: str) -> dict:
    try:
        src = _filtered(path)
        try:
            data = _read(src)
        finally:
            if src != path:
                src.unlink(missing_ok=True)
    except HTTPException:
        raise
    except Exception as e:
        log.exception("Toponym file could not be read")
        raise LocalizedHTTPException(500, "read_file_failed", reason=_oneline(e)) from e
    count = len(data["osm_id"])
    if not count:
        raise LocalizedHTTPException(422, "no_toponyms")
    token = uuid4().hex
    data.update({"token": token, "name": name, "size": path.stat().st_size})
    with _LOCK:
        _DATASETS[token] = data
        while len(_DATASETS) > MAX_DATASETS:
            _DATASETS.popitem(last=False)
    return {"token": token, "file": {"name": name, "size": data["size"]}, "count": count}


class OpenBody(BaseModel):
    path: str = Field(min_length=1)


@router.post("/technical/toponyms/open")
async def open_toponyms(body: OpenBody):
    """A file already on this machine: nothing is copied, so big files open much faster."""
    path = Path(body.path.strip().strip('"'))
    if not path.is_file():
        raise LocalizedHTTPException(404, "no_file_at", path=path)
    if not path.name.lower().endswith(".pbf"):
        raise LocalizedHTTPException(422, "invalid_pbf")
    return await run_in_threadpool(_open, path, path.name)


@router.post("/technical/toponyms/upload")
async def upload_toponyms(request: Request, filename: str | None = None):
    if filename and not filename.lower().endswith(".pbf"):
        raise LocalizedHTTPException(422, "invalid_pbf")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"upload-{uuid4().hex}.osm.pbf"
    try:
        with path.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        if path.stat().st_size == 0:
            raise LocalizedHTTPException(422, "empty_file")
        return await run_in_threadpool(_open, path, filename or path.name)
    finally:
        path.unlink(missing_ok=True)


# ── querying ────────────────────────────────────────────────────────────────


class QueryBody(BaseModel):
    token: str
    mode: Literal["prefix", "suffix", "contains"]
    strings: list[str] = Field(max_length=5000)


class ExportBody(QueryBody):
    country: str = ""


def _dataset(token: str) -> dict:
    with _LOCK:
        ds = _DATASETS.get(token)
        if ds is None:
            raise LocalizedHTTPException(410, "pbf_expired")
        _DATASETS.move_to_end(token)
        return ds


def _strings(values: list[str]) -> list[str]:
    return list(dict.fromkeys(s.strip() for s in values if s.strip()))


def _match(ds: dict, mode: str, strings: list[str]) -> np.ndarray:
    """Indices of the points that have a name matching any string, sorted by longitude."""
    needles = tuple(dict.fromkeys(n for n in (fold(s) for s in strings) if n))
    if not needles:
        raise LocalizedHTTPException(422, "no_search_strings")
    key = (mode, needles)
    with _LOCK:
        cached = ds["hits"].get(key)
    if cached is not None:
        return cached
    folded = ds["folded"]
    if mode == "prefix":
        hit = (i for i, s in enumerate(folded) if s.startswith(needles))
    elif mode == "suffix":
        hit = (i for i, s in enumerate(folded) if s.endswith(needles))
    else:
        find = re.compile("|".join(re.escape(n) for n in needles)).search
        hit = (i for i, s in enumerate(folded) if find(s))
    variants = np.fromiter(hit, dtype=np.int64)
    points = np.unique(ds["owner"][variants])
    points = points[np.argsort(ds["lon"][points], kind="stable")]
    with _LOCK:
        ds["hits"][key] = points
        while len(ds["hits"]) > MAX_HIT_CACHE:
            ds["hits"].popitem(last=False)
    return points


def _pack(ds: dict, points: np.ndarray) -> bytes:
    """8 bytes (count, 0), then lon (float64), lat (float64) and the point index (int32) of every match."""
    return b"".join(
        (
            np.array([len(points), 0], dtype="<i4").tobytes(),
            ds["lon"][points].astype("<f8").tobytes(),
            ds["lat"][points].astype("<f8").tobytes(),
            points.astype("<i4").tobytes(),
        )
    )


@router.post("/technical/toponyms/query")
async def query_toponyms(body: QueryBody):
    ds = _dataset(body.token)
    points = await run_in_threadpool(_match, ds, body.mode, _strings(body.strings))
    return Response(_pack(ds, points), media_type="application/octet-stream")


@router.get("/technical/toponyms/point")
async def point_toponyms(token: str, i: int):
    ds = _dataset(token)
    if not 0 <= i < len(ds["osm_id"]):
        raise LocalizedHTTPException(404, "no_such_point")
    names = ds["raw"][int(ds["start"][i]) : int(ds["start"][i + 1])]
    return {
        "name": names[0],
        "names": names[:12],
        "kind": ds["kinds"][int(ds["kind"][i])],
        "osm_id": int(ds["osm_id"][i]),
    }


# ── export ──────────────────────────────────────────────────────────────────


def _mapmaking(ds: dict, points: np.ndarray, mode: str, strings: list[str], country: str) -> dict:
    country = country.strip()
    label = f"{country} - {','.join(strings)}" if country else ",".join(strings)
    source = f"{mode.capitalize()} Query"
    coordinates = []
    for i in points.tolist():
        kind = ds["kinds"][int(ds["kind"][i])]
        osm_id = int(ds["osm_id"][i])
        tags = [ds["raw"][int(ds["start"][i])], kind, f"node/{osm_id}"]
        if country:
            tags.append(country)
        coordinates.append(
            {
                "lat": float(ds["lat"][i]),
                "lng": float(ds["lon"][i]),
                "heading": 0,
                "pitch": 0,
                "zoom": 0,
                "panoId": None,
                "countryCode": None,
                "stateCode": None,
                "extra": {
                    "tags": tags,
                    "osmType": "node",
                    "osmId": osm_id,
                    "placeType": kind,
                    "source": source,
                },
            }
        )
    return {"name": label, "customCoordinates": coordinates}


@router.post("/technical/toponyms/export")
async def export_toponyms(body: ExportBody):
    ds = _dataset(body.token)
    strings = _strings(body.strings)
    points = await run_in_threadpool(_match, ds, body.mode, strings)
    result = await run_in_threadpool(_mapmaking, ds, points, body.mode, strings, body.country)
    text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    return Response(text.encode("utf-8"), media_type="application/json")
