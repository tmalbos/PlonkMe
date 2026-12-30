"""Rules the replay report must keep, checked over made-up rounds on a made-up map (synthetic.py).

    python -m pytest tests/integration/replay/report_rules.py

Needs no game data and no map data.
"""

import re
import unicodedata
from types import SimpleNamespace

import pytest

from src.analysis.replay_behavior import CLOCK_LAG_MS
from src.analysis.replay_narrative import _dist
from src.analysis.replay_stages import is_5k
from tests.integration.replay.synthetic import ROUNDS, build

_FOUND = {
    "straight",
    "straight_region",
    "found",
    "found_region",
    "finally_found",
    "finally_found_region",
    "narrowed",
    "narrowed_region",
}
_NOT_FOUND = {"searched_more", "never_region"}
_ENDINGS = {"confirmed", "sent_right", "time_out", "no_guess"}
_PIN_STARTS = (
    "first_pin",
    "a_pin",
    "moved",
    "wrong_",
    "same_region",
    "although",
    "k5",
    "another_to_pin",
)
_POSITION = re.compile(r"^(central|northern|southern|eastern|western|a wide area around) ")


def _plain(name: str) -> str:
    name = _POSITION.sub("", name or "").casefold()
    return "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))


def _ms(duration: str) -> int:
    m = re.fullmatch(r"(?:(\d+)m )?(\d+)s", duration)
    return (int(m[1] or 0) * 60 + int(m[2])) * 1000


def _guess_ms(r: SimpleNamespace) -> int | None:
    return next((e["time"] for e in r.events if e["type"] == "GuessWithLatLng"), None)


def real_region_is_never_called_wrong(r):
    real = _plain(r.row["real_state"])
    for line in r.lines:
        named = ""
        if line.key in {"wrong", "but_wrong"}:
            named = line.params["region"]
        elif line.key in {"regionguess", "then_regionguess"}:
            region, _, country = line.params["place"].rpartition(", ")
            if country == r.row["real_country"]:
                named = region
        elif line.key.startswith("wrong_region") and line.key.endswith("_in"):
            named = line.params["state"]
        if real and _plain(named) == real:
            return line.text
    return None


def nothing_says_not_found_after_found(r):
    found = None
    for line in r.lines:
        if line.key in _FOUND:
            found = line.text
        elif found and line.key in _NOT_FOUND:
            return f"{found!r} then {line.text!r}"
    return None


def a_named_real_region_is_never_denied(r):
    named = any(line.key == "wrong_part" or line.key.startswith("same_region") for line in r.lines)
    denied = [text for text in r.summary if "never got to the right region" in text]
    return f"region named, then {denied[0]!r}" if named and denied else None


def time_ran_out_only_at_the_limit(r):
    limit_s, guess = r.row["time_limit_sec"], _guess_ms(r)
    if not limit_s or guess is None or guess >= limit_s * 1000 - CLOCK_LAG_MS:
        return None
    if any(line.key == "time_out" for line in r.lines):
        return f"guessed at {guess / 1000:.0f}s of {limit_s}s, told time ran out"
    if r.report["time_sec"] >= limit_s:
        return f"guessed at {guess / 1000:.0f}s, header says {r.report['time_sec']}s"
    return None


def every_round_has_an_ending(r):
    if any(line.key in _ENDINGS for line in r.lines):
        return None
    return f"ends on {r.lines[-1].text!r}" if r.lines else "no lines"


def _last_distance_told(lines) -> str | None:
    """The last line saying where the pin was; None once "further away" has said where it ended."""
    told = None
    for line in lines:
        if "further away" in line.text:
            told = None
        elif line.key.startswith(_PIN_STARTS) and "dist" in line.params:
            told = line.text
    return told


def last_distance_told_is_where_you_ended(r):
    if r.report["guess"] is None:
        return None
    final = _dist(r.report["distance_km"])
    if is_5k(r.report["distance_km"]) and any(x.key.startswith("k5") for x in r.lines):
        return None
    told = _last_distance_told(r.lines)
    if not told or final in told or any(x.key in _ENDINGS and final in x.text for x in r.lines):
        return None
    return f"{told!r}, you ended {final} away"


def wrong_country_is_named(r):
    country = r.row["guess_country"]
    if r.report["guess"] is None or not country or country == r.row["real_country"]:
        return None
    named = any(country in line.text for line in r.lines)
    return None if named else f"no line says you pinned in {country}"


def ending_does_not_repeat_a_distance(r):
    if r.report["guess"] is None:
        return None
    final = f" {_dist(r.report['distance_km'])} "
    told = _last_distance_told([x for x in r.lines if x.key not in _ENDINGS])
    repeats = [x.text for x in r.lines if x.key in _ENDINGS and final in x.text]
    return repeats[0] if repeats and told and final in told else None


def durations_are_told_after_they_passed(r):
    for line in r.lines:
        if line.key != "stare" and "time" in line.params:
            if _ms(line.params["time"]) > line.t + 1000:
                return f"at {line.t / 1000:.1f}s: {line.text!r}"
    return None


def while_looking_for_clues_only_before_the_map(r):
    opened = next(
        (
            e["time"]
            for e in r.events
            if e["type"] == "MapDisplay" and (e.get("payload") or {}).get("isActive")
        ),
        None,
    )
    for line in r.lines:
        if line.prefix == "while_looking" and opened is not None and line.t > opened:
            return f"map opened at {opened / 1000:.0f}s, line at {line.t / 1000:.0f}s"
    return None


def then_follows_an_earlier_guess(r):
    guessed = False
    for line in r.lines:
        if line.text.startswith("Then you") and not guessed:
            return line.text
        guessed = guessed or "regionguess" in line.key or line.key in {"wrong", "but_wrong"}
        guessed = guessed or line.key.startswith(_PIN_STARTS)
    return None


def another_follows_an_earlier_duration(r):
    timed = False
    for line in r.lines:
        if "another" in line.text and not timed:
            return line.text
        timed = timed or (line.key != "stare" and "time" in line.params)
    return None


def although_states_the_final_distance(r):
    for line in r.lines:
        if line.key.startswith("although"):
            final = _dist(r.report["distance_km"])
            if line.params["dist"] != final:
                return f"{line.text!r}, you finished {final} away"
    return None


RULES = [
    real_region_is_never_called_wrong,
    nothing_says_not_found_after_found,
    a_named_real_region_is_never_denied,
    time_ran_out_only_at_the_limit,
    every_round_has_an_ending,
    last_distance_told_is_where_you_ended,
    wrong_country_is_named,
    ending_does_not_repeat_a_distance,
    durations_are_told_after_they_passed,
    while_looking_for_clues_only_before_the_map,
    then_follows_an_earlier_guess,
    another_follows_an_earlier_duration,
    although_states_the_final_distance,
]


@pytest.fixture(scope="module")
def rounds() -> list[SimpleNamespace]:
    return [build(name) for name in ROUNDS]


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.__name__)
def test_rule(rounds, rule) -> None:
    bad = [f"{r.name}: {found}" for r in rounds if (found := rule(r))]
    if bad:
        pytest.fail("\n".join(bad), pytrace=False)


def test_a_real_timeout_is_still_told_as_one(rounds) -> None:
    timed_out = next(r for r in rounds if r.name == "timed_out")
    assert any(line.key == "time_out" for line in timed_out.lines)
