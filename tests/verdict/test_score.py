"""verdict.score: how many of the guide's mods an item has, for the card's guide line."""

from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.guide.stages import group_families, pick_stage
from poecoach.ingest.buildfile import PriorityLine, Slot, scan_folder
from poecoach.ingest.itemtext import ParsedItem, parse_item
from poecoach.verdict.score import guide_match

FIX = Path(__file__).parents[1] / "fixtures"
GUIDE_KEY = "https://example.invalid/builds/fake-guide"


@pytest.fixture(scope="module")
def stage():
    """ACT 1: Weapon1 = cast speed, chaos damage, +1 spell skills; Ring1 = max life, life regen."""
    builds, _ = scan_folder(FIX / "build")
    family = next(f for f in group_families(builds) if f.key == GUIDE_KEY)
    found = pick_stage(family, act=1, level=10)
    assert found is not None and found.label == "ACT 1"
    return found


def _item(name: str) -> ParsedItem:
    item = parse_item(next((FIX / "items").glob(f"{name}_*.txt")).read_text(encoding="utf-8"))
    assert isinstance(item, ParsedItem)
    return item


@pytest.mark.parametrize(
    ("name", "match"),
    [
        ("08", (1, 3)),  # rare staff with cast speed
        ("02", (0, 2)),  # ring without life
        ("06", (0, 3)),  # wand with none of them
        ("13", None),  # the guide names no mods for the helmet
        ("11", None),  # nor a body armour
        ("05", None),  # unidentified: mods hidden
        ("20", None),  # a unique is the guide's pick by name, not by its mods
    ],
)
def test_guide_match(stage, name, match):
    assert guide_match(_item(name), stage) == match


def test_the_ring_slot_it_fits_best_counts(stage):
    ring2 = Slot("Ring2", priorities=(PriorityLine(1, "8% increased Mana Regeneration Rate"),))
    both = replace(stage, build=replace(stage.build, slots=(*stage.build.slots, ring2)))
    assert guide_match(_item("02"), both) == (1, 1)
