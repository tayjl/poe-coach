"""Words about a guide slot, shared by `guide next` (tools.py), the guide tab and the overlay."""

from __future__ import annotations

import json
import re
from functools import cache
from importlib import resources
from typing import NamedTuple

from poecoach.calc.heuristic import item_stat_keys
from poecoach.ingest.buildfile import PriorityLine, Slot
from poecoach.ingest.itemtext import ParsedItem, priority_stat_keys

TOP_PRIORITIES = 3  # per slot, in guide rank order: what an item is counted against

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def priorities(slot: Slot) -> list[PriorityLine]:
    """Every stat the guide lists for the slot, by rank."""
    return sorted(slot.priorities, key=lambda p: p.rank)


def top_priorities(slot: Slot, only_readable: bool = False) -> list[PriorityLine]:
    """The slot's first TOP_PRIORITIES lines by rank; `only_readable` keeps the lines that map
    to a known stat (the only ones an item can be checked against)."""
    lines = priorities(slot)
    if only_readable:
        lines = [p for p in lines if priority_stat_keys(p.text_raw)]
    return lines[:TOP_PRIORITIES]


def look_for(slot: Slot, label: str | None = None) -> str | None:
    """'<slot>: <top priority>; <next>; ...', or None when the slot lists no priorities."""
    lines = priorities(slot)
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


class Gem(NamedTuple):
    name: str
    type: str  # PoB's gemType; "Support" marks a support, the id text does not always
    family: str | None


@cache
def gems() -> dict[str, list]:
    text = resources.files("poecoach.data").joinpath("gems.json").read_text(encoding="utf-8")
    return json.loads(text)


def gem_info(gem_id: str) -> Gem | None:
    """PoB's facts about a gem id, or None when data/gems.json does not know it."""
    row = gems().get(gem_id.rsplit("/", 1)[-1])
    return Gem(*row) if row else None


def is_skill_gem(name: str) -> bool:
    """Is there a skill gem of this name? A support has a tier in its name, and its own ids."""
    return any(key.startswith("SkillGem") and row[0] == name for key, row in gems().items())


def gem_name(gem_id: str) -> str:
    """'Metadata/Items/Gems/SupportGemScattershot' -> 'Multishot I' (ids are all the guide
    carries). An id newer than data/gems.json is split into words instead."""
    if gem := gem_info(gem_id):
        return gem.name
    tail = gem_id.rsplit("/", 1)[-1].removeprefix("SkillGem").removeprefix("SupportGem")
    return _CAMEL.sub(" ", tail) or gem_id
