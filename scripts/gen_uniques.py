"""Generate src/poecoach/data/uniques.json from a Path of Building 2 engine folder.

Usage: uv run python scripts/gen_uniques.py [PoB2 dir] [--out FILE] [--version vX.Y.Z]

The PoB2 dir defaults to the app-managed pinned engine (see poecoach.engine.manager).
Reads Data/Uniques/*.lua and Data/Uniques/Special/{race,New}.lua (blocks are `[[ ... ]]`
strings; Special/Generated.lua is Lua code that builds jewels at load time, so it is not
read), Data/Bases/*.lua (base level) and TreeData/1_0/tree.lua (keystone names).
The Lua is never executed. Only the LAST variant of a unique is kept. Output has no
timestamp, so two runs give identical bytes. Item data (c) Grinding Gear Games via
Path of Building 2 (MIT).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_mods import TYPE_INFO, parse_bases  # noqa: E402

DEFAULT_VERSION = "v0.26.0"  # tag in src/poecoach/engine/pin.toml
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "src" / "poecoach" / "data" / "uniques.json"

_BLOCK = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)
_PREFIX = re.compile(r"^(?:\{[^}]*\})+")
_VARIANT_TAG = re.compile(r"\{variant:([\d,]+)\}")
_META = re.compile(
    r"^(Variant|League|Source|Requires Level|Implicits|Has Alt Variant|Selected Variant|"
    r"Selected Alt Variant|Limited to|Radius|Upgrade|Talisman Tier|Sockets|LevelReq|Corrupted)\b"
)
_REQ_LEVEL = re.compile(r"^Requires Level (\d+)\s*$")
_GRANTS = re.compile(r"^Grants Skill: (?:Level \(\d+-\d+\) |Level \d+ )?(.+?)\s*$")
_BASE_LEVEL = re.compile(r"level = (\d+)")
_KEYSTONE = re.compile(r'isKeystone=true,\s*name="((?:[^"\\]|\\.)*)"')
_SOURCE = re.compile(r"^Source: (.+?)\s*$")
_DROPS = re.compile(
    r"^Drops from (?:unique|normal)\{([^}]+)\}(?: in (?:normal|unique)\{([^}]+)\})?"
)
_GONE = "No longer obtainable"
# Lines that change how a stat works; kept as text for the hand-written enablers list.
_MECHANIC = re.compile(r"\b(instead|replaces?|converted|converts?|cannot|can't|no longer)\b", re.I)


def parse_uniques(
    lua: str,
    keystones: frozenset[str] | set[str] = frozenset(),
    bases: frozenset[str] | set[str] = frozenset(),
) -> dict[str, dict]:
    """{name: facts} for every block in one Uniques file, last variant only.

    A few blocks put the base line after the Variant lines or give it per-variant
    (`{variant:3}Marching Mace`), so the base is the first line that names a known base.
    Without `bases` the line after the name is taken. A repeated name keeps its first block.
    """
    out: dict[str, dict] = {}
    for body in _BLOCK.findall(lua):
        lines = [ln.strip() for ln in body.replace("\r", "").split("\n") if ln.strip()]
        if len(lines) < 2:
            continue
        name = lines[0]
        last = sum(1 for ln in lines if ln.startswith("Variant:"))

        def keep(ln: str, last: int = last) -> bool:
            tag = _VARIANT_TAG.search(ln)
            return not (tag and last and str(last) not in tag.group(1).split(","))

        live = [_PREFIX.sub("", ln).strip() for ln in lines[1:] if keep(ln)]
        base = next((t for t in live if t in bases), None)
        if base is None:
            base = _PREFIX.sub("", lines[1]).strip()
        req_level = league = None
        grants: list[str] = []
        found_keystones: list[str] = []
        mechanics: list[str] = []
        drops: list[str] = []
        gone = False
        for text in live:
            if text == base:
                continue
            if m := _SOURCE.match(text):
                gone |= m.group(1) == _GONE
                if d := _DROPS.match(m.group(1)):
                    drops.append(" in ".join(filter(None, d.groups())))
            elif m := _REQ_LEVEL.match(text):
                req_level = int(m.group(1))
            elif text.startswith("League:"):
                league = text.split(":", 1)[1].strip()
            elif _META.match(text):
                continue
            elif m := _GRANTS.match(text):
                if m.group(1) not in grants:
                    grants.append(m.group(1))
            else:
                if text in keystones and text not in found_keystones:
                    found_keystones.append(text)
                if _MECHANIC.search(text) and text not in mechanics:
                    mechanics.append(text)
        out.setdefault(
            name,
            {
                "base": base,
                "req_level": req_level,
                "grants": grants,
                "keystones": found_keystones,
                "mechanics": mechanics,
                "league": league,
                "drops": drops,
                "gone": gone,
            },
        )
    return out


def parse_base_levels(lua: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for chunk in lua.split("itemBases[")[1:]:
        name = re.search(r'name = "([^"]*)"', chunk)
        req = re.search(r"req = \{([^}]*)\}", chunk)
        lvl = _BASE_LEVEL.search(req.group(1)) if req else None
        if name:
            out[name.group(1)] = int(lvl.group(1)) if lvl else 1
    return out


def build(pob_dir: Path, version: str) -> dict:
    data = pob_dir / "Data"
    if not data.is_dir():
        raise SystemExit(f"no Data folder in {pob_dir}")

    def read(p: Path) -> str:
        return p.read_text(encoding="utf-8", errors="replace")

    tree = read(pob_dir / "TreeData" / "1_0" / "tree.lua")
    keystones = set(_KEYSTONE.findall(tree))
    base_type: dict[str, str] = {}
    base_level: dict[str, int] = {}
    for path in sorted((data / "Bases").glob("*.lua")):
        text = read(path)
        base_type.update(parse_bases(text))
        base_level.update(parse_base_levels(text))
    files = sorted((data / "Uniques").glob("*.lua"))
    files += [data / "Uniques" / "Special" / n for n in ("race.lua", "New.lua")]
    uniques: dict[str, dict] = {}
    for path in files:
        if path.is_file():
            for name, facts in parse_uniques(read(path), keystones, set(base_type)).items():
                uniques.setdefault(name, facts)
    if not uniques or not keystones or not base_type:
        raise SystemExit("found no uniques, keystones or bases: is this a PoB2 folder?")
    for facts in uniques.values():
        btype = base_type.get(facts["base"])
        facts["slot"] = TYPE_INFO[btype][1] if btype in TYPE_INFO else None
        if facts["req_level"] is None:
            facts["req_level"] = base_level.get(facts["base"])
    ordered = {
        n: {
            k: uniques[n][k]
            for k in (
                "base",
                "slot",
                "req_level",
                "grants",
                "keystones",
                "mechanics",
                "league",
                "drops",
                "gone",
            )
        }
        for n in sorted(uniques)
    }
    return {"pob": version, "uniques": ordered}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pob_dir", type=Path, nargs="?")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--version", default=DEFAULT_VERSION)
    args = ap.parse_args(argv)
    pob_dir = args.pob_dir
    if pob_dir is None:
        from poecoach.engine.manager import default_engine_root

        pob_dir = default_engine_root() / args.version
    result = build(pob_dir, args.version)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    u = result["uniques"].values()
    print(
        f"wrote {args.out} ({args.out.stat().st_size} bytes): {len(result['uniques'])} uniques, "
        f"{sum(bool(x['grants']) for x in u)} grant a skill, "
        f"{sum(bool(x['keystones']) for x in u)} with keystones, "
        f"{sum(x['req_level'] is None for x in u)} without level, "
        f"{sum(x['slot'] is None for x in u)} without slot, "
        f"{sum(bool(x['drops']) for x in u)} with a known boss, "
        f"{sum(x['gone'] for x in u)} no longer obtainable"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
