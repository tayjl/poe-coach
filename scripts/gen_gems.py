"""Generate src/poecoach/data/gems.json from a Path of Building 2 engine folder.

Usage: uv run python scripts/gen_gems.py [PoB2 dir] [--out FILE] [--version vX.Y.Z]

The PoB2 dir defaults to the app-managed pinned engine (see poecoach.engine.manager).
Reads Data/Gems.lua (the Lua is never executed). Output is {id tail: [name, gemType,
gemFamily]}, keyed by the tail of `gameId` (the id saves and guides carry; the Lua table key
differs for many gems). No timestamp, so two runs give identical bytes. Gem data (c)
Grinding Gear Games via Path of Building 2 (MIT).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFAULT_VERSION = "v0.26.0"  # tag in src/poecoach/engine/pin.toml
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "src" / "poecoach" / "data" / "gems.json"

_ENTRY = re.compile(r"^\t\[\"[^\"]+\"\] = \{\n(.*?)^\t\},?$", re.DOTALL | re.MULTILINE)
_FIELD = re.compile(r'^\t\t(name|gameId|gemType|gemFamily) = "((?:[^"\\]|\\.)*)",?$', re.MULTILINE)
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(1)), s)


def parse_gems(lua: str) -> dict[str, list[str | None]]:
    """{id tail: [name, gemType, gemFamily or None]}; two gems on one tail is an error."""
    out: dict[str, list[str | None]] = {}
    for body in _ENTRY.findall(lua.replace("\r", "")):
        fields = {k: _unescape(v) for k, v in _FIELD.findall(body)}
        tail = fields["gameId"].rsplit("/", 1)[-1]
        gem = [fields["name"], fields["gemType"], fields.get("gemFamily")]
        if out.setdefault(tail, gem) != gem:
            raise ValueError(f"two different gems share the id {tail}: {out[tail]} and {gem}")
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
    lua_path = pob_dir / "Data" / "Gems.lua"
    if not lua_path.is_file():
        print(f"not found: {lua_path}", file=sys.stderr)
        return 1
    gems = parse_gems(lua_path.read_text(encoding="utf-8"))
    # One gem per line: small, and a PoB update diffs gem by gem.
    lines = [
        f"{json.dumps(k)}:{json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
        for k, v in sorted(gems.items())
    ]
    args.out.write_bytes(("{\n" + ",\n".join(lines) + "\n}\n").encode("utf-8"))
    print(f"wrote {args.out}: {len(gems)} gems")
    return 0


if __name__ == "__main__":
    sys.exit(main())
