"""Build simplicity-mock.html (self-contained) from simplicity-mock.src.html.

Inlines from the approved, already-built mock.html: the Vollkorn @font-face + :root tokens block, the grain tile,
the symbol and mark SVGs and the 24 px star. Data: titan_2h.xml gear run through the existing parsers
(parse_item, normalise_pob_item, resist_totals) and the proposed glance rules (probe_chips.py).

Run: cd C:/Development/poe-coach && uv run python <this file> <out.html>
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from probe_chips import chips  # noqa: E402

from poecoach.ingest.itemtext import parse_item  # noqa: E402
from poecoach.ingest.pobitem import normalise_pob_item  # noqa: E402

REPO = Path("C:/Development/poe-coach")
MOCK = (REPO / "docs/design/visual-v4/mock.html").read_text(encoding="utf-8")


def gear() -> dict:
    root = ET.parse(REPO / "tests/fixtures/pob/titan_2h.xml").getroot()
    items = {i.get("id"): i.text for i in root.iter("Item")}
    out = {}
    for s in root.iter("Slot"):
        iid, name = s.get("itemId"), s.get("name")
        if not iid or iid == "0":
            continue
        raw = normalise_pob_item(items[iid].strip())
        p = parse_item(raw)
        g = chips(raw, name)
        out[name] = {
            "name": p.name or p.base,
            "base": p.base,
            "rar": p.rarity,
            "chips": [[v.replace("-", "−"), lab, col] for v, lab, col in g["chips"]],
            "allchips": [[v.replace("-", "−"), lab, col] for v, lab, col in g["all"]],
            "more": g["more"],
            "other": g["other"],
            "bonded": g["bonded"],
            "imp": [m.text for m in (*p.implicits, *p.enchants, *p.runes)],
            "exp": [m.text for m in p.explicits],
            "raw": raw,
        }
    return out


def main(dest: str) -> None:
    t = (HERE / "simplicity-mock.src.html").read_text(encoding="utf-8")
    fonts = re.search(r"<style>.*?</style>", MOCK, re.S).group(0)
    grain = re.search(r"url\((data:image/png;base64,[^)]+)\)", MOCK).group(1)
    syms = re.search(r"const SYM = (\{.*?\});\n", MOCK, re.S).group(1)
    marks = re.search(r"const MARK = (\{.*?\});\n", MOCK, re.S).group(1)
    star = re.search(r'<button class="starbtn"[^>]*>(.*?)</button>', MOCK, re.S).group(1)
    t = t.replace("<!-- inline:fonts -->", fonts, 1)
    t = t.replace("url(GRAIN)", f"url({grain})")
    t = t.replace("/*SYMS*/{}", syms, 1).replace("/*MARKS*/{}", marks, 1)
    t = t.replace("<!-- star:24 -->", star, 1)
    t = t.replace("/*DATA*/{}", json.dumps(gear(), ensure_ascii=False), 1)
    left = [x for x in ("<!-- inline", "GRAIN)", "/*SYMS", "/*MARKS", "/*DATA", "<!-- star") if x in t]
    Path(dest).write_text(t, encoding="utf-8")
    print(f"{dest}: {Path(dest).stat().st_size / 1e3:.0f} kB, placeholders left: {left or 'none'}")


if __name__ == "__main__":
    main(sys.argv[1])
