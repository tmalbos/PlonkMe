"""normalize.py — Turn raw GeoGuessr API payloads into a common round shape."""

from datetime import datetime

from src.geoguessr.replay import had_movement, had_pan_or_zoom

REQUIRED_MOVE_FIELDS = ("forbidMoving", "forbidZooming", "forbidRotating")

# The duel's own `gameMode` in the match-history payload.
DUEL_MOVE_TYPES = {"StandardDuels": "moving", "NoMoveDuels": "no_move", "NmpzDuels": "nmpz"}


def move_type_from_challenge(forbid_flags: dict) -> str:
    """Derive move_type for daily/challenge games.

    NOTE: assumes forbidMoving/forbidZooming/forbidRotating live at the top
    level of the /v3/games/{token} response. Confirm against a real payload.
    """
    for key in REQUIRED_MOVE_FIELDS:
        if key not in forbid_flags:
            msg = f"Missing required field '{key}' in game response; refusing to guess move_type."
            raise ValueError(msg)

    if not forbid_flags["forbidMoving"]:
        return "moving"
    if forbid_flags["forbidZooming"] and forbid_flags["forbidRotating"]:
        return "nmpz"
    return "no_move"


def infer_move_type_from_replays(round_replays: list[list[dict]]) -> str:
    """Fallback for duels: infer move_type from replay events, since duels
    don't (currently) expose forbid flags anywhere we've found.
    """
    if any(had_movement(evs) for evs in round_replays):
        return "moving"
    if any(had_pan_or_zoom(evs) for evs in round_replays):
        return "no_move"
    return "nmpz"


def _km(dist_m: float | None) -> float | None:
    """Meters -> km. None means "no guess"; 0 m is a real (perfect) distance."""
    return None if dist_m is None else round(dist_m / 1000, 1)


def normalize_challenge_rounds(game_data: dict) -> list[dict]:
    rounds_raw = game_data.get("rounds", [])
    guesses = game_data.get("player", {}).get("guesses", [])

    normalized = []
    for i, guess in enumerate(guesses[: len(rounds_raw)], start=1):
        raw = rounds_raw[i - 1]
        normalized.append(
            {
                "round_number": i,
                "start_time": raw["startTime"],
                "real_lat": raw["lat"],
                "real_lng": raw["lng"],
                "guess_lat": guess.get("lat"),
                "guess_lng": guess.get("lng"),
                "score": guess.get("roundScoreInPoints", 0),
                "distance_km": _km(guess.get("distanceInMeters")),
                "steps": guess.get("stepsCount"),
                "time_sec": guess.get("time"),
            },
        )
    return normalized


def _seconds_between(start: str, end: str | None) -> int:
    """Whole seconds from a round's start to the guess; 0 when there is no guess."""
    if not end:
        return 0
    delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    return max(0, round(delta.total_seconds()))


def duel_from_detail(detail: dict, game_mode: str) -> dict:
    """A game-server duel in the match-history shape, so both sources are processed alike."""
    players = [p for team in detail["teams"] for p in team["players"]]
    rounds = [
        {
            "roundNumber": r["roundNumber"],
            "startTime": r["startTime"],
            "correctLat": r["panorama"]["lat"],
            "correctLng": r["panorama"]["lng"],
            "guesses": [
                {**g, "playerId": p["playerId"]}
                for p in players
                for g in p.get("guesses", [])
                if g["roundNumber"] == r["roundNumber"]
            ],
        }
        for r in detail["rounds"]
        if r["roundNumber"] <= detail["currentRoundNumber"]
    ]
    return {"gameId": detail["gameId"], "gameMode": game_mode, "rounds": rounds}


def normalize_duel_rounds(duel: dict, user_id: str) -> list[dict]:
    normalized = []
    for r in duel.get("rounds", []):
        guess = next((g for g in r.get("guesses", []) if g.get("playerId") == user_id), None)
        normalized.append(
            {
                "round_number": r["roundNumber"],
                "start_time": r["startTime"],
                "real_lat": r["correctLat"],
                "real_lng": r["correctLng"],
                "guess_lat": guess.get("lat") if guess else None,
                "guess_lng": guess.get("lng") if guess else None,
                "score": guess.get("score", 0) if guess else 0,
                "distance_km": _km(guess.get("distance")) if guess else None,
                "time_sec": _seconds_between(r["startTime"], guess.get("created")) if guess else 0,
            },
        )
    return normalized
