"""orchestrator.py — Pipeline async: fetch → enrich+save → anki. Emits structured events."""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx

from src.db.repositories.game_repository import GameRepository
from src.explore.country_clues.anki.anki_connect import AnkiConnectClient
from src.geo.enrichment_service import GeoEnrichClient
from src.geoguessr.client import GeoguessrClient
from src.shared.events import Emit, Event, log, noop
from src.sync.challenges import SENTINEL, fetch_challenge_worker, process_challenge
from src.sync.duels import fetch_new_duels, load_duel, process_duel

SYNC_WINDOW_DAYS = 31


async def sync_from_feed(
    client: GeoguessrClient,
    db: GameRepository,
    geo_client: GeoEnrichClient,
    anki_client: AnkiConnectClient,
    http_client: httpx.AsyncClient,
    match_types: set[str] | None = None,
    emit: Emit = noop,
) -> None:
    """Sync new games for the requested match types (default: all three)."""
    match_types = match_types or {"daily", "challenge", "duel"}
    anki_errors: list[str] = []

    # Games are saved oldest first, so reaching a saved one means everything older of its type is
    # saved too. Each type has to reach its own.
    pending = set(match_types)

    async def is_caught_up(games: list[dict], duels: list[dict]) -> bool:
        tokens = {"daily": [], "challenge": [], "duel": [d["gameId"] for d in duels]}
        for g in games:
            tokens["daily" if g["is_daily"] else "challenge"].append(g["challenge_token"])
        for match_type in list(pending):
            found = tokens[match_type]
            if found and await db.fetch_saved_challenge_tokens(found):
                pending.remove(match_type)
        return not pending

    await log(emit, "Fetching feed...")
    since = datetime.now(UTC) - timedelta(days=SYNC_WINDOW_DAYS)
    entries, feed_duels = await client.fetch_feed(since, is_caught_up)

    if "daily" in match_types or "challenge" in match_types:
        entries = [e for e in entries if ("daily" if e["is_daily"] else "challenge") in match_types]
        saved = await db.fetch_saved_challenge_tokens([e["challenge_token"] for e in entries])
        # Oldest first: see is_caught_up.
        new_entries = [e for e in reversed(entries) if e["challenge_token"] not in saved]
        await emit(Event("feed", {"found": len(entries), "new": len(new_entries)}))

        if new_entries:
            queue: asyncio.Queue = asyncio.Queue(maxsize=4)

            async def _drain() -> None:
                while (item := await queue.get()) is not SENTINEL:
                    token, game_token, match_type, game_data = item
                    anki_errors.extend(
                        await process_challenge(
                            token,
                            game_token,
                            match_type,
                            game_data,
                            db,
                            geo_client,
                            anki_client,
                            emit,
                        ),
                    )

            await asyncio.gather(
                fetch_challenge_worker(client, new_entries, queue, emit),
                _drain(),
            )
        else:
            await log(emit, "No new daily/challenge games.", "success")

    if "duel" in match_types:
        await log(emit, "Fetching duel history...")
        new_duels = await fetch_new_duels(client, db, feed_duels)
        await emit(Event("feed", {"found": len(new_duels), "new": len(new_duels)}))
        for entry in new_duels:
            try:
                duel = await load_duel(client, entry, emit)
            except httpx.HTTPError as e:
                # Saving newer ones would hide this one from the next sync.
                await log(emit, f"[{entry['gameId']}] {e}", "error")
                break
            if not duel:
                continue
            anki_errors.extend(
                await process_duel(duel, db, geo_client, anki_client, emit),
            )

    if anki_errors:
        await emit(Event("anki_errors", {"errors": anki_errors}))
