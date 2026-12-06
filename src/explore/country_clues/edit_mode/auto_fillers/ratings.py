"""ratings.py — The automatic ratings of a new clue, ported from autoRatings.js.

frequency / ease / reliability are each a "1".."10" string, or "" when they can't be worked out.
The editor used to compute them in the browser; the backend owns the rule now.
"""

import json
import math

from src.explore.country_clues.clues import STAGING
from src.explore.country_clues.edit_mode.auto_fillers.ease import _rate, count_concepts, ease
from src.explore.country_clues.edit_mode.auto_fillers.frequency import frequency
from src.explore.country_clues.edit_mode.auto_fillers.reliability import reliability

# Name AreaPicker gives the file it stages for a mapmaking region (same constant in autoRatings.js):
# the only way to know a staged region came from a mapmaking export.
MAPMAKING_FILE = "mapmaking.geojson"


def staged_meta(token: str) -> dict:
    """The sidecar written by _stage next to a staged file: {name, stats}. {} when it isn't there."""
    try:
        return json.loads((STAGING / f"{token}.meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def stats_from_files(files: dict[str, str]) -> tuple[dict | None, bool]:
    """(region stats, came from a mapmaking export) of the staged region file, else (None, False)."""
    for kind, token in files.items():
        if kind in {"image", "svg"}:
            continue
        meta = staged_meta(token)
        return meta.get("stats"), meta.get("name") == MAPMAKING_FILE
    return None, False


def _rel_type(rel) -> str | None:
    """A relation's type, whether it is a pydantic object or a plain dict."""
    return rel["type"] if isinstance(rel, dict) else getattr(rel, "type", None)


def auto_ratings(
    *,
    scope: str,
    info: str | None,
    general: str | None = None,
    relations=(),
    stats: dict | None = None,
    from_mapmaking: bool = False,
    map_only: bool = False,
) -> dict[str, str]:
    """{frequency, ease, reliability} for a new clue, the same values the editor shows."""
    out = {"frequency": "", "ease": "", "reliability": ""}
    same_as = sum(1 for r in relations if _rel_type(r) == "same_as")
    similar = sum(1 for r in relations if _rel_type(r) == "similar_to")
    regional = scope == "reg"

    concepts = count_concepts(info)
    if map_only and stats and stats["polygons"]:
        out["ease"] = _rate(10 - math.log2(stats["polygons"]))
    elif concepts:
        out["ease"] = ease(
            concepts=concepts,
            similar=similar,
            regional=regional,
            polygons=stats["polygons"] if stats else None,
            shades=stats["shades"] if stats else None,
        )

    groups = stats.get("group_components") if stats and map_only else None
    if groups:
        scores = [int(reliability(regional=True, components=c)) for c in groups]
        out["reliability"] = str(sum(scores) // len(scores))
    elif not regional:
        out["reliability"] = reliability(regional=False, same_as=same_as)
    else:
        out["reliability"] = reliability(
            regional=True, components=stats["components"] if stats else None
        )

    if regional and from_mapmaking and stats and stats.get("spread_km") is not None:
        out["frequency"] = frequency(
            regional=True,
            from_mapmaking=True,
            spread_km=stats["spread_km"],
            general=general,
            info=info,
        )
    else:
        out["frequency"] = frequency(regional=regional, general=general, info=info)
    return out
