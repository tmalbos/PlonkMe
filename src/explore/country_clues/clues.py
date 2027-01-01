"""clues.py — Data layer for per-country clues: the yaml, its files, medals and read access."""

import copy
import csv
import io
import json
import logging
import re
import threading
import time
from pathlib import Path

import geopandas as gpd
import shapely
import yaml
from fastapi import Request

from src.api.deps import get_ctx
from src.explore.country_clues.badges import medal_for
from src.explore.country_clues.edit_mode.uploads.csvs import AreasError, build_areas, read_rows
from src.explore.country_clues.edit_mode.uploads.geospatial_files import thicken
from src.explore.country_clues.prefix_groups import build_levels
from src.explore.country_clues.regional_stain_areas import _borders, _outline
from src.geo.frame import lng_in
from src.geo.local_geo import CountryAreaMissingError
from src.geo.pinpoint import area_km2
from src.i18n.errors import LocalizedHTTPException
from src.shared.paths import DATA_DIR

logger = logging.getLogger("uvicorn.error")

CLUES_DIR = DATA_DIR / "clues"
STAGING = CLUES_DIR / ".staging"

KINDS = ("image", "svg", "csv", "polygons", "lines", "points")

AREA_KINDS = ("svg", "csv", "polygons", "lines", "points")  # what says which part of the country
GEOM_KINDS = ("polygons", "lines", "points")
STAGE_KINDS = ("image", "csv", "geometry")

_LOCK = threading.Lock()

# The overlay of a clue sits next to its geometry file and shares its name: reg_roads_00003.overlay.svg
# So do the per-depth maps of a prefix-coloured clue (see prefix_groups.py): reg_phonenumbers_00003.d1.parquet
ASSET_RE = re.compile(
    r"(nat|reg)_[a-z]+_\d{5}(\.(?:overlay|d\d{1,2}|[a-z0-9_]{1,64}))?\.(webp|svg|csv|parquet)"
)
CATEGORY_IMG_RE = re.compile(r"(nat|reg)_[a-z]+_\d{5}\.[a-z0-9_]{1,64}\.webp")
TOKEN_RE = re.compile(r"[0-9a-f]{32}")

# Countries that have at least one clue. Built from disk on first request,
# then kept in memory for the life of the server (never written to disk) and updated by each change.
_SUM_LOCK = threading.Lock()
_HAS: set[str] | None = None


def _summary() -> set[str]:
    global _HAS  # noqa: PLW0603
    with _SUM_LOCK:
        if _HAS is None:
            _HAS = {
                d.name.upper()
                for d in sorted(CLUES_DIR.glob("??"))
                if d.is_dir() and re.fullmatch(r"[A-Za-z]{2}", d.name) and _load(d.name)
            }
        return set(_HAS)


def _set_has(cc: str, items: list[dict]) -> None:
    """Called after a country's clues change: only that country's entry is touched, nothing is rescanned."""
    with _SUM_LOCK:
        if _HAS is None:  # not built yet; the first request will read the final state from disk
            return
        (_HAS.add if items else _HAS.discard)(cc)


def _country_km2(local, code: str) -> float:
    """Country area (km²) stored in the national parquet by scripts/convert_geo.py.

    Raises CountryAreaMissingError when the file predates that column or has no positive value.
    """
    layer = local._admin_layer(code)  # noqa: SLF001
    if layer is None or not len(layer) or "country_km2" not in layer.columns:
        raise CountryAreaMissingError(code)
    try:
        value = float(layer["country_km2"].iloc[0])
    except (TypeError, ValueError):
        raise CountryAreaMissingError(code) from None
    if value <= 0:
        raise CountryAreaMissingError(code)
    return value


def _valid(entry: dict) -> bool:
    if entry["scope"] == "nat":
        return "image" in entry
    return any(k in entry for k in AREA_KINDS)


def _apply_medal(cc: str, entry: dict, request: Request, folder: Path, override=None) -> None:
    """Store `score` and `medal` on a clue. Computed once, when the clue is saved (see badges.py).

    A regional clue whose country area is not stored (see scripts/backfill_country_area.py) is logged
    and left unscored.
    """
    local = get_ctx(request).local_geo
    try:
        # Only a regional clue needs the country's area, stored in the national parquet
        # (scripts/convert_geo.py).
        country = None
        if local is not None and entry.get("scope") == "reg":
            country = _country_km2(local, cc)
        res = medal_for(cc, entry, ClueSource(local), folder, override, country_km2=country)
    except Exception:
        logger.exception("Could not score clue %s/%s", cc, entry.get("id"))
        return
    if res is None:
        return
    entry["score"] = res[0]
    if res[1]:
        entry["medal"] = res[1]


def _restandardize(path: Path) -> None:
    """Re-check the colors of a drawn-areas file before it is saved. Never blocks the save."""
    from src.explore.country_clues.edit_mode.draw.canvas import (
        restandardize,
    )

    try:
        restandardize(path)
    except Exception:
        logger.exception("Could not standardize the colors of %s", path.name)


def _cc(code: str) -> str:
    if not re.fullmatch(r"[A-Za-z]{2}", code):
        raise LocalizedHTTPException(422, "invalid_country")
    return code.upper()


def _yaml_path(cc: str) -> Path:
    return CLUES_DIR / cc / "clues.yaml"


_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_Dumper = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


_YAML_CACHE: dict[str, tuple[tuple[int, int], list[dict]]] = {}
_YAML_CACHE_LOCK = threading.Lock()
_YAML_CACHE_MAX = 8
_PLAIN_SCALARS = (str, int, float, bool, type(None))


def _stamp(p: Path) -> tuple[int, int]:
    st = p.stat()
    return st.st_mtime_ns, st.st_size


def _is_plain(value) -> bool:
    if type(value) is dict:
        return all(type(k) in _PLAIN_SCALARS and _is_plain(v) for k, v in value.items())
    if type(value) is list:
        return all(_is_plain(v) for v in value)
    return type(value) in _PLAIN_SCALARS


def _remember(key: str, stamp: tuple[int, int], items: list[dict]) -> None:
    with _YAML_CACHE_LOCK:
        _YAML_CACHE.pop(key, None)
        _YAML_CACHE[key] = (stamp, items)
        while len(_YAML_CACHE) > _YAML_CACHE_MAX:
            _YAML_CACHE.pop(next(iter(_YAML_CACHE)))


def _load(cc: str) -> list[dict]:
    p = _yaml_path(cc)
    if not p.is_file():
        return []
    key = str(p)
    stamp = _stamp(p)
    with _YAML_CACHE_LOCK:
        hit = _YAML_CACHE.get(key)
    if hit is not None and hit[0] == stamp:
        return copy.deepcopy(hit[1])
    try:
        items = yaml.load(p.read_text(encoding="utf-8"), Loader=_Loader) or []
    except yaml.YAMLError as e:
        raise LocalizedHTTPException(500, "clue_file_corrupted", filename=p.name, code=cc) from e
    _remember(key, stamp, copy.deepcopy(items))
    return items


def _save(cc: str, items: list[dict]) -> None:
    p = _yaml_path(cc)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(
        yaml.dump(items, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=100),
        encoding="utf-8",
    )
    stamp = _stamp(tmp)
    tmp.replace(p)
    if _is_plain(items):
        _remember(str(p), stamp, copy.deepcopy(items))
    else:
        with _YAML_CACHE_LOCK:
            _YAML_CACHE.pop(str(p), None)


def _asset(cc: str, name: str) -> Path:
    if not ASSET_RE.fullmatch(name):
        raise LocalizedHTTPException(422, "invalid_filename")
    p = CLUES_DIR / _cc(cc) / name
    if not p.is_file():
        raise LocalizedHTTPException(404, "file_missing")
    return p


def _next_num(folder: Path, scope: str, general: str) -> int:
    """Lowest free number for this scope + category (gaps left by deleted clues are reused).
    One clue uses ONE number for all of its files.
    """
    key = "".join(general.split()).lower()
    prefix = f"{scope}_{key}_"
    pat = re.compile(re.escape(prefix) + r"(\d{5})\..+")
    used = {int(m.group(1)) for p in folder.glob(prefix + "*") if (m := pat.fullmatch(p.name))}
    num = 0
    while num in used:
        num += 1
    return num


def _next_name(folder: Path, scope: str, general: str, suffix: str, num: int | None = None) -> str:
    key = "".join(general.split()).lower()
    if num is None:
        num = _next_num(folder, scope, general)
    return f"{scope}_{key}_{num:05d}{suffix}"


def _staged_path(token: str, kind: str) -> Path:
    if not TOKEN_RE.fullmatch(token) or kind not in KINDS:
        raise LocalizedHTTPException(422, "invalid_staged_file")
    hits = list(STAGING.glob(f"{token}.{kind}.*"))
    if not hits:
        raise LocalizedHTTPException(410, "uploaded_file_expired", kind=kind)
    return hits[0]


def _purge_staging() -> None:
    cutoff = time.time() - 86400
    for p in STAGING.glob("*"):
        if p.is_file() and p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)


def _overlay_name(geo_name: str) -> str:
    """reg_roads_00003.parquet -> reg_roads_00003.overlay.svg."""
    return f"{Path(geo_name).stem}.overlay.svg"


def _write_overlay(folder: Path, name: str, svg: str) -> None:
    tmp = folder / f"{name}.tmp"
    tmp.write_text(svg, encoding="utf-8")
    tmp.replace(folder / name)


def _make_levels(folder: Path, entry: dict, geo_file: Path | None = None) -> dict[str, str] | None:
    """{depth: file name} of the per-depth maps of a prefix-coloured drawn clue, written next to its geometry file.
    None when the clue isn't one, or when they can't be made (the card then shows the drawing as it is).
    """
    if not entry.get("prefix_colors") or not entry.get("polygons"):
        return None
    try:
        levels = build_levels(geo_file or folder / entry["polygons"], folder, entry["polygons"])
    except Exception:
        logger.exception("Could not build the prefix levels of %s", entry["polygons"])
        return None
    return {str(d): n for d, n in levels.items()} or None


def _countries_with_clues() -> set[str]:
    """Every country that has at least one clue (hidden ones too: they can still be related)."""
    return {
        d.name.upper()
        for d in sorted(CLUES_DIR.glob("??"))
        if d.is_dir() and re.fullmatch(r"[A-Za-z]{2}", d.name) and _load(d.name)
    }


_SHAPES: dict[tuple, tuple | None] = {}
_PIECES: dict[tuple, list[tuple]] = {}
_NAMES: dict[tuple, list[tuple]] = {}
_SHADES: dict[tuple, list[tuple]] = {}


def _norm(s) -> str:
    return str(s).strip().lower()


class ClueSource:
    def __init__(self, local_geo, skip: dict[str, list[str]] | None = None) -> None:
        self._local = local_geo
        self._skip = skip or {}  # country code -> clue ids to leave out

    def part_levels(self, cc: str, clue: dict) -> list[tuple]:
        """[(depth, [(area name, geometry)])] of a map-only clue, coarsest first (depth None = no depths)."""
        if clue.get("image"):
            return []
        levels = self.levels(cc, clue) or [(None, self.named(cc, clue))]
        return [(depth, areas) for depth, areas in levels if areas]

    def known_depth(self, cc: str, clue: dict, point) -> int:
        """The deepest level at which the area of a map-only clue holding `point` is learned (0 = none)."""
        prefix = f"{clue.get('id')}#"
        known = {k.removeprefix(prefix) for k in self._skip.get(cc.strip().upper(), []) if k.startswith(prefix)}
        if not known:
            return 0
        return max(
            (
                depth or 1
                for depth, areas in self.part_levels(cc, clue)
                if any(name in known and geometry.intersects(point) for name, geometry in areas)
            ),
            default=0,
        )

    def clues(self, cc: str) -> list[dict]:
        cc = (cc or "").strip().upper()
        if len(cc) != 2 or not cc.isalpha():
            return []
        skip = set(self._skip.get(cc, []))
        return [c for c in _load(cc) if c.get("id") not in skip]

    def point(self, cc: str, lng: float, lat: float) -> shapely.Point:
        """A real spot as a point, in the frame the areas of the country are stored in (see src/geo/frame.py)."""
        outline = self._local.outline(cc.strip().upper()) if self._local is not None else None
        return shapely.Point(lng_in(lng, None if outline is None else outline.bounds), lat)

    def shape(self, cc: str, clue: dict) -> tuple | None:
        """(geometry, area km²) of a regional clue, or None when it has no area.

        Lines / points are widened to their size (`geo_size`) and taken as one area.
        """
        cc = cc.strip().upper()
        thin = clue.get("lines") or clue.get("points")
        name = clue.get("polygons") or thin or clue.get("csv")
        if not name:
            return None
        path = CLUES_DIR / cc / name
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return None
        key = (cc, name, stamp, clue.get("geo_size") if thin else None)
        if key not in _SHAPES:
            try:
                if clue.get("polygons"):
                    geom = self._polygons(path)
                elif thin:
                    geom = thicken(gpd.read_parquet(path).geometry.to_numpy(), clue.get("geo_size"))
                else:
                    geom = self._csv(cc, path)
            except Exception:
                logger.exception("Could not read the area of clue %s/%s", cc, clue.get("id"))
                geom = None
            ok = geom is not None and not geom.is_empty
            _SHAPES[key] = (geom, area_km2(geom)) if ok else None
        return _SHAPES[key]

    def pieces(self, cc: str, clue: dict) -> list[tuple]:
        """[(geometry, area km²)] of every separate area of a regional clue.

        A map-only clue (drawn areas, or a CSV of named groups) holds several named areas, each one
        a different answer, so they are NOT merged. Any other clue is a single piece (see shape).
        """
        cc = cc.strip().upper()
        thin = clue.get("lines") or clue.get("points")
        name = clue.get("polygons") or thin or clue.get("csv")
        if not name:
            return []
        path = CLUES_DIR / cc / name
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return []
        key = (cc, name, stamp, clue.get("geo_size") if thin else None)
        if key not in _PIECES:
            try:
                out = [] if thin else self._named(cc, path, bool(clue.get("polygons")))
            except Exception:
                logger.exception("Could not read the areas of clue %s/%s", cc, clue.get("id"))
                out = []
            if not out:
                one = self.shape(cc, clue)
                out = [one] if one else []
            _PIECES[key] = out
        return _PIECES[key]

    def shade_pieces(self, cc: str, clue: dict) -> list[tuple]:
        """[(shade, geometry)], darkest first, of a clue whose polygons carry 2+ shades; [] for any other clue."""
        cc = cc.strip().upper()
        name = clue.get("polygons")
        if not name:
            return []
        path = CLUES_DIR / cc / name
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return []
        key = (cc, name, stamp)
        if key not in _SHADES:
            out = []
            try:
                gdf = gpd.read_parquet(path)
                if "shade" in gdf.columns and "name" not in gdf.columns:
                    shades = gdf["shade"].fillna(0).astype(int).to_numpy()
                    geoms = gdf.geometry.to_numpy()
                    out = [
                        (int(v), shapely.union_all(shapely.make_valid(geoms[shades == v])))
                        for v in sorted(set(shades.tolist()))
                    ]
            except Exception:
                logger.exception("Could not read the shades of %s", name)
                out = []
            _SHADES[key] = out if len(out) > 1 else []
        return _SHADES[key]

    def depth_pieces(self, cc: str, clue: dict) -> list[tuple[int, list[tuple]]]:
        """[(depth, pieces)], lowest depth first, of a prefix-coloured clue ([] for any other clue)."""
        cc = cc.strip().upper()
        out = []
        levels = clue.get("levels") if clue.get("prefix_colors") else None
        for depth, name in sorted((levels or {}).items(), key=lambda kv: int(kv[0])):
            path = CLUES_DIR / cc / name
            try:
                stamp = path.stat().st_mtime_ns
            except OSError:
                continue
            key = (cc, name, stamp)
            if key not in _PIECES:
                try:
                    _PIECES[key] = self._named(cc, path, True)
                except Exception:
                    logger.exception("Could not read the areas of %s", name)
                    _PIECES[key] = []
            if _PIECES[key]:
                out.append((int(depth), _PIECES[key]))
        return out

    def levels(self, cc: str, clue: dict) -> list[tuple[int, list[tuple]]]:
        """[(depth, [(area name, geometry)])] of a prefix-coloured map-only clue, lowest depth first."""
        files = clue.get("levels") or {}
        if clue.get("image") or not files:
            return []
        return [(int(d), self.named(cc, clue, files[d])) for d in sorted(files, key=int)]

    def named(self, cc: str, clue: dict, file: str | None = None) -> list[tuple]:
        """[(area name, geometry)] of a map-only clue with named areas; [] for any other clue.

        `file` = the per-depth map to read instead of the clue's own geometry.
        """
        cc = cc.strip().upper()
        name = file or clue.get("polygons") or clue.get("csv")
        if not name or clue.get("image"):
            return []
        path = CLUES_DIR / cc / name
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return []
        key = (cc, name, stamp)
        if key not in _NAMES:
            try:
                _NAMES[key] = self._names(cc, path, bool(file or clue.get("polygons")))
            except Exception:
                logger.exception("Could not name the areas of clue %s/%s", cc, clue.get("id"))
                _NAMES[key] = []
        return _NAMES[key]

    def _names(self, cc: str, path, is_polygons: bool) -> list[tuple]:
        if is_polygons:
            gdf = gpd.read_parquet(path)
            if "name" not in gdf.columns:
                return []
            keys = gdf["name"].fillna("").astype(str)
            return [
                (n, shapely.union_all(shapely.make_valid(sub.geometry.to_numpy())))
                for n, sub in gdf.groupby(keys, sort=True)
                if n
            ]
        layer = self._local._admin_layer(cc)  # noqa: SLF001
        try:
            names, _, _, geoms = build_areas(read_rows(path.read_bytes()), layer, path.parent)
        except AreasError:
            return []
        return [(n, g) for n, g in zip(names, geoms, strict=True) if not g.is_empty]

    def _named(self, cc: str, path, is_polygons: bool) -> list[tuple]:
        """One (geometry, area) per named area; [] when the clue has no named areas."""
        if is_polygons:
            gdf = gpd.read_parquet(path)
            if "name" not in gdf.columns:
                return []
            names = gdf["name"].fillna("").astype(str)
            geoms = [
                shapely.union_all(shapely.make_valid(sub.geometry.to_numpy()))
                for _, sub in gdf.groupby(names, sort=True)
            ]
        else:
            layer = self._local._admin_layer(cc)  # noqa: SLF001
            try:
                geoms = build_areas(read_rows(path.read_bytes()), layer, path.parent)[3]
            except AreasError:
                return []
        return [(g, area_km2(g)) for g in geoms if not g.is_empty]

    @staticmethod
    def _polygons(path):
        gdf = gpd.read_parquet(path)
        return shapely.union_all(shapely.make_valid(gdf.geometry.to_numpy()))

    def _csv(self, cc: str, path):
        rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8"))))
        names = {_norm(r[1]) for r in rows[1:] if len(r) > 1 and r[1].strip()}
        layer = self._local._admin_layer(cc)  # noqa: SLF001
        if not names or layer is None or "state" not in layer.columns:
            return None
        states = layer["state"].fillna("").astype(str).str.strip().str.lower()
        sel = layer[states.isin(names)]
        if sel.empty:
            return None
        return shapely.union_all(shapely.make_valid(sel.geometry.to_numpy()))


_BASE: dict[str, tuple] = {}


def _geojson(g):
    if g is None or g.is_empty:
        return None
    return json.loads(shapely.to_geojson(g))


def _borders_stamp(local, cc: str):
    path = local.dir / "borders" / f"{cc}.parquet"
    return (path.stat().st_mtime_ns, path.stat().st_size) if path.exists() else None


def base(cc: str, local) -> dict:
    """{outline, borders} of a country, both lon/lat GeoJSON, cached while its files stay the same."""
    cc = cc.upper()
    if local is None:
        raise LocalizedHTTPException(503, "geo_layers_dashboard")
    outline = _outline(local, cc)
    if outline is None:
        return {"outline": None, "borders": None}
    stamp = _borders_stamp(local, cc)
    hit = _BASE.get(cc)
    if hit is not None and hit[0] is outline and hit[1] == stamp:
        return hit[2]
    borders = _borders(local, cc)
    result = {"outline": _geojson(outline), "borders": _geojson(borders)}
    _BASE[cc] = (outline, stamp, result)
    return result
