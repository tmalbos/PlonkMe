"""diagnosis.py — Where the points of one country are lost, from the rounds actually played."""

from collections import defaultdict

from src.analysis.scoring import dist_to_score

TOP = 3
MIN_REGION_ROUNDS = 2
LOOSE = 250  # points under the suggested hedge point that count as a badly placed pin


def _group(rounds: list, key, total_lost: float) -> list[dict]:
    """Rounds grouped by `key(round)`, the group that loses the most points first."""
    groups = defaultdict(list)
    for r in rounds:
        name = key(r)
        if name:
            groups[name].append(dist_to_score(r["distance_km"]))
    out = [
        {
            "name": name,
            "rounds": len(scores),
            "average": round(sum(scores) / len(scores)),
            "share": sum(5000 - s for s in scores) / total_lost,
        }
        for name, scores in groups.items()
    ]
    return sorted(out, key=lambda g: -g["share"])


def diagnose(rounds: list, country: str) -> dict:
    """`rounds`: the played rounds whose real country is `country`."""
    scores = [dist_to_score(r["distance_km"]) for r in rounds]
    total_lost = sum(5000 - s for s in scores) or 1
    abroad = [r for r in rounds if (r.get("guess_geo") or {}).get("country") != country]
    home = [r for r in rounds if (r.get("guess_geo") or {}).get("country") == country]
    mixups = _group(abroad, lambda r: (r.get("guess_geo") or {}).get("country"), total_lost)
    regions = _group(home, lambda r: r["real_geo"].get("state"), total_lost)
    return {
        "rounds": len(rounds),
        "average": round(sum(scores) / len(scores)),
        "abroad": {
            "rounds": len(abroad),
            "share": sum(5000 - dist_to_score(r["distance_km"]) for r in abroad) / total_lost,
            "top": mixups[:TOP],
        },
        "areas": _group(rounds, lambda r: r["real_geo"].get("area_type"), total_lost),
        "regions": [g for g in regions if g["rounds"] >= MIN_REGION_ROUNDS][:TOP],
    }


def learned_use(results: list[tuple]) -> dict:
    """[(score, score at the suggested point, guessed inside the clue's area)] of the rounds where a
    learned clue applied."""
    n = len(results)
    outside = sum(not inside for _, _, inside in results)
    loose = sum(inside and score < best - LOOSE for score, best, inside in results)
    return {
        "rounds": n,
        "average": round(sum(r[0] for r in results) / n) if n else 0,
        "suggested": round(sum(r[1] for r in results) / n) if n else 0,
        "outside": outside,
        "loose": loose,
        "good": n - outside - loose,
    }


PRIOR_ROUNDS = 10  # how many "average" rounds every habit starts from: a few real ones barely move it
FULL_CUT, MISS_CUT = 0.2, 0.1  # the goal's cut of the typical error, and how much of it missed clues take away


def _weakness(rounds: list, key) -> dict:
    """{group: how many times more than usual it loses per round}."""
    lost = [5000 - dist_to_score(r["distance_km"]) for r in rounds]
    usual = sum(lost) / max(len(lost), 1)
    groups = defaultdict(list)
    for r, points in zip(rounds, lost, strict=True):
        if key(r):
            groups[key(r)].append(points)
    return {
        name: (sum(points) + PRIOR_ROUNDS * usual) / ((len(points) + PRIOR_ROUNDS) * usual) if usual else 1.0
        for name, points in groups.items()
    }


def habits(rounds: list, every_round: list, country: str, results: list[tuple]) -> dict:
    """How the coach adapts to a player. `rounds`: the country's; `every_round`: all of them;
    `results`: as in learned_use."""

    def abroad(r):
        return (r.get("guess_geo") or {}).get("country") != (r.get("real_geo") or {}).get("country")

    def mean(chosen, otherwise):
        return sum(dist_to_score(r["distance_km"]) for r in chosen) / len(chosen) if chosen else otherwise

    home = [r for r in rounds if (r.get("guess_geo") or {}).get("country") == country]
    out = [r for r in rounds if (r.get("guess_geo") or {}).get("country") != country]
    usual_share = sum(map(abroad, every_round)) / max(len(every_round), 1)
    share = (len(out) + PRIOR_ROUNDS * usual_share) / (len(rounds) + PRIOR_ROUNDS)
    home_score = mean(home, mean(rounds, 0))
    out_score = mean(out, mean([r for r in every_round if abroad(r)], home_score))
    miss = sum(not inside for _, _, inside in results) / (len(results) + PRIOR_ROUNDS)
    pin = sum(max(best - score, 0) for score, best, inside in results if inside and score < best - LOOSE)
    guesses = [(r.get("guess_geo") or {}).get("country") for r in out]
    return {
        # how the trips abroad split by guessed country (None = no mistake of this kind seen yet)
        "confusions": {name: guesses.count(name) / len(guesses) for name in set(guesses)} or {None: 1.0},
        "abroad": share,
        "abroad_gain": max(home_score - out_score, 0),  # points a round gets back by not leaving the country
        "areas": _weakness(home, lambda r: r["real_geo"].get("area_type")),
        "regions": _weakness(home, lambda r: r["real_geo"].get("state")),
        "miss": miss,
        "cut": FULL_CUT - MISS_CUT * miss,
        "pin": pin / max(len(rounds), 1),  # points from pinning better what is already known
    }
