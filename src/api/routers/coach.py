"""coach.py — What to learn next: in one country, and day by day across them."""

import asyncio

import numpy as np
import shapely
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from src.analysis import coach, coach_week, diagnosis
from src.analysis.report import load_rounds
from src.analysis.report_actions import _clue_out
from src.analysis.scoring import dist_to_score
from src.api.deps import get_ctx
from src.api.routers.analysis import _parse_time_limit
from src.api.routers.hedge_map import OUTLINES_FILE, _data as _read_coverage, _regional, _run, _stains
from src.explore.country_clues.clue_imports.clue_titles import classify_full
from src.explore.country_clues.prefix_groups import outline
from src.explore.country_clues import learned
from src.explore.country_clues.clues import ClueSource, _cc, _load
from src.geo.coverage import SNAPSHOT_FILE
from src.geo.hedges import EARTH_KM, load_country, load_hedges, save_hedges, unit_vectors
from src.i18n.errors import LocalizedHTTPException
from src.shared import prefs
from src.shared.paths import DATA_DIR

ROUNDS = 100
NOTABLE = 1.15  # an area or region losing 15% more than usual is worth mentioning

router = APIRouter()
CACHE = DATA_DIR / "coach_cache"
_week_lock = asyncio.Lock()


def _known(clue_id: str, parts: list, marks: set) -> set:
    """Indexes of the parts marked as learned, on their own or with the whole clue."""
    return {i for i, (name, _) in enumerate(parts) if clue_id in marks or f"{clue_id}#{name}" in marks}


def _covered(levels: list, i: int, name: str, known) -> bool:
    """Whether every finer area inside this one is known, so it adds nothing of its own."""
    inside = [p["name"] for p in levels[i + 1]["parts"] if p["up"] == name] if i + 1 < len(levels) else []
    return bool(inside) and all(known(n) or _covered(levels, i + 1, n, known) for n in inside)


def _data(code: str):
    """hedge_map's coverage of a country, kept on disk so that it is read once per snapshot."""
    file = CACHE / f"{code}-{SNAPSHOT_FILE.stat().st_mtime_ns}.npy"
    if file.is_file():
        return np.load(file)
    data = _read_coverage(code)
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob(f"{code}-*.npy"):
        old.unlink()
    np.save(file, data)
    return data


async def _heavy(work, *args):
    """hedge_map._run, with the hedge points of earlier runs at hand and the new ones kept."""

    def kept():
        load_hedges(CACHE / "hedges.json")
        try:
            return work(*args)
        finally:
            save_hedges(CACHE / "hedges.json")

    return await _run(kept)


def _clue(coverage, source, code: str, clue: dict, marks: set) -> coach.Clue:
    """The clue as the coach teaches it (its coarsest areas), plus the finer areas already learned.

    An area whose finer ones are all learned is left out: those replace it.
    """
    location = next((t for t in clue.get("tags") or [] if t in {"Urban", "Rural"}), None)
    stains = _stains(source, code, clue, None)
    size = len(stains)
    if clue.get("levels") and not clue.get("image"):

        def known(name):
            return clue["id"] in marks or f"{clue['id']}#{name}" in marks

        deeper = source.part_levels(code, clue)
        levels = outline([(depth, [name for name, _ in areas]) for depth, areas in deeper])
        covered = {
            p["name"] for i, level in enumerate(levels) for p in level["parts"] if _covered(levels, i, p["name"], known)
        }
        have = {name for name, _ in stains}
        for _, areas in deeper[1:]:
            for name, geometry in areas:
                if known(name) and name not in have:
                    have.add(name)
                    stains.append((name, [(geometry, 1)]))
        stains = [(name, areas) for name, areas in stains if name not in covered]
    return coach.Clue(clue, coverage.parts(stains, location), size)


def _states(local, code: str, coverage) -> list | None:
    """The region of each coverage sample, or None without the divisions file."""
    layer = local._admin_layer(code) if local else None
    if layer is None or "state" not in layer.columns:
        return None
    points = shapely.points(coverage.samples[:, 0], coverage.samples[:, 1])
    states = [None] * len(points)
    for point, row in zip(*layer.sindex.query(points, predicate="intersects"), strict=True):
        states[point] = layer["state"].iat[row]
    return states


def _plan(code: str, country: str, average: float, local, default_label: str, rounds: list, every: list, names: dict) -> dict:
    coverage = coach.Coverage(_data(code), local.urban if local else None)
    source = ClueSource(local)
    raw = {c["id"]: c for c in _regional(code)}
    marks = set(learned.load().get(code, []))
    clues = {i: _clue(coverage, source, code, c, marks) for i, c in raw.items()}
    known = {i: _known(i, clue.parts, marks) for i, clue in clues.items()}

    habits = diagnosis.habits(rounds, every, country, _learned_rounds(code, rounds, coverage, source))
    coverage.set_focus(habits["areas"], _states(local, code, coverage), habits["regions"])
    goal = coach.goal_score(average, habits["cut"])
    nats = {c["id"]: c for c in _load(code) if c.get("scope") == "nat" and c["id"] not in marks}
    national = {
        i: (
            coach.Clue(c, [(None, None)]),
            coverage.share(next((t for t in c.get("tags") or [] if t in {"Urban", "Rural"}), None)),
            {names.get(str(r.get("cc", "")).upper()) for r in c.get("relations") or [] if r.get("type") == "same_as"},
        )
        for i, c in nats.items()
    }

    titles = {i: classify_full(c.get("info") or "", (c.get("tags") or [""])[-1], country)[1] for i, c in raw.items()}
    lessons, gains, rates = {}, {}, {}  # by clue, in the order each one is first needed
    single = []  # the same lessons one by one, in order
    for clue_id, part, gain, rate in coach.plan(coverage, clues, national, known, average, goal, habits):
        out = _clue_out(code, raw.get(clue_id) or nats[clue_id])
        if part is not None and clues[clue_id].size > 1:
            out["parts"] = [clues[clue_id].parts[part][0]]
        single.append({"clue": out, "gain": round(gain)})
        lessons.setdefault(clue_id, []).extend([] if part is None else [part])
        gains[clue_id] = gains.get(clue_id, 0) + gain
        rates[clue_id] = rates.get(clue_id, 0) + rate

    steps, reached = [], average + habits["pin"]
    for clue_id, parts in lessons.items():
        reached += gains[clue_id]
        out = _clue_out(code, raw.get(clue_id) or nats[clue_id])
        # Only some areas of a map-only clue: name them, so only those get learned
        if clue_id in raw and len(parts) < clues[clue_id].size:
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
            if stain and stain.useful:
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
    # What tilted the plan, told only when it is big enough to notice
    focus = []
    if round(habits["pin"]) >= 1:
        focus.append({"kind": "pin", "points": round(habits["pin"])})
    if any(i in nats for i in lessons):
        focus.append({"kind": "abroad", "share": round(habits["abroad"] * 100)})
    areas = [name for name, factor in habits["areas"].items() if factor >= NOTABLE]
    focus += [{"kind": name} for name in areas]
    regions = sorted((n for n, factor in habits["regions"].items() if factor >= NOTABLE), key=lambda n: -habits["regions"][n])
    if regions:
        focus.append({"kind": "regions", "names": ", ".join(regions[:3])})
    if round(habits["cut"] * 100) < round(diagnosis.FULL_CUT * 100):
        focus.append({"kind": "miss"})

    return {
        "goal": goal,
        "cut": round(habits["cut"] * 100),
        "focus": focus,
        "reached": reached >= goal - 0.5,
        "steps": steps,
        "lessons": single,
        "partly": partly,
        "map": hedges,
    }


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
    names = await _names(ctx)
    name = names.get(code)
    rounds = await load_rounds(ctx.db_adapter, match_type, move_type, _parse_time_limit(time_limit))
    mine = [r for r in rounds if name and (r.get("real_geo") or {}).get("country") == name][-ROUNDS:]
    if not mine:
        raise LocalizedHTTPException(422, "coach_no_rounds")
    scores = [dist_to_score(r["distance_km"]) for r in mine]
    if not SNAPSHOT_FILE.is_file():
        raise LocalizedHTTPException(409, "coverage_missing")
    average = sum(scores) / len(scores)
    result = await _heavy(_plan, code, name, average, ctx.local_geo, default_label, mine, rounds, names)
    del result["lessons"]
    return result | {"average": round(average), "rounds": len(scores)}


async def _names(ctx) -> dict:
    """Country code -> name, as the rounds use it."""
    rows = await ctx.db_adapter.fetch_rows("SELECT code, name FROM country")
    return {r["code"].upper(): r["name"] for r in rows}


class CoachSettings(BaseModel):
    per_day: int = Field(ge=1, le=10)


@router.get("/coach/settings")
async def coach_settings():
    return {"per_day": coach_week.per_day()}


@router.put("/coach/settings")
async def put_coach_settings(body: CoachSettings):
    prefs.update(coach_rules_per_day=body.per_day)
    return {"per_day": body.per_day}


async def _week_lessons(ctx, rounds: list, needed: int, default_label: str) -> list:
    """Lessons for a week: all those of the country most worth studying, then of the next, until enough."""
    names = await _names(ctx)
    codes = {name: code for code, name in names.items()}
    chosen = []
    for name in coach_week.rank(rounds, lambda average: coach.goal_score(average, diagnosis.FULL_CUT)):
        code = codes.get(name)
        if needed <= 0:
            break
        if not code or not _load(_cc(code)):
            continue
        code = _cc(code)
        mine = [r for r in rounds if (r.get("real_geo") or {}).get("country") == name][-ROUNDS:]
        average = sum(dist_to_score(r["distance_km"]) for r in mine) / len(mine)
        try:
            result = await _heavy(_plan, code, name, average, ctx.local_geo, default_label, mine, rounds, names)
        except LocalizedHTTPException:  # e.g. a country the coverage does not have
            continue
        lessons = [lesson | {"code": code, "country": name} for lesson in result["lessons"][:needed]]
        if lessons:
            chosen.append(lessons)
            needed -= len(lessons)
    return coach_week.mix(chosen)


@router.get("/coach/week")
async def coach_today(
    request: Request,
    match_type: str = "daily",
    move_type: str = "moving",
    time_limit: str = "180",
    default_label: str = "Otherwise",
):
    ctx = get_ctx(request)
    key = f"{match_type}|{move_type}|{time_limit}"
    async with _week_lock:  # building a week is slow: never twice at once
        size = coach_week.per_day()
        week = coach_week.load(key, size)
        if week is None:
            if not SNAPSHOT_FILE.is_file():
                raise LocalizedHTTPException(409, "coverage_missing")
            rounds = await load_rounds(ctx.db_adapter, match_type, move_type, _parse_time_limit(time_limit))
            lessons = await _week_lessons(ctx, rounds, size * coach_week.DAYS, default_label)
            week = coach_week.new(key, size, lessons)
    day = week["day"]
    return {
        "day": day + 1,
        "days": min(coach_week.DAYS, -(-len(week["lessons"]) // size)),
        "lessons": week["lessons"][day * size : (day + 1) * size],
    }


def _learned_rounds(code: str, rounds: list, coverage, source) -> list[tuple]:
    """Input of diagnosis.learned_use: the rounds whose real spot a learned clue covers."""
    marks = set(learned.load().get(code, []))
    stains = []  # (stain, the area type it is limited to)
    for clue in _regional(code):
        if not any(m == clue["id"] or m.startswith(f"{clue['id']}#") for m in marks):
            continue
        built = _clue(coverage, source, code, clue, marks)
        only = next((t.lower() for t in clue.get("tags") or [] if t in {"Urban", "Rural"}), None)
        stains += [(stain, only) for stain, _ in built.stains(_known(clue["id"], built.parts, marks))]

    out = []
    for r in rounds:
        real = source.point(code, *r["real_point"])
        here = [
            stain for stain, only in stains
            if only in (None, r["real_geo"].get("area_type")) and stain.geometry.intersects(real)
        ]
        if not here:
            continue
        stain = max(here, key=lambda s: s.precision)
        cos = np.dot(unit_vectors(*stain.point), unit_vectors(*r["real_point"]))
        best = dist_to_score(float(EARTH_KM * np.arccos(np.clip(cos, -1, 1))))
        guess = r["guess_point"]
        inside = bool(guess) and stain.geometry.intersects(source.point(code, *guess))
        out.append((dist_to_score(r["distance_km"]), best, inside))
    return out


def _learned_use(code: str, rounds: list, local) -> dict:
    coverage = coach.Coverage(_data(code), local.urban if local else None)
    return diagnosis.learned_use(_learned_rounds(code, rounds, coverage, ClueSource(local)))


@router.get("/analysis/diagnosis/{code}")
async def country_diagnosis(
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
    rounds = [r for r in rounds if row and (r.get("real_geo") or {}).get("country") == row["name"]][-ROUNDS:]
    if not rounds:
        raise LocalizedHTTPException(422, "coach_no_rounds")

    result = diagnosis.diagnose(rounds, row["name"])
    result["learned"], result["why_not"] = None, None
    if not learned.load().get(code):
        result["why_not"] = "marks"
    elif not SNAPSHOT_FILE.is_file():
        result["why_not"] = "coverage"
    else:
        result["learned"] = await _heavy(_learned_use, code, rounds, ctx.local_geo)
    return result

