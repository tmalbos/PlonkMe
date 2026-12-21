"""geospatial_files.py — A geometry upload -> staged parquet, with its browser preview and region stats."""

import hashlib
import json
import os
import re
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from itertools import starmap
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from src.geo.frame import geoms_in
from src.i18n.errors import LocalizedHTTPException

GEOM_KINDS = ("polygons", "lines", "points")
GEOM_KIND = {"Polygon": "polygons", "LineString": "lines", "Point": "points"}

PREVIEW_PRECISION = 1e-5  # ~1 m, only for the GeoJSON sent to the browser
PREVIEW_MAX_FEATURES = 5000
MAX_SHADE = 3  # 4 shades in total (0 = main tone); keep equal to SHADES - 1 in ShadeDraw.jsx

# The size of lines / points as a slider position 0..SIZE_STEPS, the same scale as the draw tool's points and paths
# (SPOT_* in frontend .../edit/draw/spots.js, keep them in step).
SIZE_STEPS = 100
SIZE_DEFAULT = SIZE_STEPS // 2
_SIZE_MIN_KM = 0.1
_SIZE_MAX_KM = 5


def size_radius(size: int | None) -> float:
    """Degrees of latitude from the middle of a line / point to its edge, for slider position `size`."""
    v = min(SIZE_STEPS, max(0, SIZE_DEFAULT if size is None else int(size)))
    return _SIZE_MIN_KM * (_SIZE_MAX_KM / _SIZE_MIN_KM) ** (v / SIZE_STEPS) / 110.574


# What the lines / points of a photo clue's region are widened to when they are saved as polygons.
DEFAULT_SPOT_WIDTH = 2 * size_radius(None)


def dissolve(geoms):
    arr = np.asarray(geoms, dtype=object)
    if len(arr) == 1:
        return arr[0]
    if len(arr) > 1 and np.isin(shapely.get_type_id(arr), (3, 6)).all():
        try:
            out = shapely.coverage_union_all(arr)
        except shapely.errors.GEOSException:
            pass
        else:
            total = float(shapely.area(arr).sum())
            if shapely.is_valid(out) and abs(out.area - total) <= 1e-9 * total:
                return out
    return shapely.union_all(arr)


def widen(geoms, radius: float):
    """All the lines / points (multi-part ones and collections are taken apart) as ONE polygon geometry, each widened
    by `radius` degrees of latitude.

    Longitudes are squeezed by the cosine of each geometry's latitude while it is widened, so the width is the same on the
    ground in every direction. None when there is nothing to widen.
    """
    out = []
    arr = np.asarray(geoms, dtype=object)
    while (multi := np.isin(shapely.get_type_id(arr), (4, 5, 7))).any():
        arr = np.concatenate([shapely.get_parts(arr[multi]), arr[~multi]])
    for g in arr:
        if g is None or g.is_empty:
            continue
        k = max(float(np.cos(np.radians(g.centroid.y))), 1e-6)
        flat = shapely.transform(g, lambda c, k=k: c * np.array([k, 1.0]))
        out.append(
            shapely.transform(
                flat.buffer(radius, quad_segs=8), lambda c, k=k: c / np.array([k, 1.0])
            )
        )
    return shapely.union_all(out) if out else None


def thicken(geoms, size: int | None = None):
    """The area that lines / points stand for at slider position `size` (see widen). Only computed, never stored."""
    return widen(geoms, size_radius(size))


def widened_geojson(gdf: gpd.GeoDataFrame, size: int | None, outline=None) -> dict:
    """A file of lines / points as the polygons they stand for at slider position `size`, in the shape the browser reads
    saved polygons in (see _to_geojson): ONE merged geometry per category (the whole file when it has no names), with its
    name and color. Merged because overlapping pieces drawn as one path would leave holes where they cross.
    Clipped to the country like drawn and imported polygons are. Computed on demand, never stored.
    """
    geoms = gdf.geometry.to_numpy()
    named = {"name", "color"} <= set(gdf.columns)
    names = gdf["name"].astype(str).to_numpy() if named else np.zeros(len(gdf), dtype=object)
    order = list(dict.fromkeys(names))
    first = [int(np.flatnonzero(names == n)[0]) for n in order]
    wide = np.array(
        [thicken(geoms[names == n], size) or shapely.Polygon() for n in order], dtype=object
    )
    if outline is not None and not outline.is_empty:
        land = shapely.make_valid(outline)
        shapely.prepare(land)
        wide = shapely.intersection(wide, land)
    if not named:
        return _to_geojson(wide, precision=None)
    extra = {}
    if "color_overridden" in gdf.columns:
        extra["color_overridden"] = (
            gdf["color_overridden"].fillna(False).astype(bool).to_numpy()[first]
        )
    return _to_geojson(
        wide,
        precision=None,
        names=np.array(order, dtype=object),
        colors=gdf["color"].astype(str).to_numpy()[first],
        **extra,
    )


def _vertices(geoms) -> int:
    return int(shapely.get_num_coordinates(geoms).sum())


def _shades_of(gdf: gpd.GeoDataFrame) -> np.ndarray:
    """The `shade` column of a geometry file as ints 0..MAX_SHADE (zeros when it has none)."""
    if "shade" not in gdf.columns:
        return np.zeros(len(gdf), dtype=int)
    col = pd.to_numeric(gdf["shade"], errors="coerce").fillna(0)
    return col.astype(int).clip(0, MAX_SHADE).to_numpy()


def _to_geojson(
    geoms,
    limit: int | None = None,
    shades: np.ndarray | None = None,
    names: np.ndarray | None = None,
    colors: np.ndarray | None = None,
    extras: np.ndarray | None = None,
    blurs: np.ndarray | None = None,
    heights: np.ndarray | None = None,
    precision: float | None = PREVIEW_PRECISION,
    color_overridden: np.ndarray | None = None,
) -> dict:
    """GeometryCollection for the browser. When `shades` (one per geometry) has anything above 0 it is sent
    along as `shades`, in the same order as `geometries`.

    `precision` rounds the coordinates (`None` keeps them exact, for the editor that builds on them).
    """
    if limit and len(geoms) > limit:
        size = shapely.area(geoms)
        if size.any():  # polygons: the biggest ones always make it into the preview
            pick = np.sort(np.argsort(-size, kind="stable")[:limit])
        else:
            pick = np.arange(len(geoms))[:: -(-len(geoms) // limit)]
        geoms = geoms[pick]
        if shades is not None:
            shades = shades[pick]
        if names is not None:
            names, colors = names[pick], colors[pick]
        if color_overridden is not None:
            color_overridden = color_overridden[pick]
        if extras is not None:
            extras = extras[pick]
        if blurs is not None:
            blurs, heights = blurs[pick], heights[pick]
    g = shapely.set_precision(geoms, precision) if precision else geoms
    keep = ~shapely.is_empty(g)
    g = g[keep]
    out = {
        "type": "GeometryCollection",
        "geometries": [json.loads(s) for s in shapely.to_geojson(g)],
    }
    if shades is not None and shades[keep].any():
        out["shades"] = [int(v) for v in shades[keep]]
    if names is not None:
        out["names"] = [str(v) for v in names[keep]]
        out["colors"] = [str(v) for v in colors[keep]]
    if color_overridden is not None:
        out["color_overridden"] = [bool(v) for v in color_overridden[keep]]
    if blurs is not None:
        out["extra_blurs"] = [bool(v) for v in blurs[keep]]
        out["extra_heights"] = [int(v) for v in heights[keep]]
    if extras is not None:
        out["extras"] = [str(v) for v in extras[keep]]
    return out


# Regexes searched in each column name, by priority
NAME_FIELDS = ("name", "nombre", "label", "title", "categor", "tag", r"(^|[^a-z])id([^a-z]|$)")


def _topo_features(topo: dict) -> list[dict]:
    """TopoJSON -> GeoJSON features (every object), decoding the shared arcs."""
    tr = topo.get("transform")

    def pos(p):
        if not tr:
            return [p[0], p[1]]
        return [
            p[0] * tr["scale"][0] + tr["translate"][0],
            p[1] * tr["scale"][1] + tr["translate"][1],
        ]

    arcs = []
    for arc in topo.get("arcs", []):
        pts, x, y = [], 0, 0
        for p in arc:
            if tr:
                x += p[0]
                y += p[1]
                pts.append(pos((x, y)))
            else:
                pts.append([p[0], p[1]])
        arcs.append(pts)

    def line(idx):
        out: list = []
        for i in idx:
            seg = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(seg if not out else seg[1:])
        return out

    def geom(o):
        t = o.get("type")
        if t == "Point":
            return {"type": t, "coordinates": pos(o["coordinates"])}
        if t == "MultiPoint":
            return {"type": t, "coordinates": [pos(p) for p in o["coordinates"]]}
        if t == "LineString":
            return {"type": t, "coordinates": line(o["arcs"])}
        if t == "MultiLineString":
            return {"type": t, "coordinates": [line(a) for a in o["arcs"]]}
        if t == "Polygon":
            return {"type": t, "coordinates": [line(r) for r in o["arcs"]]}
        if t == "MultiPolygon":
            return {"type": t, "coordinates": [[line(r) for r in p] for p in o["arcs"]]}
        return None

    feats = []
    for obj in topo.get("objects", {}).values():
        items = obj.get("geometries", []) if obj.get("type") == "GeometryCollection" else [obj]
        for it in items:
            g = geom(it)
            if g:
                feats.append(
                    {"type": "Feature", "properties": it.get("properties") or {}, "geometry": g}
                )
    return feats


def _auto_names(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Every distinct value of the name-like column becomes its own named, colored category."""
    import colorsys

    cols = {str(c).lower(): c for c in gdf.columns if c != gdf.geometry.name}
    if len(cols) == 1:  # a lone attribute is the name, whatever it is called
        field = next(iter(cols.values()))
    else:
        field = next((c for p in NAME_FIELDS for k, c in cols.items() if re.search(p, k)), None)
    if field is None:
        field = next((c for c in cols.values() if gdf[c].dtype == object), None)
    if field is None:
        return gdf
    names = gdf[field].fillna("").astype(str).str.strip().replace("", "Unnamed")
    hexes = {}
    for i, n in enumerate(dict.fromkeys(names)):
        r, g, b = colorsys.hls_to_rgb(((i * 137.5) % 360) / 360, 0.55, 0.65)
        hexes[n] = f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"
    gdf = gdf.copy()
    gdf["name"] = names
    if "color" not in gdf.columns:
        gdf["color"] = names.map(hexes)
    return gdf


def _read_geo(data: bytes, suffix: str, tmp_dir: Path) -> gpd.GeoDataFrame:
    if suffix in {".json", ".topojson"}:
        try:
            doc = json.loads(data)
        except ValueError:
            doc = None
        if isinstance(doc, dict) and doc.get("type") == "Topology":
            feats = _topo_features(doc)
            if not feats:
                raise LocalizedHTTPException(422, "empty_topojson")
            return gpd.GeoDataFrame.from_features(feats, crs=4326)
    tmp = tmp_dir / f"{uuid.uuid4().hex}.upload{suffix}"
    tmp.write_bytes(data)
    try:
        if suffix == ".parquet":
            return gpd.read_parquet(tmp)
        if suffix == ".zip":
            return gpd.read_file(f"zip://{tmp}")
        if suffix == ".shp":
            raise LocalizedHTTPException(422, "shapefile_incomplete")
        return gpd.read_file(tmp)
    finally:
        tmp.unlink(missing_ok=True)


def _flatten(geoms) -> tuple[np.ndarray, np.ndarray]:
    """Every simple part of `geoms`, opening Multi* and collections all the way down.

    Returns (parts, index) where index[k] is the position in `geoms` that part k came from.
    shapely.get_parts only opens one level, so the MultiPolygon that make_valid / intersection
    leaves inside a GeometryCollection would otherwise survive whole and be dropped as a kind.
    """
    parts: list = []
    index: list[int] = []
    for i, g in enumerate(geoms):
        stack = [g]
        while stack:
            x = stack.pop()
            if x.geom_type.startswith("Multi") or x.geom_type == "GeometryCollection":
                stack.extend(x.geoms)
            else:
                parts.append(x)
                index.append(i)
    out = np.empty(len(parts), dtype=object)
    out[:] = parts
    return out, np.array(index, dtype=int)


def _process_geo(
    data: bytes, suffix: str, out: Path, outline=None, named: bool = False
) -> tuple[str, dict]:
    gdf = _read_geo(data, suffix, out.parent)
    return _process_gdf(gdf, len(data), out, outline, named)


def _process_gdf(
    gdf: gpd.GeoDataFrame,
    bytes_in: int,
    out: Path,
    outline=None,
    named: bool = False,
    preview: bool = True,
) -> tuple[str, dict]:
    gdf = gdf.set_crs(4326) if gdf.crs is None else gdf.to_crs(4326)
    if named and not {"name", "color"} <= set(gdf.columns):
        gdf = _auto_names(gdf)
    arr = gdf.geometry.to_numpy()
    present = ~shapely.is_missing(arr)
    arr = arr[present]
    shades = np.column_stack(
        [_shades_of(gdf)[present], np.flatnonzero(present)]
    )  # shade, source row
    parts, src = _flatten(arr)
    shades = shades[src]
    keep = ~shapely.is_empty(parts)
    parts, shades = parts[keep], shades[keep]

    kinds = {GEOM_KIND[g.geom_type] for g in parts if g.geom_type in GEOM_KIND}
    if not kinds:
        raise LocalizedHTTPException(422, "no_supported_geometries")
    if len(kinds) > 1:
        raise LocalizedHTTPException(422, "mixed_geometries", types=" and ".join(sorted(kinds)))
    kind = kinds.pop()

    if named and kind == "polygons" and not {"name", "color"} <= set(gdf.columns):
        raise LocalizedHTTPException(422, "map_only_area_names_required")

    if kind == "polygons":
        parts, src = _flatten(shapely.make_valid(parts))
        shades = shades[src]
        keep = ~shapely.is_empty(parts)
        parts, shades = parts[keep], shades[keep]
    keep = np.array([GEOM_KIND.get(g.geom_type) == kind for g in parts], dtype=bool)
    parts, shades = parts[keep], shades[keep]

    before = _vertices(parts)
    keep = ~shapely.is_empty(parts)
    parts, shades = parts[keep], shades[keep]
    if outline is not None and not outline.is_empty:
        parts = geoms_in(
            parts, outline.bounds
        )  # a country that crosses the antimeridian is stored past +-180
        land = shapely.make_valid(outline)
        shapely.prepare(land)
        crossing = ~shapely.covers(land, parts)
        cut = parts.copy()
        cut[crossing] = shapely.intersection(parts[crossing], land)
        clipped, src = _flatten(cut)
        shades = shades[src]
        keep = np.array([GEOM_KIND.get(g.geom_type) == kind for g in clipped], dtype=bool)
        parts, shades = clipped[keep], shades[keep]
        if not len(parts):
            raise LocalizedHTTPException(422, "file_outside_country")
    rows, shades = shades[:, 1], shades[:, 0]

    out = out.with_name(f"{out.stem}.{kind}{out.suffix}")
    cols = {}
    if kind == "polygons" and shades.any():
        cols["shade"] = shades
    if kind == "polygons" and "drawn" in gdf.columns:
        cols["drawn"] = np.ones(len(parts), dtype=bool)  # made with the shade draw tool
    if (kind == "polygons" or named) and {"name", "color"} <= set(gdf.columns):
        cols["name"] = gdf["name"].astype(str).to_numpy()[rows]
        cols["color"] = gdf["color"].astype(str).to_numpy()[rows]
        if "color_overridden" in gdf.columns:
            cols["color_overridden"] = (
                gdf["color_overridden"].fillna(False).astype(bool).to_numpy()[rows]
            )
        if "extra" in gdf.columns:
            cols["extra"] = gdf["extra"].fillna("").astype(str).to_numpy()[rows]
        if {"extra_blur", "extra_max_height"} <= set(gdf.columns):
            cols["extra_blur"] = gdf["extra_blur"].fillna(False).astype(bool).to_numpy()[rows]
            cols["extra_max_height"] = (
                pd.to_numeric(gdf["extra_max_height"], errors="coerce")
                .fillna(0)
                .astype(int)
                .to_numpy()[rows]
            )
    gpd.GeoDataFrame(cols, geometry=parts, crs=4326).to_parquet(out, compression="zstd")
    if named and kind != "polygons":  # map-only lines / points: rated like the area they cover
        areas = shapely.get_parts(thicken(parts))
        stats = region_stats(areas, np.zeros(len(areas), dtype=int), "polygons")
    else:
        stats = region_stats(parts, shades, kind, cols.get("name"))
    return kind, {
        "kind": kind,
        "features": len(parts),
        "vertices_before": before,
        "vertices_after": _vertices(parts),
        "bytes_in": bytes_in,
        "bytes_out": out.stat().st_size,
        "bbox": [float(v) for v in shapely.total_bounds(parts)],
        "geojson": _to_geojson(
            parts,
            PREVIEW_MAX_FEATURES,
            shades,
            cols.get("name"),
            cols.get("color"),
            cols.get("extra"),
            cols.get("extra_blur"),
            cols.get("extra_max_height"),
        )
        if preview
        else None,
        "stats": stats,  # pre-fills the ratings
    }


# ── region stats ───────────────────────────────────────────────────────────

MERGE_TOL_DEG = 0.0006  # ~65 m: gaps smaller than this between parts don't separate them
MAX_COMPONENTS = 500  # more than this and the spread is measured on an evenly spaced subset
SAMPLES = 64  # points taken along each component


def _km(pts: np.ndarray) -> np.ndarray:
    lat0 = np.radians(float(pts[:, 1].mean()))
    return np.column_stack([pts[:, 0] * 111.32 * np.cos(lat0), pts[:, 1] * 110.57])


def _mean_pairwise(xy: np.ndarray) -> float:
    n = len(xy)
    if n < 2:
        return 0.0
    d = np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])
    return float(d.sum() / (n * (n - 1)))


def _sample(part) -> np.ndarray:
    kind = part.geom_type
    if kind == "Point":
        return np.array([[part.x, part.y]], float)
    line = part.exterior if kind == "Polygon" else part
    if not line.length:
        return shapely.get_coordinates(part)[:1]
    at = np.linspace(0, line.length, SAMPLES, endpoint=False)
    return shapely.get_coordinates(shapely.line_interpolate_point(line, at))


def _components(parts: np.ndarray, kind: str) -> list:
    if kind == "points":
        merged = shapely.union_all(parts)
    else:
        merged = shapely.buffer(dissolve(parts), MERGE_TOL_DEG)
    return [c for c in shapely.get_parts(merged) if not c.is_empty]


_MEASURES: OrderedDict[bytes, tuple[int, float] | None] = OrderedDict()
_MEASURES_LOCK = threading.Lock()
_MEASURES_MAX = 256
_POOL = (
    ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1))
    if (os.cpu_count() or 1) > 1
    else None
)


def _measure_key(parts: np.ndarray, kind: str) -> bytes:
    h = hashlib.blake2b(kind.encode(), digest_size=16)
    for w in shapely.to_wkb(parts):
        h.update(len(w).to_bytes(8, "little"))
        h.update(w)
    return h.digest()


def _measure(parts: np.ndarray, kind: str) -> tuple[int, float] | None:
    comps = _components(parts, kind)
    if not comps:
        return None
    step = max(1, len(comps) // MAX_COMPONENTS)
    spreads = [_mean_pairwise(_km(_sample(c))) for c in comps[::step]]
    return len(comps), round(float(np.mean(spreads)), 3)


def _measures(jobs: list[tuple[np.ndarray, str]]) -> list[tuple[int, float] | None]:
    keys = list(starmap(_measure_key, jobs))
    with _MEASURES_LOCK:
        found = {k: _MEASURES[k] for k in set(keys) if k in _MEASURES}
        for k in found:
            _MEASURES.move_to_end(k)
    todo = {k: j for k, j in zip(keys, jobs, strict=True) if k not in found}
    if _POOL is not None and len(todo) > 1:
        done = list(_POOL.map(lambda j: _measure(*j), todo.values()))
    else:
        done = list(starmap(_measure, todo.values()))
    with _MEASURES_LOCK:
        for k, v in zip(todo, done, strict=True):
            _MEASURES[k] = v
        while len(_MEASURES) > _MEASURES_MAX:
            _MEASURES.popitem(last=False)
    found.update(zip(todo, done, strict=True))
    return [found[k] for k in keys]


def region_stats(parts: np.ndarray, shades: np.ndarray, kind: str, names=None) -> dict | None:
    if not len(parts):
        return None
    jobs = [(parts, kind)]
    if names is not None:
        jobs += [(parts[names == n], kind) for n in dict.fromkeys(names)]
    whole, *each = _measures(jobs)
    if whole is None:
        return None
    return {
        "group_components": None if names is None else [0 if g is None else g[0] for g in each],
        "polygons": len(parts) if kind == "polygons" else 0,
        "shades": len(np.unique(shades)) if len(shades) else 0,
        "components": whole[0],
        "spread_km": whole[1],
    }
