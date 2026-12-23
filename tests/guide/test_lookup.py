from pathlib import Path

import pytest

from poecoach.guide.lookup import guide_place, guide_status
from poecoach.guide.stages import Family, Stage, group_families
from poecoach.ingest.buildfile import BuildFile, Slot, scan_folder

FIX = Path(__file__).parent.parent / "fixtures" / "build_lookup"


@pytest.fixture(scope="module")
def family():
    builds, errors = scan_folder(FIX)
    assert not errors
    (fam,) = group_families(builds)
    return fam


def _stage(family, label):
    return next(s for s in family.stages if s.label.lower().startswith(label))


def test_now_inside_interval_and_case_folded(family):
    ref = guide_status(family, _stage(family, "act 1"), "Helm1", "fake CROWN", 10)
    assert (ref.status, ref.slot, ref.unique_name) == ("now", "Helm1", "Fake Crown")


def test_interval_not_yet_reached_is_later_in_same_stage(family):
    act1 = _stage(family, "act 1")
    ref = guide_status(family, act1, "Helm1", "Fake Crown", 2)
    assert (ref.status, ref.from_stage, ref.from_level) == ("later", act1.label, 5)


def test_later_stage_uses_stage_lvl_min(family):
    act2, early = _stage(family, "act 2"), _stage(family, "early")
    ref = guide_status(family, act2, "Amulet1", "Fake Amulet", 15)
    assert (ref.status, ref.from_stage, ref.from_level) == ("later", early.label, early.lvl_min)


def test_later_stage_uses_interval_start(family):
    act1, act2 = _stage(family, "act 1"), _stage(family, "act 2")
    ref = guide_status(family, act1, "Ring1", "Fake Signet", 10)
    assert (ref.status, ref.from_stage, ref.from_level) == ("later", act2.label, 20)


def test_earlier_only_when_past_stages_name_it(family):
    ref = guide_status(family, _stage(family, "early"), "Ring2", "Fake Signet", 40)
    assert (ref.status, ref.from_stage) == ("earlier", _stage(family, "act 2").label)


def test_not_listed(family):
    assert guide_status(family, _stage(family, "act 1"), "Helm1", "Nope", 10).status == "not_listed"
    # right name, wrong slot kind
    assert (
        guide_status(family, _stage(family, "act 1"), "Boots1", "Fake Crown", 10).status
        == "not_listed"
    )


def test_ring_and_weapon_slots_match_any_number(family):
    act2 = _stage(family, "act 2")
    assert guide_status(family, act2, "Ring1", "Fake Signet", 30).status == "now"
    assert guide_status(family, act2, "Ring", "Fake Signet", 30).status == "now"
    # interval ended: only an interval that has passed names it
    assert guide_status(family, act2, "Ring2", "Fake Signet", 10).status == "later"


def test_no_stage_or_no_level(family):
    assert guide_status(family, None, "Helm1", "Fake Crown", 10).status == "not_listed"
    assert (
        guide_status(family, _stage(family, "act 1"), "Helm1", "Fake Crown", None).status == "now"
    )


def _hands(**slots):
    """A one-stage guide listing a unique per `.build` slot id."""
    listed = tuple(Slot(s, unique_name=n) for s, n in slots.items())
    build = BuildFile(Path("x.build"), "", "ACT 1", "x", "", "", slots=listed)
    stage = Stage(0, "ACT 1", 1, 1, 1, 100, build)
    return Family("k", "x", (stage,)), stage


def test_a_hand_is_looked_up_in_the_weapon_set_that_was_compared():
    fam, stage = _hands(Weapon2="Spare Mace", Offhand1="Side Wand")
    assert guide_status(fam, stage, "Weapon1", "Spare Mace", 10).status == "not_listed"
    assert guide_status(fam, stage, "Weapon", "Spare Mace", 10).status == "now"
    # wanted, but in the set the numbers aren't about
    ref, other_set = guide_place(fam, stage, ("Weapon1", "Offhand1"), "Spare Mace", 10)
    assert (ref.status, ref.slot, other_set) == ("now", "Weapon2", True)
    # a one-hander may be listed under either hand of the set
    ref, other_set = guide_place(fam, stage, ("Weapon1", "Offhand1"), "Side Wand", 10)
    assert (ref.status, ref.slot, other_set) == ("now", "Offhand1", False)
    assert guide_place(fam, stage, ("Weapon1",), "Nope", 10)[0].status == "not_listed"
