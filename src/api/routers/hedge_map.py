import asyncio
import gzip
from pathlib import Path
from struct import error as StructError
from tempfile import TemporaryDirectory, gettempdir
from zlib import error as ZlibError

import numpy as np
from fastapi import APIRouter, Request
from PIL import UnidentifiedImageError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src.geo.hedges import (
    country_samples,
    hedge_feature,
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
CACHE_DIR = Path(gettempdir()) / "plonkme-hedges"
SNAPSHOT_FILE = CACHE_DIR / "coverage.pmtiles"
_samples = {}  # country code -> covered blocks of the open snapshot
_build_lock = asyncio.Lock()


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


def _hedge(codes):
    data = np.concatenate([_data(code) for code in codes])
    return hedge_feature("+".join(codes), OUTLINES_FILE, codes, data)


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


@router.post("/points")
async def points(selection: Selection):
    return await _run(_hedge, selection.codes)


class Target(BaseModel):
    code: str
    target: float = Field(gt=0, le=4900)


def _areas(code, target):
    return target_areas(OUTLINES_FILE, code, _data(code), target)


@router.post("/areas")
async def areas(request: Target):
    return await _run(_areas, request.code, request.target)


@router.post("/upload")
async def upload_hedges(request: Request, filename: str = "coverage.pmtiles"):
    if not filename.lower().endswith(".pmtiles"):
        raise LocalizedHTTPException(422, "invalid_hedge_snapshot")
    _require_outlines()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="upload-", dir=CACHE_DIR) as folder:
        path = Path(folder) / "coverage.pmtiles"
        with path.open("wb") as file:
            async for chunk in request.stream():
                file.write(chunk)
        if not path.stat().st_size:
            raise LocalizedHTTPException(422, "empty_file")
        with path.open("rb") as file:
            header = file.read(127)
        if len(header) != 127 or header[:8] != b"PMTiles\x03" or header[99] != 2:
            raise LocalizedHTTPException(422, "invalid_hedge_snapshot")
        async with _build_lock:
            path.replace(SNAPSHOT_FILE)
            _samples.clear()
            # the outlines may have changed since the last snapshot
            for cached in (load_country, load_neighbors, part_boxes):
                cached.cache_clear()
    return {"snapshot": Path(filename).stem.removeprefix("street-view-")}
