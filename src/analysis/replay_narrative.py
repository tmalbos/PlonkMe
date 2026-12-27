"""replay_narrative.py — Layer 2: turn behavior phases into report sentences.

One template per phase key. A value is either a format string or a function of the phase
(for sentences that change with the facts or the grade). To add variety later, make a value a
list of templates and pick one (seed the choice by game + round so a report doesn't change on reload).

Look events carry a `view`; the UI shows it as a Street View photo when the event is selected.
"""

import re

from src.analysis.replay_behavior import km_between
from src.analysis.replay_grading import BRILLIANT_MS
from src.analysis.replay_look import STARE_DRIFT_DEG, ZOOM_IN_MIN, view_of
from src.analysis.replay_stages import is_5k
from src.analysis.scoring import dist_to_score
from src.geo.admin_terms import UNKNOWN_PLACE

# Adverbs by speed grade (phase["speed_grade"], the raw efficiency ladder from
# replay_grading.ratio_grade). The badge shown next to the sentence is softer and lives in phase["grade"].
MOVE_ADVERB = {
    "best": "efficiently",
    "excellent": "",
    "good": "slowly",
    "inaccuracy": "sluggishly",
    "mistake": "very slowly",
    "blunder": "painfully slowly",
}
ZOOM_ADVERB = {
    "best": "",
    "excellent": "",
    "good": "slowly",
    "inaccuracy": "hesitantly",
    "mistake": "very slowly",
    "blunder": "agonizingly slowly",
}
# Adverbs that go BEFORE the verb ("slowly moved", "efficiently moved"). Any other adverb
# ("very slowly", "painfully slowly"...) goes right after the verb ("moved painfully slowly").
PRE_ADVERBS = {"slowly", "efficiently", "hesitantly", "sluggishly"}
POSITIVE = {"best", "excellent", "good"}
# "...but the real spot was in X" is only repeated after this much time or this many told events.
REAL_SPOT_GAP_MS = 60_000
REAL_SPOT_GAP_EVENTS = 20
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


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _secs(ms: float) -> str:
    return f"{int(ms // 1000):,}"


def _steps(n: int) -> str:
    return "one step" if n == 1 else f"{n} steps"


def _with(adverb: str) -> str:
    return f" {adverb}" if adverb else ""


def _or(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _verb(verb: str, adverb: str) -> tuple[str, str]:
    """(verb with a leading adverb, text to put after the verb): 'slowly moved' / 'moved very slowly'."""
    if adverb in PRE_ADVERBS:
        return f"{adverb} {verb}", ""
    return verb, _with(adverb)


# ── Start ───────────────────────────────────────────────────────────────────
def _start(c) -> str:
    country = c.get("country") or UNKNOWN_PLACE
    if c.get("area") == "urban":
        head = f"The round starts in urban {country}"
        return f"{head}, inside of {c['admin']}" if c.get("admin") else head
    if c.get("area") == "rural":
        head = f"The round starts in rural {country}"
        return f"{head}, around {c['around']}" if c.get("around") else head
    return f"The round starts in {c['place']}"


# ── Movement ────────────────────────────────────────────────────────────────
def _move(c) -> str:
    head = "You closed the map and" if c.get("after_close") else "You"
    tail = " while opening the map" if c.get("while_open") else ""
    if c.get("back"):
        return f"{head} moved back {c['direction']} one step{tail}"
    return f"{head} advanced one step in the {c['direction']} direction{tail}"


def _run(c) -> str:
    # Short runs (1-2 steps, key "short_run") have no speed grade, so no adverb.
    verb, after = _verb(
        "started heading" if c.get("started") else "moved",
        MOVE_ADVERB.get(c.get("speed_grade"), ""),
    )
    return f"You {verb}{after} {c['direction']} for {c['steps']} steps"


def _erratic(c) -> str:
    tail = ", just to return to the same one you started out at" if c.get("loop") else ""
    return f"You moved erratically to {c['wasteful']} positions you've already been{tail}"


def _return_start(c) -> str:
    n = c["visit"]
    if n <= 2:
        return "You went back to spawn"
    return f"You went back to spawn once more ({_ordinal(n)} visit)"


# ── Street view looking ─────────────────────────────────────────────────────
def _look_stare(c) -> str:
    return f"You stared at this for {_dur(c['dur_ms'])}"


def _look_zoom(c) -> str:
    text = f"You zoomed into this for {_dur(c['dur_ms'])}"
    if c.get("around"):
        text += " while looking around at your surroundings"
    return text


def _look_sweep(c) -> str:
    return {
        "quick": "You took a quick glance at your surroundings",
        "normal": "You looked around your surroundings",
        "patient": "You patiently looked around your surroundings",
        "really_patient": "You really patiently looked around your surroundings",
    }[c["tier"]]


# ── Map ─────────────────────────────────────────────────────────────────────
def _quick_map(c) -> str:
    if c["zoom_dir"]:
        return f"You opened the map and closed it only doing a little bit of a zoom {c['zoom_dir']}"
    return "You opened and closed the map without really doing anything"


def _prefixed(c) -> bool:
    """Does this zoom sentence carry the "saw this and immediately opened the map" prefix?"""
    return bool(
        c.get("opened")
        and c.get("pre_look")
        and not (c.get("grade") == "miss" and c.get("near_pin"))
    )


def _zoom_country(c) -> str:
    """First line of a zoom that enters a new country: only the country."""
    if _prefixed(c):
        head = "You saw this and immediately opened the map, then"
    elif c.get("opened"):
        head = "You opened the map and"
    else:
        head = "You"
    verb, after = _verb(
        "zoomed back" if c.get("country_seen") else "zoomed", c.get("speed_adverb", "")
    )
    return f"{head} {verb}{after} into {c['split_country']}"


def _zoom_in(c) -> str:
    text = _zoom_in_core(c)
    if c.get("search_tail"):
        text += f", and ended up searching inside of it for {c['search_tail']}"
    return text


def _zoom_in_core(c) -> str:
    """WHERE the zoom went. The speed adverb is merged in here unless the speed has its own line."""
    place, level = c["place"], c.get("level")
    world = level == "world"
    verb, after = _verb(
        "zoomed out"
        if world
        else "zoomed back"
        if c.get("revisit")
        else ("zoomed further" if c.get("further") else "zoomed"),
        c.get("speed_adverb", ""),
    )
    if _prefixed(c):
        head = "You saw this and immediately opened the map, then"
    elif c.get("opened"):
        head = "You opened the map and"
    else:
        head = "You"
    base = f"{head} {verb}{after} {'to' if world else 'into'} {place}"
    if c.get("grade") == "miss":
        if c.get("near_pin"):
            return (
                "You zoomed a little bit more around your current pin position, "
                "putting the real location out of view"
            )
        return f"{base}, putting the real location out of view"
    if c.get("hit") and c.get("in_real_country", True) and not c.get("opened"):
        if level == "country":
            return f"You zoomed straight into {place}, the country of the real location"
        if level == "region":
            if not c.get("in_real_region"):
                return f"You zoomed into {place}, an area that includes the real location"
            named = "" if place.startswith("the ") else f", {place}"
            return f"You zoomed further into the region of the real location{named}"
        if level in {"city", "point"}:
            return (
                "You found the correct close area at which the real location is, and zoomed into it"
            )
    return base


def _zoom_speed(c) -> str:
    """HOW FAST the zoom was. Only told (on its own line, badge = inaccuracy) when it was slow."""
    return f"You zoomed {ZOOM_ADVERB.get(c['speed_grade']) or 'slowly'}"


def _zoom_out(c) -> str:
    if c["place"] == UNKNOWN_PLACE or c["place"].startswith(("a wide", "the world")):
        return "You zoomed back to a wide area"
    return f"You zoomed out to {c['place']}"


def _stare(c) -> str:
    place, secs = c["place"], _secs(c["dur_ms"])
    return {
        "": f"You spent {secs} seconds looking at {place}",
        "good": f"You lingered on {place} for {secs} seconds",
        "inaccuracy": f"You stared at {place} for {secs} solid seconds",
        "mistake": f"You stared at {place} for a long {secs} seconds",
        "blunder": f"You froze on {place} for {secs} seconds",
    }[c["grade"] if c["grade"] in {"good", "inaccuracy", "mistake", "blunder"} else ""]


def _hesitate(c) -> str:
    if c["first"]:
        return (
            f"You started hesitating about whether this was {_or([c['prev'], c['name']])}, "
            f"making you change your focus to {c['name']}"
        )
    if c["back"]:
        return f"You started hesitating again and zoomed back to {c['name']}"
    return (
        f"You started hesitating again about whether this was {_or(c['others'])}, "
        f"making you change your focus to {c['name']}"
    )


def _regions(parts: str) -> str:
    """'central' -> 'central region'; 'northern and central' -> 'northern and central regions'."""
    return f"{parts} regions" if (" and " in parts or "," in parts) else f"{parts} region"


def _scan_miss(c) -> str:
    text = f"You started searching inside {c['place']}"
    if c.get("say_real", True):
        text += f", but the real spot was in {c['real_place']}"
    return text


def _scan_country(c) -> str:
    if c["key"] == "scan_country":
        if c.get("parts"):
            return (
                f"You seemed to know you were in {c['place']}, but searched around its "
                f"{_regions(c['parts'])} for {c['dur']} without a clear one in mind"
            )
        return (
            f"You seemed to know you were in {c['place']}, but scanned across "
            f"{c['n_regions']} of its regions without a clear one in mind"
        )
    if c.get("parts"):
        return (
            f"You zoomed further into {c['place']} and started searching around its "
            f"{_regions(c['parts'])} for {c['dur']}"
        )
    return (
        f"You zoomed further into {c['place']} and started searching across "
        f"{c['n_regions']} of its regions for {c['dur']}"
    )


def _align(c) -> str:
    where = " at spawn" if c.get("at_spawn") else ""
    nth, closed = c.get("nth", 1), c.get("after_close")
    if nth == 1:
        if closed:
            text = f"You closed the map in order to align the road{where}"
        elif c["key"] in {"align_city", "align_region"} and c.get("repeat_ident"):
            text = "You tried aligning the current road"
        elif c["key"] == "align_city":
            text = f"You identified this was {c['place']} and started trying to align the road"
        elif c["key"] == "align_region":
            text = f"You had narrowed it down to {c['place']} and started aligning the road"
        else:
            text = f"You aligned the road{where}"
    else:
        again = "yet once again" if nth == 2 else f"yet again (attempt {nth})"
        lead = "You closed the map and tried" if closed else "You tried"
        text = f"{lead} aligning the road{where} {again}"
    return text + (" and opened the map" if c.get("then_open") else "")


# ── Pins ────────────────────────────────────────────────────────────────────
_PIN_CLASS = {
    "pin_right_region": "near the real spot",
    "pin_wrong_region": "outside the real area",
    "pin_wrong_country": "the wrong country",
    "pin_off": "",
}


def _pin(c) -> str:
    key, prev = c["key"], c.get("prev_dist_km")
    moved = prev is not None
    if key == "pin_exact":
        return (
            "You moved your pin to the exact spot"
            if moved
            else f"You put a pin on the exact spot, in {c['place']}"
        )
    if key == "pin_5k":
        head = "You moved your pin to" if moved else "You put a pin on"
        return f"{head} the 5K area, although not precisely on the exact spot"
    km, place, cls = _dist(c["dist_km"]), c["place"], _PIN_CLASS[key]
    miss = ", missing the real location" if c.get("grade") == "miss" else ""
    # Close pin (right region by distance) that sits across an admin line or a border.
    wrong_side = {
        "admin": f"the wrong {c.get('term', 'region')}",
        "country": "the wrong country",
    }.get(c.get("diff", ""))
    if not moved:
        if key == "pin_right_region" and wrong_side:
            text = f"You placed a pin in {place}, {km} from the real spot and in {wrong_side}"
        elif key == "pin_right_region":
            text = f"You placed a pin in {place}, {km} from the real spot"
        elif cls:
            text = f"You placed a pin in {place}, {cls}, {km} off"
        else:
            text = f"You placed a pin near {place}, {km} from the real spot"
        return text + miss
    diff = abs(prev - c["dist_km"])
    if c["dist_km"] < prev - 0.05:
        rel = f"{_dist(diff)} closer than your previous pin, but still {km} off from the real location"
    elif c["dist_km"] > prev + 0.05:
        rel = f"{_dist(diff)} further than your previous pin, now {km} off from the real location"
    else:
        rel = f"about as far as your previous pin, {km} off from the real location"
    cls_part = f", {cls}" if cls and key != "pin_right_region" else ""
    extra = f", and in {wrong_side}" if key == "pin_right_region" and wrong_side else ""
    return f"You placed a pin in {place}{cls_part}, {rel}{extra}{miss}"


def _guess(c) -> str:
    if c.get("ended"):
        return f"The round ended on your pin: {c['score']} points"
    if c.get("timed_out"):
        return f"Time ran out: {c['score']} points"
    return f"You confirmed your guess: {c['score']} points."


TEXT = {
    "start": _start,
    "move": _move,
    "run": _run,
    "short_run": _run,
    "speed_move": "You speed-moved {steps} steps {direction}",
    "verify_move": lambda c: (
        f"You moved {_steps(c['steps'])} {c['direction']} in order to validate your guess"
    ),
    "erratic": _erratic,
    "move_revisit": "You went back to a position you had already been to",
    "return_start": _return_start,
    "pause": "You stopped to look for clues for {dur}",
    "look_stare": _look_stare,
    "look_zoom": _look_zoom,
    "look_sweep": _look_sweep,
    "look_open": "You saw this and immediately opened the map",
    "map_open": "You opened the map for {dur}",
    "map_close": "You closed the map",
    "quick_map": _quick_map,
    "zoom_in": _zoom_in,
    "zoom_speed": _zoom_speed,
    "zoom_out": _zoom_out,
    "stare": _stare,
    "hesitate": _hesitate,
    "scan_country": _scan_country,
    "scan_country_wrong": _scan_country,
    "scan_regions_hit": "You started searching inside {place}, which included the right region",
    "scan_regions_miss": _scan_miss,
    "scan_area": "You scanned the map around {place}",
    "align": _align,
    "align_city": _align,
    "align_region": _align,
    "pin_exact": _pin,
    "pin_5k": _pin,
    "pin_right_region": _pin,
    "pin_wrong_region": _pin,
    "pin_wrong_country": _pin,
    "pin_off": _pin,
    "verify_exact": "You had pinned the exact spot, but spent {dur} verifying it before confirming",
    "verify_other": "After pinning, you went back to street view for {dur} before confirming",
    "guess": _guess,
    "no_guess": "The round ended without a guess",
}


# Parts of a place name that are words, not names (see replay_behavior).
_PLACE_WORDS = re.compile(
    r"\b(central|northern|southern|eastern|western|a wide area around) ([A-Z][^,]*)"
)


def render(timeline: list[dict], msgs: dict[str, str], lang: str) -> list[dict]:
    """Write marked_timeline's lines in the user's language (msgs: the `replay` catalog)."""

    def place(m: re.Match) -> str:
        key = "around" if m[1].startswith("a ") else m[1]
        return msgs[f"line.place_{key}"].format(name=m[2])

    def fill(msg: tuple) -> str:
        key, params = msg
        params = {
            k: _PLACE_WORDS.sub(place, v) if isinstance(v, str) else v for k, v in params.items()
        }
        return msgs[f"line.{key}"].format(**params)

    out = []
    for e in timeline:
        text = fill(e["msg"])
        if prefix := e.get("prefix"):
            text = msgs[f"line.prefix_{prefix}"].format(line=text[0].lower() + text[1:])
        if lang == "en":
            text = _NEEDS_THE.sub(r"\1 the \2", text)
        item = {k: v for k, v in e.items() if k not in {"msg", "prefix", "note_msg"}}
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


def _text(p: dict, ctx: dict) -> str:
    template = TEXT[p["key"]]
    text = template(ctx) if callable(template) else template.format(**ctx)
    if p["kind"] in {"zoom", "scan"} and p["grade"] == "miss" and "out of view" not in text:
        text += ", leaving the real location out of view"
    return text


def _pair_zooms(phases: list[dict]) -> None:
    """Decide which zoom events are told and how, from the grade of WHERE it went and HOW FAST.

    A zoom's speed is "slow" when its zoom_speed event got a badge (raw ladder worse than "good").

      slow speed, zoom place not bad -> two lines: the zoom, then "Although you did it X" (own badge).
      slow speed, bad zoom place     -> one line, speed adverb inside the sentence.
      fine speed (any)               -> one line, the adverb (if any) merged into the zoom sentence;
                                        no separate speed line, ever.
    Zoom lines themselves are told only when they say something:
      good zoom                      -> told, unless it revisits a place (and does not open the map).
      bad zoom                       -> told, unless a hesitation / search line already tells it.
      no grade + fine speed          -> nothing.
    An unknown-country search that follows the zoom is folded into the zoom line.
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
            # The speed has no line of its own: fold its adverb (and saved time) into the zoom.
            sp["hide"] = True
            p["speed_adverb"] = ZOOM_ADVERB.get(sp["speed_grade"], "")
            p["extra_saved"] = saved_ms(sp)
    # "...zoomed into Unknown_Country, and ended up searching inside of it for 8s"
    for q in phases:
        if q["kind"] != "scan" or q["key"] != "scan_area":
            continue
        for p in phases:
            sp = speed.get(p.get("zid")) if p["key"] == "zoom_in" else None
            if sp and not p.get("hide") and -500 <= q["t"] - sp["t"] <= 3000:
                p["search_tail"] = _dur(q.get("dur_ms", 0))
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


def narrate(phases: list[dict]) -> list[dict]:
    """Phases -> [{t_ms, kind, grade, text, note, count, saved_ms, focus, view, lat?, lng?}]. Identical neighbours are merged (count).

    `note` is extra info for the UI to show on hover only (how much time was left on the table).
    `saved_ms` is the time efficient movement / zooming would have saved on that event.
    A zoom that enters a new country is told as two events: the country (best / blunder), then
    "zoomed further into" the place inside it.
    """
    out: list[dict] = []
    seen_scans: set = set()
    seen_countries: set = set()
    idents: set = set()
    last_country = None  # country of the last told zoom
    last_real_spot = None  # (t_ms, number of events told by then)
    _pair_zooms(phases)
    # A told zoom that carries the "saw this and immediately opened the map" prefix replaces the standalone line.
    absorbed = {
        p["pre_look_t"]
        for p in phases
        if p["key"] == "zoom_in" and not p.get("hide") and _prefixed(p)
    }
    for p in phases:
        if p["key"] == "look_open" and p["open_t"] in absorbed:
            p["hide"] = True

    def push(p, text, grade, saved, note, view, dt=0) -> None:
        if (
            out
            and out[-1]["kind"] == p["kind"]
            and out[-1]["text"] == text
            and out[-1]["grade"] == grade
        ):
            out[-1]["count"] += 1
            out[-1]["saved_ms"] += saved
            return
        item = {
            "t_ms": p["t"] + dt,
            "dt": dt,
            "kind": p["kind"],
            "grade": grade,
            "text": text,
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
        ctx = {**p, "dur": _dur(p.get("dur_ms", 0)), "km": _dist(p.get("dist_km", 0))}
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
                    push(
                        p,
                        _zoom_country(
                            {
                                **ctx,
                                "split_country": country,
                                "country_seen": country in seen_countries,
                            }
                        ),
                        "best" if p.get("in_real_country") else "blunder",
                        0.0,
                        None,
                        view,
                    )
                    ctx = {
                        **ctx,
                        "opened": False,
                        "pre_look": None,
                        "speed_adverb": "",
                        "further": True,
                    }
                    view = None
                    seen_countries.add(country)
                    push(p, _text(p, ctx), p.get("grade") or "", saved_ms(p), _note(p), view, dt=1)
                    continue
                seen_countries.add(country)
        elif p["key"] == "scan_regions_miss":
            say = (
                last_real_spot is None
                or p["t"] - last_real_spot[0] >= REAL_SPOT_GAP_MS
                or len(out) - last_real_spot[1] >= REAL_SPOT_GAP_EVENTS
            )
            ctx["say_real"] = say
            if say:
                last_real_spot = (p["t"], len(out))
        elif p["key"] in {"align_city", "align_region"}:
            ctx["repeat_ident"] = p["place"] in idents
            idents.add(p["place"])
        push(p, _text(p, ctx), p.get("grade") or "", saved_ms(p), _note(p), view)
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


def _pin_msg(p: dict, real: dict, locate) -> tuple:
    d = p["dist_km"]
    code = (locate(p["lat"], p["lng"]) or {}).get("country_code")
    if code and code != real["country_code"]:
        return "pinned_wrong_country", {"dist": _dist(d)}
    if p["key"] == "pin_wrong_region":
        return "pinned_wrong_region", {"country": real["country"], "dist": _dist(d)}
    return "pin_missed", {"dist": _dist(d)}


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


def _split_searches(items: list[dict], phases: list[dict]) -> tuple[list[dict], list[dict]]:
    """(mistakes told one by one, looking-in-the-wrong-place mistakes to be summed up)."""
    closer = {
        p["t"]
        for p in phases
        if p["kind"] == "pin" and p.get("prev_dist_km") is not None
    }
    zoom_outs = {p["t"] for p in phases if p["key"] == "zoom_out"}
    alone, searches = [], []
    for e in items:
        if e["kind"] in {"zoom", "scan", "hesitate"}:
            # Zooming out is not a mistake just because the real spot left the screen.
            if not (e["grade"] == "miss" and e["t_ms"] in zoom_outs):
                searches.append(e)
        elif not (e["kind"] == "pin" and e["t_ms"] in closer):  # a pin that improved isn't one
            alone.append(e)
    return alone, searches


def _named(place: str, country: str) -> str:
    """A region's name as said in a line; "" when it says nothing beyond the country."""
    place = (place or "").removeprefix("a wide area around ").removesuffix(" state")
    if place.startswith("the world"):
        return ""
    return "" if not place or country in place or UNKNOWN_PLACE in place else place


def _search_lines(items: list[dict], phases: list[dict], real: dict, locate) -> list[dict]:
    """One line per place searched in vain and per grade: different readings stay apart."""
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
        line = {**e, "count": 1, "searched": where, "region": region}
        key, same = (where, e["grade"]), (t, where, region)
        if old := told.get(same):
            if _SEVERITY.index(e["grade"]) >= _SEVERITY.index(old[1]):
                continue
            lines.pop(old, None)
        told[same] = key
        lines.setdefault(key, line)
    return list(lines.values())


_FOUND = {"found_zoom", "straight", "straight_region", "found", "found_region"}
_PIN_KEYS = ("first_pin", "a_pin", "moved_worse", "wrong_", "same_region", "another_to_pin")


def _key(e: dict) -> str:
    return e.get("msg", ("",))[0]


def _weave(items: list[dict], real: dict) -> list[dict]:
    """Write each line from what had happened before it, so the lines read as one story."""
    country_known = area_known = False
    drift = None  # the one line about leaving the right area's surroundings
    guessed = False  # a guess at the place (search or pin) has been told already
    repeats = []
    previous = ""  # key of the line before
    for e in sorted(items, key=lambda x: x["t_ms"]):
        if "searched" in e:
            where = e.pop("searched")
            region = e.pop("region", "")
            if where:
                key = "then_regionguess" if country_known or guessed else "regionguess"
                e["msg"] = key, {"place": f"{region}, {where}" if region else where}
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
        if area_known and previous in {"wrong_region_a", "wrong_region_a_in"}:
            params = e["msg"][1]
            e["msg"] = ("although_in" if "state" in params else "although"), params
        country_known = country_known or e.pop("names_country", False)
        area_known = area_known or e.pop("names_area", False)
        if e.pop("arrives", False) and guessed:
            key, params = e["msg"]
            e["msg"] = key.replace("straight", "found"), params
    lines = sorted((x for x in items if x not in repeats), key=lambda x: x["t_ms"])
    told = [x for x in lines if _key(x) != "slowly"]
    if told and _key(told[0]).startswith("wasted"):
        told[0]["prefix"] = "while_looking"
    return lines


_NOT_YOU = {"then_regionguess", "but_wrong", "drifted"}  # lines that don't open with "You"


def _scores(spot: dict, real: dict) -> int:
    return dist_to_score(km_between(spot["lat"], spot["lng"], real["lat"], real["lng"]))


def _takeaway(events, real, locate, score, walking, guess) -> tuple | None:
    """The one thing that cost the most in this round, if it is clear enough to say."""
    pins = [e["payload"] for e in events if e["type"] == "PinPosition"]
    if not pins or score >= 4990:
        return None
    lost = max(_scores(p, real) for p in pins) - score
    if lost >= 100:
        return "takeaway_moved", {"points": lost}
    code = (locate(pins[-1]["lat"], pins[-1]["lng"]) or {}).get("country_code")
    if score < _REGION_SCORE and code:
        return ("takeaway_country" if code != real["country_code"] else "takeaway_region"), {}
    wasted = walking["repeat"]["time_ms"] + walking["slow"]["time_ms"]
    timed_out = guess.get("timed_out") or guess.get("ended")
    if score < _GOOD_SCORE and timed_out and wasted >= 30_000:
        return "takeaway_walking", {"time": _dur(wasted)}
    return None


def marked_timeline(
    timeline: list[dict], phases: list[dict], events: list[dict], real: dict, locate, score: int,
    walking: dict,
    stages: dict | None,
) -> list[dict]:
    """The events worth showing: every mistake, plus one sentence per thing done well.

    Things done well: first time on the right country and on the right region, a quick pinpoint,
    fast movement that never retraced a step, and confirming without second-guessing.
    """
    bad = [e for e in timeline if e["grade"] in _ERRORS and e["kind"] not in {"map", "guess", "stare"}]
    guess = next((p for p in phases if p["kind"] == "guess"), None)
    bad += [e for e in timeline if e["kind"] == "guess" and e["grade"] in _ERRORS]
    slow_zoom_texts = {_zoom_speed(p) for p in phases if p["key"] == "zoom_speed"}
    moves = [e for e in bad if e["kind"] == "move"]
    zooms = [e for e in bad if e["text"] in slow_zoom_texts]
    rest = [e for e in bad if e not in moves and e not in zooms]
    out, searches = _split_searches(rest, phases)
    near = {(p["t"], p["kind"]) for p in phases if _around_real(p, real)}
    searches = [e for e in searches if e["grade"] == "miss" or (e["t_ms"], e["kind"]) not in near]
    out += _search_lines(searches, phases, real, locate)
    spots = [
        (e["payload"]["lat"], e["payload"]["lng"]) for e in events if e["type"] == "PanoPosition"
    ]
    steps = len(spots) - 1
    repeated = len(spots) - len(set(spots))
    if moves:  # one line for all the wasted movement, slow or over the same ground
        wasted = walking["repeat"]["time_ms"] + walking["slow"]["time_ms"]
        wasted_steps = walking["repeat"]["steps"]
        key = "wasted" if not wasted_steps else "wasted_step" if wasted_steps == 1 else "wasted_steps"
        worst = min(moves, key=lambda e: _SEVERITY.index(e["grade"]))["grade"]
        if round(wasted / 1000) * 1000 > _REVISIT_MS:
            out.append({
                **max(moves, key=lambda e: e["t_ms"]),
                "grade": worst,
                "count": 1,
                "msg": (key, {"steps": wasted_steps, "time": _dur(wasted)}),
                "focus": {"paths": _rewalked(events)},
                "view": None,
            })

    pin_phases = {p["t"]: p for p in phases if p["kind"] == "pin"}
    out = [
        {**e, "msg": _pin_msg(pin_phases[e["t_ms"]], real, locate)}
        if e["kind"] == "pin" and e["t_ms"] in pin_phases
        else e
        for e in out
    ]

    # the confirmed guess is the only line taken as narrated
    out = [
        {**e, "msg": ("confirmed", {"score": score})} if e["kind"] == "guess" else e for e in out
    ]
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

    end = events[-1]["time"]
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
                add(p, "best", key, where, names_area=True, names_country=True)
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
        grade = "mistake" if searched >= 2 * _SEARCH_MS else "inaccuracy"
        # not the line that ends the round, so it must not sort as one
        add({**phases[-1], "kind": "map"}, grade, "never_region", {"time": _dur(searched)})
    close = next((p for p in phases if _in_pinpoint_area(p, real)), None)
    last_pin = next((p for p in reversed(phases) if p["kind"] == "pin"), None)
    spots = [e for e in events if e["type"] == "PinPosition"]
    on_5k = [
        e["time"]
        for e in spots
        if is_5k(km_between(e["payload"]["lat"], e["payload"]["lng"], real["lat"], real["lng"]))
    ]
    got_5k = bool(spots) and bool(on_5k) and on_5k[-1] == spots[-1]["time"]
    if close and last_pin:
        took = (on_5k[0] if got_5k else events[-1]["time"]) - close["t"]
        if took >= _PINPOINT_MS:
            grade = "mistake" if took >= 2 * _PINPOINT_MS else "inaccuracy"
            if got_5k:
                add(
                    {**last_pin, "t": on_5k[0] - 1},
                    grade,
                    "another_to_pin",
                    {"time": _dur(took)},
                )
            else:
                add(last_pin, grade, "even_after", {"time": _dur(took)})
    verified = sum(
        g["t1"] - g["t0"] for g in (stages or {}).get("segments", []) if g["stage"] == "verify"
    )
    quick = next(
        (p for p in phases if p["kind"] == "pin" and p["grade"] in {"brilliant", "great"}), None
    )
    took_ms = quick["t"] - events[0]["time"] if quick else 0
    after = ("_after_just" if took_ms < _LATE_MS else "_after") if quick else ""
    took_text = {"time": _dur(took_ms)}
    if got_5k and last_pin:
        on_it = {**last_pin, "t": on_5k[0]}
        short = "" if last_pin["key"] == "pin_exact" else "_off"
        grade = quick["grade"] if quick else last_pin["earned"]
        add(on_it, grade, f"k5{after}{short}", took_text, names_area=True)
        if verified >= _VERIFY_MS:
            grade = (
                "blunder"
                if verified > 60_000
                else "mistake" if verified > 20_000 else "inaccuracy"
            )
            add({**on_it, "t": on_5k[0] + 1}, grade, "verified", {"time": _dur(verified)})
    elif quick:
        add(quick, quick["grade"], f"k5{after}", took_text, names_area=True)

    runs = [p for p in phases if p["key"] in {"run", "speed_move"}]
    if (
        runs
        and not repeated
        and all(p.get("speed_grade") in _EFFICIENT for p in runs)
    ):
        add(runs[0], "best", "quick_moves")

    pins = [p for p in phases if p["kind"] == "pin"]
    if (
        pins
        and guess
        and not guess.get("timed_out")
        and not guess.get("ended")
        and score >= _GOOD_SCORE
        and guess["t"] - pins[-1]["t"] <= _NO_VERIFY_MS
        and verified < _VERIFY_MS
        and not _moved_away(events, real, score)
    ):
        add(guess, "best", "sent_right")

    if guess and (guess.get("timed_out") or guess.get("ended")):
        out = [e for e in out if e["kind"] != "guess"]
        add(guess, guess["grade"] or "inaccuracy", "time_out", {"score": score})
    elif guess and guess["key"] == "no_guess":
        out = [e for e in out if e["kind"] != "guess"]
        add(guess, guess.get("grade") or "", "no_guess")
    elif guess and got_5k and verified >= _VERIFY_MS:
        out = [e for e in out if e["kind"] != "guess"]
        add(guess, guess["grade"], "sent", {"score": score})

    stares: list[list] = []  # [first phase, end]: one long look, even if it moved on a step
    looks = [
        p
        for p in phases
        if p["key"] in {"look_stare", "look_zoom"} and not p.get("around")
    ] + _held_views(events)
    for p in sorted(looks, key=lambda p: p["t"]):
        if p["dur_ms"] >= _STARE_MS:
            end = p["t"] + p["dur_ms"]
            if stares and p["t"] - stares[-1][1] <= _SAME_STARE_MS:
                stares[-1][1] = max(stares[-1][1], end)
            else:
                stares.append([p, end])
    for p, end in stares:
        held = end - p["t"]
        grade = (
            "mistake"
            if held > _STARE_MISTAKE_MS
            else "inaccuracy" if held >= _STARE_INACCURACY_MS else ""
        )
        add(p, grade, "stare", {"time": _dur(held)})

    # The pins: where they were, what searching after the first one brought, and how it ended.
    placed = [
        (
            e["time"],
            km_between(e["payload"]["lat"], e["payload"]["lng"], real["lat"], real["lng"]),
            [e["payload"]["lat"], e["payload"]["lng"]],
        )
        for e in events
        if e["type"] == "PinPosition"
    ]
    if placed and pins:
        first_t, first_km, _ = placed[0]
        final_t, final_km, final_at = placed[-1]
        best_t, best_km, _ = min(placed, key=lambda x: x[1])
        # Against the round's own score, so the numbers match what GeoGuessr showed.
        lost = dist_to_score(best_km) - score if best_km < final_km else 0
        end = events[-1]["time"]
        searched = _map_time(events, end) - _map_time(events, first_t)
        searching = final_km > _PINPOINT_AREA_KM and searched >= _SEARCH_MS
        near = next((x for x in placed if x[1] <= _PINPOINT_AREA_KM), None)
        unexact = bool(near) and score < _EXACT_SCORE and end - near[0] >= _PINPOINT_MS

        # The pin lines below say what was wrong themselves: no second line for the same thing.
        out = [e for e in out if not _key(e).startswith(("pinned_wrong", "pin_missed"))]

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
                if e.get("pin_line") or not (e["kind"] == "pin" and abs(e["t_ms"] - t) <= 1000)
            ]
            more = lost > 0 or len(told) > 1
            if t != first_t and first_t in told and _dist(km) == _dist(first_km):
                continue  # it would repeat the first pin's line word for word
            phase = min(pins, key=lambda p: abs(p["t"] - t))
            admin = locate(*spot) or {}
            code, state = admin.get("country_code"), admin.get("state")
            params = {"dist": _dist(km)}
            wrong = (
                "country"
                if code and code != real["country_code"]
                else "region" if dist_to_score(km) < _REGION_SCORE else ""
            )
            if t != first_t:
                closer = i and km < placed[i - 1][1]
                key = "moved_still_far" if closer and phase["earned"] in _ERRORS else "moved"
            elif not wrong:
                key = "first_pin" if more else "a_pin"
            else:
                whose = "first" if more else "a"
                key = f"wrong_{wrong}_{whose}"
                if wrong == "region" and state:
                    params["state"] = state
                    where = "same_region" if state == real["state"] else "wrong_region"
                    key = f"{where}_{whose}_in"
            at_pin(
                t, spot, phase["earned"], key, params, pin_line=True,
                names_area=dist_to_score(km) >= _REGION_SCORE,
                names_country=(locate(*spot) or {}).get("country_code") == real["country_code"],
            )
        if searching:
            at_pin(
                first_t + 1,
                placed[0][2],
                "mistake" if searched >= 2 * _SEARCH_MS else "inaccuracy",
                "searched_more",
                {"time": _dur(searched)},
            )
        if unexact:
            spent = end - near[0]
            out = [e for e in out if _key(e) != "even_after"]
            at_pin(
                near[0] + 1,
                near[2],
                "mistake" if spent >= 2 * _PINPOINT_MS else "inaccuracy",
                "couldnt_pinpoint",
                {"time": _dur(spent)},
            )
        if lost > 0:
            further = _dist(final_km - best_km)
            one = "_one" if lost == 1 else ""
            best_at = next(spot for _, km, spot in placed if km == best_km)
            now = locate(*final_at) or {}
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
            "inaccuracy",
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
        before = e.pop("unshifted", None)
        if before and found_at is not None and "narrowed" in _key(e) and e["t_ms"] < found_at:
            e["view"], e["t_ms"] = before
            del e["prefix"]

    # The line that ends the round goes last, followed only by the takeaway.
    out.sort(key=lambda e: (e["kind"] == "guess" and _key(e) != "sent_right", e["t_ms"]))
    if guess and (msg := _takeaway(events, real, locate, score, walking, guess)):
        out.append({
            "t_ms": end, "kind": "guess", "grade": "", "msg": msg, "note": "", "count": 1,
            "saved_ms": 0.0, "focus": None, "view": None,
        })
    return out
