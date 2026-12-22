"""Build the v4 Stage B pages as single self-contained files (open by double-click; no link, no fetch).

New-named sibling of build_pages_v4.py (which stays as it was). Reads symbol-sheet.src.html, icon-sheet.src.html and
mock.src.html and writes symbol-sheet.html, icon-sheet.html and mock.html with:
  - @font-face rules: Vollkorn (OFL 1.1) subset to Latin, WOFF2, base64 data: URLs (smcp, lnum, tnum kept)
  - :root colour tokens from contrast_v4.py
  - <img data-src> as data: URLs, <!-- text:file --> as escaped report text, <!-- dumps --> as the 25 ASCII dumps
  - mock only: url(GRAIN) as the 96x96 grain PNG, /*SYMS*/ and /*MARKS*/ as the hand-written SVGs (white fills become
    currentColor, comments and titles dropped, nothing else changed), <!-- star:N --> as the star drawing for N px

Run: cd C:/Development/poe-coach && uv run --no-project --with fonttools --with brotli --with pillow python <this file>
"""

import base64
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import types  # noqa: E402

# Reuse woff2()/css()/png() from build_pages_v4.py without running its page loop (Stage A pages stay untouched).
_src = (
    (HERE / "build_pages_v4.py")
    .read_text(encoding="utf-8")
    .split("\nfor page, faces in FACES.items():")[0]
)
b4 = types.ModuleType("b4")
b4.__file__ = str(HERE / "build_pages_v4.py")
exec(compile(_src, "build_pages_v4.py", "exec"), b4.__dict__)

SYM = HERE / "symbols"
FACES = [
    ("Vollkorn", "Vollkorn-Regular.ttf", "400"),
    ("Vollkorn", "Vollkorn-Medium.ttf", "500"),
    ("Vollkorn", "Vollkorn-SemiBold.ttf", "600"),
]
NAMES = sorted(p.stem for p in SYM.glob("*.svg") if not p.stem.startswith(("star-", "mark-")))


def clean(svg: str, colour: bool) -> str:
    svg = re.sub(r"<!--.*?-->", "", svg, flags=re.S)
    svg = re.sub(r"<title>.*?</title>", "", svg, flags=re.S)
    svg = re.sub(r'\s(width|height)="\d+"', "", svg, count=2)
    if colour:
        svg = svg.replace('fill="#FFFFFF"', 'fill="currentColor"')
        svg = svg.replace(
            "<svg ", '<svg preserveAspectRatio="none" aria-hidden="true" focusable="false" ', 1
        )
    else:
        svg = svg.replace("<svg ", '<svg aria-hidden="true" focusable="false" ', 1)
    return re.sub(r">\s+<", "><", svg.strip())


def build(page: str) -> None:
    t = (HERE / page.replace(".html", ".src.html")).read_text(encoding="utf-8")
    t = t.replace("<!-- inline:css -->", b4.css(FACES), 1)
    t = re.sub(
        r"<!-- text:([\w./-]+) -->",
        lambda m: html.escape((HERE / m.group(1)).read_text(encoding="utf-8").rstrip()),
        t,
    )
    t = t.replace(
        "<!-- dumps -->",
        "\n".join(
            f'<pre tabindex="0">{html.escape((HERE / "ascii" / f"{n}.txt").read_text(encoding="utf-8").rstrip())}</pre>'
            for n in NAMES
            if (HERE / "ascii" / f"{n}.txt").exists()
        ),
    )
    t = re.sub(
        r'<img([^>]*?) data-src="([^"]+)"',
        lambda m: f'<img{m.group(1)} src="{b4.png(m.group(2))}"',
        t,
    )
    if "/*SYMS*/" in t:
        syms = {n: clean((SYM / f"{n}.svg").read_text(encoding="utf-8"), True) for n in NAMES}
        marks = {
            k: clean((SYM / f"mark-{k}.svg").read_text(encoding="utf-8"), True)
            for k in ("tick", "warn")
        }
        t = t.replace("/*SYMS*/{}", json.dumps(syms), 1).replace(
            "/*MARKS*/{}", json.dumps(marks), 1
        )
        t = re.sub(
            r"<!-- star:(\d+) -->",
            lambda m: clean((SYM / f"star-{m.group(1)}.svg").read_text(encoding="utf-8"), False),
            t,
        )
        grain = (
            "data:image/png;base64,"
            + base64.b64encode((HERE / "proof" / "grain.png").read_bytes()).decode()
        )
        t = t.replace("url(GRAIN)", f"url({grain})")
        print(f"   mock: {len(syms)} symbols, 2 marks, star 24 + 16, grain {len(grain)} chars")
    (HERE / page).write_text(t, encoding="utf-8")
    left = re.findall(r'(?<![-\w])(?:href|src)="(?![#d])(?!data:)[^"]+"', t)
    print(
        f"{page}: {(HERE / page).stat().st_size / 1e6:.2f} MB, external refs left: {left or 'none'}"
    )


for p in ("symbol-sheet.html", "icon-sheet.html", "mock.html"):
    build(p)
