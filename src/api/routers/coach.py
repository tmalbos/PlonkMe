"""coach.py — What to learn next to improve in one country."""

from fastapi import APIRouter, Request

from src.analysis import coach
from src.analysis.report import load_rounds
from src.analysis.report_actions import _clue_out
from src.analysis.scoring import dist_to_score
from src.api.deps import get_ctx
from src.api.routers.analysis import _parse_time_limit
from src.api.routers.hedge_map import _data, _regional, _run, _stains
from src.explore.country_clues import learned
from src.explore.country_clues.clues import ClueSource, _cc
from src.geo.coverage import SNAPSHOT_FILE
from src.i18n.errors import LocalizedHTTPException

ROUNDS = 100

router = APIRouter()


def _plan(code: str, average: float, local) -> dict:
    coverage = coach.Coverage(_data(code))
    source = ClueSource(local)
    clues = {c["id"]: c for c in _regional(code)}
    stains = {i: coverage.stains(_stains(source, code, c, None), coach.chance(c)) for i, c in clues.items()}
    goal = coach.goal_score(average)
    steps, reached = [], average
    for clue_id, gain in coach.plan(coverage, stains, set(learned.load().get(code, [])), goal - average):
        reached += gain
        steps.append({"clue": _clue_out(code, clues[clue_id]), "gain": round(gain), "average": round(reached)})
    return {"goal": goal, "reached": reached >= goal, "steps": steps}


@router.get("/analysis/coach/{code}")
async def country_coach(
    code: str,
    request: Request,
    match_type: str = "daily",
    move_type: str = "moving",
    time_limit: str = "180",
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
    result = await _run(_plan, code, average, ctx.local_geo)
    return result | {"average": round(average), "rounds": len(scores)}
