"""duels.py — Duel games: find unsaved duels and process one."""

from datetime import datetime

import httpx

from src.db.repositories.game_repository import GameRepository
from src.explore.country_clues.anki.anki_connect import AnkiConnectClient
from src.geo.enrichment_service import GeoEnrichClient
from src.geoguessr.client import GeoguessrClient
from src.geoguessr.normalize import DUEL_MOVE_TYPES, duel_from_detail, normalize_duel_rounds
from src.shared.events import Emit, log
from src.sync.game_ingest import process_game
from src.sync.user_identity import user_id


async def fetch_new_duels(
    client: GeoguessrClient,
    db: GameRepository,
    feed_duels: list[dict],
) -> list[dict]:
    """Unsaved duels (match history and feed), oldest first."""
    history = await client.fetch_duel_history()
    # The history entry wins: it already carries the rounds.
    duels = list({d["gameId"]: d for d in [*feed_duels, *history]}.values())
    game_ids = [d["gameId"] for d in duels]
    # challenge_token == game_id for duels (duplicated on purpose), so this
    # lookup doubles as the "already saved?" check for them too.
    saved = await db.fetch_saved_challenge_tokens(game_ids)
    return sorted((d for d in duels if d["gameId"] not in saved), key=_played_at)


def _played_at(duel: dict) -> datetime:
    rounds = duel.get("rounds")
    return datetime.fromisoformat(rounds[0]["startTime"] if rounds else duel["time"])


async def load_duel(client: GeoguessrClient, duel: dict, emit: Emit) -> dict | None:
    """The duel with its rounds, fetched when it only came from the feed. None if it is gone.

    Other HTTP errors are raised: the duel still exists and has to be retried.
    """
    if "rounds" in duel:
        return duel
    try:
        detail = await client.fetch_duel(duel["gameId"])
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:
            raise
        await log(emit, f"[{duel['gameId']}] {e}", "error")
        return None
    return duel_from_detail(detail, duel["gameMode"])


async def process_duel(
    duel: dict,
    db: GameRepository,
    geo_client: GeoEnrichClient,
    anki_client: AnkiConnectClient,
    emit: Emit,
) -> list[str]:
    game_id = duel["gameId"]
    move_type = DUEL_MOVE_TYPES.get(duel.get("gameMode"))
    if move_type is None:
        await log(emit, f"[{game_id}] Unknown duel mode '{duel.get('gameMode')}', skipped.", "warn")
        return []
    normalized = normalize_duel_rounds(duel, user_id())
    played_at = duel["rounds"][0].get("startTime") if duel.get("rounds") else None

    return await process_game(
        normalized,
        game_id=game_id,
        challenge_token=game_id,
        match_type="duel",
        move_type=move_type,
        map_name="World",
        played_at=played_at,
        time_limit_sec=None,
        db=db,
        geo_client=geo_client,
        anki_client=anki_client,
        emit=emit,
    )
