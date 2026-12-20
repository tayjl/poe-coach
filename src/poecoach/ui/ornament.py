"""Gilt ornament drawn in code (surfaces spec §3.4): crisp at any DPR, no image assets."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import QTabBar, QWidget

from poecoach.ui.theme import GILT

CORNER_SIZE = 10
CORNER_WIDTH = 1.5
LOZENGE_SIZE = 6  # side of the rotated square


def _diamond(cx: float, cy: float, side: float) -> QPainterPath:
    half = side * 2**0.5 / 2
    path = QPainterPath(QPointF(cx, cy - half))
    for x, y in ((cx + half, cy), (cx, cy + half), (cx - half, cy)):
        path.lineTo(x, y)
    path.closeSubpath()
    return path


def paint_corners(
    painter: QPainter, rect: QRect | QRectF, colour: str = GILT, size: int = CORNER_SIZE
) -> None:
    """Four L-shaped brackets just inside `rect`. For major frames only."""
    r = QRectF(rect).adjusted(
        CORNER_WIDTH / 2, CORNER_WIDTH / 2, -CORNER_WIDTH / 2, -CORNER_WIDTH / 2
    )
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setPen(
        QPen(QColor(colour), CORNER_WIDTH, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
    )
    for corner, dx, dy in (
        (r.topLeft(), 1, 1),
        (r.topRight(), -1, 1),
        (r.bottomLeft(), 1, -1),
        (r.bottomRight(), -1, -1),
    ):
        painter.drawLine(corner, QPointF(corner.x() + dx * size, corner.y()))
        painter.drawLine(corner, QPointF(corner.x(), corner.y() + dy * size))
    painter.restore()


def paint_lozenge(painter: QPainter, centre: QPointF, colour: str = GILT) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(colour))
    painter.drawPath(_diamond(centre.x(), centre.y(), LOZENGE_SIZE))
    painter.restore()


class Lozenge(QWidget):
    """The one decorative glyph: a small gilt rotated square. Hidden from assistive tech."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        side = int(LOZENGE_SIZE * 2**0.5) + 2
        self.setFixedSize(side, side)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        paint_lozenge(painter, QPointF(self.width() / 2, self.height() / 2))


class OrnamentTabBar(QTabBar):
    """Tab bar that adds the lozenge on the selected tab's gilt underline (QSS draws the line)."""

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self.currentIndex() < 0:
            return
        r = self.tabRect(self.currentIndex())
        painter = QPainter(self)
        paint_lozenge(painter, QPointF(r.center().x(), r.bottom() - 1))
