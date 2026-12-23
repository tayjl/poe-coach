"""The windows that show the guide panel, or the strip in its place, over the game.

Window flags, game detection and the hide rule are those of the overlay probe the owner ran over
the real game. It never takes focus. The holder calls `tick`, which does nothing while the panel is
closed and neither the strip nor the one-time hint is due; while the panel is on screen it also
checks itself, so it leaves with the game. From outside it reads only which program is in front,
which monitor the game is on and whether the game's window still exists.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any, NamedTuple

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent, QScreen
from PySide6.QtWidgets import QApplication, QWidget

from poecoach.platform import win32
from poecoach.ui.card import clamp_to_screen
from poecoach.ui.character import Walk
from poecoach.ui.overlay import OverlayPanel
from poecoach.ui.overlaystrip import FLAGS, GuideStrip, hint_text, strip_text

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
    _user32.IsWindow.argtypes = [wintypes.HWND]

OVERLAY_HOTKEY_ID = 0x5045  # beside the card's 0x5044 and its Esc 0x5043
VIEW_HOTKEY_ID = 0x5046
HINT_MS = 8000
FULLSCREEN_AGAIN_S = 60
FULLSCREEN = "Set Path of Exile 2 to Windowed Fullscreen to see the overlay."
SEE_THROUGH = 0.92
WATCH_MS = 150  # on screen only: longer and it visibly lingers over other programs after Alt+Tab
_INSET = 16  # default distance from the side edge
_MARGIN = 8  # never closer to a screen edge than this


class Front(NamedTuple):
    own: bool  # one of poe-coach's windows
    game: bool
    corner: tuple[int, int] | None = None  # game only: its monitor's top-left
    hwnd: int | None = None  # game only: its window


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
        return Front(False, True, None, hwnd)
    return Front(False, True, (info.rcMonitor.left, info.rcMonitor.top), hwnd)


def window_exists(hwnd: int) -> bool:
    return win32.IS_WINDOWS and bool(_user32.IsWindow(hwnd))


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
    """Holds `panel` and `strip`, never both on screen. `toggle` is the hotkey, `tick` the app's
    1 s check and the on-screen one."""

    geometry_changed = Signal(object)  # {screen key: [x, y] from its corner}, to store
    visibility_changed = Signal(bool)  # the panel
    strip_shown = Signal()  # the strip or the hint appeared: a card on screen belongs above it
    hint_shown = Signal()  # the one-time hint has been used up
    # why gear isn't being copied for setup: "closed" by the player, "fullscreen", or "" when it is
    walk_paused = Signal(str)
    blocked = Signal(str)  # a hotkey was pressed in exclusive fullscreen: what to tell the player

    def __init__(
        self,
        hotkeys: Any,
        *,
        geometry: Any = None,
        opacity: str = "solid",
        text: str = "auto",
        strip: bool = False,
        hint: bool = False,  # still to be shown once
        front: Callable[[], Front | None] = read_front,
        screens: Callable[[], list[QScreen]] = QApplication.screens,
        exists: Callable[[int], bool] = window_exists,
        fullscreen: Callable[[], bool] = win32.is_exclusive_fullscreen,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__()
        self.setWindowFlags(FLAGS)  # only here: changing them later would hide the window
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)  # it is never the active one
        self.setAccessibleName("Guide overlay")
        self.panel = OverlayPanel(self)
        self.panel.set_text(text)
        self.strip = GuideStrip()
        self.setFixedSize(self.panel.size())
        self.hotkey: str | None = None
        self.view_hotkey: str | None = None
        self._hotkeys = hotkeys
        self._front = front
        self._screens = screens
        self._exists = exists
        self._fullscreen = fullscreen
        self._clock = clock
        self._told_at: float | None = None  # when `blocked` last went out
        self._game: int | None = None  # its window, once seen in front
        self._strip_on = strip
        self._hint_due = hint
        self._places = _saved_places(geometry)
        self._wanted = False  # the player has it open
        self._walking = False  # setup has it open, to show which gear to copy
        self._walk: str | None = None  # the `key` of the list setup has now
        self._walk_shut: str | None = None  # of the one the player closed: it stays closed
        self._walk_unseen = False  # the game is in exclusive fullscreen
        self._walk_told = ""  # as last sent by `walk_paused`
        self._game_front = False
        self._allowed = False  # the game, or poe-coach after it, is in front
        self._corner: tuple[int, int] | None = None  # of the game's monitor
        self._key = ""
        self._area = QRect()
        self._drag: tuple[QPoint, QPoint] | None = None  # pointer offset, where it started
        self.panel.close_requested.connect(self.dismiss)
        self.panel.flip_requested.connect(self._flip)
        self.watch = QTimer(self, interval=WATCH_MS)
        self.watch.timeout.connect(self.tick)
        self.hint_timer = QTimer(self, interval=HINT_MS, singleShot=True)
        self.hint_timer.timeout.connect(self._sync_strip)
        self.set_opacity(opacity)

    # -- open and closed -------------------------------------------------------------------------

    def toggle(self) -> None:
        """The hotkey. Ignored unless the game is in front."""
        if not self._look_at_front():
            return
        blocked = self._is_blocked()
        # by what is on screen: a panel that is still waiting to come back is opened, not closed
        if self.isVisible():
            self.dismiss()
        elif not blocked:
            self._use_up_hint()  # they know the hotkey
            self.open()

    def next_view(self) -> None:
        """The optional second hotkey: Next, Gear, Skills, Tree and round again."""
        if self.isVisible() and self._look_at_front() and not self._is_blocked():
            self.panel.next_view()

    def _is_blocked(self) -> bool:
        """Exclusive fullscreen: nothing can be drawn there. Said at most once a minute."""
        if not self._fullscreen():
            return False
        now = self._clock()
        if self._told_at is None or now - self._told_at >= FULLSCREEN_AGAIN_S:
            self._told_at = now
            self.blocked.emit(FULLSCREEN)
        return True

    def open(self) -> None:
        """Shows now if the game is in front, else as soon as it is."""
        self._wanted, self._walk_shut = True, None
        self.tick()
        self._tell_walk()

    @property
    def _open(self) -> bool:
        return self._wanted or (self._walking and not self._walk_unseen)

    def set_walk(self, walk: Walk | None) -> None:
        """Setup copies gear: the overlay opens by itself for it and goes with it. A list the
        player closed stays closed until they open the overlay again."""
        self._walk = walk.key if walk is not None else None
        self._walking = walk is not None and walk.key != self._walk_shut
        self.panel.set_walk(walk)
        self.tick()
        self._tell_walk()
        self._show(self.isVisible() and self._open)

    def check_walk(self) -> None:
        """Before a copy counts as worn: can the player see that it does?"""
        if self._walk is not None:
            self._look_at_front()
            self._tell_walk()

    def _tell_walk(self) -> None:
        if self._walk is not None and self._game_front:  # else it says nothing about the game
            self._walk_unseen = self._fullscreen()
        why = ""
        if self._walk is not None:
            why = "" if self._open else "fullscreen" if self._walking else "closed"
        if why != self._walk_told:
            self._walk_told = why
            self.walk_paused.emit(why)

    def dismiss(self) -> None:
        """Closed by the player: stays closed, and ends a look and any pop-up."""
        self._wanted = self._walking = False
        self._walk_shut = self._walk or self._walk_shut
        self._tell_walk()
        self.panel.reset()
        self._show(False)
        self._sync_strip()

    def _watching(self) -> bool:
        return (
            self._wanted
            or self._walking
            or self._strip_on
            or self._hint_due
            or self.hint_timer.isActive()
        )

    def tick(self) -> None:
        if not self._watching():
            return
        if self._look_at_front():
            self._tell_walk()
            if self._drag is None:
                self._place()
            self.panel.set_running(self._game is not None and self._exists(self._game))
            self._show(self._open)
            self._start_hint()
        else:
            self._show(False)
        self._sync_strip()

    def shutdown(self) -> None:
        self.release_hotkey()
        self._hotkeys.unregister(VIEW_HOTKEY_ID)
        self._strip_on = self._hint_due = False
        self.hint_timer.stop()
        self.dismiss()

    def _look_at_front(self) -> bool:
        now = self._front()
        if now is not None:
            # our own window keeps it up only if the game was in front just before
            self._allowed = now.game or (now.own and self._allowed)
            self._game_front = now.game
            self._corner = now.corner or self._corner
            self._game = now.hwnd or self._game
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

    # -- strip and hint --------------------------------------------------------------------------

    def set_strip(self, on: bool) -> None:
        self._strip_on = on
        self.tick()
        self._sync_strip()

    def _start_hint(self) -> None:
        # in exclusive fullscreen it would be used up unseen
        if self._hint_due and self.hotkey and not self._open and not self._fullscreen():
            self._use_up_hint()
            self.hint_timer.start()

    def _use_up_hint(self) -> None:
        self.hint_timer.stop()
        if self._hint_due:
            self._hint_due = False
            self.hint_shown.emit()

    def _sync_strip(self) -> None:
        """The hint or the strip, where the panel would be, while the panel isn't there."""
        said = None
        if self._allowed and not self._open:
            if self.hint_timer.isActive():
                said = hint_text(self.hotkey or "")
            elif self._strip_on:
                said = strip_text(self.panel.model)
        if said:
            self.strip.say(said, self.hotkey or "")
        if bool(said) != self.strip.isVisible():
            self.strip.setVisible(bool(said))
            if said:
                self.strip_shown.emit()
        if not self._watching():  # nothing looks at the front from here on
            self._allowed = False

    # -- hotkeys ---------------------------------------------------------------------------------

    def register_hotkey(self, preferred: str = "Ctrl+G") -> str:
        """Returns what to tell the player: "" when `preferred` works. `hotkey` is what does."""
        from poecoach.ui.app import chord_to_win32  # app.py imports this module

        self.release_hotkey()
        names = tuple(dict.fromkeys((preferred, "Ctrl+G", "F6")))
        for name in names:
            chord = chord_to_win32(name)
            if chord and self._hotkeys.register(OVERLAY_HOTKEY_ID, *chord, self.toggle):
                self._use_hotkey(name)
                if name == preferred:
                    return ""
                return f"{preferred} is used by another app. The guide overlay uses {name}."
        self.panel.set_hotkey("")
        taken = " and ".join(names)
        return (
            f"{taken} are used by another app. The guide overlay has no hotkey:"
            " open it from the tray icon."
        )

    def register_view_hotkey(self, text: str | None) -> str:
        """The optional `next_view` key; none for an empty `text`. Returns what to tell the
        player, "" when all is well."""
        from poecoach.ui.app import chord_to_win32  # app.py imports this module

        self._hotkeys.unregister(VIEW_HOTKEY_ID)
        self.view_hotkey = None
        if not text:
            return ""
        chord = chord_to_win32(text)
        own = chord_to_win32(self.hotkey) if self.hotkey else None
        if chord and chord == own:
            return f"{text} opens the guide overlay. The next view has no hotkey."
        if not chord or not self._hotkeys.register(VIEW_HOTKEY_ID, *chord, self.next_view):
            return f"{text} is used by another app. The next view has no hotkey."
        self.view_hotkey = text
        return ""

    def try_hotkey(self, kind: str, text: str) -> str | None:
        """Settings' trial of a key, kind "overlay" or "view". A taken one is reported and the
        old one kept."""
        from poecoach.ui.app import chord_to_win32

        if kind == "view":
            old = self.view_hotkey
            if not self.register_view_hotkey(text):
                return None
            self.register_view_hotkey(old)
        else:
            old, chord = self.hotkey, chord_to_win32(text)
            self.release_hotkey()
            if chord and self._hotkeys.register(OVERLAY_HOTKEY_ID, *chord, self.toggle):
                self._use_hotkey(text)
                return None
            back = chord_to_win32(old) if old else None
            if back and self._hotkeys.register(OVERLAY_HOTKEY_ID, *back, self.toggle):
                self._use_hotkey(old)
        return f"{text} is used by another app. Pick another."

    def _use_hotkey(self, name: str) -> None:
        self.hotkey = name
        self.panel.set_hotkey(name)
        self._sync_strip()

    def release_hotkey(self) -> None:
        self._hotkeys.unregister(OVERLAY_HOTKEY_ID)
        self.hotkey = None

    # -- look and place --------------------------------------------------------------------------

    def set_opacity(self, value: str) -> None:
        """ "see_through" is 92%; anything else is solid."""
        for window in (self, self.strip):
            window.setWindowOpacity(SEE_THROUGH if value == "see_through" else 1.0)

    def set_text(self, value: str) -> None:
        self.panel.set_text(value)
        self._place_again()

    def reset_place(self) -> None:
        """Back to the default place on every screen."""
        self._places = {}
        self._place_again()

    def apply_setting(self, key: str, value: Any) -> None:
        """A changed Overlay setting, at once. The hotkeys are already on: `try_hotkey`."""
        if key == "overlay.strip":
            self.set_strip(bool(value))
        elif key == "overlay.opacity":
            self.set_opacity(value)
        elif key == "overlay.text":
            self.set_text(value)
        elif key == "overlay.geometry" and not value:
            self.reset_place()

    def _screen_of_game(self) -> QScreen:
        screens = self._screens()
        corner = QPoint(*self._corner) if self._corner else None
        return next((s for s in screens if s.geometry().topLeft() == corner), screens[0])

    def _place(self) -> None:
        """Size and place for the game's screen. Nothing moves while that stays the same."""
        screen = self._screen_of_game()
        area, key = screen.geometry(), _screen_key(screen)
        shown = self.isVisible() or self.strip.isVisible()
        if shown and (key, area) == (self._key, self._area):
            return
        if area.size() != self._area.size():
            self.panel.set_screen(area.width(), area.height())
            self.setFixedSize(self.panel.size())
            self.strip.set_metrics(self.panel.body.m)
        self._key, self._area = key, area
        default = area.topLeft() + QPoint(_INSET, int(area.height() * 0.14))
        saved = self._places.get(key)
        pos = area.topLeft() + QPoint(*saved) if saved else default
        if not area.intersects(QRect(pos, self.size())):
            pos = default
        self.move(_inside(pos, self.size(), area))
        self.strip.move(self.pos())

    def _place_again(self) -> None:
        self._area = QRect()  # no screen's: the next placing does all of it
        if self.isVisible() or self.strip.isVisible():
            self._place()

    def _remember(self) -> None:
        at = self.pos() - self._area.topLeft()
        self._places[self._key] = [at.x(), at.y()]
        self.strip.move(self.pos())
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
