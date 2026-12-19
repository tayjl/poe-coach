"""System tray icon and menu (Phase 1 UI spec §2)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from poecoach.ui import theme

STILL_RUNNING = "poe-coach is still running. Right-click the tray icon to quit."


def make_icon(paused: bool = False, problem: bool = False) -> QIcon:
    """A bg rounded square with a ▲ (good, or neutral when paused), plus a warn dot on problems."""
    icon = QIcon()
    for size in (16, 32):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.BG))
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.2, size * 0.2)
        font = QFont()
        font.setPixelSize(int(size * 0.75))
        p.setFont(font)
        p.setPen(QColor(theme.NEUTRAL if paused else theme.GOOD))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "▲")
        if problem:
            r = size * 0.22
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.WARN))
            p.drawEllipse(QPointF(size - r - 1, size - r - 1), r, r)
        p.end()
        icon.addPixmap(pm)
    return icon


def tooltip_for(live: Any, paused: bool, problem: bool) -> str:
    if problem:
        return "poe-coach · Can't find the game log"
    if paused:
        return "poe-coach · Card paused"
    if live is None or not live.character:
        return "poe-coach · Waiting for Path of Exile 2"
    parts = [live.character]
    if live.level is not None:
        parts.append(f"level {live.level}")
    if live.act is not None:
        parts.append(f"Act {live.act}")
    return "poe-coach · " + ", ".join(parts)


class Tray(QSystemTrayIcon):
    open_requested = Signal()
    settings_requested = Signal()
    show_last_requested = Signal()
    hide_card_requested = Signal()
    pause_toggled = Signal(bool)
    quit_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._paused = False
        self._problem = False
        self._live: Any = None
        menu = QMenu()
        self.open_action = menu.addAction("Open poe-coach")
        font = self.open_action.font()
        font.setBold(True)
        self.open_action.setFont(font)
        self.show_last_action = menu.addAction("Show last card")
        self.hide_card_action = menu.addAction("Hide card")
        menu.addSeparator()
        self.pause_action = menu.addAction("Pause card")
        self.pause_action.setCheckable(True)
        menu.addSeparator()
        self.settings_action = menu.addAction("Settings…")
        self.quit_action = menu.addAction("Quit poe-coach")
        self.menu = menu
        self.setContextMenu(menu)

        self.show_last_action.setEnabled(False)
        self.hide_card_action.setVisible(False)
        self.open_action.triggered.connect(self.open_requested)
        self.show_last_action.triggered.connect(self.show_last_requested)
        self.hide_card_action.triggered.connect(self.hide_card_requested)
        self.pause_action.toggled.connect(self._on_pause)
        self.settings_action.triggered.connect(self.settings_requested)
        self.quit_action.triggered.connect(self.quit_requested)
        self.activated.connect(self._on_activated)
        self._refresh()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.open_requested.emit()

    def _on_pause(self, paused: bool) -> None:
        self._paused = paused
        self._refresh()
        self.pause_toggled.emit(paused)

    def _refresh(self) -> None:
        self.setIcon(make_icon(self._paused, self._problem))
        self.setToolTip(tooltip_for(self._live, self._paused, self._problem))

    def update_status(self, live: Any, problem: bool) -> None:
        self._live, self._problem = live, problem
        self._refresh()

    def set_card_visible(self, visible: bool) -> None:
        self.hide_card_action.setVisible(visible)

    def set_has_last_card(self, has: bool) -> None:
        self.show_last_action.setEnabled(has)

    def tell(self, message: str) -> None:
        self.showMessage("poe-coach", message, QSystemTrayIcon.MessageIcon.Information, 8000)
