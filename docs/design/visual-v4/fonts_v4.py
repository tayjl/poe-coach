"""Font setup and feature report for visual v4 (brief §4).

Copies the Vollkorn files named in the brief from ../visual-v3/fonts/ (with the OFL), makes static
Regular/Medium/SemiBold instances of Vollkorn[wght] (the OFL header has no Reserved Font Name, checked
below), and reports for every candidate font: weight class, small caps (smcp/c2sc coverage of a-z),
figure features (lnum/tnum/onum/pnum) and the default advance widths of the digits 0 and 1.

Run: cd C:/Development/poe-coach && uv run --no-project --with fonttools python <v4>/fonts_v4.py
Writes: <v4>/fonts/*, <v4>/fonts-report.txt
"""

import shutil
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

V4 = Path(__file__).resolve().parent
V3F = V4.parent / "visual-v3" / "fonts"
OUT = V4 / "fonts"
lines: list[str] = []


def log(s: str = "") -> None:
    print(s)
    lines.append(s)


# 1. copy the Vollkorn files the brief names, licence first
for name in (
    "OFL-vollkorn.txt",
    "Vollkorn[wght].ttf",
    "VollkornSC-SemiBold.ttf",
    "VollkornSC-Bold.ttf",
):
    shutil.copyfile(V3F / name, OUT / name)
ofl = (OUT / "OFL-vollkorn.txt").read_text(encoding="utf-8", errors="replace")
head = ofl.split("This Font Software is licensed")[0]
log("Vollkorn OFL header: " + " ".join(head.split()))
log("Reserved Font Name in header: " + ("YES" if "Reserved Font Name" in head else "none"))

# 2. static instances (allowed: no RFN)
for wght, style in ((400, "Regular"), (500, "Medium"), (600, "SemiBold")):
    vf = TTFont(OUT / "Vollkorn[wght].ttf")
    inst = instancer.instantiateVariableFont(vf, {"wght": wght})
    nt = inst["name"]
    for rec in list(nt.names):
        if rec.nameID in (1, 2, 3, 4, 6, 16, 17, 25):
            nt.removeNames(nameID=rec.nameID)
    fam = "Vollkorn" if style == "Regular" else f"Vollkorn {style}"
    nt.setName(fam, 1, 3, 1, 0x409)
    nt.setName("Regular", 2, 3, 1, 0x409)
    nt.setName(f"Vollkorn {style}", 4, 3, 1, 0x409)
    nt.setName(f"Vollkorn-{style}", 6, 3, 1, 0x409)
    nt.setName(f"Vollkorn-{style}-v4-instance", 3, 3, 1, 0x409)
    nt.setName("Vollkorn", 16, 3, 1, 0x409)
    nt.setName(style, 17, 3, 1, 0x409)
    inst["OS/2"].usWeightClass = wght
    inst.save(OUT / f"Vollkorn-{style}.ttf")
    log(f"made fonts/Vollkorn-{style}.ttf (wght {wght})")

# 3. feature report
FONTS = [
    "Vollkorn-Regular.ttf",
    "Vollkorn-Medium.ttf",
    "Vollkorn-SemiBold.ttf",
    "VollkornSC-SemiBold.ttf",
    "VollkornSC-Bold.ttf",
    "FiraSans-Regular.ttf",
    "FiraSans-Medium.ttf",
    "FiraSans-SemiBold.ttf",
    "Junicode-Regular.ttf",
    "Junicode-Medium.ttf",
    "Junicode-SemiBold.ttf",
]


def smcp_cover(f: TTFont, tag: str) -> int:
    if "GSUB" not in f:
        return 0
    g = f["GSUB"].table
    cmap = f.getBestCmap()
    want = {cmap[ord(ch)] for ch in "abcdefghijklmnopqrstuvwxyz" if ord(ch) in cmap}
    if tag == "c2sc":
        want = {cmap[ord(ch)] for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if ord(ch) in cmap}
    got: set[str] = set()
    for fr in g.FeatureList.FeatureRecord:
        if fr.FeatureTag != tag:
            continue
        for li in fr.Feature.LookupListIndex:
            lk = g.LookupList.Lookup[li]
            for st in lk.SubTable:
                if lk.LookupType == 7:
                    st = st.ExtSubTable
                if hasattr(st, "mapping"):
                    got |= set(st.mapping) & want
    return len(got)


log()
log("font | wght | smcp a-z | c2sc A-Z | lnum tnum onum pnum | adv '0' '1' (default) | glyphs")
for fn in FONTS:
    p = OUT / fn
    if not p.exists():
        log(f"{fn}: MISSING")
        continue
    f = TTFont(p)
    tags = set()
    if "GSUB" in f:
        tags = {fr.FeatureTag for fr in f["GSUB"].table.FeatureList.FeatureRecord}
    cmap = f.getBestCmap()
    hm = f["hmtx"]
    a0 = hm[cmap[ord("0")]][0]
    a1 = hm[cmap[ord("1")]][0]
    figs = " ".join(("yes " if t in tags else "NO  ") for t in ("lnum", "tnum", "onum", "pnum"))
    log(
        f"{fn} | {f['OS/2'].usWeightClass} | {smcp_cover(f, 'smcp')}/26 | {smcp_cover(f, 'c2sc')}/26 | "
        f"{figs} | {a0} {a1} (upm {f['head'].unitsPerEm}) | {f['maxp'].numGlyphs}"
    )

log()
for lic in ("OFL-vollkorn.txt", "OFL-firasans.txt", "junicode-licence/OFL.txt"):
    t = (OUT / lic).read_text(encoding="utf-8", errors="replace")
    first = " ".join(t.split("This Font Software")[0].split())
    log(
        f"{lic}: {first} | OFL 1.1: {'SIL OPEN FONT LICENSE Version 1.1' in t} | RFN: {'Reserved Font Name' in t.split('PREAMBLE')[0]}"
    )

(V4 / "fonts-report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
