"""SQLite connection and numbered-migration runner."""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

_MIGRATION_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def default_db_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "poe-coach" / "coach.db"


def open(path: str | Path) -> sqlite3.Connection:  # noqa: A001
    """Open (creating parent dirs) a connection: FKs on, WAL, Row factory.

    The connection is in autocommit mode; `migrate` manages its own transaction.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # The UI evaluates items on a worker thread; Services serialises all access with a lock.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5.0)
    conn.row_factory = sqlite3.Row
    # The CLI and the app share this WAL file: wait up to 5 s for a lock instead of failing.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _migrations() -> list[tuple[int, str, str]]:
    found = []
    for entry in (resources.files("poecoach.storage") / "migrations").iterdir():
        m = _MIGRATION_RE.match(entry.name)
        if m:
            found.append((int(m.group(1)), entry.name, entry.read_text(encoding="utf-8")))
    return sorted(found)


def current_version(conn: sqlite3.Connection) -> int:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_version'"
    ).fetchone()
    if not exists:
        return 0
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] or 0


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each atomically with its version row. Returns the version."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    version = current_version(conn)
    for number, name, sql in _migrations():
        if number <= version:
            continue
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        try:
            conn.executescript(
                "BEGIN;\n"
                f"{sql}\n"
                f"INSERT INTO schema_version (version, name, applied_at) "
                f"VALUES ({number}, '{name}', '{stamp}');\n"
                "COMMIT;"
            )
        except BaseException:
            # executescript leaves the transaction open when a statement fails
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        version = number
    return version
