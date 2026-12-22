"""The stored main skill choice: what reads back, and what reads as never chosen (plan §6.1)."""

import json

import pytest

from poecoach.core import mainstore, pairs
from poecoach.core.mainskill import SkillDps, choose
from poecoach.storage import db

ICE = SkillDps(1, 0, "IceShotPlayer", "Ice Shot", value=5.0, unit="per_s", supports=("g1", "g2"))
SNIPE = SkillDps(2, 0, "SnipePlayer", "Snipe", value=9.0, unit="per_s")
ARC = SkillDps(3, 0, "ArcPlayer", "Arc", value=3.0, unit="per_s")
SPARK = SkillDps(4, 0, "SparkPlayer", "Spark", value=2.0, unit="per_s")
REF = r"save:c:\builds\bow.xml"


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
        "INSERT INTO tracked_pairs (name, character_id, build_kind, build_path, created_at) "
        "VALUES (?, 1, 'save', 'bow.xml', 't')",
        (name,),
    ).lastrowid


def _stored(skill):
    return {
        "id": skill.id,
        "name": skill.name,
        "supports": list(skill.supports),
        "group": skill.group,
        "index": skill.index,
    }


def _raw(conn, text, pair=1):
    conn.execute("UPDATE tracked_pairs SET main_skills = ? WHERE id = ?", (text, pair))


def test_never_chosen_reads_as_none(conn):
    assert mainstore.read(conn, 1, REF) is None


def test_a_row_without_positions_still_reads(conn):
    old = [{"id": "IceShotPlayer", "name": "Ice Shot", "supports": []}]
    _raw(conn, json.dumps({"build_ref": REF, "skills": old}))
    assert mainstore.read(conn, 1, REF) == old


def test_a_choice_reads_back_main_first(conn):
    mainstore.save(conn, 1, REF, (ICE, SNIPE, ARC))
    assert mainstore.read(conn, 1, REF) == [_stored(ICE), _stored(SNIPE), _stored(ARC)]
    (text,) = conn.execute("SELECT main_skills FROM tracked_pairs").fetchone()
    assert json.loads(text) == {"build_ref": REF, "skills": mainstore.read(conn, 1, REF)}


def test_what_is_read_is_what_choose_takes(conn):
    mainstore.save(conn, 1, REF, (SNIPE, ICE))
    got = choose((ICE, SNIPE), (1, 0), None, mainstore.read(conn, 1, REF))
    assert (got.state, got.main, got.extras) == ("chosen", SNIPE, (ICE,))


def test_save_replaces_and_clear_goes_back_to_automatic(conn):
    mainstore.save(conn, 1, REF, (ICE, SNIPE))
    mainstore.save(conn, 1, REF, (ARC,))
    assert mainstore.read(conn, 1, REF) == [_stored(ARC)]
    mainstore.clear(conn, 1)
    assert mainstore.read(conn, 1, REF) is None
    assert conn.execute("SELECT main_skills FROM tracked_pairs").fetchone()[0] is None


@pytest.mark.parametrize("skills", [(), (ICE, SNIPE, ARC, SPARK)])
def test_save_refuses_none_or_more_than_three(conn, skills):
    mainstore.save(conn, 1, REF, (ICE,))
    with pytest.raises(ValueError):
        mainstore.save(conn, 1, REF, skills)
    assert mainstore.read(conn, 1, REF) == [_stored(ICE)]


def test_another_build_of_the_pair_reads_as_never_chosen(conn):
    mainstore.save(conn, 1, REF, (ICE,))
    assert mainstore.read(conn, 1, "code") is None
    assert mainstore.read(conn, 1, r"save:c:\builds\other.xml") is None
    assert mainstore.read(conn, 1, None) is None  # the pair has no PoB build now
    assert mainstore.read(conn, 1, REF) == [_stored(ICE)]  # kept for when it returns


def test_no_build_never_matches_a_value_without_a_build(conn):
    _raw(conn, json.dumps({"skills": [_stored(ICE)]}))
    assert mainstore.read(conn, 1, None) is None


def test_bad_utf8_text_reads_as_never_chosen(conn):
    conn.execute("UPDATE tracked_pairs SET main_skills = CAST(x'7bff' AS TEXT)")
    assert mainstore.read(conn, 1, REF) is None


def test_another_pair_with_the_same_save_has_its_own_choice(conn):
    other = _pair(conn, "b")
    mainstore.save(conn, 1, REF, (ICE,))
    assert mainstore.read(conn, other, REF) is None
    mainstore.save(conn, other, REF, (SNIPE,))
    assert mainstore.read(conn, 1, REF) == [_stored(ICE)]
    mainstore.clear(conn, 1)
    assert mainstore.read(conn, other, REF) == [_stored(SNIPE)]


def test_deleting_a_pair_removes_its_choice(conn):
    mainstore.save(conn, 1, REF, (ICE,))
    pairs.delete_pair(conn, 1)
    assert mainstore.read(conn, 1, REF) is None
    assert _pair(conn, "new") == 1  # the id is used again
    assert mainstore.read(conn, 1, REF) is None


def _doc(skills, ref=REF):
    return json.dumps({"build_ref": ref, "skills": skills})


GOOD = {"id": "IceShotPlayer", "name": "Ice Shot", "supports": ["g1"]}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "not json",
        b"\xff\xfe",
        "[" * 100_000,
        "null",
        "5",
        "[]",
        "{}",
        json.dumps({"build_ref": REF}),
        json.dumps({"skills": [GOOD]}),
        _doc(None),
        _doc([]),
        _doc({"0": GOOD}),
        _doc("IceShotPlayer"),
        _doc([GOOD] * 4),
        _doc(["IceShotPlayer"]),
        _doc([None]),
        _doc([{"name": "Ice Shot", "supports": []}]),
        _doc([{"id": "IceShotPlayer", "supports": []}]),
        _doc([{"id": "IceShotPlayer", "name": "Ice Shot"}]),
        _doc([GOOD | {"id": 4}]),
        _doc([GOOD | {"name": None}]),
        _doc([GOOD | {"supports": "g1"}]),
        _doc([GOOD | {"supports": [["g1"]]}]),
        _doc([GOOD, {}]),
        _doc([GOOD | {"group": "1"}]),
        _doc([GOOD | {"index": None}]),
    ],
)
def test_broken_or_unexpected_json_reads_as_never_chosen(conn, text):
    _raw(conn, text)
    assert mainstore.read(conn, 1, REF) is None
