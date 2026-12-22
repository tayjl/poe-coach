"""PoB's stored item text -> the game's clipboard layout, plus a mod signature to compare them."""

from __future__ import annotations

import re

from poecoach.ingest.itemtext import ParsedItem, parse_item

Signature = tuple  # (rarity, name, base, sorted implicit-side mod texts, sorted explicit texts)

_TAGS = re.compile(r"^(\{[^}]*\})+")
_PREFIXES = ("unique id:", "levelreq:", "item class:")
_SEP = "--------"


def normalise_pob_item(text: str) -> str:
    """Rewrite PoB item text the way the game's Ctrl+C lays it out, so parse_item can read it.

    Drops PoB-only lines (Unique ID, LevelReq, Implicits count, Item Class) and {tag} prefixes;
    {enchant}/{rune} become the game's trailing (enchant)/(rune) markers.
    """
    lines = [s for ln in text.replace("\r", "").splitlines() if (s := ln.strip())]
    if not lines or not lines[0].lower().startswith("rarity:"):
        return text
    rarity = lines[0].split(":", 1)[1].strip()
    n_names = 2 if rarity.upper() in ("RARE", "UNIQUE") else 1
    header = [f"Rarity: {rarity.title()}", *lines[1 : 1 + n_names]]
    item_level = "Item Level: 1"
    n_implicit = 0
    implicit: list[str] = []
    explicit: list[str] = []
    counted = False
    for ln in lines[1 + n_names :]:
        low = ln.lower()
        if low.startswith("implicits:") and re.fullmatch(r"\s*[0-9]{1,3}\s*", ln.split(":", 1)[1]):
            n_implicit, counted = int(ln.split(":", 1)[1]), True
        elif not counted:
            if low.startswith("item level:"):
                item_level = ln
        else:
            tags = _TAGS.match(ln)
            body = _TAGS.sub("", ln).strip()
            if not body:
                continue
            if tags and "{rune}" in tags[0]:  # PoB tags runes {enchant}{rune}
                implicit.append(f"{body} (rune)")
            elif tags and "{enchant}" in tags[0]:
                implicit.append(f"{body} (enchant)")
            elif len(implicit) < n_implicit:
                implicit.append(f"{body} (implicit)")
            else:
                explicit.append(body)
    out = [*header, _SEP, item_level]
    for block in (implicit, explicit):
        if block:
            out += [_SEP, *block]
    return "\n".join(out)


def item_signature(text: str) -> Signature | None:
    """Signature of clipboard text or PoB's stored text; None when unparseable."""
    parsed = parse_item(text if _SEP in text else normalise_pob_item(text))
    return mod_signature(parsed) if isinstance(parsed, ParsedItem) else None


def mod_signature(parsed: ParsedItem) -> Signature:
    """Rarity, name, base and the sorted mod lines, numbers kept."""
    side = sorted(m.text for m in (*parsed.implicits, *parsed.enchants, *parsed.runes))
    return (
        parsed.rarity.upper(),
        parsed.name,
        parsed.base,
        tuple(side),
        tuple(sorted(m.text for m in parsed.explicits)),
    )
