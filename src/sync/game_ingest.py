"""game_ingest.py — Enrich and persist one game. Replays are fetched later (src/sync/replays.py)."""

import asyncio

from src.db.repositories.game_repository import GameRepository
from src.explore.country_clues.anki.anki_connect import AnkiConnectClient
from src.geo.enrichment_service import GeoEnrichClient
from src.i18n.lang import t
from src.shared.events import Emit, Event, noop


async def process_game(
    normalized_rounds: list[dict],
    game_id: str,
    challenge_token: str,
    match_type: str,
    move_type: str,
    map_name: str,
    played_at: str | None,
    time_limit_sec: int | None,
    db: GameRepository,
    geo_client: GeoEnrichClient,
    anki_client: AnkiConnectClient,
    emit: Emit = noop,
) -> list[str]:
    """Enrich, save and generate cards for one game. Returns Anki errors."""
    if not normalized_rounds:
        await emit(Event("log", {"message": await t("common.sync.noRounds"), "level": "warn"}))
        return []

    await emit(Event("game_started", {"game_id": game_id, "map_name": map_name}))

    real_enriched, guess_enriched = await asyncio.gather(
        geo_client.enrich_all([(r["real_lat"], r["real_lng"]) for r in normalized_rounds]),
        geo_client.enrich_all([(r["guess_lat"], r["guess_lng"]) for r in normalized_rounds]),
    )

    rounds_to_save = []
    total_score = 0
    total_dist_km = 0.0

    for i, r in enumerate(normalized_rounds):
        # Without moving there are no steps. A moving duel exposes none either: it stays at 0
        # until the replay sync computes them from its replay.
        steps = (r.get("steps") or 0) if move_type == "moving" else 0
        time_sec = r["time_sec"] or 0

        row = {
            "game_id": game_id,
            "round_number": r["round_number"],
            "real_geo": real_enriched[i],
            "guess_geo": guess_enriched[i],
            "score": r["score"],
            "distance_km": r["distance_km"],
            "steps": steps,
            "time_sec": time_sec,
        }
        total_score += r["score"] or 0
        total_dist_km += r["distance_km"] or 0.0
        rounds_to_save.append(row)
        await emit(Event("round_result", row))

    n = len(normalized_rounds)
    await db.save_game(
        {
            "game_id": game_id,
            "challenge_token": challenge_token,
            "match_type": match_type,
            "round_count": n,
            "time_limit_sec": time_limit_sec,
            "move_type": move_type,
            "played_at": played_at,
            "map_name": map_name,
            "rounds": rounds_to_save,
        },
    )
    await emit(
        Event(
            "game_done",
            {
                "game_id": game_id,
                "rounds": n,
                "total_score": total_score,
                "avg_distance_km": round(total_dist_km / n, 1) if n else 0,
            },
        ),
    )

    return []
