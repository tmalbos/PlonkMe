"""regional_map_overlay.py — Pre-rendered, transparent map of a regional clue (a standalone SVG).

The clue card used to download the country's outline + borders and the clue's geometry and draw them
in the browser on every view. This module draws the same picture once, when the clue is saved, into a
self-contained SVG with NO background: the card then just lays it over the photo with a plain <img>.

The look mirrors frontend/src/pages/Explore/clues/RegionPreview.jsx (keep them in step):
  land            the country's outline (cream fill, grey stroke)
  borders         first-level borders
  polygons        red, lighter for rarer shades (`shade` column of the geometry file)
  lines / points  red
  pins            a polygon smaller than 0.09% of the country is drawn as a pin whose tip is the
                  polygon's centre (only when 12 or fewer qualify; more means a scattered region)

The outline and borders must arrive already simplified TOGETHER (src/geo/simplify.py); nothing is simplified
here, so shared borders keep matching.

The viewBox is tight around the drawing (a few units of margin), so the card aligns it with CSS.
Strokes use vector-effect="non-scaling-stroke": they stay the same width in screen px at any size.
"""

import itertools
import logging
import math
import threading
from collections import OrderedDict
from pathlib import Path

import geopandas as gpd
import numpy as np
import pyarrow.parquet as pq
import shapely

from src.explore.country_clues.edit_mode.uploads.geospatial_files import (
    PREVIEW_PRECISION,
    _shades_of,
    thicken,
)
from src.explore.country_clues.projections import make_projection
from src.explore.country_clues.regional_stain_areas import _borders, _outline

logger = logging.getLogger("uvicorn.error")

WIDTH = 1000  # map units across the country's width (same as the live preview)
PAD = 6  # margin around the drawing, map units
MAX_PIN_SHARE = 0.00071
MAX_PINS = 12
NEAR_UNITS = (
    40  # a small polygon this close (map units) to a bigger one is drawn as a shape, not a pin
)
PIN_D = "M0 0C-4.5 -13.5 -22.5 -27 -22.5 -45A22.5 22.5 0 1 1 22.5 -45C22.5 -27 4.5 -13.5 0 0Z"
PIN_HALF_W = 45
PIN_H = 75
PIN_W = (
    45  # pins whose boxes (PIN_W wide, PIN_TALL tall, tip at the bottom) overlap are drawn as one
)
PIN_TALL = 68

LAND = 'fill="#f6f4e4" stroke="#8b98a8" stroke-width="1" stroke-linejoin="round"'
STAIN_FILL = "#c8283a"
STAIN_STROKE = "#c8283a"
POLY = f'fill="{STAIN_FILL}" fill-opacity=".85" stroke="{STAIN_STROKE}" stroke-width="1" stroke-linejoin="round"'
NSS = 'vector-effect="non-scaling-stroke"'


def recolour(svg: str, fill: str) -> str:
    """The overlay with its stains painted in `fill` (the outline and borders keep their colours)."""
    if fill.lower() == STAIN_FILL:
        return svg
    return svg.replace(STAIN_FILL, fill)


SHADE_FACTORS = (
    1.0,
    0.6,
    0.3,
    0.1,
)  # fixed per shade; keep equal to SHADE_FACTORS in frontend geoDraw.js


def shade_factor(shade: float) -> float:
    """Fixed strength of a shade: 1 for the main tone (shade 0) down to 0.35 for the lightest (shade 3)."""
    return SHADE_FACTORS[max(0, min(int(shade), len(SHADE_FACTORS) - 1))]


def _walk(g):
    if g is None or g.is_empty:
        return
    if g.geom_type.startswith("Multi") or g.geom_type == "GeometryCollection":
        for p in g.geoms:
            yield from _walk(p)
    else:
        yield g


def _ring(coords, close: bool) -> str:
    pts = [f"{x:.1f} {y:.1f}" for x, y in np.asarray(coords).tolist()]
    kept = [p for p, _ in itertools.groupby(pts)]
    if len(kept) == 1 < len(pts):
        kept = pts[:2]
    return "M" + "L".join(kept) + ("Z" if close else "")


def _shapes(geom) -> tuple[str, str, list[tuple[float, float]]]:
    """(polygon path, line path, points) of a projected geometry."""
    polys: list[str] = []
    lines: list[str] = []
    pts: list[tuple[float, float]] = []
    for g in _walk(geom):
        kind = g.geom_type
        if kind == "Polygon":
            polys.append(_ring(g.exterior.coords, True))
            polys.extend(_ring(r.coords, True) for r in g.interiors)
        elif kind in {"LineString", "LinearRing"}:
            lines.append(_ring(g.coords, False))
        elif kind == "Point":
            pts.append((g.x, g.y))
    return "".join(polys), "".join(lines), pts


def _centre(poly) -> tuple[float, float]:
    x0, y0, x1, y1 = poly.exterior.bounds
    return (x0 + x1) / 2, (y0 + y1) / 2


def _alone(geoms: list, small: list[int]) -> list[int]:
    """The small polygons that are NOT near a bigger polygon (distance between bounding boxes)."""
    gone = set(small)
    bigger = [i for i, g in enumerate(geoms) if i not in gone and g.geom_type == "Polygon"]
    if not small or not bigger:
        return small
    b = shapely.bounds(np.array([geoms[i] for i in bigger], dtype=object))
    out = []
    for i in small:
        x0, y0, x1, y1 = shapely.bounds(geoms[i])
        dx = np.maximum(np.maximum(b[:, 0] - x1, x0 - b[:, 2]), 0)
        dy = np.maximum(np.maximum(b[:, 1] - y1, y0 - b[:, 3]), 0)
        if float(np.hypot(dx, dy).min()) > NEAR_UNITS:
            out.append(i)
    return out


def _merge_pins(pins: list) -> list:
    """Pins that would overlap become one pin in the middle of them (keep equal to mergePins in RegionPreview.jsx)."""
    out = [[x, y, s, 1] for (x, y), s in pins]
    merged = True
    while merged:
        merged = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                a, b = out[i], out[j]
                if abs(a[0] - b[0]) < PIN_W and abs(a[1] - b[1]) < PIN_TALL:
                    n = a[3] + b[3]
                    out[i] = [
                        (a[0] * a[3] + b[0] * b[3]) / n,
                        (a[1] * a[3] + b[1] * b[3]) / n,
                        min(a[2], b[2]),
                        n,
                    ]
                    del out[j]
                    merged = True
                    break
            if merged:
                break
    return [((x, y), s) for x, y, s, _ in out]


def _opacity(op: float | None) -> str:
    return "" if op is None else f' fill-opacity="{op:.3f}" stroke-opacity="{op:.3f}"'


_BASES: OrderedDict[tuple, tuple] = OrderedDict()
_BASES_LOCK = threading.Lock()
_BASES_MAX = 16


def _base(outline, borders, key: tuple, proj) -> tuple[str, str, float, tuple | None]:
    with _BASES_LOCK:
        hit = _BASES.get(key)
        if hit is not None and hit[0] is outline and hit[1] is borders:
            _BASES.move_to_end(key)
            return hit[2]
    po = proj(outline) if outline is not None else None
    land = _shapes(po)[0] if po is not None else ""
    border_d = _shapes(proj(borders))[1] if borders is not None and not borders.is_empty else ""
    total = po.area if po is not None else 0.0
    box = None
    if outline is not None and not outline.is_empty:
        box = tuple(float(v) for v in shapely.bounds(po))
    out = (land, border_d, total, box)
    with _BASES_LOCK:
        _BASES[key] = (outline, borders, out)
        while len(_BASES) > _BASES_MAX:
            _BASES.popitem(last=False)
    return out


def render_overlay(
    outline,
    borders,
    layers: list[tuple[np.ndarray, np.ndarray | None]],
    projection: str = "flat",
) -> str | None:
    """SVG text, or None when there is nothing to draw.

    outline / borders: lon/lat shapely geometries (or None), already simplified together. layers:
    [(geometries, shades)] where `geometries` are the singular parts of the clue's file and `shades` has
    one int per geometry. projection: one of projections.KINDS (the editor and the card draw with the same one).
    """
    everything = [
        g
        for g in (outline, *(g for geoms, _ in layers for g in geoms))
        if g is not None and not g.is_empty
    ]
    if not everything:
        return None
    x0, y0, x1, y1 = (float(v) for v in shapely.total_bounds(np.array(everything, dtype=object)))
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        return None

    mp = make_projection(
        projection, (x0, y0, x1, y1), shapely.get_coordinates(np.array(everything, dtype=object))
    )
    umin, vmin, umax, vmax = mp.extent
    w = max(umax - umin, 1e-6)
    h = max(vmax - vmin, 1e-6)
    height = round(min(1400, max(200, WIDTH * h / w)))
    s = min((WIDTH - 2 * PAD) / w, (height - 2 * PAD) / h)

    def project(c: np.ndarray) -> np.ndarray:
        uv = mp.fwd(c)
        return np.column_stack([PAD + (uv[:, 0] - umin) * s, PAD + (vmax - uv[:, 1]) * s])

    def proj(g):
        return shapely.transform(g, project)

    land, border_d, total, outline_box = _base(
        outline, borders, (projection, (x0, y0, x1, y1), umin, vmax, s), proj
    )

    parts: list[str] = []
    if land:
        parts.append(f'<path d="{land}" {LAND} {NSS} fill-rule="evenodd"/>')
    if border_d:
        parts.append(
            f'<path d="{border_d}" fill="none" stroke="#8b98a8" stroke-width=".8" stroke-linejoin="round" {NSS}/>'
        )

    # extent of what is drawn (pins stick out above their tip), for the tight viewBox
    minx = miny = math.inf
    maxx = maxy = -math.inf

    def grow(a: float, b: float, c: float, d: float) -> None:
        nonlocal minx, miny, maxx, maxy
        minx, miny, maxx, maxy = min(minx, a), min(miny, b), max(maxx, c), max(maxy, d)

    if outline_box is not None:
        grow(*outline_box)
    for g in (g for geoms, _ in layers for g in geoms):
        if g is None or g.is_empty:
            continue
        a, b, c, d = shapely.bounds(proj(g))
        grow(float(a), float(b), float(c), float(d))

    for geoms, shades in layers:
        sh = np.zeros(len(geoms), dtype=int) if shades is None else np.asarray(shades, dtype=int)
        pg = [proj(g) for g in geoms]
        small = [
            i for i, g in enumerate(pg)
            if g.geom_type == "Polygon" and total > 0 and g.area / total <= MAX_PIN_SHARE
        ]  # fmt: skip
        small = _alone(pg, small)
        pins: list[tuple[tuple[float, float], int]] = []
        if 0 < len(small) <= MAX_PINS:
            pins = _merge_pins([(_centre(pg[i]), int(sh[i])) for i in small])
            gone = set(small)
        else:
            gone = set()
        rest = [i for i in range(len(pg)) if i not in gone]
        rest_geoms = [pg[i] for i in rest]
        rest_shades = [int(sh[i]) for i in rest]

        _, lines, pts = (
            _shapes(shapely.GeometryCollection(rest_geoms)) if rest_geoms else ("", "", [])
        )
        if rest_geoms and any(v > 0 for v in rest_shades):
            tiers = sorted(
                set(rest_shades), reverse=True
            )  # lightest first: the main tone ends up on top
            for v in tiers:
                d = _shapes(
                    shapely.GeometryCollection(
                        [g for g, sv in zip(rest_geoms, rest_shades, strict=True) if sv == v]
                    )
                )[0]
                if d:
                    op = 0.85 * shade_factor(v) if v else None
                    # POLY already has a fill-opacity: a second one makes the SVG invalid (broken image).
                    poly = POLY if op is None else POLY.replace(' fill-opacity=".85"', "")
                    parts.append(f'<path d="{d}" {poly}{_opacity(op)} {NSS} fill-rule="evenodd"/>')
        elif rest_geoms:
            d = _shapes(shapely.GeometryCollection(rest_geoms))[0]
            if d:
                parts.append(f'<path d="{d}" {POLY} {NSS} fill-rule="evenodd"/>')
        if lines:
            parts.append(
                f'<path d="{lines}" fill="none" stroke="#c8283a" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" {NSS}/>'
            )
        for x, y in pts:
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5" fill="#c8283a" stroke="#fff" stroke-width="1" {NSS}/>'
            )

        for (x, y), v in pins:
            op = 0.85 * shade_factor(v) if v else None
            lon, lat = mp.inv(np.array([[umin + (x - PAD) / s, vmax - (y - PAD) / s]]))[0]
            parts.append(
                f'<g class="ov-pin" data-lon="{lon:.6f}" data-lat="{lat:.6f}" transform="translate({x:.1f} {y:.1f})" fill="#c8283a" '
                f'stroke="#c8283a" stroke-width="1"{_opacity(op) or ' fill-opacity=".85"'}>'
                f'<circle cy="-45" r="36" fill="transparent" stroke="none"/><path d="{PIN_D}" {NSS}/><circle cy="-45" r="8.3" fill="#fff" stroke="none"/></g>'
            )
            grow(x - PIN_HALF_W, y - PIN_H, x + PIN_HALF_W, y)

    if not parts or not math.isfinite(minx):
        return None
    minx, miny, maxx, maxy = minx - PAD, miny - PAD, maxx + PAD, maxy + PAD
    # a single point has no size: give it some room
    if maxx - minx < 60:
        cx = (minx + maxx) / 2
        minx, maxx = cx - 30, cx + 30
    if maxy - miny < 60:
        cy = (miny + maxy) / 2
        miny, maxy = cy - 30, cy + 30
    vw, vh = maxx - minx, maxy - miny
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{minx:.1f} {miny:.1f} {vw:.1f} {vh:.1f}" '
        f'width="{vw:.0f}" height="{vh:.0f}">' + "".join(parts) + "</svg>"
    )


# ── overlay (the region pre-drawn on its country) ──────────────────────────


def _render_overlay(
    cc: str, geo_file: Path, local, projection: str = "flat", size: int | None = None
) -> str | None:
    """SVG text of a clue's geometry drawn on its country, or None when it can't be made
    (geo layers not loaded, unreadable file). Never raises: the card then draws the geometry itself.
    A file of lines / points is drawn as one area as wide as `size` says (see thicken).
    """
    if local is None:
        logger.warning("Clue overlay for %s skipped: the geo layers are not loaded yet", cc)
        return None
    try:
        if "color" in pq.read_schema(geo_file).names:
            return None
        gdf = gpd.read_parquet(geo_file)
        geoms = shapely.set_precision(gdf.geometry.to_numpy(), PREVIEW_PRECISION)
        shades = _shades_of(gdf)
        keep = ~shapely.is_empty(geoms)
        outline = _outline(local, cc)
        if outline is not None:
            keep &= shapely.dwithin(geoms, outline, 0.01)  # nothing far from the trimmed outline
        borders = _borders(local, cc) if outline is not None else None
        geoms, shades = geoms[keep], shades[keep]
        if np.isin(shapely.get_type_id(geoms), (0, 1)).any():
            geoms = np.array(list(_walk(thicken(geoms, size))), dtype=object)
            shades = np.zeros(len(geoms), dtype=int)
        return render_overlay(outline, borders, [(geoms, shades)], projection)
    except Exception:
        logger.exception("Could not draw the overlay of %s", geo_file.name)
        return None
