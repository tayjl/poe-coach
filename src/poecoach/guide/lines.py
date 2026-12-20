"""Words about a guide slot, shared by `guide next` (tools.py), the guide tab and the overlay."""

from __future__ import annotations

import re

from poecoach.calc.heuristic import item_stat_keys
from poecoach.ingest.buildfile import PriorityLine, Slot
from poecoach.ingest.itemtext import ParsedItem, priority_stat_keys

TOP_PRIORITIES = 3  # per slot, in guide rank order

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def top_priorities(slot: Slot, only_readable: bool = False) -> list[PriorityLine]:
    """The slot's first TOP_PRIORITIES lines by rank; `only_readable` keeps the lines that map
    to a known stat (the only ones an item can be checked against)."""
    lines = sorted(slot.priorities, key=lambda p: p.rank)
    if only_readable:
        lines = [p for p in lines if priority_stat_keys(p.text_raw)]
    return lines[:TOP_PRIORITIES]


def look_for(slot: Slot, label: str | None = None) -> str | None:
    """'<slot>: <top priority>; <next>; ...', or None when the slot lists no priorities."""
    lines = top_priorities(slot)
    if not lines:
        return None
    return f"{label or slot.slot}: " + "; ".join(p.text_raw for p in lines)


def check_priorities(slot: Slot, item: ParsedItem) -> tuple[list[str], list[str]]:
    """(top priorities the item has, top priorities it lacks), as the guide words them."""
    have = item_stat_keys(item)
    hit: list[str] = []
    missing: list[str] = []
    for p in top_priorities(slot, only_readable=True):
        (hit if have.intersection(priority_stat_keys(p.text_raw)) else missing).append(p.text_raw)
    return hit, missing


def gem_name(gem_id: str) -> str:
    """'Metadata/Items/Gems/SkillGemFakeBolt' -> 'Fake Bolt' (ids are all the guide carries)."""
    tail = gem_id.rsplit("/", 1)[-1].removeprefix("SkillGem").removeprefix("SupportGem")
    return _CAMEL.sub(" ", tail) or gem_id
