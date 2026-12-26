"""coach.py — What to learn next to improve in one country."""

from fastapi import APIRouter, Request

from src.analysis import coach
from src.analysis.report import load_rounds
from src.analysis.report_actions import _clue_out
from src.analysis.scoring import dist_to_score
from src.api.deps import get_ctx
from src.api.routers.analysis import _parse_time_limit
from src.api.routers.hedge_map import OUTLINES_FILE, _data, _regional, _run, _stains
from src.explore.country_clues.clue_imports.clue_titles import classify_full
from src.explore.country_clues import learned
from src.explore.country_clues.clues import ClueSource, _cc
from src.geo.coverage import SNAPSHOT_FILE
from src.geo.hedges import load_country
from src.i18n.errors import LocalizedHTTPException

ROUNDS = 100

router = APIRouter()


def _known(clue_id: str, parts: list, marks: set) -> set:
    """Indexes of the parts marked as learned, on their own or with the whole clue."""
    return {i for i, (name, _) in enumerate(parts) if clue_id in marks or f"{clue_id}#{name}" in marks}


def _plan(code: str, country: str, average: float, local, default_label: str) -> dict:
    coverage = coach.Coverage(_data(code), local.urban if local else None)
    source = ClueSource(local)
    raw = {c["id"]: c for c in _regional(code)}
    clues = {
        i: coach.Clue(c, coverage.parts(
            _stains(source, code, c, None),
            next((t for t in c.get("tags") or [] if t in {"Urban", "Rural"}), None),
        ))
        for i, c in raw.items()
    }
    marks = set(learned.load().get(code, []))
    known = {i: _known(i, clue.parts, marks) for i, clue in clues.items()}
    goal = coach.goal_score(average)

    titles = {i: classify_full(c.get("info") or "", (c.get("tags") or [""])[-1], country)[1] for i, c in raw.items()}
    lessons, gains, rates = {}, {}, {}  # by clue, in the order each one is first needed
    for clue_id, part, gain, rate in coach.plan(coverage, clues, known, average, goal):
        lessons.setdefault(clue_id, []).append(part)
        gains[clue_id] = gains.get(clue_id, 0) + gain
        rates[clue_id] = rates.get(clue_id, 0) + rate

    steps, reached = [], average
    for clue_id, parts in lessons.items():
        reached += gains[clue_id]
        out = _clue_out(code, raw[clue_id])
        # Only some areas of a map-only clue: name them, so only those get learned
        if len(parts) < len(clues[clue_id].parts):
            out["parts"] = [clues[clue_id].parts[i][0] for i in parts]
        steps.append({
            "clue": out,
            "gain": round(gains[clue_id]),
            "average": round(reached),
            "every": max(1, round(1 / min(rates[clue_id], 1))),
        })

    entries = []
    for clue_id, clue in clues.items():
        for part in sorted(known[clue_id] | set(lessons.get(clue_id, ()))):
            name, stain = clue.parts[part]
            if stain:
                label = f"{titles[clue_id]} ({name})" if name else titles[clue_id]
                entries.append((label, part in known[clue_id], stain, clue.frequency()))
    outline = load_country(OUTLINES_FILE, code)[1]
    hedges = coach.hedge_map(coverage, outline, entries, default_label)

    partly = [
        {
            "id": i,
            "title": titles[i],
            "parts": [clues[i].parts[k][0] for k in sorted(known[i])],
        }
        for i, c in raw.items()
        if known[i] and i not in marks
    ]
    return {"goal": goal, "reached": reached >= goal - 0.5, "steps": steps, "partly": partly, "map": hedges}


@router.get("/analysis/coach/{code}")
async def country_coach(
    code: str,
    request: Request,
    match_type: str = "daily",
    move_type: str = "moving",
    time_limit: str = "180",
    default_label: str = "Otherwise",
):
    code = _cc(code)
    ctx = get_ctx(request)
    row = await ctx.db_adapter.fetch_one("SELECT name FROM country WHERE code = $1", code)
    rounds = await load_rounds(ctx.db_adapter, match_type, move_type, _parse_time_limit(time_limit))
    scores = [
        dist_to_score(r["distance_km"])
        for r in rounds
        if row and (r.get("real_geo") or {}).get("country") == row["name"]
    ][-ROUNDS:]
    if not scores:
        raise LocalizedHTTPException(422, "coach_no_rounds")
    if not SNAPSHOT_FILE.is_file():
        raise LocalizedHTTPException(409, "coverage_missing")
    average = sum(scores) / len(scores)
    result = await _run(_plan, code, row["name"], average, ctx.local_geo, default_label)
    return result | {"average": round(average), "rounds": len(scores)}
