"""SQLite connection and numbered-migration runner."""

from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import time
from contextlib import closing, suppress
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
    _use_wal(conn)
    return conn


def _use_wal(conn: sqlite3.Connection) -> None:
    # Two processes switching a new file to WAL: one gets "locked" at once, despite busy_timeout.
    deadline = time.monotonic() + 5.0
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if "database is locked" not in str(exc) or time.monotonic() >= deadline:
                raise
        time.sleep(0.05)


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


class BackupError(RuntimeError):
    """The pre-migration copy failed, so nothing was migrated.

    Not a sqlite3 error: the CLI reports those as "database is busy".
    """


def _has_data(conn: sqlite3.Connection) -> bool:
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name != 'schema_version' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return any(conn.execute(f'SELECT 1 FROM "{t[0]}" LIMIT 1').fetchone() for t in tables)


def _write_backup(path: Path, version: int) -> None:
    """Copy the committed database, -wal included, to `<name>.v<N>-<UTC time>.bak`."""
    stem = f"{path.name}.v{version}-{datetime.now(UTC):%Y%m%d-%H%M%S}"
    tmp = None
    try:
        handle, name = tempfile.mkstemp(prefix=f"{stem}.", suffix=".tmp", dir=path.parent)
        os.close(handle)
        tmp = Path(name)
        # A second connection: the backup API cannot read from the one holding the write lock.
        with (
            closing(sqlite3.connect(path, timeout=5.0)) as source,
            closing(sqlite3.connect(tmp)) as copy,
        ):
            source.backup(copy)
            copy.execute("PRAGMA journal_mode = DELETE")  # one file, no -wal beside it
        target = path.with_name(f"{stem}.bak")
        number = 1
        while target.exists():  # never replace an older backup
            number += 1
            target = path.with_name(f"{stem}-{number}.bak")
        tmp.rename(target)
    except (OSError, sqlite3.Error) as exc:
        raise BackupError(
            f"Could not back up {path} before updating it, so it was not changed: {exc}"
        ) from exc
    finally:
        if tmp is not None:
            # A scanner may hold it open; that must not replace the BackupError in flight.
            with suppress(OSError):
                tmp.unlink(missing_ok=True)


def _backup_if_pending(conn: sqlite3.Connection, latest: int) -> None:
    path = conn.execute("PRAGMA database_list").fetchone()[2]  # "" when in memory
    if not path or current_version(conn) >= latest:
        return
    # The write lock keeps another process from migrating while the copy is made; the version
    # is read again under it, because one may have finished while this one waited.
    conn.execute("BEGIN IMMEDIATE")
    try:
        version = current_version(conn)
        if version < latest and _has_data(conn):
            _write_backup(Path(path), version)
    finally:
        conn.execute("ROLLBACK")


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, each atomically with its version row. Returns the version.

    A database with data is backed up first; `BackupError` means nothing was migrated.
    """
    migrations = _migrations()
    _backup_if_pending(conn, max((m[0] for m in migrations), default=0))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    version = current_version(conn)
    for number, name, sql in migrations:
        if number <= version:
            continue
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        try:
            # IMMEDIATE takes the write lock up front (waiting up to busy_timeout). The version
            # row goes in first: its primary key rejects a migration another process has applied.
            conn.executescript(
                "BEGIN IMMEDIATE;\n"
                f"INSERT INTO schema_version (version, name, applied_at) "
                f"VALUES ({number}, '{name}', '{stamp}');\n"
                f"{sql}\n"
                "COMMIT;"
            )
        except BaseException as exc:
            # executescript leaves the transaction open when a statement fails
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            applied = isinstance(exc, sqlite3.IntegrityError) and current_version(conn) >= number
            if not applied:
                raise
        version = number
    return version
