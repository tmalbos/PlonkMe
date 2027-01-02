import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

import httpx

BASE_URL_V3 = "https://www.geoguessr.com/api/v3"
BASE_URL_V4 = "https://www.geoguessr.com/api/v4"
BASE_URL_GAME_SERVER = "https://game-server.geoguessr.com/api"

# Seconds to wait between requests to GeoGuessr (it answers 429 when asked too fast). Tweak here.
GAME_REQUEST_DELAY = 0.2
REPLAY_REQUEST_DELAY = 0.5


class _Pacer:
    """Starts requests at least `delay` seconds apart."""

    def __init__(self, delay: float) -> None:
        self._delay = delay
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def wait(self) -> None:
        async with self._lock:
            pause = self._last + self._delay - time.monotonic()
            if pause > 0:
                await asyncio.sleep(pause)
            self._last = time.monotonic()

    def touch(self) -> None:
        self._last = time.monotonic()


_GAME_PACER = _Pacer(GAME_REQUEST_DELAY)
_REPLAY_PACER = _Pacer(REPLAY_REQUEST_DELAY)


class CookieExpiredError(Exception):
    pass


def extract_game_id(raw: str) -> str:
    raw = raw.strip()
    if "geoguessr.com" in raw:
        return raw.rstrip("/").split("/")[-1]
    return raw


class GeoguessrClient:
    def __init__(self, ncfa_cookie: str, http_client: httpx.AsyncClient | None = None) -> None:
        self._ncfa_cookie = ncfa_cookie
        self._client = http_client or httpx.AsyncClient(
            headers={
                "Cookie": f"_ncfa={ncfa_cookie}",
                "User-Agent": "Mozilla/5.0",
            },
            timeout=10,
        )
        self._owns_client = http_client is None

    async def _get(self, url: str, pacer: _Pacer | None = _GAME_PACER) -> httpx.Response:
        if pacer is not None:
            await pacer.wait()
        headers = {
            "Cookie": f"_ncfa={self._ncfa_cookie}",
            "User-Agent": "Mozilla/5.0",
        }
        r = await self._client.get(url, headers=headers)
        if r.status_code == 401:
            raise CookieExpiredError
        return r

    async def fetch_game(self, game_token: str) -> dict:
        r = await self._get(f"{BASE_URL_V3}/games/{game_token}")
        if r.status_code == 404:
            msg = f"Juego '{game_token}' no encontrado."
            raise ValueError(msg)
        r.raise_for_status()
        return r.json()

    async def fetch_feed(
        self,
        since: datetime,
        is_caught_up: Callable[[list[dict], list[dict]], Awaitable[bool]],
    ) -> tuple[list[dict], list[dict]]:
        """(daily/challenge games, duels), newest first.

        Pages are followed until one reaches past `since` or `is_caught_up` says so for its content.
        """
        games, duels, token = {}, {}, None
        while True:
            url = httpx.URL(f"{BASE_URL_V4}/feed/private?count=26")
            if token:
                url = url.copy_add_param("paginationToken", token)
            r = await self._get(str(url))
            r.raise_for_status()
            body = r.json()
            page = body.get("entries", [])
            recent = [e for e in page if datetime.fromisoformat(e["time"]) >= since]
            page_games, page_duels = self._parse_feed(recent)
            for game in page_games:
                games.setdefault(game["challenge_token"], game)
            for duel in page_duels:
                duels.setdefault(duel["gameId"], duel)
            next_token = body.get("paginationToken")
            if (
                len(recent) < len(page)
                or not page
                or not next_token
                or next_token == token
                or await is_caught_up(page_games, page_duels)
            ):
                return list(games.values()), list(duels.values())
            token = next_token

    @staticmethod
    def _parse_feed(raw: list[dict]) -> tuple[list[dict], list[dict]]:
        entries, duels = [], {}
        for entry in raw:
            try:
                parsed = json.loads(entry.get("payload", ""))
            except (json.JSONDecodeError, TypeError):
                continue

            items = parsed if isinstance(parsed, list) else [parsed]
            for item in items:
                payload = item.get("payload", item)

                if payload.get("gameMode") == "Duels" and payload.get("gameId"):
                    duels[payload["gameId"]] = {
                        "gameId": payload["gameId"],
                        "gameMode": payload.get("competitiveGameMode"),
                        "time": item.get("time") or entry.get("time", ""),
                    }
                    continue

                # Besides duels, Standard only (drops Streak, TeamDuels, etc.).
                if payload.get("gameMode") != "Standard":
                    continue

                game_token = payload.get("gameToken")
                token = payload.get("challengeToken") or game_token
                if not token:
                    continue
                if token in {e["challenge_token"] for e in entries}:
                    continue

                date_str = (item.get("time") or entry.get("time", ""))[:10]
                entries.append(
                    {
                        "challenge_token": token,
                        "game_token": game_token,
                        "is_daily": payload.get("isDailyChallenge", False),
                        "date_str": date_str,
                    },
                )

        return entries, list(duels.values())

    async def fetch_duel(self, game_id: str) -> dict:
        """A single duel, in the game server's shape (not the match history's)."""
        r = await self._get(f"{BASE_URL_GAME_SERVER}/duels/{game_id}")
        r.raise_for_status()
        return r.json()

    async def fetch_duel_history(self) -> list[dict]:
        """Return raw duel objects from the match-history endpoint."""
        r = await self._get(f"{BASE_URL_V4}/game-history/me?gameMode=None")
        r.raise_for_status()
        return [e["duel"] for e in r.json().get("entries", []) if "duel" in e]

    async def fetch_replay(
        self,
        user_id: str,
        game_token: str,
        round_number: int,
        priority: bool = False,
    ) -> list[dict]:
        """A priority fetch (someone is waiting on this game) skips the wait between requests."""
        r = await self._get(
            f"{BASE_URL_V4}/replays/{user_id}/{game_token}/{round_number}",
            None if priority else _REPLAY_PACER,
        )
        if priority:
            _REPLAY_PACER.touch()
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json()

    async def fetch_game_token(self, challenge_token: str) -> str | None:
        url = f"{BASE_URL_V3}/results/highscores/{challenge_token}?friends=true&limit=1&minRounds=5"
        r = await self._get(url)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        items = r.json().get("items", [])
        if not items:
            return None
        return items[0].get("game", {}).get("token")

    async def fetch_daily_game_token(self, date_str: str, user_id: str) -> str | None:
        url = (
            f"{BASE_URL_V3}/challenges/daily-challenges/leaderboard/free/country?dateStr={date_str}"
        )
        r = await self._get(url)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        entries = r.json().get("entries", [])
        match = next((e for e in entries if e.get("userId") == user_id), None)
        if not match:
            return None
        return match.get("game", {}).get("token")

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


async def fetch_game(game_id: str, ncfa_cookie: str) -> dict:
    return await GeoguessrClient(ncfa_cookie).fetch_game(game_id)
