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
