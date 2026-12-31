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


def is_learned(lesson: dict, marks: dict) -> bool:
    """Whether the clue of a lesson (or the areas it asks for) is marked as learned."""
    ids = set(marks.get(lesson["code"], []))
    clue = lesson["clue"]
    parts = clue.get("parts")
    return clue["id"] in ids or bool(parts) and all(f"{clue['id']}#{part}" in ids for part in parts)


def deal(week: dict, marks: dict) -> None:
    """Today's lessons: the ones still not learned stay, and each learned one makes room for a new one."""
    lessons = week["lessons"]
    kept = [i for i in week["today"] if not is_learned(lessons[i], marks)]
    fresh = [i for i in range(week["next"], len(lessons)) if not is_learned(lessons[i], marks)]
    fresh = fresh[: week["per_day"] - len(kept)]
    week["today"] = kept + fresh
    week["next"] = fresh[-1] + 1 if fresh else week["next"]
    week["date"] = date.today().isoformat()


def upgrade(week: dict) -> None:
    """A plan stored before lessons waited to be learned gets its list for today."""
    if "today" not in week:
        start = week.get("day", 0) * week["per_day"]
        week["today"] = list(range(start, min(start + week["per_day"], len(week["lessons"]))))
        week["next"] = start + len(week["today"])


def current(size: int, marks: dict) -> dict | None:
    """The stored week, or None when a new one is due.

    Dates alone never move it on: on a new date, clues still not marked as learned are asked about first
    (week["ask"]). Only when all of today's are learned does the next batch come by itself.
    """
    data = read()
    week = data.get("week")
    if not week or week["per_day"] != size:
        return None
    upgrade(week)
    week["ask"] = False
    if week["date"] != date.today().isoformat():
        if all(is_learned(week["lessons"][i], marks) for i in week["today"]):
            deal(week, marks)
            save(data)
        else:
            week["ask"] = True
    return week if week["today"] else None
