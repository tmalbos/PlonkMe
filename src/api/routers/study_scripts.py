"""study_scripts.py — Serves GeoNames dumps and stores timed-session results for the Scripts trainer."""

import json
import re
import shutil
import tempfile
import threading
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.i18n.errors import LocalizedHTTPException
from src.setup_data import HEADERS, SetupError, _download
from src.shared.paths import DATA_DIR

SCRIPTS_DIR = DATA_DIR / "study" / "scripts"
GEONAMES_DIR = SCRIPTS_DIR / "geonames"
SESSIONS_FILE = SCRIPTS_DIR / "sessions.json"
GEONAMES_URL = "https://download.geonames.org/export/dump"

router = APIRouter()
_sessions_lock = threading.Lock()


class SessionBody(BaseModel):
    script: str = Field(pattern=r"^[a-z]{2,8}$")
    good: int = Field(ge=0)
    bad: int = Field(ge=0)
    skipped: int = Field(ge=0)
    time_limit_sec: int = Field(gt=0)


class DownloadBody(BaseModel):
    codes: list[str] = Field(min_length=1, max_length=10)


def _clean_codes(codes: list[str]) -> list[str]:
    codes = [c.strip().upper() for c in codes if c.strip()]
    if not codes or len(codes) > 10 or not all(re.fullmatch(r"[A-Z]{2}", c) for c in codes):
        raise LocalizedHTTPException(422, "invalid_countries")
    return list(dict.fromkeys(codes))


def _zip_size(code: str) -> int | None:
    req = urllib.request.Request(f"{GEONAMES_URL}/{code}.zip", method="HEAD", headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return int(r.headers.get("Content-Length") or 0) or None
    except (OSError, ValueError):
        return None


def _read_sessions() -> list[dict]:
    if not SESSIONS_FILE.is_file():
        return []
    try:
        return json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise LocalizedHTTPException(500, "sessions_corrupted", filename=SESSIONS_FILE.name) from e


@router.get("/study/scripts/geonames/{code}")
async def geonames(code: str):
    if not re.fullmatch(r"[A-Za-z]{2}", code):
        raise LocalizedHTTPException(422, "invalid_country")
    path = GEONAMES_DIR / f"{code.upper()}.txt"
    if not path.is_file():
        raise LocalizedHTTPException(404, "geonames_file_missing", code=code.upper())
    return FileResponse(
        path,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/study/scripts/geonames-status")
def geonames_status(codes: str):
    """Which of the given country files are not on disk yet, and how big their download is."""
    missing = [
        c for c in _clean_codes(codes.split(",")) if not (GEONAMES_DIR / f"{c}.txt").is_file()
    ]
    sizes = [_zip_size(c) for c in missing]
    return {"missing": missing, "bytes": None if None in sizes else sum(sizes)}


@router.post("/study/scripts/geonames-download")
def geonames_download(body: DownloadBody):
    """Download the given country files from GeoNames and unpack them into the geonames folder."""
    GEONAMES_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="plonkme-") as tmp:
        for code in _clean_codes(body.codes):
            target = GEONAMES_DIR / f"{code}.txt"
            if target.is_file():
                continue
            pack, txt = Path(tmp) / f"{code}.zip", Path(tmp) / f"{code}.txt"
            try:
                _download(f"{GEONAMES_URL}/{code}.zip", pack, f"{code} place names")
                with (
                    zipfile.ZipFile(pack) as z,
                    z.open(f"{code}.txt") as src,
                    txt.open("wb") as out,
                ):
                    shutil.copyfileobj(src, out)
                part = target.with_suffix(".part")
                shutil.move(str(txt), part)
                part.replace(target)
            except SetupError as e:
                raise LocalizedHTTPException(
                    502, "geonames_download_failed", code=code, diagnostic=str(e)
                ) from e
            except (zipfile.BadZipFile, KeyError, OSError) as e:
                raise LocalizedHTTPException(502, "invalid_country_download", code=code) from e
    return {"ok": True}


@router.get("/study/scripts/sessions")
def list_sessions(script: str | None = None):
    """Timed sessions, newest first. Optionally filtered by script id."""
    sessions = _read_sessions()
    if script:
        sessions = [s for s in sessions if s["script"] == script]
    return sessions[::-1]


@router.post("/study/scripts/sessions", status_code=201)
def add_session(body: SessionBody):
    with _sessions_lock:  # two saves at once would each drop the other's session
        sessions = _read_sessions()
        record = {"date": datetime.now().isoformat(timespec="seconds"), **body.model_dump()}
        sessions.append(record)
        SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SESSIONS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(sessions, indent=2), encoding="utf-8")
        tmp.replace(SESSIONS_FILE)
    return record
