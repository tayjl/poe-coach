import sqlite3

import pytest

from poecoach.storage import db

TABLES = [
    "schema_version", "settings", "consents", "characters", "log_events", "zones",
    "guides", "guide_stages", "stage_passives", "stage_skills", "stage_slots",
    "stage_slot_priorities", "engine_installs", "snapshots", "snapshot_items",
    "snapshot_passives", "snapshot_gems", "items_seen", "evaluations", "prices",
    "http_cache", "trade_searches", "ai_threads", "ai_messages",
]  # fmt: skip


@pytest.fixture
def conn(tmp_path):
    c = db.open(tmp_path / "sub" / "coach.db")
    yield c
    c.close()


def test_empty_db_migrates_to_latest(conn):
    assert db.current_version(conn) == 0
    assert db.migrate(conn) == 6
    assert [r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY 1")] == [
        1,
        2,
        3,
        4,
        5,
        6,
    ]


def test_migrate_is_idempotent(conn):
    db.migrate(conn)
    assert db.migrate(conn) == 6
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 6


def test_pragmas(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_all_tables_exist(conn):
    db.migrate(conn)
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(TABLES) <= names


def test_foreign_keys_enforced(conn):
    db.migrate(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO ai_messages (thread_id, role, content, ts) VALUES (99, 'user', 'x', 't')"
        )


def test_log_event_offset_unique_per_source_and_file_gen(conn):
    db.migrate(conn)
    sql = (
        "INSERT INTO log_events (ts, kind, source, file_gen, file_offset) "
        "VALUES ('t', 'k', ?, ?, 10)"
    )
    conn.execute(sql, ("Client.txt", "gen1"))
    conn.execute(sql, ("Client.txt.1", "gen1"))
    conn.execute(sql, ("Client.txt", "gen2"))  # log was truncated: offsets restart
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, ("Client.txt", "gen1"))


def test_failed_migration_rolls_back(conn, monkeypatch):
    monkeypatch.setattr(
        db, "_migrations", lambda: [(1, "0001_bad.sql", "CREATE TABLE t(a); BOGUS;")]
    )
    with pytest.raises(sqlite3.Error):
        db.migrate(conn)
    assert not conn.in_transaction
    assert db.current_version(conn) == 0
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='t'").fetchone()
    conn.execute("CREATE TABLE after_failure (a)")  # connection still usable


def test_failed_second_migration_keeps_first(conn, monkeypatch):
    good = (1, "0001_ok.sql", "CREATE TABLE ok(a);")
    monkeypatch.setattr(db, "_migrations", lambda: [good])
    assert db.migrate(conn) == 1
    bad = (2, "0002_bad.sql", "CREATE TABLE half(a); BOGUS;")
    monkeypatch.setattr(db, "_migrations", lambda: [good, bad])
    with pytest.raises(sqlite3.Error):
        db.migrate(conn)
    assert not conn.in_transaction
    assert db.current_version(conn) == 1
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert "ok" in names
    assert "half" not in names


def test_default_db_path(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert db.default_db_path() == tmp_path / "poe-coach" / "coach.db"


def test_open_sets_busy_timeout(conn):
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
