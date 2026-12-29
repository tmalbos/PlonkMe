"""coach_week.py — A week of lessons across countries, a few each day. User data."""

import json
from datetime import date
from itertools import zip_longest

from src.analysis.scoring import dist_to_score
from src.shared import prefs
from src.shared.paths import DATA_DIR

FILE = DATA_DIR / "coach_plan.json"
DAYS = 7
DEFAULT_PER_DAY = 2
PROPOSED = 3  # countries offered for a week
RECENT_ROUNDS = 500  # the rounds that say how often each country comes up
PRIOR_ROUNDS = 10  # a country with few rounds counts as close to the player's usual average


def per_day() -> int:
    return int(prefs.load().get("coach_rules_per_day") or DEFAULT_PER_DAY)


def rank(rounds: list, goal) -> list[str]:
    """Country names, the most worth studying first: how often it comes up x the points it can add.
    `goal` gives the average to aim for from the current one."""
    recent = [r for r in rounds if (r.get("real_geo") or {}).get("country")][-RECENT_ROUNDS:]
    if not recent:
        return []
    scores = {}
    for r in recent:
        scores.setdefault(r["real_geo"]["country"], []).append(dist_to_score(r["distance_km"]))
    usual = sum(map(sum, scores.values())) / len(recent)

    def worth(name):
        average = (sum(scores[name]) + PRIOR_ROUNDS * usual) / (len(scores[name]) + PRIOR_ROUNDS)
        return len(scores[name]) / len(recent) * (goal(average) - average)

    return sorted(scores, key=worth, reverse=True)


def mix(by_country: list[list]) -> list:
    """One lesson of each country in turn, keeping each country's own order."""
    return [lesson for turn in zip_longest(*by_country) for lesson in turn if lesson is not None]


def split(found: list[list], needed: int) -> list[list]:
    """Share `needed` lessons evenly between countries; what one cannot fill, the earlier ones take."""
    taken, left = [], needed
    for i, lessons in enumerate(found):
        take = min(len(lessons), -(-left // (len(found) - i)))
        taken.append(lessons[:take])
        left -= take
    for i, lessons in enumerate(found):
        more = lessons[len(taken[i]) : len(taken[i]) + left]
        taken[i] += more
        left -= len(more)
    return taken


def days(week: dict) -> int:
    return min(DAYS, -(-len(week["lessons"]) // week["per_day"]))


def read() -> dict:
    """{"answers": what the player chose, "week": its lessons}."""
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(FILE)


def current(size: int) -> dict | None:
    """The stored week, moved on to today; None when a new one is due.

    A day passes each time it is opened on a new date, so skipped dates lose no lessons.
    """
    data = read()
    week = data.get("week")
    if not week or week["per_day"] != size:
        return None
    today = date.today().isoformat()
    if week["date"] != today:
        week["date"], week["day"] = today, week["day"] + 1
        save(data)
    return week if week["day"] < days(week) else None
