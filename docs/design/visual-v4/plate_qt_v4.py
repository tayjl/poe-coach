"""Stage A plate.png (brief §8.3): the title strip with the seam, the name plate and one stats block, real size,
rendered by Qt on QT_QPA_PLATFORM=windows with setting A (Vollkorn). Also makes the §3 grain once
(proof/grain.png, 96x96) and measures its luminance swing.

Run: cd C:/Development/poe-coach && QT_QPA_PLATFORM=windows uv run python <v4>/plate_qt_v4.py
Writes: <v4>/proof/plate.png, <v4>/proof/grain.png, <v4>/plate-report.txt
"""

import random
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPolygonF,
)
from PySide6.QtSvg import QSvgRenderer

V4 = Path(__file__).resolve().parent
sys.path.insert(0, str(V4))
import qt_fonts_v4 as qf  # noqa: E402  (font(), text(), gouge(), CUT, FAM; same strings as the specimen)
from contrast_v4 import T, cr, lum  # noqa: E402

PROOF = V4 / "proof"
out: list[str] = []
W, STRIP, M, J, COL = 1180, 44, 8, 4, 372
TABS = ["Character", "Tree", "Guide", "Items", "Settings"]
STATUS = "Reading Client.txt"  # v3 §3 status string
STAGE = "Act 3"  # sample stage chip (the app shows the guide's stage label); added sample data


def log(s: str = "") -> None:
    print(s)
    out.append(s)


def q(tok: str) -> QColor:
    return QColor(T.get(tok, tok))


def grain() -> QImage:
    """White at alpha 0..6/255: fine per-pixel noise plus 6-px coarse noise, values clamped, seeded (made once)."""
    rnd = random.Random(1180760)
    coarse = [[rnd.random() for _ in range(17)] for _ in range(17)]
    img = QImage(96, 96, QImage.Format.Format_ARGB32)
    for y in range(96):
        for x in range(96):
            v = 0.55 * rnd.random() + 0.45 * coarse[y // 6][x // 6]
            a = max(0, min(6, round(v * 7 - 0.5)))
            img.setPixelColor(x, y, QColor(255, 255, 255, a))
    return img


def tile(p: QPainter, r: QRectF, g: QImage) -> None:
    p.save()
    p.setClipRect(r)
    y = 0
    while y < r.bottom():
        x = 0
        while x < r.right():
            p.drawImage(QPointF(x, y), g)
            x += 96
        y += 96
    p.restore()


def grain_swing(g: QImage) -> None:
    for tok in ("GROUND", "PIT"):
        base = QImage(96, 96, QImage.Format.Format_ARGB32)
        base.fill(q(tok))
        p = QPainter(base)
        p.drawImage(0, 0, g)
        p.end()
        ls = [lum(base.pixelColor(x, y).name()) for y in range(96) for x in range(96)]
        vs = [base.pixelColor(x, y).value() for y in range(96) for x in range(96)]
        log(
            f"grain on {tok} {T[tok]}: relative luminance {min(ls):.4f}..{max(ls):.4f}; HSV value {min(vs)}..{max(vs)} "
            f"of 255 = swing {(max(vs) - min(vs)) / 255 * 100:.2f}% (max 2.5%)"
        )


def star(p: QPainter, x: float, y: float) -> None:
    r = QSvgRenderer(QByteArray((V4 / "symbols" / "star-five-24.svg").read_bytes()))
    r.render(p, QRectF(x, y, 24, 24))


def strip(p: QPainter, g: QImage) -> None:
    p.fillRect(QRectF(0, 0, W, STRIP), q("GROUND"))
    tile(p, QRectF(0, 0, W, STRIP - 2), g)
    star(p, 13, 9)
    qf.text(
        p, qf.font("vk500", 16, smcp=True), "BONE_2", QRectF(52, 0, 200, STRIP - 2), "poe-coach"
    )
    fonts = [
        qf.font("vk600" if i == 0 else "vk500", 18, smcp=True, track=0.06) for i in range(len(TABS))
    ]
    widths = [QFontMetricsF(f).horizontalAdvance(t) for f, t in zip(fonts, TABS)]
    x = (W - (sum(widths) + 28 * (len(TABS) - 1))) / 2
    p.fillRect(QRectF(0, STRIP - 2, W, 2), q("COOLED"))
    for i, (f, t, w) in enumerate(zip(fonts, TABS, widths)):
        qf.text(p, f, "BONE" if i == 0 else "BONE_2", QRectF(x, 0, w + 2, STRIP - 2), t)
        if i == 0:
            p.fillRect(QRectF(x - 14, STRIP - 2, w + 28, 2), q("EMBER"))
            log(
                f"selected tab '{t}': word {w:.1f} px, ember seam {w + 28:.1f} px from x {x - 14:.1f}"
            )
        x += w + 28
    # window buttons 46x44, 10 px glyphs of 1 px lines in BONE_2
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    pen = QPen(q("BONE_2"), 1)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    bx = W - 3 * 46
    cx, cy = bx + 18, 17
    p.drawLine(cx, cy + 5, cx + 10, cy + 5)
    cx += 46
    p.drawRect(cx, cy, 9, 9)
    cx += 46
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.drawLine(QPointF(cx, cy), QPointF(cx + 10, cy + 10))
    p.drawLine(QPointF(cx + 10, cy), QPointF(cx, cy + 10))
    sf = qf.font("vk400", 13)
    sw = QFontMetricsF(sf).horizontalAdvance(STATUS)
    sx = bx - 16 - sw
    qf.text(p, sf, "BONE_2", QRectF(sx, 0, sw + 2, STRIP - 2), STATUS)
    p.fillRect(QRectF(sx - 12, (STRIP - 2) / 2 - 3, 6, 6), q("GOOD"))


def name_plate(p: QPainter, x0: float, y0: float) -> float:
    ph = 84
    pts = [QPointF(x0, y0), QPointF(x0 + COL, y0)] + [
        QPointF(x0 + COL * fx, y0 + ph - dy) for fx, dy in reversed(qf.CUT)
    ]
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(q("OXBLOOD"))
    p.drawPolygon(QPolygonF(pts))
    p.fillRect(QRectF(x0, y0, COL, 1), q("CRIMSON"))
    p.fillRect(QRectF(x0, y0, 1, ph - qf.CUT[0][1]), q("CRIMSON"))
    qf.text(p, qf.font("vk600", 28), "BONE", QRectF(x0 + 14, y0 + 10, COL - 28, 32), qf.PLATE_NAME)
    sf = qf.font("vk400", 14)
    sw = qf.text(p, sf, "BONE_2", QRectF(x0 + 14, y0 + 46, COL - 28, 22), qf.PLATE_SUB)
    cf = qf.font("vk400", 13)
    cw = QFontMetricsF(cf).horizontalAdvance(STAGE) + 16
    cr_ = QRectF(x0 + 14 + sw + 10, y0 + 46, cw, 22)
    p.fillRect(cr_, q("IRON_DIM"))
    p.fillRect(cr_.adjusted(1, 1, -1, -1), q("BLOCK_TOP"))
    qf.text(p, cf, "BONE", cr_, STAGE, Qt.AlignmentFlag.AlignHCenter)
    return ph


def stats_block(p: QPainter, x0: float, y0: float) -> float:
    pad = 14
    bh = 12 + 22 + 8 + 52 + 10 + 4 * 26 + 12
    p.fillRect(QRectF(x0, y0, COL, bh), q("BLOCK"))
    p.fillRect(QRectF(x0, y0, COL, 1), q("EDGE_LIGHT"))
    p.fillRect(QRectF(x0, y0, 1, bh), q("EDGE_LIGHT"))
    yy = y0 + 12
    hf = qf.font("vk600", 16, smcp=True, track=0.05)
    tw = qf.text(p, hf, "BONE", QRectF(x0 + pad, yy, COL, 22), qf.HEAD)
    af = qf.font("vk400", 12.5)
    aw = QFontMetricsF(af).horizontalAdvance(qf.ASIDE)
    qf.text(
        p,
        af,
        "BONE_3",
        QRectF(x0 + pad, yy, COL - 2 * pad, 22),
        qf.ASIDE,
        Qt.AlignmentFlag.AlignRight,
    )
    qf.gouge(p, x0 + pad + tw + 8, x0 + COL - pad - aw - 10, yy + 11, "IRON", both=False)
    yy += 30
    for i, (lab, val) in enumerate(qf.BIG):
        cx = x0 + pad + i * (COL - 2 * pad) / 2
        qf.text(p, qf.font("vk400", 14), "BONE_2", QRectF(cx, yy, (COL - 2 * pad) / 2, 20), lab)
        qf.text(p, qf.font("vk600", 30), "BONE", QRectF(cx, yy + 20, (COL - 2 * pad) / 2, 32), val)
    yy += 62
    for i, (lab, val, tok) in enumerate(qf.LEDGER):
        if tok:
            p.fillRect(QRectF(x0 + pad, yy + 10, 6, 6), q(tok))
        qf.text(p, qf.font("vk400", 14), "BONE_2", QRectF(x0 + pad + 14, yy, COL, 26), lab)
        qf.text(
            p,
            qf.font("vk600", 16),
            "BONE",
            QRectF(x0 + pad, yy, COL - 2 * pad, 26),
            val,
            Qt.AlignmentFlag.AlignRight,
        )
        if i < len(qf.LEDGER) - 1:
            p.fillRect(QRectF(x0 + pad, yy + 25, COL - 2 * pad, 1), q("IRON_DIM"))
        yy += 26
    return bh


def main() -> int:
    app = QGuiApplication(sys.argv[:1])
    qf.FILES["vk500"] = "Vollkorn-Medium.ttf"
    qf.WEIGHT["vk500"] = 500
    for key, fn in qf.FILES.items():
        fams = QFontDatabase.applicationFontFamilies(
            QFontDatabase.addApplicationFont(str(V4 / "fonts" / fn))
        )
        qf.FAM[key] = fams[0] if fams else "?"
    log(f"# plate_qt_v4: platform {app.platformName()}, families {sorted(set(qf.FAM.values()))}")
    g = grain()
    g.save(str(PROOF / "grain.png"))
    log(f"proof/grain.png: 96x96, {(PROOF / 'grain.png').stat().st_size} bytes")
    grain_swing(g)
    y_plate = STRIP + M
    H = y_plate + 84 + J + (12 + 22 + 8 + 52 + 10 + 4 * 26 + 12) + M
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(q("PIT"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    tile(p, QRectF(0, STRIP, W, H - STRIP), g)
    strip(p, g)
    ph = name_plate(p, M, y_plate)
    stats_block(p, M, y_plate + ph + J)
    p.end()
    img.save(str(PROOF / "plate.png"))
    log(
        f"proof/plate.png: {img.width()}x{img.height()} (strip 0-{STRIP}, name plate y {y_plate}, column x {M}-{M + COL})"
    )
    log("\n## plate pairs (WCAG)")
    for fg, bg in (
        ("BONE", "OXBLOOD"),
        ("BONE_2", "OXBLOOD"),
        ("CRIMSON", "OXBLOOD"),
        ("BONE", "BLOCK_TOP"),
        ("IRON_DIM", "BLOCK_TOP"),
        ("BONE_2", "GROUND"),
        ("EMBER", "GROUND"),
        ("COOLED", "GROUND"),
    ):
        log(f"{fg} on {bg}: {cr(T[fg], T[bg]):.2f}")
    (V4 / "plate-report.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
