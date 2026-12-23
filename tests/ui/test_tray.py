from __future__ import annotations

import pytest
from conftest import engine
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QSystemTrayIcon

from poecoach.core.models import LiveState
from poecoach.ui.tray import Tray, make_icon, tooltip_for


@pytest.fixture
def tray(qtbot):
    t = Tray()
    yield t
    t.hide()


def live(**kw):
    return LiveState(**{"character": "TestChar", "level": 45, "act": 3, "engine": engine(), **kw})


def test_menu_items_in_order(tray):
    labels = [a.text() if not a.isSeparator() else "---" for a in tray.menu.actions()]
    assert labels == [
        "Open poe-coach",
        "Show guide overlay",
        "Show last card",
        "Hide card",
        "---",
        "Pause card",
        "---",
        "Settings…",
        "Quit poe-coach",
    ]
    assert tray.open_action.font().bold()


def test_initial_enabled_states(tray):
    assert not tray.show_last_action.isEnabled()
    assert not tray.hide_card_action.isVisible()
    assert tray.pause_action.isCheckable() and not tray.pause_action.isChecked()


def test_show_last_enabled_after_a_card_and_hide_visible_while_shown(tray):
    tray.set_has_last_card(True)
    tray.set_card_visible(True)
    assert tray.show_last_action.isEnabled()
    assert tray.hide_card_action.isVisible()
    tray.set_card_visible(False)
    assert not tray.hide_card_action.isVisible()


def test_actions_emit_signals(tray, qtbot):
    tray.set_has_last_card(True)
    for action, signal in [
        (tray.open_action, tray.open_requested),
        (tray.overlay_action, tray.overlay_requested),
        (tray.show_last_action, tray.show_last_requested),
        (tray.hide_card_action, tray.hide_card_requested),
        (tray.settings_action, tray.settings_requested),
        (tray.quit_action, tray.quit_requested),
    ]:
        with qtbot.waitSignal(signal, timeout=500):
            action.trigger()


def test_left_and_double_click_open_main_window(tray, qtbot):
    for reason in (
        QSystemTrayIcon.ActivationReason.Trigger,
        QSystemTrayIcon.ActivationReason.DoubleClick,
    ):
        with qtbot.waitSignal(tray.open_requested, timeout=500):
            tray.activated.emit(reason)
    with qtbot.assertNotEmitted(tray.open_requested):
        tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)


def test_pause_toggles_and_updates_tooltip(tray, qtbot):
    tray.update_status(live(), False)
    with qtbot.waitSignal(tray.pause_toggled, timeout=500) as blocker:
        tray.pause_action.setChecked(True)
    assert blocker.args == [True]
    assert tray.toolTip() == "poe-coach · Card paused"
    tray.pause_action.setChecked(False)
    assert tray.toolTip() == "poe-coach · TestChar, level 45, Act 3"


def test_tooltip_strings():
    assert tooltip_for(live(), False, False) == "poe-coach · TestChar, level 45, Act 3"
    assert tooltip_for(LiveState(), False, False) == "poe-coach · Waiting for Path of Exile 2"
    assert tooltip_for(None, False, False) == "poe-coach · Waiting for Path of Exile 2"
    assert tooltip_for(live(), True, False) == "poe-coach · Card paused"
    assert tooltip_for(live(), False, True) == "poe-coach · Can't find the game log"
    assert tooltip_for(live(level=None, act=None), False, False) == "poe-coach · TestChar"


def test_icons_have_every_size():
    for paused in (False, True):
        for problem in (False, True):
            icon = make_icon(paused, problem)
            assert {s.width() for s in icon.availableSizes()} == {16, 20, 24, 32, 48, 64, 256}
            assert not icon.pixmap(32).isNull()


def _hsv_pixels(img, pred):
    return [
        (x, y)
        for y in range(img.height())
        for x in range(img.width())
        if img.pixelColor(x, y).alpha() > 200 and pred(img.pixelColor(x, y))
    ]


def _is_ember(c):
    return 20 <= c.hsvHue() <= 30 and c.hsvSaturationF() > 0.6


def test_paused_icon_has_no_ember_pixels_at_16():
    paused = make_icon(paused=True).pixmap(16).toImage()
    live = make_icon().pixmap(16).toImage()
    assert not _hsv_pixels(paused, _is_ember)
    assert _hsv_pixels(live, _is_ember)  # the check can see ember when it is there


def test_problem_icon_has_warn_pixels_bottom_right():
    from poecoach.ui.theme import WARN

    warn = QColor(WARN)
    for size in (16, 32):
        img = make_icon(problem=True).pixmap(size).toImage()
        hits = _hsv_pixels(img, lambda c: c.rgb() == warn.rgb())
        assert hits
        assert all(x >= size // 2 and y >= size // 2 for x, y in hits)
        assert not _hsv_pixels(make_icon().pixmap(size).toImage(), lambda c: c.rgb() == warn.rgb())


def test_problem_icon_differs_from_normal():
    normal = make_icon().pixmap(32).toImage()
    problem = make_icon(problem=True).pixmap(32).toImage()
    assert normal != problem
    assert make_icon(paused=True).pixmap(32).toImage() != normal
