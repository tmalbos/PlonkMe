"""parser.py — Reads a mapmaking.app export into the dataset the mapmaking tools work on.

Locations (lat, lng, tags) come from `customCoordinates`; colors come from `extra.tags`. The
optional `inside` filter keeps only the locations inside one country (used by the clue editor).
Distances are approximated in degrees (1 deg ~ 111 km), fine for a first pass but loose near the poles.
"""

import colorsys
import json
import threading

import numpy as np
import shapely

from src.geo.frame import lng_in
from src.i18n.errors import LocalizedHTTPException

COUNTRY_SLACK_DEG = (
    0.001  # ~100 m: a location on the coast still counts as inside the (simplified) outline
)

_COMPUTE = threading.Lock()  # one polygon computation at a time (they are CPU-bound)
_WIDE: dict[
    str, tuple
] = {}  # country code -> (outline, outline widened by COUNTRY_SLACK_DEG) for "is this point inside"


# ── parsing ────────────────────────────────────────────────────────────────


class _NotMapmaking(LocalizedHTTPException):
    """The file is valid input for something else (e.g. a GeoJSON), just not a mapmaking.app export."""

    def __init__(self, key: str) -> None:
        super().__init__(422, key)


def _hex(rgb) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(v))) for v in rgb[:3]))


def _fallback_color(i: int) -> str:
    r, g, b = colorsys.hsv_to_rgb((i * 0.618034) % 1, 0.65, 0.95)
    return _hex((r * 255, g * 255, b * 255))


def _parse(raw: bytes, inside=None, frame=None) -> dict:
    """`inside(lats, lngs) -> bool array` (optional): locations it rejects are dropped, and so are the
    tags that end up with no location left. `frame(lngs) -> lngs` (optional) moves the longitudes into the
    frame of the country first.
    """
    try:
        data = json.loads(raw)
    except ValueError as e:
        msg = "invalid_json"
        raise _NotMapmaking(msg) from e
    coords = data.get("customCoordinates") if isinstance(data, dict) else None
    if not isinstance(coords, list):
        msg = "not_mapmaking_export"
        raise _NotMapmaking(msg)
    meta = ((data.get("extra") or {}).get("tags")) or {}

    items: list[tuple] = []
    for c in coords:
        if not isinstance(c, dict):
            continue
        lat, lng = c.get("lat"), c.get("lng")
        if not isinstance(lat, int | float) or not isinstance(lng, int | float):
            continue
        tags = [t for t in (c.get("extra") or {}).get("tags") or [] if isinstance(t, str)]
        if tags:
            items.append((lat, lng, tags))

    outside = 0
    if frame is not None and items:
        moved = frame(np.array([i[1] for i in items], dtype=float))
        items = [(lat, float(lng), tags) for (lat, _, tags), lng in zip(items, moved, strict=True)]
    if inside is not None and items:
        keep = np.asarray(
            inside(
                np.array([i[0] for i in items], dtype=float),
                np.array([i[1] for i in items], dtype=float),
            ),
            dtype=bool,
        )
        outside = int(len(items) - keep.sum())
        items = [it for it, k in zip(items, keep, strict=True) if k]
    if not items:
        raise LocalizedHTTPException(
            422,
            "no_tagged_locations_inside" if inside is not None else "no_tagged_locations",
        )

    index: dict[str, int] = {}
    points: list[list] = []
    for lat, lng, tags in items:
        ids = [index.setdefault(t, len(index)) for t in tags]
        points.append([round(lat, 5), round(lng, 5), ids])

    names = list(index)
    xy_lists: list[list] = [[] for _ in names]
    for lat, lng, ids in points:
        for i in ids:
            xy_lists[i].append((lng, lat))
    xy = {n: np.unique(np.array(xy_lists[i], dtype=float), axis=0) for i, n in enumerate(names)}

    tags = []
    for i, n in enumerate(names):
        col = (meta.get(n) or {}).get("color")
        tags.append(
            {
                "name": n,
                "count": len(xy_lists[i]),
                "color": _hex(col)
                if isinstance(col, list) and len(col) >= 3
                else _fallback_color(i),
            }
        )
    order = sorted(range(len(tags)), key=lambda i: -tags[i]["count"])
    remap = {old: new for new, old in enumerate(order)}
    tags = [tags[i] for i in order]
    points = [[la, ln, [remap[i] for i in ids]] for la, ln, ids in points]
    return {
        "name": str(data.get("name") or "Map"),
        "total": len(coords),
        "outside": outside,
        "tags": tags,
        "points": points,
        "xy": xy,
        "cache": {},
        "gen": 0,
    }


def _parse_in_country(raw: bytes, local, code: str) -> dict:
    def inside(lat, lng):  # only runs once the file is known to be a mapmaking export
        if local is None:
            raise LocalizedHTTPException(503, "geo_layers_settings")
        geom = _country_geom(local, code)
        if geom is None:
            raise LocalizedHTTPException(422, "no_local_outline", code=code)
        hit = _WIDE.get(code)
        if hit is not None and hit[0] is geom:
            wide = hit[1]
        else:
            wide = shapely.buffer(shapely.simplify(geom, 0.002), COUNTRY_SLACK_DEG)
            _WIDE[code] = (geom, wide)
        return shapely.contains_xy(wide, lng, lat)

    def frame(lng):
        if local is None:
            raise LocalizedHTTPException(503, "geo_layers_settings")
        geom = _country_geom(local, code)
        return lng if geom is None else lng_in(lng, geom.bounds)

    with _COMPUTE:  # _country_geom / _valid are only touched inside the lock
        return _parse(raw, inside, frame)


def _country_geom(local, code: str):
    """The country outline at the chosen resolution (ready-made by scripts/convert_geo.py), or None."""
    return local.outline(code)
