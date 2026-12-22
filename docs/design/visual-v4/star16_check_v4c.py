"""16 px star render check (v4c, owner switch to the thin whole-pixel rim, inner/outer 0.268).

Renders each 16 px drawing with QSvgRenderer (as the app will) at 16 and 20 px on transparent ARGB32 and measures:
- per point (60 degree sector around the centre): lit pixels (EMBER/CRIMSON or IRON/IRON_DIM, alpha >= 128),
  ink (sum of alpha / 255), reach (largest centre distance of a lit pixel and of any opaque pixel);
- break-up: 4-connected and 8-connected components of lit pixels (1 = the star is one piece of colour);
- pierce: the four centre pixels' class and the ring of 12 pixels around them (pierce reads when the centre is PIT
  and the ring is lit), plus the luminance contrast centre vs ring.
The previous 0.465 rim is measured the same way for comparison (in memory only, no file written).
Run: cd C:/Development/poe-coach && QT_QPA_PLATFORM=offscreen uv run python <this file>
Writes: <v4>/star16-check-v4c.txt
"""

import math
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

HERE = Path(__file__).resolve().parent
SYM = HERE / "symbols"
app = QGuiApplication.instance() or QGuiApplication(sys.argv)
FILLS = {
    "PIT": "#060708",
    "EMBER": "#E8742C",
    "CRIMSON": "#C9353F",
    "IRON": "#7F766D",
    "IRON_DIM": "#3A3836",
}
NEW_RIM = "M8 0 L9 6 L15 4 L10 8 L15 12 L9 10 L8 16 L7 10 L1 12 L6 8 L1 4 L7 6 Z"
OLD_RIM = "M8 0 L10 5 L15 4 L12 8 L15 12 L10 11 L8 16 L6 11 L1 12 L4 8 L1 4 L6 5 Z"
out: list[str] = []


def log(s: str = "") -> None:
    print(s)
    out.append(s)


def render(svg: bytes, s: int) -> QImage:
    img = QImage(s, s, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg)).render(p, QRectF(0, 0, s, s))
    p.end()
    return img


def cls(c: QColor) -> str:
    if c.alpha() < 128:
        return "-"
    # un-premultiplied colour, nearest token
    return min(
        FILLS,
        key=lambda k: sum(
            (a - b) ** 2
            for a, b in zip((c.red(), c.green(), c.blue()), QColor(FILLS[k]).getRgb()[:3])
        ),
    )


def lum(c: QColor) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(c.red()) + 0.7152 * ch(c.green()) + 0.0722 * ch(c.blue())


def components(cells: set, eight: bool) -> int:
    seen, n = set(), 0
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1)] + (
        [(1, 1), (1, -1), (-1, 1), (-1, -1)] if eight else []
    )
    for start in cells:
        if start in seen:
            continue
        n += 1
        stack = [start]
        seen.add(start)
        while stack:
            x, y = stack.pop()
            for dx, dy in steps:
                q = (x + dx, y + dy)
                if q in cells and q not in seen:
                    seen.add(q)
                    stack.append(q)
    return n


def measure(name: str, svg: bytes, s: int) -> None:
    img = render(svg, s)
    c = s / 2
    grid = [[img.pixelColor(x, y) for x in range(s)] for y in range(s)]
    kinds = [[cls(grid[y][x]) for x in range(s)] for y in range(s)]
    lit = {(x, y) for y in range(s) for x in range(s) if kinds[y][x] not in ("-", "PIT")}
    pts = []
    for k in range(6):
        cnt = ink = 0
        reach_lit = reach_any = 0.0
        tip_alpha = 0
        for y in range(s):
            for x in range(s):
                px, py = x + 0.5 - c, y + 0.5 - c
                if px == 0 and py == 0:
                    continue
                a = math.degrees(math.atan2(px, -py)) % 360
                if min(abs(a - 60 * k), 360 - abs(a - 60 * k)) > 30:
                    continue
                d = math.hypot(px, py)
                ink += grid[y][x].alpha() / 255
                if d > 0.7 * c:
                    tip_alpha = max(tip_alpha, grid[y][x].alpha())
                if kinds[y][x] != "-":
                    reach_any = max(reach_any, d)
                if (x, y) in lit:
                    cnt += 1
                    reach_lit = max(reach_lit, d)
        pts.append((cnt, ink, reach_lit, reach_any, tip_alpha))
    lo, hi = int(c) - 1, int(c)  # the two centre columns / rows
    centre = [kinds[y][x] for y in (lo, hi) for x in (lo, hi)]
    ring = [
        (x, y)
        for y in range(lo - 1, hi + 2)
        for x in range(lo - 1, hi + 2)
        if not (lo <= x <= hi and lo <= y <= hi)
    ]
    ring_k = [kinds[y][x] for x, y in ring]
    cl = sum(lum(grid[y][x]) for y in (lo, hi) for x in (lo, hi)) / 4
    rl = sum(lum(grid[y][x]) for x, y in ring) / len(ring)
    pierce = all(k == "PIT" for k in centre) and all(k not in ("-", "PIT") for k in ring_k)
    log(
        f"{name} @{s}px: lit px per point {[p[0] for p in pts]} (min/max {min(p[0] for p in pts) / max(1, max(p[0] for p in pts)):.2f}); "
        f"ink per point {[round(p[1], 1) for p in pts]}; lit reach {[round(p[2], 1) for p in pts]}; opaque reach {[round(p[3], 1) for p in pts]} "
        f"of {c:g} ({max(p[3] for p in pts) / c:.0%}); outer tip (r > {0.7 * c:.1f}) max alpha {[p[4] for p in pts]}"
    )
    log(
        f"   lit components 4-conn {components(lit, False)}, 8-conn {components(lit, True)}; lit px {len(lit)}, "
        f"PIT px {sum(r.count('PIT') for r in kinds)}; centre {centre}; ring lit {sum(k not in ('-', 'PIT') for k in ring_k)}/12 "
        f"-> pierce {'SHOWS' if pierce else 'DOES NOT SHOW'} (ring/centre luminance {(rl + 0.05) / (cl + 0.05):.2f}:1)"
    )
    for y in range(s):
        log(
            "   "
            + "".join(
                {"-": ".", "PIT": "#", "EMBER": "e", "CRIMSON": "c", "IRON": "i", "IRON_DIM": "d"}[
                    k
                ]
                for k in kinds[y]
            )
        )


log(
    "# 16 px star render check (v4c, owner: thin points, inner/outer 0.268). Map: . empty  # PIT  e EMBER  c CRIMSON  i IRON  d IRON_DIM"
)
for stem in ("star-16", "star-paused-16", "star-core-16"):
    raw = (SYM / f"{stem}.svg").read_bytes()
    log(f"\n## {stem}.svg (rim {'NEW 0.268' if NEW_RIM.encode() in raw else 'NOT the 0.268 rim'})")
    for s in (16, 20):
        measure(stem, raw, s)
log("\n## reference: star-16.svg with the previous 0.465 rim (in memory)")
ref = (SYM / "star-16.svg").read_bytes().replace(NEW_RIM.encode(), OLD_RIM.encode())
for s in (16, 20):
    measure("star-16 @0.465", ref, s)
(HERE / "star16-check-v4c.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
