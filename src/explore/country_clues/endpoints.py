"""endpoints.py — The routes that read a country's clues: the list, one file, and the summary /
subcontinents the world map and the relate picker use.
"""

import functools
import gzip
import hashlib
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from src.api.deps import get_ctx
from src.explore.country_clues.clues import (
    CATEGORY_IMG_RE,
    _asset,
    _cc,
    _countries_with_clues,
    _summary,
)
from src.explore.country_clues.clues_loader import clue_index, load_clues
from src.explore.country_clues.meta import payload as meta_payload
from src.explore.country_clues.regional_map_overlay import recolour
from src.explore.country_clues.subcontinents import SUBCONTINENTS
from src.shared import prefs

router = APIRouter()


# ── clues ──────────────────────────────────────────────────────────────────


@router.get("/clues/meta")
def clues_meta():
    """Tag tables, relation kinds and the drawing constants the frontend would otherwise copy."""
    return meta_payload()


@router.get("/clues/summary")
def clues_summary():
    """Countries that have at least one clue shown in the normal view (must stay above /clues/{cc})."""
    return {"countries": sorted(_summary())}


@router.get("/clues/subcontinents")
def clues_subcontinents():
    """[{id, label, countries, all}] where countries = the ones of that subcontinent that have clues,
    all = every country of the subcontinent.
    """
    have = _countries_with_clues()
    return [
        {
            "id": sid,
            "label": label,
            "countries": sorted(c for c in codes.split() if c in have),
            "all": sorted(codes.split()),
        }
        for sid, label, codes in SUBCONTINENTS
    ]


@router.get("/clues/{cc}/index")
def list_clue_index(cc: str):
    """One light stub per clue (id, scope, tags, score, image size, version): what the page needs to lay out."""
    return clue_index(_cc(cc))


@router.get("/clues/{cc}")
def list_clues(request: Request, cc: str, scope: str | None = None, ids: str | None = None):
    """The full clues of a country: all of them, only the national ones (scope=nat) or the given ids (ids=a,b)."""
    return JSONResponse(
        load_clues(
            _cc(cc),
            scope,
            ids.split(",") if ids is not None else None,
            get_ctx(request).local_geo,
        )
    )


@functools.lru_cache(maxsize=128)
def _overlay_gzip(path: str, mtime_ns: int, size: int, color: str) -> bytes:
    svg = recolour(Path(path).read_text(encoding="utf-8"), color)
    return gzip.compress(svg.encode("utf-8"), 6)


@router.get("/clues/{cc}/files/{name}")
def clue_file(cc: str, name: str, request: Request, v: str | None = None):
    # "no-cache" = the browser may keep it but must revalidate, so a file overwritten in place
    # (same name, new content) shows up right away.
    p = _asset(cc, name)
    if v and CATEGORY_IMG_RE.fullmatch(name):
        return FileResponse(
            p,
            media_type="image/webp",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )
    # The overlay is baked in the default colour; paint it with the colour picked in Settings on the way out,
    # so a change shows up the next time any regional clue is viewed (the file itself is not rewritten).
    if name.endswith(".overlay.svg"):
        color = str(prefs.load().get("stain_color") or "#c8283a")
        st = p.stat()
        etag = (
            f'W/"{st.st_mtime_ns:x}-{st.st_size:x}-{hashlib.md5(color.encode()).hexdigest()[:8]}"'
        )
        headers = {"Cache-Control": "no-cache", "ETag": etag, "Vary": "Accept-Encoding"}
        if etag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        if "gzip" in request.headers.get("accept-encoding", ""):
            return Response(
                _overlay_gzip(str(p), st.st_mtime_ns, st.st_size, color),
                media_type="image/svg+xml",
                headers={**headers, "Content-Encoding": "gzip"},
            )
        return Response(
            recolour(p.read_text(encoding="utf-8"), color),
            media_type="image/svg+xml",
            headers=headers,
        )
    # An SVG has to be served as such for the card to render it as a picture.
    media = "image/svg+xml" if p.suffix == ".svg" else None
    return FileResponse(p, media_type=media, headers={"Cache-Control": "no-cache"})
