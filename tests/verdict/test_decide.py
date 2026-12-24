"""verdict.decide: what the character, the guide and PoB say becomes one answer in a Verdict.
The rule itself is tested in test_answer.py; no engine here."""

import dataclasses
from pathlib import Path

import pytest

from poecoach.calc.compare import SlotDelta
from poecoach.core.models import (
    Certainty,
    Finding,
    GuideRef,
    Lead,
    Method,
    Outcome,
    SnapshotRef,
    UniqueFacts,
    VerdictKind,
)
from poecoach.ingest.itemtext import Mod, parse_item
from poecoach.verdict.answer import MEASURED
from poecoach.verdict.decide import Character, Check, Guide, decide, facts_of, play_stage
from poecoach.verdict.explain import REFUSALS, refusal, sentence

ITEMS = Path(__file__).parent.parent / "fixtures" / "items"


def _text(name):
    return next(ITEMS.glob(f"{name}_*.txt")).read_text(encoding="utf-8")


RARE = dataclasses.replace(parse_item(_text("01")), requirements={"level": 20}, sockets=0)
UNIQUE = parse_item(_text("20"))  # Death Rush, a ring that needs level 26
HAVE = {"Fire": 75, "Cold": 75, "Lightning": 75, "Chaos": 0}
NONE = {"Fire": 0, "Cold": 0, "Lightning": 0, "Chaos": 75}
WHO = Character("early", 70, snapshot=SnapshotRef("save", level_at=70), calibration_mismatch=False)
GUIDE = Guide("ACT 3")
WANTED = Guide("ACT 3", GuideRef("now", "Ring1", "Death Rush", "ACT 3"))


def delta(dps=0.0, ehp=0.0, slot="Ring 2", **kw):
    """A swap about which PoB said everything, and nothing changed but `dps` and `ehp`."""
    zero = {a: (0, 0) for a in ("str", "dex", "int")}
    facts = dict(
        resists_before=HAVE,
        resist_gap_before=NONE,
        movement_pct=0.0,
        attributes=zero,
        attributes_unaided=zero,
        attribute_totals={a: 100 for a in zero},
        spirit=(0, 0),
        measured={k: (100.0, 100.0) for k in MEASURED},
        required_level=0,
        new_unread=(),
        new_conditions=(),
        grants=(),
        worn_unread=(),
        worn_conditions=(),
        lost_grants=(),
    )
    after = {**HAVE, **kw.pop("resists", {})}
    gap = {e: NONE[e] + HAVE[e] - after[e] for e in HAVE}
    return SlotDelta(slot, dps, ehp, 0, 0, after, gap, **{**facts, **kw})


def run(*deltas, item=RARE, who=WHO, guide=GUIDE, unique=None, **check):
    return decide(item, who, guide, unique, Check(deltas, "Fireball", **check))


def test_before_pob_was_asked_there_is_no_answer_only_the_guide():
    v = decide(UNIQUE, WHO, WANTED)
    assert (v.answer, v.kind, v.dps_pct, v.slot) == (None, VerdictKind.UNKNOWN, None, None)
    assert (v.guide, v.stage_label) == (WANTED.ref, "ACT 3")


def test_an_unidentified_item_is_answered_without_pob():
    v = decide(dataclasses.replace(RARE, unidentified=True), WHO, Guide())
    assert v.answer.outcome is Outcome.CANT_TELL and v.answer.checks_done
    assert (v.reason_code, v.method) == ("unidentified", Method.ROUGH)
    assert v.reason == "Identify it first; its mods are hidden."


@pytest.mark.parametrize(
    ("dps", "ehp", "outcome", "kind"),
    [
        (12, 8, Outcome.BETTER, VerdictKind.UPGRADE),
        (-12, -8, Outcome.WORSE, VerdictKind.SKIP),
        (1, -1, Outcome.SAME, VerdictKind.SIDEGRADE),
        (12, -12, Outcome.TRADE_OFF, VerdictKind.SIDEGRADE),
    ],
)
def test_each_answer_has_its_kind_and_numbers(dps, ehp, outcome, kind):
    v = run(delta(dps, ehp))
    assert (v.answer.outcome, v.kind, v.method) == (outcome, kind, Method.POB)
    assert (v.dps_pct, v.ehp_pct, v.slot, v.main_skill) == (dps, ehp, "Ring 2", "Fireball")
    said = f"DPS {dps:+d}% and EHP {ehp:+d}% against your Ring 2."
    assert v.reason == said.replace("-", "\u2212")  # a real minus sign


def test_a_clear_gain_with_everything_known_is_sure():
    assert run(delta(12, 8)).answer.certainty is Certainty.SURE


@pytest.mark.parametrize(
    "why",
    [
        dict(old_tree=True),
        dict(who=dataclasses.replace(WHO, other_character="Jane")),
        dict(who=dataclasses.replace(WHO, calibration_mismatch=True)),
        dict(who=dataclasses.replace(WHO, snapshot=None)),
        dict(who=dataclasses.replace(WHO, snapshot=SnapshotRef("save", level_at=40))),
        dict(item=dataclasses.replace(RARE, sockets=1)),
        dict(who=dataclasses.replace(WHO, worn={"Ring 2": "Rarity: Rare\nQuality: +20%"})),
    ],
)
def test_what_rules_out_sure(why):
    v = run(delta(12, 8), **why)
    assert (v.answer.outcome, v.answer.certainty) == (Outcome.BETTER, Certainty.LIKELY)


def test_a_saved_off_hand_left_out_is_said_and_never_sure():
    v = run(delta(12, 8, ignored=("Weapon 2",)))
    assert v.answer.certainty is Certainty.LIKELY
    assert any(w.startswith("Not counted: your saved Weapon 2") for w in v.warnings)


def test_no_ehp_number_is_cant_tell_and_never_0_percent():
    v = run(delta(16, None))
    assert v.answer.outcome is Outcome.CANT_TELL and v.reason_code == "no_numbers"
    assert (v.dps_pct, v.ehp_pct) == (None, None)


def test_a_skill_that_stops_needs_no_ehp_to_be_worse():
    v = run(delta(None, None, stops=("Fireball",)))
    assert (v.answer.outcome, v.ehp_pct) == (Outcome.WORSE, None)


@pytest.mark.parametrize(
    ("kw", "subject", "words"),
    [
        ({"mana_cost": (50, 100)}, "mana_cost", "Raises your mana cost."),
        ({"minion_limit": (4, 3)}, "minion_limit", "Lowers your minion limit."),
        ({"minion_limit": (4, None)}, "minion_limit", "Lowers your minion limit."),
    ],
)
def test_a_higher_cost_or_fewer_minions_is_said_and_never_sure(kw, subject, words):
    v = run(delta(12, 8, **kw))
    assert (v.answer.outcome, v.answer.certainty) == (Outcome.BETTER, Certainty.LIKELY)
    assert subject in [f.subject for f in v.answer.findings if f.code == "side_loss"]
    assert words in v.warnings


def test_a_lower_cost_or_more_minions_speaks_against_worse():
    for kw in ({"mana_cost": (100, 50)}, {"minion_limit": (3, 4)}):
        better, worse = run(delta(12, 8, **kw)).answer, run(delta(-12, -8, **kw)).answer
        assert (better.certainty, worse.certainty) == (Certainty.SURE, Certainty.LIKELY)
        assert "side_loss" not in [f.code for f in (*better.findings, *worse.findings)]


@pytest.mark.parametrize("pair", [None, (None, None), (0, 0), (50, 50.1)])
def test_the_same_cost_or_none_at_all_can_be_sure(pair):
    assert run(delta(12, 8, mana_cost=pair)).answer.certainty is Certainty.SURE


def test_a_guide_pick_leads_and_the_build_still_gets_its_say():
    v = run(delta(-9, -4), item=UNIQUE, guide=WANTED)
    assert (v.kind, v.answer.lead) == (VerdictKind.GUIDE_PICK, Lead.GUIDE_PICK)
    assert (v.answer.outcome, v.dps_pct) == (Outcome.WORSE, -9)
    assert v.reason == "Your guide uses Death Rush at ACT 3."


def test_a_guide_pick_needing_more_levels_is_not_yet():
    v = run(delta(5), item=UNIQUE, guide=WANTED, who=dataclasses.replace(WHO, level=20))
    assert (v.kind, v.answer.outcome) == (VerdictKind.LATER, Outcome.NOT_YET)
    assert v.reason == "Needs level 26; you're 20."


def test_a_worn_guide_pick_is_kept():
    who = dataclasses.replace(WHO, guide_picks={"Ring 2": "Death Rush"})
    v = run(delta(12, 8), who=who)
    assert (v.kind, v.answer.lead) == (VerdictKind.SIDEGRADE, Lead.GUIDE_KEEP)
    assert v.reason == "It would replace your guide pick Death Rush."


def test_a_guide_pick_in_an_emptied_slot_counts_too():
    who = dataclasses.replace(WHO, guide_picks={"Weapon 2": "Threaded Light"})
    v = run(delta(12, 8, slot="Weapon 1", emptied=("Weapon 2",)), who=who)
    assert v.answer.replaces_guide == "Threaded Light"
    assert "Your Weapon 2 comes off." in v.warnings


def test_a_stopped_skill_is_worse_without_a_dps_number():
    v = run(delta(None, 3, stops=("Fireball",)))
    assert (v.kind, v.dps_pct, v.ehp_pct) == (VerdictKind.SKIP, None, 3)
    assert (v.reason, v.reason_code) == ("Stops Fireball.", "skill_stops")


@pytest.mark.parametrize(("dps", "ehp"), [(-45, -47), (0, 0), (30, 20)])
def test_an_item_the_main_skill_cannot_use_is_never_a_gain(dps, ehp):
    """The numbers are the other weapon set's: a stronger spare weapon is not the item's doing."""
    v = run(delta(dps, ehp, falls_back=("Earthshatter", 2)))
    assert (v.kind, v.dps_pct) == (VerdictKind.SKIP, dps)
    said = "Earthshatter can't use it and falls back to weapon set 2."
    assert said in (v.reason, *v.warnings)


def test_shortfalls_are_not_yet_with_every_gate_said():
    short = {"str": (0, 0), "dex": (0, 14), "int": (0, 0)}
    v = run(delta(10, 9, attributes=short, attributes_unaided=short, spirit=(0, 40)))
    assert (v.kind, v.answer.then) == (VerdictKind.LATER, Outcome.BETTER)
    assert v.reason == "14 Dexterity short." and "40 Spirit short." in v.warnings


def test_a_resistance_that_falls_below_need_is_said():
    v = run(delta(20, 10, resists={"Fire": 40}))
    assert v.answer.outcome is Outcome.TRADE_OFF
    assert v.reason == "Fire resistance falls to 40% (60% wanted)."
    assert (v.res_deltas["fire"], v.res_gaps, v.res_gaps_before["fire"]) == (
        -35, {"fire": 35, "chaos": 75}, 0,
    )  # fmt: skip


def test_the_items_own_level_wins_then_the_unique_data_then_pob():
    bare = dataclasses.replace(RARE, requirements={})
    d = delta(required_level=40)
    asked = dataclasses.replace(RARE, requirements={"level": 20, "str": 50})
    facts = facts_of(asked, WHO, Guide(), None, Check((d,)))
    assert (facts.required_level, facts.required_attributes) == (20, {"str": 50})
    unique = UniqueFacts("X", req_level=30)
    assert facts_of(bare, WHO, Guide(), unique, Check((d,))).required_level == 30
    assert facts_of(bare, WHO, Guide(), None, Check((d,))).required_level == 40


def test_a_unique_whose_grant_pob_cannot_value_is_not_judged():
    facts = UniqueFacts("Fake", enabler=True, grants=("Lightning Bolt",), used_by_build=True)
    v = run(delta(-2, -6), item=UNIQUE, unique=facts)
    assert v.answer.outcome is Outcome.CANT_TELL and v.reason_code == "grants"
    assert v.reason == "Path of Building has no number for Lightning Bolt, which it grants."
    unused = dataclasses.replace(facts, used_by_build=False)
    assert run(delta(-2, -6), item=UNIQUE, unique=unused).answer.outcome is Outcome.WORSE


def test_empty_sockets_are_only_claimed_when_the_text_proves_it():
    rune = Mod("+10 to maximum Life", None, (10,))
    for sockets, runes, known in ((0, (), False), (1, (), True), (1, (rune,), False),
                                  (2, (rune,), None)):  # fmt: skip
        item = dataclasses.replace(RARE, sockets=sockets, runes=runes)
        assert facts_of(item, WHO, Guide(), None, Check((delta(),))).empty_sockets is known


def test_an_unknown_stage_and_level_is_judged_only_when_every_stage_agrees():
    nobody = dataclasses.replace(WHO, stage=None, level=None)
    assert run(delta(20, 20), who=nobody).answer.outcome is Outcome.BETTER
    v = run(delta(12, -4.5), who=nobody)
    assert (v.answer.outcome, v.reason_code) == (Outcome.CANT_TELL, "stage")


@pytest.mark.parametrize(
    ("act", "level", "stage"),
    [
        (None, None, None),
        (3, None, "levelling"),
        (3, 40, "levelling"),
        (None, 40, "levelling"),
        (None, 64, "levelling"),
        (None, 65, "early"),
        (None, 79, "early"),
        (None, 80, "endgame"),
        (3, 85, "endgame"),  # a visit to an old zone
    ],
)
def test_play_stage(act, level, stage):
    assert play_stage(act, level) == stage


def test_no_numbers_no_claims():
    for code in ("no_build", "no_engine", "timeout"):
        v = run(refusal=code)
        assert v.answer.outcome is Outcome.CANT_TELL and v.answer.certainty is None
        assert v.reason == REFUSALS[code] and v.reason_code == code
        assert (v.dps_pct, v.ehp_pct, v.res_after, v.method) == (None, None, {}, Method.ROUGH)
    pick = run(refusal="no_engine", item=UNIQUE, guide=WANTED)
    assert (pick.kind, pick.reason) == (
        VerdictKind.GUIDE_PICK, "Your guide uses Death Rush at ACT 3.",
    )  # fmt: skip
    assert REFUSALS["no_engine"] in pick.warnings


def test_every_refusal_and_finding_reads_as_a_sentence():
    for code in REFUSALS:
        text = refusal(Finding(code, "refuse", "Fireball"))
        assert "{}" not in text and text[0].isupper()
    assert refusal(Finding("something_new", "refuse")) == REFUSALS["no_numbers"]
    assert sentence(Finding("unchecked", "note", "level")) == ""
    assert sentence(Finding("mana", "note", "mana", 10, 5)) == "Lowers your mana."
    hit = sentence(Finding("side_loss", "note", "max_hit_fire", 10, 5))
    assert hit == "Lowers your fire hit you can survive."


@pytest.mark.parametrize(
    ("seen", "outcome"),
    [
        (delta(-20, -20), Outcome.CANT_TELL),  # without the guide's passives it is Worse
        (delta(0, 0), Outcome.BETTER),
        (delta(30, 30), Outcome.BETTER),
    ],
)
def test_passives_only_the_guide_knows_of_never_decide_better_or_worse(seen, outcome):
    check = Check((delta(20, 20),), assumed={"passives": 1}, logged=Check((seen,)))
    a = decide(RARE, WHO, Guide(), check=check).answer
    assert a.outcome is outcome
    if outcome is Outcome.CANT_TELL:
        assert a.findings[0].code == "passives"


def test_the_slot_an_item_goes_in_must_be_better_there_too():
    check = Check(
        (delta(20, 20, "Ring 1"), delta(-10, -10, "Ring 2")),
        assumed={"passives": 1},
        logged=Check((delta(-20, -20, "Ring 1"), delta(15, 15, "Ring 2"))),
    )
    assert decide(RARE, WHO, Guide(), check=check).answer.findings[0].code == "passives"


def test_no_numbers_for_what_the_log_shows_is_no_answer():
    check = Check((delta(20, 20),), assumed={"passives": 1}, logged=Check(refusal="passives"))
    assert decide(RARE, WHO, Guide(), check=check).answer.outcome is Outcome.CANT_TELL


def test_nothing_assumed_is_ever_sure():
    known = decide(RARE, WHO, Guide(), check=Check((delta(20, 20),), rechecks=())).answer
    guess = Check((delta(20, 20),), rechecks=(), assumed={"gems": 1, "gear": 1})
    a = decide(RARE, WHO, Guide(), check=guess).answer
    assert a.certainty is Certainty.LIKELY and known.outcome is a.outcome
    assert [f.subject for f in a.findings if f.code == "assumed"] == ["gems", "gear"]
    assert sentence(Finding("assumed", "note", "gems", after=1)) == "Your gems aren't confirmed."
    counted = sentence(Finding("assumed", "note", "attributes", after=22))
    assert counted == "Attribute picks that are a guess: 22."


@pytest.mark.parametrize(("asks", "checked"), [({"str": 50}, True), ({}, False)])
def test_a_guessed_attribute_split_blocks_nothing(asks, checked):
    item = dataclasses.replace(RARE, requirements={"level": 20, **asks})
    short = {"str": (10, 10), "dex": (0, 0), "int": (0, 0)}  # two choices could cover it
    d = dataclasses.replace(delta(20, 20), attributes=short, attributes_unaided=short)
    check = Check((d,), assumed={"attributes": 2})
    a = decide(item, WHO, Guide(), check=check).answer
    assert a.outcome is Outcome.BETTER
    assert ("attribute_check" in {f.code for f in a.findings}) is checked
