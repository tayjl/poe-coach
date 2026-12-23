"""compare's facts, weapon classes and slot ranking; no engine."""

import pytest

from poecoach.calc.compare import SlotDelta, best, candidate_slots
from poecoach.ingest.itemtext import _data

# every weapon and off-hand type in PoB's data.weaponTypeInfo / Data/Bases, under the game's
# "Item Class:" name (PoB's "Staff" type covers Staves and Quarterstaves)
ONE_HAND = (
    "Wands", "Sceptres", "Daggers", "Claws", "Flails", "Spears",
    "One Hand Swords", "One Hand Axes", "One Hand Maces",
)  # fmt: skip
TWO_HAND = (
    "Staves", "Quarterstaves", "Bows", "Crossbows", "Talismans", "Traps", "Fishing Rods",
    "Two Hand Swords", "Two Hand Axes", "Two Hand Maces",
)  # fmt: skip
OFF_HAND = ("Shields", "Bucklers", "Foci", "Quivers")


@pytest.mark.parametrize("weapon_set", (1, 2, 3))
def test_every_weapon_and_off_hand_class_has_the_slots_of_the_weapon_set(weapon_set):
    suffix = {1: "", 2: " Swap", 3: " Set 3"}[weapon_set]
    first, second = f"Weapon 1{suffix}", f"Weapon 2{suffix}"
    for names, want in (
        (ONE_HAND, (first, second)),
        (TWO_HAND, (first,)),
        (OFF_HAND, (second,)),
    ):
        for name in names:
            assert candidate_slots(name, weapon_set) == want, name


def test_every_weapon_class_the_parser_knows_is_listed():
    known = {v["class"] for v in _data()["types"].values() if v["slot"] in ("weapon", "offhand")}
    assert known <= set(ONE_HAND + TWO_HAND + OFF_HAND), known


def delta(slot, dps, ehp, **kw):
    zero = {"Fire": 0, "Cold": 0, "Lightning": 0, "Chaos": 0}
    return SlotDelta(slot, dps, ehp, 0, 0, zero, zero, **kw)


def test_a_slot_where_a_skill_stops_is_picked_last():
    stops = delta("Ring 1", 40.0, 10.0, stops=("Contagion",))
    plain = delta("Ring 2", -5.0, -5.0)
    assert best([stops, plain]) is plain
    assert best([stops]) is stops
