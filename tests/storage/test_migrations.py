import sqlite3

import pytest

from poecoach.storage import db


@pytest.fixture
def conn(tmp_path):
    c = db.open(tmp_path / "coach.db")
    yield c
    c.close()


def _cols(conn, table):
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _apply_v1(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:1])
    assert db.migrate(conn) == 1
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)


def test_v1_db_migrates_to_v2_and_keeps_rows(conn, monkeypatch):
    _apply_v1(conn, monkeypatch)
    conn.execute("INSERT INTO characters (id, name) VALUES (1, 'Bob')")
    conn.execute(
        "INSERT INTO snapshots (id, character_id, source, taken_at, xml) "
        "VALUES (7, 1, 'code', 't0', '<xml/>')"
    )
    conn.execute("INSERT INTO items_seen (id, hash, raw, ts) VALUES (3, 'h', 'raw', 't0')")
    conn.execute(
        "INSERT INTO evaluations (id, item_id, snapshot_id, method, verdict) "
        "VALUES (5, 3, 7, 'rough', 'skip')"
    )

    assert db.migrate(conn) == 2

    snap = conn.execute("SELECT * FROM snapshots WHERE id = 7").fetchone()
    assert (snap["xml"], snap["source"], snap["role"]) == ("<xml/>", "code", "mine")
    assert snap["origin_path"] is None and snap["sha256"] is None
    ev = conn.execute("SELECT * FROM evaluations WHERE id = 5").fetchone()
    assert (ev["verdict"], ev["verdict_json"], ev["guide_status"]) == ("skip", None, None)
    assert {"role", "origin_path", "origin_mtime_ns", "sha256", "build_name", "level",
            "tree_version"} <= _cols(conn, "snapshots")  # fmt: skip
    assert {"verdict_json", "guide_status"} <= _cols(conn, "evaluations")
    assert _cols(conn, "gear_overrides") == {"id", "snapshot_id", "slot", "raw", "item_hash", "ts"}


def test_v2_rerun_is_noop(conn):
    assert db.migrate(conn) == 2
    assert db.migrate(conn) == 2
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 2


def test_gear_overrides_unique_per_slot_and_cascades(conn):
    db.migrate(conn)
    conn.execute("INSERT INTO snapshots (id, source, taken_at) VALUES (1, 'import', 't')")
    sql = (
        "INSERT INTO gear_overrides (snapshot_id, slot, raw, item_hash, ts) "
        "VALUES (1, ?, 'r', 'h', 't')"
    )
    conn.execute(sql, ("Ring 1",))
    conn.execute(sql, ("Ring 2",))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, ("Ring 1",))
    conn.execute("DELETE FROM snapshots WHERE id = 1")
    assert conn.execute("SELECT COUNT(*) FROM gear_overrides").fetchone()[0] == 0
