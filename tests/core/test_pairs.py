import os
import sqlite3
from pathlib import Path

import pytest

from poecoach.core import pairs
from poecoach.storage import db


@pytest.fixture
def conn(tmp_path):
    c = db.open(tmp_path / "coach.db")
    db.migrate(c)
    yield c
    c.close()


def _character(conn, name, own=0, last_seen=None, cls="Witch", asc=None, level=None) -> int:
    return conn.execute(
        "INSERT INTO characters (name, class, ascendancy, level, last_seen, own) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (name, cls, asc, level, last_seen, own),
    ).lastrowid


def _snapshot(conn, sha="s", role="mine", source="code", level=50) -> int:
    return conn.execute(
        "INSERT INTO snapshots (source, taken_at, xml, role, sha256, level, seq) "
        f"VALUES (?, '2026-01-01T00:00:00+00:00', '<x/>', ?, ?, ?, {pairs.NEXT_SEQ})",
        (source, role, sha, level),
    ).lastrowid


def _capture(conn, cid, slot, raw="item"):
    conn.execute(
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts, seq) "
        f"VALUES (?, ?, ?, 'h', 't', {pairs.NEXT_SEQ}) "
        "ON CONFLICT(character_id, slot) DO UPDATE SET raw = excluded.raw, seq = excluded.seq",
        (cid, slot, raw),
    )


def _count(conn, table) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _active(conn) -> list[int]:
    return [r["id"] for r in conn.execute("SELECT id FROM tracked_pairs WHERE active = 1")]


def _code(code, call):
    with pytest.raises(pairs.PairError) as e:
        call()
    assert e.value.code == code and str(e.value)


def test_create_marks_the_character_own_and_names_the_pair(conn):
    _character(conn, "Jane", asc="Lich", level=9)
    first = pairs.create_pair(conn, " Jane ")
    second = pairs.create_pair(conn, "Jane")
    third = pairs.create_pair(conn, "Typed", name="  Boss build ")
    got = {r["id"]: pairs.to_pair(r) for r in pairs.pair_rows(conn)}
    assert (got[first].name, got[second].name, got[third].name) == (
        "Jane",
        "Jane 2",
        "Boss build",
    )
    assert (got[first].class_, got[first].level) == ("Lich", 9)
    assert (got[first].build, got[first].guide, got[first].active) == (None, None, False)
    assert [r["own"] for r in conn.execute("SELECT own FROM characters")] == [1, 1]
    assert _active(conn) == []


def test_bad_names_and_characters_change_nothing(conn):
    pid = pairs.create_pair(conn, "Jane", name="Main")
    for bad in ("", "  ", pairs.PLACEHOLDER, "x" * 61):
        _code("bad_character", lambda bad=bad: pairs.create_pair(conn, bad))
    _code("name_taken", lambda: pairs.create_pair(conn, "New", name="MAIN"))
    for bad in ("", "x" * 61):
        _code("bad_name", lambda bad=bad: pairs.create_pair(conn, "New", name=bad))
    assert (_count(conn, "characters"), _count(conn, "tracked_pairs")) == (1, 1)
    pairs.rename_pair(conn, pid, "main")  # its own name in another case
    pairs.rename_pair(conn, pid, "x" * 60)
    other = pairs.create_pair(conn, "Jane")
    _code("name_taken", lambda: pairs.rename_pair(conn, other, "X" * 60))


def test_unknown_pair(conn):
    for call in (
        lambda: pairs.pair_row(conn, 9),
        lambda: pairs.rename_pair(conn, 9, "a"),
        lambda: pairs.activate_pair(conn, 9),
        lambda: pairs.delete_pair(conn, 9),
        lambda: pairs.set_build(conn, 9, None),
        lambda: pairs.set_guide(conn, 9, None),
    ):
        _code("unknown_pair", call)
    _code("no_pair", lambda: pairs.set_stage_pin(conn, 1))


def test_activating_one_pair_deactivates_the_other(conn):
    a = pairs.create_pair(conn, "A", activate=True)
    b = pairs.create_pair(conn, "B")
    assert _active(conn) == [a]
    pairs.activate_pair(conn, b)
    assert _active(conn) == [b] and pairs.active_row(conn)["character"] == "B"
    pairs.activate_pair(conn, b)
    _code("unknown_pair", lambda: pairs.activate_pair(conn, 99))
    assert _active(conn) == [b]
    c = pairs.create_pair(conn, "C", activate=True)
    assert _active(conn) == [c]


def test_writers_join_the_callers_transaction(conn):
    with pytest.raises(sqlite3.IntegrityError), pairs.transaction(conn):
        pid = pairs.create_pair(conn, "A", activate=True)
        pairs.set_build(conn, pid, "save")  # no path: refused by the table
    assert (_count(conn, "characters"), _count(conn, "tracked_pairs")) == (0, 0)
    assert not conn.in_transaction


def test_deleting_a_pair_removes_only_its_own_row(conn):
    a = pairs.create_pair(conn, "A", activate=True)
    b = pairs.create_pair(conn, "A")
    cid = pairs.pair_row(conn, a)["character_id"]
    pairs.set_build(conn, a, "code", snapshot_id=_snapshot(conn))
    _capture(conn, cid, "Helmet")
    conn.execute("INSERT INTO quest_choices VALUES (?, 'q', 'done', 'user', 't')", (cid,))
    tables = ("characters", "captured_gear", "quest_choices", "snapshots")
    before = [_count(conn, t) for t in tables]
    pairs.delete_pair(conn, a)
    assert [r["id"] for r in pairs.pair_rows(conn)] == [b]
    assert [_count(conn, t) for t in tables] == before
    assert _active(conn) == []  # nothing else is chosen instead


def test_sources_and_their_state(conn, tmp_path):
    pid = pairs.create_pair(conn, "A")
    save = tmp_path / "Jane.xml"
    save.write_text("x")
    os.utime(save, ns=(10**18, 10**18))
    pairs.set_build(conn, pid, "save", save)

    def build():
        return pairs.to_pair(pairs.pair_row(conn, pid)).build

    assert (build().state, build().label, build().level) == ("changed", "Jane", None)  # never read
    pairs.set_build(conn, pid, "save", save, _snapshot(conn), 10**18)
    assert (build().state, build().path) == ("ok", save)
    assert build().at == "2001-09-09T01:46:40+00:00"
    os.utime(save, ns=(2 * 10**18, 2 * 10**18))
    assert build().state == "changed"
    save.unlink()
    assert (build().state, build().at) == ("missing", None)

    sid = _snapshot(conn, "c", level=45)
    pairs.set_build(conn, pid, "code", snapshot_id=sid)
    assert (build().state, build().label, build().level, build().snapshot_id) == (
        "ok",
        "Pasted code",
        45,
        sid,
    )
    pairs.set_build(conn, pid, None)
    assert build() is None


def test_guide_and_stage_pin(conn, tmp_path):
    pid = pairs.create_pair(conn, "A", activate=True)
    pairs.set_stage_pin(conn, "Act 2")
    assert pairs.pair_row(conn, pid)["stage_pin"] == '"Act 2"'
    guide = tmp_path / "g.build"
    guide.write_text("x")
    pairs.set_guide(conn, pid, "planner", guide)
    row = pairs.pair_row(conn, pid)
    assert row["stage_pin"] is None
    assert pairs.to_pair(row).guide.state == "ok"
    guide.unlink()
    assert pairs.to_pair(pairs.pair_row(conn, pid)).guide.state == "missing"
    pairs.set_stage_pin(conn, 2)
    pairs.set_stage_pin(conn, None)
    assert pairs.pair_row(conn, pid)["stage_pin"] is None
    # a fallback snapshot with no kind is not a chosen guide
    pairs.set_guide(conn, pid, None, snapshot_id=_snapshot(conn, role="guide"))
    assert pairs.to_pair(pairs.pair_row(conn, pid)).guide is None


def test_a_later_import_hides_only_the_slots_it_supplies(conn):
    cid = _character(conn, "A")
    for slot in ("Helmet", "Gloves", "Jewel:1"):
        _capture(conn, cid, slot)
    sid = _snapshot(conn)
    supplied = {"Helmet": "raw", "Jewel:1": "raw"}  # Gloves left empty

    def shown():
        return set(pairs.visible_captures(conn, cid, sid, supplied))

    assert shown() == {"Gloves", "Jewel:1"}
    assert set(pairs.visible_captures(conn, cid, None, ())) == {"Helmet", "Gloves", "Jewel:1"}
    assert _count(conn, "captured_gear") == 3  # hidden, not deleted
    _capture(conn, cid, "Helmet", "newer")
    assert shown() == {"Helmet", "Gloves", "Jewel:1"}
    assert pairs.visible_captures(conn, cid, sid, supplied)["Helmet"] == ("newer", "t")


def test_a_capture_wins_a_seq_tie(conn):
    cid = _character(conn, "A")
    _capture(conn, cid, "Helmet")
    sid = _snapshot(conn)
    conn.execute("UPDATE captured_gear SET seq = 7")
    conn.execute("UPDATE snapshots SET seq = 7")
    assert "Helmet" in pairs.visible_captures(conn, cid, sid, {"Helmet"})


def test_pair_state(conn):
    state = pairs.pair_state(pairs.pair_rows(conn), "A")
    assert (state.status, state.pair, state.playing_pair_ids) == ("none_saved", None, ())
    a = pairs.create_pair(conn, "A")
    a2 = pairs.create_pair(conn, "A")
    b = pairs.create_pair(conn, "B")
    assert pairs.pair_state(pairs.pair_rows(conn), None).status == "none_active"
    pairs.activate_pair(conn, b)
    rows = pairs.pair_rows(conn)
    assert pairs.pair_state(rows, None).status == "ok"
    assert pairs.pair_state(rows, "B").status == "ok"
    state = pairs.pair_state(rows, "A")
    assert (state.status, state.pair.id, state.playing_pair_ids) == ("other_character", b, (a, a2))


def test_detected_characters(conn):
    _character(conn, pairs.PLACEHOLDER)
    _character(conn, "Old", own=1, last_seen="2026-01-01T00:00:00")
    _character(conn, "Party", last_seen="2026-02-01T00:00:00")
    _character(conn, "Listed", level=3)
    got = pairs.detected_characters(conn, ["Listed", "Unseen"], "Old")
    assert [(c.name, c.own, c.playing) for c in got] == [
        ("Party", False, False),
        ("Old", True, True),
        ("Listed", True, False),
        ("Unseen", True, False),
    ]
    assert got[-1].class_ is None and got[0].class_ == "Witch"


def test_stored_codes_are_the_newest_per_xml_and_role(conn):
    _snapshot(conn, "a")
    b = _snapshot(conn, "b", level=75)
    a2 = _snapshot(conn, "a")
    _snapshot(conn, "save", source="import")
    g = _snapshot(conn, "a", role="guide")
    assert [s.snapshot_id for s in pairs.stored_codes(conn, "mine")] == [a2, b]
    assert [s.snapshot_id for s in pairs.stored_codes(conn, "guide")] == [g]
    assert pairs.stored_codes(conn, "mine")[1].level == 75
    assert pairs.stored_codes(conn, "mine")[0].path is None


def test_next_seq_counts_both_tables(conn):
    cid = _character(conn, "A")
    _capture(conn, cid, "Helmet")
    _snapshot(conn)
    _capture(conn, cid, "Helmet")
    assert conn.execute("SELECT seq FROM captured_gear").fetchone()[0] == 3


def test_module_does_not_import_qt():
    assert "PySide6" not in Path(pairs.__file__).read_text(encoding="utf-8")


def test_a_typed_name_in_another_case_is_the_stored_character(conn):
    _character(conn, "Jane_Lich", own=1)
    pairs.create_pair(conn, "jane_lich", activate=True)
    assert [r["name"] for r in conn.execute("SELECT name FROM characters")] == ["Jane_Lich"]
    assert pairs.pair_row(conn, 1)["character"] == "Jane_Lich"


def test_an_exact_spelling_beats_a_case_match(conn):
    _character(conn, "Jane", own=1, last_seen="2026-02-01")
    _character(conn, "jane", own=1, last_seen="2026-01-01")
    pairs.create_pair(conn, "jane")
    assert pairs.pair_row(conn, 1)["character"] == "jane"


def test_every_pair_error_is_under_eight_words(conn):
    pairs.create_pair(conn, "A")
    calls = [
        lambda: pairs.create_pair(conn, " "),
        lambda: pairs.create_pair(conn, "B", "A"),
        lambda: pairs.create_pair(conn, "B", "x" * 61),
        lambda: pairs.pair_row(conn, 99),
        lambda: pairs.set_stage_pin(conn, 1),
    ]
    for call in calls:
        with pytest.raises(pairs.PairError) as e:
            call()
        assert len(str(e.value).split()) < 8
