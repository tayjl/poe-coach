"""PoB numbers that are no numbers (0, missing, infinite EHP; infinite DPS) and lines it reads
without counting them: never a 0 %, never a Sure. On the real engine."""

import re

import pytest
from calc.pobhelpers import FIXTURES
from calc.test_second_pass import Counting, ring, run
from calc.test_statrank import finish
from calc.test_swaps import _worn

from poecoach.calc.compare import compare, evaluate
from poecoach.calc.engine import NO_NUMBERS, EngineError
from poecoach.calc.statrank import rank_stats
from poecoach.core.models import Outcome
from poecoach.ingest.itemtext import parse_item
from poecoach.ingest.pobxml import write_build
from poecoach.verdict.decide import Character, Check, Guide, decide

pytestmark = pytest.mark.pob

HUGE = "9" * 400  # more than a number can hold: infinite for PoB


def over_time(fixture: str) -> str:
    """The save with "Enemy Damage Type" set to Damage over Time: PoB then has no EHP."""
    xml = (FIXTURES / fixture).read_text(encoding="utf-8")
    tick = '<Input name="enemyDamageType" string="DamageOverTime"/>'
    return re.sub(r"(<ConfigSet [^>]*>)", rf"\1{tick}", xml, count=1)


def test_a_build_without_ehp_cant_tell(pob_client):
    text = ring("+1 to Level of all Spell Skills", "-300 to maximum Life")
    who = Character("levelling", 50, _worn("jane_lich.xml"))

    def judged(xml):
        pob_client.load(xml)
        check = Check(tuple(compare(pob_client, text, ["Ring 1", "Ring 2"])), "Soul Extraction")
        return decide(parse_item(text), who, Guide(), None, check)

    assert judged(over_time("jane_lich.xml")).reason_code == "no_numbers"
    plain = judged((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")).answer
    assert plain.outcome is Outcome.TRADE_OFF


@pytest.mark.parametrize("fixture", ["jane_lich.xml", "titan_2h.xml", "minion_skeletons.xml"])
def test_no_ehp_is_none_on_every_build_and_ranks_nothing(pob_client, fixture):
    assert pob_client.load(over_time(fixture))["TotalEHP"] == 0
    d = evaluate(pob_client, "Ring 1", ring("+40 to maximum Life"))
    assert d.dps_pct is not None and d.ehp_pct is None
    worn = _worn(fixture)["Ring 1"]
    assert finish(rank_stats(pob_client, "Ring 1", worn, 50, "levelling"))[0] is None


def test_infinite_dps_is_no_number(pob_client):
    xml = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
    pob_client.load(xml)
    drain = next(r for r in pob_client.skills()["skills"] if r["name"] == "Essence Drain")
    marked = write_build(xml, main_socket_group=drain["saved"], main_active_skill=drain["index"])
    pob_client.load(marked)
    before = pob_client.stats(recalc=True)
    with pytest.raises(EngineError) as e:
        evaluate(pob_client, "Ring 1", ring(f"{HUGE}% more Projectile Damage"))
    assert e.value.code == NO_NUMBERS  # not "stops the skill", which would read Worse
    assert pob_client.stats(recalc=True) == before


def test_an_infinite_extra_skill_is_unknown_not_stopped(pob_client):
    pob_client.load((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8"))
    drain = next(r for r in pob_client.skills()["skills"] if r["name"] == "Essence Drain")
    text = ring(f"{HUGE}% more Projectile Damage")
    d = evaluate(pob_client, "Ring 1", text, extras=[(drain["group"], drain["index"])])
    assert (d.extras, d.stops, d.extra_stops) == ((None,), (), ())


def test_a_line_pob_reads_but_does_not_count_is_unread(pob_client):
    pob_client.load((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8"))
    line = "Reflects 126 Physical Damage to Melee Attackers"
    harmless = ("Historic", "25% increased Explicit Resistance Modifier magnitudes")
    d = evaluate(pob_client, "Ring 1", ring(line, "+10 to maximum Life", *harmless))
    assert d.new_unread == (line,)


def test_the_low_life_line_is_asked_beside_a_line_with_many_conditions(pob_client):
    pob_client.load((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8"))
    worn = _worn("jane_lich.xml")["Ring 1"].splitlines()[-4:]
    text = ring(
        *worn,
        "10% increased Damage against Enemies affected by Ailments",
        "60% increased Damage while on Low Life",
    )
    _first, final, calls = run(pob_client, text, "Ring 1")
    assert "LowLife" in [f.subject for f in final.findings if f.code == "condition_better"]
    assert calls == 4


def test_the_compared_weapon_set_arrives(pob_client):
    pob_client.load((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8"))
    counting = Counting(pob_client)
    assert evaluate(counting, "Ring 1", ring("+1 to Strength")).weapon_set == 1
    assert counting.calls == 1
