"""pinpoint.py — Area of a geometry in km² (geodesic)."""

import shapely
from pyproj import Geod

_GEOD = Geod(ellps="WGS84")


def _polys(g) -> list:
    if g is None or g.is_empty:
        return []
    return [p for p in shapely.get_parts(g) if p.geom_type == "Polygon" and not p.is_empty]


def area_km2(geom) -> float:
    total = 0.0
    for p in _polys(geom):
        total += abs(_GEOD.geometry_area_perimeter(shapely.Polygon(p.exterior))[0])
        total -= sum(abs(_GEOD.geometry_area_perimeter(shapely.Polygon(r))[0]) for r in p.interiors)
    return total / 1e6
