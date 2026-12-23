"""The slabs the pages are built of, and their headings."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QResizeEvent
from PySide6.QtWidgets import QGridLayout, QVBoxLayout, QWidget

from poecoach.ui.ornament import paint_gouge, stone_edges
from poecoach.ui.theme import BLOCK, Role
from poecoach.ui.widgets import v4_label as _label


class Stone(QWidget):
    """A BLOCK slab with the light top and left edge; `body` lays out inside 11/7/11/7 px."""

    def __init__(self) -> None:
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(11, 7, 11, 7)
        self.body.setSpacing(0)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        stone_edges(p, self.rect())


class _Gouge(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(2)
        self.setMinimumWidth(6)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        paint_gouge(p, QRectF(self.rect()))


class BlockHead(QWidget):
    """Heading, gouge rule, then an aside that wraps under the heading when it does not fit."""

    def __init__(self, title: str, aside: str = "") -> None:
        super().__init__()
        self.title = _label(title, Role.HEADING, height=22)
        self.gouge = _Gouge()
        self.aside = _label("", Role.SMALL, "muted", elide=True, height=16)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 4)
        self._grid.setHorizontalSpacing(6)
        self._grid.setVerticalSpacing(0)
        self._grid.setColumnStretch(1, 1)
        self._wide: bool | None = None
        self.set_aside(aside)

    def set_aside(self, text: str) -> None:
        self.aside.setText(text)
        self.aside.setVisible(bool(text))
        self._flow()

    def _flow(self) -> None:
        full = self.aside.full_text()
        need = (
            self.title.sizeHint().width() + 3 * 6 + self.aside.fontMetrics().horizontalAdvance(full)
        )
        wide = self.width() >= need
        if wide == self._wide:
            return
        self._wide = wide
        for w in (self.title, self.gouge, self.aside):
            self._grid.removeWidget(w)
        mid = Qt.AlignmentFlag.AlignVCenter
        self._grid.addWidget(self.title, 0, 0)
        if wide:
            self._grid.addWidget(self.gouge, 0, 1, mid)
            self._grid.addWidget(self.aside, 0, 2)
        else:
            self._grid.addWidget(self.gouge, 0, 1, 1, 2, mid)
            self._grid.addWidget(self.aside, 1, 0, 1, 3)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._flow()
