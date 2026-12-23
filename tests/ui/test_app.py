from __future__ import annotations

import logging
import sqlite3
import ssl
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import truststore
from conftest import CardResult, bar, fast, item_name, make_pair, ok
from PySide6.QtCore import QPoint, QRect, Qt, QThreadPool, QTimer
from PySide6.QtGui import QScreen
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid
from test_character import live
from test_overlay import sample

from poecoach.core.guidepanel import GuidePanel
from poecoach.core.models import Finding, LiveState, SnapshotRef, WornConflict
from poecoach.core.services import BackupError, PageData, Services
from poecoach.platform import win32 as real_win32
from poecoach.ui import app as app_module
from poecoach.ui.answerview import CLICK_GUARD_MS
from poecoach.ui.app import (
    CARD_HOTKEY_ID,
    FULLSCREEN_TIP,
    OVERLAY_WAITS,
    CardController,
    HotkeyHub,
    PoeCoachApp,
    chord_to_win32,
)
from poecoach.ui.card import ESC_HOTKEY_ID, MOUSE_AWAY_MS, TIMEOUT_MS, CardView
from poecoach.ui.overlaywindow import OVERLAY_HOTKEY_ID, Front

PATIENT = 30_000  # ms: ends a hung test, never a speed limit


@pytest.fixture
def controller(qtbot, card, services, hotkeys, win32, cursor, clock):
    c = CardController(
        services, card, hotkeys, win32=win32, cursor_pos=cursor, clock=clock, pool=QThreadPool()
    )
    yield c
    services.hang.set()
    c._pool.waitForDone(PATIENT)
    c._cancel_pending()  # an answer still in the event queue must not reach a deleted card


def wait_visible(qtbot, card, timeout=PATIENT):
    qtbot.waitUntil(card.isVisible, timeout=timeout)


def test_copy_in_game_shows_verdict(qtbot, controller, card, services):
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    wait_visible(qtbot, card)
    assert bar(card) == "▲ Better"
    assert services.evaluated == ["Rarity: Rare\nItem"]


def test_copy_outside_game_is_ignored(controller, card, services, win32):
    win32.poe_foreground = False
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    assert services.evaluated == [] and not card.isVisible()


def test_empty_clipboard_is_ignored(controller, services):
    controller.on_clipboard_changed("   ")
    assert services.evaluated == []


def test_paused_shows_no_card(controller, card, services):
    controller.set_paused(True)
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    assert services.evaluated == [] and not card.isVisible()
    controller.on_hotkey()
    assert not card.isVisible()


def test_not_item_shows_no_card(qtbot, controller, card, services):
    services.default = CardResult("not_item")
    controller.on_clipboard_changed("some text")
    qtbot.waitUntil(lambda: bool(services.evaluated), timeout=PATIENT)
    qtbot.wait(100)
    assert not card.isVisible()


def test_the_card_does_not_wait_for_anything_but_the_fast_pass(qtbot, services, win32, hotkeys):
    """Through the real QClipboard signal. The order of events, not a clock: the PC is busy."""
    release = threading.Event()

    def check(text, result):
        release.wait(PATIENT / 1000)
        return result

    services.check_item = check
    services.default = fast()
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    clipboard = QApplication.clipboard()
    started: list[bool] = []  # connected after the app's own slot, so it runs after it
    clipboard.dataChanged.connect(lambda: started.append(app.controller._loading.isActive()))
    clipboard.setText("Rarity: Rare\nSome Ring")
    qtbot.waitUntil(lambda: bool(started), timeout=PATIENT)
    assert started[0], "the copy was not evaluated at once"
    qtbot.waitUntil(lambda: app.card.view is not None and app.card.view.checking, timeout=PATIENT)
    assert app.card.isVisible() and not release.is_set()  # up while PoB is still at work
    release.set()
    app.card.close_card()


def test_slow_fake_shows_checking_then_verdict(qtbot, controller, card, services):
    services.delay_s = 0.4
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    assert not card.isVisible()  # nothing before 120 ms
    qtbot.waitUntil(lambda: bar(card) == "⋯ Checking", timeout=PATIENT)
    assert item_name(card) == "" and card.height() == 180  # as high as the answer will be
    qtbot.waitUntil(lambda: bar(card) == "▲ Better", timeout=PATIENT)


def test_hanging_fake_shows_too_slow_at_2s(qtbot, controller, card, services):
    services.hanging = True
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    qtbot.waitUntil(lambda: card.isVisible() and bar(card) == "? Too slow", timeout=PATIENT)
    assert "too long" in card.plain.reason_label.text()
    services.hang.set()


def test_exception_in_evaluation_shows_cant_read(qtbot, controller, card, services):
    def boom(_text):
        raise RuntimeError("engine down")

    services.evaluate_item_text = boom
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    wait_visible(qtbot, card)
    assert bar(card) == "? Can't read item"


def test_same_item_again_uses_cache_and_double_signal_is_ignored(
    qtbot, controller, card, services, clock
):
    services.default = ok()
    controller.on_clipboard_changed("A")
    wait_visible(qtbot, card)
    clock.now += 100
    controller.on_clipboard_changed("A")  # Windows fires dataChanged twice
    clock.now += 1000
    card.close_card()
    controller.on_clipboard_changed("A")
    assert card.isVisible()  # synchronous: from the cache
    assert services.evaluated == ["A"]


def test_new_copy_replaces_content_while_visible(qtbot, controller, card, services, clock):
    services.results["B"] = ok("worse", item="Dread Charm")
    controller.on_clipboard_changed("A")
    wait_visible(qtbot, card)
    clock.now += 1000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: bar(card) == "▼ Worse", timeout=PATIENT)
    assert item_name(card) == "Dread Charm"


def test_stale_result_is_dropped(qtbot, controller, card, services, clock):
    services.delay_s = 0.3
    services.results["B"] = ok("worse")
    controller.on_clipboard_changed("A")
    clock.now += 1000
    services.delay_s = 0
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: bar(card) == "▼ Worse", timeout=PATIENT)
    qtbot.wait(500)
    assert bar(card) == "▼ Worse"


def test_show_last_card_opens_in_active_mode(qtbot, controller, card, services):
    services.last = ok("worse", item="Boots")
    controller.show_last()
    assert card.isVisible() and card.active_mode
    assert bar(card) == "▼ Worse"


def test_show_last_card_with_none_does_nothing(controller, card):
    controller.show_last()
    assert not card.isVisible()


# -- hotkey mode --------------------------------------------------------------------------------


def hotkey_mode(services, controller, key="Ctrl+Shift+Q"):
    services.settings.update({"card.trigger": "hotkey", "card.hotkey": key})
    return controller.reload_settings()


def test_hotkey_mode_copy_does_not_show_until_hotkey(qtbot, controller, card, services, hotkeys):
    assert hotkey_mode(services, controller) is None
    assert hotkeys.chords[CARD_HOTKEY_ID] == (
        real_win32.MOD_CONTROL | real_win32.MOD_SHIFT,
        ord("Q"),
    )
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    qtbot.wait(50)
    assert not card.isVisible() and services.evaluated == []
    hotkeys.press(CARD_HOTKEY_ID)
    wait_visible(qtbot, card)
    assert bar(card) == "▲ Better"


def test_hotkey_with_nothing_copied_shows_no_item(controller, card, services, hotkeys):
    hotkey_mode(services, controller)
    hotkeys.press(CARD_HOTKEY_ID)
    assert bar(card) == "? No item"
    assert card.plain.reason_label.text() == "Copy an item in the game first (Ctrl+C)."


def test_hotkey_after_30s_shows_no_item(controller, card, services, hotkeys, clock):
    hotkey_mode(services, controller)
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    clock.now += 30_001
    hotkeys.press(CARD_HOTKEY_ID)
    assert bar(card) == "? No item"
    assert services.evaluated == []


def test_hotkey_mode_without_key_keeps_copy_mode(qtbot, controller, card, services, hotkeys):
    services.settings["card.trigger"] = "hotkey"
    assert controller.reload_settings() is None
    assert CARD_HOTKEY_ID not in hotkeys.callbacks
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    wait_visible(qtbot, card)


def test_switching_back_to_copy_unregisters_hotkey(controller, services, hotkeys):
    hotkey_mode(services, controller)
    services.settings["card.trigger"] = "copy"
    controller.reload_settings()
    assert CARD_HOTKEY_ID not in hotkeys.callbacks


def test_try_hotkey_failure_restores_previous(controller, services, hotkeys):
    hotkey_mode(services, controller, "Ctrl+Shift+Q")
    hotkeys.fail = True
    err = controller.try_hotkey("Ctrl+Shift+W")
    assert err == "Another app already uses Ctrl+Shift+W. Choose another key."
    hotkeys.fail = False
    controller.try_hotkey("Ctrl+Shift+Q")
    assert hotkeys.chords[CARD_HOTKEY_ID][1] == ord("Q")


# -- exclusive fullscreen tip ------------------------------------------------------------------


def test_fullscreen_tip_once_and_remembered(qtbot, controller, services, win32, clock):
    win32.exclusive_fullscreen = True
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("A")
    clock.now += 1000
    controller.on_clipboard_changed("B")
    assert tips == [FULLSCREEN_TIP]
    assert services.settings["ui.fullscreen_tip_shown"] is True


def test_fullscreen_tip_not_shown_when_already_shown(controller, services, win32):
    win32.exclusive_fullscreen = True
    services.settings["ui.fullscreen_tip_shown"] = True
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("A")
    assert tips == []


def test_no_tip_in_windowed_mode(controller, win32):
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("A")
    assert tips == []


# -- app shell and hub -------------------------------------------------------------------------


def test_chord_to_win32():
    assert chord_to_win32("Ctrl+Alt+F5") == (
        real_win32.MOD_CONTROL | real_win32.MOD_ALT,
        0x74,
    )
    assert chord_to_win32("F1") == (0, 0x70)
    assert chord_to_win32("") is None


def test_hotkey_hub_registers_dispatches_and_unregisters(win32):
    hub = HotkeyHub(win32)
    hits = []
    assert hub.register(7, 2, 0x51, lambda: hits.append(1))
    assert win32.registered == {7: (2, 0x51)}
    hub.dispatch(7)
    assert hits == [1]
    win32.taken.add((2, 0x52))
    assert not hub.register(8, 2, 0x52, lambda: None)
    hub.close()
    assert win32.registered == {}


def test_esc_goes_through_hub_while_card_unpinned(qtbot, services, win32):
    app = PoeCoachApp(services, win32=win32)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.card.present(CardView("no_item"))
    assert win32.registered[ESC_HOTKEY_ID] == (0, 0x1B)
    app.hotkeys.dispatch(ESC_HOTKEY_ID)
    assert not app.card.isVisible()
    assert ESC_HOTKEY_ID not in win32.registered


def test_tick_refreshes_window_only_on_change(qtbot, services, win32, hotkeys):
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    services.live = LiveState(character="TestChar", level=45, deaths_session=0)
    app.tick()
    assert app.window.character.name.text() == ""  # no change reported, no re-render
    services.changed = True
    app.tick()
    assert app.window.character.name.text() == "TestChar"
    assert "TestChar" in app.tray.toolTip()


def test_log_not_found_flag_shows_problem(qtbot, services, win32, hotkeys):
    services.log_found = False
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.start()
    app.timer.stop()
    assert app.window.character.empty_title.text() == "Can't find the game log"
    assert app.tray.toolTip() == "poe-coach · Can't find the game log"


def test_quit_closes_services(qtbot, services, win32, hotkeys, monkeypatch):
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.quit()
    assert services.closed


def test_quit_ends_the_event_loop_while_the_window_is_open(
    qtbot, tmp_path, win32, hotkeys, monkeypatch
):
    """Real services: after close(), the window's closeEvent must not raise and veto Quit."""
    for name in ("Client.txt", "Config.ini"):
        (tmp_path / name).write_bytes(b"")
    services = Services(
        tmp_path / "coach.db",
        tmp_path / "Client.txt",
        tmp_path / "Config.ini",
        tmp_path,
        tmp_path / "engine",
        tmp_path,
    )
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.window.show()
    qapp = QApplication.instance()
    monkeypatch.setattr(sys, "excepthook", lambda *e: None)  # judged by the exit code
    was = qapp.quitOnLastWindowClosed()
    qapp.setQuitOnLastWindowClosed(False)  # as main() does
    gave_up = QTimer(singleShot=True, interval=PATIENT)
    gave_up.timeout.connect(lambda: QApplication.exit(1))
    gave_up.start()
    QTimer.singleShot(0, app.quit)
    code = QApplication.exec()
    gave_up.stop()
    qapp.setQuitOnLastWindowClosed(was)
    assert code == 0, "Quit was vetoed: the process stays alive with no window or tray"


def test_quit_with_dialogs_and_a_tip_open_saves_the_window_and_is_harmless_twice(
    qtbot, tmp_path, win32, hotkeys, monkeypatch
):
    for name in ("Client.txt", "Config.ini"):
        (tmp_path / name).write_bytes(b"")
    paths = (
        tmp_path / "coach.db",
        tmp_path / "Client.txt",
        tmp_path / "Config.ini",
        tmp_path,
        tmp_path / "engine",
        tmp_path,
    )
    app = PoeCoachApp(Services(*paths), win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.window.show()
    app.window.move(123, 77)
    view = app.window.character
    view.open_quests()
    view.open_calibration()
    box = app.window.settings.pairs.delete_dialog(make_pair())  # the Settings dialog
    box.show()
    view.tip.show_cell(view.doll.cells["Helmet"], pinned=True)
    open_ = [view._quests, view._calibrate, box]
    assert all(w.isVisible() for w in open_) and view.tip.isVisible()
    where = app.window.saveGeometry()

    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *e: errors.append(e[1]))
    qapp = QApplication.instance()
    was = qapp.quitOnLastWindowClosed()
    qapp.setQuitOnLastWindowClosed(False)  # as main() does
    gave_up = QTimer(singleShot=True, interval=PATIENT)
    gave_up.timeout.connect(lambda: QApplication.exit(1))
    gave_up.start()
    QTimer.singleShot(0, lambda: (app.quit(), app.quit()))
    code = QApplication.exec()
    gave_up.stop()
    qapp.setQuitOnLastWindowClosed(was)
    assert code == 0 and not errors
    assert not app.window.isVisible()
    assert not any(isValid(w) and w.isVisible() for w in open_)
    again = Services(*paths)
    saved = again.get_setting("ui.main_geometry")
    again.close()
    assert saved == bytes(where.toBase64().data()).decode("ascii")


def _capturing_app(qtbot, services, win32, hotkeys):
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.window.show()
    app.window.refresh(LiveState(character="TestChar", level=40, deaths_session=0))
    app.window.character.start_capture()
    assert app.window.character.capturing
    return app


def test_hiding_the_window_ends_capture_and_copies_reach_the_verdict(
    qtbot, services, win32, hotkeys
):
    app = _capturing_app(qtbot, services, win32, hotkeys)
    app.window.close()  # hides to the tray
    assert not app.window.character.capturing
    assert services.settings["capture.active"] is False
    app.controller.on_clipboard_data_changed(lambda: "Rarity: Rare\nItem")
    qtbot.waitUntil(lambda: bool(services.evaluated), timeout=PATIENT)
    app.card.close_card()


def test_card_edge_follows_capture_and_pause(qtbot, services, win32, hotkeys):
    app = _capturing_app(qtbot, services, win32, hotkeys)
    app.tick()
    assert app.card.edge == "waiting"
    app.controller.set_paused(True)
    app._sync_edge()
    assert app.card.edge == "paused"  # paused wins over a waiting capture
    app.controller.set_paused(False)
    app.window.character.end_capture()
    app.tick()
    assert app.card.edge == "normal"


def test_card_edge_follows_the_capture_signal_without_a_tick(qtbot, services, win32, hotkeys):
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.window.show()
    app.window.refresh(LiveState(character="TestChar", level=40, deaths_session=0))
    assert app.card.edge == "normal"
    app.window.character.start_capture()  # no tick() between: the signal syncs the edge
    assert app.card.edge == "waiting"
    app.window.character.end_capture()
    assert app.card.edge == "normal"


def test_hidden_character_view_never_claims_a_copy(qtbot, services, win32, hotkeys):
    app = _capturing_app(qtbot, services, win32, hotkeys)
    app.window.character.hide()  # defensive: capture still set but not on screen
    assert app.window.character.on_clipboard_text("Rarity: Rare\nItem") is False


def test_quit_ends_an_active_capture(qtbot, services, win32, hotkeys, monkeypatch):
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    app = _capturing_app(qtbot, services, win32, hotkeys)
    assert services.settings["capture.active"] is True
    app.quit()
    assert services.settings["capture.active"] is False


def test_poe_exe_names():
    for name in (r"C:\Games\PathOfExile.exe", "pathofexile_x64.exe", "PathOfExileSteam.exe"):
        assert real_win32.exe_matches_poe(name)
    for name in ("chrome.exe", None, "", r"C:\x\NotPathOfExile.exe"):
        assert not real_win32.exe_matches_poe(name)


def test_clipboard_text_not_read_when_poe_not_foreground(controller, services, win32):
    win32.poe_foreground = False
    reads = []
    controller.on_clipboard_data_changed(lambda: reads.append(1) or "hunter2")
    assert reads == [] and services.evaluated == []


def test_clipboard_text_read_when_poe_foreground(qtbot, controller, card):
    controller.on_clipboard_data_changed(lambda: "Rarity: Rare\nItem")
    wait_visible(qtbot, card)


def test_cache_not_reused_after_level_change(qtbot, controller, card, services):
    services.default = ok()
    text = "Rarity: Rare\nItem"
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 1, timeout=PATIENT)
    qtbot.waitUntil(lambda: bool(controller._cache), timeout=PATIENT)
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)  # same context: cached
    assert len(services.evaluated) == 1
    services.live = LiveState(character="TestChar", level=46, deaths_session=0)
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 2, timeout=PATIENT)


def test_cache_not_reused_after_gear_sync(qtbot, controller, card, services):
    # a new PoB sync changes the numbers, so the key keeps gear.taken_at (not the old gear tag)
    services.default = ok()
    services.live = LiveState(
        character="C", level=40, gear=SnapshotRef(source="save", taken_at="t1")
    )
    text = "Rarity: Rare\nItem"
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: bool(controller._cache), timeout=PATIENT)
    services.live = LiveState(
        character="C", level=40, gear=SnapshotRef(source="save", taken_at="t2")
    )
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 2, timeout=PATIENT)


def test_job_failure_is_logged(qtbot, controller, card, services, caplog):
    def boom(text):
        raise RuntimeError("boom")

    services.evaluate_item_text = boom
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    qtbot.waitUntil(lambda: "evaluating copied item failed" in caplog.text, timeout=PATIENT)


def test_pause_unregisters_card_hotkey_and_resume_restores_it(controller, services, hotkeys):
    services.settings.update({"card.trigger": "hotkey", "card.hotkey": "F8"})
    assert controller.reload_settings() is None
    assert CARD_HOTKEY_ID in hotkeys.callbacks
    controller.set_paused(True)
    assert CARD_HOTKEY_ID not in hotkeys.callbacks
    assert controller.reload_settings() is None  # a settings change while paused
    assert CARD_HOTKEY_ID not in hotkeys.callbacks
    controller.set_paused(False)
    assert CARD_HOTKEY_ID in hotkeys.callbacks


def test_quit_closes_hotkeys_before_services(qtbot, services, win32, hotkeys, monkeypatch):
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    order = []
    hotkeys.close = lambda: order.append("hotkeys")
    services.close = lambda: order.append("services")
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.quit()
    assert order == ["hotkeys", "services"] and not app.timer.isActive()


def test_cache_not_reused_after_guides_signature_change(qtbot, controller, card, services):
    services.default = ok()
    text = "Rarity: Rare\nItem"
    services.settings["guides.signature"] = "a"
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: bool(controller._cache), timeout=PATIENT)
    services.settings["guides.signature"] = "b"
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 2, timeout=PATIENT)


def test_quit_cancels_engine_download(qtbot, services, win32, hotkeys, monkeypatch):
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    assert not app.window.settings._engine_cancel.is_set()
    app.quit()
    assert app.window.settings._engine_cancel.is_set()


BACKUP_TEXT = "Could not back up x.db before updating it, so it was not changed: disk full"


IN_USE = "The database is in use by another program. Close it and try again."


def _sqlite_error(kind, message, code=None):
    error = kind(message)
    if code is not None:
        error.sqlite_errorcode = code  # as the sqlite3 module sets it
    return error


@pytest.mark.parametrize(
    "error, said",
    [
        (BackupError(BACKUP_TEXT), BACKUP_TEXT),
        (_sqlite_error(sqlite3.OperationalError, "a", sqlite3.SQLITE_BUSY), IN_USE),
        (_sqlite_error(sqlite3.OperationalError, "b", sqlite3.SQLITE_LOCKED), IN_USE),
        (_sqlite_error(sqlite3.OperationalError, "c", sqlite3.SQLITE_BUSY_SNAPSHOT), IN_USE),
        (
            _sqlite_error(sqlite3.OperationalError, "no such table: locked", 1),
            "Could not open the database: no such table: locked",
        ),
        (
            _sqlite_error(sqlite3.DatabaseError, "file is not a database", 26),
            "Could not open the database: file is not a database",
        ),
        (PermissionError("Access is denied"), "Could not open the database: Access is denied"),
    ],
)
def test_a_database_that_cannot_be_opened_is_said_and_nothing_starts(monkeypatch, error, said):
    def boom(*_a, **_kw):
        raise error

    shown, started = [], []
    monkeypatch.setattr("poecoach.core.services.Services", boom)
    monkeypatch.setattr(app_module.real_win32, "claim_instance", lambda *_a, **_kw: 0)
    monkeypatch.setattr(app_module, "start_log", lambda _folder: None)
    monkeypatch.setattr(app_module, "QApplication", MagicMock())  # one is already running
    monkeypatch.setattr(app_module, "load_fonts", lambda: [])
    monkeypatch.setattr(app_module, "PoeCoachApp", lambda *a: started.append(a))
    box = MagicMock()
    box.critical = lambda _parent, title, text: shown.append((title, text))
    monkeypatch.setattr(app_module, "QMessageBox", box)
    assert app_module.main([]) == 1
    assert shown == [("poe-coach", said)]
    assert not started  # so no tray icon, hotkey or timer either


# -- one running copy, and a log of what went wrong ----------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="Windows events")
def test_a_second_copy_wakes_the_first_and_leaves(monkeypatch, qtbot, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    name = app_module.instance_name(tmp_path / "poe-coach" / "coach.db")
    first = real_win32.claim_instance(name)
    assert first
    woken = []
    event = app_module.watch_event(first, lambda: woken.append(1))
    monkeypatch.setattr(app_module, "QApplication", None)  # it never gets that far
    assert app_module.main(["app", "--tray"]) == 0  # Windows' own start asks for no window
    qtbot.wait(50)
    assert not woken
    assert app_module.main(["app"]) == 0
    qtbot.waitUntil(lambda: woken == [1], timeout=PATIENT)
    event.setEnabled(False)
    assert not (tmp_path / "poe-coach").exists()
    other = real_win32.claim_instance(app_module.instance_name(tmp_path / "trial" / "coach.db"))
    assert other  # another data folder is another app
    for handle in (first, other):
        real_win32._kernel32.CloseHandle(handle)


def test_windows_checks_the_certificates_of_what_the_app_fetches(monkeypatch):
    """Python alone knows only the roots Windows has fetched before: on a new PC almost none."""
    seen = []

    def boom():
        seen.append(ssl.create_default_context())  # as urllib does for every https address
        raise sqlite3.DatabaseError

    monkeypatch.setattr("poecoach.core.services.Services", boom)
    monkeypatch.setattr(app_module.real_win32, "claim_instance", lambda *_a, **_kw: 0)
    monkeypatch.setattr(app_module, "start_log", lambda _folder: None)
    monkeypatch.setattr(app_module, "QApplication", MagicMock())
    monkeypatch.setattr(app_module, "load_fonts", lambda: [])
    monkeypatch.setattr(app_module, "QMessageBox", MagicMock())
    try:
        app_module.main([])
    finally:
        truststore.extract_from_ssl()
    assert isinstance(seen[0], truststore.SSLContext)


def test_a_crash_is_written_to_the_log(monkeypatch, tmp_path):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(root, "level", root.level)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "stderr", None)  # as in the windowed app
    app_module.start_log(tmp_path / "poe-coach")
    try:
        raise ValueError("the reason")
    except ValueError as e:
        sys.excepthook(type(e), e, e.__traceback__)
    thread = threading.Thread(target=lambda: 1 / 0)
    thread.start()
    thread.join()
    logging.getLogger("poecoach.x").info("too small to keep")
    for handler in root.handlers:
        handler.close()
    said = (tmp_path / "poe-coach" / app_module.LOG_NAME).read_text(encoding="utf-8")
    assert "ValueError: the reason" in said and "ZeroDivisionError" in said
    assert "too small" not in said


# -- clearing a remade character's old gear drops the cards worked out against it ----------------


def _remade_app(qtbot, services, win32, hotkeys) -> PoeCoachApp:
    services.default = ok()
    services.state = replace(services.state, remade=True)
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.window.refresh(live())
    return app


def _copy_again(app: PoeCoachApp, text: str) -> None:
    app.controller._last = ("", -1e9)  # past the double-signal guard
    app.controller.on_clipboard_changed(text)


@pytest.mark.parametrize("clear", [True, False])
def test_only_clearing_old_gear_drops_the_cached_cards(qtbot, services, win32, hotkeys, clear):
    app = _remade_app(qtbot, services, win32, hotkeys)
    app.controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: bool(app.controller._cache) and app.card.isVisible())
    line = app.window.character.remade
    (line.clear_button if clear else line.keep_button).click()
    qtbot.waitUntil(lambda: app.window.character._answering is None)
    assert app.card.isVisible() is not clear
    _copy_again(app, "A")
    qtbot.waitUntil(lambda: app.card.isVisible())
    QThreadPool.globalInstance().waitForDone(PATIENT)
    assert services.evaluated == (["A", "A"] if clear else ["A"])
    app.card.close_card()


def test_a_card_in_flight_when_old_gear_is_cleared_is_not_kept(qtbot, services, win32, hotkeys):
    app = _remade_app(qtbot, services, win32, hotkeys)
    services.hanging = True
    app.controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: services.evaluated == ["A"])
    app.window.character.remade.clear_button.click()
    qtbot.waitUntil(lambda: not app.window.character.remade.isVisibleTo(app.window.character))
    services.hang.set()
    QThreadPool.globalInstance().waitForDone(PATIENT)
    qtbot.wait(50)
    assert not app.controller._cache and not app.card.isVisible()


def test_clearing_old_gear_with_the_real_services(qtbot, tmp_path, win32, hotkeys):
    """The page, the card and the facade together, on a temporary database."""
    log = tmp_path / "Client.txt"
    for path in (log, tmp_path / "Config.ini"):
        path.write_bytes(b"")
    services = Services(
        tmp_path / "coach.db",
        log,
        tmp_path / "Config.ini",
        tmp_path / "BuildPlanner",
        tmp_path / "engine",
        tmp_path,
    )
    items = Path(__file__).parents[1] / "fixtures" / "items"
    helmet, ring = (
        next(items.glob(f"{n}_*.txt")).read_text(encoding="utf-8") for n in ("13", "01")
    )

    def level(n: int, day: int) -> None:
        with log.open("a", encoding="utf-8", newline="\n") as f:
            f.write(
                f"2026/01/0{day} 10:00:00 9000 3ef23181 [INFO Client 111] "
                f": TestLich (Witch) is now level {n}\n"
            )
        services.tick()

    services.create_pair("TestLich", activate=True)
    level(40, 1)
    services.mark_equipped("Helmet", helmet)
    services.evaluate_item_text(ring)
    level(2, 5)  # remade under the same name
    assert services.pair_state().remade
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    view = app.window.character
    app.window.refresh(services.live_state())
    assert view.remade.isVisibleTo(view)
    assert view.doll.cells["Helmet"].view.source == "captured"
    app.controller.on_clipboard_changed(ring)
    qtbot.waitUntil(app.card.isVisible)
    view.remade.clear_button.click()
    qtbot.waitUntil(lambda: not view.remade.isVisibleTo(view))
    assert not services.pair_state().remade and not app.card.isVisible()
    qtbot.waitUntil(lambda: view.doll.cells["Helmet"].view.source != "captured")
    QThreadPool.globalInstance().waitForDone(PATIENT)
    app.quit()


# -- a dismissed card stays closed ------------------------------------------------------------


@pytest.fixture
def gated(services):
    """A PoB check (and, with `evaluate`, the fast pass) that waits for the test."""
    gates = {name: threading.Event() for name in ("check", "evaluate")}
    gates["evaluate"].set()
    fast_pass = services.evaluate_item_text

    def evaluate(text):
        basis = services.verdict_basis  # the card is made before whatever the test changes
        gates["evaluate"].wait(PATIENT / 1000)
        services.last = replace(fast_pass(text), basis=basis)  # last_card() is that object
        return services.last

    def check(text, result):
        gates["check"].wait(PATIENT / 1000)
        checked = ok(item=f"checked {text}", slots=("Ring 1", "Ring 2"))
        return replace(checked, item_text=text, basis=result.basis)

    services.evaluate_item_text, services.check_item = evaluate, check
    services.default = fast("fast", slots=("Ring 1", "Ring 2"))
    yield gates
    for gate in gates.values():
        gate.set()


def checking_card(qtbot, controller, card, text="A"):
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: card.isVisible() and item_name(card) == "fast", timeout=PATIENT)


def finish(controller, gate):
    gate.set()
    assert controller._pool.waitForDone(PATIENT)
    QApplication.processEvents()  # the queued result signals


def esc(card, hotkeys, cursor, clock):
    hotkeys.press(ESC_HOTKEY_ID)


def close_button(card, hotkeys, cursor, clock):
    (card.plain if card.panel.isHidden() else card.panel).close_button.click()


def time_out(card, hotkeys, cursor, clock):
    cursor.pos = card.frameGeometry().topLeft() - QPoint(5, 5)  # near: not "mouse away"
    clock.now += TIMEOUT_MS
    card._tick()


def mouse_away(card, hotkeys, cursor, clock):
    cursor.pos = QPoint(1500, 900)
    card._tick()
    clock.now += MOUSE_AWAY_MS
    card._tick()


def tray_hide(card, hotkeys, cursor, clock):
    card.close_card()  # what CardController.hide_card does


DISMISS = [esc, close_button, time_out, mouse_away]  # after a verdict, even a quick one
BY_PLAYER = [esc, close_button, tray_hide]
BY_ITSELF = [mouse_away, time_out]


@pytest.mark.parametrize("dismiss", DISMISS)
def test_a_dismissed_card_stays_closed_when_the_check_lands(
    qtbot, controller, card, gated, hotkeys, cursor, clock, dismiss
):
    checking_card(qtbot, controller, card)
    dismiss(card, hotkeys, cursor, clock)
    assert not card.isVisible()
    finish(controller, gated["check"])
    assert not card.isVisible()
    clock.now += 2000
    controller.on_clipboard_changed("A")  # the check was still kept: straight from the cache
    assert card.isVisible() and item_name(card) == "checked A"


def loading_card(qtbot, controller, card, gated):
    gated["evaluate"].clear()
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(card.isVisible, timeout=PATIENT)
    assert card.view.state == "loading"


def fast_verdict(qtbot, card, gated):
    """Let the fast pass through; the PoB check stays held."""
    gated["evaluate"].set()
    qtbot.waitUntil(card.isVisible, timeout=PATIENT)


@pytest.mark.parametrize("dismiss", BY_PLAYER)
def test_a_loading_card_the_player_closed_stays_closed(
    qtbot, controller, card, services, gated, hotkeys, cursor, clock, dismiss
):
    loading_card(qtbot, controller, card, gated)
    dismiss(card, hotkeys, cursor, clock)
    controller._show_too_slow()  # its timer may still be running
    assert not card.isVisible()
    gated["check"].set()
    finish(controller, gated["evaluate"])
    assert not card.isVisible()
    controller.show_last()  # still to be had on request
    assert card.isVisible() and controller._text == "A"


def test_the_same_item_again_after_dismissing_ignores_the_first_check(
    qtbot, controller, card, services, clock
):
    gates = [threading.Event(), threading.Event()]
    calls: list[int] = []

    def check(text, result):
        n = len(calls)
        calls.append(n)
        gates[n].wait(PATIENT / 1000)
        return ok(item=f"check {n}")

    services.check_item = check
    services.default = fast("fast")
    checking_card(qtbot, controller, card)
    qtbot.waitUntil(lambda: len(calls) == 1)
    card.close_card()
    clock.now += 2000
    checking_card(qtbot, controller, card)  # a new copy shows a card as usual
    qtbot.waitUntil(lambda: len(calls) == 2)
    gates[0].set()
    qtbot.wait(100)
    assert item_name(card) == "fast"
    finish(controller, gates[1])
    assert card.isVisible() and item_name(card) == "check 1"


@pytest.mark.parametrize("dismissed", [False, True])
def test_a_late_check_never_touches_the_next_items_card(
    qtbot, controller, card, services, gated, clock, dismissed
):
    services.results["B"] = CardResult("not_gear")
    checking_card(qtbot, controller, card)
    if dismissed:
        card.close_card()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.isVisible() and card.view.state == "not_gear", timeout=PATIENT)
    if dismissed:
        card.close_card()
    finish(controller, gated["check"])
    assert card.view.state == "not_gear" and card.isVisible() is not dismissed


def test_a_late_check_leaves_the_no_item_card_alone(qtbot, controller, card, gated, clock):
    checking_card(qtbot, controller, card)
    card.close_card()
    clock.now += 60_000
    controller.on_hotkey()
    finish(controller, gated["check"])
    assert card.view.state == "no_item"


@pytest.mark.parametrize("pinned", [False, True])
def test_a_visible_card_updates_in_place(qtbot, controller, card, gated, pinned):
    checking_card(qtbot, controller, card)
    card.panel.pin_button.setChecked(pinned)
    finish(controller, gated["check"])
    assert card.isVisible() and item_name(card) == "checked A"


@pytest.mark.parametrize("dismissed", [False, True])
def test_show_last_during_the_check_gets_the_result(qtbot, controller, card, gated, dismissed):
    checking_card(qtbot, controller, card)
    if dismissed:
        card.close_card()
    controller.show_last()
    assert card.view.checking
    finish(controller, gated["check"])
    assert card.isVisible() and item_name(card) == "checked A"


@pytest.mark.parametrize("waiting", ["loading", "too_slow"])
@pytest.mark.parametrize("close", BY_ITSELF)
def test_a_waiting_card_that_closed_itself_opens_for_the_first_verdict(
    qtbot, controller, card, gated, hotkeys, cursor, clock, close, waiting
):
    cursor.pos = QPoint(500, 400)
    loading_card(qtbot, controller, card, gated)
    anchor = card.pos()
    if waiting == "too_slow":
        controller._show_too_slow()
    close(card, hotkeys, cursor, clock)
    assert not card.isVisible()
    controller._show_too_slow()  # only a verdict may reopen it
    assert not card.isVisible()
    cursor.pos = QPoint(1500, 900)
    fast_verdict(qtbot, card, gated)
    assert card.isVisible() and item_name(card) == "fast" and card.view.checking
    assert card.pos() == anchor  # where the item was copied
    for _ in range(10):  # the mouse stays away: still there to be read
        clock.now += 100
        card._tick()
    assert card.isVisible()
    finish(controller, gated["check"])
    assert card.isVisible() and item_name(card) == "checked A"
    clock.now += TIMEOUT_MS
    card._tick()
    assert not card.isVisible()  # the normal time-out still applies


@pytest.mark.parametrize("close", BY_ITSELF)
def test_a_reopened_verdict_that_closes_itself_stays_closed(
    qtbot, controller, card, gated, hotkeys, cursor, clock, close
):
    loading_card(qtbot, controller, card, gated)
    mouse_away(card, hotkeys, cursor, clock)
    fast_verdict(qtbot, card, gated)
    cursor.pos = card.frameGeometry().center()
    card._tick()
    close(card, hotkeys, cursor, clock)
    assert not card.isVisible()
    finish(controller, gated["check"])
    assert not card.isVisible()


@pytest.mark.parametrize("answer", ["not_gear", "worn", None])
def test_any_first_answer_reopens_a_card_that_closed_itself(
    qtbot, controller, card, services, gated, hotkeys, cursor, clock, answer
):
    if answer:
        services.default = CardResult(answer, worn_slot="Ring 1")
    else:  # "can't read"
        services.evaluate_item_text = lambda text: gated["evaluate"].wait(PATIENT / 1000) and None
    loading_card(qtbot, controller, card, gated)
    mouse_away(card, hotkeys, cursor, clock)
    finish(controller, gated["evaluate"])
    assert card.isVisible() and card.view.state == (answer or "parse_error")


@pytest.mark.parametrize("cancel", ["copy", "pause"])
def test_a_cancelled_check_never_reopens_a_card_that_closed_itself(
    qtbot, controller, card, services, gated, hotkeys, cursor, clock, cancel
):
    loading_card(qtbot, controller, card, gated)
    mouse_away(card, hotkeys, cursor, clock)
    if cancel == "pause":
        controller.set_paused(True)
    else:
        services.results["B"] = CardResult("not_gear")
        clock.now += 2000
        controller.on_clipboard_changed("B")
    finish(controller, gated["evaluate"])
    assert card.isVisible() is (cancel == "copy")
    assert cancel == "pause" or card.view.state == "not_gear"


# -- "I'm wearing this" acts on the item the card shows ----------------------------------------


def named(item):
    return ok(item=item, slots=("Ring 1",))


def copy_item(qtbot, controller, card, clock, text):
    clock.now += 2000
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: card.isVisible() and item_name(card) == text, timeout=PATIENT)


def assert_both_buttons_save(controller, services, text, gen):
    services.equipped.clear()
    services.pair_gens.clear()
    services.replaced.clear()
    controller.equip("Ring 1")
    controller.replace_worn("Ring 1")
    assert services.equipped == [("Ring 1", text)] and services.replaced == [("Ring 1", text)]
    assert services.pair_gens == [gen, gen]


def test_show_last_after_a_cached_copy_saves_the_item_shown(
    qtbot, controller, card, services, clock
):
    services.results = {"A": replace(named("A"), pair_gen=1), "B": replace(named("B"), pair_gen=2)}
    for text in "ABA":  # the second A comes from the cache, and is the last card all the same
        copy_item(qtbot, controller, card, clock, text)
    assert services.evaluated == ["A", "B"]
    assert_both_buttons_save(controller, services, "A", 1)
    controller.show_last()
    assert item_name(card) == "A"
    assert_both_buttons_save(controller, services, "A", 1)


@pytest.mark.parametrize("b_card", ["closed", "not up yet"])
def test_a_result_landing_behind_the_last_card_saves_what_is_shown(
    qtbot, controller, card, services, gated, clock, b_card
):
    services.results = {"A": replace(named("A"), pair_gen=1), "B": replace(named("B"), pair_gen=2)}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    if b_card == "closed":  # B stays closed, so A stays up behind its result
        qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
        card.close_card()
    else:
        controller._loading.stop()
    controller.show_last()
    assert_both_buttons_save(controller, services, "A", 1)
    controller.show_last()  # the buttons closed it, and cancelled B with it
    assert item_name(card) == "A"


@pytest.mark.parametrize("b_card", ["closed", "not up yet"])
def test_after_a_result_lands_behind_the_last_card_the_buttons_match_it(
    qtbot, controller, card, services, gated, clock, b_card
):
    services.results = {"A": replace(named("A"), pair_gen=1), "B": replace(named("B"), pair_gen=2)}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    if b_card == "closed":
        qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
        card.close_card()
    else:
        controller._loading.stop()
    controller.show_last()
    finish(controller, gated["evaluate"])
    shown, gen = ("A", 1) if b_card == "closed" else ("B", 2)
    assert card.isVisible() and item_name(card) == shown
    assert_both_buttons_save(controller, services, shown, gen)


@pytest.mark.parametrize("by_itself", [False, True])
def test_the_last_card_over_a_waiting_card_does_not_swallow_its_verdict(
    qtbot, controller, card, services, gated, hotkeys, cursor, clock, by_itself
):
    services.results = {"A": named("A"), "B": named("B")}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
    if by_itself:
        mouse_away(card, hotkeys, cursor, clock)
    controller.show_last()
    assert item_name(card) == "A"
    # nor may B's waiting card cover what was asked for
    assert not controller._loading.isActive() and not controller._slow.isActive()
    card.close_card()
    finish(controller, gated["evaluate"])
    assert card.isVisible() and item_name(card) == "B"


def test_show_last_leaves_a_closed_waiting_card_closed(
    qtbot, controller, card, services, gated, clock
):
    services.results = {"A": named("A"), "B": named("B")}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
    card.close_card()
    controller.show_last()
    card.close_card()
    finish(controller, gated["evaluate"])
    assert not card.isVisible()


@pytest.mark.parametrize("button", ["equip", "replace_worn"])
def test_wearing_it_during_the_check_caches_nothing(qtbot, controller, card, gated, button):
    checking_card(qtbot, controller, card)
    getattr(controller, button)("Ring 1")
    assert not card.isVisible()
    finish(controller, gated["check"])
    assert not card.isVisible() and not controller._cache


@pytest.mark.parametrize("waiting", ["loading", "checking"])
def test_pausing_closes_a_pinned_card_that_is_still_waiting(
    qtbot, controller, card, gated, waiting
):
    if waiting == "loading":
        loading_card(qtbot, controller, card, gated)
    else:
        checking_card(qtbot, controller, card)
    card.panel.pin_button.setChecked(True)
    controller.set_paused(True)
    assert not card.isVisible()


def test_pausing_keeps_a_finished_card(qtbot, controller, card, services):
    services.default = named("A")
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(card.isVisible, timeout=PATIENT)
    card.panel.pin_button.setChecked(True)
    controller.set_paused(True)
    assert card.isVisible()


# -- a verdict is not reused once what it was based on changed ---------------------------------


def copy_again(qtbot, controller, card, clock, text="A"):
    card.close_card()
    clock.now += 2000
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(card.isVisible, timeout=PATIENT)


def test_the_same_item_comes_from_the_cache_until_the_basis_moves(
    qtbot, controller, card, services, clock
):
    services.default = named("A")
    copy_again(qtbot, controller, card, clock)
    copy_again(qtbot, controller, card, clock)
    assert services.evaluated == ["A"]
    services.verdict_basis = (1,)  # worn gear, main skill, tree edit, ...
    copy_again(qtbot, controller, card, clock)
    assert services.evaluated == ["A", "A"]


@pytest.mark.parametrize("held", ["evaluate", "check"])
def test_a_check_that_outlived_its_basis_is_not_shown_or_cached(
    qtbot, controller, card, services, gated, clock, held
):
    if held == "evaluate":
        loading_card(qtbot, controller, card, gated)
    else:
        checking_card(qtbot, controller, card)
    services.verdict_basis = (1,)
    gated["evaluate"].set()
    finish(controller, gated["check"])
    assert card.isVisible() and card.view.state == "outdated"
    assert not any(b.isEnabled() for b in card.panel.save_buttons) and not controller._cache


def test_an_outdated_check_leaves_a_closed_card_closed(qtbot, controller, card, services, gated):
    checking_card(qtbot, controller, card)
    card.close_card()
    services.verdict_basis = (1,)
    finish(controller, gated["check"])
    assert not card.isVisible() and not controller._cache


# -- a click just as the card changes saves nothing ---------------------------------------------


@pytest.mark.parametrize("through_loading", [False, True])
def test_a_click_just_after_the_item_changed_is_ignored(
    qtbot, controller, card, services, gated, clock, through_loading
):
    services.results = {"A": named("A"), "B": named("B")}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    if through_loading:
        qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
        clock.now += 2000
    gated["evaluate"].set()
    qtbot.waitUntil(lambda: item_name(card) == "B", timeout=PATIENT)
    clock.now += CLICK_GUARD_MS - 1
    card.panel.save_buttons[0].click()
    assert services.equipped == [] and card.isVisible()
    clock.now += 1
    card.panel.save_buttons[0].click()
    assert services.equipped == [("Ring 1", "B")]


def click_at(qtbot, card, point):
    """A real click at a screen point, on whatever part of the card is there now."""
    target = card.childAt(card.mapFromGlobal(point))
    qtbot.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.mapFromGlobal(point))
    return target


def centre(widget):
    return widget.mapToGlobal(widget.rect().center())


MANY = tuple(
    Finding("side_loss", "note", key, 2, 1)
    for key in (
        "mana",
        "leech",
        "life_regen",
        "es_recharge",
        "stun_threshold",
        "mana_regen",
        "max_hit_fire",
        "max_hit_cold",
    )
)


def test_a_second_click_where_pin_was_saves_nothing(
    qtbot, controller, card, services, clock, wide_screen
):
    """Low on the screen, Pin moves the card up and a save button comes under the pointer."""
    services.results = {"A": ok("better", *MANY, item="A", slots=("Ring 1", "Ring 2"))}
    copy_item(qtbot, controller, card, clock, "A")
    pin, button = card.panel.pin_button, card.panel.save_buttons[-1]
    pin.setChecked(True)
    grows = card.height() - 180
    pin.setChecked(False)
    up = button.geometry().center().y() - pin.geometry().center().y()
    assert 0 < up <= grows
    card.move(100, 1040 - card.height() - (grows - up))
    clock.now += CLICK_GUARD_MS
    x = max(pin.geometry().left(), button.geometry().left()) + 2
    point = card.mapToGlobal(QPoint(x, pin.geometry().center().y()))
    assert click_at(qtbot, card, point) is pin and card.pinned
    assert click_at(qtbot, card, point) is button
    assert services.equipped == [] and card.isVisible()
    clock.now += CLICK_GUARD_MS
    click_at(qtbot, card, point)
    assert services.equipped == [("Ring 2", "A")]


def test_the_last_card_over_another_item_guards_the_click_too(
    qtbot, controller, card, services, clock
):
    services.results = {"A": named("A"), "B": named("B")}
    copy_item(qtbot, controller, card, clock, "B")
    newer = services.last
    copy_item(qtbot, controller, card, clock, "A")
    services.last = newer  # a copy whose card isn't up yet
    controller.show_last()  # B over A
    assert item_name(card) == "B"
    card.panel.save_buttons[0].click()
    assert services.equipped == []


def test_a_new_card_and_an_answer_in_place_are_clickable_at_once(
    qtbot, controller, card, services, gated, clock, wide_screen
):
    checking_card(qtbot, controller, card)
    card.close_card()
    clock.now += 2000
    checking_card(qtbot, controller, card)  # a newly opened card
    card.panel.save_buttons[1].click()
    assert services.equipped == [("Ring 2", "A")]
    services.equipped.clear()
    checked_as(services, gated, ok(item="fast", slots=("Ring 1", "Ring 2")))
    checking_card(qtbot, controller, card, "B")  # opened anew after the save closed it
    places = [b.geometry() for b in card.panel.save_buttons], card.geometry()
    finish(controller, gated["check"])  # the same item: nothing moves when the answer lands
    assert bar(card) == "▲ Better"
    assert ([b.geometry() for b in card.panel.save_buttons], card.geometry()) == places
    card.panel.save_buttons[0].click()
    assert services.equipped == [("Ring 1", "B")]


@pytest.fixture
def wide_screen(monkeypatch, cursor):
    """Room below and right of the cursor, so the card's top stays put as it changes height."""
    area = QRect(0, 0, 1920, 1040)
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: area)
    cursor.pos = QPoint(100, 100)


def checked_as(services, gated, checked):
    def check(text, result):
        gated["check"].wait(PATIENT / 1000)
        return replace(checked, item_text=text, basis=result.basis)

    services.check_item = check


def test_a_click_just_after_pob_changed_what_the_buttons_save_is_ignored(
    qtbot, controller, card, services, gated, clock, wide_screen
):
    """A weapon is saved into the set that was compared, known only with the answer."""
    services.default = fast("fast", slots=("Weapon 1",))
    checked_as(services, gated, ok(item="fast", slots=("Weapon 1 Swap",)))
    checking_card(qtbot, controller, card)
    clock.now += CLICK_GUARD_MS
    finish(controller, gated["check"])
    card.panel.save_buttons[0].click()
    assert services.equipped == [] and card.isVisible()
    clock.now += CLICK_GUARD_MS
    card.panel.save_buttons[0].click()
    assert services.equipped == [("Weapon 1 Swap", "A")]


def test_replace_goes_through_the_same_guard(qtbot, controller, card, services, clock):
    conflict = WornConflict(slot="Ring 2", worn_name="Doom Loop", text="Replace?")
    changed = CardResult("worn", item_name="B", rarity="RARE", worn_conflict=conflict)
    services.results = {"A": named("A"), "B": changed}
    copy_item(qtbot, controller, card, clock, "A")
    copy_item(qtbot, controller, card, clock, "B")
    card.panel.save_buttons[0].click()
    assert services.replaced == []
    clock.now += CLICK_GUARD_MS
    card.panel.save_buttons[0].click()
    assert services.replaced == [("Ring 2", "B")]


# -- show_last and a running job --------------------------------------------------------------


def test_show_last_stops_the_loading_timer(qtbot, controller, card, services, gated, clock):
    services.results = {"A": named("A"), "B": named("B")}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    controller.show_last()
    assert not controller._loading.isActive() and not controller._slow.isActive()


def test_show_last_keeps_a_card_given_to_something_else(
    qtbot, controller, card, services, gated, hotkeys, cursor, clock
):
    services.results = {"A": named("A"), "B": named("B")}
    copy_item(qtbot, controller, card, clock, "A")
    gated["evaluate"].clear()
    clock.now += 2000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
    controller.on_hotkey()  # nothing held: the "No item" card takes its place
    assert card.view.state == "no_item"
    controller.show_last()
    finish(controller, gated["evaluate"])
    assert item_name(card) == "A"


def test_show_last_over_a_checking_card_keeps_what_was_asked_for(
    qtbot, controller, card, services, gated
):
    checking_card(qtbot, controller, card)
    services.last = named("Z")  # core already holds another card than the one being checked
    controller.show_last()
    asked = card.view
    finish(controller, gated["check"])
    assert card.view is asked


def test_the_fake_refuses_an_empty_item_text_like_the_real_service(services):
    for save in (services.mark_equipped, services.confirm_worn_replacement):
        with pytest.raises(ValueError):
            save("Ring 1", " ")
    assert services.equipped == services.replaced == []


@pytest.mark.parametrize("answered", ["at once", "after loading"])
def test_a_pinned_card_outlives_a_copy_that_is_not_an_item(
    qtbot, controller, card, services, gated, clock, answered
):
    services.results = {"A": named("A"), "text": CardResult("not_item")}
    copy_item(qtbot, controller, card, clock, "A")
    card.panel.pin_button.setChecked(True)
    clock.now += 2000
    if answered == "after loading":
        gated["evaluate"].clear()
    controller.on_clipboard_changed("text")
    if answered == "after loading":
        qtbot.waitUntil(lambda: card.view.state == "loading", timeout=PATIENT)
    finish(controller, gated["evaluate"])
    # a loading card that took its place must still go: it would wait for ever
    assert card.isVisible() is (answered == "at once")


# -- the act, and Replace on a card the build has moved past -----------------------------------


def test_the_same_item_is_checked_again_in_a_new_act(qtbot, controller, card, services, clock):
    services.default = named("A")
    for act in (2, 2, 3):
        services.live = replace(services.live, act=act)
        copy_again(qtbot, controller, card, clock)
    assert services.evaluated == ["A", "A"]


def test_replace_on_an_outdated_card_saves_nothing_and_says_why(
    qtbot, controller, card, services, clock
):
    services.default = named("A")
    copy_again(qtbot, controller, card, clock)
    services.verdict_basis = (1,)  # Loot stored another ring meanwhile
    controller.replace_worn("Ring 1")
    assert services.replaced == [] and card.view.state == "outdated"
    assert not controller._cache


def test_wearing_the_shown_item_still_saves_from_an_outdated_card(
    qtbot, controller, card, services, clock
):
    services.default = named("A")
    copy_again(qtbot, controller, card, clock)
    services.verdict_basis = (1,)
    controller.equip("Ring 1")
    assert services.equipped == [("Ring 1", "A")]


@pytest.mark.parametrize("shown_by", ["copy", "show_last"])
def test_replace_works_after_pob_updated_the_card(
    qtbot, controller, card, services, gated, shown_by
):
    services.verdict_basis = (4,)
    checking_card(qtbot, controller, card)
    finish(controller, gated["check"])
    if shown_by == "show_last":
        controller.show_last()
    controller.replace_worn("Ring 1")
    assert services.replaced == [("Ring 1", "A")]


# -- the guide overlay ------------------------------------------------------------------------


GAME, ELSEWHERE = Front(False, True, (0, 0)), Front(False, False)


def _overlay_app(qtbot, services, win32, hotkeys, *, front=GAME):
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    for widget in (app.card, app.window, app.overlay):
        qtbot.addWidget(widget)
    seen = {"front": front}
    app.overlay._front = lambda: seen["front"]  # never the real foreground window
    said: list[str] = []
    app.tray.tell = said.append
    return app, seen, said


def test_overlay_hotkey_is_registered_on_start_and_released_on_quit(
    qtbot, services, win32, hotkeys, monkeypatch
):
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    services.settings["overlay.hotkey"] = None  # today's core default
    services.settings["overlay.opacity"] = 0.90
    app, _, said = _overlay_app(qtbot, services, win32, hotkeys)
    assert OVERLAY_HOTKEY_ID not in hotkeys.callbacks
    app.start()
    assert hotkeys.chords[OVERLAY_HOTKEY_ID] == (real_win32.MOD_CONTROL, ord("G"))
    assert app.overlay.windowOpacity() == 1.0 and said == []
    hotkeys.press(OVERLAY_HOTKEY_ID)
    assert app.overlay.isVisible() and app.overlay.watch.isActive()
    hotkeys.close = lambda: None  # so the release seen is the overlay's own
    app.quit()
    assert OVERLAY_HOTKEY_ID not in hotkeys.callbacks
    assert not app.overlay.isVisible() and not app.overlay.watch.isActive()
    assert not app.timer.isActive()


@pytest.mark.parametrize(
    "taken, chord, words",
    [
        ([(real_win32.MOD_CONTROL, ord("G"))], (0, 0x75), "uses F6"),
        ([(real_win32.MOD_CONTROL, ord("G")), (0, 0x75)], None, "open it from the tray"),
    ],
)
def test_overlay_hotkey_fallback_is_said_once(qtbot, services, win32, taken, chord, words):
    win32.taken = set(taken)
    app, _, said = _overlay_app(qtbot, services, win32, HotkeyHub(win32))
    app.start()
    app.tick()
    app.tick()
    app.timer.stop()
    assert win32.registered.get(OVERLAY_HOTKEY_ID) == chord
    assert len(said) == 1 and words in said[0]


def test_tray_entry_opens_the_overlay_or_says_why_not(qtbot, services, win32, hotkeys):
    app, seen, said = _overlay_app(qtbot, services, win32, hotkeys, front=ELSEWHERE)
    app.tray.overlay_action.trigger()
    assert not app.overlay.isVisible() and said == [OVERLAY_WAITS]
    seen["front"] = GAME
    app.tick()  # the 1 s check brings it up
    assert app.overlay.isVisible()
    app.tray.overlay_action.trigger()
    assert said == [OVERLAY_WAITS]


def test_card_stays_above_an_overlay_that_appears(qtbot, services, win32, hotkeys):
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    raised = []
    app.card.raise_ = lambda: raised.append(1)
    app.overlay.toggle()
    assert raised == []  # no card to raise
    app.overlay.toggle()
    app.card.present(CardView("no_item"))
    raised.clear()
    app.overlay.toggle()
    assert raised == [1]
    app.card.close_card()


def test_overlay_gets_page_data_while_hidden_and_shown(qtbot, services, win32, hotkeys):
    services.page = PageData(panel=sample())
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    app.window._show_page_data()
    assert not app.overlay.isVisible()
    app.overlay.toggle()
    assert app.overlay.panel.stage_bar.level.level == str(sample().level)  # at once
    services.page = PageData(panel=sample(level=39))
    app.window._show_page_data()
    assert app.overlay.panel.stage_bar.level.level == "39"
    app.overlay.shutdown()


def test_an_emptied_page_cache_takes_the_old_panel_down(qtbot, services, win32, hotkeys):
    services.page = PageData(panel=sample())
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    app.window._show_page_data()
    services.page = PageData(pair_gen=1)
    app.window._show_page_data()
    assert app.overlay.panel._panel == GuidePanel("no_guide")


def test_overlay_requests_reach_their_targets(qtbot, services, win32, hotkeys, monkeypatch):
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    panel = app.overlay.panel
    for signal in (panel.add_guide_requested, panel.choose_guide_requested):
        app.window.hide()
        signal.emit()
        assert app.window.isVisible() and app.window._picker.isVisible()
        app.window._picker.reject()
        assert app.window._picker is None
    app.window.hide()
    panel.choose_character_requested.emit()
    assert app.window.isVisible()
    assert app.window.tabs.currentWidget() is app.window.settings
    app.window.hide()
    panel.finish_setup_requested.emit()
    assert app.window.isVisible()
    assert app.window.tabs.currentWidget() is app.window.character
    app.window.tabs.setCurrentWidget(app.window.character)
    panel.find_log_requested.emit()
    assert app.window.tabs.currentWidget() is app.window.settings
    retries = []
    monkeypatch.setattr(app.window.character, "recompute", lambda **kw: retries.append(kw))
    status = SimpleNamespace(state="ready")
    monkeypatch.setattr(services, "engine_status", lambda: status)
    panel.retry_requested.emit()
    assert retries == [{"force": True}]
    status.state = "not_installed"
    app.window.tabs.setCurrentWidget(app.window.character)
    panel.retry_requested.emit()
    assert app.window.tabs.currentWidget() is app.window.settings and len(retries) == 1
    services.last = ok("worse", item="Boots")
    panel.show_last_requested.emit()
    assert app.card.isVisible() and item_name(app.card) == "Boots"
    app.card.close_card()


def test_overlay_place_is_saved_and_restored(qtbot, services, win32, hotkeys):
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    app.overlay.geometry_changed.emit({"one": [1, 2]})
    assert services.settings["overlay.geometry"] == {"one": [1, 2]}
    again, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    assert again.overlay._places == {"one": [1, 2]}


def test_last_item_from_the_panel_never_takes_focus_the_tray_does(qtbot, services, win32, hotkeys):
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    services.last = ok("worse", item="Boots")
    app.overlay.panel.show_last_requested.emit()
    assert app.card.isVisible() and not app.card.active_mode
    assert app.card.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    app.tray.show_last_requested.emit()
    assert app.card.active_mode
    app.card.close_card()


def test_switch_character_from_the_panel(qtbot, services, win32, hotkeys, monkeypatch):
    app, _, _ = _overlay_app(qtbot, services, win32, hotkeys)
    asked: list[int] = []
    monkeypatch.setattr(services, "activate_pair", asked.append, raising=False)
    app.overlay.panel.switch_requested.emit(7)
    qtbot.waitUntil(lambda: asked == [7])
