"""The certainty checks on the real engine: conditions switched on, and the worn runes and quality
on the new item (decision-engine plan, step 7)."""

import queue
import re

import pytest
from calc.pobhelpers import FIXTURES
from calc.test_swaps import SCEPTRE, _item, _unchanged, _with, _worn

from poecoach.calc.compare import compare, evaluate
from poecoach.calc.engine import NO_SWITCH, EngineClient, EngineError
from poecoach.core.models import Outcome, SnapshotRef
from poecoach.engine.manager import EngineManager
from poecoach.ingest.itemtext import parse_item
from poecoach.verdict.certainty import second_pass
from poecoach.verdict.decide import Character, Check, Guide, decide

pytestmark = pytest.mark.pob

JANE = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
CONDITIONAL = [
    ("20% increased Damage while on Low Life", "LowLife", "conditionLowLife"),
    ("30% increased Damage if you've Killed Recently", "KilledRecently", "conditionKilledRecently"),
    (
        "30% increased Damage against Enemies that are on Low Life",
        "Enemy:LowLife",
        "conditionEnemyLowLife",
    ),
]


def ring(*lines: str) -> str:
    return (
        "Item Class: Rings\nRarity: Rare\nDoom Loop\nIron Ring\n--------\nItem Level: 70\n"
        "--------\n" + "\n".join(lines)
    )


def helmet(*extra: str) -> str:
    return (
        "Item Class: Helmets\nRarity: Rare\nDoom Crown\nGold Circlet\n--------\n"
        "Energy Shield: 70\n--------\nSockets: S \n--------\nItem Level: 69\n--------\n"
        "+60 to maximum Energy Shield" + "".join(f"\n--------\n{x}" for x in extra)
    )


class Counting:
    """The engine, counting the swaps it is asked for."""

    def __init__(self, client):
        self.client, self.calls = client, 0

    def eval_item(self, *args, **kw):
        self.calls += 1
        return self.client.eval_item(*args, **kw)


def run(client, text: str, slot: str):
    """(first answer, final answer, PoB calls of the second pass), as the app would."""
    item, worn = parse_item(text), _worn("jane_lich.xml")
    who = Character("levelling", 50, worn, snapshot=SnapshotRef("save", level_at=50))
    check = Check(tuple(compare(client, text, [slot])), "Soul Extraction")
    first = decide(item, who, Guide(), None, check).answer
    counting = Counting(client)
    steps = second_pass(counting, text, item, check, first, worn)
    while True:
        before = counting.calls
        try:
            next(steps)
        except StopIteration as stop:
            return first, decide(item, who, Guide(), None, stop.value).answer, counting.calls
        assert counting.calls - before == 1


@pytest.mark.parametrize(("line", "name", "option"), CONDITIONAL)
def test_a_condition_is_what_ticking_it_in_pob_gives(pob_client, line, name, option):
    ticked = re.sub(
        r"(<ConfigSet [^>]*>)", rf'\1<Input name="{option}" boolean="true"/>', JANE, count=1
    )
    pob_client.load(ticked)
    slow = pob_client.eval_item("Ring 1", ring(line))
    pob_client.load(JANE)
    plain = pob_client.eval_item("Ring 1", ring(line))
    assert plain["item"]["new"]["conditions"] == [name] and plain["delta"]["dps"] == 0
    fast = pob_client.eval_item("Ring 1", ring(line), conditions=[name])
    assert fast["delta"]["dps"] > 0
    assert (fast["before"], fast["after"]) == (slow["before"], slow["after"])


def test_a_condition_counts_for_the_extra_skills_too(pob_client):
    pob_client.load(JANE)
    rows = {r["name"]: (r["group"], r["index"]) for r in pob_client.skills()["skills"]}
    extras = [rows["Essence Drain"]]
    text = ring("40% increased Damage while on Low Life")

    def change(*conditions):
        return evaluate(pob_client, "Ring 1", text, extras=extras, conditions=conditions).extras[0]

    first = change()
    assert change("LowLife") > first + 1
    assert change() == first  # the numbers kept for the worn gear are the unticked ones


def test_everything_is_put_back_also_after_an_error(pob_client):
    pob_client.load(JANE)
    before = pob_client.stats(recalc=True)
    text = ring(CONDITIONAL[0][0])
    pob_client.eval_item("Ring 1", text, conditions=["LowLife", "Enemy:LowLife"])
    assert pob_client.stats(recalc=True) == before
    pob_client.eval_item("Weapon 1", SCEPTRE, conditions=["LowLife"])  # grants a skill
    assert pob_client.stats(recalc=True) == before
    for slot, bad, names, code in (
        ("Ring 1", text, ["LowLife", "Stationary"], NO_SWITCH),  # it wants a number of seconds
        ("Ring 1", text, ["NoSuchThing"], NO_SWITCH),
        ("Weapon 1", ring(), ["LowLife"], "illegal_slot"),
        ("Ring 1", "Rarity: Rare\nX\nNo Such Base", ["LowLife"], "unknown_base"),
    ):
        with pytest.raises(EngineError) as e:
            pob_client.eval_item(slot, bad, conditions=names)
        assert e.value.code == code
        assert pob_client.stats(recalc=True) == before
    for slot, worn in _worn("jane_lich.xml").items():
        _unchanged(pob_client.eval_item(slot, worn))


def test_after_a_timeout_the_build_is_the_same(tmp_path, monkeypatch):
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    client = EngineClient(manager.version_dir(status.active_version), tmp_path, backoff=())
    try:
        client.load(JANE)
        before = client.stats(recalc=True)

        def too_slow(*_a, **_k):  # a tiny real limit is a race: PoB can win it
            raise queue.Empty

        monkeypatch.setattr(client._lines, "get", too_slow)  # the next worker has its own
        with pytest.raises(EngineError) as e:
            client.eval_item("Ring 1", ring(CONDITIONAL[0][0]), conditions=["LowLife"])
        assert e.value.code == "timeout"
        assert client.stats(recalc=True) == before
    finally:
        client.close()


def test_a_low_life_ring_reads_better_on_low_life(pob_client):
    """Plan step 7's own case: not 0%, and not a claim that it is better now."""
    pob_client.load(JANE)
    worn = "\n".join(_worn("jane_lich.xml")["Ring 1"].splitlines()[-4:])
    text = ring(*worn.splitlines(), "60% increased Damage while on Low Life")
    first, final, calls = run(pob_client, text, "Ring 1")
    print(f"\nfirst {first.outcome} then {[(f.code, f.subject) for f in final.findings[:3]]}")
    assert first.outcome is final.outcome is Outcome.SAME
    assert (first.checks_done, final.checks_done, calls) == (False, True, 1)
    assert [f.subject for f in final.findings if f.code == "condition_better"] == ["LowLife"]


@pytest.mark.parametrize(
    ("line", "named"),
    [
        ("40% increased Chaos Damage while on Low Life", True),
        # no list of weapons and skills would tell: her damage is chaos over time
        ("40% increased Fire Damage while on Low Life", False),
        ("40% increased Damage with Bow Skills while on Low Life", False),
        ("Herald Skills deal 40% increased Damage while on Low Life", False),
    ],
)
def test_a_condition_the_main_skill_has_no_use_for_is_not_named(pob_client, line, named):
    pob_client.load(JANE)
    worn = _worn("jane_lich.xml")["Ring 1"].splitlines()[-4:]
    first, final, _calls = run(pob_client, ring(*worn, line), "Ring 1")

    def said(a):
        return any("condition" in f.code and f.subject == "LowLife" for f in a.findings)

    assert first.outcome is final.outcome and said(first) and said(final) is named


def test_the_worn_runes_and_quality_on_the_new_item(pob_client):
    pob_client.load(JANE)
    before = pob_client.stats(recalc=True)
    plain = evaluate(pob_client, "Helmet", helmet())
    same = evaluate(pob_client, "Helmet", helmet(), match_worn=True)
    assert plain.matched == () and same.matched == ("runes", "quality")
    assert same.es > plain.es and same.ehp_pct > plain.ehp_pct
    # what PoB makes of the item with them written on it
    written = helmet().replace("Energy Shield: 70", "Quality: +11%\nEnergy Shield: 70")
    written = written.replace("Sockets: S \n", "Sockets: S \nRune: Lesser Iron Rune\n").replace(
        "+60 to", "14% increased Armour, Evasion and Energy Shield (rune)\n--------\n+60 to"
    )
    assert evaluate(pob_client, "Helmet", written).es == pytest.approx(same.es, abs=1)
    assert pob_client.stats(recalc=True) == before


@pytest.mark.parametrize("flag", ["Corrupted", "Mirrored"])
def test_an_item_that_cannot_change_gets_no_runes(pob_client, flag):
    pob_client.load(JANE)
    d = evaluate(pob_client, "Helmet", helmet(flag), match_worn=True)
    assert d.matched == () and d == evaluate(pob_client, "Helmet", helmet(flag))
    assert run(pob_client, helmet(flag), "Helmet")[2] == 0


def test_runes_that_do_not_fit_are_left_out(pob_client):
    """The worn body armour has two runes; one socket can't take "the same runes"."""
    pob_client.load(JANE)
    body = (
        "Item Class: Body Armours\nRarity: Rare\nDoom Coat\nPilgrim Vestments\n--------\n"
        "Sockets: {}\n--------\nItem Level: 60\n--------\n+40 to maximum Life"
    )
    one = evaluate(pob_client, "Body Armour", body.format("S"), match_worn=True)
    two = evaluate(pob_client, "Body Armour", body.format("S S"), match_worn=True)
    assert (one.matched, two.matched) == ((), ("runes",))
    assert two.resists["Fire"] > one.resists["Fire"]


def test_an_item_that_needs_no_checks_costs_no_calls(pob_client):
    pob_client.load(_with("jane_lich.xml", {}))
    first, final, calls = run(pob_client, _item("02"), "Ring 1")
    assert (first, calls) == (final, 0) and first.checks_done


def test_the_first_answer_costs_one_call_per_slot(pob_client):
    pob_client.load(JANE)
    counting = Counting(pob_client)
    compare(counting, ring(CONDITIONAL[0][0]), ["Ring 1", "Ring 2"])
    assert counting.calls == 2
