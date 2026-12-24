import json
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from src.api.deps import get_ctx
from src.api.routers import replay_report
from src.db.pool import SCHEMA_VERSION, Pool
from src.explore.country_clues import learned
from src.i18n.errors import LocalizedHTTPException
from src.shared import prefs
from src.shared.paths import DATA_DIR
from src.sync.user_identity import user_id

router = APIRouter()

FORMAT = 2
DB_NAME = "geoguessr.db"
SETTINGS = "local_settings.json"
GAME_TABLES = ("game", "round", "round_replay")
PREVIOUS = DATA_DIR / "before-import"


async def _save_games(pool: Pool, folder: Path) -> None:
    async with pool.acquire() as conn:
        await conn.execute("ATTACH DATABASE $1 AS backup", str(folder / DB_NAME))
        try:
            async with conn.transaction():
                for table in GAME_TABLES:
                    await conn.execute(f"CREATE TABLE backup.{table} AS SELECT * FROM main.{table}")
                await conn.execute(f"PRAGMA backup.user_version = {SCHEMA_VERSION}")
        finally:
            await conn.execute("DETACH DATABASE backup")
    (folder / SETTINGS).write_text(json.dumps({"user_id": user_id()}), encoding="utf-8")
    (folder / learned.FILE_NAME).write_text(json.dumps(learned.load()), encoding="utf-8")


def _write_zip(out: Path) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps({"app": "PlonkMe", "format": FORMAT}))
        for name in (DB_NAME, SETTINGS, learned.FILE_NAME):
            z.write(out.parent / name, name)


@router.get("/user-data/export")
async def export_user_data(request: Request):
    tmp = Path(tempfile.mkdtemp(prefix="plonkme-export-"))
    try:
        out = tmp / "data.zip"
        await _save_games(get_ctx(request).db_pool, tmp)
        await run_in_threadpool(_write_zip, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return FileResponse(
        out,
        media_type="application/zip",
        filename=f"plonkme-data-{date.today().isoformat()}.plonkme",
        background=BackgroundTask(shutil.rmtree, tmp, ignore_errors=True),
    )


def _read_learned(z: zipfile.ZipFile) -> dict | None:
    """The learned marks of a backup, or None for one made before they were included."""
    if learned.FILE_NAME not in z.namelist():
        return None
    data = json.loads(z.read(learned.FILE_NAME))
    if not all(isinstance(ids, list) and all(isinstance(i, str) for i in ids) for ids in data.values()):
        raise LocalizedHTTPException(422, "invalid_backup")
    return data


def _unpack(upload: Path, staged: Path) -> tuple[str, dict | None]:
    try:
        with zipfile.ZipFile(upload) as z:
            manifest = json.loads(z.read("manifest.json"))
            if manifest.get("app") != "PlonkMe" or manifest.get("format") not in (1, FORMAT):
                raise LocalizedHTTPException(422, "invalid_backup")
            imported_id = json.loads(z.read(SETTINGS)).get("user_id", "")
            if not isinstance(imported_id, str):
                raise LocalizedHTTPException(422, "invalid_backup")
            marks = _read_learned(z)
            with z.open(DB_NAME) as src, staged.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        with closing(sqlite3.connect(staged)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            check = db.execute("PRAGMA quick_check").fetchone()[0]
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if version != SCHEMA_VERSION or check != "ok" or not tables.issuperset(GAME_TABLES):
            raise LocalizedHTTPException(422, "invalid_backup")
        return imported_id.strip(), marks
    except (zipfile.BadZipFile, KeyError, ValueError, AttributeError, sqlite3.Error) as e:
        raise LocalizedHTTPException(422, "invalid_backup") from e


async def _replace_games(pool: Pool, staged: Path, imported_id: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute("ATTACH DATABASE $1 AS backup", str(staged))
        try:
            async with conn.transaction():
                await conn.execute("DELETE FROM main.game")
                for table in GAME_TABLES:
                    columns = await conn.fetch(f"PRAGMA main.table_info({table})")
                    names = ", ".join(row["name"] for row in columns)
                    await conn.execute(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM backup.{table}")
                prefs.update(user_id=imported_id or None)
        finally:
            await conn.execute("DETACH DATABASE backup")


@router.post("/user-data/import")
async def import_user_data(request: Request):
    # A non-simple content type, so other websites can't post here without a CORS preflight.
    if request.headers.get("content-type") != "application/zip":
        raise LocalizedHTTPException(422, "invalid_backup")
    job = request.app.state.job
    if job and job.running:
        raise LocalizedHTTPException(409, "sync_running")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=DATA_DIR) as tmp:
        upload, staged = Path(tmp) / "upload.zip", Path(tmp) / DB_NAME
        with upload.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        imported_id, marks = await run_in_threadpool(_unpack, upload, staged)

        pool = get_ctx(request).db_pool
        PREVIOUS.mkdir(parents=True, exist_ok=True)
        (PREVIOUS / DB_NAME).unlink(missing_ok=True)
        await _save_games(pool, PREVIOUS)
        try:
            await _replace_games(pool, staged, imported_id)
            if marks is not None:
                learned.replace(marks)
        except sqlite3.Error as e:
            raise LocalizedHTTPException(422, "invalid_backup") from e
        except OSError as e:
            raise LocalizedHTTPException(500, "import_failed", diagnostic=str(e)) from e

    replay_report._CACHE.clear()  # noqa: SLF001
    return {"ok": True}
