"""The guide overlay's window: flags, hotkey, the hide rule and placing. Screens and the program in
front are faked; one test uses a real window of its own, in a process of its own."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from conftest import FakeHotkeys, FakeWin32  # also sets QT_QPA_PLATFORM=offscreen
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget
from test_overlay import STAGES

from poecoach.core.guidepanel import GuidePanel
from poecoach.platform import win32
from poecoach.ui.app import HotkeyHub
from poecoach.ui.overlaywindow import OVERLAY_HOTKEY_ID, Front, OverlayWindow

CTRL_G = (win32.MOD_CONTROL, ord("G"))
F6 = (0, 0x75)


class Screen:
    def __init__(self, name, x, y, w, h, dpr=1.0):
        self._name, self.rect, self.dpr = name, QRect(x, y, w, h), dpr

    def name(self):
        return self._name

    def geometry(self):
        return QRect(self.rect)

    def devicePixelRatio(self):  # noqa: N802
        return self.dpr


class Desk:
    """What is in front, and the screens there are."""

    def __init__(self, *screens):
        self.screens = list(screens) or [Screen("one", 0, 0, 1920, 1080)]
        self.front: Front | None = None
        self.reads = 0
        self.game()

    def game(self, screen=0):
        corner = self.screens[screen].geometry().topLeft()
        self.front = Front(False, True, (corner.x(), corner.y()))

    def other(self):
        self.front = Front(False, False)

    def own(self):
        self.front = Front(True, False)

    def read(self):
        self.reads += 1
        return self.front


@pytest.fixture
def make(qapp):
    made = []

    def build(desk=None, hotkeys=None, **kw):
        desk = desk or Desk()
        window = OverlayWindow(
            hotkeys or FakeHotkeys(), front=desk.read, screens=lambda: desk.screens, **kw
        )
        made.append(window)
        return window, desk

    yield build
    for window in made:
        window.shutdown()
        window.deleteLater()


def _looking(window):
    window.panel.set_panel(GuidePanel(status="level_unknown", stages=STAGES))
    window.panel.step_stage(1)
    window.panel.head.help.click()  # a pop-up
    assert window.panel.looking and window.panel.pointer_timer.isActive()


def test_flags_never_take_focus_or_pass_clicks(make):
    window, _ = make()
    flags = window.windowFlags()
    for wanted in (
        Qt.WindowType.Tool,
        Qt.WindowType.FramelessWindowHint,
        Qt.WindowType.WindowStaysOnTopHint,
        Qt.WindowType.WindowDoesNotAcceptFocus,
    ):
        assert flags & wanted == wanted
    assert not flags & Qt.WindowType.WindowTransparentForInput
    assert window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert not window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert window.size() == window.panel.size()
    takers = [w for w in window.findChildren(QWidget) if w.focusPolicy() != Qt.FocusPolicy.NoFocus]
    assert takers == []


def test_opacity(make):
    window, _ = make(opacity="see_through")
    assert window.windowOpacity() == pytest.approx(0.92, abs=0.005)
    window.set_opacity("solid")
    assert window.windowOpacity() == 1.0
    window.set_opacity(0.9)  # the value the old setting held
    assert window.windowOpacity() == 1.0


def test_toggle_fifty_times(make):
    window, _ = make()
    seen = []
    window.visibility_changed.connect(seen.append)
    assert not window.isVisible()
    for n in range(50):
        window.toggle()
        assert window.isVisible() is (n % 2 == 0)
    assert seen == [True, False] * 25


def test_hides_away_from_the_game_and_returns(make):
    window, desk = make()
    window.toggle()
    _looking(window)
    desk.other()
    window.tick()
    assert not window.isVisible()
    assert not window.panel.pointer_timer.isActive()
    window.toggle()  # ignored: the game is not in front
    assert not window.isVisible()
    desk.game()
    window.tick()
    assert window.isVisible()
    assert window.panel.looking  # the player did not ask for that hide


def test_own_window_keeps_it_only_after_the_game(make):
    window, desk = make()
    window.toggle()
    desk.own()
    window.tick()
    assert window.isVisible()
    desk.other()
    window.tick()
    desk.own()
    window.tick()
    assert not window.isVisible()


def test_unreadable_front_changes_nothing(make):
    window, desk = make()
    window.toggle()
    desk.front = None
    window.tick()
    assert window.isVisible()


def test_opened_away_from_the_game_waits_for_it(make):
    window, desk = make()
    desk.other()
    window.toggle()
    window.tick()
    assert not window.isVisible()
    window.open()  # the tray entry
    assert not window.isVisible()
    desk.game()
    window.tick()
    assert window.isVisible()


@pytest.mark.parametrize("how", ["hotkey", "button"])
def test_closed_by_the_player_stays_closed(make, how):
    window, desk = make()
    window.toggle()
    _looking(window)
    if how == "hotkey":
        window.toggle()
    else:
        window.panel.head.close_.click()
    assert not window.isVisible()
    assert not window.panel.looking
    assert not window.panel.pointer_timer.isActive()
    reads = desk.reads
    for front in (desk.other, desk.game):
        front()
        window.tick()
    assert not window.isVisible()
    assert desk.reads == reads  # closed: not even the foreground check


class Paints(QObject):
    def __init__(self, window):
        super().__init__()
        self.count = 0
        for widget in (window, *window.findChildren(QWidget)):
            widget.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        self.count += event.type() == QEvent.Type.Paint
        return False


def test_no_paint_while_hidden_or_unchanged(make, qapp):
    window, desk = make()
    window.toggle()
    qapp.processEvents()
    paints = Paints(window)
    for _ in range(5):
        window.tick()
        qapp.processEvents()
    assert paints.count == 0  # open, nothing changing
    desk.other()
    window.tick()
    window.panel.set_panel(GuidePanel(status="no_guide"))
    window.tick()
    qapp.processEvents()
    assert paints.count == 0


@pytest.mark.parametrize(
    "w, h, dpr, size",
    [
        (1920, 1080, 1.0, (360, 640)),
        (1536, 864, 1.25, (300, 536)),
        (1280, 720, 1.5, (300, 446)),
        (2560, 1440, 1.0, (420, 740)),
    ],
)
def test_size_and_default_place(make, w, h, dpr, size):
    window, _ = make(Desk(Screen("one", 0, 0, w, h, dpr)))
    window.toggle()
    assert (window.width(), window.height()) == size
    assert window.x() == 16
    assert window.y() == min(int(h * 0.14), h - size[1] - 8)


@pytest.mark.parametrize("w, h, dpr", [(1920, 1080, 1.0), (1536, 864, 1.25), (1280, 720, 1.5)])
@pytest.mark.parametrize("saved", [[-40, -40], [5000, 5000], [100_000, 0]])
def test_saved_place_stays_on_the_second_screen(make, w, h, dpr, saved):
    second = Screen("two", 2560, 0, w, h, dpr)
    desk = Desk(Screen("one", 0, 0, 2560, 1440), second)
    desk.game(1)
    window, _ = make(desk, geometry={f"two {w}x{h} @{dpr:g}": saved})
    window.toggle()
    assert second.geometry().adjusted(8, 8, -8, -8).contains(window.geometry())


def test_follows_the_game_to_another_screen_and_scaling(make):
    desk = Desk(Screen("one", 0, 0, 1920, 1080), Screen("two", 1920, 0, 2560, 1440))
    window, _ = make(desk)
    window.toggle()
    assert window.pos().x() == 16
    desk.game(1)
    window.tick()
    assert (window.pos().x(), window.width()) == (1936, 420)
    desk.screens[1] = Screen("two", 1920, 0, 1280, 720, 1.5)
    window.tick()
    assert (window.width(), window.height()) == (300, 446)
    assert desk.screens[1].geometry().contains(window.geometry())


def _drag(window, by):
    head = window.panel.head.geometry()
    start = QPoint(head.x() + 60, head.y() + 10)
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(window.windowHandle(), left, pos=start)
    QTest.mouseMove(window.windowHandle(), start + by)
    # the window has moved under the pointer: the same screen point, in its new coordinates
    QTest.mouseRelease(window.windowHandle(), left, pos=window.mapFromGlobal(window.pos() + start))


def test_drag_by_the_head_is_clamped_and_remembered(make):
    window, desk = make(geometry={"junk": "x", "bad": [1]})
    stored = []
    window.geometry_changed.connect(stored.append)
    window.toggle()
    before = window.pos()
    _drag(window, QPoint(200, 30))
    assert window.pos() == before + QPoint(200, 30)
    assert stored[-1] == {"one 1920x1080 @1": [window.x(), window.y()]}
    _drag(window, QPoint(-5000, -5000))
    assert window.pos() == QPoint(8, 8)
    window.toggle()
    window.toggle()
    assert window.pos() == QPoint(8, 8)
    again, _ = make(desk, geometry=stored[-1])
    again.toggle()
    assert again.pos() == QPoint(8, 8)


def test_only_the_head_drags(make):
    window, _ = make()
    window.toggle()
    before = window.pos()
    at = window.panel.foot.geometry().center()
    QTest.mousePress(window.windowHandle(), Qt.MouseButton.LeftButton, pos=at)
    QTest.mouseMove(window.windowHandle(), at + QPoint(90, -90))
    QTest.mouseRelease(window.windowHandle(), Qt.MouseButton.LeftButton, pos=at)
    assert window.pos() == before


def test_flip_goes_to_the_other_edge_and_back(make):
    window, _ = make()
    stored = []
    window.geometry_changed.connect(stored.append)
    window.toggle()
    y = window.y()
    window.panel.head.flip.click()
    assert window.pos() == QPoint(1920 - 360 - 16, y)
    window.panel.head.flip.click()
    assert window.pos() == QPoint(16, y)
    assert len(stored) == 2


@pytest.mark.parametrize(
    "taken, key, words",
    [
        ((), "Ctrl+G", ()),
        ((CTRL_G,), "F6", ("Ctrl+G is used", "uses F6")),
        ((CTRL_G, F6), None, ("Ctrl+G and F6", "no hotkey")),
    ],
)
def test_hotkey_fallback_and_release(make, taken, key, words):
    fake = FakeWin32()
    fake.taken = set(taken)
    hub = HotkeyHub(fake)
    window, _ = make(hotkeys=hub)
    message = window.register_hotkey()
    assert window.hotkey == key
    assert bool(message) == bool(words) and all(part in message for part in words)
    if key:
        assert fake.registered == {OVERLAY_HOTKEY_ID: CTRL_G if key == "Ctrl+G" else F6}
        hub.dispatch(OVERLAY_HOTKEY_ID)
        assert window.isVisible()
    window.shutdown()
    assert fake.registered == {} and window.hotkey is None and not window.isVisible()
    assert not window.watch.isActive()


def test_leaves_with_the_game_without_the_holders_tick(make, qtbot):
    window, desk = make()
    assert window.watch.interval() <= 150 and not window.watch.isActive()
    window.toggle()
    assert window.watch.isActive()
    desk.other()
    qtbot.waitUntil(lambda: not window.isVisible())  # no tick() from the test
    assert not window.watch.isActive()  # hidden: the holder's 1 s check brings it back
    desk.game()
    window.tick()
    assert window.watch.isActive()


@pytest.mark.parametrize("how", ["dismiss", "shutdown"])
def test_no_check_while_closed(make, qtbot, how):
    window, desk = make()
    window.toggle()
    getattr(window, how)()
    reads = desk.reads
    qtbot.wait(400)
    assert not window.watch.isActive() and desk.reads == reads


_REAL = """
import ctypes, json
from ctypes import wintypes
from PySide6.QtWidgets import QApplication
from poecoach.ui.overlaywindow import Front, OverlayWindow

class NoHotkeys:
    def unregister(self, _): pass

app = QApplication([])
user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
window = OverlayWindow(NoHotkeys(), front=lambda: Front(False, True, (0, 0)))
window.open()
app.processEvents()
hwnd = int(window.winId())
window.move(window.x() + 40, window.y() + 40)
app.processEvents()
# asks our own window what a left click would do to focus: HTCLIENT, WM_LBUTTONDOWN
answer = user32.SendMessageW(hwnd, 0x0021, hwnd, 1 | (0x0201 << 16))
out = {
    "style": user32.GetWindowLongW(hwnd, -20),
    "mouse_activate": answer,
    "active": window.isActiveWindow(),
    "in_front": user32.GetForegroundWindow() == hwnd,
}
window.set_opacity("see_through")
out["see_through"] = user32.GetWindowLongW(hwnd, -20)
window.shutdown()
print(json.dumps(out))
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 window styles")
def test_real_window_does_not_take_focus():
    env = {**os.environ, "QT_QPA_PLATFORM": "windows"}
    run = subprocess.run(
        [sys.executable, "-c", _REAL], env=env, capture_output=True, text=True, timeout=60
    )
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.splitlines()[-1])
    noactivate, topmost, tool, transparent, layered = 0x08000000, 0x8, 0x80, 0x20, 0x80000
    assert out["style"] & (noactivate | topmost | tool) == noactivate | topmost | tool
    assert not out["style"] & transparent
    assert out["see_through"] & (noactivate | layered) == noactivate | layered
    assert not out["see_through"] & transparent
    assert out["mouse_activate"] == 3  # MA_NOACTIVATE
    assert not out["active"] and not out["in_front"]


def test_hotkey_opens_an_auto_hidden_panel(make):
    window, desk = make()
    window.toggle()
    desk.other()
    window.tick()
    desk.game()  # Ctrl+G before the next tick
    window.toggle()
    assert window.isVisible()


def test_hotkey_after_a_tray_open_that_is_still_waiting_shows_it(make):
    window, desk = make()
    desk.other()
    window.open()
    desk.game()
    window.toggle()
    assert window.isVisible()


def test_cut_off_names_have_tooltips_without_focus(make):
    window, _ = make()
    assert window.testAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
