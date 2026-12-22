"""Makes check_symbols_v4b.py as a new-named copy of check_symbols_v4.py with the Stage B rule changes.

Changes (owner decision 3, Stage B):
- coverage floor 8% for the 96x192 footprint (15% elsewhere), stated in the output;
- an inner subpath only counts as a cut when its centroid lies inside the outer subpath of the same path
  (v4 counted every later subpath as a cut, so a second chatter fleck in the same path read as a 3.78 cut);
- cut width checked against brief §5 (1.75 to 3.5 at the thick end), openings over 8 units reported apart,
  cut count checked against 2 to 6;
- writes symbols-check-v4b.txt (the Stage A report is left as it was).
Run once: uv run --no-project python <v4>/make_check_v4b.py
"""

from pathlib import Path

V4 = Path(__file__).resolve().parent
src = (V4 / "check_symbols_v4.py").read_text(encoding="utf-8")


def swap(old: str, new: str) -> None:
    global src
    assert src.count(old) == 1, old
    src = src.replace(old, new)


swap(
    "check_symbols_v4.py [names...]\nWrites: <v4>/symbols-check.txt",
    "check_symbols_v4b.py [names...]\nWrites: <v4>/symbols-check-v4b.txt",
)
swap(
    '"""Symbol checks for visual v4 (brief §5).',
    '"""Symbol checks for visual v4, Stage B copy of check_symbols_v4.py (brief §5 plus owner decision 3).',
)
swap(
    "def longest(poly):",
    "def inside(pt, poly):\n"
    "    x, y = pt\n"
    "    hit = False\n"
    "    for i in range(len(poly)):\n"
    "        (x1, y1), (x2, y2) = poly[i - 1], poly[i]\n"
    "        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):\n"
    "            hit = not hit\n"
    "    return hit\n\n\n"
    "def centroid(poly):\n"
    "    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))\n\n\n"
    "def longest(poly):",
)
swap(
    'log("# check_symbols_v4: brief §5 checks. Thresholds: coverage 15-55%, mirror >= 0.15, pair <= 0.6, erosion <= 60%")',
    'log("# check_symbols_v4b: brief §5 checks. Thresholds: coverage 15-55% (8-55% for 96x192: owner decision, '
    "thin weapons are correct), mirror >= 0.15, pair <= 0.6, erosion <= 60%, cuts 2-6 per symbol, "
    'cut thick end 1.75-3.5 units (openings > 8 units listed apart)")',
)
swap(
    "            for s in subs[1:]:\n                cut_w.append(2 * area(s) / longest(s))",
    "            for s in subs[1:]:\n"
    "                if inside(centroid(s), subs[0]):\n"
    "                    cut_w.append(2 * area(s) / longest(s))",
)
swap(
    """        log("   inner subpaths (cuts/holes), width estimate 2*area/length in units: "
            + (", ".join(f"{w:.2f}" for w in cut_w) or "none"))""",
    """        openings = [w for w in cut_w if w > 8]
        cuts = [w for w in cut_w if w <= 8]
        bad_cut = [w for w in cuts if not 1.75 <= w <= 3.5]
        log("   cuts (subpaths inside their mass), thick-end estimate 2*area/length in units: "
            + (", ".join(f"{w:.2f}" for w in cuts) or "none")
            + (f"; openings: {', '.join(f'{w:.2f}' for w in openings)}" if openings else "")
            + f"; count {len(cuts)} (2-6)"
            + (f"  FLAG cut width {', '.join(f'{w:.2f}' for w in bad_cut)}" if bad_cut else "")
            + ("" if 2 <= len(cuts) <= 6 else "  FLAG cut count"))
        if bad_cut or not 2 <= len(cuts) <= 6:
            flags.append(f"{name}: cuts")""",
)
swap(
    """            + ("" if 15 <= cov <= 55 else "  FLAG") + ("" if shade_px / ink <= 0.25 else "  FLAG shade"))
        if not 15 <= cov <= 55 or shade_px / ink > 0.25:""",
    """            + f"; floor {floor}%"
            + ("" if floor <= cov <= 55 else "  FLAG") + ("" if shade_px / ink <= 0.25 else "  FLAG shade"))
        if not floor <= cov <= 55 or shade_px / ink > 0.25:""",
)
swap(
    "        cov = 100 * ink / tot\n",
    "        cov = 100 * ink / tot\n        floor = 8 if (W, H) == (96, 192) else 15\n",
)
swap('(V4 / "symbols-check.txt")', '(V4 / "symbols-check-v4b.txt")')
(V4 / "check_symbols_v4b.py").write_text(src, encoding="utf-8")
print("wrote check_symbols_v4b.py", len(src.splitlines()), "lines")
