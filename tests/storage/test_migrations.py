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

    assert db.migrate(conn) == 6

    snap = conn.execute("SELECT * FROM snapshots WHERE id = 7").fetchone()
    assert (snap["xml"], snap["source"], snap["role"]) == ("<xml/>", "code", "mine")
    assert snap["origin_path"] is None and snap["sha256"] is None
    ev = conn.execute("SELECT * FROM evaluations WHERE id = 5").fetchone()
    assert (ev["verdict"], ev["verdict_json"], ev["guide_status"]) == ("skip", None, None)
    assert {"role", "origin_path", "origin_mtime_ns", "sha256", "build_name", "level",
            "tree_version"} <= _cols(conn, "snapshots")  # fmt: skip
    assert {"verdict_json", "guide_status"} <= _cols(conn, "evaluations")
    assert _cols(conn, "gear_overrides") == {"id", "snapshot_id", "slot", "raw", "item_hash", "ts"}


def test_v3_rerun_is_noop(conn):
    assert db.migrate(conn) == 6
    assert db.migrate(conn) == 6
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 6


def _apply_v2(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:2])
    assert db.migrate(conn) == 2
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)


def test_v2_gear_overrides_migrate_to_captured_gear(conn, monkeypatch):
    _apply_v2(conn, monkeypatch)
    conn.execute("INSERT INTO characters (id, name) VALUES (1, 'Bob'), (2, 'Amy')")
    conn.execute(
        "INSERT INTO snapshots (id, character_id, source, taken_at) VALUES "
        "(10, 1, 'code', 't0'), (11, 1, 'import', 't1'), (12, 2, 'code', 't0'), "
        "(13, NULL, 'code', 't0'), (14, NULL, 'code', 't9')"  # newest, no overrides
    )
    conn.execute(
        "INSERT INTO gear_overrides (snapshot_id, slot, raw, item_hash, ts) VALUES "
        "(11, 'Gloves', 'new gloves', 'h6', '2026-03-01'), "  # higher ts, lower id: must win
        "(10, 'Gloves', 'old gloves', 'h7', '2026-01-01'), "  # lower ts, higher id
        "(10, 'Helmet', 'old hat', 'h1', '2026-01-01'), "
        "(11, 'Helmet', 'new hat', 'h2', '2026-02-01'), "
        "(11, 'Ring 1', 'ring', 'h3', '2026-02-01'), "
        "(12, 'Helmet', 'amy hat', 'h4', '2026-01-05'), "
        "(13, 'Boots', 'orphan', 'h5', '2026-01-05')"
    )
    conn.execute(
        "INSERT INTO log_events (ts, character_id, kind, payload, source, file_gen, file_offset) "
        "VALUES ('t0', 1, 'level', '{}', 'Client.txt', 'g', 10), "
        "('t1', NULL, 'log_opened', '{}', 'Client.txt', 'g', 20)"
    )

    assert db.migrate(conn) == 6

    rows = conn.execute(
        "SELECT character_id, slot, raw, item_hash, ts FROM captured_gear ORDER BY 1, 2"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        (1, "Gloves", "new gloves", "h6", "2026-03-01"),  # newest ts wins, not highest id
        (1, "Helmet", "new hat", "h2", "2026-02-01"),  # newest snapshot's override wins
        (1, "Ring 1", "ring", "h3", "2026-02-01"),
        (2, "Helmet", "amy hat", "h4", "2026-01-05"),
    ]  # the snapshot with no character is skipped
    # gear_overrides is untouched, so services keep working until I5
    assert conn.execute("SELECT COUNT(*) FROM gear_overrides").fetchone()[0] == 7
    # nothing else lost, and the old character rows carry the new columns as NULL
    for table, n in (("characters", 2), ("snapshots", 5), ("log_events", 2)):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == n, table
    assert conn.execute("SELECT ascendancy, class_internal_id FROM characters").fetchone()[:] == (
        None,
        None,
    )

    assert db.migrate(conn) == 6  # a second run changes nothing
    again = conn.execute(
        "SELECT character_id, slot, raw, item_hash, ts FROM captured_gear ORDER BY 1, 2"
    ).fetchall()
    assert [tuple(r) for r in again] == [tuple(r) for r in rows]
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 6


def test_v3_adds_tables_and_character_columns(conn):
    db.migrate(conn)
    assert {"ascendancy", "class_internal_id"} <= _cols(conn, "characters")
    assert _cols(conn, "captured_gear") == {"id", "character_id", "slot", "raw", "item_hash", "ts"}
    assert {"character_id", "quest_key", "value", "source", "updated_at"} == _cols(
        conn, "quest_choices"
    )
    assert {"readings", "computed", "build_sha"} <= _cols(conn, "calibrations")
    assert {"nodes", "weapon_sets", "attributes", "jewels", "log_event_id"} <= _cols(
        conn, "tree_revisions"
    )


def test_v3_constraints_and_cascade(conn):
    db.migrate(conn)
    conn.execute("INSERT INTO characters (id, name) VALUES (1, 'Bob')")
    gear = (
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
        "VALUES (1, ?, 'r', 'h', 't')"
    )
    conn.execute(gear, ("Ring 1",))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(gear, ("Ring 1",))
    with pytest.raises(sqlite3.IntegrityError):  # bad revision source
        conn.execute(
            "INSERT INTO tree_revisions (character_id, source, tree_version, nodes, created_at) "
            "VALUES (1, 'bogus', '1_0', '[]', 't')"
        )
    conn.execute(
        "INSERT INTO tree_revisions (character_id, source, tree_version, nodes, created_at) "
        "VALUES (1, 'pob', '1_0', '[1,2]', 't')"
    )
    assert conn.execute("SELECT weapon_sets, attributes, jewels FROM tree_revisions").fetchone()[
        :
    ] == ("{}", "{}", "{}")
    quest = "INSERT INTO quest_choices VALUES (1, 'k', 'done', ?, 't')"
    conn.execute(quest, ("user",))
    with pytest.raises(sqlite3.IntegrityError):  # bad source
        conn.execute("INSERT INTO quest_choices VALUES (1, 'k2', 'done', 'bogus', 't')")
    with pytest.raises(sqlite3.IntegrityError):  # primary key (character, key)
        conn.execute(quest, ("auto",))
    conn.execute(
        "INSERT INTO calibrations (character_id, ts, readings, computed, build_sha) "
        "VALUES (1, 't', '{}', '{}', 'sha')"
    )
    conn.execute("DELETE FROM characters WHERE id = 1")
    for table in ("captured_gear", "tree_revisions", "quest_choices", "calibrations"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0, table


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


def _gear(conn, name):
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT g.slot, g.raw, g.item_hash, g.ts FROM captured_gear g "
            "JOIN characters c ON c.id = g.character_id WHERE c.name = ? ORDER BY 1",
            (name,),
        )
    ]


def test_v4_carries_newest_mine_overrides_to_my_character(conn, monkeypatch):
    _apply_v2(conn, monkeypatch)
    conn.execute("INSERT INTO characters (id, name) VALUES (1, 'Amy')")
    conn.execute(
        "INSERT INTO snapshots (id, character_id, source, taken_at, role) VALUES "
        "(10, NULL, 'code', '2026-01-01', 'mine'), (11, NULL, 'code', '2026-02-01', 'mine'), "
        "(12, NULL, 'code', '2026-03-01', 'guide')"  # newer, but not 'mine'
    )
    conn.execute(
        "INSERT INTO gear_overrides (snapshot_id, slot, raw, item_hash, ts) VALUES "
        "(10, 'Helmet', 'old hat', 'h1', 't1'), (10, 'Boots', 'old boots', 'h2', 't1'), "
        "(11, 'Helmet', 'new hat', 'h3', 't2'), (11, 'Ring 1', 'ring', 'h4', 't2'), "
        "(12, 'Gloves', 'guide gloves', 'h5', 't3')"
    )
    conn.execute(
        "INSERT INTO log_events (ts, kind, payload, source, file_gen, file_offset) "
        "VALUES ('t0', 'log_opened', '{}', 'Client.txt', 'g', 1)"
    )

    assert db.migrate(conn) == 6
    expected = [("Helmet", "new hat", "h3", "t2"), ("Ring 1", "ring", "h4", "t2")]
    assert _gear(conn, "My character") == expected
    for table, n in (
        ("characters", 2),
        ("snapshots", 3),
        ("gear_overrides", 5),
        ("log_events", 1),
        ("captured_gear", 2),
    ):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == n, table

    assert db.migrate(conn) == 6  # second run is a no-op
    assert _gear(conn, "My character") == expected
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 6


def test_v4_without_overrides_creates_no_character(conn, monkeypatch):
    _apply_v2(conn, monkeypatch)
    conn.execute("INSERT INTO snapshots (id, source, taken_at) VALUES (1, 'code', 't')")
    assert db.migrate(conn) == 6
    assert conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0] == 0


def test_v4_does_not_overwrite_existing_captured_gear(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:3])
    assert db.migrate(conn) == 3
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    conn.execute("INSERT INTO characters (id, name) VALUES (1, 'My character')")
    conn.execute("INSERT INTO snapshots (id, source, taken_at) VALUES (5, 'code', 't')")
    conn.execute(
        "INSERT INTO gear_overrides (snapshot_id, slot, raw, item_hash, ts) VALUES "
        "(5, 'Helmet', 'override hat', 'hn', 't2'), (5, 'Boots', 'override boots', 'hb', 't2')"
    )
    conn.execute(
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
        "VALUES (1, 'Helmet', 'kept hat', 'hk', 't1')"
    )

    assert db.migrate(conn) == 6

    assert _gear(conn, "My character") == [
        ("Boots", "override boots", "hb", "t2"),
        ("Helmet", "kept hat", "hk", "t1"),  # existing row wins
    ]
    assert conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0] == 1


def test_v5_adds_the_calibration_result_column_and_keeps_old_rows(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:4])
    assert db.migrate(conn) == 4
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    conn.execute("INSERT INTO characters (id, name) VALUES (1, 'Bob')")
    conn.execute(
        "INSERT INTO calibrations (character_id, ts, readings, computed, build_sha) "
        "VALUES (1, 't', '{}', '{}', 's')"
    )

    assert db.migrate(conn) == 6

    assert "result" in _cols(conn, "calibrations")
    assert conn.execute("SELECT result FROM calibrations").fetchone()[0] is None
