from pathlib import Path

import pytest

from poecoach.calc.slots import BUILD_TO_POB, POB_GEAR_SLOTS, build_slot, pob_slot
from poecoach.ingest.pobcode import PobCodeError
from poecoach.ingest.pobxml import apply_overrides, read_pob_xml, set_resistance_penalty

FIX = Path(__file__).parent.parent / "fixtures" / "pob"
JANE = (FIX / "jane_lich.xml").read_text(encoding="utf-8")
TITAN = (FIX / "titan_2h.xml").read_text(encoding="utf-8")

NEW_RING = "Rarity: RARE\nDoom Coil\nSapphire Ring\n--------\n+40 to maximum Life"


def test_read_jane():
    b = read_pob_xml(JANE)
    assert (b.class_name, b.ascendancy, b.level, b.tree_version) == ("Witch", "Lich", 50, "1_0")
    assert b.slots["Ring 1"].startswith("Rarity: RARE\nCataclysm Circle\nPrismatic Ring")
    assert "Ring 3" not in b.slots and "Arm 1" not in b.slots  # itemId 0 = empty
    assert {"Helmet", "Body Armour", "Weapon 1", "Charm 1", "Flask 1"} <= set(b.slots)
    names = [g.name for g in b.gems]
    assert "Soul Extraction" in names and "Mana Drain" in names
    assert all(g.gem_id.startswith("Metadata/Items/Gem") for g in b.gems)


def test_read_titan_uses_active_item_set():
    b = read_pob_xml(TITAN)
    assert (b.class_name, b.ascendancy, b.level) == ("Warrior", "Titan", 96)
    assert "Weapon 1" in b.slots and "Weapon 2" in b.slots


def test_legacy_tree_version():
    assert read_pob_xml((FIX / "titan_2h_tree05.xml").read_text(encoding="utf-8")).tree_version == (
        "0_5"
    )


def test_read_rejects_poe1_and_garbage():
    with pytest.raises(PobCodeError):
        read_pob_xml("<PathOfBuilding/>")
    with pytest.raises(PobCodeError):
        read_pob_xml("<nope")


def test_apply_overrides_replaces_slot_item_only():
    before = read_pob_xml(JANE)
    out = apply_overrides(JANE, {"Ring 2": NEW_RING, "Ring 3": NEW_RING})
    after = read_pob_xml(out)
    assert after.slots["Ring 2"] == NEW_RING
    assert after.slots["Ring 3"] == NEW_RING  # was empty
    assert after.slots["Ring 1"] == before.slots["Ring 1"]
    assert {k: v for k, v in after.slots.items() if k not in ("Ring 2", "Ring 3")} == {
        k: v for k, v in before.slots.items() if k != "Ring 2"
    }
    assert after.gems == before.gems and after.level == before.level
    assert apply_overrides(JANE, {}) is not None
    assert read_pob_xml(apply_overrides(JANE, {})) == before


def test_apply_overrides_leaves_other_item_sets_alone():
    two = JANE.replace(
        '<ItemSet id="1" title="Default" weaponSet="1">',
        '<ItemSet id="2" title="Other" weaponSet="1"><Slot itemId="1" itemPbURL="" name="Ring 1"/>'
        '</ItemSet><ItemSet id="1" title="Default" weaponSet="1">',
    )
    out = apply_overrides(two, {"Ring 1": NEW_RING})
    assert read_pob_xml(out).slots["Ring 1"] == NEW_RING
    assert 'itemId="1"' in out.split('title="Other"')[1].split("</ItemSet>")[0]


def test_apply_overrides_unknown_slot():
    with pytest.raises(ValueError, match="Ring 9"):
        apply_overrides(JANE, {"Ring 9": NEW_RING})


def test_set_resistance_penalty_adds_then_updates():
    out = set_resistance_penalty(JANE, -20)
    assert 'name="resistancePenalty" number="-20"' in out or (
        'number="-20"' in out and 'name="resistancePenalty"' in out
    )
    again = set_resistance_penalty(out, -60)
    assert again.count('name="resistancePenalty"') == 1
    assert 'number="-60"' in again and 'number="-20"' not in again
    assert read_pob_xml(again) == read_pob_xml(JANE)


def test_set_resistance_penalty_overwrites_string_value():
    xml = (
        '<PathOfBuilding2><Config activeConfigSet="1"><ConfigSet id="1">'
        '<Input string="x" name="resistancePenalty"/></ConfigSet></Config></PathOfBuilding2>'
    )
    out = set_resistance_penalty(xml, 0)
    assert "string=" not in out and 'number="0"' in out


def test_slot_map_covers_every_pob_gear_slot_in_the_fixtures():
    used = set(read_pob_xml(JANE).slots) | set(read_pob_xml(TITAN).slots)
    assert used <= set(POB_GEAR_SLOTS)
    for build_id, pob in BUILD_TO_POB.items():
        assert build_slot(pob) == build_id and pob_slot(build_id) == pob
    assert pob_slot("Nope") is None and build_slot("Nope") is None
    # ids seen in real Build Planner files
    real = "Weapon1 Weapon2 Offhand1 Offhand2 Helm1 BodyArmour1 Gloves1 Boots1 Amulet1 Ring1"
    real += " Ring2 Belt1 Charm1 Flask1"
    assert all(pob_slot(i) for i in real.split())


def test_read_and_overrides_refuse_entity_bomb():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><PathOfBuilding2>&a;</PathOfBuilding2>'
    with pytest.raises(PobCodeError, match="isn't a Path of Building 2 build"):
        read_pob_xml(bomb)
    with pytest.raises(PobCodeError, match="isn't a Path of Building 2 build"):
        apply_overrides(bomb, {})


def test_weapon_set_3_maps_and_overrides_accept_it():
    assert pob_slot("Weapon3") == "Weapon 1 Set 3" and pob_slot("Offhand3") == "Weapon 2 Set 3"
    assert build_slot("Weapon 2 Set 3") == "Offhand3"
    assert {"Weapon 1 Set 3", "Weapon 2 Set 3"} <= set(POB_GEAR_SLOTS)
    out = apply_overrides(JANE, {"Weapon 1 Set 3": "Rarity: NORMAL\nDriftwood Wand"})
    assert 'name="Weapon 1 Set 3"' in out
