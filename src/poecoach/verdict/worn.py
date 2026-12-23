"""Is a copied item one you already wear? Item text doesn't say "equipped", so identity decides."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal

from poecoach.calc.slots import ITEM_SLOT_BUILD_IDS, pob_slot
from poecoach.core.models import WornConflict, WornRef
from poecoach.ingest.itemtext import ParsedItem, parse_item
from poecoach.ingest.pobitem import item_signature, mod_signature

Identity = tuple[str, str, str]  # rarity, name, base


@dataclass(frozen=True)
class WornMatch:
    kind: Literal["exact", "changed", "new"]
    slot: str | None  # PoB slot of the worn item for exact/changed
    candidate_slots: tuple[str, ...]  # PoB slots this kind of item could go in


def normalise(text: str) -> str:
    return "\n".join(s for line in text.splitlines() if (s := line.strip()))


def item_hash(text: str) -> str:
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()


def _identity(text: str) -> Identity | None:
    """(rarity, name, base) of a rare or unique, from clipboard text or PoB's stored item text."""
    names: list[str] = []
    rarity = None
    for line in normalise(text).split("\n"):
        if line.startswith("Item Class:"):
            continue
        if line.startswith("Rarity:"):
            rarity = line.split(":", 1)[1].strip().upper()
        elif rarity is None or line.startswith("--------"):
            break
        else:
            names.append(line)
            if len(names) == 2:
                break
    if rarity not in ("RARE", "UNIQUE") or len(names) < 2:
        return None  # magic/normal have no stable name; unidentified rares have no name yet
    return rarity, names[0], names[1]


def match_worn(item: str | ParsedItem, worn: dict[str, str]) -> WornMatch:
    """`worn` maps PoB slot name -> raw item text, with any gear_overrides already applied."""
    parsed = parse_item(item) if isinstance(item, str) else item
    if not isinstance(parsed, ParsedItem):
        return WornMatch("new", None, ())
    candidates = tuple(
        s for b in ITEM_SLOT_BUILD_IDS.get(parsed.slot or "", ()) if (s := pob_slot(b)) is not None
    )
    if isinstance(item, str):
        digest = item_hash(item)
        for slot, raw in worn.items():
            if item_hash(raw) == digest:
                return WornMatch("exact", slot, candidates)
    rarity = parsed.rarity.upper()
    if rarity in ("RARE", "UNIQUE") and parsed.name and parsed.base:
        ident: Identity = (rarity, parsed.name, parsed.base)
        for slot in candidates:
            if slot in worn and _identity(worn[slot]) == ident:
                # PoB's stored text never hashes equal to a game copy; equal mods mean unchanged.
                same = isinstance(item, str) and item_signature(worn[slot]) == mod_signature(parsed)
                return WornMatch("exact" if same else "changed", slot, candidates)
    return WornMatch("new", None, candidates)


def worn_conflict(text: str, worn: dict[str, str]) -> WornConflict | None:
    """A copied rare/unique with the same name and base as a worn one but other mods: the worn
    item was re-rolled or re-crafted, so ask before replacing it. Never for an exact copy."""
    m = match_worn(text, worn)
    if m.kind != "changed" or m.slot is None:
        return None
    ident = _identity(worn[m.slot])
    return WornConflict(
        slot=m.slot,
        worn_name=ident[1] if ident else "",
        text=f"This looks like a changed version of your worn {m.slot}. Replace?",
    )


def worn_ref(slot: str, raw: str) -> WornRef:
    """Name and rarity of the item in `slot`, from PoB's item text or a captured game copy."""
    lines = [s for s in normalise(raw).split("\n") if not s.startswith("Item Class:")]
    rarity = lines[0].split(":", 1)[1].strip().lower() if lines[0].startswith("Rarity:") else ""
    return WornRef(slot=slot, name=lines[1] if len(lines) > 1 else "", rarity=rarity)
