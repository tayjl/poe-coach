from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.core.models import Method, VerdictKind
from poecoach.guide.stages import group_families, pick_stage
from poecoach.ingest.buildfile import PriorityLine, Slot, scan_folder
from poecoach.ingest.itemtext import Mod, ParsedItem, parse_item
from poecoach.verdict.score import score_item

FIX = Path(__file__).parents[1] / "fixtures"
GUIDE_KEY = "https://example.invalid/builds/fake-guide"


def _stage():
    builds, _ = scan_folder(FIX / "build")
    family = next(f for f in group_families(builds) if f.key == GUIDE_KEY)
    stage = pick_stage(family, act=1, level=10)
    assert stage is not None and stage.label == "ACT 1"
    return stage


def _item(name: str) -> ParsedItem:
    item = parse_item(next((FIX / "items").glob(f"{name}_*.txt")).read_text(encoding="utf-8"))
    assert isinstance(item, ParsedItem)
    return item


# fixture, expected kind, expected stage slot, matched priority texts
# ACT 1 stage: Weapon1 = cast speed, chaos damage, +1 spell skills; Ring1 = max life, life regen.
GOLDEN = [
    ("20", VerdictKind.SIDEGRADE, "Ring1", ["+60 to maximum Life"]),  # unique ring, +55 life
    ("08", VerdictKind.SIDEGRADE, "Weapon1", ["9% increased Cast Speed"]),  # rare staff
    ("07", VerdictKind.SIDEGRADE, "Weapon1", ["25% increased Chaos Damage"]),  # unique staff
    ("02", VerdictKind.FIX_RESISTS, "Ring1", []),  # 27 fire + 13 lightning, no priority hit
    ("01", VerdictKind.FIX_RESISTS, "Ring1", []),  # 8 all-res + 15 cold = 39 total
    ("06", VerdictKind.SKIP, "Weapon1", []),  # wand with no guide stat
    ("21", VerdictKind.SKIP, "Weapon1", []),  # magic mace
    ("13", VerdictKind.UNKNOWN, "Helm1", []),  # guide lists a helm slot but no priorities
    ("11", VerdictKind.UNKNOWN, "body", []),  # guide has no body armour slot
    ("03", VerdictKind.UNKNOWN, "amulet", []),  # guide has no amulet slot
    ("05", VerdictKind.UNKNOWN, "weapon", []),  # unidentified: mods hidden
]


@pytest.mark.parametrize(("name", "kind", "slot", "matched"), GOLDEN)
def test_golden(name, kind, slot, matched):
    v = score_item(_item(name), _stage(), level=30)
    assert (v.kind, v.slot) == (kind, slot)
    assert v.method is Method.ROUGH
    assert v.stage_label == "ACT 1"
    assert v.dps_pct is None and v.ehp_pct is None
    for text in matched:
        assert text in v.reason
    if kind in (VerdictKind.UPGRADE, VerdictKind.SIDEGRADE):
        assert v.reason.startswith("Matches ")


def test_upgrade_needs_two_priorities_and_half_the_weight():
    life = next(m for m in _item("20").explicits if m.text == "+55 to maximum Life")
    regen = Mod(text="3 Life Regeneration per second", stat_key="stat_3325883026", values=(3,))
    ring = replace(_item("20"), explicits=(life, regen))
    v = score_item(ring, _stage(), level=30)
    assert v.kind is VerdictKind.UPGRADE
    assert "+60 to maximum Life and 3.1 Life Regeneration per second" in v.reason


def test_single_priority_slot_can_be_an_upgrade():
    stage = _stage()
    slots = tuple(
        replace(sl, priorities=sl.priorities[:1]) if sl.slot == "Ring1" else sl
        for sl in stage.build.slots
    )
    stage = replace(stage, build=replace(stage.build, slots=slots))
    v = score_item(_item("20"), stage, level=30)  # +55 life matches the only priority
    assert (v.kind, v.slot) == (VerdictKind.UPGRADE, "Ring1")


def test_second_priority_alone_is_a_sidegrade():
    regen = Mod(text="3 Life Regeneration per second", stat_key="stat_3325883026", values=(3,))
    ring = replace(_item("20"), explicits=(regen,))  # weight 0.5 of 1.5 = 0.33, one match
    assert score_item(ring, _stage(), level=30).kind is VerdictKind.SIDEGRADE


def test_ring_fits_either_ring_slot_and_best_one_is_reported():
    stage = _stage()
    ring2 = Slot("Ring2", priorities=(PriorityLine(1, "8% increased Mana Regeneration Rate"),))
    stage = replace(stage, build=replace(stage.build, slots=(*stage.build.slots, ring2)))
    v = score_item(_item("02"), stage, level=30)  # has the mana regen mod, no life
    assert v.slot == "Ring2"
    assert v.kind is VerdictKind.UPGRADE  # its only priority is fully matched


def test_resists_are_summed_by_element():
    v = score_item(_item("01"), _stage(), level=60)
    assert v.res_deltas == {"fire": 8.0, "cold": 23.0, "lightning": 8.0}
    v = score_item(_item("03"), _stage(), level=60)  # "+17% to Fire and Chaos Resistances"
    assert (v.res_deltas["fire"], v.res_deltas["chaos"], v.res_deltas["cold"]) == (17, 17, 37)


def test_maximum_resistance_is_not_counted():
    v = score_item(_item("09"), _stage(), level=60)
    assert v.res_deltas == {"lightning": 26.0}


def test_warnings():
    stage = _stage()
    assert any("Needs level 45" in w for w in score_item(_item("01"), stage, level=30).warnings)
    assert score_item(_item("01"), stage, level=45).warnings == ()
    assert score_item(_item("01"), stage, level=None).warnings == ()
    assert any("Corrupted" in w for w in score_item(_item("14"), stage, level=80).warnings)
    assert any("Unidentified" in w for w in score_item(_item("05"), stage, level=80).warnings)


def test_non_gear_is_rejected():
    currency = parse_item((FIX / "items" / "26_currency_stack.txt").read_text(encoding="utf-8"))
    with pytest.raises(ValueError):
        score_item(currency, _stage())  # type: ignore[arg-type]


def test_every_gear_fixture_scores_quickly():
    import time

    stage = _stage()
    items = [_item(p.name[:2]) for p in sorted((FIX / "items").glob("*.txt"))[:24]]
    start = time.perf_counter()
    for item in items:
        score_item(item, stage, level=40)
    assert (time.perf_counter() - start) / len(items) < 0.05
