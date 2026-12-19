"""Offline building blocks of the rough verdict (no engine, no I/O, well under 50 ms).

An item is compared with the guide stage's ranked priority lines for the matching slot. Each
line has weight 1/rank and counts as matched when the item has any mod with one of the line's
stat keys (``priority_stat_keys``). Lines whose text maps to no known stat are left out of
the total, so the guide's free-text notes cannot lower a score. Nothing here claims a DPS or
EHP number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import PriorityLine, Slot
from poecoach.ingest.itemtext import ParsedItem, priority_stat_keys

# ParsedItem.slot -> Build Planner inventory id without its trailing number (Ring1, Ring2 ...).
SLOT_PREFIX = {
    "weapon": "Weapon",
    "offhand": "Offhand",
    "helmet": "Helm",
    "body": "BodyArmour",
    "gloves": "Gloves",
    "boots": "Boots",
    "belt": "Belt",
    "ring": "Ring",
    "amulet": "Amulet",
}

_RES_MOD = re.compile(
    r"^(?P<sign>[+-]?)(?P<n>\d+(?:\.\d+)?)% to (?P<names>.+?) Resistances?$", re.IGNORECASE
)
_ELEMENTAL = ("fire", "cold", "lightning")


@dataclass(frozen=True)
class SlotMatch:
    slot: str  # the guide's slot id, e.g. "Ring2"
    coverage: float  # matched weight / total weight of mappable lines, 0..1
    matched: tuple[PriorityLine, ...]  # in rank order
    mappable: int  # number of lines that map to a known stat


def is_gear(item: ParsedItem) -> bool:
    return item.slot in SLOT_PREFIX


def stage_slots_for(item: ParsedItem, stage: Stage) -> list[Slot]:
    """Guide slots the item could go in (a ring fits either ring slot, weapons either set)."""
    prefix = SLOT_PREFIX.get(item.slot or "")
    if prefix is None:
        return []
    return [s for s in stage.build.slots if s.slot.rstrip("0123456789") == prefix]


def item_stat_keys(item: ParsedItem) -> set[str]:
    mods = (*item.implicits, *item.enchants, *item.runes, *item.explicits)
    return {m.stat_key for m in mods if m.stat_key}


def match_slot(item_keys: set[str], slot: Slot) -> SlotMatch:
    total = got = 0.0
    mappable = 0
    matched: list[PriorityLine] = []
    for line in slot.priorities:
        keys = priority_stat_keys(line.text_raw)
        if not keys:
            continue
        weight = 1 / max(line.rank, 1)
        total += weight
        mappable += 1
        if item_keys.intersection(keys):
            got += weight
            matched.append(line)
    return SlotMatch(slot.slot, got / total if total else 0.0, tuple(matched), mappable)


def best_match(item: ParsedItem, slots: list[Slot]) -> SlotMatch | None:
    """The best-covered of the candidate slots (ties keep the first, e.g. Ring1)."""
    keys = item_stat_keys(item)
    matches = [match_slot(keys, s) for s in slots]
    return max(matches, key=lambda m: (m.coverage, len(m.matched)), default=None)


def resist_totals(item: ParsedItem) -> dict[str, float]:
    """Resistances the item gives, by element (fire/cold/lightning/chaos); zero entries omitted."""
    out: dict[str, float] = {}
    for mod in (*item.implicits, *item.enchants, *item.runes, *item.explicits):
        m = _RES_MOD.match(mod.text)
        if not m:
            continue
        value = float(m["n"]) * (-1 if m["sign"] == "-" else 1)
        names = m["names"].lower()
        elements = _ELEMENTAL if names == "all elemental" else tuple(names.split(" and "))
        for element in elements:
            if element in (*_ELEMENTAL, "chaos"):
                out[element] = out.get(element, 0.0) + value
    return {k: v for k, v in out.items() if v}
