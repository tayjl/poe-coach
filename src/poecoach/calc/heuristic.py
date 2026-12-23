"""What can be read off an item without PoB: which guide slots it fits, its stats, its
resistances. Nothing here claims a DPS or EHP number."""

from __future__ import annotations

import re

from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import Slot
from poecoach.ingest.itemtext import ParsedItem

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
