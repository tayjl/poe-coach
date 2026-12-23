"""calc.compare: pure-Python helpers plus engine-backed checks (`-m pob`)."""

import math
from pathlib import Path
from xml.etree import ElementTree

import pytest
from pobhelpers import FIXTURES

from poecoach.calc.compare import candidate_slots, compare
from poecoach.calc.engine import EngineError
from poecoach.ingest.pobxml import penalty_for_act, set_resistance_penalty

ITEMS = Path(__file__).parent.parent / "fixtures" / "items"
ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")


# -- pure ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("act", "endgame", "expected"),
    [(1, False, 0), (2, False, -10), (3, False, -20), (6, False, -50), (7, False, -50)]
    + [(None, False, -60), (1, True, -60), (None, True, -60)],
)
def test_penalty_for_act(act, endgame, expected):
    assert penalty_for_act(act, endgame) == expected


def test_penalty_for_act_rejects_act_zero():
    with pytest.raises(ValueError):
        penalty_for_act(0)


def test_candidate_slots():
    assert candidate_slots("Rings") == ("Ring 1", "Ring 2")
    assert candidate_slots("Wands") == ("Weapon 1", "Weapon 2")
    assert candidate_slots("Wands", 2) == ("Weapon 1 Swap", "Weapon 2 Swap")
    assert candidate_slots("Two Hand Maces") == ("Weapon 1",)
    assert candidate_slots("Shields", 2) == ("Weapon 2 Swap",)
    assert candidate_slots("Helmets") == ()
    assert candidate_slots(None) == ()


def test_facts_pob_did_not_give_stay_unknown():
    class Client:
        def __init__(self, before, after):
            self.res = {"before": before, "after": after}

        def eval_item(self, slot, text):
            zero = dict.fromkeys(
                ("TotalEHP", "Life", "EnergyShield", "dps")
                + tuple(f"{p}{e}Resist" for p in ("", "Missing") for e in ELEMENTS),
                0,
            )
            after = zero | self.res["after"]
            return {"before": zero | self.res["before"], "after": after, "delta": zero}

    (d,) = compare(Client({}, {}), "item", ["Ring 1"])
    assert d.attributes is d.spirit is d.measured is d.movement_pct is d.mana_cost is None
    assert d.minion_limit is d.required_level is d.new_unread is d.new_conditions is None
    assert d.grants is d.worn_unread is d.worn_conditions is d.worn_grants is None

    before = {"ReqStr": 0, "Str": 19, "SpiritUnreserved": 10, "ActiveMinionLimit": 0}
    after = {"ReqStr": 121, "Str": 50, "SpiritUnreserved": -5, "ActiveMinionLimit": 0}
    after |= {"unlimited": ["FireMaximumHitTaken"]}
    (d,) = compare(Client(before, after), "item", ["Ring 1"])
    assert d.attributes == {"str": (0, 71)}  # Dex and Int not sent: unknown, not 0 short
    assert d.spirit == (0, 5)
    assert d.measured["max_hit_fire"] == (None, math.inf)
    assert d.measured["mana"] == (None, None)
    assert d.minion_limit is None


# -- engine ----------------------------------------------------------------------------------


def _ring() -> str:
    return (ITEMS / "01_ring_rare_advanced.txt").read_text(encoding="utf-8")


@pytest.mark.pob
def test_jane_lich_resists_match_the_gui_saved_values(load_fixture, capsys):
    stats = load_fixture("jane_lich.xml")
    saved = {
        el.get("stat"): float(el.get("value", 0))
        for el in ElementTree.parse(FIXTURES / "jane_lich.xml").getroot().iter("PlayerStat")
    }
    with capsys.disabled():
        print("\njane_lich resists:", {e: stats[f"{e}Resist"] for e in ELEMENTS})
    for e in ELEMENTS:
        for suffix in ("Resist", "ResistOverCap"):
            assert stats[f"{e}{suffix}"] == pytest.approx(saved[f"{e}{suffix}"], abs=1), e


@pytest.mark.pob
def test_ring_is_checked_in_both_slots(pob_client, load_fixture):
    load_fixture("jane_lich.xml")
    deltas = compare(pob_client, _ring(), candidate_slots("Rings"))
    assert [d.slot for d in deltas] == ["Ring 1", "Ring 2"]
    for d in deltas:
        assert set(d.resists) == set(ELEMENTS)
        # gap is the distance to PoB's cap, which is 75 for elements on this build
        assert d.resist_gap["Fire"] == 75 - d.resists["Fire"]


@pytest.mark.pob
def test_compare_reports_the_resists_after_the_swap(pob_client, load_fixture):
    load_fixture("jane_lich.xml")
    raw = pob_client.eval_item("Ring 2", _ring())
    d = compare(pob_client, _ring(), ["Ring 2"])[0]
    assert d.resists == {e: raw["after"][f"{e}Resist"] for e in ELEMENTS}
    assert d.life == raw["delta"]["Life"]


@pytest.mark.pob
def test_act_penalty_moves_resists_by_the_difference(pob_client):
    xml = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
    act1 = pob_client.load(set_resistance_penalty(xml, penalty_for_act(1)))
    act3 = pob_client.load(set_resistance_penalty(xml, penalty_for_act(3)))
    for e in ("Fire", "Cold", "Lightning"):
        assert act3[f"{e}Resist"] == act1[f"{e}Resist"] - 20, e
    assert act3["ChaosResist"] == act1["ChaosResist"]  # the penalty is elemental only


@pytest.mark.pob
def test_unknown_base_raises(pob_client, load_fixture):
    load_fixture("jane_lich.xml")
    bogus = "Rarity: RARE\nNope Coil\nNot A Real Base Ring\nItem Level: 80\n+10 to maximum Life"
    with pytest.raises(EngineError, match="unknown item base"):
        compare(pob_client, bogus, ["Ring 1", "Ring 2"])
