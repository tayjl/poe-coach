"""Qt renders for the Stage B sheets (brief §8 items 5 and 7). Assembles and renders the hand-written SVGs only.

- sheet/symbols-1x.png : all 25, each rarity, at rest and lit, 60 px cells (real size at 1180x760)
- sheet/symbols-2x.png : all 25, each rarity, at rest, 120 px cells (two times)
- sheet/squint.png     : all 25 as one-colour silhouettes, 24 px cell
- icon/star.png        : chosen star (pierced) + paused + alternate (EMBER core) at 16 20 24 32 48 64 256 on
                         dark, light and accent taskbars
- star checks          : whitelist, grid, six-fold sameness, inner/outer ratio, pixel census
Run: cd C:/Development/poe-coach && QT_QPA_PLATFORM=offscreen uv run python <v4>/sheets_qt_v4b.py
Writes the PNGs and <v4>/sheets-qt-report.txt
"""

import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QImage, QPainter

V4 = Path(__file__).resolve().parent
sys.path.insert(0, str(V4))
from contrast_v4 import T  # noqa: E402
from probe_qt_v4 import RARITIES, SYM, draw_slot, label_font, q, svg_image  # noqa: E402

SHEET = V4 / "sheet"
ICON = V4 / "icon"
SHEET.mkdir(exist_ok=True)
ICON.mkdir(exist_ok=True)
LINES = [
    [
        ("wand", 2, 4),
        ("staff", 2, 4),
        ("sceptre", 2, 4),
        ("focus", 2, 4),
        ("sword", 2, 4),
        ("dagger", 2, 4),
        ("mace", 2, 4),
    ],
    [
        ("quarterstaff", 2, 4),
        ("spear", 2, 4),
        ("bow", 2, 4),
        ("crossbow", 2, 4),
        ("quiver", 2, 4),
        ("shield", 2, 4),
        ("weapon", 2, 4),
    ],
    [("helmet", 2, 2), ("body", 2, 3), ("gloves", 2, 2), ("boots", 2, 2), ("belt", 2, 1)],
    [
        ("ring", 1, 1),
        ("amulet", 1, 1),
        ("charm", 1, 1),
        ("unknown", 1, 1),
        ("life-flask", 1, 2),
        ("mana-flask", 1, 2),
    ],
]
ALL = [s for line in LINES for s in line]
report: list[str] = []


def log(s: str = "") -> None:
    print(s)
    report.append(s)


def block_size(cell: float, gap: float) -> tuple[float, float]:
    w = max(sum(c * cell for _, c, _ in line) + gap * (len(line) - 1) for line in LINES)
    h = sum(max(r for _, _, r in line) * cell for line in LINES) + gap * (len(LINES) - 1)
    return w, h


def draw_block(
    p: QPainter, x0: float, y0: float, cell: float, gap: float, rar: str, lit: bool
) -> None:
    y = y0
    for line in LINES:
        x = x0
        lh = max(r for _, _, r in line) * cell
        for name, c, r in line:
            draw_slot(p, QRectF(x, y + lh - r * cell, c * cell, r * cell), name, rar, lit, 1)
            x += c * cell + gap
        y += lh + gap


def symbols_sheet(cell: float, lit_too: bool) -> QImage:
    m, gap, head, bgap = 24, 12, 30, 40
    bw, bh = block_size(cell, gap)
    cols = 2 if lit_too else 1
    W = int(2 * m + cols * bw + (cols - 1) * bgap)
    H = int(m + len(RARITIES) * (head + bh) + (len(RARITIES) - 1) * bgap + m)
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(q("GROUND"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    y = m
    for rar in RARITIES:
        for j in range(cols):
            x = m + j * (bw + bgap)
            p.setPen(q("BONE_2"))
            p.setFont(label_font(14))
            p.drawText(
                QRectF(x, y, bw, 22),
                Qt.AlignmentFlag.AlignLeft,
                rar.title() + (" · lit" if j else " · at rest"),
            )
            draw_block(p, x, y + head, cell, gap, rar, bool(j))
        y += head + bh + bgap
    p.end()
    return img


def squint() -> QImage:
    m, gap, cell = 16, 12, 24
    W = int(2 * m + sum(c * cell for _, c, _ in ALL) + gap * (len(ALL) - 1))
    H = 2 * m + 4 * cell
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(q("PIT"))
    p = QPainter(img)
    x = m
    for name, c, r in ALL:
        data = (
            (SYM / f"{name}.svg").read_bytes().replace(b'fill-opacity="0.5"', b'fill-opacity="1"')
        )
        sil = svg_image(data, c * cell, r * cell, q("BONE_2"))
        p.drawImage(QPointF(x, m + 4 * cell - r * cell), sil)
        x += c * cell + gap
    p.end()
    return img


STAR_ROWS = [
    ("chosen, pierced centre", "star"),
    ("paused", "star-paused"),
    ("alternate, EMBER core", "star-core"),
]
SIZES = [16, 20, 24, 32, 48, 64, 256]
BGS = [("dark taskbar", "#1C1C1C"), ("light taskbar", "#EEEEEE"), ("accent taskbar", "#2D4A6B")]


def star_file(stem: str, size: int) -> Path:
    draw = 16 if size <= 20 else 24 if size <= 24 else 32
    return SYM / f"{stem}-{draw}.svg"


def star_sheet() -> QImage:
    m, gap, pad = 16, 12, 12
    pw = sum(SIZES) + gap * (len(SIZES) - 1) + 2 * pad
    ph = 256 + 2 * pad
    W = 2 * m + len(BGS) * pw + (len(BGS) - 1) * gap
    H = 2 * m + len(STAR_ROWS) * ph + (len(STAR_ROWS) - 1) * gap
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(q("PIT"))
    p = QPainter(img)
    for ri, (_, stem) in enumerate(STAR_ROWS):
        y0 = m + ri * (ph + gap)
        for bi, (_, bg) in enumerate(BGS):
            x0 = m + bi * (pw + gap)
            p.fillRect(QRectF(x0, y0, pw, ph), QColor(bg))
            x = x0 + pad
            for s in SIZES:
                p.drawImage(
                    QPointF(x, y0 + pad + 256 - s), svg_image(star_file(stem, s).read_bytes(), s, s)
                )
                x += s + gap
    p.end()
    return img


def star_real(stem: str) -> QImage:
    """One row at real size per drawing (16, 24, 32) on the three taskbars, for 1:1 viewing."""
    m, gap = 8, 8
    W = 2 * m + len(BGS) * (16 + 24 + 32 + 4 * gap) + (len(BGS) - 1) * gap
    H = 2 * m + 32 + 2 * gap
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(q("PIT"))
    p = QPainter(img)
    x0 = m
    for _, bg in BGS:
        pw = 16 + 24 + 32 + 4 * gap
        p.fillRect(QRectF(x0, m, pw, 32 + 2 * gap), QColor(bg))
        x = x0 + gap
        for s in (16, 24, 32):
            p.drawImage(
                QPointF(x, m + gap + 32 - s), svg_image(star_file(stem, s).read_bytes(), s, s)
            )
            x += s + gap
        x0 += pw + gap
    p.end()
    return img


TOK = re.compile(r"[MLZ]|-?\d*\.?\d+")


def star_checks() -> None:
    log(
        "\n## star checks (owner decision 1: uniform six points; symmetry rule lifted for the star only)"
    )
    fills = {
        "PIT": T["PIT"],
        "EMBER": T["EMBER"],
        "CRIMSON": T["CRIMSON"],
        "OXBLOOD": T["OXBLOOD"],
        "IRON": T["IRON"],
        "IRON_DIM": T["IRON_DIM"],
    }
    for stem in ("star", "star-paused", "star-core"):
        for s in (16, 24, 32):
            f = SYM / f"{stem}-{s}.svg"
            text = f.read_text(encoding="utf-8")
            root = ET.fromstring(text)
            bad = [
                el.tag.split("}")[1]
                for el in root.iter()
                if el.tag.split("}")[1] not in ("svg", "title", "g", "path")
            ]
            for w in (
                "stroke",
                "transform",
                "<use",
                "<circle",
                "<ellipse",
                "<rect",
                "<line",
                "<polygon",
                "style",
            ):
                if w in text:
                    bad.append(w)
            nums = []
            first = None
            for el in root.iter():
                if el.tag.endswith("path"):
                    toks = TOK.findall(el.get("d"))
                    if any(t not in "MLZ" and not re.fullmatch(r"-?\d*\.?\d+", t) for t in toks):
                        bad.append("non M/L/Z command")
                    vals = [float(t) for t in toks if t not in "MLZ"]
                    nums += vals
                    if first is None:
                        first = list(zip(vals[0::2], vals[1::2]))
            grid = 1.0 if s == 16 else 0.5
            off = sum(1 for n in nums if abs(n / grid - round(n / grid)) > 1e-9)
            c = s / 2
            radii = [math.dist(pt, (c, c)) for pt in first]
            outer, inner = radii[0::2], radii[1::2]
            angs = [
                round(math.degrees(math.atan2(pt[0] - c, c - pt[1])) % 360, 1) for pt in first[0::2]
            ]
            img = svg_image(f.read_bytes(), s, s)
            counts = dict.fromkeys(fills, 0)
            for yy in range(s):
                for xx in range(s):
                    col = img.pixelColor(xx, yy)
                    if col.alpha() < 128:
                        continue
                    best = min(
                        fills,
                        key=lambda k: (
                            (col.red() - QColor(fills[k]).red()) ** 2
                            + (col.green() - QColor(fills[k]).green()) ** 2
                            + (col.blue() - QColor(fills[k]).blue()) ** 2
                        ),
                    )
                    counts[best] += 1
            centre = img.pixelColor(int(c), int(c))
            cname = min(
                fills,
                key=lambda k: (
                    (centre.red() - QColor(fills[k]).red()) ** 2
                    + (centre.green() - QColor(fills[k]).green()) ** 2
                    + (centre.blue() - QColor(fills[k]).blue()) ** 2
                ),
            )
            log(
                f"{f.name}: whitelist {'PASS' if not bad else 'FAIL ' + ','.join(bad)}; off {grid:g} grid {off}; "
                f"rim tips r {min(outer):.2f}-{max(outer):.2f}, valleys r {min(inner):.2f}-{max(inner):.2f}, "
                f"ratio {sum(inner) / len(inner) / (sum(outer) / len(outer)):.3f}; tip angles {angs}; "
                f"centre pixel {cname} (alpha {centre.alpha()}); px "
                + ", ".join(f"{k} {v}" for k, v in counts.items() if v)
            )


def marks() -> None:
    """The two guide marks (brief §7 slot table): BONE on a 17 px PIT pip at real size, and at 64 px."""
    log("\n## guide marks")
    m, gap = 12, 16
    img = QImage(
        2 * m + 2 * (17 + 64) + 3 * gap, 2 * m + 64, QImage.Format.Format_ARGB32_Premultiplied
    )
    img.fill(q("BLOCK"))
    p = QPainter(img)
    x = m
    for name in ("mark-tick", "mark-warn"):
        f = SYM / f"{name}.svg"
        text = f.read_text(encoding="utf-8")
        root = ET.fromstring(text)
        bad = [
            el.tag.split("}")[1]
            for el in root.iter()
            if el.tag.split("}")[1] not in ("svg", "title", "g", "path")
        ]
        bad += [w for w in ("stroke", "transform") if w in text]
        nums = [
            float(t)
            for el in root.iter()
            if el.tag.endswith("path")
            for t in TOK.findall(el.get("d"))
            if t not in "MLZ"
        ]
        off = sum(1 for n in nums if abs(n * 2 - round(n * 2)) > 1e-9)
        p.fillRect(QRectF(x, m + 64 - 17, 17, 17), q("PIT"))
        p.drawImage(QPointF(x + 0.5, m + 64 - 16.5), svg_image(f.read_bytes(), 16, 16, q("BONE")))
        p.drawImage(QPointF(x + 17 + gap, m), svg_image(f.read_bytes(), 64, 64, q("BONE")))
        x += 17 + 64 + 2 * gap
        log(
            f"{f.name}: whitelist {'PASS' if not bad else 'FAIL ' + ','.join(bad)}; vertices {len(nums) // 2}; off 0.5 grid {off}"
        )
    p.end()
    img.save(str(SHEET / "marks.png"))
    log(f"sheet/marks.png: {img.width()}x{img.height()}")


def main() -> int:
    QGuiApplication(sys.argv[:1])
    QFontDatabase.addApplicationFont(str(V4 / "fonts" / "Vollkorn-Regular.ttf"))
    log(f"# sheets_qt_v4b (platform {QGuiApplication.platformName()})")
    for name, img in (
        ("symbols-1x.png", symbols_sheet(60, True)),
        ("symbols-2x.png", symbols_sheet(120, False)),
        ("squint.png", squint()),
    ):
        img.save(str(SHEET / name))
        log(
            f"sheet/{name}: {img.width()}x{img.height()}, {(SHEET / name).stat().st_size // 1024} KB"
        )
    img = star_sheet()
    img.save(str(ICON / "star.png"))
    log(
        f"icon/star.png: {img.width()}x{img.height()} rows {[r for r, _ in STAR_ROWS]}; sizes {SIZES}"
    )
    for _, stem in STAR_ROWS:
        im = star_real(stem)
        im.save(str(ICON / f"{stem}-real.png"))
        log(f"icon/{stem}-real.png: {im.width()}x{im.height()}")
    star_checks()
    marks()
    (V4 / "sheets-qt-report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
