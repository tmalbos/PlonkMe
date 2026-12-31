"""replay_report.py — Behavior report for one played game, built on demand from stored replays."""

import json
import logging

import httpx
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from src.analysis.replay_behavior import analyze_round, build_path, km_between, searched_polygons
from src.analysis.replay_grading import grade_phases, summarize_grades
from src.analysis.replay_facts import RoundFacts
from src.analysis.replay_look import add_looks
from src.analysis.replay_narrative import marked_timeline, render
from src.analysis.replay_savings import merge_parts, round_savings
from src.analysis.replay_stages import stage_breakdown, summarize_stages
from src.analysis.report_actions import build_actions, replay_signals
from src.analysis.scoring import NO_GUESS_KM
from src.api.deps import get_ctx
from src.explore.country_clues import learned
from src.explore.country_clues.clues import ClueSource
from src.geoguessr.client import CookieExpiredError
from src.i18n.errors import LocalizedHTTPException
from src.i18n.lang import catalog, current_lang
from src.sync.replays import ensure_replays

logger = logging.getLogger("uvicorn.error")
router = APIRouter()

# Finished reports, kept in memory for the life of the server (replays never change once saved),
# so reopening a game is instant. Oldest entry is dropped first. Restarting the server clears it.
# The "actions" are NOT cached: they depend on the clues and on how often each country appears in
# your duels, both of which change.
_CACHE: dict[tuple[str, str], dict] = {}
_CACHE_MAX = 50

_QUERY = """
    SELECT r.round_number, r.score, r.distance_km, r.steps, r.time_sec,
           r.real_latitude, r.real_longitude, r.real_country_code, rc.name AS real_country,
           r.real_state, r.real_subregion, r.real_city, r.real_area_type,
           r.guess_latitude, r.guess_longitude, r.guess_country_code, gc.name AS guess_country,
           r.guess_state, r.guess_city,
           g.time_limit_sec, g.match_type, g.move_type,
           rp.events
    FROM round r
    JOIN game g ON g.challenge_token = r.challenge_token AND g.game_id = r.game_id
    LEFT JOIN round_replay rp
           ON rp.challenge_token = r.challenge_token
          AND rp.game_id = r.game_id
          AND rp.round_number = r.round_number
    LEFT JOIN country rc ON rc.code = r.real_country_code
    LEFT JOIN country gc ON gc.code = r.guess_country_code
    WHERE g.challenge_token = $1 AND g.game_id = $2
    ORDER BY r.round_number
"""

# How often each real country shows up among the rounds of one exact game mode (for duel priorities).
_FREQ_QUERY = """
    SELECT r.real_country_code AS cc, COUNT(*) AS n
    FROM round r
    JOIN game g ON g.challenge_token = r.challenge_token AND g.game_id = r.game_id
    WHERE g.match_type = $1
      AND g.move_type = $2
      AND g.time_limit_sec IS $3
    GROUP BY r.real_country_code
"""


def _place(*parts) -> str:
    return ", ".join(dict.fromkeys(p for p in parts if p))


def _match_guess(events: list[dict], row: dict) -> list[dict]:
    """Make the replay's last pin the guess GeoGuessr scored.

    Clicks made as the time ran out may not count, and the final pin is sometimes not recorded.
    """
    if not events or row["guess_latitude"] is None:
        return events
    lat, lng = float(row["guess_latitude"]), float(row["guess_longitude"])
    pins = [i for i, e in enumerate(events) if e["type"] == "PinPosition"]
    for i in reversed(pins):
        p = events[i]["payload"]
        if km_between(p["lat"], p["lng"], lat, lng) <= 0.01:
            late = {j for j in pins if j > i}
            return [e for j, e in enumerate(events) if j not in late]
    pin = {"type": "PinPosition", "time": events[-1]["time"], "payload": {"lat": lat, "lng": lng}}
    return [*events, pin]


def _round_payload(row: dict, locate, countries_in, region_bounds) -> dict:
    events = row["events"]
    if isinstance(events, str):
        events = json.loads(events)
    events = _match_guess(events or [], row)
    real = {
        "lat": float(row["real_latitude"]),
        "lng": float(row["real_longitude"]),
        "country_code": (row["real_country_code"] or "").strip(),
        "country": row["real_country"] or "",
        "state": row["real_state"] or "",
        "subregion": row["real_subregion"] or "",
        "city": row["real_city"] or "",
        "area_type": row["real_area_type"] or "",
    }
    real["place"] = _place(real["city"], real["state"], real["country"])
    dist = float(row["distance_km"]) if row["distance_km"] is not None else NO_GUESS_KM
    limit_s = row["time_limit_sec"]
    result = {
        "score": row["score"],
        "distance_km": dist,
        "time_limit_ms": limit_s * 1000 if limit_s else None,
        "time_sec": row["time_sec"],
        "has_guess": row["guess_latitude"] is not None,
    }
    phases = analyze_round(events, real, result, locate, countries_in, region_bounds)
    # Street-view looks (stare / zoom / look around). Old replays without PanoPov/PanoZoom add nothing.
    phases = add_looks(phases, events)
    grade_phases(phases, events, real, locate)
    guess = None
    guess_facts = None
    if row["guess_latitude"] is not None:
        guess = {
            "lat": float(row["guess_latitude"]),
            "lng": float(row["guess_longitude"]),
            "place": _place(row["guess_city"], row["guess_state"], row["guess_country"]),
        }
        guess_facts = {
            "lat": guess["lat"],
            "lng": guess["lng"],
            "cc": (row["guess_country_code"] or "").strip(),
            "country": row["guess_country"] or "",
            "state": row["guess_state"] or "",
            "city": row["guess_city"] or "",
        }
    stages = stage_breakdown(events, real)
    # The stored distance is rounded to 0.1 km; with a guess, use the exact one (the UI shows meters under 1 km).
    exact_km = km_between(real["lat"], real["lng"], guess["lat"], guess["lng"]) if guess else dist
    timeline, round_lines, best_score = [], [], row["score"]
    savings = round_savings(events, stages, phases)
    if events:
        # Walking only, with the same accounting as the "could have saved" totals.
        walking = round_savings(events, stages, [p for p in phases if p["key"] != "zoom_speed"])
        facts = RoundFacts(
            events=events,
            real=real,
            guess=guess_facts,
            score=row["score"],
            final_km=exact_km if guess else None,
            locate=locate,
        )
        timeline, round_lines = marked_timeline(phases, facts, walking["parts"], savings, stages)
        best_score = facts.best_score
    # A stored time at the limit is wrong when the replay shows the guess was confirmed before it.
    time_sec = row["time_sec"]
    confirmed = next((p for p in phases if p["kind"] == "guess" and p.get("timed_out") is False), None)
    if confirmed and limit_s and (time_sec or 0) >= limit_s:
        time_sec = round(confirmed["t"] / 1000)
    return {
        "round_number": row["round_number"],
        "score": row["score"],
        "best_score": best_score,
        "distance_km": exact_km,
        "steps": row["steps"],
        "time_sec": time_sec,
        "has_replay": bool(events),
        "real": {"lat": real["lat"], "lng": real["lng"], "place": real["place"]},
        "guess": guess,
        "stages": stages,
        "timeline": timeline,
        "summary": round_lines,  # totals of the round: not moments of the timeline
        "time_saved_ms": savings["time_ms"],
        "steps_saved": savings["steps"],
        "saved_parts": savings["parts"],
        "path": build_path(events),
        "searched": searched_polygons(phases),
        # Internal: what build_actions needs. Removed before the report is sent.
        "_facts": {
            "n": row["round_number"],
            "score": row["score"],
            "dist_km": exact_km,
            "real": {**real, "cc": real["country_code"]},
            "guess": guess_facts,
            "signals": replay_signals(phases, real["country_code"], locate),
        },
    }


async def _build(ctx, request: Request, local, challenge_token: str, game_id: str) -> dict:
    rows = await ctx.db_adapter.fetch_rows(_QUERY, challenge_token, game_id)
    if not rows:
        raise LocalizedHTTPException(404, "game_missing")

    def locate(lat, lng):
        # A point just off the coast belongs to the closest land, not to an unknown country.
        try:
            for d in (0.0, 0.05, 0.15, 0.3):
                for dy, dx in ((0, 0), (d, 0), (-d, 0), (0, d), (0, -d)):
                    if admin := local.admin_at(lat + dy, lng + dx):
                        return admin
        except Exception:  # noqa: BLE001
            pass
        return None

    def countries_in(west, south, east, north):
        try:
            return local.countries_in_bbox(west, south, east, north)
        except Exception:  # noqa: BLE001
            return []

    def region_bounds(code, state):
        try:
            return local.region_bounds(code, state)
        except Exception:  # noqa: BLE001
            return None

    rounds = []
    for r in rows:
        if await request.is_disconnected():  # threads can't be killed, so stop between rounds
            raise LocalizedHTTPException(499, "request_closed")
        rounds.append(
            await run_in_threadpool(_round_payload, r, locate, countries_in, region_bounds)
        )
    facts = [r.pop("_facts") for r in rounds]
    for r in rounds:
        r["grades"] = summarize_grades(
            [
                it["grade"]
                for it in r["timeline"] + r["summary"]
                for _ in range(it["count"])
                if it["grade"]
            ]
        )
    grades = [g["grade"] for r in rounds for g in r["grades"] for _ in range(g["count"])]
    summary = {
        **summarize_stages([r["stages"] for r in rounds]),
        "grades": summarize_grades(grades),
        "score": sum(r["score"] for r in rounds),
        "best_score": sum(r["best_score"] for r in rounds),
        "time_saved_ms": sum(r["time_saved_ms"] for r in rounds),
        "steps_saved": sum(r["steps_saved"] for r in rounds),
        "saved_parts": merge_parts([r["saved_parts"] for r in rounds]),
    }
    first = rows[0]
    return {
        "report": {"summary": summary, "rounds": rounds},
        "facts": facts,
        "duel": first["match_type"] == "duel",
        "combo": (first["match_type"], first["move_type"], first["time_limit_sec"]),
    }


async def _ensure_replays(ctx, challenge_token: str, game_id: str) -> None:
    """The report needs this game's replays: get any missing one now, before the background sync."""
    client = ctx.create_geoguessr_client()
    try:
        await ensure_replays(client, ctx.db_adapter, challenge_token, game_id)
    except CookieExpiredError as e:
        raise LocalizedHTTPException(502, "expired_geoguessr_cookie") from e
    except httpx.HTTPStatusError as e:
        raise LocalizedHTTPException(
            502, "replay_fetch_failed", status=e.response.status_code
        ) from e
    finally:
        await client.aclose()


async def _actions(ctx, local, entry: dict) -> list[dict]:
    """The (at most two) things to work on. Never breaks the report if something goes wrong."""
    try:
        freq: dict[str, float] = {}
        if entry["duel"]:
            rows = await ctx.db_adapter.fetch_rows(_FREQ_QUERY, *entry["combo"])
            total = sum(r["n"] for r in rows) or 1
            freq = {(r["cc"] or "").strip(): r["n"] / total for r in rows}
        return await run_in_threadpool(
            build_actions, entry["facts"], ClueSource(local, learned.load()), entry["duel"], freq
        )
    except Exception:
        logger.exception("Could not build the report actions")
        return []


@router.get("/replay-report/{challenge_token}/{game_id}")
async def replay_report(challenge_token: str, game_id: str, request: Request):
    ctx = get_ctx(request)
    local = ctx.local_geo
    if local is None:
        raise LocalizedHTTPException(503, "geo_layers_dashboard")

    cache_key = (challenge_token, game_id)
    entry = _CACHE.get(cache_key)
    if entry is None:
        await _ensure_replays(ctx, challenge_token, game_id)
        entry = await _build(ctx, request, local, challenge_token, game_id)
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[cache_key] = entry
    msgs, lang = await catalog("replay"), current_lang()
    report = entry["report"]
    rounds = [
        {**r, **{k: render(r[k], msgs, lang) for k in ("timeline", "summary")}}
        for r in report["rounds"]
    ]
    return {**report, "rounds": rounds, "actions": await _actions(ctx, local, entry)}
