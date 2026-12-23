"""What would make this work? (decision-engine plan, step 9)."""

import dataclasses

import pytest
from calc.pobhelpers import FIXTURES
from calc.test_second_pass import Counting, ring
from calc.test_statrank import finish
from calc.test_swaps import _worn
from verdict.test_decide import GUIDE, RARE, WHO, delta

from poecoach.calc import pairs_search
from poecoach.calc.compare import compare
from poecoach.calc.engine import EngineError
from poecoach.calc.pairs_search import MAX_CALLS, ItemPair, Partner, find_pair, offered
from poecoach.core.models import Answer, Finding, Outcome
from poecoach.ingest.itemtext import parse_item
from poecoach.verdict.decide import Character, Check, Guide, decide

RINGS = ("Ring 1", "Ring 2")
TRADE = Answer(Outcome.TRADE_OFF, slot="Ring 1")


def partner(name: str, line: str = "+10 to maximum Life") -> Partner:
    return Partner(name, ring(line).replace("Doom Loop", name), RINGS)


@pytest.mark.parametrize(
    ("answer", "yes"),
    [
        (TRADE, True),
        (Answer(Outcome.NOT_YET, findings=(Finding("spirit", "gate", None, 0, 9),)), True),
        (Answer(Outcome.NOT_YET, findings=(Finding("level", "gate", None, 50, need=60),)), False),
        (Answer(Outcome.WORSE, findings=(Finding("skill_stops", "gate", "X"),)), True),
        (
            Answer(
                Outcome.WORSE,
                findings=(Finding("dps", "weighed", after=-9), Finding("spirit", "gate")),
            ),
            False,
        ),
        (Answer(Outcome.BETTER), False),
        (Answer(Outcome.SAME), False),
        (Answer(Outcome.CANT_TELL), False),
    ],
)
def test_when_it_is_offered(answer, yes):
    assert offered(answer) is yes


@pytest.fixture
def pob(monkeypatch):
    """PoB played by a function: (slot, how) -> SlotDelta or an error to raise."""
    calls = []

    def play(reply):
        def evaluate(client, slot, text, **how):
            calls.append((slot, text, how.get("swaps")))
            out = reply(slot, text, how.get("swaps"))
            if isinstance(out, Exception):
                raise out
            return out

        monkeypatch.setattr(pairs_search, "evaluate", evaluate)
        return calls

    return play


def search(partners, who=WHO, first=TRADE, item=RARE):
    check = Check((delta(slot="Ring 1"), delta(slot="Ring 2")), "Fireball")
    text = ring("+1 to Strength")
    return finish(find_pair(None, text, item, first, partners, who, GUIDE, check))


def test_never_more_than_the_cap_one_call_per_step(pob):
    calls = pob(lambda slot, text, swaps: delta(20, -20, slot=slot))
    found, steps = search([partner(f"Ring {n}") for n in range(40)])
    assert (found, len(calls)) == (None, MAX_CALLS) and steps == MAX_CALLS == 24


def test_stops_at_the_first_pair_that_is_better(pob):
    def reply(slot, text, swaps):
        if swaps and "Good One" in swaps[1][1]:
            return delta(20, 10, slot=slot)
        return delta(20, -20, slot=slot) if swaps else delta(0, 12, slot=slot)

    calls = pob(reply)
    found, _ = search([partner("Bad One"), partner("Good One"), partner("Last One")])
    assert found == ItemPair("Good One", "Ring 1", "Ring 2", 20, 10)
    assert len(calls) == 4  # two for the bad one, the pair, the good one alone


def test_a_partner_that_does_it_all_is_no_answer(pob):
    pob(lambda slot, text, swaps: delta(20, 10, slot=slot) if swaps else delta(20, 30, slot=slot))
    assert search([partner("Good One")])[0] is None


@pytest.mark.parametrize(
    "kw",
    [
        {"spirit": (0, 10)},
        {"required_level": 99},  # the partner's level
        {"resists": {"Fire": 10}},
        {"stops": ("Fireball",)},
    ],
)
def test_a_pair_with_a_gate_is_not_better(pob, kw):
    dps = None if "stops" in kw else 30
    pob(lambda slot, text, swaps: delta(dps, 30, slot=slot, **kw))
    assert search([partner("Good One")])[0] is None


def test_it_never_takes_off_a_guide_pick(pob):
    pob(lambda slot, text, swaps: delta(30, 30, slot=slot) if swaps else delta(0, 0, slot=slot))
    who = dataclasses.replace(WHO, guide_picks={"Ring 2": "Ventor"})
    assert search([partner("Good One")], who)[0] is None
    assert search([partner("Good One")])[0] is not None


def test_no_ehp_is_no_pair(pob):
    pob(lambda slot, text, swaps: delta(30, None, slot=slot))
    assert search([partner("Good One")])[0] is None
    # the pair has one, the partner alone has not: nothing shows the pair is worth it
    pob(lambda slot, text, swaps: delta(30, 30 if swaps else None, slot=slot))
    assert search([partner("Good One")])[0] is None


@pytest.mark.parametrize(
    ("weapon_set", "tried"), [(1, "Weapon 1"), (2, "Weapon 1 Swap"), (None, None)]
)
def test_partner_weapons_only_in_the_compared_set(pob, weapon_set, tried):
    calls = pob(lambda slot, text, swaps: delta(20, -20, slot=slot))
    check = Check((delta(slot="Ring 1", weapon_set=weapon_set),), "Fireball")
    wand = Partner("Wand", ring("+9 to Strength"), ("Weapon 1", "Weapon 1 Swap"))
    finish(find_pair(None, ring("+1 to Strength"), RARE, TRADE, [wand], WHO, GUIDE, check))
    assert [swaps[1][0] for _, _, swaps in calls] == ([tried] if tried else [])


def test_partners_that_make_no_pair_cost_no_calls(pob):
    calls = pob(lambda slot, text, swaps: delta(30, 30, slot=slot))
    worn = partner("Worn One")
    who = dataclasses.replace(WHO, worn={"Ring 2": worn.text})
    hidden = Partner("Hidden", ring("x") + "\n--------\nUnidentified", RINGS)
    itself = Partner("Itself", ring("+1 to Strength"), RINGS)
    assert search([worn, hidden, itself, Partner("Junk", "junk", RINGS)], who) == (None, 0)
    assert search([partner("Good One")], first=Answer(Outcome.BETTER)) == (None, 0)
    assert not calls


def test_an_illegal_pair_is_passed_over_and_a_crash_is_not(pob):
    pob(lambda slot, text, swaps: EngineError("no", "illegal_slot"))
    assert search([partner("Good One")]) == (None, 2)
    pob(lambda slot, text, swaps: EngineError("gone", "crashed"))
    with pytest.raises(EngineError):
        search([partner("Good One")])


# -- the real engine ---------------------------------------------------------------------------


@pytest.mark.pob
def test_a_made_up_two_ring_fix_on_jane(pob_client):
    """A damage ring without the worn ring's defences, and a ring that brings them back."""
    pob_client.load((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8"))
    before = pob_client.stats(recalc=True)
    text = ring("+1 to Level of all Spell Skills", "-110 to maximum Life")
    item, worn = parse_item(text), _worn("jane_lich.xml")
    who = Character("levelling", 50, worn)
    check = Check(tuple(compare(pob_client, text, RINGS)), "Soul Extraction")
    first = decide(item, who, Guide(), None, check).answer
    numbers = [(d.slot, round(d.dps_pct, 1), round(d.ehp_pct, 1)) for d in check.deltas]
    print(f"\nalone: {first.outcome} {numbers}")
    assert first.outcome is Outcome.TRADE_OFF
    partners = [
        partner("Dull Loop", "+3 to Dexterity"),
        partner("Life Loop", "+110 to maximum Life\n+20% to all Elemental Resistances"),
    ]
    counting = Counting(pob_client)
    found, steps = finish(find_pair(counting, text, item, first, partners, who, Guide(), check))
    print(f"pair: {found}, {counting.calls} calls")
    assert found is not None and found.partner == "Life Loop"
    assert found.dps_pct > 3 and found.ehp_pct > -3
    assert steps == counting.calls <= MAX_CALLS
    assert pob_client.stats(recalc=True) == before
