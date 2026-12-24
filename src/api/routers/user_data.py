"""user_data.py — Export and import everything the user made, as one `.plonkme` file (a zip).

Included: games, clues, resources, settings, script-trainer results and the clue pack state.
Left out: map data (downloadable) and secrets (GeoGuessr cookie, Google API key).
"""

import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.api.routers import replay_report
from src.db.pool import SCHEMA_VERSION
from src.explore.country_clues import clues
from src.i18n.errors import LocalizedHTTPException
from src.i18n.lang import load as load_lang
from src.shared import prefs
from src.shared.paths import DATA_DIR

router = APIRouter()

FORMAT = 1
DB_NAME = "geoguessr.db"
SETTINGS = "local_settings.json"
FILES = (SETTINGS, "clue_pack_state.json", "study/scripts/sessions.json")
FOLDERS = ("clues", "resources")
# Settings that are secret or belong to this computer: never exported, never overwritten.
LOCAL_KEYS = ("google_key", "osmium_bin", "geo_resolution")
PREVIOUS = DATA_DIR / "before-import"  # what the last import replaced


def _portable(settings: dict) -> dict:
    return {k: v for k, v in settings.items() if k not in LOCAL_KEYS}


def _write_zip(out: Path, db_copy: Path) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps({"app": "PlonkMe", "format": FORMAT}))
        z.write(db_copy, DB_NAME)
        z.writestr(SETTINGS, json.dumps(_portable(prefs.load()), indent=2))
        for name in FILES:
            if name != SETTINGS and (DATA_DIR / name).is_file():
                z.write(DATA_DIR / name, name)
        for folder in FOLDERS:
            for path in sorted((DATA_DIR / folder).rglob("*")):
                rel = path.relative_to(DATA_DIR)
                if path.is_file() and ".staging" not in rel.parts and path.suffix != ".tmp":
                    packed = path.suffix in {".webp", ".parquet"}  # already compressed
                    z.write(path, rel.as_posix(), zipfile.ZIP_STORED if packed else None)


@router.get("/user-data/export")
async def export_user_data(request: Request):
    tmp = Path(tempfile.mkdtemp(prefix="plonkme-export-"))
    try:
        db_copy, out = tmp / DB_NAME, tmp / "data.zip"
        await get_ctx(request).db_pool.dump(db_copy)
        await run_in_threadpool(_write_zip, out, db_copy)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return FileResponse(
        out,
        media_type="application/zip",
        filename=f"plonkme-data-{date.today().isoformat()}.plonkme",
        background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True),
    )


def _allowed(name: str) -> bool:
    parts = name.split("/")
    if "\\" in name or ":" in name or any(p in {"", ".", ".."} for p in parts):
        return False
    return name == DB_NAME or name in FILES or parts[0] in FOLDERS


def _unpack(upload: Path, staged: Path) -> None:
    """Extract a backup into `staged`, rejecting anything that isn't one."""
    try:
        with zipfile.ZipFile(upload) as z:
            manifest = json.loads(z.read("manifest.json"))
            if manifest.get("app") != "PlonkMe" or manifest.get("format") != FORMAT:
                raise LocalizedHTTPException(422, "invalid_backup")
            for info in z.infolist():
                name = info.filename
                if info.is_dir() or not _allowed(name):
                    continue
                out = staged.joinpath(*PurePosixPath(name).parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        if not (staged / DB_NAME).is_file():
            raise LocalizedHTTPException(422, "invalid_backup")
        with closing(sqlite3.connect(staged / DB_NAME)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            check = db.execute("PRAGMA quick_check").fetchone()[0]
            db.execute("SELECT 1 FROM game, round LIMIT 1")
        if version != SCHEMA_VERSION or check != "ok":
            raise LocalizedHTTPException(422, "invalid_backup")
        # The backup's settings, plus this computer's own secrets and paths.
        saved = staged / SETTINGS
        imported = json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else {}
        local = {k: v for k, v in prefs.load().items() if k in LOCAL_KEYS}
        saved.write_text(json.dumps({**_portable(imported), **local}, indent=2), encoding="utf-8")
    except (zipfile.BadZipFile, KeyError, ValueError, AttributeError, sqlite3.Error) as e:
        raise LocalizedHTTPException(422, "invalid_backup") from e


def _swap_files(staged: Path) -> None:
    """Put the staged files in place, keeping the current ones in PREVIOUS. All or nothing."""
    moved: list[tuple[Path, Path]] = []  # (from, to), to undo on failure

    def move(src: Path, dst: Path) -> None:
        if src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
            moved.append((src, dst))

    try:
        for name in (*FOLDERS, *FILES):
            move(DATA_DIR / name, PREVIOUS / name)
            move(staged / name, DATA_DIR / name)
    except OSError:
        for src, dst in reversed(moved):
            dst.rename(src)
        raise


@router.post("/user-data/import")
async def import_user_data(request: Request):
    # A non-simple content type, so other websites can't post here without a CORS preflight.
    if request.headers.get("content-type") != "application/zip":
        raise LocalizedHTTPException(422, "invalid_backup")
    job = request.app.state.job
    if job and job.running:
        raise LocalizedHTTPException(409, "sync_running")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # Inside the data folder, so moving the files into place is a plain rename.
    with tempfile.TemporaryDirectory(prefix=".import-", dir=DATA_DIR) as tmp:
        upload, staged = Path(tmp) / "upload.zip", Path(tmp) / "data"
        with upload.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        await run_in_threadpool(_unpack, upload, staged)

        pool = get_ctx(request).db_pool
        shutil.rmtree(PREVIOUS, ignore_errors=True)
        PREVIOUS.mkdir(parents=True, exist_ok=True)
        await pool.dump(PREVIOUS / DB_NAME)
        try:
            with clues._LOCK:  # noqa: SLF001
                _swap_files(staged)
        except OSError as e:
            raise LocalizedHTTPException(500, "import_failed", diagnostic=str(e)) from e
        await pool.load(staged / DB_NAME)

    # Forget what was built from the old data.
    with clues._SUM_LOCK:  # noqa: SLF001
        clues._HAS = None  # noqa: SLF001
    replay_report._CACHE.clear()  # noqa: SLF001
    await load_lang(str(prefs.load().get("lang") or "en"))
    return {"ok": True}
