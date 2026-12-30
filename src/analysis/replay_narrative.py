"""replay_narrative.py — Layer 2: turn behavior phases into report lines.

A line is a message key and its values (`msg`), worded by the `replay` catalog in render().
What the round as a whole came to is read from one record (replay_facts.RoundFacts).

Look events carry a `view`; the UI shows it as a Street View photo when the event is selected.
"""

import re

from src.analysis.replay_behavior import km_between
from src.analysis.replay_facts import RoundFacts
from src.analysis.replay_grading import BRILLIANT_MS
from src.analysis.replay_look import STARE_DRIFT_DEG, ZOOM_IN_MIN, view_of
from src.analysis.replay_stages import is_5k
from src.analysis.scoring import dist_to_score
from src.geo.admin_terms import UNKNOWN_PLACE

POSITIVE = {"best", "excellent", "good"}
# Slow enough to count as time that could have been saved.
SAVING_GRADES = {"good", "inaccuracy", "mistake", "blunder"}
# Zoom: the place it went to is "bad" with these grades.
BAD_ZOOM_GRADES = {"inaccuracy", "miss", "mistake", "blunder"}


def _dur(ms: float) -> str:
    s = round(ms / 1000)
    return f"{s}s" if s < 60 else f"{s // 60}m {s % 60:02d}s"


def _dist(d: float) -> str:
    """Distance with its unit: meters under a km ('523 m'), then '4.2 km', then '1,234 km'."""
    m = round(d * 1000)
    if m < 1000:
        return f"{m} m"
    return f"{d:.1f} km" if d < 10 else f"{d:,.0f} km"


# Parts of a place name that are words, not names (see replay_behavior).
_PLACE_WORDS = re.compile(
    r"\b(central|northern|southern|eastern|western|a wide area around) ([A-Z][^,]*)"
)


def _precise(ms: float) -> str:
    """"12.4s", "1m 05.2s"."""
    tenths = round(ms / 100)
    if tenths < 600:
        return f"{tenths / 10:.1f}s"
    return f"{tenths // 600}m {tenths % 600 / 10:04.1f}s"


def render(timeline: list[dict], msgs: dict[str, str], lang: str) -> list[dict]:
    """Write marked_timeline's lines in the user's language (msgs: the `replay` catalog)."""

    def place(m: re.Match) -> str:
        key = "around" if m[1].startswith("a ") else m[1]
        return msgs[f"line.place_{key}"].format(name=m[2])

    def fill(msg: tuple) -> str:
        key, params = msg
        if "ms" in params:
            params = {**params, "time": _precise(params["ms"])}
        params = {
            k: _PLACE_WORDS.sub(place, v) if isinstance(v, str) else v for k, v in params.items()
        }
        return msgs[f"line.{key}"].format(**params)

    out = []
    for e in timeline:
        text = " ".join(fill(m) for m in (e["msg"], *e.get("more", ())))
        if prefix := e.get("prefix"):
            text = msgs[f"line.prefix_{prefix}"].format(line=text[0].lower() + text[1:])
        if lang == "en":
            text = _NEEDS_THE.sub(r"\1 the \2", text)
        item = {k: v for k, v in e.items() if k not in {"msg", "more", "prefix", "note_msg"}}
        note = e.get("note_msg")
        out.append({**item, "text": text, "note": fill(note) if note else ""})
    return out


def saved_ms(p: dict) -> float:
    """Time that efficient movement / zooming would have saved on this event (0 if it was fine)."""
    if p["key"] in {"run", "speed_move", "zoom_speed"} and p.get("speed_grade") in SAVING_GRADES:
        return max(0.0, p["dur_ms"] - p["expected_ms"])
    return p.get("extra_saved", 0.0)  # a zoom that carries its own speed in the sentence


def _note(p: dict) -> tuple | None:
    """An extra line for efficiency events: how much time was left on the table."""
    ms = saved_ms(p)
    if not ms:
        return None
    if p["key"] in {"run", "speed_move"}:
        return "note_fast", {"s": f"{ms / 1000:.1f}"}
    return "note_zoom", {"place": p["place"], "s": f"{ms / 1000:.1f}"}


def _prefixed(c) -> bool:
    """Does this zoom's line carry the "saw this and immediately opened the map" prefix?"""
    return bool(
        c.get("opened")
        and c.get("pre_look")
        and not (c.get("grade") == "miss" and c.get("near_pin"))
    )


def _pair_zooms(phases: list[dict]) -> None:
    """Decide which zoom events are told, from the grade of WHERE it went and HOW FAST.

    A zoom's speed is "slow" when its zoom_speed event got a badge (raw ladder worse than "good").
    Zoom lines are told only when they say something:
      good zoom                      -> told, unless it revisits a place (and does not open the map).
      bad zoom                       -> told, unless a hesitation / search line already tells it.
      no grade + fine speed          -> nothing.
    """
    speed = {p["zid"]: p for p in phases if p["key"] == "zoom_speed"}
    told = [p for p in phases if p["kind"] in {"hesitate", "scan"}]
    for p in phases:
        if p["key"] != "zoom_in":
            continue
        sp = speed.get(p["zid"])
        end_t = sp["t"] if sp else p["t"]
        grade = p.get("grade") or ""
        loc_pos = grade in POSITIVE
        loc_bad = grade in BAD_ZOOM_GRADES
        speed_bad = bool(sp) and bool(sp["grade"])
        covered = any(
            q["t"] - 1500 <= end_t and q["t"] + q.get("dur_ms", 0) >= p["t"] for q in told
        )
        hide = False
        if not speed_bad:
            if loc_pos:
                hide = bool(p.get("revisit")) and not p.get("opened")
            else:
                hide = (not loc_bad) or covered
        if hide:
            p["hide"] = True
            if sp:
                sp["hide"] = True
            continue
        if sp and (loc_bad or not speed_bad):
            # The speed has no line of its own: its saved time goes to the zoom.
            sp["hide"] = True
            p["extra_saved"] = saved_ms(sp)
    # A search right after a zoom is part of that zoom: no line of its own.
    for q in phases:
        if q["kind"] != "scan" or q["key"] != "scan_area":
            continue
        for p in phases:
            sp = speed.get(p.get("zid")) if p["key"] == "zoom_in" else None
            if sp and not p.get("hide") and -500 <= q["t"] - sp["t"] <= 3000:
                q["hide"] = True
                break


def _is_noise(p: dict, seen_scans: set) -> bool:
    """Events that say nothing worth a line."""
    if p.get("hide"):
        return True
    if p["key"] == "zoom_out":
        # A zoom out only matters when it goes wrong: the real spot leaves the view, the view lands
        # in another country, or the player is hesitating.
        return not (
            p.get("grade") or not p.get("hit") or p.get("other_country") or p.get("hesitating")
        )
    if p["key"] == "scan_regions_hit":
        return True  # searching inside the right country's few regions: the zooms already say it
    if p["kind"] == "scan" and not p.get("grade"):
        sig = (p["key"], p.get("place"))
        if sig in seen_scans:
            return True
        seen_scans.add(sig)
    return False


def mistakes(phases: list[dict]) -> list[dict]:
    """The badly graded zooms, map searches and moves: what a line may be written about.

    A zoom that enters a new country counts twice if it was the wrong one: the country, then
    the place inside it.
    """
    out: list[dict] = []
    seen_scans: set = set()
    last_country = None  # country of the last told zoom
    _pair_zooms(phases)

    def push(p, grade, saved, note, view, dt=0) -> None:
        if grade not in _ERRORS:
            return
        item = {
            "t_ms": p["t"] + dt,
            "dt": dt,
            "kind": p["kind"],
            "grade": grade,
            "note": "",
            "note_msg": note,
            "count": 1,
            "saved_ms": saved,
            "focus": p.get("focus"),  # what to show on the map when the event is clicked
            "view": view,  # Street View photo to show when the event is clicked
        }
        if "lat" in p:
            item["lat"], item["lng"] = p["lat"], p["lng"]
        out.append(item)

    for p in phases:
        if _is_noise(p, seen_scans):
            continue
        if p["kind"] not in {"zoom", "scan", "hesitate", "move"} or p["key"] == "zoom_speed":
            continue
        view = p.get("view")
        if p["key"] == "zoom_in":
            if _prefixed(p):
                view = p["pre_look"]
            country = p.get("country")
            if country and p.get("level") in {"country", "region", "city", "point"}:
                split = (
                    p["level"] != "country" and p["place"] != country and country != last_country
                )
                last_country = country
                if split:
                    if not p.get("in_real_country"):
                        push(p, "blunder", 0.0, None, view)
                    push(p, p.get("grade") or "", saved_ms(p), _note(p), None, dt=1)
                    continue
        push(p, p.get("grade") or "", saved_ms(p), _note(p), view)
    return out


# ── Marks ───────────────────────────────────────────────────────────────────
_NEEDS_THE = re.compile(
    r"\b(in|into|of|to|searching) "
    r"(United States|United Kingdom|United Arab Emirates|Netherlands|Philippines|Dominican Republic"
    r"|Czech Republic|Central African Republic|Isle of Man|Faroe Islands|Falkland Islands)\b"
)
_SEVERITY = ("blunder", "mistake", "miss", "inaccuracy")  # worst first
_ERRORS = set(_SEVERITY)
_GOOD_SCORE = 4500  # a guess worth praising for being sent without second-guessing
_NO_VERIFY_MS = 5000
_EFFICIENT = {"best", "excellent", "good"}
_SLOW_IDLE_SHARE = 0.55  # share of street view time with nothing moving that makes a slow round
_REVISIT_MS = 5_000  # less than this on already seen ground is not a mistake
_REVISIT_STEP_CAP_MS = 3_000
_VERIFY_MS = 3_000  # verifying a 5K pin for this long is worth a line
_LATE_MS = 60_000  # from here on, something found is no longer found "straight away"
_STILL_MS = 700  # a gap longer than this between inputs counts as standing still
_SAW_MS = 3_000  # zoomed on something this close to opening the map = what triggered it
_SAME_STARE_MS = 2_000  # looks this close together are the same stare
_STARE_INACCURACY_MS = 5_000  # shorter stares are told without a mark
_STARE_MISTAKE_MS = 15_000
_EXACT_SCORE = 5000
_STARE_MS = 4_000  # staring at the panorama for this long is worth a line
_CONTINUE_MS = 60_000  # time after the first pin that has to pay off
_WORTH_POINTS = 100  # what that time has to add to have been worth it
_PINPOINT_AREA_KM = 10  # the area from which pinpointing starts
_REGION_SCORE = 4000  # "the right region": roughly, what is looked at would score this
_SEARCH_MS = 30_000  # map time before reaching the right region that is too much
_PINPOINT_MS = 30_000  # time from reaching the right region to the last pin that is too long


def _around_real(p: dict, real: dict) -> bool:
    """A pin, or a zoomed-in view centered, roughly where it would score _REGION_SCORE."""
    if p["kind"] == "pin" and p.get("grade") not in _ERRORS:
        point = (p["lat"], p["lng"])
    elif p.get("level") in {"region", "city", "point"} and p.get("center"):
        point = p["center"]
    else:
        return False
    return dist_to_score(km_between(point[0], point[1], real["lat"], real["lng"])) >= _REGION_SCORE


def _in_pinpoint_area(p: dict, real: dict) -> bool:
    """A pin, or a close view's center, within _PINPOINT_AREA_KM of the real location."""
    if p["kind"] == "pin":
        point = (p["lat"], p["lng"])
    elif p.get("level") in {"city", "point"} and p.get("center"):
        point = p["center"]
    else:
        return False
    return km_between(point[0], point[1], real["lat"], real["lng"]) <= _PINPOINT_AREA_KM


def _map_time(events: list[dict], until: float) -> float:
    """How long the map had been open by `until`."""
    total, opened = 0.0, None
    for e in events:
        if e["time"] >= until:
            break
        if e["type"] == "MapDisplay":
            if e["payload"].get("isActive"):
                opened = e["time"] if opened is None else opened
            elif opened is not None:
                total, opened = total + e["time"] - opened, None
    return total + (until - opened if opened is not None else 0.0)


def _revisit_time(events: list[dict]) -> float:
    """Time spent stepping onto spots already visited (each step counts from the one before it)."""
    seen: set = set()
    total, last = 0.0, None
    for e in events:
        if e["type"] == "PanoPosition":
            spot = (e["payload"]["lat"], e["payload"]["lng"])
            if spot in seen and last is not None:
                total += min(e["time"] - last, _REVISIT_STEP_CAP_MS)
            seen.add(spot)
            last = e["time"]
    return total


def _rewalked(events: list[dict]) -> list[list]:
    """The stretches walked onto already visited spots, as lines for the map."""
    seen: set = set()
    paths: list[list] = []
    prev, going = None, False
    for e in events:
        if e["type"] != "PanoPosition":
            continue
        spot = (e["payload"]["lat"], e["payload"]["lng"])
        again = spot in seen
        if again and going:
            paths[-1].append(list(spot))
        elif again:
            paths.append([list(prev), list(spot)])
        going, prev = again, spot
        seen.add(spot)
    return paths


def _held_views(events: list[dict]) -> list[dict]:
    """Zoomed views held on one spot: the camera may wobble, but stays on the same thing."""
    held: list[dict] = []
    pano = pov = anchor = None  # anchor = (time, heading, pitch) where the current look began
    zoom, map_open = 0.0, False

    def close(until: float) -> None:
        nonlocal anchor
        if anchor and until - anchor[0] >= _STARE_MS:
            t, heading, pitch = anchor
            held.append({
                "t": t,
                "dur_ms": until - t,
                "kind": "look",
                "focus": {"points": [list(pano)]},
                "view": view_of(pano, heading, pitch, zoom_seen),
            })
        anchor = None

    zoom_seen = 0.0
    for e in events:
        k, p = e["type"], e.get("payload") or {}
        if k == "PanoPosition":
            close(e["time"])
            pano = (p["lat"], p["lng"])
        elif k == "MapDisplay":
            map_open = bool(p.get("isActive"))
            if map_open:
                close(e["time"])
        elif k == "PanoZoom":
            zoom = p["zoom"]
            if zoom < ZOOM_IN_MIN:
                close(e["time"])
        elif k == "PanoPov":
            pov = (p["heading"], p["pitch"])
            turned = anchor and (
                abs((pov[0] - anchor[1] + 180) % 360 - 180) > STARE_DRIFT_DEG
                or abs(pov[1] - anchor[2]) > STARE_DRIFT_DEG
            )
            if turned:
                close(e["time"])
        if pano and pov and zoom >= ZOOM_IN_MIN and not map_open:
            if anchor is None:
                anchor, zoom_seen = (e["time"], *pov), zoom
            zoom_seen = max(zoom_seen, zoom)
    if events:
        close(events[-1]["time"])
    return held


def _moved_away(events: list[dict], real: dict, score: int) -> bool:
    """Did an earlier pin score more than the guess?"""
    return any(
        dist_to_score(km_between(p["lat"], p["lng"], real["lat"], real["lng"])) > score
        for p in (e["payload"] for e in events if e["type"] == "PinPosition")
    )


def _idle_share(events: list[dict]) -> float:
    """Share of the street view time (map closed) in which nothing moved."""
    idle = total = 0.0
    map_open, prev = False, None
    for e in events:
        if prev is not None and not map_open:
            gap = e["time"] - prev
            total += gap
            idle += gap if gap > _STILL_MS else 0
        if e["type"] == "MapDisplay":
            map_open = bool(e["payload"].get("isActive"))
        prev = e["time"]
    return idle / total if total else 0.0


def _seen_before_map(events: list[dict], until: float) -> tuple[dict, float] | None:
    """The zoomed view the player was on when they opened the map for the line at `until`."""
    pano = pov = zoomed_at = since = seen = None
    zoom = 0.0
    for e in events:
        if e["time"] > until:
            break
        k, p = e["type"], e.get("payload") or {}
        if k == "PanoPosition":
            pano = (p["lat"], p["lng"])
        elif k == "PanoPov":
            pov = (p["heading"], p["pitch"])
        elif k == "PanoZoom":
            zoom = p["zoom"]
            if zoom >= ZOOM_IN_MIN:
                since = e["time"] if since is None else since
                zoomed_at, started = e["time"], since
            else:
                since = None
        elif k == "MapDisplay" and p.get("isActive"):
            fresh = zoomed_at is not None and e["time"] - zoomed_at <= _SAW_MS
            seen = (
                (view_of(pano, *pov, zoom), started)
                if fresh and pano and pov and until - e["time"] <= 4 * _SAW_MS
                else None
            )
    return seen


def _named(place: str, country: str) -> str:
    """A region's name as said in a line; "" when it says nothing beyond the country."""
    place = (place or "").removeprefix("a wide area around ").removesuffix(" state")
    if place.startswith("the world"):
        return ""
    return "" if not place or country in place or UNKNOWN_PLACE in place else place


def _search_lines(items: list[dict], phases: list[dict], facts: RoundFacts) -> list[dict]:
    """One line per place searched in vain and per grade: different readings stay apart."""
    real, locate = facts.real, facts.where
    in_real = {
        (p["t"], p["kind"]) for p in phases if p.get("in_real_country") or p.get("to_real")
    }
    places = {
        (p["t"], p["kind"]): p["place"]
        for p in phases
        if p["key"] == "zoom_in" and p.get("place") and UNKNOWN_PLACE not in p["place"]
    }
    lines: dict[tuple, dict] = {}
    told: dict[tuple, tuple] = {}  # (phase, where, region) -> the line's key: one zoom, one line
    for e in items:
        t = e["t_ms"] - e.get("dt", 0)
        bbox = (e.get("focus") or {}).get("bbox")
        if "lat" in e:
            a = locate(e["lat"], e["lng"])
        elif bbox:
            a = locate((bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2)
        else:
            a = None
        state = (a or {}).get("state", "")
        if (t, e["kind"]) in in_real:
            a = {"country_code": real["country_code"]}
        if not a:
            continue  # open sea: no country was being looked at
        code = a.get("country_code")
        if code != real["country_code"]:
            where = a.get("country") or code
        else:
            if e["grade"] == "miss":
                continue
            where = ""
        name = real["country"] if not where else where
        region = _named(places.get((t, e["kind"]), ""), name) or _named(state, name)
        if not where and not region:
            continue  # nothing to say which region was guessed
        # Looking at the right region is never called the wrong region.
        shown = _PLACE_WORDS.sub(r"\2", region)
        right = not where and (facts.is_real_region(shown) or facts.is_real_region(state))
        line = {**e, "count": 1, "searched": where, "region": region, "right_region": right}
        key, same = (where, e["grade"]), (t, where, region)
        if old := told.get(same):
            if _SEVERITY.index(e["grade"]) >= _SEVERITY.index(old[1]):
                continue
            lines.pop(old, None)
        told[same] = key
        lines.setdefault(key, line)
    return list(lines.values())


_FOUND = {"found_zoom", "straight", "straight_region", "found", "found_region"}
_PIN_KEYS = (
    "first_pin", "a_pin", "moved", "wrong_", "same_region", "although", "another_to_pin", "k5",
)
# Lines that tell the player has been somewhere: after one of these, a next one starts with "Then".
_GUESS_KEYS = ("regionguess", "then_regionguess", "wrong", "but_wrong", "wrong_part")
_ENDINGS = {"confirmed", "sent_right", "time_out", "no_guess"}
# Lines whose distance is where a pin was (in "moved_worse" it is how much further).
_DISTANCE_KEYS = (
    "a_pin", "first_pin", "moved_still_far", "moved", "wrong_country", "wrong_region",
    "same_region", "although",
)


def _key(e: dict) -> str:
    return e.get("msg", ("",))[0]


def _weave(items: list[dict], real: dict) -> list[dict]:
    """Write each line from what had happened before it, so the lines read as one story."""
    country_known = area_known = False
    drift = None  # the one line about leaving the right area's surroundings
    guessed = False  # a guess at the place (search or pin) has been told already
    final_pin_told_as_wrong = ("wrong_region_a", "wrong_region_a_in")
    repeats = []
    previous = ""  # key of the line before
    for e in sorted(items, key=lambda x: x["t_ms"]):
        if "searched" in e:
            where = e.pop("searched")
            region = e.pop("region", "")
            right_region = e.pop("right_region", False)
            if where:
                e["msg"] = "regionguess", {"place": f"{region}, {where}" if region else where}
            elif right_region:
                e["msg"] = "wrong_part", {"region": real["state"]}
            elif area_known:
                e["msg"] = "drifted", {}
            else:
                key = "but_wrong" if previous in {"found_zoom", "search_country"} else "wrong"
                e["msg"] = key, {"region": region}
            if not where:
                if drift:
                    drift["grade"] = min(drift["grade"], e["grade"], key=_SEVERITY.index)
                    repeats.append(e)
                else:
                    drift = e
        previous = _key(e)
        guessed = guessed or "regionguess" in previous or previous.startswith(_PIN_KEYS)
        # "Although" says where the round ended up: only the last pin can.
        if area_known and e.pop("final", False) and previous in final_pin_told_as_wrong:
            params = e["msg"][1]
            e["msg"] = ("although_in" if "state" in params else "although"), params
        country_known = country_known or e.pop("names_country", False)
        area_known = area_known or e.pop("names_area", False)
        if e.pop("arrives", False) and guessed:
            key, params = e["msg"]
            e["msg"] = key.replace("straight", "found"), params
    return sorted((x for x in items if x not in repeats), key=lambda x: x["t_ms"])


_NOT_YOU = {"then_regionguess", "but_wrong", "drifted"}  # lines that don't open with "You"


def _scores(spot: dict, real: dict) -> int:
    return dist_to_score(km_between(spot["lat"], spot["lng"], real["lat"], real["lng"]))


def _missing(lines: list[dict], summary: list[dict], facts: RoundFacts, got_5k: bool) -> list:
    """What the ending still has to add, because no line has said it."""
    guess, real = facts.guess, facts.real
    if not guess or facts.final_km is None:
        return []
    said = [(_key(e), e["msg"][1]) for e in lines + summary]
    more = []
    country = guess["country"]
    if guess["cc"] and guess["cc"] != real["country_code"] and not any(
        key.startswith(("wrong_country", "hesitated_country")) and params["country"] == country
        for key, params in said
    ):
        more.append(("end_country", {"country": country}))
    dist = _dist(facts.final_km)
    stale = False  # is the last thing said about the pin out of date?
    for key, params in said:
        if key.startswith("moved_worse"):
            stale = False  # "X further away" says where the pin ended
        elif key.startswith(_DISTANCE_KEYS):
            stale = params["dist"] != dist
    if stale and not (got_5k and any(key.startswith("k5") for key, _ in said)):
        more.append(("end_dist", {"dist": dist}))
    if any(key.startswith("wrong_region") for key, _ in said) and real["state"] and not any(
        facts.is_real_region(params.get(name, ""))
        for _, params in said
        for name in ("state", "region")
    ):
        more.append(("end_region", {"region": real["state"]}))
    return more


def marked_timeline(
    phases: list[dict], facts: RoundFacts, walking: dict, savings: dict, stages: dict | None
) -> tuple[list[dict], list[dict]]:
    """(the events worth showing, the lines about the round as a whole).

    The events are every mistake, plus one sentence per thing done well: first time on the right
    country and on the right region, a quick pinpoint, fast movement that never retraced a step,
    and confirming without second-guessing. The last one always says how the round ended.
    """
    events, real, score, locate = facts.events, facts.real, facts.score, facts.where
    summary: list[dict] = []
    guess = next((p for p in phases if p["kind"] == "guess"), None)
    bad = mistakes(phases)
    moves = [e for e in bad if e["kind"] == "move"]
    zoom_outs = {p["t"] for p in phases if p["key"] == "zoom_out"}
    near = {(p["t"], p["kind"]) for p in phases if _around_real(p, real)}
    # Zooming out is not a mistake just because the real spot left the screen.
    searches = [
        e
        for e in bad
        if e["kind"] != "move"
        and not (e["grade"] == "miss" and e["t_ms"] in zoom_outs)
        and (e["grade"] == "miss" or (e["t_ms"], e["kind"]) not in near)
    ]
    out = _search_lines(searches, phases, facts)
    spots = [
        (e["payload"]["lat"], e["payload"]["lng"]) for e in events if e["type"] == "PanoPosition"
    ]
    repeated = len(spots) - len(set(spots))
    # One line for all that could have been saved, graded by the time wasted moving.
    if savings["time_ms"] >= 100 or savings["steps"]:
        wasted = walking["repeat"]["time_ms"] + walking["slow"]["time_ms"]
        grade = ""
        if moves and round(wasted / 1000) * 1000 > _REVISIT_MS:
            grade = "blunder" if wasted > 60_000 else "mistake" if wasted >= 30_000 else "inaccuracy"
        steps = savings["steps"]
        summary.append({
            "kind": "saving",
            "grade": grade,
            "count": 1,
            "saved_ms": 0.0,
            "msg": (
                "saved" if not steps else "saved_step" if steps == 1 else "saved_steps",
                {"steps": steps, "ms": savings["time_ms"]},
            ),
            "focus": {"paths": _rewalked(events)} if moves else None,
            "view": None,
        })

    pin_events = [e for e in events if e["type"] == "PinPosition"]

    def add(p: dict, grade: str, key: str, params: dict | None = None, **told) -> None:
        item = {
            "t_ms": p["t"],
            "kind": p["kind"],
            "grade": grade,
            "msg": (key, params or {}),
            "note": "",
            "count": 1,
            "saved_ms": 0.0,
            "focus": p.get("focus"),
            "view": p.get("view"),
            **told,
        }
        if "lat" in p:
            item["lat"], item["lng"] = p["lat"], p["lng"]
        out.append(item)

    end = facts.end
    country_done = region_done = False
    found = None  # first phase around the real location
    for p in phases:
        in_country, how = False, ""
        in_region = _around_real(p, real)
        if p["kind"] == "pin":
            found = found or (p if in_region else None)
            continue  # pins get their own "You placed a pin" lines
        elif p.get("misread") and not country_done:
            if not any(e.get("searched") == p["misread"] for e in out):
                region = _named(p["misread_region"], p["misread"])
                add(p, "mistake", "", searched=p["misread"], region=region)  # worded by _weave
            continue
        elif p["key"] == "zoom_in" and p.get("level") not in {"world", "wide"}:
            in_country = bool(p.get("in_real_country"))
            how = "zoom"
        elif p["key"] == "scan_country":
            in_country, how = True, "scan"
        if in_region and found is None:
            found = p
        country, state = real["country"], real["state"]
        if in_region and not region_done:
            where = {"state": state, "country": country}
            suffix = "" if state else "_region"
            # found only after pinning, and the pin never went there
            unused = any(e["time"] < p["t"] for e in pin_events) and not any(
                _scores(e["payload"], real) >= _REGION_SCORE for e in pin_events
            )
            if unused:
                key = "later_found" if state else "later_found_region"
                add(p, "miss", key, where, names_area=True, names_country=True)
            elif country_done:
                add(p, "best", f"narrowed{suffix}", where, names_area=True)
            else:
                add(
                    p, "best", f"straight{suffix}", where,
                    arrives=True, names_area=True, names_country=True,
                )
            country_done = region_done = True
        elif in_country and not country_done:
            key = {"zoom": "found_zoom", "scan": "search_country"}[how]
            add(p, "best", key, {"country": country}, names_country=True)
            country_done = True

    if found is None and (searched := _map_time(events, end)) >= _SEARCH_MS:
        summary.append({
            "kind": "map",
            "grade": "mistake" if searched >= 2 * _SEARCH_MS else "inaccuracy",
            "count": 1,
            "saved_ms": 0.0,
            "msg": (
                "never_region",
                {"time": _dur(searched), "region": real["state"] or real["country"]},
            ),
            "focus": None,
            "view": None,
        })
    close = next((p for p in phases if _in_pinpoint_area(p, real)), None)
    last_pin = next((p for p in reversed(phases) if p["kind"] == "pin"), None)
    spots = [e for e in events if e["type"] == "PinPosition"]
    on_5k = [
        e["time"]
        for e in spots
        if is_5k(km_between(e["payload"]["lat"], e["payload"]["lng"], real["lat"], real["lng"]))
    ]
    got_5k = bool(spots) and bool(on_5k) and on_5k[-1] == spots[-1]["time"]
    took = 0.0  # from the area to the 5K pin, or to the end of the round
    if close and last_pin:
        took = (on_5k[0] if got_5k else end) - close["t"]
        if took >= _PINPOINT_MS and not got_5k:
            grade = "mistake" if took >= 2 * _PINPOINT_MS else "inaccuracy"
            # "at": the pin the line is about; it is told when that time is over
            add(
                {**last_pin, "t": end}, grade, "even_after", {"time": _dur(took)},
                at=last_pin["t"],
            )
    verified = sum(
        g["t1"] - g["t0"] for g in (stages or {}).get("segments", []) if g["stage"] == "verify"
    )
    quick = next(
        (p for p in phases if p["kind"] == "pin" and p["grade"] in {"brilliant", "great"}), None
    )
    # no time in these: the line already shows when it happened
    why = "_unmoved" if quick and quick.get("unmoved") else ""
    if got_5k and last_pin:
        on_it = {**last_pin, "t": on_5k[0]}
        short = "" if last_pin["key"] == "pin_exact" else "_off"
        grade = quick["grade"] if quick else last_pin["earned"]
        add(on_it, grade, f"k5{why}{short}", names_area=True)
        if close and took >= _PINPOINT_MS:
            grade = "mistake" if took >= 2 * _PINPOINT_MS else "inaccuracy"
            summary.append({
                "kind": "pin",
                "grade": grade,
                "count": 1,
                "saved_ms": 0.0,
                "msg": ("another_to_pin", {"time": _dur(took)}),
                "focus": on_it.get("focus"),
                "view": None,
            })
        if verified >= _VERIFY_MS:
            grade = (
                "blunder"
                if verified > 60_000
                else "mistake" if verified > 20_000 else "inaccuracy"
            )
            add({**on_it, "t": end}, grade, "verified", {"time": _dur(verified)}, at=on_5k[0])
    elif quick:
        add(quick, quick["grade"], f"k5{why}", names_area=True)

    runs = [p for p in phases if p["key"] in {"run", "speed_move"}]
    if (
        runs
        and not repeated
        and all(p.get("speed_grade") in _EFFICIENT for p in runs)
    ):
        add(runs[0], "best", "quick_moves")

    pins = [p for p in phases if p["kind"] == "pin"]
    if guess:
        end_key, grade = "confirmed", guess.get("grade") or ""
        if grade not in _ERRORS and not (got_5k and verified >= _VERIFY_MS):
            grade = ""
        if guess["key"] == "no_guess":
            end_key, grade = "no_guess", guess.get("grade") or ""
        elif guess.get("timed_out") or guess.get("ended"):
            end_key, grade = "time_out", guess.get("grade") or "inaccuracy"
        elif (
            pins
            and score >= _GOOD_SCORE
            and guess["t"] - pins[-1]["t"] <= _NO_VERIFY_MS
            and verified < _VERIFY_MS
            and not _moved_away(events, real, score)
        ):
            end_key, grade = "sent_right", "best"
        add(guess, grade, end_key, {"score": score})

    stares: list[list] = []  # [first phase, end]: one long look, even if it moved on a step
    looks = [
        p
        for p in phases
        if p["key"] in {"look_stare", "look_zoom"} and not p.get("around")
    ] + _held_views(events)
    for p in sorted(looks, key=lambda p: p["t"]):
        if p["dur_ms"] >= _STARE_MS:
            until = p["t"] + p["dur_ms"]
            if stares and p["t"] - stares[-1][1] <= _SAME_STARE_MS:
                stares[-1][1] = max(stares[-1][1], until)
            else:
                stares.append([p, until])
    for p, until in stares:
        held = until - p["t"]
        grade = (
            "mistake"
            if held > _STARE_MISTAKE_MS
            else "inaccuracy" if held >= _STARE_INACCURACY_MS else ""
        )
        add(p, grade, "stare", {"time": _dur(held)})

    # The pins: where they were, what searching after the first one brought, and how it ended.
    placed = [(p.t, p.km, p.spot) for p in facts.pins]
    if placed and pins:
        first_t, first_km, _ = placed[0]
        final_t, final_km, final_at = placed[-1]
        best_t, best_km, _ = min(placed, key=lambda x: x[1])
        # Against the round's own score, so the numbers match what GeoGuessr showed.
        lost = dist_to_score(best_km) - score if best_km < final_km else 0
        searched = _map_time(events, end) - _map_time(events, first_t)
        searching = final_km > _PINPOINT_AREA_KM and searched >= _SEARCH_MS
        near = next((x for x in placed if x[1] <= _PINPOINT_AREA_KM), None)
        unexact = bool(near) and score < _EXACT_SCORE and end - near[0] >= _PINPOINT_MS

        def at_pin(t: float, spot: list, grade: str, key: str, params: dict, **flags) -> None:
            phase = min(pins, key=lambda p: abs(p["t"] - t))
            add({**phase, "t": t, "focus": {"points": [spot]}}, grade, key, params, **flags)
            out[-1].pop("lat", None)
            out[-1].pop("lng", None)

        told = set()
        if not is_5k(first_km):
            told.add(first_t)
        told |= {best_t} if lost > 0 and not is_5k(best_km) else set()
        told |= {near[0]} if unexact else set()
        for i, (t, km, spot) in enumerate(placed):
            if t not in told:
                continue
            # this line replaces the one calling the same pin wrong
            out = [
                e
                for e in out
                if e.get("pin_line")
                or not (e["kind"] == "pin" and abs(e.get("at", e["t_ms"]) - t) <= 1000)
            ]
            more = lost > 0 or len(told) > 1
            if t != first_t and first_t in told and _dist(km) == _dist(first_km):
                continue  # it would repeat the first pin's line word for word
            phase = min(pins, key=lambda p: abs(p["t"] - t))
            admin = facts.pin_where(spot)
            code, state = admin.get("country_code"), admin.get("state")
            last = t == final_t
            params = {"dist": _dist(facts.final_km if last and facts.final_km is not None else km)}
            wrong = (
                "country"
                if code and code != real["country_code"]
                else "region" if code and dist_to_score(km) < _REGION_SCORE else ""
            )
            if t != first_t:
                closer = i and km < placed[i - 1][1]
                key = "moved_still_far" if closer and phase["earned"] in _ERRORS else "moved"
            elif not wrong:
                key = "first_pin" if more else "a_pin"
            else:
                whose = "first" if more else "a"
                key = f"wrong_{wrong}_{whose}"
                if wrong == "country":
                    params["country"] = admin.get("country")
                if wrong == "region" and state:
                    params["state"] = state
                    where = "same_region" if state == real["state"] else "wrong_region"
                    key = f"{where}_{whose}_in"
            at_pin(
                t, spot, phase["earned"], key, params, pin_line=True, final=last,
                names_area=dist_to_score(km) >= _REGION_SCORE,
                names_country=code == real["country_code"],
            )
        # A later line counts from the best pin, so that pin has to have been told.
        if lost > 0 and is_5k(best_km) and not quick and not got_5k:
            phase = min(pins, key=lambda p: abs(p["t"] - best_t))
            spot = next(s for t, _, s in placed if t == best_t)
            at_pin(best_t, spot, phase["earned"], "k5_off", {}, pin_line=True, names_area=True)
        if searching:
            at_pin(
                end,
                placed[0][2],
                "mistake" if searched >= 2 * _SEARCH_MS else "inaccuracy",
                # with the area found, it is the pin that never got there
                "searched_more" if found is None else "searched_far",
                {"time": _dur(searched)},
            )
        if unexact:
            spent = end - near[0]
            out = [e for e in out if _key(e) != "even_after"]
            at_pin(
                end,
                near[2],
                "mistake" if spent >= 2 * _PINPOINT_MS else "inaccuracy",
                "couldnt_pinpoint",
                {"time": _dur(spent)},
            )
        if lost > 0:
            further = _dist(final_km - best_km)
            one = "_one" if lost == 1 else ""
            best_at = next(spot for _, km, spot in placed if km == best_km)
            now = facts.pin_where(final_at)
            left = (
                now.get("country_code") not in {None, real["country_code"]}
                and now.get("country_code") != (locate(*best_at) or {}).get("country_code")
            )
            at_pin(
                final_t,
                final_at,
                "miss",
                f"hesitated_country{one}" if left else f"moved_worse{one}",
                {"country": now.get("country"), "dist": further, "points": lost},
            )

    # a round as short as a brilliant pin was not played slowly
    if end - events[0]["time"] >= BRILLIANT_MS and _idle_share(events) >= _SLOW_IDLE_SHARE:
        add(
            phases[0],
            "mistake",
            "slowly",
        )

    out = _weave(out, real)
    for e in out:
        if _key(e).startswith(("narrowed", "straight", "found_region")) or _key(e) == "found":
            if seen_at := _seen_before_map(events, e["t_ms"]):
                e["unshifted"] = (e["view"], e["t_ms"])
                e["prefix"] = "as_soon"
                e["view"], e["t_ms"] = seen_at

    # "Straight to" and "finally" depend on how far into the round it was.
    for e in out:
        late = e["t_ms"] - events[0]["time"] >= _LATE_MS
        if late and _key(e).startswith(("found", "straight")) and _key(e) != "found_zoom":
            key, params = e["msg"]
            key = (
                key.replace("found", "finally_found")
                if key.startswith("found")
                else key.replace("straight", "found")
            )
            e["msg"] = key, params

    # Sentences about a zoom that came right after a look at the panorama say so.
    seen = {p["t"]: p for p in phases if p["key"] == "zoom_in" and _prefixed(p)}
    for e in out:
        p = seen.get(e["t_ms"]) if e["kind"] == "zoom" else None
        if p:
            if not e.get("prefix") and _key(e) not in _NOT_YOU:
                e["prefix"] = "after_seeing"
            e["view"], e["t_ms"] = p["pre_look"], p["pre_look_t"]

    # Narrowing down can't be told before finding the country: keep its own moment then.
    found_at = next(
        (e["t_ms"] for e in out if _key(e) in _FOUND),
        None,
    )
    for e in out:
        e.pop("dt", None)
        e.pop("pin_line", None)
        e.pop("final", None)
        e.pop("at", None)
        before = e.pop("unshifted", None)
        if before and found_at is not None and "narrowed" in _key(e) and e["t_ms"] < found_at:
            e["view"], e["t_ms"] = before
            del e["prefix"]

    # The line that ends the round goes last.
    out.sort(key=lambda e: (_key(e) in _ENDINGS, e["t_ms"]))
    guessed = False  # "Then" needs something before it, in the order the lines are read
    for e in out:
        if guessed and _key(e) == "regionguess":
            e["msg"] = "then_regionguess", e["msg"][1]
            if e.get("prefix") == "after_seeing":
                del e["prefix"]
        guessed = guessed or _key(e) in _GUESS_KEYS or _key(e).startswith(_PIN_KEYS)
    # A big region can be reached by name and still be far off: then it is the spot that was missed.
    if facts.is_real_region((facts.guess or {}).get("state", "")) or any(
        _key(e) == "wrong_part" or _key(e).startswith("same_region") for e in out
    ):
        for e in out + summary:
            key = {"never_region": "never_close", "searched_more": "searched_far"}.get(_key(e))
            if key:
                e["msg"] = key, e["msg"][1]
    if facts.pins and facts.final_km is not None:
        best = min(facts.pins, key=lambda p: p.km)
        gain = dist_to_score(best.km) - dist_to_score(facts.final_km)
        if gain > 0:  # what the best pin of the round would have scored
            phase = min(
                (p for p in phases if p["kind"] == "pin"),
                key=lambda p: abs(p["t"] - best.t),
                default={},
            )
            summary.append({
                "kind": "pin",
                "grade": "",
                "count": 1,
                "saved_ms": 0.0,
                "msg": ("best_pin", {"score": 5000 if is_5k(best.km) else min(5000, score + gain)}),
                "focus": phase.get("focus"),
                "view": None,
            })
    if out and _key(out[-1]) in _ENDINGS and (more := _missing(out, summary, facts, got_5k)):
        out[-1]["more"] = more
    return out, summary
