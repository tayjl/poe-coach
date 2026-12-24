"""A link to the official PoE2 trade site with the search filled in. It only builds a URL.

The browser opens it; the app sends nothing. The format is the one Exiled Exchange 2 (MIT) uses
for its own browser button: /trade2/search/poe2/<league>?q=<search as JSON>.
"""

from __future__ import annotations

import json
import math
from typing import Any
from urllib.parse import quote

from poecoach.ingest.itemtext import Mod, ParsedItem
from poecoach.pricing.rare import kind_of, rated_mods

SITE = "https://www.pathofexile.com/trade2/search/poe2"
_MAX_MODS = 3
_ROLL_SLACK = 0.9  # also match rolls a little lower than this item's

# Item class -> the trade site's category id (list in Exiled Exchange 2). A class that isn't here
# is searched by its base type instead.
_CATEGORY = {
    "Rings": "accessory.ring",
    "Amulets": "accessory.amulet",
    "Belts": "accessory.belt",
    "Body Armours": "armour.chest",
    "Helmets": "armour.helmet",
    "Gloves": "armour.gloves",
    "Boots": "armour.boots",
    "Foci": "armour.focus",
    "Quivers": "armour.quiver",
    "Bucklers": "armour.buckler",
    "Wands": "weapon.wand",
    "Staves": "weapon.staff",
    "Sceptres": "weapon.sceptre",
    "Bows": "weapon.bow",
    "Crossbows": "weapon.crossbow",
    "Quarterstaves": "weapon.warstaff",
    "Spears": "weapon.spear",
    "Flails": "weapon.flail",
    "Talismans": "weapon.talisman",
    "One Hand Maces": "weapon.onemace",
    "Two Hand Maces": "weapon.twomace",
    "One Hand Swords": "weapon.onesword",
    "Two Hand Swords": "weapon.twosword",
    "One Hand Axes": "weapon.oneaxe",
    "Two Hand Axes": "weapon.twoaxe",
    "Claws": "weapon.claw",
    "Daggers": "weapon.dagger",
    "Jewels": "jewel",
}

# These mods read the same but have another id where they change the item itself (PoB2 v0.26.0
# trade hashes). mods.json knows one id per text, the first of each pair.
_ARMOUR = frozenset({"body", "helmet", "gloves", "boots", "shield", "focus"})
_WEAPON = frozenset({"one_hand", "two_hand", "bow", "wand", "staff", "sceptre"})
_ON_ITEM = {
    "stat_3489782002": ("stat_4052037485", _ARMOUR),  # maximum energy shield
    "stat_2866361420": ("stat_1062208444", _ARMOUR),  # increased armour
    "stat_2106365538": ("stat_124859000", _ARMOUR),  # increased evasion rating
    "stat_681332047": ("stat_210067635", _WEAPON),  # increased attack speed
    "stat_587431675": ("stat_2375316951", _WEAPON),  # increased critical hit chance
}


def _filter(mod: Mod, kind: str | None) -> dict[str, Any]:
    stat = mod.stat_key or ""
    other, kinds = _ON_ITEM.get(stat, ("", frozenset()))
    # "Adds 10 to 20" is searched by its average.
    roll = sum(mod.values) / len(mod.values)
    return {
        "id": f"explicit.{other if kind in kinds else stat}",
        "value": {"min": math.floor(roll * _ROLL_SLACK)},
    }


def build_query(item: ParsedItem) -> dict[str, Any]:
    """The search body the trade site takes, both in `?q=` and in its API."""
    query: dict[str, Any] = {"status": {"option": "available"}}
    mods: list[Mod] = []
    if item.rarity == "Unique" and item.name:
        query["name"] = item.name
        query["type"] = item.base
    elif item.rarity == "Rare" and not item.unidentified:
        mods = [r.mod for r in rated_mods(item)]
        if not mods:  # e.g. a jewel: any mods the trade site knows
            mods = [
                m for m in item.explicits if m.values and (m.stat_key or "").startswith("stat_")
            ]
        types: dict[str, Any] = {"rarity": {"option": "nonunique"}}
        if item.item_class in _CATEGORY:
            types["category"] = {"option": _CATEGORY[item.item_class]}
        else:
            query["type"] = item.base
        query["filters"] = {"type_filters": {"filters": types}}
    else:  # currency, gems, plain bases
        query["type"] = item.base or item.name
    filters = [_filter(m, kind_of(item)) for m in mods[:_MAX_MODS]]
    query["stats"] = [{"type": "and", "filters": filters}]
    return {"query": query, "sort": {"price": "asc"}}


def search_url(item: ParsedItem, league: str | None) -> str:
    """Prefilled search, or the plain trade page when the league isn't known yet."""
    return _url(build_query(item), league)


def unique_url(name: str, base: str, league: str | None) -> str:
    """The search for a unique the player doesn't have yet."""
    query = {"status": {"option": "available"}, "name": name, "type": base}
    query["stats"] = [{"type": "and", "filters": []}]
    return _url({"query": query, "sort": {"price": "asc"}}, league)


def _url(search: dict[str, Any], league: str | None) -> str:
    if not league:
        return SITE
    body = json.dumps(search, separators=(",", ":"))
    return f"{SITE}/{quote(league, safe='')}?q={quote(body, safe='')}"
