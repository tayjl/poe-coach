"""Item glance (S5c): mod lines grouped into a few categorised number chips.

Pure and deterministic (no AI, no Qt). Built on ``parse_item`` and ``resist_totals``; the rules are
regex over ``Mod.text`` because ``Mod`` carries no tag. Same-stat lines are summed; "Bonded:" rune
lines are conditional, never summed and never chipped. Anything unmatched is ``other`` (game text).

Public API: ``Chip``, ``Glance`` and ``glance(item)``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from poecoach.calc.heuristic import resist_totals
from poecoach.ingest.itemtext import Mod, ParsedItem

GLANCE_CHIPS = 6  # chips shown at a glance
DETAIL_OTHER = 6  # leftover game-text lines shown in the pinned detail

MINUS = "\u2212"
_N = r"\+?(\d+(?:\.\d+)?)"
_ELEMENTS = ("fire", "cold", "lightning", "chaos")

# (category, regex, short label, full label, kind). Order only matters for first match.
_RULES: tuple[tuple[str, str, str, str, str], ...] = (
    ("life", rf"^{_N} to maximum Life$", "life", "maximum life", "flat"),
    ("life", rf"^{_N}% increased maximum Life$", "life", "maximum life", "pct"),
    ("es", rf"^{_N} to maximum Energy Shield$", "ES", "energy shield", "flat"),
    ("es", rf"^{_N}% increased (?:maximum )?Energy Shield$", "ES", "energy shield", "pct"),
    ("def", rf"^{_N} to Armour$", "armour", "armour", "flat"),
    ("def", rf"^{_N}% increased Armour$", "armour", "armour", "pct"),
    ("def", rf"^{_N} to Evasion Rating$", "evasion", "evasion rating", "flat"),
    ("def", rf"^{_N}% increased Evasion Rating$", "evasion", "evasion rating", "pct"),
    ("attr", rf"^{_N} to Strength$", "str", "strength", "flat"),
    ("attr", rf"^{_N} to Dexterity$", "dex", "dexterity", "flat"),
    ("attr", rf"^{_N} to Intelligence$", "int", "intelligence", "flat"),
    ("attr", rf"^{_N} to all Attributes$", "all attr", "all attributes", "flat"),
    ("pool", rf"^{_N} to maximum Mana$", "mana", "maximum mana", "flat"),
    ("pool", rf"^{_N} to Spirit$", "spirit", "spirit", "flat"),
    ("speed", rf"^{_N}% (?:increased|reduced) Movement Speed$", "move", "movement speed", "pct"),
    ("speed", rf"^{_N}% (?:increased|reduced) Attack Speed$", "atk speed", "attack speed", "pct"),
    ("speed", rf"^{_N}% (?:increased|reduced) Cast Speed$", "cast speed", "cast speed", "pct"),
    ("dmg", rf"^{_N}% increased Physical Damage$", "phys dmg", "physical damage", "pct"),
    ("dmg", r"^Adds (\d+) to (\d+) (\w+) [Dd]amage(?: to Attacks)?$", "", "", "range"),
    ("dmg", rf"^{_N}% increased (\w+) Damage$", "", "", "pctel"),
    ("skill", rf"^{_N} to Level of all (\w+) Skills$", "", "", "skill"),
)
_ARMOUR_ORDER = ("life", "es", "res", "def", "attr", "pool", "speed", "dmg", "skill")
_WEAPON_ORDER = ("dmg", "speed", "skill", "life", "es", "res", "attr", "pool", "def")
_COLOUR = {"life": "life", "es": "es"}


@dataclass(frozen=True)
class Chip:
    value: str  # "+178", "+28%", "\u221210%", "+53\u201391"
    label: str  # short, lowercase (game abbreviations allowed), <= 2 words
    full_label: str  # tooltip / accessible name: "Fire resistance"
    category: str  # life es res def attr pool speed dmg skill
    colour: str  # fire cold lightning chaos life es neutral (spec \u00a72 token key)
    sign: int  # +1 or -1

    @property
    def text(self) -> str:
        return f"{self.value} {self.label}"

    @property
    def accessible(self) -> str:
        return f"{self.value} {self.full_label}"


@dataclass(frozen=True)
class Glance:
    chips: tuple[Chip, ...]  # every chip in spec order (the pinned detail shows all)
    other: tuple[str, ...]  # mod lines that do not chip, in game order (implicit, rune, explicit)
    bonded: tuple[str, ...]  # conditional "Bonded:" lines, shown last in detail
    mod_lines: int  # every mod line parsed (chipped, other and bonded)

    @property
    def shown(self) -> tuple[Chip, ...]:
        return self.chips[:GLANCE_CHIPS]

    @property
    def more(self) -> int:
        """The glance's "+N more": chips beyond the cap plus the lines that do not chip."""
        return len(self.chips) - len(self.shown) + len(self.other) + len(self.bonded)

    @property
    def detail_other(self) -> tuple[str, ...]:
        """Leftover lines for the pinned detail: others then bonded, capped."""
        return (*self.other, *self.bonded)[:DETAIL_OTHER]

    @property
    def detail_more(self) -> int:
        return len(self.other) + len(self.bonded) - len(self.detail_other)


def _num(v: float) -> str:
    return f"{v:g}"


def _chip(
    cat: str, v: float | tuple[int, int], label: str, full: str, kind: str, colour: str
) -> Chip:
    neg = isinstance(v, float) and v < 0
    sign = MINUS if neg else "+"
    if kind == "range":
        value, neg = f"+{v[0]}\u2013{v[1]}", False  # type: ignore[index]
    else:
        value = f"{sign}{_num(abs(v))}" + ("%" if kind in ("pct", "pctel", "res") else "")  # type: ignore[arg-type]
    return Chip(value, label, full, cat, colour, -1 if neg else 1)


def glance(item: ParsedItem) -> Glance:
    """Group an item's mods into ordered chips; unmatched lines go to ``other``."""
    acc: dict[tuple[str, str, str], float | tuple[int, int]] = {}
    names: dict[tuple[str, str, str], tuple[str, str]] = {}  # key -> (label, full)
    other: list[str] = []
    bonded: list[str] = []
    lines = 0
    for mod in (*item.implicits, *item.enchants, *item.runes, *item.explicits):
        lines += 1
        text = mod.text
        if text.startswith("Bonded:"):
            bonded.append(text)
            continue
        if _is_resist(text):
            continue  # resist_totals() below
        for cat, rx, label, full, kind in _RULES:
            m = re.match(rx, text)
            if not m:
                continue
            if kind == "range":
                el = "phys" if m[3] == "Physical" else m[3].lower()
                key, label, full = (
                    (cat, el + " dmg", "range"),
                    f"{el} dmg",
                    f"{m[3].lower()} damage (added)",
                )
                lo, hi = acc.get(key, (0, 0))  # type: ignore[misc]
                acc[key] = (lo + int(m[1]), hi + int(m[2]))
            else:
                if kind == "pctel":
                    label, full = f"{m[2].lower()} dmg", f"{m[2].lower()} damage"
                elif kind == "skill":
                    label, full = f"{m[2].lower()} skills", f"level of all {m[2].lower()} skills"
                key = (cat, label, kind)
                sign = -1 if " reduced " in text else 1
                acc[key] = acc.get(key, 0.0) + sign * float(m[1])  # type: ignore[operator]
            names[key] = (label, full)
            break
        else:
            other.append(text)
    for el in _ELEMENTS:
        v = resist_totals(item).get(el)
        if v:
            key = ("res", el, "res")
            acc[key], names[key] = float(v), (el, f"{el} resistance")
    order = _WEAPON_ORDER if item.slot == "weapon" else _ARMOUR_ORDER
    chips = []
    for cat in order:
        for key, v in acc.items():
            if key[0] != cat or not v or v == (0, 0):
                continue
            label, full = names[key]
            colour = key[1] if cat == "res" else _COLOUR.get(cat, "neutral")
            chips.append(_chip(cat, v, label, full, key[2], colour))
    return Glance(tuple(chips), tuple(other), tuple(bonded), lines)


def _is_resist(text: str) -> bool:
    """True for a line resist_totals() counts (elemental, chaos, all elemental)."""
    return bool(
        resist_totals(ParsedItem(None, "", "", None, None, explicits=(Mod(text, None, ()),)))
    )


@dataclass(frozen=True)
class ItemStats:
    """The item's own numbers (not the build's): what the game prints above its mods."""

    chips: tuple[Chip, ...] = ()  # weapon or defence numbers, then quality
    level: int | None = None  # level requirement
    skill: str | None = None  # granted skill that is not among the mod lines
    waiting: bool = False  # PoB gear whose numbers PoB has not worked out yet
    missing: bool = False  # ... or has answered without any
    pending: bool = False  # PoB gear with no answer yet (the level requirement too)
    expected: int = 0  # while waiting: how many chips this kind of item will get
    coming: tuple[Chip, ...] = ()  # ... and the defence chips the text already sizes


# the slots whose items carry numbers only PoB can give
_STAT_SLOTS = ("Weapon", "Helmet", "Body Armour", "Gloves", "Boots")
_DAMAGE = ("Physical", "Fire", "Cold", "Lightning", "Chaos", "Elemental")
# property / armourData name -> (label, full words, colour)
_DEFENCES = {
    "Armour": ("armour", "armour", "neutral"),
    "Evasion": ("evasion", "evasion rating", "neutral"),
    "EnergyShield": ("ES", "energy shield", "es"),
    "BlockChance": ("block", "block chance", "neutral"),
}
_PROPERTY = {
    "armour": "Armour",
    "evasion": "Evasion",
    "evasion rating": "Evasion",
    "energy shield": "EnergyShield",
    "block chance": "BlockChance",
}
_SPAN = re.compile(r"(\d+)\s*-\s*(\d+)")


def _number(text: str) -> float:
    m = re.search(r"\d+(?:\.\d+)?", text)
    return float(m.group()) if m else 0.0


# bases that PoB gives no weapon numbers
_NO_WEAPON_NUMBERS = ("Wand", "Staff", "Sceptre", "Quiver", "Focus")
_ADDED = re.compile(r"^(?:\{[^}]*\})*Adds \d+ to \d+ (Fire|Cold|Lightning|Chaos) [Dd]amage", re.M)


def _expected(head: str, text: str, base: str, weapon_slot: bool, quality: bool) -> int:
    """How many chips PoB's answer will make, so the tip can hold their room."""
    defences = len(re.findall(r"^(?:Armour|Evasion|Energy Shield): [1-9]", head, re.M))
    last = base.rsplit(" ", 1)[-1]
    n = defences + quality
    if weapon_slot and last not in _NO_WEAPON_NUMBERS:
        if defences:
            return n + 1  # a shield: block chance
        n += 4 + len(set(_ADDED.findall(text))) + (last == "Crossbow")  # DPS, phys, crit, rate
    return n


def _from_properties(props: Mapping[str, str]) -> dict:
    """The game's property lines in the shape of PoB's values (worker `itemValues`)."""
    weapon: dict = {}
    armour: dict = {}
    spans: list[tuple[int, int]] = []
    for key, value in props.items():
        name = key.removesuffix(" Damage")
        if name != key and name in _DAMAGE:
            found = [(int(a), int(b)) for a, b in _SPAN.findall(value)]
            spans += found
            if found:
                weapon[name + "Min"], weapon[name + "Max"] = map(sum, zip(*found, strict=True))
        elif key == "Critical Hit Chance":
            weapon["CritChance"] = _number(value)
        elif key == "Attacks per Second":
            weapon["AttackRate"] = _number(value)
        elif key == "Reload Time":
            weapon["ReloadTime"] = _number(value)
        elif key.lower() in _PROPERTY:
            armour[_PROPERTY[key.lower()]] = _number(value)
    if spans and weapon.get("AttackRate"):
        weapon["TotalDPS"] = sum(a + b for a, b in spans) / 2 * weapon["AttackRate"]
    return {"weapon": weapon, "armour": armour, "spirit": int(_number(props.get("Spirit", "")))}


def _stat(value: str, label: str, full: str, colour: str = "neutral") -> Chip:
    return Chip(value, label, full, "stat", colour, 1)


def _stat_chips(values: Mapping, quality: int | None) -> tuple[Chip, ...]:
    """A value that is missing or 0 gets no chip."""
    weapon, armour = values.get("weapon") or {}, values.get("armour") or {}
    chips = []
    if spirit := values.get("spirit"):
        chips.append(_stat(f"{spirit}", "Spirit", "Spirit"))
    if dps := weapon.get("TotalDPS"):
        chips.append(_stat(f"{dps:.0f}", "weapon DPS", "weapon damage per second"))
    for el in _DAMAGE:
        lo, hi = weapon.get(el + "Min"), weapon.get(el + "Max")
        if lo and hi:
            label, colour = el.lower(), el.lower()
            if el in ("Physical", "Elemental"):
                label, colour = ("phys" if el == "Physical" else "ele"), "neutral"
            chips.append(
                _stat(f"{_num(lo)}\u2013{_num(hi)}", label, f"{el.lower()} damage", colour)
            )
    if crit := weapon.get("CritChance"):
        chips.append(_stat(f"{_num(crit)}%", "crit", "critical hit chance"))
    if rate := weapon.get("AttackRate"):
        chips.append(_stat(f"{rate:.2f}", "attacks/s", "attacks per second"))
    if reload := weapon.get("ReloadTime"):
        chips.append(_stat(f"{reload:.2f}s", "reload", "reload time"))
    for key, (label, full, colour) in _DEFENCES.items():
        if n := armour.get(key):
            unit = "%" if key == "BlockChance" else ""
            if key != "BlockChance":  # the item's total, apart from the mods that add to it
                label, full = f"total {label}", f"total {full}"
            chips.append(_stat(f"{_num(n)}{unit}", label, full, colour))
    if quality:
        chips.append(_stat(f"+{quality}%", "quality", "quality"))
    return tuple(chips)


def item_stats(
    item: ParsedItem,
    text: str = "",
    pob: Mapping | None = None,
    pob_slot: str | None = None,
) -> ItemStats:
    """The item's numbers. An in-game copy carries them as property lines. PoB gear (`pob_slot`
    given, `text` its item text) has them only in `pob`, PoB's own values: None until it has run."""
    if pob_slot is None:
        return ItemStats(
            _stat_chips(_from_properties(item.properties), item.quality),
            item.requirements.get("level") or None,
            item.grants_skill,
        )
    head = text.partition("\nImplicits:")[0]  # quality is plain text: known without PoB
    m = re.search(r"^Quality: \+?(\d+)", head, re.MULTILINE)
    quality = int(m[1]) if m else None
    m = re.search(r"^Spirit: (\d+)", head, re.MULTILINE)
    spirit = int(m[1]) if m else 0
    # a printed Spirit is a sceptre: PoB has no further numbers to wait for
    numbered = pob_slot.startswith(_STAT_SLOTS) and not spirit
    waiting = numbered and pob is None
    # not to be shown (PoB may differ): only as wide as the chips that will take their places
    printed = re.findall(r"^(Armour|Evasion|Energy Shield): ([1-9]\d*)", head, re.MULTILINE)
    armour = {_PROPERTY[name.lower()]: int(n) for name, n in printed}
    weapon_slot = pob_slot.startswith("Weapon")
    return ItemStats(
        _stat_chips({**(pob or {}), "spirit": spirit}, quality),
        int(pob["level"]) if pob and pob.get("level") else None,
        waiting=waiting,
        missing=numbered and pob is not None and not pob,
        pending=pob is None,
        expected=_expected(head, text, item.base, weapon_slot, bool(quality)) if waiting else 0,
        coming=_stat_chips({"armour": armour}, None) if waiting else (),
    )


__all__ = [
    "Chip",
    "Glance",
    "ItemStats",
    "glance",
    "item_stats",
    "GLANCE_CHIPS",
    "DETAIL_OTHER",
]
