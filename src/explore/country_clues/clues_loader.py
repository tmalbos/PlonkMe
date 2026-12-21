"""clues_loader.py — How the clue page reads a country's clues: a light index first, then the full clues in batches.

GET /clues/{cc}/index          one small stub per clue: enough to lay the page out and to know what is left to load
GET /clues/{cc}?scope=&ids=    the full clues: all of them, only the national ones, or only the given ids
"""

import contextlib
import csv
import io
import json
import zlib

import pyarrow.parquet as pq
from PIL import Image

from src.explore.country_clues.clues import CLUES_DIR, _load, _yaml_path
from src.explore.country_clues.edit_mode.endpoints import clue_geo
from src.explore.country_clues.edit_mode.uploads.csvs import csv_levels
from src.explore.country_clues.projection_rules import projection_for
from src.explore.country_clues.regional_map_overlay import recolour
from src.shared import prefs

FILE_KINDS = ("image", "svg", "overlay", "polygons", "lines", "points")

_ITEMS: dict[str, tuple[int, list[dict]]] = {}  # country -> (clues.yaml mtime, parsed clues)
_SIZES: dict[tuple[str, int], list[int] | None] = {}  # (image path, mtime) -> [width, height]


def _items(cc: str) -> list[dict]:
    """The clues of a country. The yaml is parsed again only when the file changes."""
    try:
        stamp = _yaml_path(cc).stat().st_mtime_ns
    except OSError:
        return []
    hit = _ITEMS.get(cc)
    if hit is None or hit[0] != stamp:
        hit = _ITEMS[cc] = (stamp, _load(cc))
    return [dict(c) for c in hit[1]]


def _settings() -> tuple[str, dict]:
    saved = prefs.load()
    return str(saved.get("stain_color") or "#c8283a"), saved.get("clue_depths") or {}


def _rev(cc: str, c: dict, color: str) -> int | None:
    """Cache-buster of a clue's files: their newest mtime (the overlay also follows the stain colour)."""
    rev = 0
    for kind in FILE_KINDS:
        p = CLUES_DIR / cc / c[kind] if c.get(kind) else None
        if p and p.is_file():
            rev = max(rev, p.stat().st_mtime_ns)
    if not rev:
        return None
    return rev + (zlib.crc32(color.encode()) if c.get("overlay") else 0) + (c.get("geo_size") or 0)


def _image_size(cc: str, c: dict) -> list[int] | None:
    """[width, height] of a clue's image, read from the file header (remembered while the file doesn't change)."""
    if not c.get("image"):
        return None
    path = CLUES_DIR / cc / c["image"]
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return None
    if key not in _SIZES:
        try:
            with Image.open(path) as img:
                _SIZES[key] = list(img.size)
        except Exception:  # noqa: BLE001
            _SIZES[key] = None
    return _SIZES[key]


def clue_index(cc: str) -> list[dict]:
    """A stub per clue, in saved order. `v` changes whenever anything the card shows changes."""
    color, depths = _settings()
    projection = projection_for(cc)
    out = []
    for c in _items(cc):
        body = json.dumps(c, sort_keys=True, default=str).encode()
        depth = depths.get(f"{cc}/{c.get('id')}")
        out.append(
            {
                "id": c.get("id"),
                "scope": c.get("scope"),
                "tags": c.get("tags") or [],
                "score": c.get("score"),
                "relations": [r for r in c.get("relations") or [] if r.get("type") == "group"],
                "image_size": _image_size(cc, c),
                "max_height": c.get("max_height"),
                "v": f"{zlib.crc32(body):x}-{_rev(cc, c, color)}-{depth}-{projection}",
            }
        )
    return out


def _geo_files(c: dict) -> dict[str, str]:
    """The geometry files the card draws: for a prefix-coloured clue, the map of the depth it opens on."""
    levels = {int(d): n for d, n in (c.get("levels") or {}).items()}
    depth = c.get("depth") if c.get("depth") in levels else min(levels, default=None)
    out = {}
    for kind in ("polygons", "lines", "points"):
        if c.get(kind):
            out[kind] = levels[depth] if kind == "polygons" and levels else c[kind]
    return out


def _embed(cc: str, c: dict, color: str, local=None) -> None:
    """What the card would otherwise fetch on its own, so one batch holds everything it needs."""
    if c.get("overlay") and not c.get("view") and _geo_files(c):
        p = CLUES_DIR / cc / c["overlay"]
        if p.is_file():
            svg = recolour(p.read_text(encoding="utf-8"), color)
            c["overlay_svg"] = svg if 'class="ov-pin"' in svg else ""
            return
    geo = {}
    for kind, name in _geo_files(c).items():
        with contextlib.suppress(Exception):
            # lines / points come as the polygons they stand for, like every other area of a map-only clue
            thin = kind != "polygons" and c.get("geo_size") is not None
            geo[kind] = clue_geo(cc, name, c["geo_size"], local) if thin else clue_geo(cc, name)
    if geo:
        c["geo"] = geo


def load_clues(
    cc: str, scope: str | None = None, ids: list[str] | None = None, local=None
) -> list[dict]:
    items = _items(cc)
    if scope:
        items = [c for c in items if c.get("scope") == scope]
    if ids is not None:
        want = set(ids)
        items = [c for c in items if c.get("id") in want]
    color, depths = _settings()
    projection = projection_for(cc)
    for c in items:
        c["projection"] = projection
        if f"{cc}/{c.get('id')}" in depths:
            c["depth"] = depths[f"{cc}/{c.get('id')}"]
        if c.get("csv"):
            p = CLUES_DIR / cc / c["csv"]
            if p.is_file():
                c["csv_rows"] = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8"))))
                c["csv_levels"] = csv_levels(c["csv_rows"])
        if c.get(
            "polygons"
        ):  # drawn areas (name + color columns): the editor opens them straight in Draw
            with contextlib.suppress(Exception):
                names = set(pq.read_schema(CLUES_DIR / cc / c["polygons"]).names)
                c["drawn"] = {"name", "color"} <= names
                c["shaded"] = "drawn" in names  # made with the shade draw tool (photo clues)
        _embed(cc, c, color, local)
        rev = _rev(cc, c, color)
        if rev:
            c["rev"] = rev
        size = _image_size(cc, c)
        if size:
            c["image_size"] = size
    return items
