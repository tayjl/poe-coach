"""item_class / is_two_handed / ghost_off_hand (S4)."""

import re
from pathlib import Path

import pytest

from poecoach.core.models import SlotView
from poecoach.core.services import TWO_HANDED_CLASSES, ghost_off_hand, is_two_handed, item_class
from poecoach.engine.manager import EngineManager
from poecoach.ingest.itemtext import ParsedItem, parse_item
from poecoach.ingest.pobitem import normalise_pob_item

ITEMS = Path(__file__).parent.parent / "fixtures" / "items"


def _read(rel: str) -> str:
    return (ITEMS / rel).read_text(encoding="utf-8")


def _parsed_base(text: str) -> str | None:
    item = parse_item(text)
    assert isinstance(item, ParsedItem)
    return item.base


def _captured(rel: str) -> SlotView:
    text = _read(rel)
    return SlotView("Weapon 1", "w", 1, base=_parsed_base(text), item_text=text, source="captured")


def _base(slot: str, base: str, set_no: int = 1) -> SlotView:
    return SlotView(slot, slot, set_no, name=base, base=base, source="pob")


def test_class_from_item_text_line():
    assert item_class(_captured("05_wand_rare_unidentified.txt")) == "Wands"
    assert item_class(_captured("class/staff_captured.txt")) == "Staves"


def test_class_from_pob_base_without_item_class_line():
    text = normalise_pob_item(_read("class/quarterstaff_pob.txt"))
    assert "Item Class" not in text
    view = SlotView("Weapon 1", "w", 1, base=_parsed_base(text), item_text=text, source="pob")
    assert view.base == "Long Quarterstaff"
    assert item_class(view) == "Quarterstaves"
    assert is_two_handed(view)


def test_unknown_or_missing_base_is_none():
    text = _read("class/unknown_base.txt")
    assert item_class(SlotView("Belt", "b", base="Mystery Trinket", item_text=text)) is None
    assert item_class(SlotView("Belt", "b")) is None
    assert not is_two_handed(SlotView("Belt", "b"))


def test_crossbow_is_not_bow_and_quarterstaff_is_not_staff():
    assert item_class(_base("Weapon 1", "Forked Crossbow")) == "Crossbows"
    assert item_class(_base("Weapon 1", "Short Bow")) == "Bows"
    assert item_class(_base("Weapon 1", "Ashen Staff")) == "Staves"
    assert item_class(_base("Weapon 1", "Long Quarterstaff")) == "Quarterstaves"


def test_keyword_table_one_handers():
    for base, cls in [
        ("Driftwood Wand", "Wands"),
        ("Oak Buckler", "Bucklers"),
        ("Stone Hammer", "One Hand Maces"),
        ("Lacquered Focus", "Foci"),
        ("Hunting Spear", "Spears"),
    ]:
        assert item_class(_base("Weapon 2", base)) == cls
        assert not is_two_handed(_base("Weapon 2", base))


def test_ghost_off_hand_two_hander_with_empty_off_hand():
    views = [_base("Weapon 1", "Long Quarterstaff"), SlotView("Weapon 2", "o", 1)]
    assert ghost_off_hand(views, 1)
    assert ghost_off_hand(views[:1], 1)  # off-hand row absent


def test_no_ghost_for_bow_one_hander_or_filled_off_hand():
    assert not ghost_off_hand([_base("Weapon 1", "Short Bow"), SlotView("Weapon 2", "o", 1)], 1)
    assert not ghost_off_hand(
        [_base("Weapon 1", "Driftwood Wand"), SlotView("Weapon 2", "o", 1)], 1
    )
    assert not ghost_off_hand(
        [_base("Weapon 1", "Forked Crossbow"), _base("Weapon 2", "Oak Buckler")], 1
    )
    assert not ghost_off_hand([], 1)


def test_ghost_off_hand_uses_each_sets_own_slots():
    views = [
        _base("Weapon 1", "Driftwood Wand"),
        SlotView("Weapon 2", "o", 1),
        _base("Weapon 1 Swap", "Ashen Staff", 2),
        SlotView("Weapon 2 Swap", "o", 2),
        _base("Weapon 1 Set 3", "Forked Crossbow", 3),
        _base("Weapon 2 Set 3", "Oak Buckler", 3),
    ]
    assert not ghost_off_hand(views, 1)
    assert ghost_off_hand(views, 2)
    assert not ghost_off_hand(views, 3)


def _pob_view(rel: str) -> SlotView:
    text = normalise_pob_item(_read(rel))
    assert "Item Class" not in text
    return SlotView("Weapon 1", "w", 1, base=_parsed_base(text), item_text=text, source="pob")


def test_pob_two_hand_mace_and_sword_are_two_handed():
    mace = _pob_view("class/greathammer_pob.txt")
    assert (mace.base, item_class(mace)) == ("Massive Greathammer", "Two Hand Maces")
    sword = _pob_view("class/greatsword_pob.txt")
    assert (sword.base, item_class(sword)) == ("Greatsword", "Two Hand Swords")
    for view in (mace, sword):
        assert is_two_handed(view)
        assert ghost_off_hand([view, SlotView("Weapon 2", "o", 1)], 1)


def test_two_hand_base_words_do_not_catch_one_handers():
    # Bases from PoB2 v0.26.0 Data/Bases; "Giant Maul" is two-hand, "Hammer"/"Mace" one-hand.
    for base, cls in [
        ("Giant Maul", "Two Hand Maces"),
        ("Felled Greatclub", "Two Hand Maces"),
        ("Arched Greataxe", "Two Hand Axes"),
        ("Light Halberd", "Two Hand Axes"),
        ("Arming Longsword", "Two Hand Swords"),
        ("Claymore", "Two Hand Swords"),
    ]:
        assert item_class(_base("Weapon 1", base)) == cls
        assert is_two_handed(_base("Weapon 1", base))
    assert item_class(_base("Weapon 1", "Construct Hammer")) == "One Hand Maces"
    assert item_class(_base("Weapon 1", "Brigand Mace")) == "One Hand Maces"
    # "Sword", "Blade" and "Axe" bases exist in both hand counts or one only: no guess.
    for base in ("Gothic Sword", "Dark Blade", "Battle Axe"):
        assert item_class(_base("Weapon 1", base)) is None


def test_two_hand_swords_with_generic_last_word_and_rune_prefixes():
    for base in (
        "Bastard Sword",
        "Saw Blade",
        "Runeforged Bastard Sword",
        "Runemastered Arced Blade",
    ):
        assert item_class(_base("Weapon 1", base)) == "Two Hand Swords"
        assert is_two_handed(_base("Weapon 1", base))
    assert item_class(_base("Weapon 1", "Runemastered Vampiric Longsword")) == "Two Hand Swords"
    # A one-hand base with a similar name is still left alone.
    assert item_class(_base("Weapon 1", "Runeforged Gothic Sword")) is None


@pytest.mark.pob
def test_every_pob_weapon_base_is_classified_by_hand_count():
    """Drift guard: re-run when the PoB pin moves. Two-hand bases must get their class;
    one-hand bases must never read as two-handed (None is fine for generic sword/blade/axe)."""
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    bases = manager.version_dir(status.active_version) / "Data" / "Bases"
    expected = {
        "Two Hand Sword": "Two Hand Swords",
        "Two Hand Axe": "Two Hand Axes",
        "Two Hand Mace": "Two Hand Maces",
    }
    seen = 0
    wrong = []
    for name in ("sword", "axe", "mace"):
        text = (bases / f"{name}.lua").read_text(encoding="utf-8")
        for base, kind in re.findall(r'name = "([^"]+)",\s*type = "([^"]+)"', text):
            seen += 1
            got = item_class(_base("Weapon 1", base))
            ok = got == expected[kind] if kind in expected else got not in TWO_HANDED_CLASSES
            if not ok:
                wrong.append((base, kind, got))
    assert seen > 100
    assert not wrong, wrong
