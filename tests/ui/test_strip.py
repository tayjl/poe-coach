"""S7a: the title strip (native-frame mode)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget

from poecoach.ui.strip import (
    CLEAR,
    CLOSE_TIP,
    NATIVE_HEIGHT,
    TAB_PAD,
    StatusPip,
    TitleStrip,
    status_for,
)
from poecoach.ui.theme import EMBER, MOLTEN, QSS

NAMES = ("Character", "Skills", "Tree", "Progress", "Loot", "Ask")
STATUSES = [status_for(paused, problem) for paused in (False, True) for problem in (False, True)]


@pytest.fixture(autouse=True)
def _qss(qapp):
    old = qapp.styleSheet()
    qapp.setStyleSheet(QSS)
    yield
    qapp.setStyleSheet(old)


@pytest.fixture
def pages(qtbot):
    tw = QTabWidget()
    for name in NAMES:
        tw.addTab(QWidget(), name)
    qtbot.addWidget(tw)
    return tw


def make(qtbot, pages, width=1180) -> TitleStrip:
    s = TitleStrip(pages)
    qtbot.addWidget(s)
    s.resize(width, s.height())
    s.show()
    QApplication.processEvents()
    return s


def focus(w: QWidget, reason: Qt.FocusReason) -> None:
    QApplication.sendEvent(w, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason))
    QApplication.sendEvent(w, QFocusEvent(QEvent.Type.FocusIn, reason))


def has_colour(w: QWidget, colour: str) -> bool:
    img: QImage = w.grab().toImage()
    want = colour.lstrip("#").lower()
    return any(
        f"{img.pixelColor(x, y).rgb() & 0xFFFFFF:06x}" == want
        for x in range(img.width())
        for y in range(img.height())
    )


@pytest.mark.parametrize("width", [960, 1040, 1180, 1301])
def test_tabs_are_whole_pixels_and_do_not_overlap(qtbot, pages, width):
    s = make(qtbot, pages, width)
    rects = [s.tabs.tabRect(i) for i in range(s.tabs.count())]
    assert all(float(r.x()).is_integer() and r.width() > 0 for r in rects)
    for a, b in zip(rects, rects[1:], strict=False):
        assert a.right() < b.left()  # QRect.right() is the last pixel
    assert all(r.y() == 0 for r in rects)


@pytest.mark.parametrize("width", [1039, 1180, 1301])
def test_tab_row_is_centred_on_the_window(qtbot, pages, width):
    s = make(qtbot, pages, width)
    first = s.tabs.mapTo(s, s.tabs.tabRect(0).topLeft()).x()
    last = s.tabs.mapTo(s, s.tabs.tabRect(s.tabs.count() - 1).topRight()).x() + 1
    assert abs((first + last) / 2 - width / 2) <= 1


def test_seam_segment_is_the_selected_tab_wide(qtbot, pages):
    s = make(qtbot, pages)
    r = s.tabs.tabRect(0)
    assert r.width() == s.tabs.tabSizeHint(0).width() and r.width() > TAB_PAD
    assert abs(r.width() - 140) <= 1  # ceil(111.1) + 28
    # the EMBER seam is painted across exactly that rect
    img = s.tabs.grab().toImage()
    y = s.tabs.height() - 1
    ember = [x for x in range(img.width()) if img.pixelColor(x, y).name() == EMBER.lower()]
    assert (ember[0], ember[-1]) == (r.left(), r.right())


def test_hover_seam_is_iron_and_other_tabs_have_none(qtbot, pages):
    s = make(qtbot, pages)
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(s.tabs.tabRect(2).center()),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(s.tabs, move)
    QApplication.processEvents()
    img = s.tabs.grab().toImage()
    y = s.tabs.height() - 1
    assert img.pixelColor(s.tabs.tabRect(2).center().x(), y).name() == "#7f766d"
    assert img.pixelColor(s.tabs.tabRect(3).center().x(), y).name() != "#7f766d"


def test_keys_move_and_wrap(qtbot, pages):
    s = make(qtbot, pages)
    s.tabs.setFocus()
    key = lambda k: QTest.keyClick(s.tabs, k)  # noqa: E731
    key(Qt.Key.Key_End)
    assert pages.currentIndex() == 5
    key(Qt.Key.Key_Right)
    assert pages.currentIndex() == 0
    key(Qt.Key.Key_Left)
    assert pages.currentIndex() == 5
    key(Qt.Key.Key_Home)
    assert pages.currentIndex() == 0


def test_tabs_and_pages_sync_both_ways(qtbot, pages):
    s = make(qtbot, pages)
    pages.setCurrentIndex(3)
    assert s.tabs.currentIndex() == 3
    s.tabs.setCurrentIndex(1)
    assert pages.currentIndex() == 1
    assert [s.tabs.accessibleTabName(i) for i in range(6)] == list(NAMES)


def test_mouse_focus_draws_no_ring_and_tab_focus_does(qtbot, pages):
    s = make(qtbot, pages)
    for w in (s.tabs, s.star, s.buttons[0]):
        focus(w, Qt.FocusReason.MouseFocusReason)
        assert not w.focus_visible and not has_colour(w, MOLTEN)
        focus(w, Qt.FocusReason.TabFocusReason)
        assert w.focus_visible and has_colour(w, MOLTEN)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("width", range(960, 1201, 10))
def test_no_strip_parts_overlap_at_any_width(qtbot, pages, width, native):
    s = make(qtbot, pages, width)
    s.set_native(native)
    QApplication.processEvents()
    parts = {"tabs": s.tabs, "status": s.status, "cog": s.cog}
    if not s.wordmark.isHidden():
        parts["wordmark"] = s.wordmark
    if not native:
        parts |= {f"button{i}": b for i, b in enumerate(s.buttons)}
    rects = {k: w.geometry() for k, w in parts.items()}
    names = list(rects)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            assert not rects[a].intersects(rects[b]), (a, b, rects[a], rects[b])
    assert rects["status"].right() < s.width() - (0 if native else 3 * 46) + 1
    if not s.status.text_visible:  # the words survive as tooltip and accessible name
        assert s.status.toolTip() == s.status.accessibleName() == "Reading Client.txt"
    for text, level in STATUSES:
        s.set_status(text, level)
        QApplication.processEvents()
        if s.status.text_visible:
            assert s.status.geometry().left() - s.tabs.geometry().right() - 1 >= CLEAR, (
                text,
                width,
            )
        else:
            assert s.status.toolTip() == s.status.accessibleName() == text


@pytest.mark.parametrize("width", range(1060, 1095, 2))
def test_status_change_rechecks_room_beside_the_tabs(qtbot, pages, width):
    s = make(qtbot, pages, width)
    s.set_status(*status_for(True, False))
    s.resize(width + 1, s.height())  # a resize settles visibility for the narrower text
    s.resize(width, s.height())
    s.set_status(*status_for(False, False))
    QApplication.processEvents()
    if s.status.text_visible:
        assert s.status.geometry().left() - s.tabs.geometry().right() - 1 >= CLEAR


def test_status_text_follows_the_room_beside_the_tabs(qtbot, pages):
    assert (
        make(qtbot, pages, 1000).status.text_visible is False
    )  # custom: tabs + buttons are in the way
    assert make(qtbot, pages, 1300).status.text_visible is True
    narrow = make(qtbot, pages, 960)
    narrow.set_native(True)
    assert narrow.status.text_visible is True  # no buttons, so the text fits
    assert make(qtbot, pages, 1039).wordmark.isHidden()
    assert not make(qtbot, pages, 1180).wordmark.isHidden()


def test_native_mode_is_40px_without_wordmark_or_buttons(qtbot, pages):
    s = make(qtbot, pages)
    assert s.height() == 44 and not any(b.isHidden() for b in s.buttons)
    s.set_native(True)
    assert s.height() == NATIVE_HEIGHT
    assert s.wordmark.isHidden() and all(b.isHidden() for b in s.buttons)
    s.set_native(False)
    assert s.height() == 44


def test_status_levels_and_accessibility_name(qtbot, pages):
    s = make(qtbot, pages)
    assert status_for(False, False) == ("Reading Client.txt", "good")
    assert status_for(True, False) == ("Card paused", "idle")
    assert status_for(True, True) == ("No Client.txt yet", "warn")
    s.set_status("Card paused", "idle")
    assert s.status.accessibleName() == "Card paused"
    assert isinstance(s.status, StatusPip)


def test_star_button_menu(qtbot, pages):
    s = make(qtbot, pages)
    assert s.star.accessibleName() == "poe-coach menu"
    texts = [a.text() for a in s.menu.actions() if not a.isSeparator()]
    assert texts == ["Show last card", "Pause card", "Settings…", "Hide to tray", "Quit poe-coach"]
    assert s.settings_action.shortcut().toString() == "Ctrl+,"
    assert not s.show_last_action.isEnabled()
    s.pause_action.trigger()
    assert s.pause_action.text() == "Resume card"
    s.set_paused(False)
    assert s.pause_action.text() == "Pause card"


def test_alt_m_opens_the_menu(qtbot, pages):
    s = make(qtbot, pages)
    s.activateWindow()
    qtbot.waitUntil(s.isActiveWindow)
    assert not s.menu.isVisible()
    QTest.keyClick(s, Qt.Key.Key_M, Qt.KeyboardModifier.AltModifier)
    qtbot.waitUntil(s.menu.isVisible)
    s.menu.hide()


def test_window_buttons(qtbot, pages):
    s = make(qtbot, pages)
    mn, mx, close = s.buttons
    assert [b.accessibleName() for b in s.buttons] == ["Minimise", "Maximise", "Close to tray"]
    assert close.toolTip() == CLOSE_TIP
    assert all(b.width() == 46 and b.height() == 44 for b in s.buttons)
    s.set_maximised(True)
    assert mx.accessibleName() == "Restore"
    seen = []
    s.minimise_requested.connect(lambda: seen.append("min"))
    s.maximise_requested.connect(lambda: seen.append("max"))
    s.close_requested.connect(lambda: seen.append("close"))
    for b in s.buttons:
        b.click()
    assert seen == ["min", "max", "close"]


def test_every_glyph_paints_something(qtbot, pages):
    s = make(qtbot, pages)
    for b in s.buttons:
        assert not b._glyph().isEmpty()
        assert b._glyph().boundingRect().size().toSize().width() <= 10
    s.set_maximised(True)
    assert s.buttons[1]._glyph().boundingRect().width() == 10
