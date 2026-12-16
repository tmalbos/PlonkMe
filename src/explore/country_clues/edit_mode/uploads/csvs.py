"""csvs.py — CSV uploads: a plain CSV is tidied, a CSV of named groups becomes colored areas."""

import base64
import colorsys
import csv
import io
import re
from difflib import get_close_matches
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
from PIL import Image, ImageOps
from shapely import STRtree
from unidecode import unidecode

from src.explore.country_clues.edit_mode.uploads.geospatial_files import (
    PREVIEW_MAX_FEATURES,
    _to_geojson,
    _vertices,
    region_stats,
)
from src.i18n.errors import LocalizedHTTPException

LEVEL_COLUMNS = ("state", "subregion", "city")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif", ".tif", ".tiff"}
EXTRA_MAX_PX = 640
EXTRA_QUALITY = 80
ADJ_TOL_DEG = 0.005  # areas closer than this (~500 m) count as neighbours
MIN_DISTANCE = 40.0  # Lab distance a color should keep from its neighbours' colors
FUZZY_MIN = 0.9  # a name that isn't equal still matches from this much coincidence on
ABS_PATH = re.compile(r'^"?([a-zA-Z]:[\\/]|/|\\\\)')


def normalize_name(value: str) -> str:
    """Lowercase, unaccented, spaces as underscores: 'São Paulo' -> 'sao_paulo'."""
    return re.sub(r"\s+", "_", unidecode(str(value)).strip().lower())


def level_columns(layer) -> list[str]:
    """The admin level columns of a layer, coarsest first, only the ones that really are a level.

    Files built by scripts/convert_geo.py carry admin1..adminN (one per level, no fallback fill).
    Older files only have state / subregion / city, where city repeats a coarser level when the
    country has fewer levels: a column that is empty or identical to the previous one is not a level.
    """
    if layer is None:
        return []
    cols = sorted(
        (c for c in layer.columns if re.fullmatch(r"admin\d+", c)), key=lambda c: int(c[5:])
    )
    if not cols:
        cols = [c for c in LEVEL_COLUMNS if c in layer.columns]
    out: list[str] = []
    prev = None
    for c in cols:
        vals = layer[c].fillna("").astype(str).str.strip()
        if not vals.ne("").any() or (prev is not None and vals.equals(prev)):
            continue
        out.append(c)
        prev = vals
    return out


class AreasError(Exception):
    """A problem in the CSV the user can fix (shown as a 422)."""


# ── colors ─────────────────────────────────────────────────────────────────

_M = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
_W = np.array([0.95047, 1.0, 1.08883])


def _lab(rgb) -> np.ndarray:
    c = np.asarray(rgb, float)
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    t = (c @ _M.T) / _W
    f = np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def _palette() -> list[tuple[float, float, float]]:
    out = []
    for n, (light, sat) in enumerate(((0.55, 0.65), (0.42, 0.75), (0.68, 0.55))):
        out.extend(colorsys.hls_to_rgb((i + n / 3) / 24, light, sat) for i in range(24))
    return out


_PALETTE = _palette()
_PALETTE_LAB = np.array([_lab(c) for c in _PALETTE])
_PALETTE_HEX = ["#" + "".join(f"{round(v * 255):02x}" for v in c) for c in _PALETTE]


def assign_colors(geoms: list) -> list[str]:
    """One hex color per geometry. Neighbours get colors at least MIN_DISTANCE apart when the palette
    allows it; among the colors that qualify, the least used one wins, so colors spread out evenly.
    """
    n = len(geoms)
    nbrs: list[set[int]] = [set() for _ in range(n)]
    if n > 1:
        arr = np.empty(n, dtype=object)
        arr[:] = geoms
        a, b = STRtree(arr).query(arr, predicate="dwithin", distance=ADJ_TOL_DEG)
        for i, j in zip(a.tolist(), b.tolist(), strict=True):
            if i != j:
                nbrs[i].add(j)
                nbrs[j].add(i)
    chosen = [-1] * n
    used = np.zeros(len(_PALETTE))
    for i in sorted(range(n), key=lambda k: (-len(nbrs[k]), k)):
        near = [chosen[j] for j in nbrs[i] if chosen[j] >= 0]
        if near:
            dist = np.linalg.norm(_PALETTE_LAB[:, None, :] - _PALETTE_LAB[near][None], axis=2).min(
                1
            )
            ok = np.flatnonzero(dist >= min(float(dist.max()), MIN_DISTANCE))
        else:
            ok = np.arange(len(_PALETTE))
        pick = int(ok[np.argmin(used[ok])])
        chosen[i] = pick
        used[pick] += 1
    return [_PALETTE_HEX[c] for c in chosen]


# ── extra_info ─────────────────────────────────────────────────────────────


def _data_uri(path: Path) -> str:
    if path.suffix.lower() == ".svg":
        return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode()
    img = ImageOps.exif_transpose(Image.open(path))
    img.load()
    img.thumbnail((EXTRA_MAX_PX, EXTRA_MAX_PX), Image.LANCZOS)
    img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=EXTRA_QUALITY)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


def _extra(value: str, base_dir: Path | None, cache: dict) -> str:
    """Text stays text; the path of an image / SVG becomes a data URI."""
    v = value.strip()
    if not v:
        return ""
    absolute = bool(ABS_PATH.match(v))
    p = Path(v.strip('"'))
    if not absolute:
        if base_dir is None or "\n" in v or p.suffix.lower() not in IMAGE_EXT | {".svg"}:
            return v
        p = base_dir / p
    if not p.is_file():
        if absolute:
            msg = f"extra_info: no file at {p}"
            raise AreasError(msg)
        return v
    if p not in cache:
        try:
            cache[p] = _data_uri(p)
        except Exception as e:
            msg = f"extra_info: could not read {p.name}: {e}"
            raise AreasError(msg) from e
    return cache[p]


# ── csv -> areas ───────────────────────────────────────────────────────────


def read_rows(data: bytes) -> list[list[str]]:
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [
        [c.strip() for c in r]
        for r in csv.reader(io.StringIO(text), dialect)
        if any(c.strip() for c in r)
    ]
    if len(rows) < 2 or len(rows[0]) < 2:
        msg = "CSV needs a header (GroupName,Level1,...) and at least one row"
        raise AreasError(msg)
    return rows


def csv_levels(rows: list[list[str]]) -> dict[str, str]:
    """GroupName -> "full" when only Level1 is filled, else "part" (a row with only Level1 wins)."""
    out: dict[str, str] = {}
    for r in rows[1:]:
        name = (r[1] if len(r) > 1 else "").strip().lower()
        if not name:
            continue
        if not any(c.strip() for c in r[2:]):
            out[name] = "full"
        elif out.get(name) != "full":
            out[name] = "part"
    return out


def _match(values: np.ndarray, uniques: list[str], wanted: str) -> np.ndarray:
    """Select the units of `wanted`, or of the closest name that still coincides with it.

    The closest name only counts when it coincides by at least FUZZY_MIN; otherwise nothing is
    selected.
    """
    hit = values == wanted
    if hit.any():
        return hit
    near = get_close_matches(wanted, uniques, n=1, cutoff=FUZZY_MIN)
    return values == near[0] if near else np.zeros(values.shape, dtype=bool)


def _row_units(
    row: list[str], level_i: list[int], levels: list[tuple[np.ndarray, list[str]]], n: int
) -> np.ndarray:
    """Select the units a CSV row points at; none when one of its levels names nothing."""
    mask = np.ones(len(levels[0][0]), dtype=bool)
    for k, i in enumerate(level_i):
        v = row[i].strip()
        if not v:
            continue
        if k >= len(levels):
            msg = f"Row {n}: Level{k + 1} isn't available ({len(levels)} levels for this country)"
            raise AreasError(msg)
        mask &= _match(levels[k][0], levels[k][1], normalize_name(v))
    return mask


def build_areas(rows: list[list[str]], layer, base_dir: Path | None = None):
    """-> (names, colors, extras, geometries): one entry per group, geometries in lon/lat.

    Rows that match no subdivision are skipped: the rest are still built, the user fixes the CSV if
    one of them was wrong.
    """
    cols = level_columns(layer)
    if not cols:
        msg = "This country has no subdivisions in the local data."
        raise AreasError(msg)
    head = [normalize_name(h) for h in rows[0]]
    extra_i = head.index("extra_info") if "extra_info" in head else None
    level_i = [i for i in range(1, len(head)) if i != extra_i]
    norm = {c: layer[c].fillna("").astype(str).map(normalize_name).to_numpy() for c in cols}
    uniques = {c: sorted({v for v in norm[c] if v}) for c in cols}
    levels = [(norm[c], uniques[c]) for c in cols]

    groups: dict[str, int] = {}
    extras: list[str] = []
    entries: list[tuple[int, np.ndarray]] = []  # (group, mask of the units the row selects)
    specific: list[int] = []
    cache: dict = {}
    for n, row in enumerate(rows[1:], start=2):
        row = [*row, *[""] * (len(head) - len(row))]
        name = row[0].strip()
        filled = [i for i in level_i if row[i].strip()]
        if not name or not filled:
            msg = f"Row {n}: needs a GroupName and at least Level1"
            raise AreasError(msg)
        mask = _row_units(row, level_i, levels, n)
        if not mask.any():
            continue
        g = groups.setdefault(name, len(groups))
        if g == len(extras):
            extras.append("")
        if not extras[g] and extra_i is not None:
            extras[g] = _extra(row[extra_i], base_dir, cache)
        entries.append((g, mask))
        specific.append(len(filled))

    owner = np.full(len(layer), -1)
    for k in sorted(
        range(len(entries)), key=lambda k: specific[k]
    ):  # specific rows last = they win
        owner[entries[k][1]] = entries[k][0]
    units = shapely.make_valid(layer.geometry.to_numpy())
    names, keep_extra, geoms = [], [], []
    for name, g in groups.items():
        sel = units[owner == g]
        if not len(sel):
            continue
        union = shapely.union_all(sel)
        polys = [p for p in shapely.get_parts(union) if p.geom_type in {"Polygon", "MultiPolygon"}]
        if polys:
            names.append(name)
            keep_extra.append(extras[g])
            geoms.append(shapely.union_all(polys))
    if not geoms:
        msg = "No areas could be built from that CSV"
        raise AreasError(msg)
    return names, assign_colors(geoms), keep_extra, geoms


# ── converters (run in a thread) ───────────────────────────────────────────


def _process_csv(data: bytes, out: Path) -> dict:
    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [
        [c.strip() for c in r]
        for r in csv.reader(io.StringIO(text), dialect)
        if any(c.strip() for c in r)
    ]
    if len(rows) < 2 or len(rows[0]) < 2:
        raise LocalizedHTTPException(422, "csv_header_and_row_required")
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    out.write_text(buf.getvalue(), encoding="utf-8")
    return {
        "rows": rows[:200],
        "levels": csv_levels(rows[:200]),
        "row_count": len(rows) - 1,
        "bytes_in": len(data),
        "bytes_out": out.stat().st_size,
    }


def _process_csv_areas(data: bytes, cc: str, local, base_dir: Path | None, out: Path) -> dict:
    layer = None if local is None else local._admin_layer(cc)  # noqa: SLF001
    try:
        names, colors, extras, geoms = build_areas(read_rows(data), layer, base_dir)
    except AreasError as e:
        raise LocalizedHTTPException(422, "csv_areas_failed", diagnostic=str(e)) from e
    arr = np.empty(len(geoms), dtype=object)
    arr[:] = geoms
    shades = np.zeros(len(arr), dtype=int)
    blurs = np.zeros(len(arr), dtype=bool)
    heights = np.zeros(len(arr), dtype=int)
    cols = {
        "name": np.array(names, dtype=object),
        "color": np.array(colors, dtype=object),
        "extra": np.array(extras, dtype=object),
        "extra_blur": blurs,
        "extra_max_height": heights,
    }
    gpd.GeoDataFrame(cols, geometry=arr, crs=4326).to_parquet(out, compression="zstd")
    parts = shapely.get_parts(arr)
    return {
        "kind": "polygons",
        "features": len(parts),
        "vertices_before": _vertices(parts),
        "vertices_after": _vertices(parts),
        "bytes_in": len(data),
        "bytes_out": out.stat().st_size,
        "bbox": [float(v) for v in shapely.total_bounds(arr)],
        "geojson": _to_geojson(
            arr,
            PREVIEW_MAX_FEATURES,
            shades,
            cols["name"],
            cols["color"],
            cols["extra"],
            blurs,
            heights,
        ),
        "stats": region_stats(parts, np.zeros(len(parts), dtype=int), "polygons"),
    }
