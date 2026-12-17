"""osm_fast.py — Roads, rivers and water bodies for the OSM extractor, kept in memory once read.

osmium-tool cuts the big file down to a small cached .osm.pbf per kind (C++, one pass), pyosmium reads it once,
and every filter change after that works on the arrays in memory.
"""

import hashlib
import json
import logging
import math
import operator
import re
import threading
from array import array
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import numpy as np
import shapely

from src.geo import osmium_tool, road_join

log = logging.getLogger("uvicorn.error")

# kind -> (tag key, tag value or None for any, osmium tags-filter expression)
KINDS = {
    "roads": ("highway", None, "w/highway"),
    "rivers": ("waterway", None, "w/waterway"),
    "water": ("natural", "water", "wr/natural=water"),
}
PREVIEW_TOL = 5e-5  # degrees (~5 m): only the map is simplified, the export keeps every node
TOP_VALUES = 30
MAX_KEYS = 500
_COMPARE = {"gt": operator.gt, "ge": operator.ge, "lt": operator.lt, "le": operator.le}
_NUMBER = re.compile(r"\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
_LOCK = threading.Lock()
_PART_TYPE = (0, 1, 3)
_MULTI = (shapely.multipoints, shapely.multilinestrings, shapely.multipolygons)


def _small_file(src: Path, kind: str, cache_dir: Path) -> Path:
    try:
        osmium_tool.require()
    except osmium_tool.OsmiumMissingError:
        return src
    st = src.stat()
    key = hashlib.sha1(f"{src.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    out = cache_dir / f"{kind}-{key}.osm.pbf"
    if out.is_file() and out.stat().st_size > 0:
        return out
    cache_dir.mkdir(parents=True, exist_ok=True)
    part = cache_dir / f"{kind}-{key}.part.osm.pbf"
    try:
        osmium_tool.run(
            ["tags-filter", str(src), KINDS[kind][2], "--output", str(part), "--overwrite"]
        )
    except osmium_tool.OsmiumError:
        log.warning("osmium tags-filter failed; reading the file directly", exc_info=True)
        part.unlink(missing_ok=True)
        return src
    part.replace(out)
    return out


def _read(path: Path, kind: str) -> dict:
    import osmium

    key, value, _expr = KINDS[kind]
    areas = kind == "water"
    match = osmium.filter.KeyFilter(key) if value is None else osmium.filter.TagFilter((key, value))
    if areas:
        fp = osmium.FileProcessor(str(path)).with_areas(match)
    else:
        fp = osmium.FileProcessor(str(path), osmium.osm.NODE | osmium.osm.WAY).with_locations()
        fp = fp.with_filter(osmium.filter.EmptyTagFilter().enable_for(osmium.osm.NODE))
        fp = fp.with_filter(match.enable_for(osmium.osm.WAY))

    factory = osmium.geom.WKBFactory()
    raw: list = []
    cols: dict[str, tuple[array, list]] = {}
    seen: dict[str, str] = {}  # one copy of each repeated value

    def put(k: str, i: int, v: str) -> None:
        col = cols.get(k)
        if col is None:
            col = cols[k] = (array("l"), [])
        col[0].append(i)
        col[1].append(seen.setdefault(v, v))

    for o in fp:
        if not (o.is_area() if areas else o.is_way()):
            continue
        tag = o.tags.get(key)
        if tag is None or (value is not None and tag != value):
            continue
        try:
            geom = factory.create_multipolygon(o) if areas else factory.create_linestring(o)
        except Exception:  # noqa: BLE001  # broken ring, or a node location is unknown
            continue
        i = len(raw)
        raw.append(geom)
        put("osm_id", i, str(o.orig_id() if areas else o.id))
        for t in o.tags:
            put(t.k, i, t.v)

    geoms = shapely.from_wkb(np.array(raw, dtype=object)) if raw else np.empty(0, dtype=object)
    return {"geoms": geoms, "cols": cols}


def clip_features(geoms: np.ndarray, area) -> np.ndarray:
    """Clip crossing features in place and return the mask of drawable features."""
    keep = ~shapely.is_missing(geoms) & ~shapely.is_empty(geoms)
    if area is None or not len(geoms):
        return keep
    shapely.prepare(area)
    inside = keep & shapely.covers(area, geoms)
    crossing = np.flatnonzero(keep & ~inside & shapely.intersects(area, geoms))
    for i in crossing:
        geom = geoms[i]
        dimension = shapely.get_dimensions(geom)
        w, s, e, n = geom.bounds  # padded: a straight east-west way has an empty box
        local = shapely.clip_by_rect(area, w - 1e-6, s - 1e-6, e + 1e-6, n + 1e-6)
        try:
            cut = shapely.intersection(geom, local)
        except shapely.GEOSException:
            cut = shapely.intersection(shapely.make_valid(geom), shapely.make_valid(local))
        parts = shapely.get_parts(shapely.get_parts(cut))
        parts = parts[
            (shapely.get_type_id(parts) == _PART_TYPE[dimension]) & ~shapely.is_empty(parts)
        ]
        if len(parts):
            geoms[i] = parts[0] if len(parts) == 1 else _MULTI[dimension](parts)
            inside[i] = True
    return inside


def _preview_lines(lines: np.ndarray, area) -> np.ndarray:
    preview = shapely.simplify(lines, PREVIEW_TOL, preserve_topology=False)
    if area is not None:
        crossing = ~shapely.covers(area, preview)
        preview[crossing] = lines[crossing]
    return preview


def load(ds: dict, kind: str, cache_dir: Path, area: Callable) -> dict:
    """area() = the country polygon(s), or None when the file holds no complete boundary."""
    with _LOCK:
        cache = ds.setdefault("fast", {})
        if kind not in cache:
            data = _read(_small_file(ds["path"], kind, cache_dir), kind)
            outline = data["area"] = area()
            geoms = data["geoms"]
            inside = data["inside"] = clip_features(geoms, outline)
            if kind == "water":  # roads / rivers are previewed after joining (see features)
                lines = shapely.boundary(geoms[inside])
                data["preview"] = np.empty(len(geoms), dtype=object)
                data["preview"][inside] = _preview_lines(lines, outline)
            cache[kind] = data
        return cache[kind]


def column(data: dict, key: str) -> np.ndarray:
    """The value of `key` for every feature ("" when missing)."""
    cache = data.setdefault("columns", {})
    out = cache.get(key)
    if out is None:
        out = cache[key] = np.full(len(data["geoms"]), "", dtype=object)
        col = data["cols"].get(key)
        if col is not None:
            out[np.frombuffer(col[0], dtype=col[0].typecode)] = col[1]
    return out


def _inside(data: dict) -> np.ndarray:
    return data.get("inside", np.ones(len(data["geoms"]), dtype=bool))


def _number(text: str) -> float:
    m = _NUMBER.match(text.replace(",", "."))
    return float(m.group(1)) if m else math.nan


def _test(values: list, op: str, wanted: str):
    if op == "exists":
        return (v != "" for v in values)
    if op == "missing":
        return (v == "" for v in values)
    if op == "eq":
        return (v == wanted for v in values)
    if op == "ne":
        return (v != wanted for v in values)
    if op in {"regex", "nregex"}:
        try:
            rx = re.compile(wanted, re.IGNORECASE)
        except re.error as e:
            msg = f"Invalid regular expression: {e}"
            raise ValueError(msg) from e
        hit = op == "regex"
        return ((v != "" and rx.search(v) is not None) == hit for v in values)
    limit = _number(wanted)
    if math.isnan(limit):
        msg = "That filter needs a number."
        raise ValueError(msg)
    compare = _COMPARE[op]  # NaN (missing or not a number) never passes
    return (compare(_number(v), limit) for v in values)


def select(data: dict, filters: list, rules: list, excluded: list) -> np.ndarray:
    """Indices of the features that pass every ticked-values filter and every rule."""
    n = len(data["geoms"])
    keep = _inside(data).copy()
    gone = {x for x in excluded if not x.startswith("ref:")}  # deleted by hand (way ids)
    if gone:
        keep &= np.fromiter((v not in gone for v in column(data, "osm_id")), bool, n)
    for f in filters:
        if f.values:
            wanted = set(f.values)
            keep &= np.fromiter((v in wanted for v in column(data, f.key)), bool, n)
    for r in rules:
        keep &= np.fromiter(_test(column(data, r.key).tolist(), r.op, r.value), bool, n)
    return np.flatnonzero(keep)


def features(
    data: dict, idx: np.ndarray, kind: str, excluded: list, merged: list | None = None
) -> dict:
    """What the selected ways / areas turn into. Roads and rivers come out joined, one feature each (see road_join).
    members[f] = the ways (positions in data) of feature f, refs[f] = its ref when it is a whole road.
    merged = groups of way ids unioned by hand (rivers only).
    The last result is kept, so hovering and exporting don't join again.
    """
    drop = {x[4:] for x in excluded if x.startswith("ref:")}
    merged = (merged or []) if kind == "rivers" else []
    rev = hashlib.sha1(idx.tobytes() + repr((sorted(drop), merged)).encode()).hexdigest()[:16]
    with _LOCK:
        last = data.get("result")
        if last and last["rev"] == rev:
            return last
        lead: dict = {}
        if kind != "water":
            # a way cut by the country boundary can be several lines
            lines, way = shapely.get_parts(data["geoms"][idx], return_index=True)
            way = idx[way]
            if kind == "roads":
                keys = ("ref", "name", "oneway", "highway", "junction")
                cols = {k: column(data, k)[way].tolist() for k in keys}
                geoms, members, refs = road_join.join(lines, cols, drop)
            else:
                geoms, members = road_join.join_rivers(lines, column(data, "name")[way].tolist())
                refs = [None] * len(members)
            area = data.get("area")
            kept = np.flatnonzero(clip_features(geoms, area))
            geoms = geoms[kept]
            members = [[int(way[i]) for i in members[k]] for k in kept]
            refs = [refs[k] for k in kept]
            if merged:
                ids = column(data, "osm_id")
                geoms, members, lead = road_join.union(geoms, members, ids, merged)
                refs = [None] * len(members)
            preview = _preview_lines(geoms, area)
        else:
            geoms, preview = data["geoms"][idx], data["preview"][idx]
            members, refs = [[int(i)] for i in idx], [None] * len(idx)
        result = {"rev": rev, "geoms": geoms, "preview": preview, "members": members, "refs": refs}
        result["lead"] = lead
        data["result"] = result
        return result


def value(data: dict, result: dict, f: int, key: str) -> str:
    """Property `key` of feature `f`: the most common value among its ways.
    In a union made by hand, the feature picked first wins when it has a value.
    """
    if key == "ref" and result["refs"][f]:
        return result["refs"][f]
    values = column(data, key)[result["members"][f]]
    if key == "osm_id":
        return ";".join(dict.fromkeys(values))
    if len(values) == 1:
        return values[0]
    lead = result["lead"].get(f)
    counts = Counter(v for v in column(data, key)[lead] if v) if lead else None
    counts = counts or Counter(v for v in values if v)
    return counts.most_common(1)[0][0] if counts else ""


def feature_info(data: dict, rev: str, i: int, keys: list[str]) -> dict | None:
    """Properties of the i-th feature of the map, and what to exclude to delete it. None when out of date."""
    result = data.get("result")
    if not result or result["rev"] != rev or not 0 <= i < len(data.get("order", ())):
        return None
    f = int(data["order"][i])
    ref = result["refs"][f]
    ids = [f"ref:{ref}"] if ref else column(data, "osm_id")[result["members"][f]].tolist()
    return {"ids": ids, "props": {k: v for k in keys if (v := value(data, result, f, k))}}


def fields(data: dict) -> dict:
    out = []
    inside = _inside(data)
    for key, (idx, values) in data["cols"].items():
        counts: dict[str, int] = {}
        kept = inside[np.frombuffer(idx, dtype=idx.typecode)]
        for v in np.array(values, dtype=object)[kept]:
            counts[v] = counts.get(v, 0) + 1
        top = sorted(counts.items(), key=lambda x: -x[1])[:TOP_VALUES]
        out.append(
            {
                "key": key,
                "count": int(kept.sum()),
                "column": False,
                "values": [] if key == "osm_id" else [[v, c] for v, c in top],
            }
        )
    out.sort(key=lambda f: (-f["count"], f["key"]))
    return {"fields": out[:MAX_KEYS], "sampled": int(inside.sum()), "partial": False}


def encode(data: dict, result: dict, kind: str, palette: tuple) -> bytes:
    """Binary map data: u32 header length, JSON header (padded to 4 bytes), f32 x/y per vertex (mercator, relative
    to header.origin), u32 vertex count per line part, u32 feature number per line part.
    Features are ordered by colour, so the browser draws each colour in one call.
    """
    group_key = KINDS[kind][0] if kind != "water" else "water"
    seen: dict[str, int] = {}
    group = np.array(
        [
            seen.setdefault(value(data, result, f, group_key), len(seen))
            for f in range(len(result["members"]))
        ],
        dtype=np.int64,
    )
    order = np.argsort(group, kind="stable")
    group = group[order]
    data["order"] = order
    preview = result["preview"]

    parts, feature = shapely.get_parts(preview[order], return_index=True)
    lonlat, owner = shapely.get_coordinates(parts, return_index=True)
    sizes = np.bincount(owner, minlength=len(parts))
    sin = np.sin(np.radians(np.clip(lonlat[:, 1], -85.0511, 85.0511)))
    x = (lonlat[:, 0] + 180) / 360
    y = 0.5 - np.log((1 + sin) / (1 - sin)) / (4 * math.pi)
    bounds, origin = None, [0.5, 0.5]
    if len(x):
        bounds = [*lonlat.min(axis=0).tolist(), *lonlat.max(axis=0).tolist()]
        origin = [float(x.min() + x.max()) / 2, float(y.min() + y.max()) / 2]
    xy = np.column_stack((x - origin[0], y - origin[1])).astype("<f4")

    per_group = np.bincount(group[feature], minlength=len(seen))
    header = json.dumps(
        {
            "rev": result["rev"],
            "count": len(order),
            "origin": origin,
            "bounds": bounds,
            "vertices": len(xy),
            "parts": len(parts),
            "groups": [[palette[g % len(palette)], int(c)] for g, c in enumerate(per_group)],
        },
        separators=(",", ":"),
    ).encode()
    header += b" " * (-len(header) % 4)
    return b"".join(
        (
            len(header).to_bytes(4, "little"),
            header,
            xy.tobytes(),
            sizes.astype("<u4").tobytes(),
            feature.astype("<u4").tobytes(),
        )
    )
