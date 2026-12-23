"""The window that shows the guide panel over the game.

Window flags, game detection and the hide rule are those of the overlay probe the owner ran over
the real game. It never takes focus. The holder calls `tick`, which does nothing while the panel is
closed; while the panel is on screen it also checks itself, so it leaves with the game. From outside
it reads only which program is in front and which monitor the game is on.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, NamedTuple

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent, QScreen
from PySide6.QtWidgets import QApplication, QWidget

from poecoach.platform import win32
from poecoach.ui.card import clamp_to_screen
from poecoach.ui.overlay import OverlayPanel

if win32.IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]

OVERLAY_HOTKEY_ID = 0x5045  # beside the card's 0x5044 and its Esc 0x5043
SEE_THROUGH = 0.92
WATCH_MS = 150  # on screen only: longer and it visibly lingers over other programs after Alt+Tab
FLAGS = (
    Qt.WindowType.Tool
    | Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.WindowDoesNotAcceptFocus
)
_INSET = 16  # default distance from the side edge
_MARGIN = 8  # never closer to a screen edge than this


class Front(NamedTuple):
    own: bool  # one of poe-coach's windows
    game: bool
    corner: tuple[int, int] | None = None  # game only: its monitor's top-left


def read_front() -> Front | None:
    """What is in front; None when there is nothing readable, which changes nothing."""
    if not win32.IS_WINDOWS:
        return None
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return Front(True, False)
    exe = win32.foreground_exe()
    if exe is None:
        return None
    if not win32.exe_matches_poe(exe):
        return Front(False, False)
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    monitor = _user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return Front(False, True)
    return Front(False, True, (info.rcMonitor.left, info.rcMonitor.top))


def _screen_key(screen: QScreen) -> str:
    size = screen.geometry().size()
    return f"{screen.name()} {size.width()}x{size.height()} @{screen.devicePixelRatio():g}"


def _inside(pos: QPoint, size: QSize, area: QRect) -> QPoint:
    return clamp_to_screen(pos, size, area.adjusted(_MARGIN, _MARGIN, -_MARGIN, -_MARGIN))


def _saved_places(value: Any) -> dict[str, list[int]]:
    """The stored setting, less anything that isn't `{screen: [x, y]}`."""
    if not isinstance(value, dict):
        return {}
    return {
        key: list(at)
        for key, at in value.items()
        if isinstance(at, list | tuple) and len(at) == 2 and all(isinstance(n, int) for n in at)
    }


class OverlayWindow(QWidget):
    """Holds `panel`. `toggle` is the hotkey, `tick` the app's 1 s check and the on-screen one."""

    geometry_changed = Signal(object)  # {screen key: [x, y] from its corner}, to store
    visibility_changed = Signal(bool)

    def __init__(
        self,
        hotkeys: Any,
        *,
        geometry: Any = None,
        opacity: str = "solid",
        front: Callable[[], Front | None] = read_front,
        screens: Callable[[], list[QScreen]] = QApplication.screens,
    ) -> None:
        super().__init__()
        self.setWindowFlags(FLAGS)  # only here: changing them later would hide the window
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)  # it is never the active one
        self.setAccessibleName("Guide overlay")
        self.panel = OverlayPanel(self)
        self.setFixedSize(self.panel.size())
        self.hotkey: str | None = None
        self._hotkeys = hotkeys
        self._front = front
        self._screens = screens
        self._places = _saved_places(geometry)
        self._wanted = False  # the player has it open
        self._allowed = False  # the game, or poe-coach after it, is in front
        self._corner: tuple[int, int] | None = None  # of the game's monitor
        self._key = ""
        self._area = QRect()
        self._drag: tuple[QPoint, QPoint] | None = None  # pointer offset, where it started
        self.panel.close_requested.connect(self.dismiss)
        self.panel.flip_requested.connect(self._flip)
        self.watch = QTimer(self, interval=WATCH_MS)
        self.watch.timeout.connect(self.tick)
        self.set_opacity(opacity)

    # -- open and closed -------------------------------------------------------------------------

    def toggle(self) -> None:
        """The hotkey. Ignored unless the game is in front."""
        if not self._look_at_front():
            return
        # by what is on screen: a panel that is still waiting to come back is opened, not closed
        if self.isVisible():
            self.dismiss()
        else:
            self.open()

    def open(self) -> None:
        """Shows now if the game is in front, else as soon as it is."""
        self._wanted = True
        self.tick()

    def dismiss(self) -> None:
        """Closed by the player: stays closed, and ends a look and any pop-up."""
        self._wanted = self._allowed = False
        self.panel.reset()
        self._show(False)

    def tick(self) -> None:
        if not self._wanted:
            return
        if not self._look_at_front():
            self._show(False)
            return
        if self._drag is None:
            self._place()
        self._show(True)

    def shutdown(self) -> None:
        self.release_hotkey()
        self.dismiss()

    def _look_at_front(self) -> bool:
        now = self._front()
        if now is not None:
            # our own window keeps it up only if the game was in front just before
            self._allowed = now.game or (now.own and self._allowed)
            self._corner = now.corner or self._corner
        return self._allowed

    def _show(self, visible: bool) -> None:
        if not visible:
            self._drag = None
        if visible != self.isVisible():
            self.setVisible(visible)
            if visible:
                self.watch.start()
            else:
                self.watch.stop()
            self.visibility_changed.emit(visible)

    # -- hotkey ----------------------------------------------------------------------------------

    def register_hotkey(self, preferred: str = "Ctrl+G") -> str:
        """Returns what to tell the player: "" when `preferred` works. `hotkey` is what does."""
        from poecoach.ui.app import chord_to_win32  # app.py imports this module

        self.release_hotkey()
        names = tuple(dict.fromkeys((preferred, "Ctrl+G", "F6")))
        for name in names:
            chord = chord_to_win32(name)
            if chord and self._hotkeys.register(OVERLAY_HOTKEY_ID, *chord, self.toggle):
                self.hotkey = name
                self.panel.set_hotkey(name)
                if name == preferred:
                    return ""
                return f"{preferred} is used by another app. The guide overlay uses {name}."
        self.panel.set_hotkey("")
        taken = " and ".join(names)
        return (
            f"{taken} are used by another app. The guide overlay has no hotkey:"
            " open it from the tray icon."
        )

    def release_hotkey(self) -> None:
        self._hotkeys.unregister(OVERLAY_HOTKEY_ID)
        self.hotkey = None

    # -- look and place --------------------------------------------------------------------------

    def set_opacity(self, value: str) -> None:
        """ "see_through" is 92%; anything else is solid."""
        self.setWindowOpacity(SEE_THROUGH if value == "see_through" else 1.0)

    def _screen_of_game(self) -> QScreen:
        screens = self._screens()
        corner = QPoint(*self._corner) if self._corner else None
        return next((s for s in screens if s.geometry().topLeft() == corner), screens[0])

    def _place(self) -> None:
        """Size and place for the game's screen. Nothing moves while that stays the same."""
        screen = self._screen_of_game()
        area, key = screen.geometry(), _screen_key(screen)
        if self.isVisible() and (key, area) == (self._key, self._area):
            return
        if area.size() != self._area.size():
            self.panel.set_screen(area.width(), area.height())
            self.setFixedSize(self.panel.size())
        self._key, self._area = key, area
        default = area.topLeft() + QPoint(_INSET, int(area.height() * 0.14))
        saved = self._places.get(key)
        pos = area.topLeft() + QPoint(*saved) if saved else default
        if not area.intersects(QRect(pos, self.size())):
            pos = default
        self.move(_inside(pos, self.size(), area))

    def _remember(self) -> None:
        at = self.pos() - self._area.topLeft()
        self._places[self._key] = [at.x(), at.y()]
        self.geometry_changed.emit(dict(self._places))

    def _flip(self) -> None:
        area = self._area
        left = self.x() - area.x() + self.width() / 2 < area.width() / 2
        x = area.x() + (area.width() - self.width() - _INSET if left else _INSET)
        self.move(_inside(QPoint(x, self.y()), self.size(), area))
        self._remember()

    # -- dragging by the head --------------------------------------------------------------------
    # Moved by hand: what a system move does to focus over the game is not known.

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.panel.head.geometry().contains(
            event.position().toPoint()
        ):
            self._drag = (event.globalPosition().toPoint() - self.pos(), self.pos())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag:
            to = event.globalPosition().toPoint() - self._drag[0]
            self.move(_inside(to, self.size(), self._area))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag and event.button() == Qt.MouseButton.LeftButton:
            start, self._drag = self._drag[1], None
            if self.pos() != start:
                self._remember()
