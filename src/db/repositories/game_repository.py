"""game_repository.py — Games, rounds, replays: saving, analysis queries and history."""

import json
from datetime import datetime

from src.db.pool import Connection, Pool

# Each sort key maps to the expressions it orders by (direction is applied to each).
_HISTORY_SORT_COLUMNS = {
    "date": ["g.played_at"],
    "mode": [
        "CASE g.match_type WHEN 'daily' THEN 0 WHEN 'challenge' THEN 1 ELSE 2 END",
        "CASE g.move_type WHEN 'moving' THEN 0 WHEN 'no_move' THEN 1 ELSE 2 END",
        "g.time_limit_sec",
    ],
    "total_score": ["total_score"],
    "total_steps": ["total_steps"],
    "total_time": ["total_time_sec"],
}


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        import re

        value = re.sub(r"(\.\d{6})\d+", r"\1", value)
        return datetime.fromisoformat(value)
    except Exception:
        return None


async def _resolve_biome(conn: Connection, biome_name: str) -> int | None:
    """Returns biome_id for a given biome name, or None."""
    if not biome_name:
        return None
    return await conn.fetchval("SELECT biome_id FROM biome WHERE name = $1", biome_name)


class GameRepository:
    """Wraps the SQLite pool and exposes game/round DB operations as methods."""

    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    async def check_connection(self) -> bool:
        """Return True if the pool is reachable, False otherwise."""
        try:
            async with self._pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return True
        except Exception:
            return False

    async def fetch_all_rounds(
        self,
        match_type: str,
        move_type: str,
        time_limit_sec: int | None,
    ) -> list[dict]:
        """Return all rounds for one (match_type, move_type, time_limit_sec) combo; "any" takes every value.

        distance_km is None for rounds where no guess was made.
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    r.challenge_token,
                    r.game_id,
                    r.round_number,
                    r.score,
                    r.distance_km,
                    r.steps,
                    r.time_sec,
                    g.played_at,

                    real_c.continent     AS real_continent,
                    real_c.name          AS real_country,
                    r.real_latitude,
                    r.real_longitude,
                    r.guess_latitude,
                    r.guess_longitude,
                    r.real_state,
                    r.real_subregion,
                    r.real_city,
                    real_b.name          AS real_biome,
                    r.real_area_type       AS real_area_type,

                    guess_c.continent    AS guess_continent,
                    guess_c.name         AS guess_country,
                    r.guess_state,
                    r.guess_subregion,
                    r.guess_city,
                    guess_b.name         AS guess_biome,
                    r.guess_area_type      AS guess_area_type

                FROM round r
                JOIN game g
                    ON  g.challenge_token = r.challenge_token
                    AND g.game_id         = r.game_id

                JOIN country  real_c ON real_c.code           = r.real_country_code
                JOIN biome real_b ON real_b.biome_id = r.real_biome_id

                LEFT JOIN country  guess_c ON guess_c.code           = r.guess_country_code
                LEFT JOIN biome    guess_b ON guess_b.biome_id = r.guess_biome_id

                WHERE g.match_type = $1
                  AND ($2 = 'any' OR g.move_type = $2)
                  AND ($3 = 'any' OR g.time_limit_sec IS $3)

                ORDER BY g.played_at ASC, r.round_number ASC
                """,
                match_type,
                move_type,
                time_limit_sec,
            )

        return [
            {
                "challenge_token": row["challenge_token"],
                "game_id": row["game_id"],
                "round_number": row["round_number"],
                "score": row["score"],
                "real_point": (row["real_longitude"], row["real_latitude"]),
                "guess_point": (
                    None if row["guess_latitude"] is None else (row["guess_longitude"], row["guess_latitude"])
                ),
                "distance_km": (
                    float(row["distance_km"]) if row["distance_km"] is not None else None
                ),
                "steps": row["steps"],
                "time_sec": row["time_sec"],
                "played_at": datetime.fromisoformat(row["played_at"]),
                "real_geo": {
                    "continent": row["real_continent"],
                    "country": row["real_country"],
                    "state": row["real_state"],
                    "subregion": row["real_subregion"],
                    "city": row["real_city"],
                    "biome": row["real_biome"],
                    "area_type": row["real_area_type"],
                },
                "guess_geo": {
                    "continent": row["guess_continent"],
                    "country": row["guess_country"],
                    "state": row["guess_state"],
                    "subregion": row["guess_subregion"],
                    "city": row["guess_city"],
                    "biome": row["guess_biome"],
                    "area_type": row["guess_area_type"],
                },
            }
            for row in rows
        ]

    async def fetch_analysis_filter_options(self) -> list[dict]:
        """Distinct (match_type, move_type, time_limit_sec) combos that have ≥1 round."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT g.match_type, g.move_type, g.time_limit_sec
                FROM game g
                JOIN round r
                    ON r.challenge_token = g.challenge_token AND r.game_id = g.game_id
                ORDER BY
                    CASE g.match_type WHEN 'daily' THEN 0 WHEN 'challenge' THEN 1 ELSE 2 END,
                    CASE g.move_type WHEN 'moving' THEN 0 WHEN 'no_move' THEN 1 ELSE 2 END,
                    g.time_limit_sec NULLS LAST
                """,
            )
        return [dict(r) for r in rows]

    async def fetch_game_history(
        self,
        match_type: str | None,
        move_type: str | None,
        time_limit_mode: str,  # "any" | "null" | "value"
        time_limit_value: int | None,
        min_score: int | None,
        max_score: int | None,
        sort_by: str,
        sort_dir: str,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        """One page of games, each with its rounds (ordered, with real- and guess-location
        detail) and totals. Returns (games, total_matching_games). Never mixes
        match_type/move_type/time_limit — caller passes an exact combo or 'any'.
        """
        if sort_by not in _HISTORY_SORT_COLUMNS:
            msg = f"Invalid sort_by: {sort_by}"
            raise ValueError(msg)
        if sort_dir not in {"asc", "desc"}:
            msg = f"Invalid sort_dir: {sort_dir}"
            raise ValueError(msg)

        direction = sort_dir.upper()
        nulls = "LAST" if sort_dir == "asc" else "FIRST"  # same NULL placement Postgres had
        order_expr = ", ".join(
            f"{e} {direction} NULLS {nulls}" for e in _HISTORY_SORT_COLUMNS[sort_by]
        )
        order_expr += ", g.played_at DESC, g.game_id"

        query = f"""
            SELECT
                g.challenge_token,
                g.game_id,
                g.match_type,
                g.move_type,
                g.time_limit_sec,
                g.played_at,
                SUM(r.score)    AS total_score,
                SUM(r.steps)    AS total_steps,
                SUM(r.time_sec) AS total_time_sec,
                COUNT(*) OVER() AS total_count
            FROM game g
            JOIN round r ON r.challenge_token = g.challenge_token AND r.game_id = g.game_id
            WHERE ($1 IS NULL OR g.match_type = $1)
              AND ($2 IS NULL OR g.move_type = $2)
              AND (
                  $3 = 'any'
                  OR ($3 = 'null'  AND g.time_limit_sec IS NULL)
                  OR ($3 = 'value' AND g.time_limit_sec = $4)
              )
            GROUP BY g.challenge_token, g.game_id
            HAVING ($5 IS NULL OR SUM(r.score) >= $5)
               AND ($6 IS NULL OR SUM(r.score) <= $6)
            ORDER BY {order_expr}
            LIMIT $7 OFFSET $8
        """

        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                query,
                match_type,
                move_type,
                time_limit_mode,
                time_limit_value,
                min_score,
                max_score,
                limit,
                offset,
            )
            games = [dict(row) for row in rows]
            total = games[0]["total_count"] if games else 0
            for g in games:
                g.pop("total_count")
                g["rounds"] = []
            if games:
                keys = ", ".join(f"(${2 * i + 1}, ${2 * i + 2})" for i in range(len(games)))
                args = [v for g in games for v in (g["challenge_token"], g["game_id"])]
                round_rows = await conn.fetch(
                    f"""
                    SELECT
                        r.challenge_token,
                        r.game_id,
                        r.round_number,
                        r.score,
                        r.steps,
                        r.time_sec,
                        r.real_country_code AS country_code,
                        c.name              AS country,
                        r.real_state        AS state,
                        r.real_subregion    AS subregion,
                        r.real_city         AS city,
                        r.real_area_type    AS area_type,
                        r.real_latitude     AS lat,
                        r.real_longitude    AS lng,
                        r.guess_latitude IS NOT NULL AS has_guess,
                        EXISTS (
                            SELECT 1 FROM round_replay rp
                            WHERE rp.challenge_token = r.challenge_token
                              AND rp.game_id = r.game_id
                              AND rp.round_number = r.round_number
                        ) AS has_replay,
                        r.guess_latitude    AS guess_lat,
                        r.guess_longitude   AS guess_lng,
                        r.guess_country_code,
                        gc.name             AS guess_country,
                        r.guess_state,
                        r.guess_subregion,
                        r.guess_city,
                        r.guess_area_type
                    FROM round r
                    LEFT JOIN country c  ON c.code  = r.real_country_code
                    LEFT JOIN country gc ON gc.code = r.guess_country_code
                    WHERE (r.challenge_token, r.game_id) IN (VALUES {keys})
                    ORDER BY r.round_number
                    """,
                    *args,
                )
                by_game = {(g["challenge_token"], g["game_id"]): g["rounds"] for g in games}
                for row in round_rows:
                    d = dict(row)
                    key = (d.pop("challenge_token"), d.pop("game_id"))
                    d["has_guess"] = bool(d["has_guess"])
                    by_game[key].append(d)
            # A moving duel's steps come from its replay: until it is fetched they are not known.
            for g in games:
                pending = g["match_type"] == "duel" and g["move_type"] == "moving"
                for d in g["rounds"]:
                    has_replay = d.pop("has_replay")
                    d["steps_pending"] = pending and not has_replay
                g["steps_pending"] = any(d["steps_pending"] for d in g["rounds"])
        return games, total

    async def fetch_saved_challenge_tokens(self, challenge_tokens: list[str]) -> set[str]:
        """Return the subset of the given challenge tokens that are already in the DB."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT DISTINCT challenge_token FROM game "
                "WHERE challenge_token IN (SELECT value FROM json_each($1))",
                json.dumps(challenge_tokens),
            )
        return {row["challenge_token"] for row in rows}

    async def save_game(self, game: dict) -> None:
        """Persist a game, its rounds, and round replays in a single transaction."""
        rounds = game.get("rounds", [])

        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO game
                    (challenge_token, game_id, map_name, match_type, round_count,
                     time_limit_sec, move_type, played_at)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                ON CONFLICT (challenge_token, game_id) DO UPDATE SET
                    map_name       = EXCLUDED.map_name,
                    match_type     = EXCLUDED.match_type,
                    round_count    = EXCLUDED.round_count,
                    time_limit_sec = EXCLUDED.time_limit_sec,
                    move_type      = EXCLUDED.move_type,
                    played_at      = EXCLUDED.played_at
                """,
                game["challenge_token"],
                game["game_id"],
                game["map_name"],
                game["match_type"],
                game["round_count"],
                game.get("time_limit_sec"),
                game["move_type"],
                _parse_datetime(game.get("played_at")),
            )

            for r in rounds:
                real_geo = r["real_geo"]
                guess_geo = r["guess_geo"]

                real_country = real_geo.get("country_code", "")
                guess_country = guess_geo.get("country_code") or None

                real_biome_id = await _resolve_biome(conn, real_geo.get("biome", ""))
                guess_biome_id = await _resolve_biome(conn, guess_geo.get("biome", ""))

                await conn.execute(
                    """
                    INSERT INTO round (
                        challenge_token, game_id, round_number,
                        guess_latitude, guess_longitude,
                        guess_country_code, guess_state, guess_subregion, guess_city,
                        guess_biome_id, guess_area_type,
                        real_latitude,  real_longitude,
                        real_country_code,  real_state,  real_subregion, real_city,
                        real_biome_id,  real_area_type,
                        score, distance_km, steps, time_sec
                    ) VALUES (
                        $1,  $2,  $3,
                        $4,  $5,  $6,  $7,  $8,  $9,  $10, $11,
                        $12, $13, $14, $15, $16, $17, $18, $19,
                        $20, $21, $22, $23
                    )
                    ON CONFLICT DO NOTHING
                    """,
                    game["challenge_token"],
                    game["game_id"],
                    r["round_number"],
                    guess_geo.get("lat"),
                    guess_geo.get("lng"),
                    guess_country,
                    guess_geo.get("state") or None,
                    guess_geo.get("subregion") or None,
                    guess_geo.get("city") or None,
                    guess_biome_id,
                    guess_geo.get("area_type"),
                    real_geo["lat"],
                    real_geo["lng"],
                    real_country,
                    real_geo.get("state") or None,
                    real_geo.get("subregion") or None,
                    real_geo.get("city") or None,
                    real_biome_id,
                    real_geo["area_type"],
                    r.get("score"),
                    r.get("distance_km"),
                    r["steps"],
                    r["time_sec"],
                )

                replay_events = r.get("replay")
                if replay_events is not None:
                    await conn.execute(
                        """
                        INSERT INTO round_replay (challenge_token, game_id, round_number, events)
                        VALUES ($1, $2, $3, $4)
                        ON CONFLICT (challenge_token, game_id, round_number) DO UPDATE SET
                            events = EXCLUDED.events
                        """,
                        game["challenge_token"],
                        game["game_id"],
                        r["round_number"],
                        json.dumps(replay_events),
                    )

    async def fetch_missing_replay_rounds(
        self,
        since: datetime | None,
        challenge_token: str | None = None,
        game_id: str | None = None,
    ) -> list[dict]:
        """Rounds of moving non-challenge games (played since `since`, if given; of one game, if given)
        that have no stored replay yet. Newest games first.
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT r.challenge_token, r.game_id, r.round_number,
                       r.real_latitude, r.real_longitude, g.match_type, g.move_type
                FROM round r
                JOIN game g ON g.challenge_token = r.challenge_token AND g.game_id = r.game_id
                WHERE g.match_type != 'challenge'
                  AND g.move_type = 'moving'
                  AND ($1 IS NULL OR g.played_at >= $1)
                  AND ($2 IS NULL OR (g.challenge_token = $2 AND g.game_id = $3))
                  AND NOT EXISTS (
                      SELECT 1 FROM round_replay rp
                      WHERE rp.challenge_token = r.challenge_token
                        AND rp.game_id = r.game_id
                        AND rp.round_number = r.round_number
                  )
                ORDER BY g.played_at DESC, g.game_id, r.round_number
                """,
                since,
                challenge_token,
                game_id,
            )
        return [dict(r) for r in rows]

    async def save_round_replay(
        self,
        challenge_token: str,
        game_id: str,
        round_number: int,
        events: list[dict],
        steps: int | None,
    ) -> None:
        """Store one round's replay and, when given, the steps derived from it."""
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO round_replay (challenge_token, game_id, round_number, events)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (challenge_token, game_id, round_number) DO UPDATE SET
                    events = EXCLUDED.events
                """,
                challenge_token,
                game_id,
                round_number,
                json.dumps(events),
            )
            if steps is not None:
                await conn.execute(
                    """
                    UPDATE round SET steps = $4
                    WHERE challenge_token = $1 AND game_id = $2 AND round_number = $3
                    """,
                    challenge_token,
                    game_id,
                    round_number,
                    steps,
                )

    async def fetch_rows(self, query: str, *args) -> list[dict]:
        """Execute a query and return rows as a list of dicts."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, *args)
        return [dict(r) for r in rows]

    async def fetch_one(self, query: str, *args) -> dict | None:
        """Execute a query and return a single dict or None."""
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(query, *args)
        return dict(row) if row else None
