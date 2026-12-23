"""core/ownbuild.py: the character without a PoB build."""

import dataclasses

import pytest
from synthetic_tree import (
    ATTRIBUTE,
    CLASS_START,
    LICH_NODES,
    LICH_START,
    make_layout,
    reg,
)

from poecoach.core.ownbuild import Assumed, gem_level, own_build, without_guess
from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import BuildFile, Passive, Skill
from poecoach.tree.budget import points_by_level
from poecoach.tree.graph import TreeGraph
from poecoach.tree.replay import Replay

LAYOUT = make_layout()
GRAPH = TreeGraph(LAYOUT)
CONTAGION = "Metadata/Items/Gem/SkillGemContagion"
DRAIN = "Metadata/Items/Gems/SkillGemEssenceDrain"
SWIFT = "Metadata/Items/Gems/SupportGemSwiftAffliction"


def stage(tmp_path, passives=(), skills=()):
    build = BuildFile(
        tmp_path / "g.build", "", "ACT 1 - G", "", "", "", tuple(passives), tuple(skills)
    )
    return Stage(0, "ACT 1", 1, 1, 1, 100, build)


def guide(tmp_path, count, *more, **kw):
    return stage(tmp_path, [*(Passive(f"reg{i}") for i in range(1, count + 1)), *more], **kw)


def log(level, sids, start=2):
    r = Replay()
    r.feed("level", {"character": "Me", "level": start, "class": "Witch"})
    for sid in sids:
        r.feed("passive_alloc", {"id": sid})
    if level != start:
        r.feed("level", {"character": "Me", "level": level, "class": "Witch"})
    return r.resolve("Me", LAYOUT)


def built(replayed, guide_stage, level=10, **kw):
    kw = {"class_": "Witch", "ascendancy": None} | kw
    return own_build(LAYOUT, GRAPH, level=level, replayed=replayed, stage=guide_stage, **kw)


def test_a_complete_log_is_the_tree(tmp_path):
    b = built(log(10, ["reg1", "reg2"]), guide(tmp_path, 9))
    assert set(b.spec.nodes) == {CLASS_START, reg(1), reg(2)}
    assert (b.spec.class_internal_id, b.spec.tree_version, b.level) == (1, "1_0", 10)
    assert b.logged is None and b.assumed == Assumed(gems=True)


def test_a_late_log_is_filled_from_the_guide_up_to_the_points(tmp_path):
    b = built(log(10, ["reg1", "reg3"], start=9), guide(tmp_path, 40))
    assert set(b.spec.nodes) == {CLASS_START, *(reg(i) for i in range(1, 10))}
    assert len(b.spec.nodes) - 1 == points_by_level(10) == 9
    assert (b.assumed.passives, b.assumed.unplaced) == (7, 0)
    assert set(b.logged.nodes) == {CLASS_START, reg(1), reg(2), reg(3)}  # reg3 needs reg2
    assert without_guess(b).spec == b.logged


def test_changes_the_log_gave_to_nobody(tmp_path):
    whole = log(10, [f"reg{i}" for i in range(1, 9)])
    # one point is left, reg9 is next to the tree, and reg12 can only be another character's
    b = built(dataclasses.replace(whole, unclear=(reg(9), reg(12))), guide(tmp_path, 40))
    assert set(b.spec.nodes) - set(b.logged.nodes) == {reg(9)}
    assert (b.assumed.passives, b.assumed.unplaced) == (1, 0)
    more = dataclasses.replace(whole.budget, points_total=20)  # from quests the log showed
    b = built(dataclasses.replace(whole, unclear=(reg(9), reg(10)), budget=more), None)
    assert (b.assumed.passives, b.assumed.unplaced) == (2, 0)
    few = log(30, ["reg1", "reg2"])  # a whole log: the other points aren't spent
    b = built(dataclasses.replace(few, unclear=(reg(3),)), guide(tmp_path, 40), level=30)
    assert set(b.spec.nodes) == {CLASS_START, reg(1), reg(2), reg(3)}
    assert not b.too_little and b.assumed.unplaced == 0
    b = built(dataclasses.replace(whole, lost=6), guide(tmp_path, 40))
    assert b.assumed.unplaced == 6 and b.too_little


def test_a_refunded_passive_never_comes_back(tmp_path):
    late = dataclasses.replace(log(10, ["reg1", "reg2"], start=9), refunds=(reg(3), reg(1)))
    b = built(late, guide(tmp_path, 40))
    assert set(b.spec.nodes) == {CLASS_START, reg(1), reg(2)}
    assert (b.assumed.passives, b.assumed.unplaced) == (0, points_by_level(10) - 2)


@pytest.mark.parametrize("start", [2, 9])
def test_passives_newer_than_the_tree_are_counted(tmp_path, start):
    b = built(log(10, ["reg1", "new1", "new2"], start=start), guide(tmp_path, 40))
    assert b.assumed.unplaced == 2
    assert b.assumed.passives == (0 if start == 2 else points_by_level(10) - 3)


def test_points_nobody_can_place_are_counted(tmp_path):
    b = built(log(10, ["reg1"], start=9), guide(tmp_path, 3))
    assert set(b.spec.nodes) == {CLASS_START, reg(1), reg(2), reg(3)}
    assert (b.assumed.passives, b.assumed.unplaced) == (2, 6)  # of 9 points
    assert b.too_little
    assert not built(log(10, ["reg1"], start=9), guide(tmp_path, 4)).too_little


@pytest.mark.parametrize("known", [0, 3])  # the guide shows none of the way, or part of it
def test_the_way_to_a_logged_passive_must_be_there(tmp_path, known):
    b = built(log(6, ["reg5"], start=5), guide(tmp_path, known), level=6)
    assert set(b.spec.nodes) == {CLASS_START, *(reg(i) for i in range(1, 6))}
    assert (b.assumed.passives, b.assumed.unplaced, b.logged) == (4, 0, None)


def test_passives_of_two_weapon_sets_share_their_points(tmp_path):
    passives = [Passive(f"reg{i}", weapon_set=1 + i % 2) for i in range(1, 11)]
    b = built(None, stage(tmp_path, passives), level=4)
    points = points_by_level(4)
    assert points < 10  # yet a point spent in one set is one to spend in the other too
    assert len(b.spec.nodes) - 1 == min(10, 2 * points) and b.assumed.unplaced == max(0, points - 5)


def test_a_guide_passive_for_later_is_not_assumed(tmp_path):
    late = Passive("reg3", level_interval=(20, 100))
    b = built(None, stage(tmp_path, [Passive("reg1"), Passive("reg2"), late]))
    assert reg(3) not in b.spec.nodes and b.assumed.passives == 2
    assert b.logged.nodes == (CLASS_START,)  # the log knows of none


def test_the_ascendancy_and_its_points(tmp_path):
    names = [Passive(f"AscendancyWitch3Notable{k}") for k in range(1, 5)]
    b = built(log(10, ["reg1"], start=9), stage(tmp_path, names), ascendancy="Lich")
    assert {LICH_START, *LICH_NODES} <= set(b.spec.nodes)
    assert built(log(10, ["reg1"]), None).spec.ascendancy_internal_id == ""


def test_weapon_set_passives_go_in_the_guides_set(tmp_path):
    passives = [Passive("reg1"), Passive("reg2", weapon_set=2)]
    passives += [Passive("reg3", weapon_set=1), Passive("reg3", weapon_set=2)]
    b = built(log(4, ["reg1", "reg2", "reg3"]), stage(tmp_path, passives), level=4)
    assert b.spec.weapon_sets == {2: (reg(2),)}


@pytest.mark.parametrize(
    ("class_", "known", "attributes", "guessed"),
    [
        ("Witch", {}, {"int": (ATTRIBUTE,)}, 1),
        ("Witch", {"dex": 1}, {"dex": (ATTRIBUTE,)}, 0),
        ("Witch", {"str": 1, "dex": 1}, {"int": (ATTRIBUTE,)}, 1),  # one was refunded: which?
    ],
)
def test_attribute_choices(class_, known, attributes, guessed):
    b = built(log(4, ["reg1", "reg2", "attr1"]), None, 4, class_=class_, attributes=known)
    assert {a: n for a, n in b.spec.attributes.items() if n} == attributes
    assert b.assumed.attributes == guessed


def test_gems_are_the_players_or_the_guides_for_now(tmp_path):
    skills = [
        Skill(CONTAGION, (1, 20), (SWIFT,)),
        Skill(CONTAGION, (21, 100)),
        Skill(DRAIN, (30, 100)),
    ]
    b = built(log(10, ["reg1"]), stage(tmp_path, skills=skills))
    ((contagion, swift),) = b.skills
    assert (contagion.name, contagion.gem_id, contagion.level) == ("Contagion", CONTAGION, 4)
    assert (swift.gem_id, swift.level, swift.enabled) == (SWIFT, 1, True)
    copied = dataclasses.replace(contagion, gem_id="", level=3, quality=5)
    extra = dataclasses.replace(copied, name="Essence Drain")
    kw = {"skills": ((copied,), (extra,))}
    own = built(log(10, ["reg1"]), stage(tmp_path, skills=skills), **kw)
    # a copied gem takes its place among the guide's, and says nothing about the others
    assert own.skills == ((dataclasses.replace(copied, gem_id=CONTAGION), swift), (extra,))
    assert own.assumed.gems
    own = built(log(10, ["reg1"]), stage(tmp_path, skills=skills), **kw, confirmed=True)
    assert own.skills == kw["skills"] and not own.assumed


@pytest.mark.parametrize(("level", "gem"), [(1, 1), (2, 1), (3, 2), (13, 4), (90, 20), (100, 20)])
def test_the_highest_gem_level(level, gem):
    assert gem_level(level) == gem


def test_too_little_to_build_from(tmp_path):
    assert built(log(10, ["reg1"]), None, level=None) is None
    assert built(log(10, ["reg1"]), None, class_="Nobody") is None
    assert built(log(2, []), guide(tmp_path, 3), level=2) is None  # nothing taken yet
