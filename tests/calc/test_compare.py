"""calc.compare: pure-Python helpers plus engine-backed checks (`-m pob`)."""

import math
from pathlib import Path
from xml.etree import ElementTree

import pytest
from pobhelpers import FIXTURES

from poecoach.calc.compare import SlotDelta, best, candidate_slots, compare, weigh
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


@pytest.mark.parametrize(
    ("dps", "ehp", "expected"),
    [
        (4, -30, "worse"),
        (-25.9, 4.1, "worse"),
        (4.9, -16.4, "worse"),
        (13.2, -8.5, "trade_off"),
        (-31.2, 29.1, "trade_off"),
        (5, -2.1, "better"),
        (0, 9.4, "better"),
        (20, -5, "better"),
        (0, 0, "same"),
        (2.9, -2.9, "same"),  # inside the dead band
        (3, 0, "better"),  # on its edge
        (0, -3, "worse"),
        (-100, 50, "worse"),  # nothing left of one side: no math error
        (-100, -100, "worse"),
    ],
)
def test_weigh(dps, ehp, expected):
    assert weigh(dps, ehp)[0] == expected


def test_weigh_is_symmetric():
    # Swapping back is the inverse change, so it must give the mirrored answer and net.
    mirror = {"better": "worse", "worse": "better", "same": "same", "trade_off": "trade_off"}
    for dps, ehp in [(13.2, -8.5), (4.9, -16.4), (20, 0), (50, 50)]:
        back = [(100 / (100 + x) - 1) * 100 for x in (dps, ehp)]
        answer, net = weigh(dps, ehp)
        answer_back, net_back = weigh(*back)
        assert answer_back == mirror[answer] and net_back == pytest.approx(-net)


def test_best_orders_by_answer_then_net():
    # A gain on one side no longer hides a loss on the other.
    assert _best_slot([_delta("Ring 1", 6, -3), _delta("Ring 2", -1, 4)]) == "Ring 2"
    assert _best_slot([_delta("Ring 1", 22.1, -8.1), _delta("Ring 2", 22.1, 0)]) == "Ring 2"
    # Both Better: the larger net wins. Then Better > trade-off > same > worse.
    assert _best_slot([_delta("Ring 1", 30, 0), _delta("Ring 2", 60, -10)]) == "Ring 2"
    assert _best_slot([_delta("Ring 1", 40, -15), _delta("Ring 2", 4, 0)]) == "Ring 2"
    assert _best_slot([_delta("Ring 1", 0, 0), _delta("Ring 2", 13, -9)]) == "Ring 2"
    assert _best_slot([_delta("Ring 1", 4, -30), _delta("Ring 2", 0, 0)]) == "Ring 2"
    assert _best_slot([_delta("Ring 1", 5, 1), _delta("Ring 2", 2, 9)]) == "Ring 2"
    # weapon slots: the one that loses less when both are worse
    assert _best_slot([_delta("Weapon 1", -30, 0), _delta("Weapon 2", -10, 0)]) == "Weapon 2"
    assert _best_slot([_delta("Ring 1", 3, 3), _delta("Ring 2", 3, 3)]) == "Ring 1"  # tie: first
    assert best([]) is None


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


def test_a_slot_that_loses_the_skill_is_picked_last_and_only_returned_when_all_do():
    assert _best_slot([_delta("Weapon 1", None, 50), _delta("Weapon 2", -90, 0)]) == "Weapon 2"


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
