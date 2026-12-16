"""svg_map.py — Hide a clue's regions in a pre-made country SVG (made by src/maps/country_to_svg.py).

The base SVG carries its lon/lat -> pixel transform on the root <svg> (data-lon0, data-cos-lat0, data-scale,
data-off-x, data-off-y), so a region can be projected without rebuilding the map.
"""

import re

import numpy as np
import shapely
from unidecode import unidecode

from src.explore.country_clues.regional_map_overlay import NEAR_UNITS

PRECISION = 5
_ATTRS = ("lon0", "cos-lat0", "scale", "off-x", "off-y")
MIN_STAIN_PX2 = 1.0  # smaller crumbs left by the clip are not worth a name of their own
LAND_RE = re.compile(r'<g id="Land"[^>]*>(.*?)</g>', re.DOTALL)
PATH_RE = re.compile(r"<path\b[^>]*/>")
ID_RE = re.compile(r'\sid="([^"]*)"')
D_RE = re.compile(r'\sd="([^"]*)"')
NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:e-?\d+)?")


def read_transform(svg: str) -> tuple[float, ...]:
    root = re.search(r"<svg\b[^>]*>", svg)
    found = [re.search(rf'data-{a}="([^"]+)"', root.group(0)) if root else None for a in _ATTRS]
    if not all(found):
        msg = "The base map has no projection data. Regenerate it with country_to_svg."
        raise ValueError(msg)
    return tuple(float(m.group(1)) for m in found)


def _to_pixels(geom, t: tuple[float, ...]):
    lon0, cos_lat0, scale, off_x, off_y = t

    def project(c: np.ndarray) -> np.ndarray:
        return np.column_stack(
            [(c[:, 0] - lon0) * cos_lat0 * scale + off_x, -c[:, 1] * scale + off_y]
        )

    return shapely.make_valid(shapely.transform(geom, project))


def _parse_d(d: str):
    """The area a path of the base map covers (holes included)."""
    rings = []
    for sub in d.split("M"):
        n = [float(v) for v in NUMBER_RE.findall(sub)]
        pts = list(zip(n[::2], n[1::2], strict=False))
        if len(pts) >= 3:
            rings.append(shapely.LineString([*pts, pts[0]]))
    if not rings:
        return shapely.Polygon()
    return shapely.make_valid(shapely.build_area(shapely.MultiLineString(rings)))


def _polygons(geom) -> list:
    parts = shapely.get_parts(shapely.get_parts(geom))
    return [p for p in parts if p.geom_type == "Polygon" and not p.is_empty]


def _path_d(geom) -> str:
    return " ".join(
        "M" + " ".join(f"{x:.{PRECISION}f},{y:.{PRECISION}f}" for x, y in ring.coords) + "Z"
        for p in _polygons(geom)
        for ring in (p.exterior, *p.interiors)
    )


def _unique(name: str, taken) -> str:
    base = re.sub(r"[^A-Za-z0-9_.-]", "", re.sub(r"\s+", "_", unidecode(name))) or "area"
    out, n = base, 1
    while out in taken:
        n += 1
        out = f"{base}_{n}"
    return out


def _clusters(polys: list, near: float) -> list:
    """The polygons grouped in clusters, biggest first.

    A polygon whose bounding box is within `near` of another one's is in its cluster, and chains join:
    A near B and B near C make one cluster of A, B and C (the same rule the clue map uses for its pins).
    """
    boxes = np.array([p.bounds for p in polys])
    parent = list(range(len(polys)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(polys)):
        dx = np.maximum(np.maximum(boxes[:, 0] - boxes[i, 2], boxes[i, 0] - boxes[:, 2]), 0)
        dy = np.maximum(np.maximum(boxes[:, 1] - boxes[i, 3], boxes[i, 1] - boxes[:, 3]), 0)
        for j in np.flatnonzero(np.hypot(dx, dy) <= near):
            parent[find(int(j))] = find(i)
    groups: dict[int, list] = {}
    for i, p in enumerate(polys):
        groups.setdefault(find(i), []).append(p)
    out = [shapely.MultiPolygon(g) for g in groups.values()]
    return sorted(out, key=lambda g: g.area, reverse=True)


def hide_regions(
    svg: str,
    regions: dict[str, object],
    stains: list | None = None,
    clusters: bool = False,
) -> tuple[str, list[str], dict]:
    """(svg, ids, info): the areas become invisible, clickable parts of the land.

    `regions` (name -> lon/lat geometry) are named areas: one id each, the name. `stains` (lon/lat geometries
    without a name) give stain_1, stain_2...: one id per stain, or one per cluster of its polygons when
    `clusters` is set (see _clusters). `info` holds, per stain, how many polygons and clusters it has, and the id of each named area.

    Each area is cut out of the land polygons it touches and put back as a path of its own inside the Land
    layer, so it is painted exactly like the land around it.
    """
    t = read_transform(svg)
    land = LAND_RE.search(svg)
    if land is None:
        msg = "The base map has no Land layer."
        raise ValueError(msg)
    states = [(tag, _parse_d(D_RE.search(tag).group(1))) for tag in PATH_RE.findall(land.group(1))]
    whole = shapely.union_all([g for _, g in states])

    def clip(geom) -> list:
        found = _polygons(shapely.intersection(_to_pixels(geom, t), whole))  # never into the water
        return [p for p in found if p.area >= MIN_STAIN_PX2] or found

    secret: dict[str, object] = {}
    named_ids: dict[str, str] = {}
    for name, geom in regions.items():
        found = clip(geom)
        if found:
            named_ids[name] = _unique(name, secret)
            secret[named_ids[name]] = shapely.MultiPolygon(found)
    info: dict[str, list[int] | dict[str, str]] = {
        "polygons": [],
        "clusters": [],
        "named": named_ids,
    }
    near = (
        NEAR_UNITS / 1000 * (whole.bounds[2] - whole.bounds[0])
    )  # the map is 1000 units wide there
    for geom in stains or []:
        found = clip(geom)
        if not found:
            continue
        groups = _clusters(found, near)
        info["polygons"].append(len(found))
        info["clusters"].append(len(groups))
        for g in groups if clusters else [shapely.MultiPolygon(found)]:
            secret[_unique(f"stain_{len(secret) + 1}", secret)] = g
    if not secret:
        msg = "The clue's area doesn't overlap the country map."
        raise ValueError(msg)

    cut = shapely.union_all(list(secret.values()))
    paths = []
    for tag, geom in states:
        found_id = ID_RE.search(tag)
        if geom.intersects(cut):
            rest = _path_d(shapely.difference(geom, cut))
            if not rest:
                continue
            tag = D_RE.sub(f' fill-rule="evenodd" d="{rest}"', tag)
        if found_id and found_id.group(1) in secret:  # the answer keeps the id
            tag = tag.replace(f'id="{found_id.group(1)}"', f'id="{found_id.group(1)}_rest"')
        paths.append(tag)
    paths.extend(
        f'<path id="{fid}" style="vector-effect: non-scaling-stroke;" fill-rule="evenodd" d="{_path_d(g)}"/>'
        for fid, g in secret.items()
    )
    return svg[: land.start(1)] + "".join(paths) + svg[land.end(1) :], list(secret), info
