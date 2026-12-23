"""The price tables: `prices`, `http_cache` and `trade_searches` (migration 0001).

How the columns are used:
- `http_cache.etag` holds the ETag, or the Last-Modified date when a source sends no ETag.
- `http_cache.status` NULL means no answer, 0 an answer we could not read.
- `http_cache.fetched_at` is when we last asked. `prices.fetched_at` is the time the price is
  from, as its source states it, because that is the age the player needs to see.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime

from poecoach.pricing.scout import Price

Connect = Callable[[], sqlite3.Connection]


@dataclass(frozen=True)
class Fetch:
    url: str
    validator: str | None
    fetched_at: datetime
    status: int | None

    @property
    def ok(self) -> bool:
        return self.status in (200, 304)


def _text(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds")


class PriceCache:
    """Owns one connection from `connect` (e.g. `lambda: db.open(path)`) and locks around it.

    It must not be a connection someone else is using: a transaction here would mix with theirs.
    """

    def __init__(self, connect: Connect) -> None:
        self._connect = connect
        self._conn: sqlite3.Connection | None = None
        self._closed = False
        self._lock = threading.Lock()

    def _run(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            with closing(self._db().execute(sql, args)) as cur:
                return [tuple(r) for r in cur.fetchall()]

    def _db(self) -> sqlite3.Connection:
        if self._closed:  # a refresh still running when the app quits ends here
            raise sqlite3.ProgrammingError("the price cache is closed")
        if self._conn is None:
            self._conn = self._connect()
        return self._conn

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # -- requests -----------------------------------------------------------------------

    def fetches(self, prefix: str) -> dict[str, Fetch]:
        rows = self._run(
            "SELECT url, etag, fetched_at, status FROM http_cache WHERE substr(url, 1, ?) = ?",
            (len(prefix), prefix),
        )
        return {u: Fetch(u, tag, datetime.fromisoformat(at), status) for u, tag, at, status in rows}

    def mark(self, url: str, status: int | None, at: datetime) -> None:
        """Record a request that brought no new data. The stored validator stays valid."""
        self._run(
            "INSERT INTO http_cache (url, fetched_at, status) VALUES (?, ?, ?) "
            "ON CONFLICT (url) DO UPDATE SET fetched_at = excluded.fetched_at, "
            "status = excluded.status",
            (url, _text(at), status),
        )

    # -- prices -------------------------------------------------------------------------

    def store(
        self,
        url: str,
        validator: str | None,
        at: datetime,
        source: str = "",
        league: str = "",
        category: str = "",
        prices: Iterable[Price] = (),
    ) -> None:
        """Save an answer and its validator together, so a later 304 always has its rows."""
        rows = [
            (source, league, category, p.key, p.value_ex, p.volume, _text(p.as_of)) for p in prices
        ]
        with self._lock:
            conn = self._db()
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.executemany(
                    "INSERT OR REPLACE INTO prices (source, league, category, key, value_ex, "
                    "volume, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
                conn.execute(
                    "INSERT OR REPLACE INTO http_cache (url, etag, fetched_at, status) "
                    "VALUES (?, ?, ?, 200)",
                    (url, validator, _text(at)),
                )
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def prices(self, source: str, league: str) -> list[tuple[str, Price]]:
        """(category, price) for one league."""
        rows = self._run(
            "SELECT category, key, value_ex, volume, fetched_at FROM prices "
            "WHERE source = ? AND league = ?",
            (source, league),
        )
        return [(c, Price(k, v, n, datetime.fromisoformat(at))) for c, k, v, n, at in rows]

    def last_league(self, source: str) -> str | None:
        rows = self._run(
            "SELECT league FROM prices WHERE source = ? ORDER BY fetched_at DESC LIMIT 1", (source,)
        )
        return rows[0][0] if rows else None

    # -- opt-in trade search ------------------------------------------------------------

    def record_search(
        self, at: datetime, query_hash: str, status: int | None, rate_state: str
    ) -> None:
        self._run(
            "INSERT INTO trade_searches (ts, query_hash, status, rate_state) VALUES (?, ?, ?, ?)",
            (_text(at), query_hash, status, rate_state),
        )
