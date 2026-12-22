from pathlib import Path

import pytest

from poecoach.ingest.pobitem import item_signature, normalise_pob_item
from poecoach.ingest.pobxml import read_pob_xml
from poecoach.verdict.worn import match_worn

JANE = (Path(__file__).parent.parent / "fixtures" / "pob" / "jane_lich.xml").read_text("utf-8")

# jane_lich's Ring 1 as the game's Ctrl+C writes it (layout of fixtures/items/02_ring_rare_copy.txt)
GAME_RING = """Item Class: Rings
Rarity: Rare
Cataclysm Circle
Prismatic Ring
--------
Requires: Level 36
--------
Item Level: 78
--------
+9% to all Elemental Resistances (implicit)
--------
+82 to maximum Mana
+16 to Intelligence
+15% to Cold Resistance
"""


def test_pob_text_is_rewritten_without_pob_only_lines():
    raw = read_pob_xml(JANE).slots["Ring 1"]
    out = normalise_pob_item(raw)
    for gone in ("Unique ID", "LevelReq", "Implicits:", "Item Class"):
        assert gone not in out
    assert "+9% to all Elemental Resistances (implicit)" in out


def test_tags_are_stripped_and_enchant_rune_marked():
    raw = (
        "Rarity: RARE\nA\nB\nImplicits: 2\n{enchant}{rune}+5 Life\n{tags:x}+1 Mana\n{crafted}+2 Str"
    )
    out = normalise_pob_item(raw)
    assert "+5 Life (enchant)" not in out and "+5 Life (rune)" in out
    assert "+1 Mana (implicit)" in out and out.endswith("+2 Str")


def test_signature_equal_for_pob_and_game_text_and_sensitive_to_values():
    raw = read_pob_xml(JANE).slots["Ring 1"]
    assert item_signature(raw) == item_signature(GAME_RING) is not None
    assert item_signature(raw) != item_signature(GAME_RING.replace("+82 to", "+81 to"))


def test_unchanged_worn_item_is_exact_and_one_changed_mod_is_changed():
    worn = read_pob_xml(JANE).slots
    m = match_worn(GAME_RING, worn)
    assert (m.kind, m.slot) == ("exact", "Ring 1")
    m = match_worn(GAME_RING.replace("+16 to Intelligence", "+17 to Intelligence"), worn)
    assert (m.kind, m.slot) == ("changed", "Ring 1")


@pytest.mark.parametrize("count", ["\u00b2", "9" * 5000])
def test_an_unreadable_implicit_count_does_not_raise(count):
    normalise_pob_item(f"Rarity: NORMAL\nIron Ring\nImplicits: {count}\n+1 to maximum Life")
