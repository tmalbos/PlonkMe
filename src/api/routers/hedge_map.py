import asyncio
import gzip
import logging
from pathlib import Path
from struct import error as StructError
from tempfile import TemporaryDirectory
from typing import Annotated
from zlib import error as ZlibError

import geopandas as gpd
import numpy as np
import shapely
from fastapi import APIRouter, Query, Request
from PIL import UnidentifiedImageError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.explore.country_clues.clue_imports.clue_titles import classify_full
from src.explore.country_clues.clues import CLUES_DIR, ClueSource, _cc, _load
from src.explore.country_clues.edit_mode.uploads.csvs import level_columns
from src.geo import coverage
from src.geo.coverage import SNAPSHOT_FILE
from src.geo.hedges import (
    clue_hedges,
    country_samples,
    hedge_feature,
    in_range,
    list_countries,
    load_country,
    load_neighbors,
    part_boxes,
    target_areas,
)
from src.i18n.errors import LocalizedHTTPException
from src.shared.paths import DATA_DIR

router = APIRouter(prefix="/technical/hedges")
OUTLINES_FILE = DATA_DIR / "geo" / "high" / "countries.parquet"
_samples = {}  # country code -> covered blocks of the open snapshot
_build_lock = asyncio.Lock()
_download = {"task": None, "done": 0, "total": 0, "failed": False}


def _require_outlines() -> None:
    if not OUTLINES_FILE.is_file():
        raise LocalizedHTTPException(409, "hedge_outlines_missing", path=str(OUTLINES_FILE))


def _data(code):
    if code not in _samples:
        data = country_samples(SNAPSHOT_FILE, OUTLINES_FILE, code)
        _samples[code] = data
    if not len(_samples[code]):
        name = load_country(OUTLINES_FILE, code)[0].name
        raise LocalizedHTTPException(422, "hedge_no_coverage", name=name)
    return _samples[code]


def _admin(code, local):
    """(rows, name of each row) of the first-level divisions, or (None, None) without them."""
    layer = local._admin_layer(_cc(code)) if local is not None else None  # noqa: SLF001
    columns = level_columns(layer)
    if not columns:
        return None, None
    return layer, layer[columns[0]].fillna("").astype(str).str.strip()


def _hedge(selection, local):
    samples, regions = [], {}
    for code in selection.codes:
        data = _data(code)
        picked = selection.divisions.get(code)
        layer, names = _admin(code, local) if picked else (None, None)
        if layer is not None:
            units = layer.geometry[names.isin(picked)].to_numpy()
            geometry = in_range(shapely.union_all(shapely.make_valid(units)))
            shapely.prepare(geometry)
            data = data[shapely.intersects_xy(geometry, data[:, 4], data[:, 5])]
            label = ", ".join(picked)
            if not len(data):
                raise LocalizedHTTPException(422, "hedge_no_coverage", name=label)
            regions[code] = (label, geometry)
        samples.append(data)
    codes = selection.codes
    return hedge_feature(
        "+".join(codes), OUTLINES_FILE, codes, np.concatenate(samples), regions=regions
    )


async def _run(work, *args):
    _require_outlines()
    if not SNAPSHOT_FILE.is_file():
        raise LocalizedHTTPException(409, "hedge_samples_missing")
    async with _build_lock:
        try:
            return await run_in_threadpool(work, *args)
        except KeyError as exc:
            raise LocalizedHTTPException(409, "hedge_samples_missing") from exc
        except (
            ValueError,
            IndexError,
            EOFError,
            StructError,
            ZlibError,
            gzip.BadGzipFile,
            UnidentifiedImageError,
            RecursionError,
        ) as exc:
            raise LocalizedHTTPException(422, "invalid_hedge_snapshot") from exc


@router.get("/countries")
async def countries():
    _require_outlines()
    return await run_in_threadpool(list_countries, OUTLINES_FILE)


class Selection(BaseModel):
    codes: list[str] = Field(min_length=1)
    divisions: dict[str, list[str]] = {}


@router.post("/points")
async def points(selection: Selection, request: Request):
    return await _run(_hedge, selection, get_ctx(request).local_geo)


def _list_divisions(codes, local):
    result = []
    for code in codes:
        _, names = _admin(code, local)
        if names is not None:
            result.extend({"code": code, "name": name} for name in sorted(set(names) - {""}))
    return result


@router.get("/divisions")
async def divisions(request: Request, codes: Annotated[list[str], Query()]):
    return await run_in_threadpool(_list_divisions, codes, get_ctx(request).local_geo)


class Target(BaseModel):
    code: str
    target: float = Field(gt=0, le=4930)


def _areas(code, target):
    return target_areas(OUTLINES_FILE, code, _data(code), target)


@router.post("/areas")
async def areas(request: Target):
    return await _run(_areas, request.code, request.target)


def _regional(code):
    kinds = ("polygons", "lines", "points", "csv")
    return [c for c in _load(code) if c.get("scope") == "reg" and any(k in c for k in kinds)]


def _list_clues(codes):
    names = {c["code"]: c["name"] for c in list_countries(OUTLINES_FILE)}
    result = []
    for code in codes:
        for clue in _regional(code):
            info = clue.get("info") or ""
            general = (clue.get("tags") or [""])[-1]
            depths = [] if clue.get("image") else sorted(int(d) for d in clue.get("levels") or {})
            result.append(
                {
                    "code": code,
                    "id": clue["id"],
                    "title": classify_full(info, general, names.get(code, ""))[1],
                    "text": info,
                    "depths": depths,
                }
            )
    return result


@router.get("/clues")
async def clues(codes: Annotated[list[str], Query()]):
    _require_outlines()
    return await run_in_threadpool(_list_clues, [_cc(code) for code in codes])


def _stains(source, code, clue, depth):
    """[(name, [(geometry, chance of seeing it inside)])] of a clue."""
    if not clue.get("image"):  # map only: every named area is its own stain
        levels = {int(d): file for d, file in (clue.get("levels") or {}).items()}
        file = levels[depth if depth in levels else min(levels)] if levels else None
        named = source.named(code, clue, file)
        if named:
            return [(name, [(geometry, 1)]) for name, geometry in named]
    elif clue.get("polygons"):
        frame = gpd.read_parquet(CLUES_DIR / code / clue["polygons"])
        if "shade" in frame.columns:  # darkest first; each lighter shade is seen less often
            shades = frame["shade"].fillna(0).astype(int)
            values = sorted(set(shades))
            return [
                (
                    None,
                    [
                        (frame.geometry[shades == v].union_all(), (len(values) - i) / len(values))
                        for i, v in enumerate(values)
                    ],
                )
            ]
    shape = source.shape(code, clue)
    return [(None, [(shape[0], 1)])] if shape else []


class Picked(BaseModel):
    code: str
    id: str | int
    depth: int | None = None


class CluePicks(BaseModel):
    codes: list[str] = Field(min_length=1)
    clues: list[Picked] = Field(min_length=1)


def _clue_points(picks, local):
    source = ClueSource(local)
    stains = []
    for pick in picks.clues:
        code = _cc(pick.code)
        clue = next((c for c in _regional(code) if c["id"] == pick.id), None)
        stains.append(_stains(source, code, clue, pick.depth) if clue else [])
    return clue_hedges(np.concatenate([_data(code) for code in picks.codes]), stains)


@router.post("/clue-points")
async def clue_points(picks: CluePicks, request: Request):
    return await _run(_clue_points, picks, get_ctx(request).local_geo)


async def _install(path: Path, snapshot: str) -> None:
    async with _build_lock:
        coverage.store(path, snapshot)
        _samples.clear()
        # the outlines may have changed since the last snapshot
        for cached in (load_country, load_neighbors, part_boxes):
            cached.cache_clear()


async def _download_latest() -> None:
    part = DATA_DIR / "coverage.pmtiles.part"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        snapshot, url = await run_in_threadpool(coverage.latest)
        # One chunk per thread call, so closing the app can stop the download
        response = await run_in_threadpool(coverage.open_url, url)
        with response, part.open("wb") as file:
            _download["total"] = int(response.headers.get("Content-Length") or 0)
            while chunk := await run_in_threadpool(response.read, 1 << 20):
                file.write(chunk)
                _download["done"] += len(chunk)
        if _download["done"] < _download["total"] or not coverage.is_snapshot(part):
            msg = "The downloaded coverage is incomplete or not a snapshot"
            raise ValueError(msg)
        await _install(part, snapshot)
    except Exception:  # noqa: BLE001 - reported to the page through /coverage
        logging.getLogger(__name__).exception("Coverage download failed")
        _download["failed"] = True
    finally:
        part.unlink(missing_ok=True)


def _coverage_status() -> dict:
    task = _download["task"]
    return {
        "snapshot": coverage.current(),
        "downloading": task is not None and not task.done(),
        **{key: _download[key] for key in ("done", "total", "failed")},
    }


@router.get("/coverage")
async def coverage_status():
    return _coverage_status()


@router.post("/coverage/download")
async def coverage_download():
    if not _coverage_status()["downloading"]:
        _download.update(done=0, total=0, failed=False)
        _download["task"] = asyncio.create_task(_download_latest())
    return _coverage_status()


@router.post("/upload")
async def upload_hedges(request: Request, filename: str = "coverage.pmtiles"):
    if not filename.lower().endswith(".pmtiles"):
        raise LocalizedHTTPException(422, "invalid_hedge_snapshot")
    _require_outlines()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="upload-", dir=DATA_DIR) as folder:
        path = Path(folder) / "coverage.pmtiles"
        with path.open("wb") as file:
            async for chunk in request.stream():
                file.write(chunk)
        if not path.stat().st_size:
            raise LocalizedHTTPException(422, "empty_file")
        if not coverage.is_snapshot(path):
            raise LocalizedHTTPException(422, "invalid_hedge_snapshot")
        snapshot = Path(filename).stem.removeprefix("street-view-")
        await _install(path, snapshot)
    return {"snapshot": snapshot}
