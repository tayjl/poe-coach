"""The certainty checks (decision-engine plan, step 7): what the second pass asks, and what it may
and may not do to the answer. No engine here; tests/calc/test_second_pass.py has the real one."""

import dataclasses

import pytest
from verdict.test_decide import GUIDE, RARE, WHO, delta

from poecoach.calc.engine import NO_SWITCH, EngineError
from poecoach.core.models import Certainty, Finding, Outcome
from poecoach.ingest.itemtext import Mod
from poecoach.verdict import certainty
from poecoach.verdict.certainty import MAX_CALLS, Recheck, asks, second_pass
from poecoach.verdict.decide import Check, decide
from poecoach.verdict.explain import sentence

RUNED = "Rarity: Rare\nQuality: +20% (augmented)\n--------\n+10% to Fire Resistance (rune)"
SOCKETED = dataclasses.replace(RARE, sockets=1)
WEARS = dataclasses.replace(WHO, worn={"Ring 2": RUNED})


def judged(first, *again, item=RARE, who=WHO):
    """The final verdict: `first` is the swap's delta, `again` (name, delta) of each recheck."""
    found = tuple(Recheck(name, d) for name, d in again)
    return decide(item, who, GUIDE, None, Check((first,), "Fireball", rechecks=found)).answer


def codes(a):
    return [f.code for f in a.findings]


def low_life(dps=0.0, ehp=0.0, **kw):
    return delta(dps, ehp, **{"new_conditions": ("LowLife",)} | kw)


# -- what is asked -----------------------------------------------------------------------------


def test_nothing_to_ask_is_final_at_once():
    a = decide(RARE, WHO, GUIDE, None, Check((delta(12, 8),), "Fireball")).answer
    assert a.checks_done and a.certainty is Certainty.SURE


@pytest.mark.parametrize(
    ("item", "who", "d"),
    [
        (RARE, WHO, low_life(12, 8)),
        (RARE, WHO, delta(12, 8, worn_conditions=("LowLife",))),
        (SOCKETED, WEARS, delta(12, 8)),
        (RARE, WEARS, delta(-12, -8)),
    ],
)
def test_the_first_answer_says_checks_are_due_and_is_never_sure(item, who, d):
    a = decide(item, who, GUIDE, None, Check((d,), "Fireball")).answer
    assert not a.checks_done and a.certainty is Certainty.LIKELY
    done = decide(item, who, GUIDE, None, Check((d,), "Fireball", rechecks=())).answer
    assert done == dataclasses.replace(a, checks_done=True)  # nothing learnt, nothing changed


def test_runes_are_asked_for_only_where_the_player_could_add_them():
    rune = Mod("+10 to maximum Life", None, (10,))
    worn = {"Ring 2": RUNED}
    plain = {"Ring 2": "Rarity: Rare\nQuality: 0\nRune: None"}
    best = dataclasses.replace(SOCKETED, quality=20)
    assert asks(SOCKETED, delta(), worn) == (None,)
    assert asks(best, delta(), worn) == (None,)
    assert asks(dataclasses.replace(best, runes=(rune,)), delta(), worn) == ()
    assert asks(SOCKETED, delta(), plain) == asks(SOCKETED, delta(), {}) == ()
    assert asks(SOCKETED, delta(ignored=("Ring 2",)), worn) == ()
    for flag in ("corrupted", "mirrored"):
        assert asks(dataclasses.replace(SOCKETED, **{flag: True}), delta(), worn) == ()


def test_one_line_with_many_conditions_leaves_calls_for_the_others():
    ailments = tuple(f"Enemy:{x}" for x in ("Frozen", "Chilled", "Shocked", "Ignited", "Poisoned"))
    d = delta(
        new_conditions=(*ailments, "LowLife"),
        new_condition_lines=(ailments, ("LowLife",)),
        worn_conditions=("Moving",),
        worn_condition_lines=(("Moving",),),
    )
    assert asks(RARE, d, {}) == ("Enemy:Frozen", "LowLife", "Moving", "Enemy:Chilled")


def test_no_ehp_needs_no_second_look():
    assert asks(RARE, low_life(12, None), {}) == ()


def test_a_condition_of_the_worn_item_is_said_as_the_worn_items():
    a = judged(low_life(12, 8, worn_conditions=("LowLife", "Moving")))
    said = [(f.code, f.subject) for f in a.findings if "condition" in f.code]
    assert said == [("condition", "LowLife"), ("worn_condition", "Moving")]
    worn = low_life(12, 8, new_conditions=(), worn_conditions=("LowLife",))
    a = judged(worn, ("LowLife", dataclasses.replace(worn, dps_pct=-20, ehp_pct=-9)))
    assert "condition_worse" in codes(a) and "worn_condition" not in codes(a)


def test_a_stopped_skill_needs_no_second_look():
    for d in (
        low_life(None, stops=("Fireball",)),
        low_life(falls_back=("Fireball", 2)),
        low_life(extra_stops=(("Totem", 2, 1),)),
    ):
        assert asks(SOCKETED, d, {"Ring 2": RUNED}) == ()


def test_at_most_four_calls_one_per_step(monkeypatch):
    names = tuple("ABCDEF")
    d = delta(new_conditions=names[:3], worn_conditions=names[2:])
    assert len(asks(SOCKETED, d, {"Ring 2": RUNED})) == MAX_CALLS == 4
    calls = []

    def evaluate(client, slot, text, **how):
        calls.append(how)
        if how.get("conditions") == ("A",):
            raise EngineError("no switch", NO_SWITCH)
        return d

    monkeypatch.setattr(certainty, "evaluate", evaluate)
    check = Check((d,), "Fireball", extras=(("Totem", 2, 1),))
    first = decide(SOCKETED, WEARS, GUIDE, None, Check((d,), "Fireball")).answer
    steps = second_pass(None, "text", SOCKETED, check, first, WEARS.worn)
    done = None
    for step in range(1, 9):
        try:
            next(steps)
        except StopIteration as stop:
            done = stop.value
            break
        assert len(calls) == step
    assert len(calls) == 4 and all(c["extras"] == ((2, 1),) for c in calls)
    assert [r.name for r in done.rechecks] == [None, "B", "C"]  # A has no switch: left out


@pytest.mark.parametrize("code", ["timeout", "crashed", None])
def test_an_engine_problem_ends_the_pass_with_what_it_has(monkeypatch, code):
    def evaluate(*_, **__):
        raise EngineError("gone", code)

    monkeypatch.setattr(certainty, "evaluate", evaluate)
    d = low_life(12, 8, worn_conditions=("Moving",))
    check = Check((d,), "Fireball")
    first = decide(RARE, WHO, GUIDE, None, check).answer
    with pytest.raises(StopIteration) as stop:
        next(second_pass(None, "text", RARE, check, first, {}))
    a = decide(RARE, WHO, GUIDE, None, stop.value.value).answer
    assert a.checks_done and a.certainty is Certainty.LIKELY
    assert codes(a)[-2:] == ["condition", "worn_condition"]


# -- conditions --------------------------------------------------------------------------------


def test_better_on_low_life():
    a = judged(low_life(0, 0), ("LowLife", low_life(14.3, 0)))
    assert (a.outcome, a.certainty, a.checks_done) == (Outcome.SAME, Certainty.LIKELY, True)
    assert Finding("condition_better", "note", "LowLife") in a.findings
    assert "condition" not in codes(a)  # said once


def test_the_new_line_comes_right_after_the_numbers():
    a = judged(low_life(-10, 0), ("LowLife", low_life(20, 0)))
    assert codes(a)[:2] == ["dps", "condition_better"]


def test_the_same_answer_either_way_may_be_sure():
    a = judged(low_life(12, 8), ("LowLife", low_life(20, 8)))
    assert (a.outcome, a.certainty) == (Outcome.BETTER, Certainty.SURE)
    assert "condition" in codes(a)  # the numbers still leave it out


@pytest.mark.parametrize(
    ("first", "again"),
    [
        (low_life(12, 8), [("LowLife", low_life(12, -1))]),  # Better, but no longer one-sided
        (low_life(12, -1), [("LowLife", low_life(12, 8))]),
        (low_life(12, 8), []),  # PoB has no switch for it
        # two conditions: together they might tip it
        (
            low_life(12, 8, worn_conditions=("Moving",)),
            [("LowLife", low_life(12, 8)), ("Moving", low_life(12, 8))],
        ),
        (low_life(12, 8, new_unread=("Odd",)), [("LowLife", low_life(12, 8))]),
    ],
)
def test_what_keeps_it_likely(first, again):
    a = judged(first, *again)
    assert (a.outcome, a.certainty) == (Outcome.BETTER, Certainty.LIKELY)
    assert "condition" in codes(a)


def waiting(*lines, worn=(), **kw):
    """A swap with these lines waiting for conditions; it changes 12% DPS unless `kw` says."""
    kw = {"dps": 12, "ehp": 8} | kw
    return delta(
        new_conditions=tuple(dict.fromkeys(n for line in lines for n in line)),
        new_condition_lines=lines,
        worn_conditions=tuple(dict.fromkeys(n for line in worn for n in line)),
        worn_condition_lines=worn,
        **kw,
    )


def named(a):
    return [(f.code, f.subject) for f in a.findings if "condition" in f.code]


def test_a_condition_that_changes_nothing_is_not_named():
    """A line for bows on a mace build: 0% on low life as well."""
    d = waiting(("LowLife",), ("Moving",), worn=(("Leeching",),))
    a = judged(d, ("LowLife", d), ("Moving", dataclasses.replace(d, dps_pct=15)), ("Leeching", d))
    assert named(a) == [("condition", "Moving")]
    assert (a.outcome, a.certainty) == (Outcome.BETTER, Certainty.LIKELY)
    only = waiting(("LowLife",))
    assert judged(only, ("LowLife", only)).certainty is Certainty.SURE


@pytest.mark.parametrize(
    "changed",
    [
        {"ehp": 8.1},
        {"movement_pct": 1.0},
        {"mana_cost": (10.0, 12.0)},
        {"minion_limit": (None, 2.0)},
        {"resists": {"Fire": 74}},
        {"measured": {"leech": (100.0, 101.0)}},
    ],
)
def test_any_number_that_changes_keeps_the_condition_named(changed):
    then = waiting(("LowLife",), **changed)
    assert ("condition", "LowLife") in named(judged(waiting(("LowLife",)), ("LowLife", then)))


def test_two_conditions_on_one_line_stay_named():
    """ "if you've Killed a Bleeding Enemy Recently": one alone changes nothing, both may."""
    d = waiting(("KilledRecently", "Enemy:Bleeding"), ("KilledRecently",))
    a = judged(d, ("KilledRecently", d), ("Enemy:Bleeding", d))
    assert named(a) == [("condition", "KilledRecently"), ("condition", "Enemy:Bleeding")]


def test_a_condition_pob_has_no_switch_for_stays_named():
    assert named(judged(waiting(("Rage",)))) == [("condition", "Rage")]


def test_a_blocked_item_says_nothing_about_conditions():
    """ "Better on low life" would read as "wear it then"."""
    blocked = low_life(10, -9, spirit=(0, 30))
    a = judged(blocked, ("LowLife", low_life(30, 9, spirit=(0, 30))))
    assert (a.outcome, "condition" in codes(a)) == (Outcome.NOT_YET, True)
    a = judged(low_life(10, 9), ("LowLife", low_life(10, 9, spirit=(0, 30))))
    assert (a.outcome, a.certainty) == (Outcome.BETTER, Certainty.LIKELY)
    assert "condition_not_yet" not in codes(a)


# -- runes and quality -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "again", "code"),
    [
        ((-10, 0), (10, 0), "runes_better"),
        ((-10, 0), (0, 0), "runes_same"),
        ((-10, 0), (10, -10), "runes_trade_off"),
        ((0, 0), (10, 0), "runes_better"),
        ((10, 0), (20, 0), None),
        ((10, -10), (0, 0), None),
        ((0, 0), (-10, 0), None),
    ],
)
def test_the_same_runes_are_named_only_when_the_answer_improves(first, again, code):
    with_runes = delta(*again, matched=("runes", "quality"))
    a = judged(delta(*first), (None, with_runes), item=SOCKETED, who=WEARS)
    assert a.certainty is Certainty.LIKELY and a.checks_done
    said = [f for f in a.findings if f.code.startswith("runes_")]
    assert said == ([Finding(code, "note", "runes_quality")] if code else [])
    assert ("runes" in codes(a)) is (code is None)


def test_runes_pob_did_not_add_are_not_claimed():
    a = judged(delta(0, 0), (None, delta(10, 0)), item=SOCKETED, who=WEARS)
    assert "runes_better" not in codes(a)


# -- never a flip ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["LowLife", None])
@pytest.mark.parametrize("first", [(20, 20), (-20, -20), (20, -20), (0, 0)])
@pytest.mark.parametrize("again", [(20, 20), (-20, -20), (20, -20), (0, 0), (None, 0)])
def test_the_second_pass_never_changes_the_answer(name, first, again):
    d = low_life(*first)
    stops = ("Fireball",) if again[0] is None else ()
    before = decide(SOCKETED, WEARS, GUIDE, None, Check((d,), "Fireball"))
    check = Check(
        (d,),
        "Fireball",
        rechecks=(Recheck(name, low_life(*again, stops=stops, matched=("runes",))),),
    )
    after = decide(SOCKETED, WEARS, GUIDE, None, check)
    for field in ("outcome", "lead", "slot", "then"):
        assert getattr(after.answer, field) == getattr(before.answer, field)
    assert (after.kind, after.dps_pct, after.ehp_pct) == (
        before.kind, before.dps_pct, before.ehp_pct,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("finding", "said"),
    [
        (
            ("worn_condition", "LowLife"),
            "Part of your worn item only counts on this condition: low life.",
        ),
        (("condition_better", "LowLife"), "It is better when this condition is true: low life."),
        (
            ("condition_trade_off", "Enemy:LowLife"),
            "It is a trade-off when this condition is true: enemy low life.",
        ),
        (
            ("runes_better", "runes_quality"),
            "It is better with the same runes and quality as your worn item.",
        ),
    ],
)
def test_each_new_finding_is_a_sentence(finding, said):
    code, subject = finding
    assert sentence(Finding(code, "note", subject)) == said
