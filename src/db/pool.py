"""pool.py — SQLite connection lifecycle (replaces the old asyncpg pool).

The app talks to one local SQLite file. A single connection is shared by every caller and each query
runs in a worker thread, so the event loop never blocks. `acquire()` hands the connection to one caller
at a time, which also keeps a `transaction()` from being interleaved with other queries.

Queries keep the numbered `$1, $2...` placeholder style; they are rewritten to SQLite's `?1, ?2...`.
Dates are stored as UTC ISO-8601 text, so they sort correctly as plain strings.
"""

import asyncio
import re
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import UTC, date, datetime
from pathlib import Path

SCHEMA_FILE = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 1
_PLACEHOLDER = re.compile(r"\$(\d+)")


def _sql(query: str) -> str:
    return _PLACEHOLDER.sub(r"?\1", query)


def _bind(args: tuple) -> list:
    out = []
    for a in args:
        if isinstance(a, datetime):
            if a.tzinfo is not None:
                a = a.astimezone(UTC)
            a = a.isoformat(timespec="microseconds")
        elif isinstance(a, date):
            a = a.isoformat()
        out.append(a)
    return out


class Connection:
    """The subset of asyncpg's connection API the repositories use."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db

    async def _run(self, fn):
        return await asyncio.to_thread(fn)

    async def fetch(self, query: str, *args) -> list[sqlite3.Row]:
        return await self._run(lambda: self._db.execute(_sql(query), _bind(args)).fetchall())

    async def fetchrow(self, query: str, *args) -> sqlite3.Row | None:
        return await self._run(lambda: self._db.execute(_sql(query), _bind(args)).fetchone())

    async def fetchval(self, query: str, *args):
        row = await self.fetchrow(query, *args)
        return row[0] if row else None

    async def execute(self, query: str, *args) -> None:
        await self._run(lambda: self._db.execute(_sql(query), _bind(args)))

    @asynccontextmanager
    async def transaction(self):
        await self._run(lambda: self._db.execute("BEGIN"))
        try:
            yield
        except BaseException:
            await self._run(lambda: self._db.execute("ROLLBACK"))
            raise
        await self._run(lambda: self._db.execute("COMMIT"))


class Pool:
    def __init__(self, db: sqlite3.Connection) -> None:
        self._db = db
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def acquire(self):
        async with self._lock:
            yield Connection(self._db)

    async def dump(self, path: Path) -> None:
        """Write a consistent copy of the whole database to `path`."""

        def run() -> None:
            with closing(sqlite3.connect(path)) as out:
                self._db.backup(out)

        async with self._lock:
            await asyncio.to_thread(run)

    async def load(self, path: Path) -> None:
        """Replace the whole database with the one at `path`."""

        def run() -> None:
            with closing(sqlite3.connect(path)) as src:
                src.backup(self._db)

        async with self._lock:
            await asyncio.to_thread(run)

    async def close(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._db.close)


def _open(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 5000")
    if db.execute("PRAGMA user_version").fetchone()[0] == 0:
        db.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    return db


async def init_pool(path: str | Path) -> Pool:
    """Open (and create, on first run) the database file. Call once at startup."""
    return Pool(await asyncio.to_thread(_open, Path(path)))


async def close_pool(pool: Pool | None) -> None:
    """Close the database. Call at shutdown."""
    if pool:
        await pool.close()
