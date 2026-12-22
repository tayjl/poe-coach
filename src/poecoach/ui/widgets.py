"""Small shared helpers for the Character-tab modules (labels, QSS properties, worker jobs)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QResizeEvent
from PySide6.QtWidgets import QLabel, QRadioButton, QStyle, QStyleOptionButton, QWidget

from poecoach.ui.theme import CRIMSON, IRON, IRON_DIM, PIT, Role, apply_font, apply_legacy_font

# strokes in a unit square
_CHECK = (((0.0, 0.55), (0.36, 0.92), (1.0, 0.08)),)
_CROSS = (((0.08, 0.08), (0.92, 0.92)), ((0.92, 0.08), (0.08, 0.92)))
MARKS = {"✓": _CHECK, "✕": _CROSS, "✗": _CROSS}

DASH = "–"  # a value nobody knows; painted in BONE_3 with a tooltip saying why, never 0


def fmt_big(n: float) -> str:
    """12,110 under 100,000, then 132k, then 1.23M; a real minus sign."""
    size = abs(n)
    whole = round(size)
    # each step tests the rounded figure, so neither "100,000" nor "1000k" can appear
    if whole < 100_000:
        text = f"{whole:,}"
    elif round(size / 1000) < 1000:
        text = f"{round(size / 1000)}k"
    else:
        text = f"{size / 1_000_000:.2f}M"
    return f"−{text}" if n < 0 and whole else text


def or_dash(value: float | None, fmt: Callable[[float], str] = fmt_big) -> str:
    return DASH if value is None else fmt(value)


class MarkLabel(QLabel):
    """The app font has no check or cross glyph: a text that starts with one gets it painted,
    in the space the character takes, so the text and its accessible name stay as they are."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        text = self.text()
        strokes = MARKS.get(text[:1])
        if strokes is None:
            super().paintEvent(event)
            return
        p = QPainter(self)
        self.drawFrame(p)
        rect = QRectF(self.contentsRect())
        fm = self.fontMetrics()
        advance = fm.horizontalAdvance(text[0])
        color = self.palette().color(self.foregroundRole())
        flags = self.alignment().value
        if self.wordWrap():
            flags |= Qt.TextFlag.TextWordWrap.value
        p.setPen(color)
        p.drawText(rect.adjusted(advance, 0, 0, 0), flags, text[1:])
        centred = self.alignment() & Qt.AlignmentFlag.AlignVCenter and not self.wordWrap()
        top = rect.top() + ((rect.height() - fm.height()) / 2 if centred else 0)
        side = min(float(fm.capHeight()), float(advance))
        x, y = rect.left(), top + fm.ascent() - side
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(color, max(1.5, side / 6)))
        for stroke in strokes:
            p.drawPolyline([QPointF(x + a * side, y + b * side) for a, b in stroke])


class Radio(QRadioButton):
    """A round 14 px indicator. The project's QSS keeps every corner square, so it is painted."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        r = self.style().subElementRect(QStyle.SubElement.SE_RadioButtonIndicator, opt, self)
        on = self.isChecked()
        edge = IRON_DIM if not self.isEnabled() else CRIMSON if on else IRON
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(edge), 1))
        p.setBrush(QColor(CRIMSON if on else PIT))
        p.drawEllipse(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5))


class ElidedLabel(MarkLabel):
    """One line that shortens with '…' to the width it is given; the owner carries the full text."""

    def __init__(self) -> None:
        super().__init__()
        self._full = ""
        self.elide_mode = Qt.TextElideMode.ElideRight  # middle for file names: keep the version
        self._auto_tip = ""  # the tooltip this label put up itself, so an owner's own one stays

    def setText(self, text: str) -> None:
        # A screen reader reads the accessible name, so it gets the whole text, not the elided one.
        if self.accessibleName() in ("", self._full):
            self.setAccessibleName(text)
        self._full = text
        self._elide()
        self.updateGeometry()

    def full_text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:
        # ask for the whole text: a hint taken from the shortened one would never grow back
        hint = super().sizeHint()
        fm = self.fontMetrics()
        extra = fm.horizontalAdvance(self._full) - fm.horizontalAdvance(self.text())
        return QSize(hint.width() + max(extra, 0), hint.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        margins = self.contentsMargins()
        room = self.width() - margins.left() - margins.right()
        shown = self.fontMetrics().elidedText(self._full, self.elide_mode, max(room, 1))
        super().setText(shown if room > 1 else self._full)
        if self.toolTip() in ("", self._auto_tip):
            elided = room > 1 and shown != self._full
            self._auto_tip = self._full if elided else ""
            self.setToolTip(self._auto_tip)


def v4_label(
    text: str = "",
    role: Role = Role.BODY,
    tone: str | None = None,
    *,
    elide: bool = False,
    height: int | None = None,
) -> Any:
    """A v4 label: the font role, a colour tone (QSS `tone`) and an optional fixed row height."""
    lab = ElidedLabel() if elide else MarkLabel()
    apply_font(lab, role)  # before the text: ElidedLabel measures with its font
    lab.setText(text)
    if tone:
        lab.setProperty("tone", tone)
    if height:
        lab.setFixedHeight(height)
    return lab


def make_label(
    text: str = "",
    role: str | None = None,
    tone: str | None = None,
    wrap: bool = False,
    name: str | None = None,
) -> QLabel:
    lab = MarkLabel(text)
    if role:
        lab.setProperty("role", role)
        apply_legacy_font(lab, role)
    if tone:
        lab.setProperty("tone", tone)
    lab.setWordWrap(wrap)
    if name:
        lab.setAccessibleName(name)
    return lab


def set_props(widget: QWidget, **props: Any) -> None:
    """Set dynamic QSS properties and re-polish only when one actually changed."""
    changed = False
    for key, value in props.items():
        if widget.property(key) != value:
            widget.setProperty(key, value)
            changed = True
    if changed:
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class JobSignals(QObject):
    finished = Signal(str, object, object)  # tag, result, the exception (or None)


class Job(QRunnable):
    """Runs a blocking services call off the UI thread; the outcome comes back by signal."""

    def __init__(self, tag: str, fn: Callable[[], Any], signals: JobSignals) -> None:
        super().__init__()
        self._tag, self._fn, self._signals = tag, fn, signals

    def run(self) -> None:
        try:
            result, error = self._fn(), None
        except Exception as e:  # shown to the user; never crash the pool thread
            result, error = None, e
        self._signals.finished.emit(self._tag, result, error)
