import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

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

    assert db.migrate(conn) == 15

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
    assert db.migrate(conn) == 15
    assert db.migrate(conn) == 15
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 15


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

    assert db.migrate(conn) == 15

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

    assert db.migrate(conn) == 15  # a second run changes nothing
    again = conn.execute(
        "SELECT character_id, slot, raw, item_hash, ts FROM captured_gear ORDER BY 1, 2"
    ).fetchall()
    assert [tuple(r) for r in again] == [tuple(r) for r in rows]
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 15


def test_v3_adds_tables_and_character_columns(conn):
    db.migrate(conn)
    assert {"ascendancy", "class_internal_id"} <= _cols(conn, "characters")
    assert _cols(conn, "captured_gear") == {
        "id", "character_id", "slot", "raw", "item_hash", "ts", "seq", "stale",
    }  # fmt: skip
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

    assert db.migrate(conn) == 15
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

    assert db.migrate(conn) == 15  # second run is a no-op
    assert _gear(conn, "My character") == expected
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 15


def test_v4_without_overrides_creates_no_character(conn, monkeypatch):
    _apply_v2(conn, monkeypatch)
    conn.execute("INSERT INTO snapshots (id, source, taken_at) VALUES (1, 'code', 't')")
    assert db.migrate(conn) == 15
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

    assert db.migrate(conn) == 15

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

    assert db.migrate(conn) == 15

    assert "result" in _cols(conn, "calibrations")
    assert conn.execute("SELECT result FROM calibrations").fetchone()[0] is None


# --- 0007: tracked pairs -----------------------------------------------------------------------


def _apply_v6(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:6])
    assert db.migrate(conn) == 6
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)


def _char(conn, name, own=1, cid=None):
    conn.execute("INSERT INTO characters (id, name, own) VALUES (?, ?, ?)", (cid, name, own))


def _snap(conn, sid, role="mine", path=None, mtime=None, at="2026-01-01T00:00:00+00:00"):
    conn.execute(
        "INSERT INTO snapshots (id, source, taken_at, role, origin_path, origin_mtime_ns) "
        "VALUES (?, 'code', ?, ?, ?, ?)",
        (sid, at, role, path, mtime),
    )


def _settings(conn, values):
    for key, value in values.items():
        conn.execute("INSERT INTO settings (key, json) VALUES (?, ?)", (key, json.dumps(value)))


def _pairs(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM tracked_pairs")]


def _migrate_pair(conn):
    """Run 0007 and return the one pair it must have made."""
    assert db.migrate(conn) == 15
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    (pair,) = _pairs(conn)
    return pair


def _build(pair):
    return (
        pair["build_kind"],
        pair["build_path"],
        pair["build_snapshot_id"],
        pair["build_mtime_ns"],
    )


def _guide(pair):
    return (pair["guide_kind"], pair["guide_path"], pair["guide_snapshot_id"], pair["stage_pin"])


@pytest.mark.parametrize(
    ("snapshots", "settings", "build"),
    [
        ([], {}, (None, None, None, None)),  # captured gear only
        ([{"sid": 1}, {"sid": 2}], {}, ("code", None, 2, None)),  # newest pasted code
        ([{"sid": 3, "path": "a.xml", "mtime": 42}], {}, ("save", "a.xml", 3, 42)),
        ([], {"mybuild.mode": "file", "mybuild.file": "p.xml"}, ("save", "p.xml", None, None)),
        ([], {"mybuild.mode": "newest", "mybuild.file": "p.xml"}, (None, None, None, None)),
        ([], {"mybuild.file": "p.xml"}, (None, None, None, None)),
        ([{"sid": 4, "role": "guide"}], {}, (None, None, None, None)),  # a guide is not a build
    ],
)
def test_v7_single_own_character_gets_one_active_pair(
    conn, monkeypatch, snapshots, settings, build
):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo", cid=5)
    for snapshot in snapshots:
        _snap(conn, **snapshot)
    _settings(conn, settings)

    pair = _migrate_pair(conn)

    assert (pair["name"], pair["character_id"], pair["active"]) == ("Solo", 5, 1)
    assert _build(pair) == build
    assert _guide(pair) == (None, None, None, None)
    assert datetime.fromisoformat(pair["created_at"]).utcoffset().total_seconds() == 0


def test_v7_placeholder_character_does_not_count(conn, monkeypatch):
    _apply_v6(conn, monkeypatch)
    _char(conn, "My character", own=0, cid=1)
    _char(conn, "Solo", cid=2)
    assert _migrate_pair(conn)["character_id"] == 2


@pytest.mark.parametrize(
    "characters",
    [
        [],  # empty database
        [("Main", 1), ("Alt", 1)],
        [("Main", 0), ("Alt", 1)],  # old main not yet marked own + newer own alt
        [("Stranger", 0)],  # one character, maybe a party member
        [("My character", 1)],  # only the placeholder
    ],
)
def test_v7_makes_no_pair_when_there_is_something_to_choose(conn, monkeypatch, characters):
    _apply_v6(conn, monkeypatch)
    for name, own in characters:
        _char(conn, name, own)
    _snap(conn, 1, path="a.xml", mtime=1)
    _settings(conn, {"mybuild.mode": "file", "mybuild.file": "a.xml"})

    assert db.migrate(conn) == 15
    assert _pairs(conn) == []


@pytest.mark.parametrize(("pinned", "kind"), [(True, "code"), (False, None), (None, None)])
def test_v7_carries_the_pasted_guide_and_pins_it_only_if_pinned(conn, monkeypatch, pinned, kind):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo")
    _snap(conn, 8, role="guide")
    _settings(conn, {"guide.pinned": pinned, "guide.pob_snapshot_id": 8, "guide.stage_pin": 2})
    assert _guide(_migrate_pair(conn)) == (kind, None, 8, "2")


@pytest.mark.parametrize("guide_id", [None, 99, 1])  # unset, dangling, a 'mine' snapshot
def test_v7_pinned_without_a_usable_guide_leaves_no_guide(conn, monkeypatch, guide_id):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo")
    _snap(conn, 1)
    _settings(conn, {"guide.pinned": True, "guide.pob_snapshot_id": guide_id})
    assert _guide(_migrate_pair(conn)) == (None, None, None, None)


def test_v7_stage_pin_label_stays_json(conn, monkeypatch):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo")
    _settings(conn, {"guide.stage_pin": "Act 3"})
    assert json.loads(_migrate_pair(conn)["stage_pin"]) == "Act 3"


def test_v7_mode_file_is_never_read_as_a_path(conn, monkeypatch):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo")
    _settings(conn, {"mybuild.mode": "file"})  # no mybuild.file row at all
    assert _build(_migrate_pair(conn)) == (None, None, None, None)


def test_v7_json_null_settings_mean_unset(conn, monkeypatch):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo")
    _settings(
        conn,
        dict.fromkeys(["mybuild.file", "guide.pinned", "guide.pob_snapshot_id", "guide.stage_pin"])
        | {"mybuild.mode": "file"},
    )
    pair = _migrate_pair(conn)
    assert _build(pair) == (None, None, None, None)
    assert _guide(pair) == (None, None, None, None)


def _dump(conn):
    """Every row of every table, without the columns 0007 to 0009 add and their version rows."""
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {
        table: sorted(
            repr({k: r[k] for k in r.keys() if k not in ("seq", "stale")})
            for r in conn.execute(f"SELECT * FROM {table}")
            if not (table == "schema_version" and r["version"] >= 7)
        )
        for table in names
        if table not in ("tracked_pairs", "own_facts", "gem_edits")
    }


def test_v7_changes_no_old_row(conn, monkeypatch):
    _apply_v6(conn, monkeypatch)
    _char(conn, "My character", own=0, cid=1)
    _char(conn, "Solo", cid=2)
    _snap(conn, 1, path="a.xml", mtime=7)
    _snap(conn, 2, role="guide")
    _settings(
        conn,
        {
            "mybuild.mode": "file",
            "mybuild.file": "a.xml",
            "guide.pinned": True,
            "guide.pob_snapshot_id": 2,
        },
    )
    conn.execute(
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
        "VALUES (1, 'Gloves', 'r', 'h', 't'), (2, 'Boots', 'r', 'h', 't')"
    )
    conn.execute("INSERT INTO quest_choices VALUES (1, 'k', 'done', 'user', 't')")
    before = _dump(conn)

    _migrate_pair(conn)

    assert _dump(conn) == before


def test_two_connections_migrating_at_once_both_succeed(conn, monkeypatch, tmp_path):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo", cid=1)
    _snap(conn, 1, path="a.xml", mtime=7)
    before = _dump(conn)

    # Hold both after their first version read, so both see 6 before either takes a lock.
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
        other = db.open(tmp_path / "coach.db")
        try:
            return db.migrate(other)
        finally:
            other.close()

    with ThreadPoolExecutor(2) as pool:
        results = [f.result() for f in [pool.submit(run), pool.submit(run)]]

    assert results == [15, 15]
    assert read_version(conn) == 15
    assert _dump(conn) == before
    assert len(_pairs(conn)) == 1


def test_v7_seq_follows_time_and_a_capture_wins_a_tie(conn, monkeypatch):
    _apply_v6(conn, monkeypatch)
    _char(conn, "Solo", cid=1)
    old, tie, new = (f"2026-0{m}-01T00:00:00+00:00" for m in (1, 2, 3))
    _snap(conn, 1, at=new)  # id order is not time order
    _snap(conn, 2, at=tie, role="guide")
    _snap(conn, 3, at=old)
    conn.executemany(
        "INSERT INTO captured_gear (id, character_id, slot, raw, item_hash, ts) "
        "VALUES (?, 1, ?, 'r', 'h', ?)",
        [(1, "Gloves", tie), (2, "Boots", "2026-04-01T00:00:00+00:00")],
    )

    assert db.migrate(conn) == 15

    rows = conn.execute(
        "SELECT seq, 'snap', id FROM snapshots UNION ALL "
        "SELECT seq, 'gear', id FROM captured_gear ORDER BY 1"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        (1, "snap", 3),
        (2, "snap", 2),
        (3, "gear", 1),  # same time as snapshot 2: the capture is later
        (4, "snap", 1),
        (5, "gear", 2),
    ]


_PAIR = "INSERT INTO tracked_pairs (name, character_id, active, created_at) VALUES (?, 1, ?, 't')"


def test_v7_allows_only_one_active_pair(conn):
    db.migrate(conn)
    _char(conn, "Solo", cid=1)
    conn.execute(_PAIR, ("a", 1))
    conn.execute(_PAIR, ("b", 0))
    conn.execute(_PAIR, ("c", 0))  # any number of inactive pairs
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(_PAIR, ("d", 1))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE tracked_pairs SET active = 1 WHERE name = 'b'")


@pytest.mark.parametrize(
    "columns",
    [
        {"name": "A"},  # taken, ignoring case
        {"character_id": 99},
        {"active": 2},
        {"build_kind": "bogus", "build_path": "p"},
        {"build_kind": "code"},  # no snapshot
        {"build_kind": "code", "build_snapshot_id": 1, "build_path": "p"},
        {"build_kind": "save"},  # no path
        {"build_kind": "planner"},
        {"build_snapshot_id": 99},
        {"guide_kind": "save"},
        {"guide_kind": "code"},
        {"guide_kind": "planner"},
        {"guide_snapshot_id": 99},
    ],
)
def test_v7_refuses_bad_pairs(conn, columns):
    db.migrate(conn)
    _char(conn, "Solo", cid=1)
    _snap(conn, 1)
    conn.execute(_PAIR, ("a", 0))
    row = {"name": "b", "character_id": 1, "created_at": "t"} | columns
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            f"INSERT INTO tracked_pairs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        )


def test_v7_keeps_the_character_and_snapshots_a_pair_uses(conn):
    db.migrate(conn)
    _char(conn, "Solo", cid=1)
    _snap(conn, 1)
    _snap(conn, 2, role="guide")
    conn.execute(
        "INSERT INTO tracked_pairs (name, character_id, build_kind, build_snapshot_id, "
        "guide_kind, guide_snapshot_id, created_at) VALUES ('a', 1, 'code', 1, 'code', 2, 't')"
    )
    for sql in (
        "DELETE FROM characters WHERE id = 1",
        "DELETE FROM snapshots WHERE id = 1",
        "DELETE FROM snapshots WHERE id = 2",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(sql)


# --- 0008: which character a check was for -----------------------------------------------------


def _apply_v7(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:7])
    assert db.migrate(conn) == 7
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)


def _evaluations(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM evaluations ORDER BY id")]


def test_v8_keeps_old_evaluations_with_no_character(conn, monkeypatch):
    _apply_v7(conn, monkeypatch)
    _char(conn, "Solo", cid=1)
    _snap(conn, 1)
    conn.execute("INSERT INTO items_seen (id, hash, raw, ts) VALUES (3, 'h', 'raw', 't0')")
    conn.execute(
        "INSERT INTO evaluations (id, item_id, snapshot_id, method, verdict, verdict_json) "
        "VALUES (5, 3, 1, 'rough', 'skip', '{}'), (6, 3, 1, 'pob', 'upgrade', NULL)"
    )
    before = _evaluations(conn)

    assert db.migrate(conn) == 15

    assert _evaluations(conn) == [row | {"character_id": None, "stale": 0} for row in before]
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    schema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    after = _evaluations(conn)

    assert db.migrate(conn) == 15  # a second run changes nothing

    assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == schema
    assert _evaluations(conn) == after
    assert conn.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] == 15


def test_v8_deleting_a_character_keeps_its_evaluations(conn):
    db.migrate(conn)
    _char(conn, "Solo", cid=1)
    _snap(conn, 1)
    conn.execute("INSERT INTO items_seen (id, hash, raw, ts) VALUES (3, 'h', 'raw', 't0')")
    insert = (
        "INSERT INTO evaluations (item_id, snapshot_id, method, verdict, character_id) "
        "VALUES (3, 1, 'rough', 'skip', ?)"
    )
    with pytest.raises(sqlite3.IntegrityError):  # no such character
        conn.execute(insert, (99,))
    conn.execute(insert, (1,))

    conn.execute("DELETE FROM characters WHERE id = 1")

    assert [r["character_id"] for r in _evaluations(conn)] == [None]


# --- 0009: a remade character ------------------------------------------------------------------


def test_v9_keeps_rows_and_asks_nothing(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:8])
    assert db.migrate(conn) == 8
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    _char(conn, "Solo", cid=1)
    conn.execute(
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
        "VALUES (1, 'Boots', 'r', 'h', 't')"
    )
    conn.execute("INSERT INTO items_seen (id, hash, raw, ts) VALUES (3, 'h', 'raw', 't0')")
    conn.execute(
        "INSERT INTO evaluations (item_id, method, verdict, character_id) "
        "VALUES (3, 'rough', 'skip', 1)"
    )

    assert db.migrate(conn) == 15

    for table in ("captured_gear", "evaluations"):
        assert [r["stale"] for r in conn.execute(f"SELECT stale FROM {table}")] == [0]


# --- 0010: tree edits ---------------------------------------------------------------------------


@pytest.mark.parametrize("old", [8, 9])
def test_v10_keeps_old_tree_revisions(conn, monkeypatch, old):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:old])
    assert db.migrate(conn) == old
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    _char(conn, "Solo", cid=1)
    conn.execute(_PAIR, ("a", 1))
    conn.execute(
        "INSERT INTO tree_revisions (character_id, source, tree_version, nodes, created_at) "
        "VALUES (1, 'pob', '0_4', '[1,2]', 't')"
    )
    before = dict(conn.execute("SELECT * FROM tree_revisions").fetchone())

    assert db.migrate(conn) == 15

    after = dict(conn.execute("SELECT * FROM tree_revisions").fetchone())
    assert after == before | {"pair_id": None, "build_ref": "", "base_key": "", "log_seen": "[]"}
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    indexes = {r["name"] for r in conn.execute("PRAGMA index_list(tree_revisions)")}
    assert "idx_tree_rev_pair" in indexes
    conn.execute("DELETE FROM tracked_pairs")  # a row from before 0010 belongs to no pair
    assert conn.execute("SELECT COUNT(*) FROM tree_revisions").fetchone()[0] == 1


# --- 0011: the chosen main skill ---------------------------------------------------------------


def _all_rows(conn):
    """Every row of every table but the version rows and the new tables since."""
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {
        table: [dict(r) for r in conn.execute(f"SELECT * FROM {table}")]
        for table in names
        if table not in ("schema_version", "own_facts", "gem_edits")
    }


def test_v11_keeps_every_row_and_starts_automatic(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:10])
    assert db.migrate(conn) == 10
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    _char(conn, "StormWitch", cid=1)
    _char(conn, "BowAlt", cid=2)
    _snap(conn, 1, path=r"C:\builds\Spark Witch.xml", mtime=1_790_000_000_000_000_000)
    _snap(conn, 2, role="guide")
    conn.execute(
        "INSERT INTO tracked_pairs (id, name, character_id, active, build_kind, build_path, "
        "build_snapshot_id, build_mtime_ns, guide_kind, guide_snapshot_id, stage_pin, created_at) "
        "VALUES (1, 'Spark Witch', 1, 1, 'save', ?, 1, 1790000000000000000, 'code', 2, '2', "
        "'2026-12-01T18:00:00+00:00'), "
        "(2, 'Bow alt', 2, 0, NULL, NULL, NULL, NULL, NULL, NULL, NULL, "
        "'2026-12-02T18:00:00+00:00')",
        (r"C:\builds\Spark Witch.xml",),
    )
    conn.execute(
        "INSERT INTO tree_revisions (character_id, pair_id, build_ref, base_key, source, "
        "tree_version, nodes, created_at) VALUES (1, 1, 'code', 'k', 'editor', '0_4', '[1]', 't')"
    )
    conn.execute(
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
        "VALUES (1, 'Boots', 'r', 'h', 't')"
    )
    before = _all_rows(conn)

    assert db.migrate(conn) == 15

    after = _all_rows(conn)
    assert [p.pop("main_skills") for p in after["tracked_pairs"]] == [None, None]
    assert after == before
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.migrate(conn) == 15  # a second run changes nothing


def test_v11_fresh_database_has_a_nullable_text_column(conn):
    assert db.migrate(conn) == 15
    (col,) = [
        r for r in conn.execute("PRAGMA table_info(tracked_pairs)") if r["name"] == "main_skills"
    ]
    assert (col["type"], col["notnull"], col["dflt_value"]) == ("TEXT", 0, None)


# --- 0012: the index behind the once-a-second "remade character" question -----------------------

# The query of core/services.py `_remade`, as written there.
_REMADE_SQL = "SELECT 1 FROM evaluations WHERE character_id = ? AND stale = 1"


def _plan(conn):
    return [r["detail"] for r in conn.execute(f"EXPLAIN QUERY PLAN {_REMADE_SQL}", (1,))]


def _assert_stale_index(conn):
    (index,) = [
        r
        for r in conn.execute("PRAGMA index_list(evaluations)")
        if r["name"] == "idx_evaluations_stale"
    ]
    assert index["partial"] == 1
    (step,) = _plan(conn)  # newer SQLite versions say COVERING INDEX here
    assert step.replace("COVERING ", "") == (
        "SEARCH evaluations USING INDEX idx_evaluations_stale (character_id=?)"
    )


def test_v12_keeps_every_row_and_adds_the_index(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:11])
    assert db.migrate(conn) == 11
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    _char(conn, "Solo", cid=1)
    conn.execute("INSERT INTO items_seen (id, hash, raw, ts) VALUES (3, 'h', 'raw', 't0')")
    conn.executemany(
        "INSERT INTO evaluations (item_id, method, verdict, character_id, stale) "
        "VALUES (3, 'rough', 'skip', ?, ?)",
        [(1, 0), (1, 1), (1, 2), (None, 0)],
    )
    before = _all_rows(conn)
    assert not any("idx_evaluations_stale" in line for line in _plan(conn))

    assert db.migrate(conn) == 15

    assert _all_rows(conn) == before
    _assert_stale_index(conn)
    assert len(conn.execute(_REMADE_SQL, (1,)).fetchall()) == 1
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert db.migrate(conn) == 15  # a second run changes nothing


def test_v12_fresh_database_has_the_index(conn):
    assert db.migrate(conn) == 15
    _assert_stale_index(conn)


# --- 0013: saved AI chats -----------------------------------------------------------------------


def test_v13_keeps_old_chats(conn, monkeypatch):
    all_migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations[:12])
    assert db.migrate(conn) == 12
    monkeypatch.setattr(db, "_migrations", lambda: all_migrations)
    conn.execute("INSERT INTO ai_threads (id, title, created_at) VALUES (4, 'Better?', 't0')")
    conn.execute(
        "INSERT INTO ai_messages (thread_id, role, content, ts) "
        "VALUES (4, 'user', 'Better?', 't0'), (4, 'assistant', 'Yes.', 't1')"
    )
    before = _all_rows(conn)

    assert db.migrate(conn) == 15

    after = _all_rows(conn)
    assert [t.pop("character") for t in after["ai_threads"]] == [None]
    for message in after["ai_messages"]:
        assert [message.pop(k) for k in ("backend", "model", "problem")] == [None] * 3
    assert after == before
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.migrate(conn) == 15  # a second run changes nothing
