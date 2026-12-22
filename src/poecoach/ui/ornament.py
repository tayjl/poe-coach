"""Gilt ornament drawn in code (surfaces spec §3.4): crisp at any DPR, no image assets."""

from __future__ import annotations

from typing import Any

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFocusEvent, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QApplication

from poecoach.ui.theme import EDGE_LIGHT, IRON, MOLTEN

# Hand-cut bottom edge of the name plate: (x fraction, depth in px), left to right.
CUT: tuple[tuple[float, float], ...] = (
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
)


def _poly(x0: float, y0: float, x1: float, y1: float, c: float) -> QPolygonF:
    if c > 0:
        pts = [
            (x0 + c, y0),
            (x1 - c, y0),
            (x1, y0 + c),
            (x1, y1 - c),
            (x1 - c, y1),
            (x0 + c, y1),
            (x0, y1 - c),
            (x0, y0 + c),
        ]
    else:
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return QPolygonF([QPointF(x, y) for x, y in pts])


def ring_path(r: QRectF, inset: float, cut: float, t: float) -> QPainterPath:
    """A closed outline `t` px thick, `inset` px inside `r`; `cut` bevels the outer corners."""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    x0, y0, x1, y1 = r.left() + inset, r.top() + inset, r.right() - inset, r.bottom() - inset
    path.addPolygon(_poly(x0, y0, x1, y1, cut))
    path.closeSubpath()
    path.addPolygon(_poly(x0 + t, y0 + t, x1 - t, y1 - t, max(0.0, cut - t * 0.414)))
    path.closeSubpath()
    return path


def frame_path(r: QRectF, rarity: str, t: int) -> QPainterPath:
    """Normal: one line, square. Magic: one line, cut corners. Rare: two lines. Unique: both."""
    cut = 5.0 if rarity in ("Magic", "Unique") else 0.0
    path = ring_path(r, 0, cut, t)
    if rarity in ("Rare", "Unique"):
        i = t + 2
        path.addPath(ring_path(r, i, max(0.0, cut - i * 0.414), t))
    return path


def dashed_path(r: QRectF, t: int, on: int = 4, period: int = 7) -> QPainterPath:
    """A dashed rectangle outline (`on` px drawn per `period`), as small filled rects."""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)  # corner dashes overlap; even-odd would punch holes
    x, y, w, h = r.x(), r.y(), r.width(), r.height()

    def run(x0: float, y0: float, horizontal: bool, length: float) -> None:
        p = 0
        while p < length:
            seg = min(on, length - p)
            path.addRect(QRectF(x0 + p, y0, seg, t) if horizontal else QRectF(x0, y0 + p, t, seg))
            p += period

    run(x, y, True, w)
    run(x, y + h - t, True, w)
    run(x, y, False, h)
    run(x + w - t, y, False, h)
    return path


def plate_path(r: QRectF) -> QPainterPath:
    """The name plate: square top, bottom edge cut to CUT (0 to 3 px deep)."""
    pts = [QPointF(r.left(), r.top()), QPointF(r.right(), r.top())]
    pts += [QPointF(r.left() + fx * r.width(), r.bottom() - dy) for fx, dy in reversed(CUT)]
    path = QPainterPath()
    path.addPolygon(QPolygonF(pts))
    path.closeSubpath()
    return path


def _fill(painter: QPainter, shape: QPainterPath | QPolygonF, colour: QColor | str) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(colour))
    if isinstance(shape, QPolygonF):
        painter.drawPolygon(shape)
    else:
        painter.drawPath(shape)
    painter.restore()


def paint_gouge(painter: QPainter, r: QRectF, colour: QColor | str = IRON) -> None:
    """The heading rule: a wedge tapering from the left edge to a point at the right."""
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    pts = [(x, y + h * 0.125), (x + w, y + h * 0.5), (x, y + h * 0.875)]
    _fill(painter, QPolygonF([QPointF(*p) for p in pts]), colour)


def taper_rule(painter: QPainter, r: QRectF, colour: QColor | str) -> None:
    """The tip rule: a flat bar whose right end tapers to a point."""
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    pts = [(x, y + h * 0.5), (x + w * 0.38, y), (x + w, y + h * 0.5), (x + w * 0.38, y + h)]
    _fill(painter, QPolygonF([QPointF(*p) for p in pts]), colour)


def paint_focus_ring(painter: QPainter, r: QRectF, inset: int = 2) -> None:
    """A 2 px square MOLTEN ring, for keyboard focus only."""
    _fill(painter, ring_path(r, inset, 0, 2), MOLTEN)


class _InputKind(QObject):
    """Remembers whether the last input was a key (True) or a mouse press (False)."""

    keys = False

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        kind = event.type()  # app-wide filter: bail out first for the many other event types
        if kind == QEvent.Type.KeyPress:
            _InputKind.keys = True
        elif kind == QEvent.Type.MouseButtonPress or kind == QEvent.Type.TouchBegin:
            _InputKind.keys = False
        return False


_tracker: _InputKind | None = None


def _ensure_tracker() -> None:
    """Install the filter on the current QApplication (a new app replaces a dead one's)."""
    global _tracker
    app = QApplication.instance()
    if app is None:
        return
    if _tracker is not None and shiboken6.isValid(_tracker) and _tracker.parent() is app:
        return
    _tracker = _InputKind(app)
    app.installEventFilter(_tracker)


_KEY_REASONS = (
    Qt.FocusReason.TabFocusReason,
    Qt.FocusReason.BacktabFocusReason,
    Qt.FocusReason.ShortcutFocusReason,
)


class FocusVisible:
    """Mixin for a widget that paints its focus ring for keyboard focus only (never the mouse).

    Use: `class Thing(FocusVisible, QWidget)` (the mixin comes first). In `paintEvent`, end with
    `if self.focus_visible: paint_focus_ring(painter, QRectF(self.rect()))`. If you override
    `focusInEvent`/`focusOutEvent`, call `super()` first. The ring shows for Tab, Backtab and
    Shortcut focus, and for Other focus (such as `setFocus()`) when the last input was a key
    press. Mouse focus shows none; window activation keeps whatever was showing.
    """

    _ring = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        _ensure_tracker()

    @property
    def focus_visible(self) -> bool:
        return self._ring

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        reason = event.reason()
        if reason == Qt.FocusReason.ActiveWindowFocusReason:
            pass
        elif reason == Qt.FocusReason.OtherFocusReason:
            self._ring = _InputKind.keys
        else:
            self._ring = reason in _KEY_REASONS
        super().focusInEvent(event)  # type: ignore[misc]
        self.update()  # type: ignore[attr-defined]

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        if event.reason() != Qt.FocusReason.ActiveWindowFocusReason:
            self._ring = False
        super().focusOutEvent(event)  # type: ignore[misc]
        self.update()  # type: ignore[attr-defined]


def stone_edges(painter: QPainter, r: QRect) -> None:
    """The 1 px light edge on the top and left of a stone."""
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(EDGE_LIGHT))
    painter.drawRect(QRect(r.left(), r.top(), r.width(), 1))
    painter.drawRect(QRect(r.left(), r.top(), 1, r.height()))
    painter.restore()
