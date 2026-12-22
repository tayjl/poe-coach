"""Contrast check for the visual v4 tokens (WCAG 2.x relative luminance).

Copied from visual-v3/contrast_v3.py under a new name and re-pointed at the v4 brief §3 tokens.
Fixes for failing pairs change LIGHTNESS ONLY (HSL L, hue and saturation kept): see fix_lightness().

Run: python contrast_v4.py            (prints the report, exit code 1 if any pair fails)
     python contrast_v4.py --start    (the brief's starting values, before any fix)
"""

import colorsys
import sys
from pathlib import Path

START = {
    # stone = surfaces
    "PIT": "#060708",
    "GROUND": "#0D0E10",
    "BLOCK": "#15161A",
    "BLOCK_HI": "#1D1F24",
    "BLOCK_TOP": "#282A30",
    # iron = edges
    "EDGE_LIGHT": "#2E3036",
    "IRON_DIM": "#3A3836",
    "IRON": "#7F766D",
    # text
    "BONE": "#E4DBCB",
    "BONE_2": "#B9AE9E",
    "BONE_3": "#978D80",
    # blood and heat = signal
    "OXBLOOD": "#4E1018",
    "CRIMSON": "#C9353F",
    "COOLED": "#5A2414",
    "EMBER": "#E8742C",
    "MOLTEN": "#FFB866",
    # verdicts
    "GOOD": "#6CC489",
    "WARN": "#EBBE4E",
    "BAD": "#FF7B6E",
    # rarity, lit
    "R_NORMAL": "#D8D3CC",
    "R_MAGIC": "#8E9CFF",
    "R_RARE": "#F2E274",
    "R_UNIQUE": "#D38E58",
    # rarity, resting ink
    "I_NORMAL": "#8F8A82",
    "I_MAGIC": "#5F69B8",
    "I_RARE": "#A39847",
    "I_UNIQUE": "#A0683C",
    # elements, unchanged from src/poecoach/ui/theme.py
    "FIRE": "#F08A5D",
    "COLD": "#7CC2EA",
    "LIGHTNING": "#ECD866",
    "CHAOS": "#C990E6",
    "LIFE": "#E06C6C",
    "ES": "#8FB8F0",
}

# Lightness-only changes made after the first run (token: new hex). Filled in from the --start report.
FIXES: dict[str, str] = {}

T = dict(START)
if "--start" not in sys.argv:
    T.update(FIXES)

TASKBAR = {"dark taskbar": "#1C1C1C", "light taskbar": "#EEEEEE", "accent taskbar": "#2D4A6B"}


def lum(h: str) -> float:
    h = h.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def f(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def cr(a: str, b: str) -> float:
    x, y = sorted([lum(a), lum(b)], reverse=True)
    return (x + 0.05) / (y + 0.05)


def c(name: str) -> str:
    return T.get(name, TASKBAR.get(name, name))


def fix_lightness(hex_: str, against: str, need: float, lighter: bool = True) -> str:
    """Smallest HSL-lightness step (hue and saturation kept) that reaches `need` against `against`."""
    r, g, b = (int(hex_[i : i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    for step in range(0, 400):
        l2 = min(1.0, max(0.0, l + (step if lighter else -step) / 1000))
        rr, gg, bb = colorsys.hls_to_rgb(h, l2, s)
        out = "#{:02X}{:02X}{:02X}".format(round(rr * 255), round(gg * 255), round(bb * 255))
        if cr(out, against) >= need:
            return out
    return hex_


STONE = ["PIT", "GROUND", "BLOCK", "BLOCK_HI", "BLOCK_TOP"]
pairs: list[tuple[str, str, str, float]] = []
# text (4.5)
for fg in ("BONE", "BONE_2"):
    for bg in STONE:
        pairs.append((f"{fg} text", fg, bg, 4.5))
for bg in ("PIT", "GROUND", "BLOCK", "BLOCK_HI"):  # BONE_3 never on BLOCK_TOP (brief §3)
    pairs.append(("BONE_3 text", "BONE_3", bg, 4.5))
pairs += [
    ("name / primary button text on OXBLOOD", "BONE", "OXBLOOD", 4.5),
    ("plate sub line on OXBLOOD", "BONE_2", "OXBLOOD", 4.5),
]
for fg in ("GOOD", "WARN", "BAD"):
    for bg in ("PIT", "BLOCK", "BLOCK_HI"):
        pairs.append((f"{fg} verdict text", fg, bg, 4.5))
for fg in ("R_NORMAL", "R_MAGIC", "R_RARE", "R_UNIQUE"):
    pairs.append((f"{fg} tooltip name / mods text", fg, "PIT", 4.5))
    pairs.append((f"{fg} lit symbol + frame on hover well (UI)", fg, "BLOCK", 3.0))
    pairs.append((f"{fg} frame on PIT well (UI)", fg, "PIT", 3.0))
    pairs.append((f"{fg} frame vs GROUND tray (UI)", fg, "GROUND", 3.0))
for fg in ("I_NORMAL", "I_MAGIC", "I_RARE", "I_UNIQUE"):
    pairs.append((f"{fg} resting symbol on PIT well (UI)", fg, "PIT", 3.0))
for bg in STONE:
    pairs.append(("IRON meaningful edge (UI)", "IRON", bg, 3.0))
pairs += [
    ("EMBER selected-tab seam on GROUND (UI)", "EMBER", "GROUND", 3.0),
    ("EMBER hover edge on BLOCK_HI button (UI)", "EMBER", "BLOCK_HI", 3.0),
    ("EMBER hover edge vs BLOCK around it (UI)", "EMBER", "BLOCK", 3.0),
    ("EMBER capture frame on PIT (UI)", "EMBER", "PIT", 3.0),
    ("CRIMSON edge of primary button vs BLOCK (UI)", "CRIMSON", "BLOCK", 3.0),
]
for bg in ("PIT", "GROUND", "BLOCK", "BLOCK_HI", "OXBLOOD"):
    pairs.append(("MOLTEN focus ring (UI)", "MOLTEN", bg, 3.0))
for fg in ("FIRE", "COLD", "LIGHTNING", "CHAOS", "LIFE", "ES"):
    pairs.append((f"{fg} bar in PIT track (UI)", fg, "PIT", 3.0))
    pairs.append((f"{fg} 6 px pip on BLOCK (UI)", fg, "BLOCK", 3.0))
pairs += [
    ("BONE nail head (pinned) on BLOCK hover well (UI)", "BONE", "BLOCK", 3.0),
    ("BONE_3 unknown question mark on PIT (UI)", "BONE_3", "PIT", 3.0),
    ("BONE_2 cap tick in PIT track (UI)", "BONE_2", "PIT", 3.0),
    # star (graphical object): silhouette vs taskbars, facets vs each other
    ("star EMBER lit facet on dark taskbar", "EMBER", "dark taskbar", 3.0),
    ("star PIT rim on light taskbar", "PIT", "light taskbar", 3.0),
    ("star EMBER lit facet vs PIT rim", "EMBER", "PIT", 3.0),
    ("star paused IRON facet on dark taskbar", "IRON", "dark taskbar", 3.0),
    ("star PIT rim on accent taskbar (info)", "PIT", "accent taskbar", 1.0),
    ("star EMBER lit vs OXBLOOD shade facet (info)", "EMBER", "OXBLOOD", 1.0),
    ("star CRIMSON lit vs OXBLOOD shade facet (info)", "CRIMSON", "OXBLOOD", 1.0),
    ("star paused IRON vs IRON_DIM facet (info)", "IRON", "IRON_DIM", 1.0),
    # decor (kept LOW on purpose; never the only cue)
    ("decor EDGE_LIGHT block edge on BLOCK", "EDGE_LIGHT", "BLOCK", 1.0),
    ("decor IRON_DIM ledger rule on BLOCK", "IRON_DIM", "BLOCK", 1.0),
    ("decor IRON_DIM empty-slot frame + ghost on PIT", "IRON_DIM", "PIT", 1.0),
    ("decor COOLED seam at rest on GROUND", "COOLED", "GROUND", 1.0),
    (
        "seam: EMBER selected vs COOLED rest (info; also weight + text colour)",
        "EMBER",
        "COOLED",
        1.0,
    ),
    ("seam: IRON hover vs COOLED rest (info)", "IRON", "COOLED", 1.0),
    ("joint: PIT vs BLOCK (info)", "PIT", "BLOCK", 1.0),
    ("plate: OXBLOOD vs BLOCK (info)", "OXBLOOD", "BLOCK", 1.0),
    ("CRIMSON edge vs OXBLOOD fill (info)", "CRIMSON", "OXBLOOD", 1.0),
    (
        "focus vs hover: MOLTEN vs EMBER (info; ring 2 px outside, hover is the edge)",
        "MOLTEN",
        "EMBER",
        1.0,
    ),
    ("resting vs lit: I_RARE vs R_RARE (info: the flash)", "I_RARE", "R_RARE", 1.0),
]


def main() -> int:
    fails = 0
    out: list[str] = []
    label = "START (brief values)" if "--start" in sys.argv else "FINAL (after lightness fixes)"
    out.append(
        f"# contrast_v4.py, {label}. WCAG 2 ratio; need 4.5 text, 3.0 UI parts, 1.0 = decor/info only"
    )
    if not FIXES:
        out.append("# lightness fixes: none (every pair passes at the brief's starting values)")
    for name, new in FIXES.items():
        if "--start" not in sys.argv:
            out.append(f"# fix {name}: {START[name]} -> {new} (HSL lightness only)")
    for text, fg, bg, need in pairs:
        v = cr(c(fg), c(bg))
        ok = v >= need
        fails += not ok
        hint = ""
        if not ok:
            hint = f"   -> lighter {fg}: {fix_lightness(c(fg), c(bg), need)}"
        out.append(
            f"{'ok ' if ok else 'LOW'} {v:5.2f} (need {need}) {text}: {fg} {c(fg)} on {bg} {c(bg)}{hint}"
        )
    out.append(f"{len(pairs)} pairs, fails: {fails}")
    print("\n".join(out))
    if "--write" in sys.argv:
        (Path(__file__).resolve().parent / "contrast-report.txt").write_text(
            "\n".join(out) + "\n", encoding="utf-8"
        )
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
