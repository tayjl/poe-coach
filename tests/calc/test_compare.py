"""calc.compare: pure-Python helpers plus engine-backed checks (`-m pob`)."""

from pathlib import Path
from xml.etree import ElementTree

import pytest
from pobhelpers import FIXTURES

from poecoach.calc.compare import SlotDelta, best, candidate_slots, compare
from poecoach.calc.engine import EngineError
from poecoach.ingest.pobxml import penalty_for_act, set_resistance_penalty

ITEMS = Path(__file__).parent.parent / "fixtures" / "items"
ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")


def _delta(slot, dps, ehp):
    zero = dict.fromkeys(ELEMENTS, 0)
    return SlotDelta(slot, dps, ehp, 0, 0, zero, zero)


def _best_slot(deltas):
    picked = best(deltas)
    assert picked is not None
    return picked.slot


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


def test_best_takes_the_larger_of_dps_or_ehp_gain():
    assert _best_slot([_delta("Ring 1", 5, 1), _delta("Ring 2", 2, 9)]) == "Ring 2"
    assert _best_slot([_delta("Ring 1", 6, -3), _delta("Ring 2", -1, 4)]) == "Ring 1"
    assert _best_slot([_delta("Ring 1", 3, 3), _delta("Ring 2", 3, 3)]) == "Ring 1"  # tie: first
    assert best([]) is None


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
def test_ring_is_checked_in_both_slots_and_best_is_returned(pob_client, load_fixture):
    load_fixture("jane_lich.xml")
    deltas = compare(pob_client, _ring(), candidate_slots("Rings"))
    assert [d.slot for d in deltas] == ["Ring 1", "Ring 2"]
    for d in deltas:
        assert set(d.resists) == set(ELEMENTS)
        # gap is the distance to PoB's cap, which is 75 for elements on this build
        assert d.resist_gap["Fire"] == 75 - d.resists["Fire"]
    pick = best(deltas)
    assert pick is not None and pick in deltas
    assert max(pick.dps_pct, pick.ehp_pct) == max(max(d.dps_pct, d.ehp_pct) for d in deltas)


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
