"""Generate src/poecoach/data/mods.json from a Path of Building 2 data folder.

Usage: uv run python scripts/gen_mods.py <PoB2 dir> [--out FILE] [--version X.Y.Z]

Reads Data/Mod*.lua (mod text -> trade stat id) and Data/Bases/*.lua (base item
-> item type). The Lua is never executed: the files are machine generated with a
regular layout, so targeted regexes are enough. Item data (c) Grinding Gear Games
via Path of Building 2 (MIT).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_VERSION = "0.26.0"  # pinned in docs/adr/0001-pob-engine.md
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "src" / "poecoach" / "data" / "mods.json"

# Order matters: when two files give one template different stat ids, the first wins.
MOD_FILES = (
    "ModItem.lua",
    "ModRunes.lua",
    "ModCorrupted.lua",
    "ModItemExclusive.lua",
    "ModJewel.lua",
    "ModFlask.lua",
    "ModCharm.lua",
    "ModVeiled.lua",
)

# PoB base "type" -> (clipboard Item Class, slot). The class is the fallback for unknown bases.
TYPE_INFO = {
    "Amulet": ("Amulets", "amulet"),
    "Belt": ("Belts", "belt"),
    "Body Armour": ("Body Armours", "body"),
    "Boots": ("Boots", "boots"),
    "Bow": ("Bows", "weapon"),
    "Charm": ("Charms", "charm"),
    "Claw": ("Claws", "weapon"),
    "Crossbow": ("Crossbows", "weapon"),
    "Dagger": ("Daggers", "weapon"),
    "Flail": ("Flails", "weapon"),
    "Flask": ("Flasks", "flask"),
    "Focus": ("Foci", "offhand"),
    "Gloves": ("Gloves", "gloves"),
    "Helmet": ("Helmets", "helmet"),
    "Jewel": ("Jewels", "jewel"),
    "One Hand Axe": ("One Hand Axes", "weapon"),
    "One Hand Mace": ("One Hand Maces", "weapon"),
    "One Hand Sword": ("One Hand Swords", "weapon"),
    "Quiver": ("Quivers", "offhand"),
    "Ring": ("Rings", "ring"),
    "Sceptre": ("Sceptres", "weapon"),
    "Shield": ("Shields", "offhand"),
    "Spear": ("Spears", "weapon"),
    "Staff": ("Staves", "weapon"),
    "Talisman": ("Talismans", "weapon"),
    "Two Hand Axe": ("Two Hand Axes", "weapon"),
    "Two Hand Mace": ("Two Hand Maces", "weapon"),
    "Two Hand Sword": ("Two Hand Swords", "weapon"),
    "Wand": ("Wands", "weapon"),
}

_RANGE = re.compile(r"\(-?\d+(?:\.\d+)?-\d+(?:\.\d+)?\)")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_TRADE_HASH = re.compile(r"\[(\d+)\]\s*=\s*\{([^}]*)\}")
_LUA_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_BASE = re.compile(r'name = "((?:[^"\\]|\\.)*)",\s*type = "([^"]*)"')


def template(text: str) -> str:
    """Mod text -> template: ranges and numbers become '#', a leading sign is dropped.

    Must stay identical to the normalisation in poecoach.ingest.itemtext.
    """
    text = _RANGE.sub("#", text)
    text = _NUMBER.sub("#", text)
    return re.sub(r"[+-]#", "#", text).strip()


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\\\", "\\")


def parse_mods(lua: str) -> list[tuple[str, str]]:
    """(template, stat key) pairs in file order from one Mod*.lua."""
    out: list[tuple[str, str]] = []
    for line in lua.splitlines():
        start = line.find("tradeHashes = {")
        if start < 0:
            continue
        for stat_hash, body in _TRADE_HASH.findall(line[start:]):
            for raw in _LUA_STRING.findall(body):
                out.append((template(_unescape(raw)), f"stat_{stat_hash}"))
    return out


def parse_bases(lua: str) -> dict[str, str]:
    return {_unescape(n): t for n, t in _BASE.findall(lua)}


def build(pob_dir: Path, version: str, generated: str) -> dict:
    data = pob_dir / "Data"
    if not data.is_dir():
        raise SystemExit(f"no Data folder in {pob_dir}")
    mods: dict[str, str] = {}
    for name in MOD_FILES:
        path = data / name
        if not path.is_file():
            continue
        for tpl, key in parse_mods(path.read_text(encoding="utf-8", errors="replace")):
            if re.search("[A-Za-z]", tpl):
                mods.setdefault(tpl, key)
    bases: dict[str, str] = {}
    for path in sorted((data / "Bases").glob("*.lua")):
        bases.update(parse_bases(path.read_text(encoding="utf-8", errors="replace")))
    if not mods or not bases:
        raise SystemExit("found no mods or no bases: is this a PoB2 folder?")
    used = {t for t in bases.values() if t in TYPE_INFO}
    return {
        "pob_version": version,
        "generated": generated,
        "types": {t: {"class": TYPE_INFO[t][0], "slot": TYPE_INFO[t][1]} for t in sorted(used)},
        "bases": {n: t for n, t in sorted(bases.items()) if t in TYPE_INFO},
        "mods": dict(sorted(mods.items())),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pob_dir", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--version", default=DEFAULT_VERSION)
    args = ap.parse_args(argv)
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    result = build(args.pob_dir, args.version, now)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    print(
        f"wrote {args.out} ({args.out.stat().st_size} bytes): "
        f"{len(result['mods'])} mod templates, {len(result['bases'])} bases"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
