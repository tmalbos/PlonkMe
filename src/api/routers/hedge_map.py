import asyncio
import gzip
from pathlib import Path
from struct import error as StructError
from tempfile import TemporaryDirectory, gettempdir
from zlib import error as ZlibError

import httpx
from fastapi import APIRouter, Request
from PIL import UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from src.geo.hedges import BOUNDARIES_FILE, build_hedges
from src.i18n.errors import LocalizedHTTPException

router = APIRouter(prefix="/technical/hedges")
BOUNDARIES_URL = f"https://naturalearth.s3.amazonaws.com/10m_cultural/{BOUNDARIES_FILE}"
CACHE_DIR = Path(gettempdir()) / "plonkme-hedges"
_build_lock = asyncio.Lock()


def _read_snapshot(upload: Path, filename: str):
    with upload.open("rb") as file:
        header = file.read(127)
    if len(header) != 127 or header[:8] != b"PMTiles\x03" or header[99] != 2:
        raise LocalizedHTTPException(422, "invalid_hedge_snapshot")

    boundaries = CACHE_DIR / BOUNDARIES_FILE
    if not boundaries.is_file():
        download = upload.parent / BOUNDARIES_FILE
        try:
            with httpx.stream("GET", BOUNDARIES_URL, timeout=60) as response:
                response.raise_for_status()
                with download.open("wb") as file:
                    for chunk in response.iter_bytes():
                        file.write(chunk)
            download.replace(boundaries)
        except (httpx.HTTPError, OSError) as exc:
            raise LocalizedHTTPException(502, "hedge_boundaries_failed") from exc

    try:
        result = build_hedges(upload, boundaries)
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
    result["snapshot"] = Path(filename).stem.removeprefix("street-view-")
    return result


@router.post("/upload")
async def upload_hedges(request: Request, filename: str = "coverage.pmtiles"):
    if not filename.lower().endswith(".pmtiles"):
        raise LocalizedHTTPException(422, "invalid_hedge_snapshot")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="upload-", dir=CACHE_DIR) as folder:
        path = Path(folder) / "coverage.pmtiles"
        with path.open("wb") as file:
            async for chunk in request.stream():
                file.write(chunk)
        if not path.stat().st_size:
            raise LocalizedHTTPException(422, "empty_file")
        async with _build_lock:
            return await run_in_threadpool(_read_snapshot, path, filename)
