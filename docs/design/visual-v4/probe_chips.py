"""Design probe 2: the proposed glance chips (simplicity.md §3.2) on real items.

Only existing parsers (parse_item, resist_totals). Prints chips + 'more' count per item.
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from poecoach.calc.heuristic import resist_totals
from poecoach.ingest.itemtext import parse_item
from poecoach.ingest.pobitem import normalise_pob_item

N = r"\+?(\d+(?:\.\d+)?)"
# (category, regex, label, kind) kind: flat|pct|range
RULES = [
    ("life", rf"^{N} to maximum Life$", "life", "flat"),
    ("life", rf"^{N}% increased maximum Life$", "life", "pct"),
    ("es", rf"^{N} to maximum Energy Shield$", "ES", "flat"),
    ("es", rf"^{N}% increased (?:maximum )?Energy Shield$", "ES", "pct"),
    ("def", rf"^{N} to Armour$", "armour", "flat"),
    ("def", rf"^{N}% increased Armour$", "armour", "pct"),
    ("def", rf"^{N} to Evasion Rating$", "evasion", "flat"),
    ("def", rf"^{N}% increased Evasion Rating$", "evasion", "pct"),
    ("attr", rf"^{N} to Strength$", "str", "flat"),
    ("attr", rf"^{N} to Dexterity$", "dex", "flat"),
    ("attr", rf"^{N} to Intelligence$", "int", "flat"),
    ("attr", rf"^{N} to all Attributes$", "all attr", "flat"),
    ("res", r"Resistances?$", None, "res"),
    ("pool", rf"^{N} to maximum Mana$", "mana", "flat"),
    ("pool", rf"^{N} to Spirit$", "spirit", "flat"),
    ("speed", rf"^{N}% increased Movement Speed$", "move", "pct"),
    ("speed", rf"^{N}% (?:increased|reduced) Attack Speed$", "atk speed", "pct"),
    ("speed", rf"^{N}% increased Cast Speed$", "cast speed", "pct"),
    ("dmg", rf"^{N}% increased Physical Damage$", "phys", "pct"),
    ("dmg", r"^Adds (\d+) to (\d+) (\w+) [Dd]amage(?: to Attacks)?$", None, "range"),
    ("dmg", rf"^{N}% increased (\w+) Damage$", None, "pctel"),
    ("skill", rf"^{N} to Level of all (\w+) Skills$", None, "skill"),
]
WEAPON = ("Weapon",)
ORDER_ARMOUR = ["life", "es", "res", "def", "attr", "pool", "speed", "dmg", "skill"]
ORDER_WEAPON = ["dmg", "speed", "skill", "life", "es", "res", "attr", "pool", "def"]
EL = {"fire": "FIRE", "cold": "COLD", "lightning": "LIGHTNING", "chaos": "CHAOS"}


def chips(raw: str, slot: str) -> dict:
    p = parse_item(raw)
    mods = [m for m in (*p.implicits, *p.enchants, *p.runes, *p.explicits)]
    acc: dict[tuple, float | tuple] = {}
    other, bonded = [], []
    for m in mods:
        t = m.text
        if t.startswith("Bonded: "):
            bonded.append(t)
            continue
        done = False
        for cat, rx, label, kind in RULES:
            mm = re.search(rx, t) if kind == "res" else re.match(rx, t)
            if not mm:
                continue
            if kind == "res":
                if re.match(r"^[+-]?\d", t):
                    done = True
                break
            sign = -1 if " reduced " in t else 1
            if kind == "range":
                key = (cat, mm[3].lower() if mm[3] != "Physical" else "phys", "range")
                lo, hi = acc.get(key, (0, 0))
                acc[key] = (lo + int(mm[1]), hi + int(mm[2]))
            elif kind == "pctel":
                key = (cat, mm[2].lower(), "pct")
                acc[key] = acc.get(key, 0) + float(mm[1])
            elif kind == "skill":
                key = (cat, f"{mm[2].lower()} skills", "lvl")
                acc[key] = acc.get(key, 0) + float(mm[1])
            else:
                key = (cat, label, kind)
                acc[key] = acc.get(key, 0) + sign * float(mm[1])
            done = True
            break
        if not done:
            other.append(t)
    for el, v in resist_totals(p).items():
        acc[("res", el, "pct")] = v
    order = ORDER_WEAPON if slot.startswith(WEAPON) and "Shield" not in p.base else ORDER_ARMOUR
    out = []
    rank = {"fire": 0, "cold": 1, "lightning": 2, "chaos": 3}
    items = sorted(acc.items(), key=lambda kv: rank.get(kv[0][1], 9) if kv[0][0] == "res" else 0)
    for cat in order:
        for (c, label, kind), v in items:
            if c != cat:
                continue
            if c == "dmg":
                label = f"{label} dmg"
            if kind == "range":
                txt = f"+{v[0]}–{v[1]}"
            elif kind == "pct":
                txt = f"{v:+g}%"
            elif kind == "lvl":
                txt = f"+{v:g}"
            else:
                txt = f"{v:+g}"
            out.append((txt, label, EL.get(label) if c == "res" else ("LIFE" if c == "life" else "ES" if c == "es" else "BONE")))
    shown = out[:6]
    return {
        "name": p.name, "base": p.base, "rarity": p.rarity, "class": p.item_class,
        "chips": shown, "all": out, "more": len(out) - len(shown) + len(other), "other": other,
        "bonded": bonded, "lines": len(mods),
    }


def main() -> None:
    res = {}
    root = ET.parse("tests/fixtures/pob/titan_2h.xml").getroot()
    items = {i.get("id"): i.text for i in root.iter("Item")}
    for s in root.iter("Slot"):
        iid = s.get("itemId")
        if iid and iid != "0" and not s.get("name").startswith(("Charm", "Flask")):
            res["titan:" + s.get("name")] = chips(normalise_pob_item(items[iid].strip()), s.get("name"))
    for f in ("01", "11", "14", "15", "18", "07"):
        path = next(Path("tests/fixtures/items").glob(f"{f}*.txt"))
        res["fx:" + path.stem] = chips(path.read_text(encoding="utf-8"), "Weapon 1" if f == "07" else "x")
    json.dump(res, sys.stdout, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
