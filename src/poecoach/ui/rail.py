"""The "Next" rail under the gear tray (redesign spec 3.4): 0 to 3 steps, each a button."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QKeyEvent, QPainter, QPaintEvent, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from poecoach.core.services import NextStep
from poecoach.ui.art import symbol_for, symbol_image
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.theme import (
    BLOCK_HI,
    BLOCK_TOP,
    BONE,
    BONE_2,
    EMBER,
    IRON,
    IRON_DIM,
    PIT,
    WARN,
    Role,
    font,
)

_PIP, _PIP_GAP = 8, 3


def _raised(p: QPainter, widget: QWidget, ground: str = BLOCK_HI) -> None:
    p.fillRect(widget.rect(), QColor(ground))
    p.fillRect(0, 0, widget.width(), 1, QColor(IRON_DIM))
    p.fillRect(0, 0, 1, widget.height(), QColor(IRON_DIM))


def pip_rects(count: int, well: QRectF) -> list[QRectF]:
    """One pip per reward, up to 9: rows of 3, the block centred in the well."""
    n = min(count, 9)
    if n <= 0:
        return []
    rows = (n + 2) // 3
    step = _PIP + _PIP_GAP
    top = well.center().y() - (rows * step - _PIP_GAP) / 2
    rects = []
    for i in range(n):
        in_row = min(3, n - i // 3 * 3)
        left = well.center().x() - (in_row * step - _PIP_GAP) / 2
        rects.append(QRectF(round(left + i % 3 * step), round(top + i // 3 * step), _PIP, _PIP))
    return rects


class _Cap(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(64)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        _raised(p, self)
        p.setFont(font(Role.HEADING))
        p.setPen(QColor(BONE))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Next")


class RailButton(FocusVisible, QAbstractButton):
    """Icon well, count over label, arrow."""

    def __init__(self) -> None:
        super().__init__()
        self.step: NextStep | None = None
        self.compact = False
        self.hovered = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_step(self, step: NextStep) -> None:
        self.step = step
        self.setToolTip(step.tooltip)
        self.setAccessibleName(f"{step.count} {step.label}")
        self.update()

    def well(self) -> QRectF:
        side = 34 if self.compact else 40
        return QRectF(12, (self.height() - side) // 2, side, side)

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        self.hovered = True
        self.update()

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self.hovered = False
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # Qt clicks on Space only
            self.click()
        else:
            super().keyPressEvent(event)

    def _paint_icon(self, p: QPainter, step: NextStep) -> None:
        well = self.well()
        p.fillRect(well, QColor(PIT))
        dpr = self.devicePixelRatioF()
        if step.kind in ("attribute", "resist"):
            img = symbol_image("mark-warn", 18, 18, WARN, dpr)
            p.drawImage(well.center() - QPointF(8.9, 9), img)  # the drawing sits left of centre
        elif step.kind == "quests":
            for r in pip_rects(int(step.count), well):
                p.fillRect(r, QColor(WARN))
                p.fillRect(r.adjusted(2, 2, -2, -2), QColor(PIT))
        else:  # guide_stats, unread: the slot's silhouette, in no rarity's colour
            side = round(well.width())
            name = symbol_for(step.target.removeprefix("slot:"), None)
            p.drawImage(well.topLeft(), symbol_image(name, side, side, BONE_2, dpr))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        step = self.step
        if step is None:
            return
        p = QPainter(self)
        w, h = self.width(), self.height()
        _raised(p, self, BLOCK_TOP if self.hovered or self.isDown() else BLOCK_HI)
        self._paint_icon(p, step)

        left = self.well().right() + 10
        room = w - left - 12 - 6 - 4  # right padding, arrow, a gap before it
        count_h = 24 if self.compact else 30
        top = (h - count_h - 16) // 2
        vcentre = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        for face, colour, text, row in (
            (Role.FIGURE if self.compact else Role.NAME, BONE, step.count, (top, count_h)),
            (Role.SMALL, BONE_2, step.label, (top + count_h, 16)),
        ):
            p.setFont(font(face))
            p.setPen(QColor(colour))
            shown = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(room))
            p.drawText(QRectF(left, row[0], room, row[1]), vcentre, shown)

        x, mid = w - 18, h / 2
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(EMBER if self.hovered else IRON))
        arrow = [QPointF(x, mid - 5), QPointF(x + 6, mid), QPointF(x, mid + 5)]
        p.drawPolygon(QPolygonF(arrow))
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 0)


class NextRail(QWidget):
    """A "Next" cap and one equal button per step. Hidden with no steps; `go(target)` on press."""

    go = Signal(str)  # NextStep.target: "stat:dex" | "stat:fire" | "slot:Gloves" | "tab:progress"

    def __init__(self) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(_Cap())
        self.buttons = [RailButton() for _ in range(3)]
        for button in self.buttons:
            keep = button.sizePolicy()
            keep.setRetainSizeWhenHidden(True)  # one or two steps stay a third wide
            button.setSizePolicy(keep)
            lay.addWidget(button, 1)
            button.clicked.connect(self._pressed)
            button.hide()
        self.set_compact(False)
        self.hide()

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(56 if compact else 64)
        for button in self.buttons:
            button.compact = compact
            button.setFixedHeight(56 if compact else 64)
            button.update()

    def set_steps(self, steps: Sequence[NextStep]) -> None:
        # the buttons are reused, so a refresh leaves keyboard focus where it was
        for i, button in enumerate(self.buttons):
            if i < len(steps):
                button.set_step(steps[i])
            button.setVisible(i < len(steps))
        self.setVisible(bool(steps))

    def _pressed(self) -> None:
        button = self.sender()
        if isinstance(button, RailButton) and button.step is not None:
            self.go.emit(button.step.target)
