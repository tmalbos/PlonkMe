"""badges.py — Medal (bronze / silver / gold / platinum) of a clue, from its ratings and region area.

Score (0..10), a rating that is not set counts as 0:
  national   (frequency + ease + reliability) / 3
  regional   (freq_part + area_part + ease + reliability) / 4
             with an image: freq_part = each shade's frequency * (n-k)/n (darkest full, lightest 1/n),
                            weighted by that shade's share of the total stain area
             map-only:      freq_part = frequency, area_part = mean area_score of the stains
             area_part = area_score of the stain area share of the country (0 if none)
area_score: share of the country's area, 37-63% -> 10, one point less per 4% further away
            (1-5% -> 1, below 1% -> 0, same on the other side).
Medal: ==10 platinum, >=9 gold, >=6 silver, >=2 bronze, else none.
A regional clue without a measurable region (SVG only, no local geo layers) has area_score 0.
"""

import functools
import math

import geopandas as gpd
import pandas as pd
import shapely

from src.analysis.report_actions import area_km2
from src.explore.country_clues.edit_mode.uploads.geospatial_files import dissolve, thicken
from src.geo.local_geo import CountryAreaMissingError


def area_score(share_pct: float) -> int:
    """Share of the country (0..100 %) -> 0..10."""
    d = abs(min(100.0, max(0.0, share_pct)) - 50.0)

    if d <= 13:
        return 10

    return max(0, 10 - math.ceil((d - 13) / 4))


def medal_of(score: float) -> str | None:
    if score >= 10 - 1e-9:
        return "platinum"
    if score >= 9:
        return "gold"
    if score >= 6:
        return "silver"
    if score >= 2:
        return "bronze"

    return None


def _ponder_stain_area_score(stains: list[float], country_km2: float) -> float:
    """Mean area_score of the stains, darkest most important: weights n-1..0 are 2^(n-1) .. 1."""
    amount_stains = len(stains)
    weights = [2 ** (amount_stains - 1 - stain) for stain in range(amount_stains)]
    denominator = sum(weights) - 1

    return sum(
        weight / denominator * area_score(100 * area / country_km2)
        for weight, area in zip(weights, stains, strict=False)
    )


def _ponder_frequency_score(stains: list[float], total_area: float, freq: int) -> float:
    amount_stains = len(stains)
    return sum(
        freq * (amount_stains - stain) / amount_stains * (area / total_area)
        for stain, area in enumerate(stains)
    )


def _get_multiple_stain_score(
    stains: list[float], freq: int, ease: int, rel: int, country_km2: float
) -> float:
    total_area = sum(stains)
    pond_area_sum = _ponder_stain_area_score(stains, country_km2)
    pond_freq_sum = _ponder_frequency_score(stains, total_area, freq)

    return (pond_area_sum + pond_freq_sum + ease + rel) / 4


def clue_score(clue: dict, paints: list[tuple[int, float]], country_km2: float) -> float:
    """Paints = (shade, km²) of each painted category (empty = no measurable region)."""
    freq, ease, rel = (clue.get(k) or 0 for k in ("frequency", "ease", "reliability"))

    if clue.get("scope") != "reg":
        return (freq + ease + rel) / 3

    if not paints:
        return (freq + ease + rel) / 4

    stains = [sum(a for s, a in paints if s == v) for v in sorted({s for s, _ in paints})]

    if clue.get("image") is not None and len(stains) == 1:
        area_part = area_score(100 * stains[0] / country_km2) if country_km2 > 0 else 0

        return (area_part + freq + ease + rel) / 4

    if clue.get("image") is not None and len(stains) > 1:
        return _get_multiple_stain_score(stains, freq, ease, rel, country_km2)

    area_part = sum(area_score(100 * a / country_km2) for a in stains) / len(stains)

    return (area_part + freq + ease + rel) / 4


def _stain_areas(src, folder, cc: str, clue: dict, override: dict) -> list[tuple[int, float]]:
    """[(shade, km²)] of each painted category (imported: one per shade; drawn: one per feature).
    `override` maps a file name to the path to read instead (a staged file that is about to replace it).
    `folder` is the country's clue folder.
    """
    name = clue.get("polygons")
    if name:
        path = override.get(name) or folder / name
        stat = path.stat()
        return list(_polygon_areas(path, stat.st_mtime_ns, stat.st_size))
    name = clue.get("lines") or clue.get("points")
    if name:
        path = override.get(name) or folder / name
        geom = thicken(gpd.read_parquet(path).geometry.to_numpy(), clue.get("geo_size"))
        return [(0, area_km2(geom))] if geom is not None else []
    name = clue.get("csv")
    if name:
        geom = src._csv(cc, override.get(name) or folder / name)  # noqa: SLF001
        if geom is not None and not geom.is_empty:
            return [(0, area_km2(geom))]
    return []


@functools.lru_cache(maxsize=128)
def _polygon_areas(path, _mtime: int, _size: int) -> list[tuple[int, float]]:
    gdf = gpd.read_parquet(path)

    if "shade" in gdf.columns:
        shades = pd.to_numeric(gdf["shade"], errors="coerce").fillna(0).astype(int)
        out = []
        for v in sorted(set(shades)):
            geoms = shapely.make_valid(gdf.geometry[shades == v].to_numpy())
            out.append((int(v), area_km2(dissolve(geoms))))
        return out

    if "name" in gdf.columns:
        names = gdf["name"].fillna("").astype(str)
        name_to_int = {n: i for i, n in enumerate(sorted(names.unique()))}
        out = []
        for n, sub in gdf.groupby(names, sort=True):
            geoms = shapely.make_valid(sub.geometry.to_numpy())
            out.append((name_to_int[n], area_km2(dissolve(geoms))))
        return out

    return [(0, area_km2(shapely.make_valid(g))) for g in gdf.geometry]


def medal_for(
    cc: str,
    clue: dict,
    src,
    folder,
    override: dict | None = None,
    country_km2: float | None = None,
):
    """(score, medal) of a clue.

    A regional clue raises CountryAreaMissingError when `country_km2` (the area stored in the
    national parquet, see scripts/convert_geo.py) is missing or not positive; run
    scripts/backfill_country_area.py. National clues never need the area.
    """
    country, paints = country_km2 if country_km2 is not None and country_km2 > 0 else 0.0, []
    if clue.get("scope") == "reg":
        if country <= 0:
            raise CountryAreaMissingError(cc)
        paints = _stain_areas(src, folder, cc, clue, override or {})
    score = clue_score(clue, paints, country)
    return round(score, 2), medal_of(score)
