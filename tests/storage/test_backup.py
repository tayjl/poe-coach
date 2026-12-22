"""The copy `db.migrate` writes before it changes an existing database."""

import re
import shutil
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import pytest

from poecoach.storage import db

ALL = db._migrations()
LATEST = ALL[-1][0]


def _make(path, monkeypatch, version=6, rows=("Bob",)):
    """A database at `version` holding one character per name. Returns the open connection."""
    conn = db.open(path)
    monkeypatch.setattr(db, "_migrations", lambda: ALL[:version])
    db.migrate(conn)
    monkeypatch.setattr(db, "_migrations", lambda: ALL)
    conn.executemany("INSERT INTO characters (name) VALUES (?)", [(n,) for n in rows])
    return conn


def _backups(folder):
    return sorted(folder.glob("*.bak"))


def _read(path):
    """(schema version, character names) of a database file."""
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        version = c.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        return version, [r[0] for r in c.execute("SELECT name FROM characters ORDER BY id")]


def test_backup_has_the_old_version_and_rows(tmp_path, monkeypatch):
    with closing(_make(tmp_path / "coach.db", monkeypatch)) as conn:
        assert db.migrate(conn) == LATEST
        assert not conn.in_transaction
        [backup] = _backups(tmp_path)
        assert re.fullmatch(r"coach\.db\.v6-\d{8}-\d{6}\.bak", backup.name)
        assert _read(backup) == (6, ["Bob"])
        assert not list(tmp_path.glob("*.tmp"))
        assert not list(tmp_path.glob("*.bak-*"))  # no -wal or -journal beside it


def test_backup_holds_rows_that_are_only_in_the_wal(tmp_path, monkeypatch):
    with closing(_make(tmp_path / "coach.db", monkeypatch, rows=())) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA wal_autocheckpoint = 0")
        conn.execute("INSERT INTO characters (name) VALUES ('OnlyInWal')")
        main_file_alone = tmp_path / "main-only" / "coach.db"
        main_file_alone.parent.mkdir()
        shutil.copyfile(tmp_path / "coach.db", main_file_alone)
        assert _read(main_file_alone)[1] == []

        db.migrate(conn)

        assert _read(_backups(tmp_path)[0]) == (6, ["OnlyInWal"])


@pytest.mark.parametrize("version", [0, 6])
def test_no_backup_for_a_new_or_empty_database(tmp_path, monkeypatch, version):
    if version:
        conn = _make(tmp_path / "coach.db", monkeypatch, rows=())
    else:
        conn = db.open(tmp_path / "coach.db")
    with closing(conn):
        assert db.migrate(conn) == LATEST
    assert not _backups(tmp_path)


def test_no_backup_for_an_in_memory_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(db, "_write_backup", lambda *a: pytest.fail("backed up"))
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        monkeypatch.setattr(db, "_migrations", lambda: ALL[:6])
        db.migrate(conn)
        conn.execute("INSERT INTO characters (name) VALUES ('Bob')")
        monkeypatch.setattr(db, "_migrations", lambda: ALL)
        assert db.migrate(conn) == LATEST


def test_no_backup_when_nothing_is_pending(tmp_path, monkeypatch):
    with closing(_make(tmp_path / "coach.db", monkeypatch, version=LATEST)) as conn:
        assert db.migrate(conn) == LATEST
    assert not _backups(tmp_path)


def test_an_older_backup_is_never_replaced(tmp_path, monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 22, 5, 15, tzinfo=tz)

    monkeypatch.setattr(db, "datetime", Frozen)
    old = tmp_path / "coach.db.v6-20261222-051500.bak"
    old.write_bytes(b"older")
    with closing(_make(tmp_path / "coach.db", monkeypatch)) as conn:
        db.migrate(conn)
    assert old.read_bytes() == b"older"
    assert _read(tmp_path / "coach.db.v6-20261222-051500-2.bak") == (6, ["Bob"])


def _unwritable_folder(monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError("Access is denied")

    monkeypatch.setattr(db.tempfile, "mkstemp", refuse)
    return "Access is denied"


def _disk_full(monkeypatch):
    class Full(sqlite3.Connection):
        def backup(self, *args, **kwargs):
            raise sqlite3.OperationalError("database or disk is full")

    connect = sqlite3.connect
    monkeypatch.setattr(db.sqlite3, "connect", lambda *a, **kw: connect(*a, factory=Full, **kw))
    return "database or disk is full"


def _rename_fails(monkeypatch):
    def refuse(self, target):
        raise OSError("rename refused")

    monkeypatch.setattr(db.Path, "rename", refuse)
    return "rename refused"


@pytest.mark.parametrize("fail", [_unwritable_folder, _disk_full, _rename_fails])
def test_a_failed_backup_leaves_the_database_alone(tmp_path, monkeypatch, fail):
    with closing(_make(tmp_path / "coach.db", monkeypatch)) as conn:
        schema = "SELECT sql FROM sqlite_master ORDER BY name"
        before = [tuple(r) for r in conn.execute(schema)]
        with monkeypatch.context() as patch:
            cause = fail(patch)
            with pytest.raises(db.BackupError, match=cause) as caught:
                db.migrate(conn)
        assert not isinstance(caught.value, sqlite3.Error)
        assert not conn.in_transaction
        assert db.current_version(conn) == 6
        assert [tuple(r) for r in conn.execute(schema)] == before
        assert [r["name"] for r in conn.execute("SELECT name FROM characters")] == ["Bob"]
    assert not _backups(tmp_path)
    assert not list(tmp_path.glob("*.tmp"))


def test_a_tmp_file_that_cannot_be_deleted_keeps_the_backup_error(tmp_path, monkeypatch):
    # A virus scanner holding the copy open makes both the rename and the cleanup fail.
    def held(self, *args, **kwargs):
        raise PermissionError("held by another program")

    with closing(_make(tmp_path / "coach.db", monkeypatch)) as conn:
        with monkeypatch.context() as patch:
            cause = _rename_fails(patch)
            patch.setattr(db.Path, "unlink", held)
            with pytest.raises(db.BackupError, match=cause):
                db.migrate(conn)
        assert not conn.in_transaction
        assert db.current_version(conn) == 6


def test_no_one_can_write_while_the_copy_is_made(tmp_path, monkeypatch):
    path = tmp_path / "coach.db"
    write = db._write_backup
    refused = []

    def while_copying(*args):
        with closing(sqlite3.connect(path, isolation_level=None, timeout=0)) as rival:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                rival.execute("BEGIN IMMEDIATE")
            refused.append(True)
        write(*args)

    with closing(_make(path, monkeypatch)) as conn:
        monkeypatch.setattr(db, "_write_backup", while_copying)
        db.migrate(conn)
    assert refused == [True]


def test_two_starts_at_once_keep_a_copy_from_before(tmp_path, monkeypatch):
    path = tmp_path / "coach.db"
    _make(path, monkeypatch).close()

    # Both see the old version before either takes the lock.
    both_read = threading.Barrier(2, timeout=10)
    seen = threading.local()
    read_version = db.current_version

    def current_version(c):
        version = read_version(c)
        if not getattr(seen, "waited", False):
            seen.waited = True
            both_read.wait()
        return version

    monkeypatch.setattr(db, "current_version", current_version)

    def run():
        with closing(db.open(path)) as conn:
            return db.migrate(conn)

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in [pool.submit(run), pool.submit(run)]]

    assert results == [LATEST, LATEST]
    copies = {p.name: _read(p) for p in _backups(tmp_path)}
    assert (6, ["Bob"]) in copies.values()
    for name, (version, rows) in copies.items():
        assert name.startswith(f"coach.db.v{version}-") and version < LATEST and rows == ["Bob"]
    assert not list(tmp_path.glob("*.tmp"))
