"""The title strip (visual v4 §S7a): star menu, wordmark, centred tabs, status, cog and window
buttons.

Pure Qt, no ctypes. In S7a the window keeps its native frame, so the strip is a menu widget above
the pages; `set_native(True)` drops the wordmark and window buttons and shortens it to 40 px.
"""

from __future__ import annotations

import math
from typing import Literal

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAccessible,
    QAccessibleEvent,
    QColor,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPolygonF,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QTabBar,
    QTabWidget,
    QToolButton,
    QWidget,
)

from poecoach.ui import art
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.theme import (
    BAD,
    BLOCK_HI,
    BONE,
    BONE_2,
    COOLED,
    EMBER,
    GOOD,
    GROUND,
    IRON,
    PIT,
    WARN,
    Role,
    apply_font,
    font,
)

HEIGHT, NATIVE_HEIGHT, SEAM = 44, 40, 2
STAR_WIDTH, BUTTON_WIDTH, TAB_PAD = 50, 46, 28
COG_SIZE, COG_GAP = 28, 8
WORDMARK_MIN_WIDTH, CLEAR = 1040, 12  # CLEAR: least gap between neighbouring strip parts
CLOSE_TIP = "Close (poe-coach keeps running in the tray)"

# The close glyph (mock.src.html:206), a 10 px cross.
_CROSS = (
    (0.7, 0), (5, 4.3), (9.3, 0), (10, 0.7), (5.7, 5), (10, 9.3),
    (9.3, 10), (5, 5.7), (0.7, 10), (0, 9.3), (4.3, 5), (0, 0.7),
)  # fmt: skip
Level = Literal["good", "warn", "idle"]
_LEVEL_COLOUR = {"good": GOOD, "warn": WARN, "idle": IRON}
READING, NO_LOG, PAUSED = "Reading Client.txt", "No Client.txt yet", "Card paused"


def status_for(paused: bool, problem: bool) -> tuple[str, Level]:
    """The strip's status line; a missing log outranks a pause, like the tray tooltip."""
    if problem:
        return NO_LOG, "warn"
    if paused:
        return PAUSED, "idle"
    return READING, "good"


class StripTabBar(FocusVisible, QTabBar):
    """The visible tab list: whole-pixel tabs, a seam segment under the current one."""

    def __init__(self) -> None:
        super().__init__()
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(False)
        self.setElideMode(Qt.TextElideMode.ElideNone)
        self.setMouseTracking(True)
        self._hover = -1
        self.off_page = False  # Settings is showing: no tab is the current page
        self._selected_font = QFont(font(Role.TAB))
        self._selected_font.setWeight(QFont.Weight.DemiBold)

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802
        # Measured at the selected weight so selecting a tab never moves its neighbours.
        word = QFontMetricsF(self._selected_font).horizontalAdvance(self.tabText(index))
        return QSize(math.ceil(word) + TAB_PAD, self.height() or HEIGHT)

    def row_width(self) -> int:
        return sum(self.tabSizeHint(i).width() for i in range(self.count()))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        n, cur, key = self.count(), self.currentIndex(), event.key()
        target = {
            Qt.Key.Key_Left: (cur - 1) % n if n else 0,
            Qt.Key.Key_Right: (cur + 1) % n if n else 0,
            Qt.Key.Key_Home: 0,
            Qt.Key.Key_End: n - 1,
        }.get(Qt.Key(key))
        if target is None or not n:
            super().keyPressEvent(event)
            return
        self.setCurrentIndex(target)
        self.tabBarClicked.emit(target)  # leaves Settings even if the index is unchanged
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._hover = self.tabAt(event.position().toPoint())
        super().mouseMoveEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: ANN001, N802
        self._hover = -1
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.count()):
            r = self.tabRect(i)
            selected = i == self.currentIndex() and not self.off_page
            seam = EMBER if selected else IRON if i == self._hover else None
            if seam:
                p.setBrush(QColor(seam))
                p.drawRect(QRect(r.x(), self.height() - SEAM, r.width(), SEAM))
            p.setFont(self._selected_font if selected else font(Role.TAB))
            p.setPen(QColor(BONE if selected else BONE_2))
            p.drawText(
                QRect(r.x(), 0, r.width(), self.height() - SEAM),
                Qt.AlignmentFlag.AlignCenter,
                self.tabText(i),
            )
            p.setPen(Qt.PenStyle.NoPen)
        if self.focus_visible and self.count():
            paint_focus_ring(p, QRectF(self.tabRect(self.currentIndex())), 4)


class _StripButton(FocusVisible, QAbstractButton):
    """Shared look: transparent, BLOCK_HI on hover, never over the bottom seam."""

    def __init__(self, width: int, name: str) -> None:
        super().__init__()
        self.setFixedWidth(width)
        self.setAccessibleName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def body(self) -> QRect:
        return QRect(0, 0, self.width(), self.height() - SEAM)

    def _hover_fill(self, p: QPainter) -> None:
        if self.underMouse():
            p.fillRect(self.body(), QColor(BLOCK_HI))

    def _paint_ring(self, p: QPainter) -> None:
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 4)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self.width(), HEIGHT)


class StarButton(FocusVisible, QToolButton):
    """The star: opens the strip menu."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(STAR_WIDTH)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAccessibleName("poe-coach menu")
        self.setToolTip("poe-coach menu (Alt+M)")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(STAR_WIDTH, HEIGHT)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        body = QRect(0, 0, self.width(), self.height() - SEAM)
        if self.underMouse() or self.isDown():
            p.fillRect(body, QColor(BLOCK_HI))
        pm = art.star_pixmap(24, "live", self.devicePixelRatioF())
        p.drawPixmap(QPoint((body.width() - 24) // 2, (body.height() - 24) // 2), pm)
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 4)


class WindowButton(_StripButton):
    """Minimise, maximise/restore or close, with a 10 px line glyph."""

    def __init__(self, kind: Literal["min", "max", "close"]) -> None:
        super().__init__(
            BUTTON_WIDTH, {"min": "Minimise", "max": "Maximise", "close": "Close to tray"}[kind]
        )
        self.kind = kind
        self.restore = False
        if kind == "close":
            self.setToolTip(CLOSE_TIP)

    def set_restore(self, restore: bool) -> None:
        self.restore = restore
        self.setAccessibleName("Restore" if restore else "Maximise")
        self.update()

    def _glyph(self) -> QPainterPath:
        path = QPainterPath()
        if self.kind == "min":
            path.addRect(QRectF(0, 5, 10, 1))
        elif self.kind == "max":
            if self.restore:  # two offset squares, the front one hiding the back one's corner
                back = QPainterPath()
                back.addRect(QRectF(2, 0, 8, 8))
                inner = QPainterPath()
                inner.addRect(QRectF(3, 1, 6, 6))
                front = QPainterPath()
                front.addRect(QRectF(0, 2, 8, 8))
                hole = QPainterPath()
                hole.addRect(QRectF(1, 3, 6, 6))
                path = back.subtracted(inner).subtracted(front).united(front.subtracted(hole))
            else:
                path.setFillRule(Qt.FillRule.OddEvenFill)
                path.addRect(QRectF(0, 0, 10, 10))
                path.addRect(QRectF(1, 1, 8, 8))
        else:
            path.addPolygon(QPolygonF([QPointF(x, y) for x, y in _CROSS]))
            path.closeSubpath()
        return path

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        hot = self.underMouse()
        close_hot = hot and self.kind == "close"
        if close_hot:
            p.fillRect(self.body(), QColor(BAD))
        else:
            self._hover_fill(p)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = self.body()
        p.translate((body.width() - 10) // 2, (body.height() - 10) // 2)
        p.fillPath(self._glyph(), QColor(PIT if close_hot else BONE if hot else BONE_2))
        p.resetTransform()
        self._paint_ring(p)


class CogButton(_StripButton):
    """Opens Settings; carries the EMBER line while Settings is showing."""

    def __init__(self) -> None:
        super().__init__(COG_SIZE, "Settings")
        self.setFixedHeight(COG_SIZE)
        self.setToolTip("Settings (Ctrl+,)")
        self.current = False

    def set_current(self, current: bool) -> None:
        self.current = current
        self.update()

    def _glyph(self) -> QPainterPath:
        """Eight teeth around a hub with a hole, 16 px across, centred on the origin."""
        teeth = QPolygonF()
        for i in range(8):
            for turn, radius in ((-16, 6), (-9, 8), (9, 8), (16, 6)):
                a = math.radians(i * 45 + turn)
                teeth.append(QPointF(radius * math.cos(a), radius * math.sin(a)))
        path = QPainterPath()  # odd-even fill: the inner circle is a hole
        path.addPolygon(teeth)
        path.closeSubpath()
        path.addEllipse(QPointF(0, 0), 2.8, 2.8)
        return path

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        if self.underMouse():
            p.fillRect(self.rect(), QColor(BLOCK_HI))
        if self.current:
            p.fillRect(QRect(0, self.height() - SEAM, self.width(), SEAM), QColor(EMBER))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2 - 1)  # level with the window buttons
        p.fillPath(self._glyph(), QColor(BONE if self.underMouse() or self.current else BONE_2))
        p.resetTransform()
        self._paint_ring(p)


class StatusPip(QWidget):
    """A 6 px square (GOOD / WARN / IRON) and a short status; the text hides on narrow windows."""

    PIP, GAP, LEFT, RIGHT = 6, 6, 12, 16

    def __init__(self) -> None:
        super().__init__()
        self._text, self._level, self._show_text = "", "idle", True
        self.setFont(font(Role.STATUS))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.set_status(READING, "good")

    def set_status(self, text: str, level: Level) -> None:
        if text == self._text and level == self._level:
            return
        changed = text != self._text
        self._text, self._level = text, level
        self.setToolTip(text)
        self.setAccessibleName(text)
        self._fit()
        if changed and QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleEvent(self, QAccessible.Event.NameChanged))

    def set_text_visible(self, show: bool) -> None:
        if show != self._show_text:
            self._show_text = show
            self._fit()

    @property
    def text_visible(self) -> bool:
        return self._show_text

    def _fit(self) -> None:
        self.setFixedWidth(self.width_for(self._show_text))
        self.update()

    def width_for(self, with_text: bool) -> int:
        w = self.LEFT + self.PIP + self.RIGHT
        if with_text:
            w += self.GAP + math.ceil(QFontMetricsF(self.font()).horizontalAdvance(self._text))
        return w

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        h = self.height() - SEAM
        p.fillRect(
            QRect(self.LEFT, (h - self.PIP) // 2, self.PIP, self.PIP),
            QColor(_LEVEL_COLOUR[self._level]),
        )
        if self._show_text:
            p.setPen(QColor(BONE_2))
            x = self.LEFT + self.PIP + self.GAP
            p.drawText(QRect(x, 0, self.width() - x, h), Qt.AlignmentFlag.AlignVCenter, self._text)


class TitleStrip(QWidget):
    show_last_requested = Signal()
    pause_toggled = Signal(bool)
    settings_requested = Signal()
    hide_requested = Signal()
    quit_requested = Signal()
    minimise_requested = Signal()
    maximise_requested = Signal()  # toggles maximise / restore
    close_requested = Signal()

    def __init__(self, pages: QTabWidget, settings: QWidget | None = None) -> None:
        """`settings`, the last page, is reached by the cog instead of a tab."""
        super().__init__()
        self._settings = settings
        self._pages, self._native = pages, False
        self.setFixedHeight(HEIGHT)
        self.star = StarButton()
        self.menu = QMenu(self.star)
        self.show_last_action = self.menu.addAction("Show last card")
        self.show_last_action.setEnabled(False)
        self.pause_action = self.menu.addAction("Pause card")
        self.pause_action.setCheckable(True)
        self.menu.addSeparator()
        self.settings_action = self.menu.addAction("Settings…")
        self.settings_action.setShortcut(QKeySequence("Ctrl+,"))
        self.hide_action = self.menu.addAction("Hide to tray")
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Quit poe-coach")
        self.star.setMenu(self.menu)
        self.addAction(self.settings_action)  # so Ctrl+, works with the menu closed
        QShortcut(QKeySequence("Alt+M"), self, self.open_menu)
        self.show_last_action.triggered.connect(self.show_last_requested)
        self.pause_action.toggled.connect(self._on_pause)
        self.settings_action.triggered.connect(self.settings_requested)
        self.hide_action.triggered.connect(self.hide_requested)
        self.quit_action.triggered.connect(self.quit_requested)

        self.wordmark = QLabel("poe-coach")
        apply_font(self.wordmark, Role.WORDMARK)
        self.wordmark.setStyleSheet(f"color: {BONE_2}; background: transparent;")
        self.wordmark.setContentsMargins(2, 0, 0, SEAM)
        self.tabs = StripTabBar()
        # Parented but not in the layout; the layout's widgets are added later, so sit above it.
        self.tabs.setParent(self)
        for i in range(pages.count()):
            if pages.widget(i) is not settings:
                self.tabs.addTab(pages.tabText(i))
                self.tabs.setAccessibleTabName(i, pages.tabText(i))
        self.tabs.currentChanged.connect(pages.setCurrentIndex)
        self.tabs.tabBarClicked.connect(self._on_tab_picked)
        pages.currentChanged.connect(self._on_page)
        self.status = StatusPip()
        self.cog = CogButton()
        self.cog.clicked.connect(self.settings_requested)
        self.buttons = (WindowButton("min"), WindowButton("max"), WindowButton("close"))
        self.buttons[0].clicked.connect(self.minimise_requested)
        self.buttons[1].clicked.connect(self.maximise_requested)
        self.buttons[2].clicked.connect(self.close_requested)

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.star)
        row.addWidget(self.wordmark)
        row.addStretch(1)
        row.addWidget(self.status)
        row.addWidget(self.cog, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(COG_GAP)
        for b in self.buttons:
            row.addWidget(b)
        self._on_page(pages.currentIndex())
        self._responsive()

    # -- state ---------------------------------------------------------------------------------

    def open_menu(self) -> None:
        self.menu.popup(self.star.mapToGlobal(QPoint(0, self.star.height())))

    def _on_page(self, index: int) -> None:
        off = self._settings is not None and self._pages.widget(index) is self._settings
        self.tabs.off_page = off
        self.cog.set_current(off)
        if not off:
            self.tabs.setCurrentIndex(index)
        self.tabs.update()

    def _on_tab_picked(self, index: int) -> None:
        if index >= 0:  # -1: a click beside the tabs
            self._pages.setCurrentIndex(index)

    def _on_pause(self, paused: bool) -> None:
        self.pause_action.setText("Resume card" if paused else "Pause card")
        self.pause_toggled.emit(paused)

    def set_paused(self, paused: bool) -> None:
        if paused != self.pause_action.isChecked():
            self.pause_action.blockSignals(True)
            self.pause_action.setChecked(paused)
            self.pause_action.blockSignals(False)
            # toggled is blocked, so _on_pause didn't rename it
            self.pause_action.setText("Resume card" if paused else "Pause card")

    def set_has_last_card(self, has: bool) -> None:
        self.show_last_action.setEnabled(has)

    def set_status(self, text: str, level: Level) -> None:
        self.status.set_status(text, level)
        self._responsive()  # the text width changed, so re-check the room beside the tabs

    def set_maximised(self, maximised: bool) -> None:
        self.buttons[1].set_restore(maximised)

    def set_native(self, on: bool) -> None:
        self._native = on
        self.setFixedHeight(NATIVE_HEIGHT if on else HEIGHT)
        for b in self.buttons:
            b.setHidden(on)
        self._responsive()

    # -- layout --------------------------------------------------------------------------------

    def _responsive(self) -> None:
        """Show optional parts only where they clear the tab row (centred on the window)."""
        w, total = self.width(), self.tabs.row_width()
        tabs_left, tabs_right = (w - total) // 2, (w - total) // 2 + total
        buttons = 0 if self._native else BUTTON_WIDTH * len(self.buttons)
        word = self.wordmark.sizeHint().width()
        self.wordmark.setHidden(
            self._native or w < WORDMARK_MIN_WIDTH or STAR_WIDTH + word + CLEAR > tabs_left
        )
        self.status.set_text_visible(
            tabs_right + CLEAR <= w - buttons - COG_SIZE - COG_GAP - self.status.width_for(True)
        )
        self._place_tabs()

    def _place_tabs(self) -> None:
        """Centre the tab row on the strip (the window), on whole pixels."""
        total = self.tabs.row_width()
        self.tabs.setGeometry((self.width() - total) // 2, 0, total, self.height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._responsive()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(GROUND))
        p.fillRect(self.rect(), art.grain_brush())
        p.fillRect(QRect(0, self.height() - SEAM, self.width(), SEAM), QColor(COOLED))
