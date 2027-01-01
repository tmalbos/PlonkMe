"""local_geo.py — Offline geo lookups from GeoParquet layers (biome, urban/rural, admin).

Layout under data/geo/ (built with scripts/convert_geo.py):
    biomes.parquet                  BIOME_NAME, geometry
    urban.parquet                   geometry
    coastline.txt                   [island] / [landlocked] country codes: they need no coast file (optional)
  and, once per resolution ({res} = full / high / medium / low / minimal), under data/geo/{res}/:
    countries.parquet               code, name, geometry = the country OUTLINE (only countries with admin data)
    admin/{CC}.parquet              admin1..N (raw levels), country_km2, geometry (lazy-loaded)
    borders/{CC}.parquet            one row: the first-level borders as lines (geometry may be empty)
    coast/{CC}.parquet              one row: the coastline as lines, aligned with the outline (optional)
Everything is already simplified at that resolution: nothing here dissolves or simplifies at runtime.
"""

import re
import threading
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.affinity import translate
from shapely.geometry import Point, box

RESOLUTIONS = ("full", "high", "medium", "low", "minimal")
DEFAULT_RESOLUTION = "high"
COUNTRY_TOL_DEG = 0.001  # ~100 m: absorbs simplification gaps without stealing neighbours' points
ADMIN_TOL_DEG = 0.05  # ~5 km: coasts / gaps between admin polygons, already inside the country


class CountryAreaMissingError(Exception):
    """The national parquet has no positive `country_km2` for this country."""

    def __init__(self, code: str) -> None:
        super().__init__(
            f"No country area (country_km2) stored for {code}; run scripts/backfill_country_area.py"
        )


def _nearest_idx(gdf, point, max_distance: float | None = None) -> int | None:
    kwargs = {"return_all": False}
    if max_distance is not None:
        kwargs["max_distance"] = max_distance
    res = np.atleast_2d(gdf.sindex.nearest(point, **kwargs))
    if res.size == 0:
        return None
    return int(res[-1][0])


_TURNS = (0.0, 360.0, -360.0)  # a country that crosses the antimeridian has longitudes past +-180


def _hit_idx(gdf, point, tol: float) -> int | None:
    shifted = [Point(point.x + d, point.y) for d in _TURNS]
    for p in shifted:
        idxs = gdf.sindex.query(p, predicate="intersects")
        if len(idxs):
            return int(idxs.min())
    for p in shifted:
        i = _nearest_idx(gdf, p, tol)
        if i is not None:
            return i
    return None


def _s(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _with_names(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Add state / subregion / city (in memory only) from the stored admin1..N levels.

    state = admin1. city = the finest level, filled from coarser ones where empty.
    subregion = admin2, only for countries whose finest level is 3 or deeper.
    """
    levels = sorted(
        (c for c in gdf.columns if re.fullmatch(r"admin\d+", c)), key=lambda c: int(c[5:])
    )
    if not levels and "state" in gdf.columns:  # a layer not rebuilt yet
        return gdf
    city = pd.Series([None] * len(gdf), index=gdf.index, dtype=object)
    for c in reversed(levels):
        city = city.fillna(gdf[c])
    gdf["state"] = gdf["admin1"] if "admin1" in gdf.columns else None
    gdf["city"] = city
    if levels and int(levels[-1][5:]) >= 3 and "admin2" in gdf.columns:
        gdf["subregion"] = gdf["admin2"]
    return gdf


def area_types(lats, lons, urban_gdf) -> list[str]:
    """Vectorised urban/rural classification for many points (used by the backfill)."""
    pts = gpd.points_from_xy(np.asarray(lons, dtype=float), np.asarray(lats, dtype=float))
    hit = urban_gdf.sindex.query(pts, predicate="intersects")
    urban = set(hit[0].tolist())
    return ["urban" if i in urban else "rural" for i in range(len(pts))]


def coastline_kinds(geo_dir: Path) -> dict[str, str]:
    """{CC: "island" | "landlocked"} from data/geo/coastline.txt (empty when the file isn't there).

    Sections are [island] and [landlocked]; codes are separated by spaces, commas or new lines; # starts a comment.
    """
    path = Path(geo_dir) / "coastline.txt"
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    kind = None
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            kind = line.strip("[] ").lower()
            if kind not in {"island", "landlocked"}:
                msg = f"coastline.txt line {n}: unknown section [{kind}]"
                raise ValueError(msg)
            continue
        for code in re.split(r"[\s,;]+", line):
            if not code:
                continue
            if kind is None:
                msg = f"coastline.txt line {n}: '{code}' is before any [section]"
                raise ValueError(msg)
            if not re.fullmatch(r"[A-Za-z]{2}", code):
                msg = f"coastline.txt line {n}: '{code}' is not a 2-letter code"
                raise ValueError(msg)
            out[code.upper()] = kind
    return out


class LocalGeo:
    def __init__(self, geo_dir: Path, resolution: str = DEFAULT_RESOLUTION) -> None:
        self.root = Path(geo_dir)
        self.resolution = resolution if resolution in RESOLUTIONS else DEFAULT_RESOLUTION
        self.dir = self.root / self.resolution
        self.biomes = None
        self.urban = None
        self._countries = None
        self._countries_stamp = None
        self._admin: dict[
            str, tuple[tuple | None, gpd.GeoDataFrame | None]
        ] = {}  # code -> (file stamp, rows)
        self._bounds: dict[tuple[str, str], tuple | None] = {}
        self._water: dict[str, gpd.GeoDataFrame | None] = {}
        self._other: dict[str, LocalGeo] = {}
        self._lock = threading.Lock()

    def _read(self, name: str, required: bool = True, shared: bool = False):
        """`shared`: the file is the same for every resolution (biomes, urban) and lives in data/geo/."""
        path = (self.root if shared else self.dir) / name
        if not path.exists():
            if required:
                msg = f"Missing {path}. Build it with scripts/convert_geo.py."
                raise FileNotFoundError(msg)
            return None
        gdf = gpd.read_parquet(path)
        _ = gdf.sindex  # build the spatial index now, not on the first query
        return gdf

    def load(self) -> None:
        """Blocking; run in an executor."""
        self.biomes = self._read("biomes.parquet", shared=True)
        self.urban = self._read("urban.parquet", shared=True)
        self.countries = self._read("countries.parquet", required=False)

    def _countries_stamp_now(self):
        path = self.dir / "countries.parquet"
        return (path.stat().st_mtime_ns, path.stat().st_size) if path.exists() else None

    @property
    def countries(self):
        """The country outlines. Read again as soon as the file changes (a regenerated map shows up without restarting)."""
        stamp = self._countries_stamp_now()
        with self._lock:
            if stamp != self._countries_stamp:
                self._countries = (
                    self._read("countries.parquet", required=False) if stamp is not None else None
                )
                self._countries_stamp = stamp
            return self._countries

    @countries.setter
    def countries(self, gdf) -> None:
        self._countries = gdf
        self._countries_stamp = self._countries_stamp_now() if gdf is not None else None

    def outline(self, code: str):
        """The country outline at this resolution (one geometry), or None when it isn't stored."""
        countries = self.countries
        if countries is None or countries.empty:
            return None
        sel = countries[countries["code"] == code]
        return sel.geometry.iat[0] if len(sel) else None

    @staticmethod
    def _first_geometry(path: Path):
        """The geometry of the single row of a file, or None when the file or the geometry isn't there. Read every time."""
        if not path.exists():
            return None
        col = gpd.read_parquet(path).geometry
        return (
            col.iat[0] if len(col) and col.iat[0] is not None and not col.iat[0].is_empty else None
        )

    def borders(self, code: str):
        """First-level division borders as lines at this resolution, or None when there are none."""
        return self._first_geometry(self.dir / "borders" / f"{code}.parquet")

    def coast(self, code: str):
        """The coastline as lines at this resolution, or None when it isn't stored."""
        return self._first_geometry(self.dir / "coast" / f"{code}.parquet")

    def coastline_kind(self, code: str) -> str | None:
        """ "island", "landlocked" or None, as listed in data/geo/coastline.txt (read on every call: it is tiny)."""
        return coastline_kinds(self.root).get(code)

    def at_resolution(self, resolution: str) -> "LocalGeo":
        """The same data on another resolution; only the per-country layers (outline, admin, borders, coast) are read."""
        if resolution == self.resolution:
            return self
        with self._lock:
            if resolution not in self._other:
                other = LocalGeo(self.root, resolution)
                other.countries = other._read("countries.parquet", required=False)
                self._other[resolution] = other
            return self._other[resolution]

    def water(self, name: str):
        """data/geo/{name}.parquet ("glaciers" / "lakes"), the same for every resolution, or None when it isn't there."""
        with self._lock:
            if name not in self._water:
                self._water[name] = self._read(f"{name}.parquet", required=False, shared=True)
            return self._water[name]

    def _admin_layer(self, code: str):
        """The admin rows of a country. Kept in memory because every point lookup uses them, but read again as soon as
        the file changes (a regenerated layer shows up without restarting the server).
        """
        path = self.dir / "admin" / f"{code}.parquet"
        stamp = (path.stat().st_mtime_ns, path.stat().st_size) if path.exists() else None
        with self._lock:
            hit = self._admin.get(code)
            if hit is None or hit[0] != stamp:
                gdf = None
                if stamp is not None:
                    gdf = _with_names(gpd.read_parquet(path))
                    _ = gdf.sindex
                hit = self._admin[code] = (stamp, gdf)
                self._bounds = {k: v for k, v in self._bounds.items() if k[0] != code}
            return hit[1]

    def _locate_admin(self, point: Point) -> dict | None:
        """State / subregion / city from local files, or None if this point isn't covered."""
        countries = self.countries
        if countries is None or countries.empty:
            return None
        ci = _hit_idx(countries, point, COUNTRY_TOL_DEG)
        if ci is None:
            return None
        code = countries["code"].iat[ci]
        layer = self._admin_layer(code)
        if layer is None:
            return None
        ai = _hit_idx(layer, point, ADMIN_TOL_DEG)
        if ai is None:
            return None
        sub = _s(layer["subregion"].iat[ai]) if "subregion" in layer.columns else None
        return {
            "country_code": code,
            "country": _s(countries["name"].iat[ci]) or code,
            "state": _s(layer["state"].iat[ai]) or "",
            "subregion": sub,
            "city": _s(layer["city"].iat[ai]) or "",
        }

    def admin_at(self, lat: float, lon: float) -> dict | None:
        """Admin lookup only (no biome / urban work). None when the point isn't covered locally."""
        return self._locate_admin(Point(lon, lat))

    def region_bounds(self, code: str, state: str) -> tuple | None:
        """(west, south, east, north) of a country's first-level division, or None if unknown.

        Built from the bounding box of the admin rows with that state name; cached per region,
        so the expensive part runs once per region for the life of the server.
        """
        if not code or not state:
            return None
        key = (code, state)
        if key in self._bounds:
            return self._bounds[key]
        layer = self._admin_layer(code)
        result = None
        if layer is not None and "state" in layer.columns:
            sub = layer[layer["state"] == state]
            if not sub.empty:
                # Remote islets would drag the box away from the region's body (and its "eastern").
                parts = sub.geometry.explode(index_parts=False)
                sizes = [g.area for g in parts]
                body = parts[[a >= max(sizes) * 0.01 for a in sizes]]
                west, south, east, north = (float(v) for v in body.total_bounds)
                result = (west, south, east, north)
        self._bounds[key] = result
        return result

    def _biome(self, point: Point) -> str:
        idxs = self.biomes.sindex.query(point, predicate="intersects")
        i = int(idxs.min()) if len(idxs) else _nearest_idx(self.biomes, point)
        return "" if i is None else self.biomes["BIOME_NAME"].iat[i]

    def _area(self, point: Point) -> str:
        hit = self.urban.sindex.query(point, predicate="intersects")
        return "urban" if len(hit) else "rural"

    def countries_in_bbox(self, west: float, south: float, east: float, north: float) -> list:
        """[(country code, outline)] for the locally-known countries touching the box."""
        countries = self.countries
        if countries is None or countries.empty:
            return []
        found: dict[int, float] = {}
        for d in _TURNS:
            for i in countries.sindex.query(
                box(west + d, south, east + d, north), predicate="intersects"
            ):
                found.setdefault(int(i), d)
        geoms = countries.geometry
        # a country stored past +-180 comes back moved into the frame of the box that was asked for
        return [
            (countries["code"].iat[i], translate(geoms.iat[i], xoff=-d) if d else geoms.iat[i])
            for i, d in sorted(found.items())
        ]

    def lookup(self, lat: float, lon: float) -> dict:
        """Admin is None when the point is not covered locally (caller falls back to Nominatim)."""
        point = Point(lon, lat)
        return {
            "admin": self._locate_admin(point),
            "biome": self._biome(point),
            "area_type": self._area(point),
        }
