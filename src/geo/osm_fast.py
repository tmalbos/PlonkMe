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
from pathlib import Path

import numpy as np
import shapely

from src.geo import osmium_tool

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
    lines = shapely.boundary(geoms) if areas else geoms
    return {
        "geoms": geoms,
        "preview": shapely.simplify(lines, PREVIEW_TOL, preserve_topology=False),
        "cols": cols,
    }


def load(ds: dict, kind: str, cache_dir: Path) -> dict:
    with _LOCK:
        cache = ds.setdefault("fast", {})
        if kind not in cache:
            cache[kind] = _read(_small_file(ds["path"], kind, cache_dir), kind)
        return cache[kind]


def column(data: dict, key: str) -> np.ndarray:
    """The value of `key` for every feature ("" when missing)."""
    out = np.full(len(data["geoms"]), "", dtype=object)
    col = data["cols"].get(key)
    if col is not None:
        out[np.frombuffer(col[0], dtype=col[0].typecode)] = col[1]
    return out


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


def select(data: dict, filters: list, rules: list) -> np.ndarray:
    """Indices of the features that pass every ticked-values filter and every rule."""
    n = len(data["geoms"])
    keep = np.ones(n, dtype=bool)
    for f in filters:
        if f.values:
            wanted = set(f.values)
            keep &= np.fromiter((v in wanted for v in column(data, f.key)), bool, n)
    for r in rules:
        keep &= np.fromiter(_test(column(data, r.key).tolist(), r.op, r.value), bool, n)
    return np.flatnonzero(keep)


def fields(data: dict) -> dict:
    out = []
    for key, (idx, values) in data["cols"].items():
        counts: dict[str, int] = {}
        for v in values:
            counts[v] = counts.get(v, 0) + 1
        top = sorted(counts.items(), key=lambda x: -x[1])[:TOP_VALUES]
        out.append(
            {
                "key": key,
                "count": len(idx),
                "column": False,
                "values": [] if key == "osm_id" else [[v, c] for v, c in top],
            }
        )
    out.sort(key=lambda f: (-f["count"], f["key"]))
    return {"fields": out[:MAX_KEYS], "sampled": len(data["geoms"]), "partial": False}


def encode(data: dict, idx: np.ndarray, kind: str, palette: tuple) -> bytes:
    """Binary map data: u32 header length, JSON header (padded to 4 bytes), f32 x/y per vertex (mercator, relative
    to header.origin), u32 vertex count per line part, u32 feature number per line part.
    Features are ordered by colour, so the browser draws each colour in one call.
    """
    group_key = KINDS[kind][0] if kind != "water" else "water"
    seen: dict[str, int] = {}
    group = np.array(
        [seen.setdefault(v, len(seen)) for v in column(data, group_key)[idx]], dtype=np.int64
    )
    order = np.argsort(group, kind="stable")
    idx, group = idx[order], group[order]

    parts, feature = shapely.get_parts(data["preview"][idx], return_index=True)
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
    names, refs, kinds = (column(data, k)[idx] for k in ("name", "ref", group_key))
    header = json.dumps(
        {
            "count": len(idx),
            "origin": origin,
            "bounds": bounds,
            "vertices": len(xy),
            "parts": len(parts),
            "groups": [[palette[g % len(palette)], int(c)] for g, c in enumerate(per_group)],
            "labels": [
                " · ".join(t for t in (a, b) if t) or c or kind
                for a, b, c in zip(names, refs, kinds, strict=True)
            ],
        },
        ensure_ascii=False,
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
