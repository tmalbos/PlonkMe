"""base_map.py — Builds the base country SVG from the GeoParquet layers (LocalGeo).

Used by the Anki regional cards: ensure_base_svg() returns data/maps/{CC}.svg and, when it doesn't exist
yet, draws it with the same render functions country_to_svg uses (Land, Provinces and Country layers plus the
lon0 / cos-lat0 / scale / off-x / off-y projection on the root <svg>) and saves it for the next time.
Projection, compute_projection and assemble_svg live here and are shared with src/maps/country_to_svg.py.
"""

import math
import threading
from dataclasses import dataclass
from pathlib import Path

import shapely

from src.explore.country_clues.anki.svg_creator.constants import (
    COUNTRIES_COLORS,
    COUNTRY_CODES,
    HEIGHT,
    PADDING,
    PRECISION,
)
from src.explore.country_clues.anki.svg_creator.geometry import (
    clean_to_geojson_dict,
    flatten_coords,
    get_national_frame,
)
from src.explore.country_clues.anki.svg_creator.svg_render import (
    project_point,
    render_fine_group,
    render_glaciers_group,
    render_lakes_group,
    render_national_lines,
    render_province_edges,
)
from src.explore.country_clues.regional_stain_areas import _outline
from src.shared.far_islands import BASE_MAP_REACH_FACTOR, drop_far_islands

_LOCK = threading.Lock()
COAST_STRIP_DEG = (
    1e-5  # ~1 m: how far the stored coast reaches over the lines drawn from the same outline
)
BASE_RESOLUTION = "medium"  # base SVGs are always drawn from this resolution, whatever the app uses


class BaseMapError(Exception):
    """The base map can't be built (unknown country or no admin parquet for it)."""


@dataclass
class Projection:
    """Lon/lat -> SVG pixel transform plus the resulting canvas width."""

    lon0: float
    lat0: float
    cos_lat0: float
    scale: float
    off_x: float
    off_y: float
    width: float

    @property
    def args(self):
        return (self.lon0, self.cos_lat0, self.scale, self.off_x, self.off_y)


def compute_projection(fine_feats) -> Projection:
    frame = get_national_frame(fine_feats)
    lon0, lat0 = (frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2
    cos_lat0 = math.cos(math.radians(lat0))

    xs, ys = zip(
        *[
            project_point(pt[0], pt[1], lon0, cos_lat0)
            for feat in fine_feats
            for pt in flatten_coords(feat["geometry"])
        ],
        strict=False,
    )
    raw_w, raw_h = max(xs) - min(xs), max(ys) - min(ys)
    scale = (HEIGHT - 2 * PADDING) / raw_h if raw_h else 1
    return Projection(
        lon0=lon0,
        lat0=lat0,
        cos_lat0=cos_lat0,
        scale=scale,
        off_x=PADDING - min(xs) * scale,
        off_y=PADDING - min(ys) * scale,
        width=raw_w * scale + 2 * PADDING,
    )


def assemble_svg(layers, width, country: str, proj) -> str:
    w, h = round(width, PRECISION), round(HEIGHT, PRECISION)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'data-lon0="{proj.lon0!r}" data-cos-lat0="{proj.cos_lat0!r}" data-scale="{proj.scale!r}" '
        f'data-off-x="{proj.off_x!r}" data-off-y="{proj.off_y!r}">'
        f'<rect id="Background" width="{w}" height="{h}" fill="{COUNTRIES_COLORS[country]["water_color"]}"/>'
        + "".join(layers)
        + "</svg>"
    )


def _state_edges(names, geoms) -> list:
    """[(name_a, name_b, lines)]: the edge each pair of neighbouring first-level divisions shares."""
    bounds = [shapely.boundary(g) for g in geoms]
    left, right = shapely.STRtree(geoms).query(geoms, predicate="intersects")
    edges = []
    for i, j in zip(left, right, strict=True):
        if i >= j or not (names[i] and names[j]):
            continue
        shared = shapely.intersection(bounds[i], bounds[j])
        lines = [
            p
            for g in shapely.get_parts(shared)
            for p in shapely.get_parts(g)
            if p.geom_type == "LineString" and p.length > 0
        ]
        if lines:
            a, b = sorted((names[i], names[j]), key=str.lower)
            edges.append((a, b, shapely.line_merge(shapely.MultiLineString(lines))))
    return edges


def _water(local, name: str, outline, tol: float) -> list:
    """[(feature, geometry)] of a world layer (glaciers / lakes) clipped to the outline, as svg_render takes them."""
    layer = local.water(name) if local is not None else None
    if layer is None or layer.empty:
        return []
    idx = layer.sindex.query(outline, predicate="intersects")
    if not len(idx):
        return []
    clipped = shapely.simplify(shapely.intersection(layer.geometry.to_numpy()[idx], outline), tol)
    return [
        ({"properties": {}}, g) for g in clipped if g is not None and not g.is_empty and g.area > 0
    ]


def build_base_svg(cc: str, local) -> str:
    """The base SVG of a country, drawn from its admin parquet, outline and first-level borders."""
    cc = cc.upper()
    name = COUNTRY_CODES.get(cc)
    if name is None:
        msg = (
            f"No base map for {cc}: the country is not in COUNTRY_CODES (svg_creator/constants.py)."
        )
        raise BaseMapError(msg)
    base = local.at_resolution(BASE_RESOLUTION) if local is not None else None
    layer = base._admin_layer(cc) if base is not None else None  # noqa: SLF001
    if layer is None or layer.empty:
        msg = f"No base map for {cc}: its admin parquet (data/geo/{BASE_RESOLUTION}/admin/{cc}.parquet) is missing."
        raise BaseMapError(msg)

    outline = _outline(base, cc)  # without the far-away small islands
    if outline is None or outline.is_empty:
        outline = drop_far_islands(
            shapely.union_all([g for g in layer.geometry if g is not None and not g.is_empty])
        )
    outline = drop_far_islands(outline, BASE_MAP_REACH_FACTOR)
    shapely.prepare(outline)

    states = layer["state"].fillna("").astype(str)  # state = admin1
    feats, chains, geoms = [], [], []
    for state, group in layer.groupby(states, sort=True):
        parts = [
            p
            for g in group.geometry
            if g is not None and not g.is_empty
            for p in shapely.get_parts(g)
            if outline.intersects(p.representative_point())
        ]
        if not parts:
            continue
        geom = shapely.union_all(parts)
        feats.append({"geometry": clean_to_geojson_dict(geom)})
        chains.append([state or None])
        geoms.append(geom)
    if not feats:
        msg = f"No base map for {cc}: its admin parquet has no geometries."
        raise BaseMapError(msg)

    kind = base.coastline_kind(
        cc
    )  # island: no land border to draw. landlocked: the whole border is land.
    coast = None if kind else base.coast(cc)
    national = shapely.boundary(outline)
    if coast is not None:
        national = shapely.difference(
            national, shapely.buffer(coast, COAST_STRIP_DEG, cap_style="flat")
        )

    proj = compute_projection(feats)
    _, y0, _, y1 = shapely.total_bounds(outline)
    tol = (y1 - y0) / HEIGHT  # about one pixel
    layers = [
        render_fine_group(name, feats, chains, "Land", *proj.args),
        render_glaciers_group(_water(local, "glaciers", outline, tol), "Glaciers", *proj.args),
        render_lakes_group(name, _water(local, "lakes", outline, tol), "Lakes", *proj.args),
    ]
    provinces = render_province_edges(
        _state_edges([c[0] for c in chains], geoms), "Provinces", *proj.args
    )
    if provinces:
        layers.append(provinces)
    if kind != "island" and not national.is_empty:
        layers.append(render_national_lines(national, name, *proj.args))
    return assemble_svg(layers, proj.width, name, proj)


def ensure_base_svg(cc: str, local, out_dir: Path) -> str:
    """The base SVG text of a country: out_dir/{CC}.svg, built and saved there first if it doesn't exist."""
    path = out_dir / f"{cc.upper()}.svg"
    with _LOCK:
        if not path.is_file():
            svg = build_base_svg(cc, local)
            out_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(svg, encoding="utf-8")
            tmp.replace(path)
    return path.read_text(encoding="utf-8")
