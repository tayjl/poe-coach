"""How many of the guide's mods for a slot an item has. Not a verdict: the card's guide line."""

from __future__ import annotations

from poecoach.calc.heuristic import stage_slots_for
from poecoach.guide.lines import check_priorities
from poecoach.guide.stages import Stage
from poecoach.ingest.itemtext import ParsedItem


def guide_match(item: ParsedItem, stage: Stage) -> tuple[int, int] | None:
    """(has, wants) for the slot it fits best, counted as on the Character page; None when the
    guide names no readable mods for it, or the item's own can't be seen."""
    if item.unidentified or item.rarity.upper() not in ("RARE", "MAGIC"):
        return None
    found = [check_priorities(slot, item) for slot in stage_slots_for(item, stage)]
    counts = [(len(hit), len(hit) + len(missing)) for hit, missing in found if hit or missing]
    return max(counts, key=lambda c: (c[0] / c[1], c[1]), default=None)
