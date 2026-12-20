from __future__ import annotations

import pytest
from conftest import CardResult, ok
from PySide6.QtCore import QElapsedTimer, QThreadPool
from PySide6.QtWidgets import QApplication

from poecoach.core.models import LiveState, Method
from poecoach.platform import win32 as real_win32
from poecoach.ui.app import (
    CARD_HOTKEY_ID,
    FULLSCREEN_TIP,
    CardController,
    HotkeyHub,
    PoeCoachApp,
    chord_to_win32,
)
from poecoach.ui.card import ESC_HOTKEY_ID, CardView


@pytest.fixture
def controller(qtbot, card, services, hotkeys, win32, cursor, clock):
    c = CardController(
        services, card, hotkeys, win32=win32, cursor_pos=cursor, clock=clock, pool=QThreadPool()
    )
    yield c
    services.hang.set()
    c._pool.waitForDone(2000)


def wait_visible(qtbot, card, timeout=1500):
    qtbot.waitUntil(card.isVisible, timeout=timeout)


def test_copy_in_game_shows_verdict(qtbot, controller, card, services):
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    wait_visible(qtbot, card)
    assert card.verdict_label.text() == "▲ UPGRADE"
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
    qtbot.waitUntil(lambda: bool(services.evaluated), timeout=1000)
    qtbot.wait(100)
    assert not card.isVisible()


def test_card_visible_within_200ms_of_copy(qtbot, services, win32, hotkeys):
    """Through the real QClipboard signal, with an instant fake."""
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    clipboard = QApplication.clipboard()
    timer = QElapsedTimer()
    timer.start()
    clipboard.setText("Rarity: Rare\nSome Ring")
    qtbot.waitUntil(app.card.isVisible, timeout=1000)
    elapsed = timer.elapsed()
    assert elapsed < 200, f"card took {elapsed} ms"
    print(f"card visible {elapsed} ms after clipboard change")
    app.card.close_card()


def test_slow_fake_shows_checking_then_verdict(qtbot, controller, card, services):
    services.delay_s = 0.4
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    assert not card.isVisible()  # nothing before 120 ms
    qtbot.waitUntil(lambda: card.verdict_label.text() == "⋯ CHECKING", timeout=1000)
    assert card.reason_label.text() == "Checking this item…"
    qtbot.waitUntil(lambda: card.verdict_label.text() == "▲ UPGRADE", timeout=2000)


def test_hanging_fake_shows_too_slow_at_2s(qtbot, controller, card, services):
    services.hanging = True
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    qtbot.waitUntil(
        lambda: card.isVisible() and "CAN'T READ" in card.verdict_label.text(), timeout=3500
    )
    assert card.reason_label.toolTip() == "" or "too long" in card.reason_label.toolTip()
    services.hang.set()


def test_exception_in_evaluation_shows_cant_read(qtbot, controller, card, services):
    def boom(_text):
        raise RuntimeError("engine down")

    services.evaluate_item_text = boom
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    wait_visible(qtbot, card)
    assert card.verdict_label.text() == "? CAN'T READ ITEM"


def test_same_item_again_uses_cache_and_double_signal_is_ignored(
    qtbot, controller, card, services, clock
):
    services.default = ok(method=Method.POB)  # only PoB-checked cards are cached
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
    services.results["B"] = ok("skip", slot="Amulet")
    controller.on_clipboard_changed("A")
    wait_visible(qtbot, card)
    clock.now += 1000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.verdict_label.text() == "▼ SKIP", timeout=1000)
    assert card.slot_label.text() == "Amulet"


def test_stale_result_is_dropped(qtbot, controller, card, services, clock):
    services.delay_s = 0.3
    services.results["B"] = ok("skip")
    controller.on_clipboard_changed("A")
    clock.now += 1000
    services.delay_s = 0
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.verdict_label.text() == "▼ SKIP", timeout=1000)
    qtbot.wait(500)
    assert card.verdict_label.text() == "▼ SKIP"


def test_show_last_card_opens_in_active_mode(qtbot, controller, card, services):
    services.last = ok("skip", slot="Boots")
    controller.show_last()
    assert card.isVisible() and card.active_mode
    assert card.verdict_label.text() == "▼ SKIP"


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
    assert card.verdict_label.text() == "▲ UPGRADE"


def test_hotkey_with_nothing_copied_shows_no_item(controller, card, services, hotkeys):
    hotkey_mode(services, controller)
    hotkeys.press(CARD_HOTKEY_ID)
    assert card.verdict_label.text() == "? NO ITEM"
    assert "Copy an item in the game first (Ctrl+C)." in (
        card.reason_label.toolTip() or card.reason_label.text()
    )


def test_hotkey_after_30s_shows_no_item(controller, card, services, hotkeys, clock):
    hotkey_mode(services, controller)
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    clock.now += 30_001
    hotkeys.press(CARD_HOTKEY_ID)
    assert card.verdict_label.text() == "? NO ITEM"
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
    qtbot.waitUntil(lambda: bool(services.evaluated), timeout=1000)
    app.card.close_card()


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
    services.default = ok(method=Method.POB)
    text = "Rarity: Rare\nItem"
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 1, timeout=1000)
    qtbot.waitUntil(lambda: bool(controller._cache), timeout=1000)
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)  # same context: cached
    assert len(services.evaluated) == 1
    services.live = LiveState(character="TestChar", level=46, deaths_session=0)
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 2, timeout=1000)


def test_job_failure_is_logged(qtbot, controller, card, services, caplog):
    def boom(text):
        raise RuntimeError("boom")

    services.evaluate_item_text = boom
    controller.on_clipboard_changed("Rarity: Rare\nItem")
    qtbot.waitUntil(lambda: "evaluating copied item failed" in caplog.text, timeout=1000)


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
    services.default = ok(method=Method.POB)
    text = "Rarity: Rare\nItem"
    services.settings["guides.signature"] = "a"
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: bool(controller._cache), timeout=1000)
    services.settings["guides.signature"] = "b"
    controller._last = ("", -1e9)
    controller.on_clipboard_changed(text)
    qtbot.waitUntil(lambda: len(services.evaluated) == 2, timeout=1000)


def test_quit_cancels_engine_download(qtbot, services, win32, hotkeys, monkeypatch):
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    assert not app.window.settings._engine_cancel.is_set()
    app.quit()
    assert app.window.settings._engine_cancel.is_set()
