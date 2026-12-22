"""The stored tree edits: which tree counts (plan §3.2) and the writes (§3.3)."""

import os
from dataclasses import replace

import pytest

from poecoach.core import pairs, treestore
from poecoach.ingest.pobxml import SpecData, bare_xml, read_spec, write_spec
from poecoach.storage import db

POB = SpecData(
    class_internal_id=7,
    ascendancy_internal_id="Witch3",
    tree_version="0_4",
    nodes=(1, 2, 3),
    weapon_sets={1: (3,), 2: ()},
    attributes={"str": (2,), "dex": (), "int": ()},
)
MINE = replace(POB, nodes=(1, 2, 3, 4), attributes={"str": (2,), "dex": (), "int": (4,)})
POB2 = replace(POB, nodes=(1, 2, 3, 9))  # the save's tree changed
REF = "code"


@pytest.fixture
def conn(tmp_path):
    c = db.open(tmp_path / "coach.db")
    db.migrate(c)
    c.execute("INSERT INTO characters (id, name) VALUES (1, 'Bob')")
    _pair(c, "a")
    yield c
    c.close()


def _pair(conn, name):
    return conn.execute(
        "INSERT INTO tracked_pairs (name, character_id, created_at) VALUES (?, 1, 't')", (name,)
    ).lastrowid


def _read(conn, base=POB, pair=1, ref=REF):
    return treestore.read(conn, pair, ref, base)


def _edit(conn, tree=MINE, base=POB, log_seen=(), pair=1, ref=REF):
    treestore.save_edit(conn, pair, ref, base, tree, log_seen)


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM tree_revisions").fetchone()[0]


def _pob(base):
    return treestore.TreeChoice(base)


# --- §3.2: one rule decides the tree ------------------------------------------------------------


def test_no_row_gives_the_pob_tree(conn):
    assert _read(conn) == _pob(POB)


def test_editor_row_with_the_same_base_gives_the_edits(conn):
    _edit(conn, log_seen=(5, 4, 5))
    assert _read(conn) == treestore.TreeChoice(
        MINE, edited=True, log_seen=frozenset({4, 5}), can_undo=True
    )


def test_editor_row_with_another_base_gives_pob_and_asks(conn):
    _edit(conn, log_seen=(5,))
    assert _read(conn, POB2) == treestore.TreeChoice(POB2, question="pob_changed")


def test_no_question_when_both_trees_are_equal(conn):
    _edit(conn)
    same = replace(MINE, nodes=(4, 3, 2, 1))  # the user made the same change in PoB
    assert _read(conn, same) == _pob(same)


def test_pob_row_gives_pob_without_a_question(conn):
    _edit(conn)
    assert treestore.use_pob(conn, 1, REF, POB)
    assert _read(conn) == treestore.TreeChoice(POB, can_undo=True)
    assert _read(conn, POB2) == _pob(POB2)


def test_an_edit_keeps_ascendancy_version_and_weapon_sets(conn):
    tree = replace(MINE, ascendancy_internal_id="Witch1", weapon_sets={1: (3,), 2: (4,)})
    _edit(conn, tree)
    assert _read(conn).spec == tree
    row = conn.execute("SELECT * FROM tree_revisions").fetchone()
    assert (row["character_id"], row["source"], row["pair_id"]) == (1, "editor", 1)
    assert row["base_key"] == treestore.base_key(POB)


def test_writing_for_a_pair_that_is_gone_fails(conn):
    with pytest.raises(db.sqlite3.IntegrityError):
        _edit(conn, pair=99)


# --- §3.3: undo, keep, replace ------------------------------------------------------------------


def test_undo_an_edit_goes_back_one_step(conn):
    _edit(conn)
    _edit(conn, replace(MINE, nodes=(1, 2)))
    assert treestore.undo(conn, 1, REF, POB)
    assert _read(conn).spec == MINE
    assert treestore.undo(conn, 1, REF, POB)
    assert _read(conn) == _pob(POB)
    assert not treestore.undo(conn, 1, REF, POB)


def test_undo_a_reset_brings_the_edits_back(conn):
    _edit(conn)
    treestore.use_pob(conn, 1, REF, POB)
    assert treestore.undo(conn, 1, REF, POB)
    assert _read(conn).spec == MINE


def test_use_pob_answers_the_question_and_can_be_undone(conn):
    _edit(conn)
    assert treestore.use_pob(conn, 1, REF, POB2)
    assert _read(conn, POB2) == treestore.TreeChoice(POB2, can_undo=True)
    assert treestore.undo(conn, 1, REF, POB2)
    assert _read(conn, POB2).question == "pob_changed"


def test_use_pob_with_nothing_to_replace_writes_nothing(conn):
    assert not treestore.use_pob(conn, 1, REF, POB)
    _edit(conn)
    treestore.use_pob(conn, 1, REF, POB)
    assert not treestore.use_pob(conn, 1, REF, POB)
    assert _count(conn) == 2


def test_keep_mine_and_its_undo(conn):
    _edit(conn, log_seen=(5,))
    assert treestore.keep_mine(conn, 1, REF, POB2)
    assert _read(conn, POB2) == treestore.TreeChoice(
        MINE, edited=True, log_seen=frozenset({5}), can_undo=True
    )
    assert _count(conn) == 2
    assert treestore.undo(conn, 1, REF, POB2)
    assert _read(conn, POB2).question == "pob_changed"


def test_keep_mine_without_a_question_writes_nothing(conn):
    assert not treestore.keep_mine(conn, 1, REF, POB)
    _edit(conn)
    assert not treestore.keep_mine(conn, 1, REF, POB)
    assert _count(conn) == 1


def test_undo_is_refused_when_the_base_is_not_current(conn):
    _edit(conn)
    assert not treestore.undo(conn, 1, REF, POB2)
    treestore.use_pob(conn, 1, REF, POB)
    assert not treestore.undo(conn, 1, REF, POB2)
    assert _count(conn) == 2


# --- the key and who sees the edits -------------------------------------------------------------


def test_a_gear_only_change_keeps_the_key_and_the_edits(conn):
    before = write_spec(bare_xml(), POB)
    after = before.replace('<ItemSet id="1"', '<Item id="1">Rarity: RARE</Item><ItemSet id="1"')
    assert after != before
    assert treestore.base_key(read_spec(after)) == treestore.base_key(read_spec(before))
    _edit(conn, base=read_spec(before))
    assert _read(conn, read_spec(after)).edited


@pytest.mark.parametrize(
    "change",
    [
        {"class_internal_id": 8},
        {"ascendancy_internal_id": "Witch1"},
        {"tree_version": "0_5"},
        {"nodes": (1, 2)},
        {"weapon_sets": {1: (), 2: (3,)}},
        {"attributes": {"dex": (2,)}},
    ],
)
def test_every_part_of_the_tree_changes_the_key(change):
    assert treestore.base_key(replace(POB, **change)) != treestore.base_key(POB)


def test_order_and_empty_entries_do_not_change_the_key():
    other = replace(POB, nodes=(3, 1, 2), weapon_sets={1: (3,)}, attributes={"str": (2,)})
    assert treestore.base_key(other) == treestore.base_key(POB)


def test_another_pair_or_build_never_sees_the_edits(conn):
    other = _pair(conn, "b")  # same character
    save = treestore.build_ref("save", "C:/Builds/a.xml")
    _edit(conn)
    for pair, ref in [(other, REF), (1, save)]:
        assert _read(conn, pair=pair, ref=ref) == _pob(POB)
        assert _read(conn, POB2, pair=pair, ref=ref) == _pob(POB2)
        assert not treestore.undo(conn, pair, ref, POB)
        assert not treestore.keep_mine(conn, pair, ref, POB2)
        assert not treestore.use_pob(conn, pair, ref, POB)
    _edit(conn, replace(MINE, nodes=(1,)), pair=other)
    _edit(conn, replace(MINE, nodes=(2,)), ref=save)
    assert _read(conn).spec == MINE  # still there on going back to the first build


def test_deleting_a_pair_removes_its_rows_and_a_reused_id_sees_none(conn):
    other = _pair(conn, "b")
    _edit(conn)
    _edit(conn, pair=other)
    pairs.delete_pair(conn, other)
    assert [r[0] for r in conn.execute("SELECT pair_id FROM tree_revisions")] == [1]
    assert _pair(conn, "c") == other
    assert _read(conn, pair=other) == _pob(POB)


def test_writes_stay_in_the_callers_transaction(conn):
    with pytest.raises(RuntimeError), pairs.transaction(conn):
        _edit(conn)
        raise RuntimeError
    assert _count(conn) == 0


def test_build_ref():
    assert treestore.build_ref("code", None) == "code"
    path = "C:/Builds/A.xml"
    assert treestore.build_ref("save", path) == "save:" + os.path.normcase(path)
    assert treestore.build_ref("planner", path) is None
    assert treestore.build_ref(None, None) is None
