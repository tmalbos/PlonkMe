"""base_svg.py — Builds the base country SVG the Anki regional cards paint their regions on.

Same output as src/maps/country_to_svg.py (Background, Land, Provinces, Country layers plus the
data-lon0 / data-cos-lat0 / data-scale / data-off-x / data-off-y projection on the root <svg>), but made
from what the app already has:
  1. the GeoParquet layers (LocalGeo: admin/{CC}.parquet, countries.parquet, borders/{CC}.parquet), or
  2. maps/<CountryName>/ADM1.topojson when the country has no parquet.
ensure_base_svg() returns data/maps/{CC}.svg, building and saving it the first time it is needed.
"""

import json
import math
import re
import threading
import unicodedata
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.validation import make_valid

from src.shared.far_islands import BASE_MAP_REACH_FACTOR, drop_far_islands

HEIGHT = 800
PADDING = 2
PRECISION = 5
BORDER_COLOR = "#000000"
NATIONAL_STROKE_WIDTH = 1
PROVINCE_STROKE_WIDTH = 1
PROVINCE_DASHARRAY = "2,3"
DEFAULT_COLORS = ("#7FD5E9", "#C6F1DA")  # water, land: countries not listed below
TOPO_DIR = Path(__file__).parents[5] / "maps"  # maps/<Name>/ADM1.topojson
NSS = ' style="vector-effect: non-scaling-stroke;"'
_LOCK = threading.Lock()

# ISO code -> (name used for maps/<Name>/ and the Country border id, water color, land color)
COUNTRIES = {
    "AL": ("Albania", "#87D8EB", "#CFF6DF"), "AD": ("Andorra", "#90D9ED", "#D3F8E1"),
    "AG": ("AntiguaBarbuda", "#90D9ED", "#D3F7E1"), "AR": ("Argentina", "#75D3E7", "#BAEBD6"),
    "AU": ("Australia", "#76D3E7", "#FBF8F2"), "AT": ("Austria", "#87D7EB", "#B4EFCD"),
    "BD": ("Bangladesh", "#84D7EB", "#CCF4DF"), "BE": ("Belgium", "#88D8EB", "#CFF6E1"),
    "BT": ("Bhutan", "#8DD8ED", "#CDF6DF"), "BO": ("Bolivia", "#7ED5E9", "#B2EBCF"),
    "BW": ("Botswana", "#81D5E9", "#F4EFE3"), "BR": ("Brazil", "#77D3E7", "#BAEBD6"),
    "BG": ("Bulgaria", "#87D7EB", "#C1F2D6"), "KH": ("Cambodia", "#87D8EB", "#BFF2D6"),
    "CA": ("Canada", "#6DD1E5", "#A6E5CA"), "CL": ("Chile", "#74D3E7", "#BAEBD6"),
    "CO": ("Colombia", "#7CD5E9", "#B0EACF"), "CR": ("CostaRica", "#88D8EB", "#C3F3D8"),
    "HR": ("Croatia", "#85D7EB", "#CDF5DF"), "CY": ("Cyprus", "#90D9ED", "#F4EFE3"),
    "CZ": ("Czechia", "#87D7EB", "#CFF6DF"), "DK": ("Denmark", "#84D7EB", "#CDF5DF"),
    "DO": ("DominicanRepublic", "#89D8EB", "#D0F6E1"), "EC": ("Ecuador", "#83D6EB", "#A9EBC6"),
    "EE": ("Estonia", "#87D7EB", "#B0EFCA"), "SZ": ("Eswatini", "#8DD8ED", "#D1F7E1"),
    "FO": ("FaroeIslands", "#8BD8ED", "#DDDDD4"), "FI": ("Finland", "#7AD4E9", "#ACE8CD"),
    "FR": ("France", "#7ED5E9", "#C4F0DA"), "GE": ("Georgia", "#77D3E7", "#BAEBD6"),
    "DE": ("Germany", "#7FD5E9", "#C6F1DA"), "GH": ("Ghana", "#83D6EB", "#CAF4DD"),
    "GR": ("Greece", "#82D6EB", "#C9F3DD"), "GT": ("Guatemala", "#86D7EB", "#BFF2D4"),
    "HK": ("HongKong", "#90D9ED", "#D3F7E1"), "HU": ("Hungary", "#86D7EB", "#CFF6DF"),
    "IS": ("Iceland", "#82D6EB", "#C9F3DD"), "IN": ("India", "#79D4E9", "#BEEDD8"),
    "ID": ("Indonesia", "#7AD4E9", "#96E3BE"), "IE": ("Ireland", "#84D7EB", "#BBEFD1"),
    "IL": ("Israel", "#86D7EB", "#F7F3EB"), "IT": ("Italy", "#7ED5E9", "#C3EFDA"),
    "JP": ("Japan", "#7AD4E9", "#98E3C1"), "JO": ("Jordan", "#86D7EB", "#F7F3EB"),
    "KZ": ("Kazakhstan", "#7AD4E9", "#F4EFE3"), "KE": ("Kenya", "#77D3E7", "#F4EFE3"),
    "KG": ("Kyrgyzstan", "#84D7EB", "#CDF5DF"), "LV": ("Latvia", "#86D7EB", "#B0EFCA"),
    "LT": ("Lithuania", "#86D7EB", "#CEF5DF"), "LU": ("Luxembourg", "#91D1E3", "#CAEDD8"),
    "MK": ("Macedonia", "#8BD8ED", "#D0F7E1"), "MY": ("Malaysia", "#81D5E9", "#A3E9C6"),
    "MX": ("Mexico", "#77D3E7", "#BAEBD6"), "ME": ("Montenegro", "#8BD8ED", "#D0F7E1"),
    "NA": ("Namibia", "#7FD5E9", "#F4EFE3"), "NL": ("Netherlands", "#77D3E7", "#BAEBD6"),
    "NZ": ("NewZealand", "#7CD5E9", "#B0EACF"), "NG": ("Nigeria", "#80D5E9", "#F4EFE3"),
    "NO": ("Norway", "#78D4E9", "#A9E7CA"), "OM": ("Oman", "#81D5E9", "#FAF7F2"),
    "PA": ("Panama", "#88D8EB", "#B9F1CF"), "PE": ("Peru", "#7CD5E9", "#9BE5C1"),
    "PH": ("Philippines", "#7ED5E9", "#B2ECCF"), "PL": ("Poland", "#81D5E9", "#C8F2DD"),
    "PT": ("Portugal", "#83D6EB", "#CAF4DD"), "PR": ("PuertoRico", "#90D9ED", "#D3F8E1"),
    "QA": ("Qatar", "#8CD8ED", "#F4EFE5"), "RO": ("Romania", "#83D6EB", "#CCF4DD"),
    "RU": ("Russia", "#6ED1E5", "#A6E5CA"), "SN": ("Senegal", "#86D7EB", "#F4EFE3"),
    "RS": ("Serbia", "#85D7EB", "#CEF5DF"), "SG": ("Singapore", "#90D9ED", "#F7F7F6"),
    "SI": ("Slovenia", "#8BD8ED", "#C4F4D6"), "ZA": ("SouthAfrica", "#7ED5E9", "#F4EFE3"),
    "KR": ("SouthKorea", "#84D6EB", "#BAEECF"), "ES": ("Spain", "#7FD5E9", "#C6F1DA"),
    "LK": ("SriLanka", "#87D7EB", "#C1F2D6"), "SE": ("Sweden", "#78D4E9", "#A9E6CA"),
    "CH": ("Switzerland", "#89D8EB", "#C6F3DA"), "TW": ("Taiwan", "#88D8EB", "#B8F0CF"),
    "TH": ("Thailand", "#7DD5E9", "#C3EFDA"), "TN": ("Tunisia", "#82D6EB", "#FAF6F0"),
    "TR": ("Turkey", "#81D5E9", "#F4EFE3"), "UG": ("Uganda", "#85D7EB", "#CEF5DF"),
    "UA": ("Ukraine", "#7FD5E9", "#C6F0DA"), "AE": ("UnitedArabEmirates", "#87D8EB", "#F6F2E9"),
    "GB": ("UnitedKingdom", "#7CD5E9", "#C2EFDA"), "US": ("UnitedStates", "#78D4E9", "#BCECD8"),
    "UY": ("Uruguay", "#84D7EB", "#CDF4DF"), "VN": ("Vietnam", "#7ED5E9", "#B2EBCF"),
}  # fmt: skip


class BaseMapError(Exception):
    """The base map can't be made (no parquet and no TopoJSON for the country)."""


def _slug(name) -> str:
    val = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_.-]", "", re.sub(r"\s+", "_", val))


def _flat(g):
    if g is None or g.is_empty:
        return
    if g.geom_type.startswith("Multi") or g.geom_type == "GeometryCollection":
        for p in g.geoms:
            yield from _flat(p)
    else:
        yield g


# ── inputs: each returns (land [(id, polygon geometry)], outline, borders lines or None) ──


def _from_parquet(cc: str, local):
    layer = local._admin_layer(cc)  # noqa: SLF001
    if layer is None or not len(layer):
        return None
    cols = sorted(
        (c for c in layer.columns if re.fullmatch(r"admin\d+", c)), key=lambda c: int(c[5:])
    )
    land = []
    for i, row in enumerate(layer[[*cols, "geometry"]].itertuples(index=False)):
        *names, geom = row
        chain = [_slug(n) for n in names if isinstance(n, str) and n]
        if geom is not None and not geom.is_empty:
            land.append((".".join(chain) or str(i), geom))
    outline = local.outline(cc)
    if outline is None or outline.is_empty:
        outline = shapely.union_all([g for _, g in land])
    outline = drop_far_islands(outline, BASE_MAP_REACH_FACTOR)
    shapely.prepare(outline)
    near = []  # the land without the parts that lie on the dropped islands
    for fid, geom in land:
        parts = [p for p in shapely.get_parts(geom) if outline.intersects(p.representative_point())]
        if parts:
            near.append((fid, shapely.union_all(parts)))
    return near or land, outline, local.borders(cc)


def _decode_arcs(topo):
    transform = topo.get("transform")
    out = []
    for raw in topo["arcs"]:
        pts, x, y = [], 0, 0
        for dx, dy, *_ in raw:
            x, y = (x + dx, y + dy) if transform else (dx, dy)
            pts.append([x, y])
        if transform:
            (sx, sy), (tx, ty) = transform["scale"], transform["translate"]
            pts = [[px * sx + tx, py * sy + ty] for px, py in pts]
        out.append(pts)
    return out


def _ring(indices, arcs):
    ring = []
    for idx in indices:
        arc = list(reversed(arcs[~idx])) if idx < 0 else arcs[idx]
        ring.extend(arc[1:] if ring and ring[-1] == arc[0] else arc)
    return ring


def _from_topojson(cc: str, name: str):
    path = TOPO_DIR / name / "ADM1.topojson"
    if not path.is_file():
        return None
    topo = json.loads(path.read_text(encoding="utf-8"))
    if topo.get("type") != "Topology" or "arcs" not in topo or "objects" not in topo:
        msg = f"{path} is not a valid TopoJSON."
        raise BaseMapError(msg)
    arcs = _decode_arcs(topo)
    land, owners = [], {}
    for obj in topo["objects"].values():
        for g in obj.get("geometries", []) if obj.get("type") == "GeometryCollection" else [obj]:
            if g.get("type") not in {"Polygon", "MultiPolygon"}:
                continue
            polys = [g["arcs"]] if g["type"] == "Polygon" else g["arcs"]
            shapes = [Polygon(_ring(p[0], arcs), [_ring(r, arcs) for r in p[1:]]) for p in polys]
            geom = make_valid(shapely.union_all([make_valid(s) for s in shapes]))
            props = g.get("properties") or {}
            label = next(
                (
                    str(props[k]).strip()
                    for k in ("shapeName", "NAME_1", "NAME", "name")
                    if props.get(k)
                ),
                "",
            )
            land.append((_slug(label) or str(len(land)), geom))
            for p in polys:
                for r in p:
                    for idx in r:
                        owners.setdefault(idx if idx >= 0 else ~idx, set()).add(len(land) - 1)
    if not land:
        msg = f"No polygons found in {path}."
        raise BaseMapError(msg)
    shared = [LineString(arcs[i]) for i, o in owners.items() if len(o) == 2 and len(arcs[i]) > 1]
    return (
        land,
        shapely.union_all([g for _, g in land]),
        MultiLineString(shared) if shared else None,
    )


# ── drawing ──


def _pts(coords, t) -> str:
    lon0, cos_lat0, scale, off_x, off_y = t
    return " ".join(
        f"{(x - lon0) * cos_lat0 * scale + off_x:.{PRECISION}f},{-y * scale + off_y:.{PRECISION}f}"
        for x, y in shapely.get_coordinates(coords)
    )


def _poly_d(geom, t) -> str:
    out = []
    for p in _flat(geom):
        if p.geom_type == "Polygon":
            out.extend(f"M{_pts(r, t)}Z" for r in (p.exterior, *p.interiors))
    return " ".join(out)


def _line_d(geom, t) -> str:
    return " ".join(
        "M" + _pts(p, t).replace(" ", " L")
        for p in _flat(geom)
        if p.geom_type in {"LineString", "LinearRing"}
    )


def build_base_svg(cc: str, local) -> str:
    cc = cc.upper()
    name, water, land_color = COUNTRIES.get(cc, (cc, *DEFAULT_COLORS))
    found = _from_parquet(cc, local) if local is not None else None
    found = found or _from_topojson(cc, name)
    if found is None:
        msg = f"No map data for {cc}: it has no admin parquet and no maps/{name}/ADM1.topojson."
        raise BaseMapError(msg)
    land, outline, borders = found

    x0, y0, x1, y1 = (
        float(v) for v in shapely.total_bounds(np.array([g for _, g in land], dtype=object))
    )
    lon0, lat0 = (x0 + x1) / 2, (y0 + y1) / 2
    cos_lat0 = math.cos(math.radians(lat0))
    raw_w, raw_h = (x1 - x0) * cos_lat0, y1 - y0
    scale = (HEIGHT - 2 * PADDING) / raw_h if raw_h else 1
    off_x = PADDING - (x0 - lon0) * cos_lat0 * scale
    off_y = PADDING - (-y1) * scale
    width = raw_w * scale + 2 * PADDING
    t = (lon0, cos_lat0, scale, off_x, off_y)

    land_paths = "".join(
        f'<path id="{fid}"{NSS} d="{_poly_d(g, t)}"/>'
        for fid, g in sorted(land, key=lambda x: x[0].lower())
    )
    layers = [
        f'<g id="Land" style="stroke: {land_color};stroke-width: 1;fill: {land_color};">{land_paths}</g>'
    ]
    border_d = _line_d(borders, t) if borders is not None else ""
    if border_d:
        layers.append(
            f'<g id="Provinces" style="opacity: 0.25;stroke: {BORDER_COLOR};stroke-width: {PROVINCE_STROKE_WIDTH};'
            f'stroke-dasharray: {PROVINCE_DASHARRAY};fill: none;pointer-events: none;">'
            f'<path id="{name}.Provinces"{NSS} d="{border_d}"/></g>'
        )
    layers.append(
        f'<g id="Country" style="opacity: 0.75;stroke: {BORDER_COLOR};stroke-width: {NATIONAL_STROKE_WIDTH};'
        f'fill: none;pointer-events: none;"><path id="{name}.Border"{NSS} d="{_poly_d(outline, t)}"/></g>'
    )
    w, h = round(width, PRECISION), round(HEIGHT, PRECISION)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'data-lon0="{lon0!r}" data-cos-lat0="{cos_lat0!r}" data-scale="{scale!r}" '
        f'data-off-x="{off_x!r}" data-off-y="{off_y!r}">'
        f'<rect id="Background" width="{w}" height="{h}" fill="{water}"/>'
        + "".join(layers)
        + "</svg>"
    )


def ensure_base_svg(cc: str, local, out_dir: Path) -> str:
    """The base SVG text of a country: data/maps/{CC}.svg, built and saved there if it doesn't exist yet."""
    cc = cc.upper()
    path = out_dir / f"{cc}.svg"
    with _LOCK:
        if not path.is_file():
            svg = build_base_svg(cc, local)
            out_dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(svg, encoding="utf-8")
            tmp.replace(path)
    return path.read_text(encoding="utf-8")
