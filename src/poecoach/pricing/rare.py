"""Is a rare worth selling? A tier with reasons, never a number.

The rule, on the mods in RATED:
- strong: the roll reaches the top two tiers that mod has on that kind of item.
- solid: the roll reaches SOLID of that value.
- Likely valuable: STRONG_FOR_VALUABLE strong mods, and boots also need strong movement speed.
- Worth a check: one strong mod, SOLID_FOR_CHECK solid ones, or anything we can't read.
- Vendor: none of that.

No market data is involved, so the confidence is never high.
"""

from __future__ import annotations

from dataclasses import dataclass

from poecoach.core.models import Confidence, RareTier, Tier
from poecoach.ingest.itemtext import Mod, ParsedItem

STRONG_FOR_VALUABLE = 3
SOLID_FOR_CHECK = 3
SOLID = 0.6
_TOP_TIERS = 2
MOVEMENT_SPEED = "stat_2250533757"

_ALL_RES = dict.fromkeys(
    ("ring", "amulet", "belt", "body", "helmet", "gloves", "boots", "shield", "focus"), 36
)
_CHAOS_RES = dict.fromkeys(_ALL_RES, 20)
_LOCAL = {"body": 92, "helmet": 80, "gloves": 80, "boots": 80}
_ATTACK = ("one_hand", "bow", "two_hand")

# stat key -> (label, {kind of item: lowest roll of that mod's second-best tier}).
# Derived from PoB2 v0.26.0 Data/ModItem.lua (MIT), rollable mods only. "Adds # to #" uses the
# second number.
RATED: dict[str, tuple[str, dict[str, int]]] = {
    "stat_3299347043": (
        "Life",
        {
            "ring": 100, "amulet": 120, "belt": 140, "body": 200, "helmet": 140, "gloves": 120,
            "boots": 120, "shield": 160,
        },
    ),
    "stat_3372524247": ("Fire resistance", _ALL_RES),
    "stat_4220027924": ("Cold resistance", _ALL_RES),
    "stat_1671376347": ("Lightning resistance", _ALL_RES),
    "stat_2923486259": ("Chaos resistance", _CHAOS_RES),
    "stat_2901986750": ("All elemental resistances", {"ring": 12, "amulet": 15, "shield": 15}),
    MOVEMENT_SPEED: ("Movement speed", {"boots": 30}),
    "stat_3981240776": ("Spirit", {"amulet": 43, "body": 54}),
    "stat_3984865854": ("Spirit", {"sceptre": 56}),
    "stat_3489782002": (
        "Energy shield",
        {
            "amulet": 71, "body": 81, "helmet": 48, "gloves": 42, "boots": 42, "shield": 30,
            "focus": 74,
        },
    ),
    "stat_4015621042": ("Increased energy shield", _LOCAL | {"focus": 80}),
    "stat_2482852589": ("Increased energy shield", {"amulet": 39}),
    "stat_2866361420": ("Increased armour", _LOCAL | {"amulet": 39, "shield": 92}),
    "stat_2106365538": ("Increased evasion", _LOCAL | {"amulet": 39}),
    "stat_2451402625": ("Armour and evasion", _LOCAL | {"shield": 92}),
    "stat_3321629045": ("Armour and energy shield", _LOCAL | {"shield": 92}),
    "stat_1999113824": ("Evasion and energy shield", _LOCAL),
    "stat_3917489142": (
        "Item rarity", {"ring": 12, "amulet": 12, "helmet": 12, "gloves": 11, "boots": 11},
    ),
    "stat_1379411836": ("All attributes", {"ring": 8, "amulet": 21}),
    "stat_681332047": (
        "Attack speed", {"gloves": 11, "quiver": 11, "one_hand": 23, "bow": 14, "two_hand": 23},
    ),
    "stat_2891184298": (
        "Cast speed", {"ring": 17, "amulet": 19, "focus": 22, "wand": 25, "staff": 38},
    ),
    "stat_587431675": (
        "Critical hit chance",
        {"amulet": 30, "helmet": 25, "gloves": 25, **dict.fromkeys(_ATTACK, 47)},
    ),
    "stat_3556824919": ("Critical damage", {"amulet": 30}),
    "stat_2694482655": ("Critical damage", dict.fromkeys(_ATTACK, 20)),
    "stat_737908626": ("Spell critical hit chance", {"focus": 47, "wand": 54, "staff": 80}),
    "stat_274716455": ("Spell critical damage", {"focus": 25, "wand": 30, "staff": 45}),
    "stat_1509134228": ("Physical damage", dict.fromkeys(_ATTACK, 155)),
    "stat_1940865751": ("Added physical damage", {"one_hand": 36, "bow": 36, "two_hand": 46}),
    "stat_709508406": ("Added fire damage", {"one_hand": 101, "bow": 101, "two_hand": 142}),
    "stat_1037193709": ("Added cold damage", {"one_hand": 83, "bow": 83, "two_hand": 115}),
    "stat_3336890334": ("Added lightning damage", {"one_hand": 157, "bow": 157, "two_hand": 219}),
    "stat_387439868": ("Elemental attack damage", {"one_hand": 73, "bow": 73, "two_hand": 100}),
    "stat_2974417149": ("Spell damage", {"amulet": 33}),
    "stat_586295982": ("Spell damage", {"focus": 18, "wand": 47, "staff": 77}),
    "stat_3015669065": ("Extra fire damage", {"wand": 25, "staff": 49}),
    "stat_2505884597": ("Extra cold damage", {"wand": 25, "staff": 49}),
    "stat_3278136794": ("Extra lightning damage", {"wand": 25, "staff": 49}),
    "stat_3962278098": ("Fire damage", {"ring": 29}),
    "stat_3291658075": ("Cold damage", {"ring": 29}),
    "stat_2231156303": ("Lightning damage", {"ring": 29}),
    "stat_736967255": ("Chaos damage", {"ring": 29}),
    "stat_124131830": ("Spell skill levels", {"amulet": 2, "focus": 1, "wand": 2, "staff": 3}),
    "stat_591105508": ("Fire skill levels", {"wand": 3, "staff": 4}),
    "stat_2254480358": ("Cold skill levels", {"wand": 3, "staff": 4}),
    "stat_1545858329": ("Lightning skill levels", {"wand": 3, "staff": 4}),
    "stat_4226189338": ("Chaos skill levels", {"wand": 3, "staff": 4}),
    "stat_1600707273": ("Physical skill levels", {"wand": 3, "staff": 4}),
    "stat_2162097452": ("Minion skill levels", {"amulet": 2, "helmet": 1, "sceptre": 3}),
    "stat_9187492": (
        "Melee skill levels", {"amulet": 2, "gloves": 1, "one_hand": 3, "two_hand": 4},
    ),
    "stat_1202301673": (
        "Projectile skill levels",
        {"amulet": 2, "quiver": 1, "one_hand": 3, "bow": 3, "two_hand": 4},
    ),
}  # fmt: skip

_KIND_BY_CLASS = {
    "Shields": "shield",
    "Bucklers": "shield",
    "Foci": "focus",
    "Quivers": "quiver",
    "Wands": "wand",
    "Staves": "staff",
    "Sceptres": "sceptre",
    "Bows": "bow",
    "Crossbows": "two_hand",
    "Quarterstaves": "two_hand",
    "Talismans": "two_hand",
    "Two Hand Axes": "two_hand",
    "Two Hand Maces": "two_hand",
    "Two Hand Swords": "two_hand",
}
_WORN = ("ring", "amulet", "belt", "body", "helmet", "gloves", "boots")


@dataclass(frozen=True)
class RatedMod:
    mod: Mod
    label: str
    share: float  # roll / lowest roll of the second-best tier; 1.0 and up is strong


def kind_of(item: ParsedItem) -> str | None:
    """The key used in RATED, or None for something the rule doesn't cover (jewels, flasks)."""
    if item.slot in _WORN:
        return item.slot
    if item.item_class in _KIND_BY_CLASS:
        return _KIND_BY_CLASS[item.item_class]
    return "one_hand" if item.slot == "weapon" else None


def rated_mods(item: ParsedItem) -> list[RatedMod]:
    """The item's explicit mods that RATED covers for this kind of item, best roll first."""
    kind = kind_of(item)
    out = []
    for mod in item.explicits:
        label, needs = RATED.get(mod.stat_key or "", ("", {}))
        need = needs.get(kind or "")
        if need and mod.values:
            out.append(RatedMod(mod, label, max(mod.values) / need))
    return sorted(out, key=lambda r: -r.share)


def rate(item: ParsedItem) -> RareTier:
    if item.unidentified:
        return RareTier(Tier.CHECK, Confidence.NONE, ("Identify it first",))
    if kind_of(item) is None or not item.explicits:
        return RareTier(Tier.CHECK, Confidence.NONE, ("We can't rate this kind of item yet",))

    rated = rated_mods(item)
    strong = [r for r in rated if r.share >= 1]
    solid = [r for r in rated if r.share >= SOLID]
    if strong:
        noun = "mod" if len(strong) == 1 else "mods"
        reasons = [f"{len(strong)} strong {noun}: {', '.join(r.label for r in strong)}"]
    elif len(solid) >= SOLID_FOR_CHECK:
        reasons = [f"{len(solid)} solid mods: {', '.join(r.label for r in solid)}"]
    else:
        reasons = ["No strong mods"]

    if len(strong) >= STRONG_FOR_VALUABLE:
        if item.slot != "boots" or any(r.mod.stat_key == MOVEMENT_SPEED for r in strong):
            return RareTier(Tier.VALUABLE, Confidence.LOW, tuple(reasons))
        reasons.append("No strong movement speed")

    # A mod outside RATED may still be what a buyer wants, so it blocks a "Vendor".
    rated_ids = {id(r.mod) for r in rated}
    unknown = sum(m.stat_key is None for m in item.explicits)
    top = sum(m.tier is not None and m.tier <= _TOP_TIERS for m in item.explicits
              if id(m) not in rated_ids)  # fmt: skip
    if unknown:
        reasons.append(f"{unknown} mod{'s' if unknown > 1 else ''} we don't recognise")
    if top:
        reasons.append(f"{top} top-tier mod{'s' if top > 1 else ''} we don't rate")
    check = strong or len(solid) >= SOLID_FOR_CHECK or unknown or top
    return RareTier(Tier.CHECK if check else Tier.VENDOR, Confidence.LOW, tuple(reasons))
