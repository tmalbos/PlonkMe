"""app.py — FastAPI backend. Run: uvicorn src.api.app:app --port 8000."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from src.api.routers import (
    analysis,
    coach,
    coast_tagger,
    hedge_map,
    history,
    i18n,
    learned_clues,
    osm_extract,
    pbf_admin,
    replay_report,
    route,
    settings,
    status,
    streetview,
    study_scripts,
    sync,
    toponyms,
    user_data,
)
from src.app_context import AppContext
from src.explore import endpoints as explore
from src.explore import export_clues, import_clues, resources
from src.explore.country_clues import endpoints as clue_read
from src.explore.country_clues import regional_stain_areas as stain
from src.explore.country_clues.anki import endpoints as anki_export
from src.explore.country_clues.clue_imports import plonkit as plonkit_import
from src.explore.country_clues.edit_mode import endpoints as clue_edit
from src.explore.country_clues.edit_mode.uploads.map_making_files import endpoints as technical
from src.i18n.errors import LocalizedHTTPException, localized_http_exception_handler
from src.i18n.lang import load as load_lang
from src.shared import prefs
from src.shared.paths import DATA_DIR

DIST = Path(__file__).parents[2] / "frontend" / "dist"
DEFAULT_DB = DATA_DIR / "geoguessr.db"


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_dotenv()
    await load_lang(str(prefs.load().get("lang") or "en"))
    app.state.ctx = AppContext(db_path=os.environ.get("GEOGUESSR_DB") or str(DEFAULT_DB))
    app.state.job = None
    await app.state.ctx.init()
    yield
    await app.state.ctx.aclose()


app = FastAPI(lifespan=lifespan)
app.add_exception_handler(LocalizedHTTPException, localized_http_exception_handler)

for router_module in (
    status,
    sync,
    i18n,
    learned_clues,
    analysis,
    coach,
    anki_export,
    history,
    settings,
    study_scripts,
    clue_read,
    clue_edit,
    export_clues,
    import_clues,
    explore,
    resources,
    replay_report,
    streetview,
    route,
    technical,
    pbf_admin,
    osm_extract,
    coast_tagger,
    hedge_map,
    toponyms,
    stain,
    plonkit_import,
    user_data,
):
    app.include_router(router_module.router, prefix="/api")

# Built frontend (hash routing, so no fallback route is needed). Mounted last so /api wins.
if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
