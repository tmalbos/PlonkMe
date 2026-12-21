"""frame.py — Longitude frames.

A country that crosses the antimeridian is stored with continuous longitudes: the part past the line keeps counting
up (Russia reaches ~190, Fiji ~182). Everything that comes from outside (a pin, a guess, a map window, an uploaded
file) is in -180..180, so before it is compared with such a country it is moved by whole turns (360 degrees) into the
country's frame. Countries that stay within -180..180 are never touched.
"""

import numpy as np
import shapely

TURN = 360.0


def beyond(bounds) -> bool:
    """(west, south, east, north) reaches past +-180: the country is stored in a continuous frame."""
    return bounds[0] < -180.0 or bounds[2] > 180.0


def lng_in(lng, bounds):
    """`lng` (a number or an array) moved by whole turns to sit within 180 degrees of the middle of `bounds`."""
    if bounds is None or not beyond(bounds):
        return lng
    x = np.asarray(lng, dtype=float)
    out = x + TURN * np.round(((bounds[0] + bounds[2]) / 2 - x) / TURN)
    return float(out) if out.ndim == 0 else out


def _part_in(geom, bounds):
    if geom is None or geom.is_empty:
        return geom
    if hasattr(geom, "geoms"):
        return type(geom)([_part_in(g, bounds) for g in geom.geoms])
    west, _, east, _ = geom.bounds
    mid = (west + east) / 2
    dx = lng_in(mid, bounds) - mid
    return shapely.transform(geom, lambda c: c + np.array([dx, 0.0])) if dx else geom


def geoms_in(geoms, bounds) -> np.ndarray:
    """Each part of each geometry moved by whole turns so that the middle of its box is within 180 degrees of the
    middle of `bounds` (a file cut at the antimeridian has its two sides moved next to each other).
    """
    arr = np.array(geoms, dtype=object)
    if bounds is None or not beyond(bounds):
        return arr
    for i, g in enumerate(arr):
        arr[i] = _part_in(g, bounds)
    return arr
