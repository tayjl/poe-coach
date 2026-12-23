"""verdict.decide: one test per row of verdict-engine.md §2 and each §3 example, no engine."""

import dataclasses
from pathlib import Path

import pytest

from poecoach.calc.compare import SlotDelta
from poecoach.core.models import (
    GuideRef,
    Method,
    SnapshotRef,
    UniqueFacts,
    Verdict,
    VerdictKind,
    WornRef,
)
from poecoach.ingest.itemtext import parse_item
from poecoach.verdict.decide import decide

ITEMS = Path(__file__).parent.parent / "fixtures" / "items"
RARE = dataclasses.replace(
    parse_item((ITEMS / "01_ring_rare_advanced.txt").read_text(encoding="utf-8")),
    requirements={"level": 20},
)
UNIQUE = parse_item((ITEMS / "20_ring_unique_advanced.txt").read_text(encoding="utf-8"))
LATE = dataclasses.replace(UNIQUE, requirements={"level": 52})
ZERO = {"Fire": 0, "Cold": 0, "Lightning": 0, "Chaos": 0}
ROUGH = Verdict(
    kind=VerdictKind.SIDEGRADE,
    method=Method.ROUGH,
    slot="Ring 1",
    reason="Matches 10% increased Cast Speed from your guide.",
)
WORN = WornRef(slot="Ring 2", name="Doom Loop", rarity="rare")
RING_GUIDE = dict(slot="Ring1", unique_name="Death Rush", stage_label="ACT 3")


def delta(dps=0.0, ehp=0.0, life=0, es=0, slot="Ring 2", gap=None, before=None):
    gap_after = {**ZERO, **(gap or {})}
    gap_before = {**ZERO, **(before or {})}
    return SlotDelta(slot, dps, ehp, life, es, dict(ZERO), gap_after, dict(ZERO), gap_before)


def run(item=RARE, **kw):
    kw.setdefault("guide", None)
    kw.setdefault("unique", None)
    kw.setdefault("delta", None)
    kw.setdefault("level", 33)
    kw.setdefault("compared", WORN)
    return decide(item, ROUGH, **kw)


def test_row1_unidentified():
    v = run(dataclasses.replace(RARE, unidentified=True), delta=delta(dps=20))
    assert v.reason_code == "unidentified" and v.method is Method.ROUGH and v.lines == ()


@pytest.mark.parametrize(
    ("wanted", "kind", "code"),
    [(False, VerdictKind.SKIP, "skill_stops"), (True, VerdictKind.GUIDE_PICK, None)],
)
def test_a_swap_that_stops_the_main_skill_says_so_and_gives_no_dps(wanted, kind, code):
    d = dataclasses.replace(delta(dps=None, ehp=3), stops=("Earthshatter",))
    g = GuideRef(status="now", **RING_GUIDE) if wanted else None
    v = run(UNIQUE if wanted else RARE, guide=g, delta=d)
    assert v.kind is kind and v.method is Method.POB and v.dps_pct is None
    assert code is None or v.reason_code == code
    assert "Stops Earthshatter." in (v.reason, *v.warnings)
    assert "DPS" not in " ".join(v.lines)


def test_row3_guide_pick_with_example_a_lines():
    d = delta(dps=4, ehp=-1, life=-12, es=40, slot="Helmet")
    helmet = WornRef(slot="Helmet", name="Grim Visor", rarity="rare")
    g = GuideRef(status="now", slot="Helm1", unique_name="Fake Crown", stage_label="ACT 3")
    v = run(UNIQUE, guide=g, delta=d, compared=helmet)
    assert v.kind is VerdictKind.GUIDE_PICK and v.method is Method.POB and v.slot == "Helmet"
    assert v.reason == "Your guide uses Fake Crown in Helmet at ACT 3."
    assert v.lines == (
        "vs your Helmet: Grim Visor (rare)",
        "DPS +4% · EHP −1% · Life −12 · ES +40",
        "Resists unchanged",
    )
    assert v.warnings == ()


def test_row3_guide_pick_still_wins_over_a_clearly_better_worn_item():
    g = GuideRef(status="now", **RING_GUIDE)
    v = run(UNIQUE, guide=g, delta=delta(dps=-9, ehp=-4))
    assert v.kind is VerdictKind.GUIDE_PICK
    assert v.warnings == (
        "PoB scores your Ring 2 higher (DPS −9% · EHP −4%); your guide still picks this.",
    )
    only_dps = run(UNIQUE, guide=g, delta=delta(dps=-9, ehp=2))
    assert only_dps.warnings == (
        "PoB scores your Ring 2 higher (DPS −9% · EHP +2%); your guide still picks this.",
    )


@pytest.mark.parametrize(
    ("dps", "ehp", "kind", "code"),
    [
        (-25.9, 4.1, VerdictKind.SKIP, "worn_beats"),  # the staff
        (4.1, -25.9, VerdictKind.SKIP, "worn_beats"),  # its mirror
        (4, -30, VerdictKind.SKIP, "worn_beats"),
        (4.9, -16.4, VerdictKind.SKIP, "worn_beats"),
        (13.2, -8.5, VerdictKind.SIDEGRADE, "trade_off"),
        (-31.2, 29.1, VerdictKind.SIDEGRADE, "trade_off"),
        (5, -2.1, VerdictKind.UPGRADE, "pob_upgrade"),
        (0, 9.4, VerdictKind.UPGRADE, "pob_upgrade"),
        (8, 6, VerdictKind.UPGRADE, "pob_upgrade"),
        (30, -5, VerdictKind.UPGRADE, "pob_upgrade"),  # small loss, large gain
    ],
)
def test_one_side_no_longer_makes_an_upgrade(dps, ehp, kind, code):
    v = run(delta=delta(dps=dps, ehp=ehp))
    assert (v.kind, v.reason_code) == (kind, code)
    assert (v.dps_pct, v.ehp_pct) == (dps, ehp)


def test_trade_off_gives_both_numbers():
    assert run(delta=delta(dps=13.2, ehp=-8.5)).reason == "+13% DPS, −8% EHP."


@pytest.mark.parametrize(
    ("dps", "ehp", "lead"),
    [
        (-9, -4, "PoB scores your Ring 2 higher"),
        (-9, 2, "PoB scores your Ring 2 higher"),
        (13, -9, "Trade-off against your Ring 2"),  # never "scores higher" for a trade-off
        (4, -1, None),
    ],
)
def test_guide_pick_warns_about_any_real_loss(dps, ehp, lead):
    v = run(UNIQUE, guide=GuideRef(status="now", **RING_GUIDE), delta=delta(dps=dps, ehp=ehp))
    assert v.kind is VerdictKind.GUIDE_PICK and v.lines[1].startswith("DPS ")
    if lead is None:
        assert v.warnings == ()
    else:
        assert len(v.warnings) == 1 and v.warnings[0].startswith(lead)
        assert v.warnings[0].endswith("your guide still picks this.")


@pytest.mark.parametrize(("dps", "ehp"), [(12, 0), (13, -9), (0, 0)])
def test_replacing_a_worn_guide_pick_is_never_called_an_upgrade(dps, ehp):
    v = run(delta=delta(dps=dps, ehp=ehp), replaces="Death Rush")
    assert (v.kind, v.reason_code) == (VerdictKind.SIDEGRADE, "replaces_guide_pick")
    assert v.warnings == ("Replaces your guide pick Death Rush.",)


def test_replaces_guide_pick_leaves_worse_later_and_guide_pick_answers_alone():
    worse = run(delta=delta(dps=-9, ehp=-4), replaces="Death Rush")
    assert (worse.kind, worse.warnings) == (VerdictKind.SKIP, ())
    early = run(UNIQUE, delta=delta(dps=8), level=15, replaces="Death Rush")
    assert early.reason_code == "upgrade_later"
    later = GuideRef(status="later", **RING_GUIDE, from_stage="ENDGAME", from_level=40)
    assert run(UNIQUE, guide=later, delta=delta(), replaces="X").reason_code == "guide_later"
    now = GuideRef(status="now", **RING_GUIDE)
    assert run(UNIQUE, guide=now, delta=delta(dps=8), replaces="X").reason_code == "guide_now"


def test_row3_without_numbers_is_rough_but_definitive():
    g = GuideRef(status="now", **RING_GUIDE)
    v = run(UNIQUE, guide=g, unavailable="no gear synced yet.")
    assert (v.kind, v.method, v.slot) == (VerdictKind.GUIDE_PICK, Method.ROUGH, "Ring 1")
    assert v.warnings == ("PoB check unavailable: no gear synced yet.",)
    assert v.chips == ("Rough",)


def test_row4_guide_now_but_level_too_low():
    g = GuideRef(status="now", **RING_GUIDE)
    v = run(UNIQUE, guide=g, delta=delta(dps=5), level=20)  # Death Rush needs 26
    assert v.kind is VerdictKind.LATER and v.reason_code == "guide_now_level"
    assert v.reason == "Your guide uses it now, but it needs level 26; you're 20."
    assert v.chips[0] == "Needs level 26"


def test_row5_example_b_guide_unique_too_early():
    g = GuideRef(
        status="later",
        slot="Ring1",
        unique_name="Death Rush",
        stage_label="ACT 2",
        from_stage="EARLY ENDGAME",
        from_level=52,
    )
    v = run(LATE, guide=g, delta=delta(dps=5), level=22)
    assert v.kind is VerdictKind.LATER and v.method is Method.POB
    assert v.reason == "Your guide uses it from EARLY ENDGAME (level 52+). Keep it."
    assert v.lines == ("Needs level 52; you're 22",)
    assert v.chips == ("Needs level 52",)


def test_row5_a_later_unique_that_is_an_upgrade_now_falls_through_to_upgrade():
    g = GuideRef(status="later", **RING_GUIDE, from_stage="ENDGAME", from_level=40)
    v = run(UNIQUE, guide=g, delta=delta(dps=8), level=33)
    assert v.kind is VerdictKind.UPGRADE
    assert "Guide: Death Rush from ENDGAME" in v.lines


def test_row5_a_later_unique_that_opens_a_gap_stays_keep_for_later():
    g = GuideRef(status="later", **RING_GUIDE, from_stage="ENDGAME", from_level=40)
    v = run(UNIQUE, guide=g, delta=delta(dps=8, gap={"Fire": 12}), level=33)
    assert v.kind is VerdictKind.LATER and v.reason_code == "guide_later"
    assert v.reason.endswith("Keep it.")


def test_row6_no_build_example_f():
    v = run(unavailable="no gear synced yet. Import it.", compared=None)
    assert v.kind is VerdictKind.SIDEGRADE and v.method is Method.ROUGH
    assert v.reason == ROUGH.reason and v.reason_code == "rough"
    assert v.warnings == ("PoB check unavailable: no gear synced yet. Import it.",)
    assert v.lines == () and v.chips == ("Rough",)


def test_row7_example_e_rare_upgrade():
    gloves = WornRef(slot="Gloves", name="Rune Grip", rarity="rare")
    d = delta(12, 4, 30, 0, slot="Gloves", gap={}, before={"Lightning": 9})
    v = run(delta=d, compared=gloves)
    assert v.kind is VerdictKind.UPGRADE and v.method is Method.POB
    assert v.reason == "+12% DPS over your Gloves."
    assert v.lines == (
        "vs your Gloves: Rune Grip (rare)",
        "DPS +12% · EHP +4% · Life +30 · ES ±0",
        "Closes your 9% lightning gap",
    )
    assert (v.dps_pct, v.ehp_pct, v.life) == (12, 4, 30) and v.chips == ()


def test_row7_names_the_larger_gain():
    assert run(delta=delta(dps=1, ehp=6)).reason == "+6% EHP over your Ring 2."


def test_row8_needs_levels_within_and_beyond_the_reach():
    near = run(UNIQUE, delta=delta(dps=8), level=15)  # needs 26: 11 levels away
    assert (near.kind, near.reason) == (VerdictKind.LATER, "Upgrade at level 26; you're 15.")
    far = run(UNIQUE, delta=delta(dps=8), level=10)  # 16 levels away
    assert (far.kind, far.reason) == (VerdictKind.SKIP, "Needs level 26.")
    edge = run(UNIQUE, delta=delta(dps=8), level=11)  # exactly 15
    assert edge.kind is VerdictKind.LATER


def test_row9_upgrade_that_opens_a_gap():
    v = run(delta=delta(dps=10, gap={"Fire": 12}))
    assert v.kind is VerdictKind.SIDEGRADE
    assert v.reason == "Better, but opens a 12% fire gap."
    assert v.lines[-1] == "Opens a 12% fire gap"


def test_row10_fix_resists():
    v = run(delta=delta(dps=-1, ehp=0, gap={"Cold": 0}, before={"Cold": 28}))
    assert v.kind is VerdictKind.FIX_RESISTS and v.reason == "Closes your 28% cold gap."
    small = run(delta=delta(gap={"Cold": 22}, before={"Cold": 28}))  # only 6 points
    assert small.reason_code == "about_even"
    costly = run(delta=delta(dps=-5, ehp=-5, gap={}, before={"Cold": 28}))
    assert costly.kind is VerdictKind.SKIP


def test_row11_about_even():
    v = run(delta=delta(dps=2.9, ehp=-2.9))
    assert v.kind is VerdictKind.SIDEGRADE and v.reason == "About even with your Ring 2."


def test_row12_example_d_build_enabler():
    amulet = WornRef(slot="Amulet", name="Storm Charm", rarity="rare")
    facts = UniqueFacts("Fake Charm", enabler=True, grants=("Lightning Bolt",), used_by_build=True)
    g = GuideRef(status="not_listed", slot="Amulet1", stage_label="ACT 5")
    d = delta(-2, -6, -40, 0, slot="Amulet")
    v = run(UNIQUE, guide=g, unique=facts, delta=d, compared=amulet)
    assert v.kind is VerdictKind.SIDEGRADE and v.method is Method.POB
    assert v.reason == "PoB can't value what it grants (Lightning Bolt). Check your guide."
    assert v.lines == (
        "vs your Amulet: Storm Charm (rare)",
        "DPS −2% · EHP −6% · Life −40 · ES ±0",
        "Resists unchanged",
        "Grants Lightning Bolt (used by your build)",
    )
    assert v.chips == ("Build-enabler",)


def test_row12_needs_the_enabler_to_be_used():
    facts = UniqueFacts("Fake Charm", enabler=True, grants=("Lightning Bolt",))
    v = run(UNIQUE, unique=facts, delta=delta(-2, -6), level=40)
    assert v.kind is VerdictKind.SKIP


def test_row13_example_c_off_guide_unique_beaten_by_worn_rare():
    g = GuideRef(status="not_listed", slot="Ring1", stage_label="ACT 4")
    d = delta(-9, -4, -35, 0, gap={"Cold": 14})
    v = run(UNIQUE, guide=g, delta=d, level=40)
    assert v.kind is VerdictKind.SKIP and v.slot == "Ring 2"
    assert v.reason == "Your Ring 2 rare beats it."
    assert v.lines == (
        "vs your Ring 2: Doom Loop (rare)",
        "DPS −9% · EHP −4% · Life −35 · ES ±0",
        "Opens a 14% cold gap",
        "Guide: not listed for Ring",
    )


def test_guide_earlier_adds_a_line_and_never_changes_the_kind():
    g = GuideRef(status="earlier", **RING_GUIDE)
    v = run(UNIQUE, guide=g, delta=delta(dps=8), level=40)
    assert v.kind is VerdictKind.UPGRADE
    assert "Your guide replaced this after ACT 3." in v.lines


def test_chips_priority_and_limit():
    facts = UniqueFacts("X", req_level=60, enabler=True, grants=("Y",), used_by_build=True)
    snap = SnapshotRef(source="save", level_at=10)
    corrupted = dataclasses.replace(RARE, corrupted=True, requirements={"level": 60})
    v = run(corrupted, unique=facts, delta=delta(dps=-9, ehp=-9), level=30, legacy_tree=True)
    assert v.chips == ("Build-enabler", "Needs level 60", "Old 0.5 tree")
    v = run(RARE, delta=delta(dps=5), level=30, snapshot=snap)
    assert v.chips == ("Gear from level 10",)
    assert v.snapshot == snap


def test_res_gaps_before_comes_from_pob_not_a_75_cap():
    # max res 80: real before-gap is 12 even though the swap closes 7 of a 75-cap gap
    d = delta(dps=3, gap={"Fire": 5}, before={"Fire": 12, "Cold": 0})
    v = run(delta=d)
    assert v.res_gaps_before == {"fire": 12, "cold": 0, "lightning": 0, "chaos": 0}
    assert set(v.res_gaps_before) == set(v.res_deltas)


def test_res_gaps_before_empty_without_pob_numbers():
    assert run(delta=None, unavailable="no gear synced yet.").res_gaps_before == {}


# -- the decision-engine review's cases -------------------------------------------------------


def test_a_stopped_extra_skill_is_worse_whatever_the_main_skill_gains():
    d = dataclasses.replace(delta(dps=10), extras=(None,), stops=("Contagion",))
    v = run(delta=d)
    assert v.kind is VerdictKind.SKIP and v.reason_code == "skill_stops"
    assert "Stops Contagion." in (v.reason, *v.warnings)
    assert v.dps_pct == 10.0  # the main skill's number stays
    pick = run(UNIQUE, guide=GuideRef(status="now", **RING_GUIDE), delta=d)
    assert pick.kind is VerdictKind.GUIDE_PICK and "Stops Contagion." in pick.warnings


def short(dps=10, ehp=42, spirit=None, **points):
    """points: str=(aided after, unaided after)."""
    aided = {k: (0, a) for k, (a, _) in points.items()}
    alone = {k: (0, u) for k, (_, u) in points.items()}
    return dataclasses.replace(
        delta(dps=dps, ehp=ehp), attributes=aided, attributes_unaided=alone, spirit=spirit
    )


@pytest.mark.parametrize(
    ("d", "lack"),
    [
        (short(str=(71, 102), spirit=(0, 40)), "at least 71 Strength and 40 Spirit short"),
        (short(dex=(14, 14)), "14 Dexterity short"),
        (short(int=(9, 9)), "9 Intelligence short"),
        (short(spirit=(20, 40)), "40 Spirit short"),
        (short(dps=10, ehp=-20, str=(5, 5)), "5 Strength short"),
    ],
)
def test_a_new_or_grown_shortfall_is_never_an_upgrade_or_a_trade_off(d, lack):
    v = run(delta=d)
    assert v.kind is VerdictKind.LATER and v.reason == f"Not usable yet: {lack}."
    chip = lack.split(" and ")[0]
    assert any(c.lower().startswith(chip.split(" short")[0].lower()) for c in v.chips), v.chips


def test_a_guide_pick_keeps_its_lead_and_shows_the_shortfall():
    g = GuideRef(status="now", **RING_GUIDE)
    v = run(UNIQUE, guide=g, delta=short(str=(71, 102)))
    assert v.kind is VerdictKind.GUIDE_PICK and "At least 71 Strength short." in v.warnings


def test_short_only_on_one_reading_keeps_the_verdict_and_says_check():
    v = run(delta=short(str=(0, 31)))
    assert v.kind is VerdictKind.UPGRADE and "Check Strength." in v.warnings


def test_a_shortfall_the_build_already_has_changes_nothing():
    d = dataclasses.replace(delta(dps=10), spirit=(20, 20), attributes={"str": (7, 7)})
    v = run(delta=d)
    assert v.kind is VerdictKind.UPGRADE and not v.warnings


def test_what_the_swap_takes_away_is_said():
    d = dataclasses.replace(delta(dps=10), emptied=("Weapon 2",), lost_grants=("Mana Drain",))
    v = run(delta=d)
    assert "Your Weapon 2 comes off." in v.warnings and "You lose Mana Drain." in v.warnings
    d = dataclasses.replace(delta(dps=10), ignored=("Weapon 2",))
    assert any("Not counting your saved Weapon 2" in line for line in run(delta=d).lines)
