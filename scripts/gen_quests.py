"""Generate src/poecoach/data/quests.json from a Path of Building 2 engine folder.

Usage: uv run python scripts/gen_quests.py [PoB2 dir] [--out FILE] [--version vX.Y.Z]

The PoB2 dir defaults to the app-managed pinned engine (see poecoach.engine.manager).
Reads Data/QuestRewards.lua (the Lua is never executed). The config key of an entry is built
as PoB does at Modules/ConfigOptions.lua:72: "quest" .. Description .. Area .. Info; PoB
ignores a mistyped key silently, so keys are only ever taken from this file. Output has no
timestamp, so two runs give identical bytes. Quest data (c) Grinding Gear Games via
Path of Building 2 (MIT).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_VERSION = "v0.26.0"  # tag in src/poecoach/engine/pin.toml
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "src" / "poecoach" / "data" / "quests.json"

_ENTRY = re.compile(r"^\t\{\n(.*?)^\t\},?$", re.DOTALL | re.MULTILINE)
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_FIELD = re.compile(r'^\t\t\["(\w+)"\] = (.*?),?$', re.MULTILINE)
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), s)


def parse_quests(lua: str) -> list[dict]:
    """One dict per QuestRewards entry, in file order.

    `kind` is `stat` (boolean in the PoB config), `choice` (a list; `options` holds its texts)
    or `points` (weapon-set points; `use_config` is false and PoB has no input for it).
    """
    out: list[dict] = []
    for body in _ENTRY.findall(lua.replace("\r", "")):
        fields = dict(
            _FIELD.findall(re.sub(r"\[\"Options\"\] = \{.*?\n\t\t\},", "", body, flags=re.S))
        )
        text = {k: _unescape(v[1:-1]) for k, v in fields.items() if v.startswith('"')}
        options_block = re.search(r'\["Options"\] = \{(.*?)\n\t\t\}', body, re.S)
        options = (
            [_unescape(m) for m in _STRING.findall(options_block.group(1))] if options_block else []
        )
        use_config = fields.get("useConfig") != "false"
        entry: dict = {
            "key": f"quest{text['Description']}{text['Area']}{text['Info']}",
            "act": int(fields["Act"]),
            "description": text["Description"],
            "area": text["Area"],
            "info": text["Info"],
            "kind": "points" if not use_config else ("choice" if options else "stat"),
            "use_config": use_config,
            "area_level": int(fields["AreaLevel"]),
            "quest_points": int(fields.get("questPoints", 0)),
        }
        if options:
            entry["options"] = options
        if "Stat" in text:
            entry["stat"] = text["Stat"]
        out.append(entry)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pob_dir", nargs="?", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--version", default=DEFAULT_VERSION)
    args = ap.parse_args(argv)
    pob_dir = args.pob_dir
    if pob_dir is None:
        from poecoach.engine.manager import default_engine_root

        pob_dir = default_engine_root() / args.version
    lua_path = pob_dir / "Data" / "QuestRewards.lua"
    if not lua_path.is_file():
        print(f"not found: {lua_path}", file=sys.stderr)
        return 1
    quests = parse_quests(lua_path.read_text(encoding="utf-8"))
    args.out.write_text(
        json.dumps({"engine": args.version, "quests": quests}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    config = [q for q in quests if q["use_config"]]
    print(f"wrote {args.out}: {len(quests)} entries, {len(config)} config keys")
    return 0


if __name__ == "__main__":
    sys.exit(main())
