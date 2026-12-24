"""The decision engine's answer (plan §1, §6, §7, §10)."""

import dataclasses

import pytest

from poecoach.core.models import Answer, Certainty, Lead, Outcome
from poecoach.verdict.answer import (
    MEASURED,
    RESISTS,
    STAGES,
    TUNING,
    Facts,
    Resist,
    SlotFacts,
    answer,
)

B, W, S, T, N, C = (
    Outcome.BETTER,
    Outcome.WORSE,
    Outcome.SAME,
    Outcome.TRADE_OFF,
    Outcome.NOT_YET,
    Outcome.CANT_TELL,
)
SURE, LIKELY = Certainty.SURE, Certainty.LIKELY


def resists(**changes):
    out = {e: Resist(75, 75, 75) for e in RESISTS}
    out.update({e: Resist(a, b, 75) for e, (a, b) in changes.items()})
    return out


def slot(dps=0.0, ehp=0.0, name="Ring 1", **kw):
    """Every fact known and unremarkable."""
    low = kw.get("attributes", {a: (0, 0) for a in ("str", "dex", "int")})
    base = dict(
        movement_pct=0.0,
        attributes=low,
        attributes_unaided=low,  # both readings agree
        spirit=(0, 0),
        resists=resists(),
        measured={k: (100, 100) for k in MEASURED},
        extras={},
        worn_unread=(),
        worn_conditions=(),
        lost_grants=(),
    )
    return SlotFacts(name, dps, ehp, **(base | kw))


def facts(*slots, **kw):
    base = dict(
        stage="endgame",
        main_skill="Earthshatter",
        base_has_dps=True,
        level=90,
        required_level=0,
        gear_level=90,
        calibration_mismatch=False,
        new_unread=(),
        new_conditions=(),
        empty_sockets=False,
        lower_quality=False,
        grants=(),
    )
    return Facts(slots or (slot(),), **(base | kw))


def guide(*slots, **kw):
    return facts(*slots, **({"unique": True, "guide": "now"} | kw))


def codes(a):
    return [f.code for f in a.findings]


def subjects(a, code="unchecked"):
    return [f.subject for f in a.findings if f.code == code]


def stopped(name="Weapon 1", **kw):
    return slot(None, 0.0, name, stops=("Earthshatter",), **kw)


# --- §10 worked examples: the New column ---------------------------------------------------

JANE = dict(stage="levelling", level=50, gear_level=50)


def test_ex01_staff():
    a = answer(facts(slot(-25.9, 4.1), **JANE))
    assert (a.outcome, a.certainty, a.lead) == (W, LIKELY, Lead.BUILD)


def test_ex02_belt():
    s = slot(0, 15.1, "Belt", resists=resists(fire=(-5, -18), cold=(20, 7)))
    a = answer(facts(s, **JANE))
    assert (a.outcome, a.certainty) == (B, LIKELY)
    assert subjects(a, "resist_drop") == ["fire", "cold"]


def test_ex03_corrupted_body():
    s = slot(0, 13.6, "Body Armour", attributes={"str": (0, 0), "dex": (0, 43), "int": (0, 0)},
             spirit=(20, 139))  # fmt: skip
    a = answer(facts(s, required_level=60, corrupted=True, **JANE))
    assert (a.outcome, a.then, a.certainty) == (N, B, LIKELY)
    assert [(f.code, f.subject) for f in a.findings[:3]] == [
        ("level", None),
        ("attribute", "dex"),
        ("spirit", None),
    ]


def test_ex04_ring_slot():
    # mana falls, so not one-sided
    loss = {k: (100, 100) for k in MEASURED} | {"mana": (100, 80)}
    a = answer(
        facts(slot(22.1, -8.1, measured=loss), slot(22.1, 0, "Ring 2", measured=loss), **JANE)
    )
    assert (a.outcome, a.slot, a.certainty) == (B, "Ring 2", LIKELY)


def test_ex05_bow_stops_the_skill():
    a = answer(facts(stopped()))
    assert (a.outcome, a.certainty) == (W, SURE)
    assert (a.findings[0].code, a.findings[0].subject) == ("skill_stops", "Earthshatter")


@pytest.mark.parametrize(("dps", "ehp"), [(-45, -47), (0, 0), (30, 20)])
def test_an_item_the_main_skill_cannot_use_is_worse_and_says_why(dps, ehp):
    # cold rising to its need would read Better on its own: it is the other weapon set's doing
    s = slot(dps, ehp, falls_back=("Earthshatter", 2), resists=resists(cold=(60, 75)))
    a = answer(facts(s))
    assert (a.outcome, a.certainty) == (W, LIKELY)
    assert subjects(a, "falls_back") == ["Earthshatter"]
    assert (a.findings[0].code == "falls_back") is (dps >= 0)
    # a slot that can use it is the one to talk about
    assert answer(facts(s, slot(-5, -5, "Weapon 2"))).slot == "Weapon 2"


def test_ex06_damage_ring():
    assert answer(facts(slot(13.2, -8.5))).outcome is T


def test_ex07_unique_not_in_guide():
    s = slot(4.9, -16.4, resists=resists(lightning=(75, 52)))
    a = answer(facts(s, unique=True, guide="not_listed"))
    assert (a.outcome, a.certainty, a.lead) == (W, LIKELY, Lead.BUILD)
    assert subjects(a, "resist_below_need") == ["lightning"]


def test_ex08_same_sceptre():
    # the WORN card itself is the services' job; the numbers must read as no change
    assert answer(facts(slot(0, 0, "Weapon 1"))).outcome is S


def test_ex09_amulet():
    s = slot(-31.2, 29.1, "Amulet", attributes={"str": (0, 0), "dex": (0, 14), "int": (0, 0)})
    a = answer(facts(s))
    assert (a.outcome, a.then) == (N, T)
    fixed = answer(facts(slot(-31.2, 29.1, "Amulet")))
    assert fixed.outcome is T


def test_ex10_guide_now_but_worse():
    a = answer(guide(slot(4.9, -16.4)))
    assert (a.lead, a.outcome, a.certainty) == (Lead.GUIDE_PICK, W, LIKELY)
    assert [f.after for f in a.findings if f.role == "weighed"] == [-16.4, 4.9]


def test_ex11_guide_later():
    a = answer(guide(slot(4.9, -16.4), guide="later"))
    assert (a.lead, a.outcome, a.certainty, a.guide) == (Lead.BUILD, W, LIKELY, "later")


def test_ex12_guide_bow_stops_the_skill():
    a = answer(guide(stopped()))
    assert (a.lead, a.outcome) == (Lead.GUIDE_PICK, W)
    assert a.findings[0].code == "skill_stops"


def test_ex13_guide_unique_needs_level():
    a = answer(guide(slot(10, 10), required_level=60, **JANE))
    assert (a.lead, a.outcome, a.guide) == (Lead.BUILD, N, "now")
    assert (a.findings[0].code, a.findings[0].need) == ("level", 60)


def test_ex14_against_worn_guide_pick():
    a = answer(facts(slot(0, 15.1, "Belt", worn_guide_pick="Midnight Braid"), **JANE))
    assert (a.lead, a.outcome, a.replaces_guide) == (Lead.GUIDE_KEEP, B, "Midnight Braid")


@pytest.mark.parametrize("stage", STAGES)
def test_owners_case_is_worse_at_every_stage(stage):
    assert answer(facts(slot(4, -30), stage=stage)).outcome is W


# --- §7, one test per case ------------------------------------------------------------------


def test_case01_guide_pick_with_numbers():
    a = answer(guide(slot(4, -1)))
    assert (a.lead, a.outcome, a.slot) == (Lead.GUIDE_PICK, B, "Ring 1")


def test_case02_guide_pick_stops_the_skill():
    a = answer(guide(stopped()))
    assert a.lead is Lead.GUIDE_PICK and subjects(a, "skill_stops") == ["Earthshatter"]


@pytest.mark.parametrize(
    "block",
    [
        {"attributes": {"str": (0, 9), "dex": (0, 0), "int": (0, 0)}},
        {"spirit": (0, 30)},
        {"spirit": (20, 30)},
        {},
    ],
)
@pytest.mark.parametrize(("dps", "ehp", "then"), [(10, 10, B), (-20, -20, W), (0, 0, S)])
def test_case03_blocked_guide_unique_never_leads(block, dps, ehp, then):
    level = {} if block else {"required_level": 95}
    a = answer(guide(slot(dps, ehp, **block), **level))
    assert (a.lead, a.outcome, a.then) == (Lead.BUILD, N, then)


def test_case03_prefers_a_slot_where_it_can_be_worn():
    a = answer(guide(slot(30, 0, spirit=(0, 10)), slot(0, 0, "Ring 2")))
    assert (a.lead, a.outcome, a.slot) == (Lead.GUIDE_PICK, S, "Ring 2")


def test_case04_guide_pick_without_numbers():
    a = answer(guide(refusal="no_engine"))
    assert (a.lead, a.outcome, a.certainty) == (Lead.GUIDE_PICK, C, None)
    assert a.findings[0].code == "no_engine"
    assert subjects(a) == ["attributes", "spirit"]
    short = answer(guide(refusal="no_engine", required_level=95))
    assert (short.lead, short.outcome) == (Lead.BUILD, N)


def test_case05_guide_pick_with_unread_line():
    a = answer(guide(slot(20, 20), new_unread=("Odd line",)))
    assert (a.lead, a.outcome, a.certainty) == (Lead.GUIDE_PICK, B, LIKELY)
    assert subjects(a, "unread") == ["Odd line"]


def test_case06_wanted_later():
    a = answer(guide(slot(-20, -20), guide="later"))
    assert (a.lead, a.outcome, a.guide) == (Lead.BUILD, W, "later")


def test_case07_earlier_stage():
    a = answer(guide(slot(20, 20), guide="earlier"))
    assert (a.lead, a.guide) == (Lead.BUILD, "earlier")


def test_case08_second_copy_of_the_worn_guide_unique():
    a = answer(guide(slot(5, 5, worn_guide_pick="Ventor")))
    assert (a.lead, a.outcome, a.replaces_guide) == (Lead.BUILD, B, "Ventor")


@pytest.mark.parametrize(("dps", "ehp", "out"), [(12, 0, B), (13, -9, T), (0, 0, S)])
def test_case09_keep_your_guide_pick(dps, ehp, out):
    a = answer(facts(slot(dps, ehp, worn_guide_pick="Ventor")))
    assert (a.lead, a.outcome, a.replaces_guide) == (Lead.GUIDE_KEEP, out, "Ventor")


def test_case09_worse_and_not_yet_lead_as_normal():
    worse = answer(facts(slot(-9, -4, worn_guide_pick="Ventor")))
    wait = answer(facts(slot(9, 9, worn_guide_pick="Ventor"), required_level=99))
    for a, out in ((worse, W), (wait, N)):
        assert (a.lead, a.outcome, a.replaces_guide) == (Lead.BUILD, out, "Ventor")


def test_case09_free_ring_is_judged_first():
    a = answer(facts(slot(50, 50, worn_guide_pick="Ventor"), slot(-9, -9, "Ring 2")))
    assert (a.slot, a.outcome, a.replaces_guide) == ("Ring 2", W, None)


def test_case10_other_weapon_set():
    a = answer(guide(slot(50, 50), guide_other_set=True))
    assert (a.lead, a.outcome, a.slot, a.move_pct) == (Lead.GUIDE_PICK, C, None, None)
    assert a.findings[0].code == "other_set"
    assert not [f for f in a.findings if f.role == "weighed"]


def test_case11_rare_follows_the_build():
    assert answer(facts(slot(-9, -4))).lead is Lead.BUILD


def test_case12_two_guide_picks():
    a = answer(
        guide(
            slot(-9, -9, worn_guide_pick="Ventor"),
            slot(9, 9, "Ring 2", worn_guide_pick="Andvarius"),
        )
    )
    assert (a.lead, a.outcome, a.slot, a.replaces_guide) == (Lead.BUILD, B, "Ring 2", "Andvarius")


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("dps", [-40, -9, -3, 0, 4, 13, 60])
@pytest.mark.parametrize("ehp", [-40, -9, -3, 0, 4, 13, 60])
def test_cases_1_and_9_never_contradict_when_swapped(stage, dps, ehp):
    def mirror(p):
        return (1 / (1 + p / 100) - 1) * 100

    rare_over_unique = answer(facts(slot(dps, ehp, worn_guide_pick="Ventor"), stage=stage))
    unique_over_rare = answer(guide(slot(mirror(dps), mirror(ehp)), stage=stage))
    assert unique_over_rare.lead is Lead.GUIDE_PICK
    # never "wear the rare" while the other direction says "wear the unique"
    assert rare_over_unique.lead is Lead.GUIDE_KEEP or rare_over_unique.outcome is W


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize(
    ("dps", "ehp"),
    [
        (13.2, -8.5),
        (4, -30),
        (0, 9),
        (-31.2, 29.1),
        (5, 5),
        (0, 3),
        (3.05, 0),
        (0, -2.95),
        (2.9, 0),
    ],
)
def test_swapping_back_mirrors_the_answer(stage, dps, ehp):
    back = [(1 / (1 + p / 100) - 1) * 100 for p in (dps, ehp)]
    one = answer(facts(slot(dps, ehp), stage=stage)).outcome
    two = answer(facts(slot(*back), stage=stage)).outcome
    assert (one, two) in {(B, W), (W, B), (T, T), (S, S)}


# --- the decision table -----------------------------------------------------------------------


def test_resist_falling_below_need_turns_better_into_trade_off():
    a = answer(facts(slot(20, 0, resists=resists(cold=(75, 60)))))
    assert (a.outcome, a.certainty, a.findings[0].code) == (T, LIKELY, "resist_below_need")


def test_same_but_fixes_a_resist_is_better():
    a = answer(facts(slot(0, 0, resists=resists(cold=(40, 75)))))
    assert (a.outcome, a.certainty, a.findings[0].code) == (B, LIKELY, "resist_fixed")


def test_need_is_never_above_the_real_cap():
    capped = {e: Resist(30, 30, 30) for e in RESISTS} | {"fire": Resist(30, 20, 30)}
    a = answer(facts(slot(20, 0, resists=capped), stage="early"))
    assert [f.need for f in a.findings if f.code == "resist_below_need"] == [30]


def test_gate_leaves_worse_and_same_alone():
    for dps, out in ((-20, W), (0, S)):
        a = answer(facts(slot(dps, 0, spirit=(0, 30))))
        assert (a.outcome, a.then) == (out, None)


def test_shortfall_that_was_already_there_is_no_gate():
    assert answer(facts(slot(9, 9, spirit=(20, 20)))).outcome is B


def test_level_far_away_is_marked():
    assert answer(facts(slot(9, 9), level=60, required_level=80)).findings[0].subject == "far"


def test_the_dead_band_is_the_same_step_both_ways():
    for pct, out in ((3, B), (2.99, S), (-2.9, S), (-2.92, W), (-3, W)):
        assert answer(facts(slot(pct, 0))).outcome is out, pct
    for move, out in ((5, B), (-4.7, S), (-4.77, W)):  # 5% and what taking it off costs
        assert answer(facts(slot(0, 0, movement_pct=move))).outcome is out, move


def test_movement_weighs_lightly_and_has_a_wider_dead_band():
    assert answer(facts(slot(0, 0, movement_pct=4.9))).outcome is S
    a = answer(facts(slot(0, 0, movement_pct=10)))
    assert (a.outcome, a.move_pct) == (B, 10)
    assert answer(facts(slot(-10, 0, movement_pct=10))).outcome is T


def test_total_loss_stays_finite():
    assert answer(facts(slot(-100, 5))).outcome is W


def test_extra_skill_stopping_is_worse_but_not_sure():
    a = answer(facts(slot(50, 50, stops=("Totem",), extras={("Totem", 2, 1): None})))
    assert (a.outcome, a.certainty) == (W, LIKELY)


def test_main_skill_surviving_one_slot_is_not_a_stop():
    a = answer(facts(stopped(), slot(-1, 0, "Weapon 2")))
    assert (a.slot, a.outcome) == ("Weapon 2", S)


# --- refusals: no PoB numbers never gives Better or Worse -----------------------------------


@pytest.mark.parametrize(
    "f",
    [
        facts(refusal="no_build"),
        facts(refusal="no_engine"),
        facts(refusal="main_skill"),
        facts(refusal="unknown_base"),
        facts(refusal="needs_one_hand"),
        facts(unidentified=True),
        dataclasses.replace(facts(), slots=()),
        facts(base_has_dps=False),
        facts(base_has_dps=None),
        facts(stopped(), base_has_dps=None),
        facts(slot(None, 9)),
        facts(slot(9, None)),
        facts(slot(9, 9), slot(None, None, "Ring 2")),
        facts(unique=True, new_unread=("Odd",)),
        facts(unique=True, unvalued_grant="Herald"),
        Facts(),
    ],
)
def test_no_numbers_is_cant_tell(f):
    a = answer(f)
    assert (a.outcome, a.certainty, a.lead) == (C, None, Lead.BUILD)
    assert a.findings[0].role == "refuse"


# --- certainty --------------------------------------------------------------------------------


def test_one_sided_is_sure():
    assert answer(facts(slot(10, 0))).certainty is SURE
    assert answer(facts(slot(-10, 0))).certainty is SURE


@pytest.mark.parametrize(
    "s",
    [
        slot(10, -1),
        slot(10, 0, movement_pct=-1),
        slot(3.5, 0),  # one point less is inside the dead band
        slot(10, 0, extras={("Totem", 2, 1): -2}),
        slot(10, 0, resists=resists(chaos=(10, 9))),
        slot(10, 0, measured={k: (100, 100) for k in MEASURED} | {"leech": (100, 99)}),
        slot(10, 0, measured={k: (100, 100) for k in MEASURED} | {"leech": (100, None)}),
        slot(10, 0, measured={k: (100, 100) for k in MEASURED} | {"leech": (None, 5)}),
        slot(10, 0, worn_unread=("Odd",)),
        slot(10, 0, worn_conditions=("LowLife",)),
        slot(10, 0, spirit=(5, 5)),
        slot(10, 0, attributes={"str": (5, 5), "dex": (0, 0), "int": (0, 0)}),
    ],
)
def test_not_sure(s):
    a = answer(facts(s))
    assert (a.outcome, a.certainty) == (B, LIKELY)


@pytest.mark.parametrize(
    "kw",
    [
        {"gear_level": 84},
        {"calibration_mismatch": True},
        {"empty_sockets": True},
        {"lower_quality": True},
        {"new_conditions": ("LowLife",)},
    ],
)
def test_item_and_character_facts_rule_out_sure(kw):
    assert answer(facts(slot(10, 0), **kw)).certainty is LIKELY
    assert answer(facts(stopped(), **kw)).certainty is LIKELY


@pytest.mark.parametrize("dps", [10, -10])
def test_unread_line_on_either_side_rules_out_sure(dps):
    # it could be a drawback: departs from plan 6.1 on purpose
    assert answer(facts(slot(dps, 0), new_unread=("Odd",))).certainty is LIKELY
    assert answer(facts(slot(dps, 0, worn_unread=("Odd",)))).certainty is LIKELY
    assert answer(facts(stopped(), new_unread=("Odd",))).certainty is LIKELY


def test_sure_does_not_change_with_the_weights(monkeypatch):
    values = (-20, -4, -1, 0, 1, 4, 20)
    grid = [(d, e, m) for d in values for e in values for m in (-8, 0, 8)]

    def sure():
        out = {}
        for d, e, m in grid:
            a = answer(facts(slot(d, e, movement_pct=m)))
            if a.certainty is SURE:
                out[d, e, m] = a.outcome
        return out

    first = sure()
    assert first
    for dps_w, ehp_w in ((1, 3), (3, 1), (1, 1)):
        for ratio in (2, 4):
            monkeypatch.setitem(TUNING, "dps_weight", {"endgame": dps_w})
            monkeypatch.setitem(TUNING, "ehp_weight", {"endgame": ehp_w})
            monkeypatch.setitem(TUNING, "clear_ratio", ratio)
            assert sure() == first


# --- a missing input for each fact: named, and never Sure -----------------------------------

FACT_GAPS = {
    "level": [{"level": None}, {"required_level": None}],
    "sockets": [{"empty_sockets": None}],
    "quality": [{"lower_quality": None}],
    "conditions": [{"new_conditions": None}],
    "unread": [{"new_unread": None}],
    "grants": [{"grants": None}],
    "gear_age": [{"gear_level": None}],
}
SLOT_GAPS = {
    "attributes": [
        {"attributes": None},
        {"attributes": {"str": (0, 0)}},
        {"attributes_unaided": None},
    ],
    "spirit": [{"spirit": None}],
    "resists": [{"resists": None}, {"resists": {e: Resist(75, 75) for e in RESISTS}}],
    "movement": [{"movement_pct": None}],
    "side_numbers": [{"measured": None}, {"measured": {}}],
    "extra_skills": [{"extras": None}, {"extras": {("Totem", 2, 1): None}}],
    "unread": [{"worn_unread": None}],
    "conditions": [{"worn_conditions": None}],
    "grants": [{"lost_grants": None}],
}


@pytest.mark.parametrize(("name", "kw"), [(n, k) for n, ks in FACT_GAPS.items() for k in ks])
def test_missing_item_fact(name, kw):
    a = answer(facts(slot(-10, 0) if name == "unread" else slot(10, 0), **kw))
    assert name in subjects(a)
    # grants are only ever a note
    assert a.certainty is (SURE if name == "grants" else LIKELY)


@pytest.mark.parametrize(("name", "kw"), [(n, k) for n, ks in SLOT_GAPS.items() for k in ks])
def test_missing_slot_fact(name, kw):
    a = answer(facts(slot(10, 0, **kw)))
    assert name in subjects(a)
    assert a.certainty is LIKELY


def test_unknown_calibration_is_named():
    # the plan rules out Sure only for a *known* mismatch
    a = answer(facts(slot(10, 0), calibration_mismatch=None))
    assert "calibration" in subjects(a) and a.certainty is SURE


def test_unknown_stage_answers_only_what_all_stages_agree_on():
    a = answer(facts(slot(10, 0), stage=None))
    assert (a.outcome, a.certainty) == (B, LIKELY) and "stage" in subjects(a)
    split = answer(facts(slot(30, -8), stage=None))  # levelling Better, endgame Trade-off
    assert (split.outcome, split.findings[0].code) == (C, "stage")


def test_answer_round_trips():
    a = answer(facts(slot(9, 9), required_level=99))
    assert Answer.from_json(a.to_json()) == a
    none = answer(Facts())
    assert Answer.from_json(none.to_json()) == none


# --- shortfalls -------------------------------------------------------------------------------


def short(**points):
    return {a: points.get(a, (0, 0)) for a in ("str", "dex", "int")}


def found(a, code):
    return [(f.role, f.subject, f.before, f.after) for f in a.findings if f.code == code]


@pytest.mark.parametrize("asks", [None, {"str": 100}])
def test_old_shortfall_is_always_named_and_may_block_the_item(asks):
    a = answer(facts(slot(9, 9, attributes=short(str=(30, 30))), required_attributes=asks))
    assert (a.outcome, a.certainty) == (B, LIKELY)
    assert found(a, "attribute") == [("note", "str", 30, 30)]
    assert subjects(a, "attribute_check") == ["str"]


def test_old_shortfall_in_what_the_item_does_not_ask_is_only_named():
    a = answer(facts(slot(9, 9, attributes=short(str=(30, 30))), required_attributes={}))
    assert found(a, "attribute") == [("note", "str", 30, 30)]
    assert not subjects(a, "attribute_check")


@pytest.mark.parametrize(("have", "out"), [(70, N), (100, B), (120, B)])
def test_old_shortfall_against_the_items_own_requirement(have, out):
    s = slot(9, 9, attributes=short(str=(30, 30)), attribute_totals={"str": have})
    a = answer(facts(s, required_attributes={"str": 100}))
    assert a.outcome is out
    assert not subjects(a, "attribute_check")
    assert found(a, "attribute")[0][0] == ("gate" if out is N else "note")


def test_old_spirit_shortfall_is_named():
    a = answer(facts(slot(9, 9, spirit=(20, 20))))
    assert a.outcome is B and found(a, "spirit") == [("note", None, 20, 20)]


def test_short_on_both_readings_states_only_the_smaller_number():
    s = slot(9, 9, attributes=short(str=(0, 10)), attributes_unaided=short(str=(0, 40)))
    a = answer(facts(s))
    assert (a.outcome, a.then) == (N, B)
    assert found(a, "attribute_at_least") == [("gate", "str", 0, 10)]
    assert not found(a, "attribute")


def test_unknown_second_reading_states_no_exact_number():
    a = answer(facts(slot(9, 9, attributes=short(str=(0, 10)), attributes_unaided=None)))
    assert found(a, "attribute_at_least") == [("gate", "str", 0, 10)]


@pytest.mark.parametrize("unaided", [(0, 40), (40, 40)])
@pytest.mark.parametrize("name", ["str", "dex", "int"])
def test_short_on_one_reading_only_keeps_the_answer_and_asks_to_check(name, unaided):
    a = answer(facts(slot(10, 0, attributes_unaided=short(**{name: unaided}))))
    assert (a.outcome, a.certainty) == (B, LIKELY)
    assert found(a, "attribute_check") == [("note", name, None, None)]
    assert not [f for f in a.findings if f.code.startswith("attribute") and f.after]


# --- granted skills, extra skills, emptied slots ----------------------------------------------


def test_losing_a_granted_skill_is_a_warning_and_never_sure():
    a = answer(facts(slot(10, 0, lost_grants=("Skeletal Warrior",))))
    assert (a.outcome, a.certainty) == (B, LIKELY)
    first = next(f for f in a.findings if f.role != "weighed")
    assert (first.code, first.subject) == ("grants_lost", "Skeletal Warrior")


def test_extra_copy_of_the_main_skill_stopping_is_not_sure():
    copy = ("Earthshatter", 3, 1)
    s = slot(10, 0, stops=("Earthshatter",), extra_stops=(copy,), extras={copy: None})
    a = answer(facts(s))
    assert (a.outcome, a.certainty) == (W, LIKELY)
    assert subjects(a, "skill_stops") == ["Earthshatter"]
    assert "extra_skills" not in subjects(a)


def test_same_named_skill_in_another_group_is_still_unknown():
    a, b = ("Totem", 2, 1), ("Totem", 3, 1)
    s = slot(10, 0, stops=("Totem",), extra_stops=(a,), extras={a: None, b: None})
    assert "extra_skills" in subjects(answer(facts(s)))


def test_extra_stop_is_never_better_and_is_named():
    a = answer(facts(slot(50, 50, extra_stops=(("Totem", 2, 1),))))
    assert (a.outcome, a.certainty) == (W, LIKELY)
    assert subjects(a, "skill_stops") == ["Totem"]


def two_hander(**kw):
    return slot(10, 0, "Weapon 1", emptied=("Weapon 2",), **kw)


def test_two_hander_says_the_off_hand_comes_off():
    a = answer(facts(two_hander()))
    assert subjects(a, "comes_off") == ["Weapon 2"]


def test_emptied_guide_pick_follows_the_guide_pick_rules():
    keep = answer(facts(two_hander(emptied_guide_picks=("Sacred Flame",))))
    assert (keep.lead, keep.replaces_guide) == (Lead.GUIDE_KEEP, "Sacred Flame")
    both = answer(guide(two_hander(emptied_guide_picks=("Sacred Flame",))))
    assert (both.lead, both.replaces_guide) == (Lead.BUILD, "Sacred Flame")
    two = answer(facts(two_hander(worn_guide_pick="A", emptied_guide_picks=("B",))))
    assert two.replaces_guide == "A and B"


def test_slot_that_empties_no_guide_pick_is_judged_first():
    a = answer(facts(two_hander(emptied_guide_picks=("A",)), slot(-9, -9, "Weapon 2")))
    assert (a.slot, a.replaces_guide) == ("Weapon 2", None)


@pytest.mark.parametrize(
    "s",
    [
        slot(worn_guide_pick="Ventor"),
        two_hander(emptied_guide_picks=("Ventor",)),
    ],
)
def test_two_guide_picks_without_numbers_follow_the_build(s):
    a = answer(guide(s, refusal="no_engine"))
    assert (a.lead, a.outcome, a.replaces_guide) == (Lead.BUILD, C, "Ventor")


def test_one_free_slot_without_numbers_keeps_the_guide_lead():
    a = answer(guide(slot(worn_guide_pick="Ventor"), slot(name="Ring 2"), refusal="no_engine"))
    assert (a.lead, a.replaces_guide) == (Lead.GUIDE_PICK, None)
