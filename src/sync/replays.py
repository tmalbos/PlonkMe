"""replays.py — Second sync phase: fetch the replays of games that don't have them yet.

Runs after every game is saved. What is left to fetch always comes from the database (rounds of
daily/duel games from the last REPLAY_WINDOW_DAYS days without a stored replay), so a sync that
failed half way just picks up where it stopped on the next run.
"""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from src.db.repositories.game_repository import GameRepository
from src.geoguessr.client import GeoguessrClient
from src.geoguessr.replay import clean_replay_start, compress_replay, steps_from_replay
from src.shared.events import Emit, Event, log, noop
from src.sync.user_identity import user_id

REPLAY_WINDOW_DAYS = 30


class _Priority:
    """While a game someone is waiting on is held, the background replay sync waits."""

    def __init__(self) -> None:
        self._held = 0
        self._free = asyncio.Event()
        self._free.set()

    @asynccontextmanager
    async def hold(self):
        self._held += 1
        self._free.clear()
        try:
            yield
        finally:
            self._held -= 1
            if not self._held:
                self._free.set()

    async def wait_free(self) -> None:
        await self._free.wait()


PRIORITY = _Priority()


async def _fetch_and_save(
    client: GeoguessrClient,
    db: GameRepository,
    uid: str,
    r: dict,
    priority: bool,
) -> None:
    raw = await client.fetch_replay(uid, r["game_id"], r["round_number"], priority=priority)
    # Strip GeoGuessr's start-of-replay contamination before anything is derived or saved.
    compressed = clean_replay_start(compress_replay(raw), r["real_latitude"], r["real_longitude"])
    # Only a moving duel gets its steps from the replay (see process_game). The starting position
    # is not a step.
    steps = (
        max(steps_from_replay(compressed) - 1, 0)
        if r["match_type"] == "duel" and r["move_type"] == "moving"
        else None
    )
    await db.save_round_replay(
        r["challenge_token"], r["game_id"], r["round_number"], compressed, steps
    )


async def sync_replays(client: GeoguessrClient, db: GameRepository, emit: Emit = noop) -> None:
    """Background phase: one request at a time, paced by the client, until nothing is missing."""
    since = datetime.now(UTC) - timedelta(days=REPLAY_WINDOW_DAYS)
    uid = user_id()
    first = True
    while True:
        await PRIORITY.wait_free()
        # Asked again every round so a game fetched meanwhile by `ensure_replays` is not repeated.
        missing = await db.fetch_missing_replay_rounds(since)
        if not missing:
            break
        if first:
            await log(emit, f"Fetching replays ({len(missing)} rounds)...")
            first = False
        await _fetch_and_save(client, db, uid, missing[0], priority=False)
        await emit(Event("replays", {"left": len(missing) - 1}))
    if first:
        await log(emit, "No missing replays.", "success")


async def ensure_replays(
    client: GeoguessrClient,
    db: GameRepository,
    challenge_token: str,
    game_id: str,
) -> None:
    """Fetch this game's missing replays right now: the background sync pauses and no waiting."""
    async with PRIORITY.hold():
        uid = user_id()
        for r in await db.fetch_missing_replay_rounds(None, challenge_token, game_id):
            await _fetch_and_save(client, db, uid, r, priority=True)
