"""Qt font specimen (brief §4): the same crop (name plate, one stats block, one tooltip) in three settings,
rendered by Qt on QT_QPA_PLATFORM=windows, plus the lnum/tnum probe (widths of "1111" and "0000").

A. Vollkorn alone.  B. Vollkorn small caps (Vollkorn SC) for names and headings, Fira Sans for body and numbers.
C. Junicode 2 alone.

Run: cd C:/Development/poe-coach && QT_QPA_PLATFORM=windows uv run python <v4>/qt_fonts_v4.py
Writes: <v4>/qt-fonts.png and <v4>/qt-fonts-report.txt
"""

import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontInfo,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPainter,
    QPolygonF,
)

V4 = Path(__file__).resolve().parent
sys.path.insert(0, str(V4))
from contrast_v4 import T  # noqa: E402

FONTS = V4 / "fonts"
out: list[str] = []


def log(s: str = "") -> None:
    print(s)
    out.append(s)


def q(tok: str) -> QColor:
    return QColor(T.get(tok, tok))


# sample data and strings: brief sample data, v3 spec §4 and §7 (pictographs removed); two mod lines are added sample data
PLATE_NAME = "Vesperine"
PLATE_SUB = "Lich (Witch) · Level 51"
HEAD = "Defences and damage"
ASIDE = "Checked by Path of Building"
BIG = [("Essence Drain DPS", "18,420"), ("Effective HP", "4,380")]
LEDGER = [
    ("Life", "812", "LIFE"),
    ("Energy shield", "1,964", "ES"),
    ("Mana", "1,105", None),
    ("Spirit", "100", None),
]
TIP_NAME, TIP_BASE, TIP_META = "Grim Halo", "Wicker Tiara", "Helmet · Rare · Captured 2 h ago"
TIP_MODS = ["+41 to maximum Energy Shield", "+18% to Lightning Resistance"]
GUIDE_HEAD, GUIDE_LINE, TIP_FOOT = "Your guide", "2 of 3 guide mods", "Click or press Enter to pin"
# plate bottom edge: (x fraction, px up from the bottom), static, 0 to 3 px
CUT = [
    (0, 1),
    (0.06, 2.5),
    (0.13, 0.5),
    (0.21, 2),
    (0.27, 3),
    (0.36, 1),
    (0.44, 0),
    (0.52, 2),
    (0.61, 1.5),
    (0.67, 3),
    (0.75, 0.5),
    (0.83, 2),
    (0.9, 1),
    (0.96, 2.5),
    (1, 0),
]

FILES = {
    "vk400": "Vollkorn-Regular.ttf",
    "vk600": "Vollkorn-SemiBold.ttf",
    "vksc600": "VollkornSC-SemiBold.ttf",
    "fs400": "FiraSans-Regular.ttf",
    "fs600": "FiraSans-SemiBold.ttf",
    "jc400": "Junicode-Regular.ttf",
    "jc600": "Junicode-SemiBold.ttf",
}
WEIGHT = {
    "vk400": 400,
    "vk600": 600,
    "vksc600": 600,
    "fs400": 400,
    "fs600": 600,
    "jc400": 400,
    "jc600": 600,
}
FAM: dict[str, str] = {}


def font(key: str, px: float, smcp: bool = False, track: float = 0.0) -> QFont:
    f = QFont()
    f.setFamilies([FAM[key]])
    f.setWeight(QFont.Weight(WEIGHT[key]))
    f.setPixelSize(round(px)) if float(px).is_integer() else f.setPointSizeF(px * 0.75)
    f.setFeature(QFont.Tag("lnum"), 1)
    f.setFeature(QFont.Tag("tnum"), 1)
    f.setFeature(QFont.Tag("kern"), 1)
    if smcp:
        f.setFeature(QFont.Tag("smcp"), 1)
    if track:
        f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + track * 100)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


SETTINGS = {
    "A. Vollkorn": dict(
        name=("vk600", False),
        head=("vk600", True),
        text=("vk400", False),
        num=("vk600", False),
        tipname=("vk600", True),
    ),
    "B. Vollkorn SC + Fira Sans": dict(
        name=("vk600", False),
        head=("vksc600", False),
        text=("fs400", False),
        num=("fs600", False),
        tipname=("vksc600", False),
    ),
    "C. Junicode": dict(
        name=("jc600", False),
        head=("jc600", True),
        text=("jc400", False),
        num=("jc600", False),
        tipname=("jc600", True),
    ),
}

CW = 372


def text(
    p: QPainter, f: QFont, colour: str, r: QRectF, s: str, align=Qt.AlignmentFlag.AlignLeft
) -> float:
    p.setFont(f)
    p.setPen(q(colour))
    p.drawText(r, align | Qt.AlignmentFlag.AlignVCenter, s)
    return QFontMetricsF(f).horizontalAdvance(s)


def gouge(p: QPainter, x0: float, x1: float, y: float, colour: str, both: bool) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(q(colour))
    if both:  # thickest at 38%, a point at each end
        xm = x0 + (x1 - x0) * 0.38
        pts = [(x0, y), (xm, y - 0.75), (x1, y), (xm, y + 0.75)]
    else:  # 1.5 px beside the title, tapering to a point
        pts = [(x0, y - 0.75), (x1, y), (x0, y + 0.75)]
    p.drawPolygon(QPolygonF([QPointF(a, b) for a, b in pts]))


def crop(p: QPainter, x0: float, y0: float, s: dict) -> float:
    k = s
    y = y0
    # 1. name plate (the one OXBLOOD mass), hand-cut bottom edge
    ph = 78
    pts = [QPointF(x0, y), QPointF(x0 + CW, y)] + [
        QPointF(x0 + CW * fx, y + ph - dy) for fx, dy in reversed(CUT)
    ]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(q("OXBLOOD"))
    p.drawPolygon(QPolygonF(pts))
    text(p, font(k["name"][0], 28), "BONE", QRectF(x0 + 14, y + 8, CW - 28, 32), PLATE_NAME)
    text(p, font(k["text"][0], 14), "BONE_2", QRectF(x0 + 14, y + 42, CW - 28, 20), PLATE_SUB)
    y += ph + 4
    # 2. stats block: BLOCK stone, 1 px EDGE_LIGHT top and left
    bh = 12 + 22 + 8 + 52 + 10 + 4 * 26 + 12
    p.fillRect(QRectF(x0, y, CW, bh), q("BLOCK"))
    p.fillRect(QRectF(x0, y, CW, 1), q("EDGE_LIGHT"))
    p.fillRect(QRectF(x0, y, 1, bh), q("EDGE_LIGHT"))
    yy = y + 12
    hf = font(k["head"][0], 16, smcp=k["head"][1], track=0.05)
    tw = text(p, hf, "BONE", QRectF(x0 + 14, yy, CW, 22), HEAD)
    af = font(k["text"][0], 12.5)
    aw = QFontMetricsF(af).horizontalAdvance(ASIDE)
    text(p, af, "BONE_3", QRectF(x0 + 14, yy, CW - 28, 22), ASIDE, Qt.AlignmentFlag.AlignRight)
    gouge(p, x0 + 14 + tw + 8, x0 + CW - 14 - aw - 10, yy + 11, "IRON", both=False)
    yy += 22 + 8
    for i, (lab, val) in enumerate(BIG):
        cx = x0 + 14 + i * (CW - 28) / 2
        text(p, font(k["text"][0], 14), "BONE_2", QRectF(cx, yy, (CW - 28) / 2, 20), lab)
        text(p, font(k["num"][0], 30), "BONE", QRectF(cx, yy + 20, (CW - 28) / 2, 32), val)
    yy += 52 + 10
    for i, (lab, val, tok) in enumerate(LEDGER):
        if tok:
            p.fillRect(QRectF(x0 + 14, yy + 10, 6, 6), q(tok))
        text(p, font(k["text"][0], 14), "BONE_2", QRectF(x0 + 28, yy, CW, 26), lab)
        text(
            p,
            font(k["num"][0], 16),
            "BONE",
            QRectF(x0 + 14, yy, CW - 28, 26),
            val,
            Qt.AlignmentFlag.AlignRight,
        )
        if i < len(LEDGER) - 1:
            p.fillRect(QRectF(x0 + 14, yy + 25, CW - 28, 1), q("IRON_DIM"))
        yy += 26
    y += bh + 4
    # 3. tooltip on a GROUND tray: 3 px PIT outline, rare frame (double square), PIT body
    th = 12 + 24 + 20 + 18 + 8 + 2 + 8 + 40 + 8 + 2 + 8 + 22 + 20 + 8 + 2 + 8 + 18 + 12
    tray = th + 24
    p.fillRect(QRectF(x0, y, CW, tray), q("GROUND"))
    tx, ty, tw_ = x0 + (CW - 316) / 2, y + 12, 316
    p.fillRect(QRectF(tx - 3, ty - 3, tw_ + 6, th + 6), q("PIT"))
    p.fillRect(QRectF(tx, ty, tw_, th), q("R_RARE"))
    p.fillRect(QRectF(tx + 1, ty + 1, tw_ - 2, th - 2), q("PIT"))
    p.fillRect(QRectF(tx + 3, ty + 3, tw_ - 6, th - 6), q("R_RARE"))
    p.fillRect(QRectF(tx + 4, ty + 4, tw_ - 8, th - 8), q("PIT"))
    c = Qt.AlignmentFlag.AlignHCenter
    yy = ty + 12
    text(
        p,
        font(k["tipname"][0], 19, smcp=k["tipname"][1], track=0.05),
        "R_RARE",
        QRectF(tx, yy, tw_, 24),
        TIP_NAME,
        c,
    )
    yy += 24
    text(p, font(k["text"][0], 14), "R_RARE", QRectF(tx, yy, tw_, 20), TIP_BASE, c)
    yy += 20
    text(p, font(k["text"][0], 12.5), "BONE_2", QRectF(tx, yy, tw_, 18), TIP_META, c)
    yy += 18 + 8
    gouge(p, tx + 24, tx + tw_ - 24, yy + 1, "R_RARE", both=True)
    yy += 2 + 8
    for m in TIP_MODS:
        text(p, font(k["text"][0], 14), "R_MAGIC", QRectF(tx, yy, tw_, 20), m, c)
        yy += 20
    yy += 8
    gouge(p, tx + 24, tx + tw_ - 24, yy + 1, "R_RARE", both=True)
    yy += 2 + 8
    text(
        p,
        font(k["head"][0], 16, smcp=k["head"][1], track=0.05),
        "BONE",
        QRectF(tx, yy, tw_, 22),
        GUIDE_HEAD,
        c,
    )
    yy += 22
    text(p, font(k["text"][0], 14), "BONE_2", QRectF(tx, yy, tw_, 20), GUIDE_LINE, c)
    yy += 20 + 8
    gouge(p, tx + 24, tx + tw_ - 24, yy + 1, "R_RARE", both=True)
    yy += 2 + 8
    text(p, font(k["text"][0], 12.5), "BONE_3", QRectF(tx, yy, tw_, 18), TIP_FOOT, c)
    return y + tray - y0


def main() -> int:
    app = QGuiApplication(sys.argv[:1])
    log(f"# qt_fonts_v4: Qt {sys.modules['PySide6'].__version__}, platform {app.platformName()}")
    for key, fn in FILES.items():
        fid = QFontDatabase.addApplicationFont(str(FONTS / fn))
        fams = QFontDatabase.applicationFontFamilies(fid)
        FAM[key] = fams[0] if fams else "?"
        log(f"{fn}: id {fid}, families {fams}, styles {QFontDatabase.styles(FAM[key])}")
    log("\n## resolved fonts (QFontInfo)")
    for key in FILES:
        f = font(key, 16)
        i = QFontInfo(f)
        log(
            f"{key}: asked {FAM[key]} {WEIGHT[key]} -> got {i.family()} / {i.styleName()} / weight {i.weight()}"
        )
    log("\n## figures: widths in px at 16 px (default -> with lnum+tnum)")
    for key in FILES:
        base = QFont()
        base.setFamilies([FAM[key]])
        base.setWeight(QFont.Weight(WEIGHT[key]))
        base.setPixelSize(16)
        f = font(key, 16)
        d = [QFontMetricsF(base).horizontalAdvance(s) for s in ("1111", "0000")]
        t = [QFontMetricsF(f).horizontalAdvance(s) for s in ("1111", "0000")]
        log(
            f"{key}: default 1111={d[0]:.2f} 0000={d[1]:.2f} | tnum 1111={t[0]:.2f} 0000={t[1]:.2f} "
            f"-> {'TABULAR' if abs(t[0] - t[1]) < 0.01 else 'NOT tabular'}"
        )
    log(
        "\n## small caps: width of 'Grim Halo' at 19 px, plain -> smcp feature (differs = feature applied)"
    )
    for key in ("vk600", "jc600", "fs600"):
        a = QFontMetricsF(font(key, 19)).horizontalAdvance(TIP_NAME)
        b = QFontMetricsF(font(key, 19, smcp=True)).horizontalAdvance(TIP_NAME)
        log(f"{key}: {a:.2f} -> {b:.2f} {'(applied)' if abs(a - b) > 0.5 else '(NOT applied)'}")
    log(
        f"vksc600 (dedicated SC face): {QFontMetricsF(font('vksc600', 19)).horizontalAdvance(TIP_NAME):.2f}"
    )

    m, gap, head = 16, 16, 30
    W = 2 * m + 3 * CW + 2 * gap
    H = 760
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(q("PIT"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    used = 0.0
    for i, (label, s) in enumerate(SETTINGS.items()):
        x0 = m + i * (CW + gap)
        text(p, font(s["text"][0], 14), "BONE_2", QRectF(x0, m, CW, 20), label)
        used = crop(p, x0, m + head, s)
    p.end()
    img = img.copy(0, 0, W, int(m + head + used + m))
    img.save(str(V4 / "qt-fonts.png"))
    log(f"\nqt-fonts.png: {img.width()}x{img.height()}")
    (V4 / "qt-fonts-report.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
