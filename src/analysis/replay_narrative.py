"""replay_narrative.py — Layer 2: turn behavior phases into report sentences.

One template per phase key. A value is either a format string or a function of the phase
(for sentences that change with the facts or the grade). To add variety later, make a value a
list of templates and pick one (seed the choice by game + round so a report doesn't change on reload).

Look events carry a `view`; the UI shows it as a Street View photo when the event is selected.
"""

from src.analysis.replay_behavior import km_between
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
    return f"You confirmed your guess: {c['score']} points"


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


def saved_ms(p: dict) -> float:
    """Time that efficient movement / zooming would have saved on this event (0 if it was fine)."""
    if p["key"] in {"run", "speed_move", "zoom_speed"} and p.get("speed_grade") in SAVING_GRADES:
        return max(0.0, p["dur_ms"] - p["expected_ms"])
    return p.get("extra_saved", 0.0)  # a zoom that carries its own speed in the sentence


def _note(p: dict) -> str:
    """An extra line for efficiency events: how much time was left on the table."""
    ms = saved_ms(p)
    if not ms:
        return ""
    if p["key"] in {"run", "speed_move"}:
        return f"If you had fast-moved, you could have saved about {ms / 1000:.1f}s"
    return (
        f"If you had properly zoomed into {p['place']}, you could have saved about {ms / 1000:.1f}s"
    )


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
            "kind": p["kind"],
            "grade": grade,
            "text": text,
            "note": note,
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
                        "",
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
_SEVERITY = ("blunder", "mistake", "miss", "inaccuracy")  # worst first
_ERRORS = set(_SEVERITY)
_GOOD_SCORE = 4500  # a guess worth praising for being sent without second-guessing
_NO_VERIFY_MS = 5000
_EFFICIENT = {"best", "excellent", "good"}
_STARE_MS = 10_000  # staring at the map for this long is worth a line
_CONTINUE_MS = 60_000  # time after the first pin that has to pay off
_WORTH_POINTS = 100  # what that time has to add to have been worth it
_BETTER_PIN_POINTS = 50  # smaller losses against an earlier pin are not worth a line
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


def _pin_text(p: dict, real: dict, locate) -> str:
    d = p["dist_km"]
    code = (locate(p["lat"], p["lng"]) or {}).get("country_code")
    if code and code != real["country_code"]:
        return f"You pinned the wrong country, {_dist(d)} away"
    if p["key"] == "pin_wrong_region":
        return f"You pinned the wrong part of {real['country']}, {_dist(d)} away"
    return f"Your pin missed the spot by {_dist(d)}"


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


def _movement_text(moves: list[dict], phases: list[dict], times: set) -> str:
    returns = max((p["visit"] - 1 for p in phases if p["key"] == "return_start"), default=0)
    revisited = any(p["key"] in {"erratic", "move_revisit"} and p["t"] in times for p in phases)
    back = "once" if returns == 1 else f"{returns} times"
    went_back = any(p["key"] == "return_start" and p["t"] in times for p in phases)
    if revisited and went_back:
        return f"You kept going back over places you had already seen, returning to spawn {back}"
    if went_back:
        return f"You kept returning to spawn ({back}) instead of exploring further"
    if revisited:
        return "You wandered back and forth over places you had already been to"
    return "You moved around very slowly"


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


def _search_lines(items: list[dict], phases: list[dict], real: dict, locate) -> list[dict]:
    """One line per wrong country searched, one for wrong regions of the right country."""
    # Searches already known to be in the real country (it was mostly in view).
    in_real = {
        (p["t"], p["kind"]) for p in phases if p.get("in_real_country") or p.get("to_real")
    }
    groups: dict[str, list[dict]] = {}
    for e in items:
        bbox = (e.get("focus") or {}).get("bbox")
        if "lat" in e:
            a = locate(e["lat"], e["lng"])
        elif bbox:
            a = locate((bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2)
        else:
            a = None
        if (e["t_ms"], e["kind"]) in in_real:
            a = {"country_code": real["country_code"]}
        if not a:
            continue  # open sea: no country was being looked at
        code = a.get("country_code")
        if e["grade"] == "miss" and code == real["country_code"]:
            key = "past"
        else:
            key = "" if code == real["country_code"] else a.get("country") or code
        groups.setdefault(key, []).append(e)
    lines = []
    for key, group in groups.items():
        worst = min(group, key=lambda e: _SEVERITY.index(e["grade"]))["grade"]
        if key == "past":
            grade, text = "miss", "You zoomed in next to the real spot and left it out of view"
        elif key:
            grade, text = worst, f"You searched {key}, but the real spot was in {real['country']}"
        else:
            grade, text = "inaccuracy", f"You searched the wrong areas of {real['country']}"
        lines.append({**group[0], "grade": grade, "text": text, "count": 1})
    return lines


def marked_timeline(
    timeline: list[dict], phases: list[dict], events: list[dict], real: dict, locate, score: int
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
    if moves:
        worst = min(moves, key=lambda e: _SEVERITY.index(e["grade"]))["grade"]
        text = _movement_text(moves, phases, {e["t_ms"] for e in moves})
        out.append({**moves[0], "grade": worst, "text": text, "count": 1})

    pin_phases = {p["t"]: p for p in phases if p["kind"] == "pin"}
    out = [
        {**e, "text": _pin_text(pin_phases[e["t_ms"]], real, locate)}
        if e["kind"] == "pin" and e["t_ms"] in pin_phases
        else e
        for e in out
    ]

    def add(p: dict, grade: str, text: str) -> None:
        item = {
            "t_ms": p["t"],
            "kind": p["kind"],
            "grade": grade,
            "text": text,
            "note": "",
            "count": 1,
            "saved_ms": 0.0,
            "focus": p.get("focus"),
            "view": p.get("view"),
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
            a = locate(p["lat"], p["lng"]) or {}
            in_country = a.get("country_code") == real["country_code"]
            how = "pin"
        elif p["key"] == "zoom_in" and p.get("level") not in {"world", "wide"}:
            in_country = bool(p.get("in_real_country"))
            how = "zoom"
        elif p["key"] == "scan_country":
            in_country, how = True, "scan"
        if in_region and found is None:
            found = p
        country, state = real["country"], real["state"]
        if in_region and not region_done:
            searched = _map_time(events, p["t"])
            if searched >= _SEARCH_MS:
                where = f"{state}, {country}" if state else f"the right part of {country}"
                grade = "mistake" if searched >= 2 * _SEARCH_MS else "inaccuracy"
                add(p, grade, f"After {_dur(searched)} of searching on the map, you got to {where}")
                country_done = region_done = True
                continue
            if country_done:
                area = f"around {state}" if state else f"the right part of {country}"
                text = f"Then you narrowed it down to {area}"
            else:
                where = f"{state}, {country}" if state else f"the right part of {country}"
                wandered = any(e["kind"] != "move" and e["t_ms"] < p["t"] for e in out)
                text = f"You {'eventually got to' if wandered else 'went straight for'} {where}"
            add(p, "best", text)
            country_done = region_done = True
        elif in_country and not country_done:
            text = {
                "pin": f"You rightly put your pin in {country}",
                "zoom": f"You correctly read this as {country}",
                "scan": f"You correctly took this for {country} and started searching",
            }[how]
            add(p, "best", text)
            country_done = True

    if found is None and (searched := _map_time(events, end)) >= _SEARCH_MS:
        grade = "mistake" if searched >= 2 * _SEARCH_MS else "inaccuracy"
        add(phases[-1], grade, f"You searched the map for {_dur(searched)} and never got to the right area")
    close = next((p for p in phases if _in_pinpoint_area(p, real)), None)
    last_pin = next((p for p in reversed(phases) if p["kind"] == "pin"), None)
    if close and last_pin and last_pin["t"] - close["t"] >= _PINPOINT_MS:
        took = last_pin["t"] - close["t"]
        grade = "mistake" if took >= 2 * _PINPOINT_MS else "inaccuracy"
        add(last_pin, grade, f"You had the right area, but took {_dur(took)} more to pinpoint it")

    quick = next(
        (p for p in phases if p["kind"] == "pin" and p["grade"] in {"brilliant", "great"}), None
    )
    slow = next((e for e in out if e["text"].startswith("You had the right area")), None)
    if quick and slow:
        took = _dur(last_pin["t"] - close["t"])
        out.remove(slow)
        add(
            last_pin,
            "inaccuracy",
            f"You found the 5K area quickly, but better pinpointing would have saved you up to {took}",
        )
    elif quick:
        after = _dur(quick["t"] - events[0]["time"])
        add(quick, quick["grade"], f"Quick pinpoint: you were on the 5K area after {after}")

    runs = [p for p in phases if p["key"] in {"run", "speed_move"}]
    if (
        runs
        and not repeated
        and all(p.get("speed_grade") in _EFFICIENT for p in runs)
    ):
        add(runs[0], "excellent", f"You moved {steps} steps quickly without retracing any")

    pins = [p for p in phases if p["kind"] == "pin"]
    if (
        pins
        and guess
        and not guess.get("timed_out")
        and not guess.get("ended")
        and score >= _GOOD_SCORE
        and guess["t"] - pins[-1]["t"] <= _NO_VERIFY_MS
    ):
        add(guess, "excellent", "You confirmed right after your last pin, without second-guessing")

    if guess and (guess.get("timed_out") or guess.get("ended")):
        out = [e for e in out if e["kind"] != "guess"]
        add(guess, guess["grade"] or "inaccuracy", f"Time ran out: {score} points")

    for p in phases:
        if p["key"] == "stare" and p["dur_ms"] >= _STARE_MS:
            grade = "mistake" if p["dur_ms"] >= 2 * _STARE_MS else "inaccuracy"
            add(p, grade, f"You stared at {p['place']} for {_dur(p['dur_ms'])}")

    # What happened after the first pin, and against the best one.
    placed = [
        (e["time"], km_between(e["payload"]["lat"], e["payload"]["lng"], real["lat"], real["lng"]))
        for e in events
        if e["type"] == "PinPosition"
    ]
    if placed and pins:
        (first_t, first_km), final_km = placed[0], placed[-1][1]
        best_km = min(km for _, km in placed)
        first, lost = dist_to_score(first_km), dist_to_score(best_km) - score
        after = events[-1]["time"] - first_t
        if after >= _CONTINUE_MS and score - first < _WORTH_POINTS and final_km > _PINPOINT_AREA_KM:
            add(
                pins[-1],
                "mistake" if first - score >= _WORTH_POINTS else "inaccuracy",
                f"Continuing wasn't worth it: your first pin, at {_dur(first_t - events[0]['time'])}, "
                f"was worth {first} points, and {_dur(after)} later you finished with {score}",
            )
        if lost >= _BETTER_PIN_POINTS and best_km < first_km:
            add(
                pins[-1],
                "miss",
                f"You had a better pin before: {_dist(best_km)} away, "
                f"and you finished {_dist(final_km)} away",
            )

    # Sentences about a zoom that came right after a look at the panorama say so.
    seen = {p["t"]: p for p in phases if p["key"] == "zoom_in" and _prefixed(p)}
    for e in out:
        p = seen.get(e["t_ms"]) if e["kind"] == "zoom" else None
        if p:
            rest = e["text"].removeprefix("Then ").removeprefix("You ").removeprefix("you ")
            rest = rest.replace("read this as", "read it as")
            e["text"] = f"Right after seeing this, you {rest}" if not e["text"].startswith("After ") else e["text"]
            e["view"] = p["pre_look"]

    return sorted(out, key=lambda e: e["t_ms"])
