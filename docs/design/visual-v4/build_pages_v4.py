"""Build the v4 Stage A pages as single self-contained files (open by double-click; no link, no fetch).

Based on visual-v3/build_pages.py. Reads proof.src.html and font-specimens.src.html and writes proof.html and
font-specimens.html with:
  - @font-face rules: OFL fonts subset to Latin, WOFF2, base64 data: URLs (layout features kept: smcp, lnum, tnum)
  - :root colour tokens generated from contrast_v4.py (the single source of the final values)
  - <img data-src="x.png"> turned into data: URLs
  - <!-- text:file --> replaced by the escaped text of that report file
  - <!-- crop:A|B|C --> replaced by the specimen crop (same markup, one class per setting)

Run: cd C:/Development/poe-coach && uv run --no-project --with fonttools --with brotli --with pillow python <this file>
"""

import base64
import html
import io
import re
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from contrast_v4 import T  # noqa: E402

FONTS = HERE / "fonts"
UNICODES = (
    list(range(0x20, 0x7F))
    + list(range(0xA0, 0x100))
    + [0x131, 0x152, 0x153, 0x2212]
    + list(range(0x2010, 0x2028))
    + [0x2026, 0x00B7]
)
FACES = {
    "proof.html": [
        ("Vollkorn", "Vollkorn-Regular.ttf", "400"),
        ("Vollkorn", "Vollkorn-SemiBold.ttf", "600"),
    ],
    "font-specimens.html": [
        ("Vollkorn", "Vollkorn-Regular.ttf", "400"),
        ("Vollkorn", "Vollkorn-Medium.ttf", "500"),
        ("Vollkorn", "Vollkorn-SemiBold.ttf", "600"),
        ("Vollkorn SC", "VollkornSC-SemiBold.ttf", "600"),
        ("Fira Sans", "FiraSans-Regular.ttf", "400"),
        ("Fira Sans", "FiraSans-SemiBold.ttf", "600"),
        ("Junicode", "Junicode-Regular.ttf", "400"),
        ("Junicode", "Junicode-SemiBold.ttf", "600"),
    ],
}
SETTINGS = {"A": "A. Vollkorn", "B": "B. Vollkorn SC + Fira Sans", "C": "C. Junicode"}
_cache: dict[str, bytes] = {}


def woff2(fn: str) -> bytes:
    if fn not in _cache:
        opts = subset.Options()
        opts.flavor = "woff2"
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.name_languages = ["*"]
        opts.notdef_outline = True
        font = TTFont(FONTS / fn)
        bold = bool(font["OS/2"].fsSelection & 0x20)
        font["head"].macStyle = (font["head"].macStyle & ~1) | (1 if bold else 0)
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=UNICODES)
        sub.subset(font)
        buf = io.BytesIO()
        font.flavor = "woff2"
        font.save(buf)
        _cache[fn] = buf.getvalue()
    return _cache[fn]


def css(faces) -> str:
    out = [
        "/* OFL 1.1 fonts (licences in fonts/), subset to Latin, WOFF2, embedded by build_pages_v4.py */"
    ]
    for fam, fn, w in faces:
        b64 = base64.b64encode(woff2(fn)).decode()
        out.append(
            f'@font-face {{ font-family: "{fam}"; font-style: normal; font-weight: {w}; font-display: block;'
            f' src: url(data:font/woff2;base64,{b64}) format("woff2"); }}'
        )
    toks = [f"  --{k}: {v};" for k, v in T.items() if re.fullmatch(r"[A-Z0-9_]+", k)]
    out.append(":root {\n" + "\n".join(toks) + "\n}")
    return "<style>\n" + "\n".join(out) + "\n</style>"


def png(name: str) -> str:
    raw = (HERE / name).read_bytes()
    if len(raw) > 1_500_000:
        im = Image.open(HERE / name)
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        raw = buf.getvalue()
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def crop(k: str) -> str:
    ledger = [
        ("Life", "812", "LIFE"),
        ("Energy shield", "1,964", "ES"),
        ("Mana", "1,105", None),
        ("Spirit", "100", None),
    ]
    pip = '<i style="background: var(--{})"></i>'
    rows = "".join(
        f"<div><dt>{pip.format(t) if t else ''}{lab}</dt><dd>{v}</dd></div>" for lab, v, t in ledger
    )
    return f"""<div class="col {k}">
 <div class="col-label">{SETTINGS[k]}</div>
 <div class="plate"><div class="name">Vesperine</div><div class="sub">Lich (Witch) · Level 51</div></div>
 <section class="block">
  <div class="bh"><h3 class="smcp">Defences and damage</h3><span class="rule"></span><span class="aside">Checked by Path of Building</span></div>
  <div class="big"><div><div class="l">Essence Drain DPS</div><div class="v">18,420</div></div><div><div class="l">Effective HP</div><div class="v">4,380</div></div></div>
  <dl class="ledger">{rows}</dl>
 </section>
 <div class="tray"><div class="tip">
  <div class="tn smcp">Grim Halo</div><div class="tb">Wicker Tiara</div><div class="tm">Helmet · Rare · Captured 2 h ago</div>
  <div class="gouge2"></div>
  <div class="mod">+41 to maximum Energy Shield</div><div class="mod">+18% to Lightning Resistance</div>
  <div class="gouge2"></div>
  <div class="gh smcp">Your guide</div><div class="gl">2 of 3 guide mods</div>
  <div class="gouge2"></div>
  <div class="tf">Click or press Enter to pin</div>
 </div></div>
</div>"""


for page, faces in FACES.items():
    src = HERE / page.replace(".html", ".src.html")
    t = src.read_text(encoding="utf-8")
    t = t.replace("<!-- inline:css -->", css(faces), 1)
    t = re.sub(r"<!-- crop:([ABC]) -->", lambda m: crop(m.group(1)), t)
    t = re.sub(
        r"<!-- text:([\w./-]+) -->",
        lambda m: html.escape((HERE / m.group(1)).read_text(encoding="utf-8").rstrip()),
        t,
    )
    t = re.sub(
        r'<img([^>]*?) data-src="([^"]+)"', lambda m: f'<img{m.group(1)} src="{png(m.group(2))}"', t
    )
    (HERE / page).write_text(t, encoding="utf-8")
    left = re.findall(r'(?<![-\w])(?:href|src)="(?![#d])(?!data:)[^"]+"', t)
    print(
        f"{page}: {(HERE / page).stat().st_size / 1e6:.2f} MB, external refs left: {left or 'none'}"
    )
for fn, data in _cache.items():
    print(
        f"   {fn:<28} {(FONTS / fn).stat().st_size // 1024:>5} KB ttf -> {len(data) // 1024:>4} KB woff2"
    )
