"""Edits that PoB caught up with are forgotten; the log nodes the user removed are not."""

from dataclasses import replace

import pytest

from poecoach.core import treestore
from poecoach.ingest.pobxml import SpecData
from poecoach.storage import db

POB = SpecData(
    class_internal_id=7, ascendancy_internal_id="Witch3", tree_version="0_4", nodes=(1, 2, 3)
)
MINE = replace(POB, nodes=(1, 3))  # node 2 removed; the game log lists it
REF = "code"


@pytest.fixture
def conn(tmp_path):
    c = db.open(tmp_path / "coach.db")
    db.migrate(c)
    c.execute("INSERT INTO characters (id, name) VALUES (1, 'Bob')")
    c.execute("INSERT INTO tracked_pairs (name, character_id, created_at) VALUES ('a', 1, 't')")
    yield c
    c.close()


def _caught_up(conn):
    treestore.save_edit(conn, 1, REF, POB, MINE, (2,))
    return treestore.read(conn, 1, REF, MINE)  # the user made the same change in PoB


def test_removed_log_nodes_stay_removed_once_pob_matches(conn):
    for choice in (_caught_up(conn), treestore.read(conn, 1, REF, MINE)):
        assert choice == treestore.TreeChoice(MINE, log_seen=frozenset({2}))


def test_there_is_nothing_to_undo(conn):
    _caught_up(conn)
    assert treestore.undo(conn, 1, REF, MINE) is False
    assert treestore.use_pob(conn, 1, REF, MINE) is False


def test_a_later_pob_change_counts_without_a_question(conn):
    _caught_up(conn)
    later = replace(MINE, nodes=(1, 3, 9))
    assert treestore.read(conn, 1, REF, later) == treestore.TreeChoice(
        later, log_seen=frozenset({2})
    )


def test_an_edit_on_top_can_be_undone_back_to_it(conn):
    choice = _caught_up(conn)
    treestore.save_edit(conn, 1, REF, MINE, replace(MINE, nodes=(1, 3, 4)), choice.log_seen)
    assert treestore.undo(conn, 1, REF, MINE) is True
    assert treestore.read(conn, 1, REF, MINE) == treestore.TreeChoice(MINE, log_seen=frozenset({2}))


def test_without_log_nodes_nothing_is_kept(conn):
    treestore.save_edit(conn, 1, REF, POB, MINE)
    treestore.read(conn, 1, REF, MINE)
    assert conn.execute("SELECT COUNT(*) FROM tree_revisions").fetchone()[0] == 0


def test_use_pob_after_an_edit_on_top_keeps_the_removed_log_nodes(conn):
    choice = _caught_up(conn)
    treestore.save_edit(conn, 1, REF, MINE, replace(MINE, nodes=(1, 3, 4)), choice.log_seen)
    assert treestore.use_pob(conn, 1, REF, MINE) is True
    assert treestore.read(conn, 1, REF, MINE).log_seen == frozenset({2})
