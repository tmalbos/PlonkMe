"""tools.py — The endpoints' work for the "Draw" region editor: the units payload and the built drawing."""

import json
import threading
import uuid
from collections import OrderedDict
from pathlib import Path

import geopandas as gpd
import shapely

from src.explore.country_clues.edit_mode.draw.canvas import (
    COLORS,
    PALE,
    Item,
    _canvas,
    _layer,
    _polygonal,
    _units,
)
from src.explore.country_clues.edit_mode.uploads.geospatial_files import _process_gdf

_UNITS_JSON: OrderedDict[tuple[str, int], bytes] = OrderedDict()
_UNITS_JSON_LOCK = threading.Lock()
_UNITS_JSON_MAX = 6


def _payload_json(local, cc: str, level: int) -> bytes:
    key = (cc, level)
    with _UNITS_JSON_LOCK:
        hit = _UNITS_JSON.get(key)
        if hit is not None:
            _UNITS_JSON.move_to_end(key)
            return hit
    units = _units(local, cc, level)
    rows = ",".join(
        f'{{"id":{i},"name":{json.dumps(n, ensure_ascii=False)},"geometry":{shapely.to_geojson(g)}}}'
        for i, (n, g) in enumerate(units)
    )
    body = (
        f'{{"levels":{len(_layer(local, cc)[1])},"colors":{json.dumps(COLORS, ensure_ascii=False)},'
        f'"units":[{rows}]}}'
    ).encode()
    with _UNITS_JSON_LOCK:
        _UNITS_JSON[key] = body
        while len(_UNITS_JSON) > _UNITS_JSON_MAX:
            _UNITS_JSON.popitem(last=False)
    return body


def _build(
    local,
    cc: str,
    items: list[Item],
    staging: Path,
    colored: bool = True,
    shaded: bool = False,
    color_overrides: dict[int, str] | None = None,
) -> dict:
    canvas = _canvas(local, cc, items)
    shapes, extras, looks, slots = canvas.shapes(), canvas.extras, canvas.looks, canvas.slots
    names, geoms = [], []
    for n, g in shapes.items():
        g = _polygonal(g)
        if g is not None:
            names.append(n)
            geoms.append(g)
    if not names:
        return {"upload": None}
    overrides = (color_overrides or {}) if colored and not shaded else {}
    overridden = [slots[n] in overrides for n in names]
    if colored and not shaded:
        colors = [overrides.get(slots[n], COLORS[slots[n] % len(COLORS)]) for n in names]
    else:
        colors = [PALE] * len(geoms)
    pictures = [extras.get(n, "") for n in names]
    blurs = [bool(looks.get(n, (False, None))[0]) for n in names]
    heights = [looks.get(n, (False, None))[1] or 0 for n in names]
    if shaded:
        cols = {"shade": [int(n[1:]) for n in names], "drawn": [True] * len(names)}
        filename = "shades.geojson"
    else:
        cols = {
            "name": names,
            "color": colors,
            "extra": pictures,
            "extra_blur": blurs,
            "extra_max_height": heights,
        }
        if any(overridden):
            cols["color_overridden"] = overridden
        filename = "drawing.geojson"
    gdf = gpd.GeoDataFrame(cols, geometry=geoms, crs=4326)
    staging.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    size = sum(len(w) for w in shapely.to_wkb(geoms))
    _, info = _process_gdf(gdf, size, staging / f"{token}.parquet", preview=shaded)
    if not shaded:
        info["geojson"] = {
            "type": "GeometryCollection",
            "geometries": [json.loads(g) for g in shapely.to_geojson(geoms)],
            "names": names,
            "colors": colors,
            "extras": pictures,
            "extra_blurs": blurs,
            "extra_heights": heights,
        }
        if any(overridden):
            info["geojson"]["color_overridden"] = overridden
    (staging / f"{token}.meta.json").write_text(
        json.dumps({"name": filename, "stats": info.get("stats")}), encoding="utf-8"
    )
    return {"upload": {"token": token, "name": filename, **info}}
