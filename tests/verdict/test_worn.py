from pathlib import Path

from poecoach.ingest.itemtext import ParsedItem, parse_item
from poecoach.ingest.pobxml import apply_overrides, read_pob_xml
from poecoach.verdict.worn import match_worn, worn_conflict, worn_ref

FIX = Path(__file__).parent.parent / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
RARE_RING = (FIX / "items" / "01_ring_rare_advanced.txt").read_text(encoding="utf-8")
UNIQUE_RING = (FIX / "items" / "20_ring_unique_advanced.txt").read_text(encoding="utf-8")
OTHER_RING = (FIX / "items" / "02_ring_rare_copy.txt").read_text(encoding="utf-8")
BOTH = ("Ring 1", "Ring 2")


def test_worn_ref_reads_a_captured_game_copy():
    # "I'm wearing this" stores the clipboard text, which starts with "Item Class:".
    ref = worn_ref("Ring 1", UNIQUE_RING)
    assert (ref.name, ref.rarity) == ("Death Rush", "unique")


def _worn(**slots: str) -> dict[str, str]:
    over = {k.replace("_", " ").title(): v for k, v in slots.items()}
    return read_pob_xml(apply_overrides(JANE, over)).slots


def test_exact_in_either_ring_slot():
    worn = _worn(ring_1=UNIQUE_RING, ring_2=RARE_RING)
    m = match_worn(RARE_RING, worn)
    assert (m.kind, m.slot, m.candidate_slots) == ("exact", "Ring 2", BOTH)
    m = match_worn(UNIQUE_RING, worn)
    assert (m.kind, m.slot) == ("exact", "Ring 1")


def test_exact_ignores_line_endings_and_edge_whitespace():
    worn = _worn(ring_1=RARE_RING)
    crlf = "\n" + RARE_RING.replace("\n", "\r\n") + "\r\n\r\n"
    assert match_worn(crlf, worn).kind == "exact"


def test_changed_rare_same_name_and_base_in_second_ring():
    worn = _worn(ring_1=UNIQUE_RING, ring_2=RARE_RING)
    edited = RARE_RING.replace("+12(9-12) to Strength", "+10(9-12) to Strength")
    m = match_worn(edited, worn)
    assert (m.kind, m.slot, m.candidate_slots) == ("changed", "Ring 2", BOTH)


def test_changed_unique_matches_by_name():
    worn = _worn(ring_1=UNIQUE_RING)
    edited = UNIQUE_RING.replace("+55(40-60) to maximum Life", "+41(40-60) to maximum Life")
    m = match_worn(edited, worn)
    assert (m.kind, m.slot) == ("changed", "Ring 1")


def test_same_name_but_other_base_or_rarity_is_new():
    worn = _worn(ring_1=RARE_RING)
    assert match_worn(RARE_RING.replace("Prismatic Ring", "Ruby Ring"), worn).kind == "new"
    assert match_worn(RARE_RING.replace("Rarity: Rare", "Rarity: Unique"), worn).kind == "new"


def test_new_item_lists_both_rings_and_no_slot():
    worn = _worn(ring_1=RARE_RING, ring_2=UNIQUE_RING)
    m = match_worn(OTHER_RING, worn)
    assert (m.kind, m.slot, m.candidate_slots) == ("new", None, BOTH)


def test_a_ring_never_matches_an_amulet_slot():
    amulet = read_pob_xml(JANE).slots["Amulet"]
    assert match_worn(RARE_RING, {"Amulet": amulet}).kind == "new"


def test_parsed_item_input_can_be_changed_but_never_exact():
    worn = _worn(ring_1=RARE_RING)
    parsed = parse_item(RARE_RING)
    assert isinstance(parsed, ParsedItem)
    assert match_worn(parsed, worn).kind == "changed"


def test_no_worn_items_and_non_items():
    assert match_worn(RARE_RING, {}).kind == "new"
    m = match_worn("hello", {"Ring 1": RARE_RING})
    assert (m.kind, m.slot, m.candidate_slots) == ("new", None, ())


def test_magic_items_are_never_changed_matches():
    magic = (FIX / "items" / "28_ring_magic_unidentified_tier.txt").read_text(encoding="utf-8")
    assert match_worn(magic, {"Ring 1": magic.replace("Unidentified", "Edited")}).kind == "new"


def test_a_rerolled_rare_with_the_same_name_is_a_worn_conflict():
    worn = _worn(ring_1=UNIQUE_RING, ring_2=RARE_RING)
    edited = RARE_RING.replace("+12(9-12) to Strength", "+10(9-12) to Strength")
    c = worn_conflict(edited, worn)
    assert c is not None and c.slot == "Ring 2"
    parsed = parse_item(RARE_RING)
    assert isinstance(parsed, ParsedItem) and c.worn_name == parsed.name
    assert c.text == "This looks like a changed version of your worn Ring 2. Replace?"
    assert worn_conflict(RARE_RING.replace("Prismatic Ring", "Ruby Ring"), worn) is None


def test_no_worn_conflict_for_an_exact_copy_a_new_item_or_non_item():
    worn = _worn(ring_1=RARE_RING)
    assert worn_conflict(RARE_RING, worn) is None
    assert worn_conflict(OTHER_RING, worn) is None
    assert worn_conflict("hello", worn) is None
    assert worn_conflict(RARE_RING, {}) is None
