"""App wiring: clipboard gate, card controller, hotkeys, 1 s tick (Phase 1 UI spec)."""

from __future__ import annotations

import hashlib
import logging
import sys
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from ctypes import wintypes
from typing import Any

from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QObject,
    QPoint,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QCursor, QKeySequence
from PySide6.QtWidgets import QApplication

from poecoach.platform import win32 as real_win32
from poecoach.ui.card import CardView, VerdictCard, view_from_result
from poecoach.ui.main_window import MainWindow
from poecoach.ui.theme import QSS, load_fonts
from poecoach.ui.tray import STILL_RUNNING, Tray

log = logging.getLogger(__name__)

CARD_HOTKEY_ID = 0x5044
LOADING_MS = 120
TOO_SLOW_MS = 2000
HOTKEY_KEEP_MS = 30_000
DUPLICATE_MS = 250  # Windows can fire dataChanged twice for one copy
CACHE_SIZE = 32
FULLSCREEN_TIP = "Set Path of Exile 2 to Windowed Fullscreen to see the card."
BAD_KEY = "That key can't be used as a hotkey. Choose another key."


class HotkeyHub(QAbstractNativeEventFilter):
    """RegisterHotKey owner. WM_HOTKEY arrives in the Qt thread's native event loop."""

    def __init__(self, win32: Any = real_win32) -> None:
        super().__init__()
        self._win32 = win32
        self._callbacks: dict[int, Callable[[], None]] = {}

    def register(
        self, hotkey_id: int, modifiers: int, vk: int, callback: Callable[[], None]
    ) -> bool:
        if not self._win32.register_hotkey(hotkey_id, modifiers, vk):
            return False
        self._callbacks[hotkey_id] = callback
        return True

    def unregister(self, hotkey_id: int) -> None:
        if self._callbacks.pop(hotkey_id, None) is not None:
            self._win32.unregister_hotkey(hotkey_id)

    def close(self) -> None:
        for hotkey_id in list(self._callbacks):
            self.unregister(hotkey_id)

    def dispatch(self, hotkey_id: int) -> None:
        callback = self._callbacks.get(hotkey_id)
        if callback:
            callback()

    def nativeEventFilter(self, event_type: Any, message: Any) -> tuple[bool, int]:
        if sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == real_win32.WM_HOTKEY and msg.wParam in self._callbacks:
                self.dispatch(msg.wParam)
                return True, 0
        return False, 0


def chord_to_win32(text: str) -> tuple[int, int] | None:
    """'Ctrl+Shift+Q' -> (RegisterHotKey modifiers, virtual-key) or None."""
    seq = QKeySequence(text)
    if seq.isEmpty():
        return None
    combo = seq[0]
    mods = combo.keyboardModifiers()
    flags = 0
    if mods & Qt.KeyboardModifier.ControlModifier:
        flags |= real_win32.MOD_CONTROL
    if mods & Qt.KeyboardModifier.AltModifier:
        flags |= real_win32.MOD_ALT
    if mods & Qt.KeyboardModifier.ShiftModifier:
        flags |= real_win32.MOD_SHIFT
    vk = real_win32.vk_from_qt_key(combo.key().value)
    return None if vk is None else (flags, vk)


class _Signals(QObject):
    done = Signal(int, str, object)
    checked = Signal(int, str, object, object)  # seq, key, the fast card, the PoB-checked card


def needs_check(result: Any) -> bool:
    """Only a Rough verdict card gets the second, PoB-checked pass."""
    verdict = getattr(result, "verdict", None)
    return (
        result is not None
        and str(getattr(result.status, "value", result.status)) == "verdict"
        and verdict is not None
        and str(getattr(verdict.method, "value", verdict.method)) == "rough"
    )


def _age(seconds: float) -> str:
    minutes = max(1, int(seconds // 60))
    if minutes < 60:
        return f"{minutes}m"
    return f"{minutes // 60}h" if minutes < 24 * 60 else f"{minutes // (24 * 60)}d"


class _Job(QRunnable):
    def __init__(
        self,
        services: Any,
        text: str,
        seq: int,
        key: str,
        signals: _Signals,
        is_current: Callable[[], bool] = lambda: True,
    ) -> None:
        super().__init__()
        self._services = services
        self._text = text
        self._seq = seq
        self._key = key
        self._signals = signals
        self._is_current = is_current

    def run(self) -> None:
        try:
            result = self._services.evaluate_item_text(self._text)
        except Exception:  # the card shows "can't read"; never crash the pool thread
            log.exception("evaluating copied item failed")
            result = None
        self._signals.done.emit(self._seq, self._key, result)
        if not needs_check(result) or not self._is_current():
            return
        try:  # blocking: loads the build into PoB on the first call
            checked = self._services.check_item(self._text, result)
        except Exception:  # shutdown races; the fast card stays
            log.exception("PoB check failed")
            checked = result
        self._signals.checked.emit(self._seq, self._key, result, checked)


class CardController(QObject):
    """Clipboard gate + evaluation off the UI thread + card trigger modes."""

    tip_requested = Signal(str)
    has_last_card = Signal(bool)

    def __init__(
        self,
        services: Any,
        card: VerdictCard,
        hotkeys: Any,
        *,
        win32: Any = real_win32,
        cursor_pos: Callable[[], QPoint] = QCursor.pos,
        clock: Callable[[], float] = lambda: time.monotonic() * 1000,
        pool: QThreadPool | None = None,
    ) -> None:
        super().__init__()
        self._services = services
        self._card = card
        self._hotkeys = hotkeys
        self._win32 = win32
        self._cursor_pos = cursor_pos
        self._clock = clock
        self._pool = pool or QThreadPool.globalInstance()
        self.paused = False
        # Capture mode (Character tab) takes the copied text before the verdict card sees it.
        self.capture_sink: Callable[[str], bool] | None = None
        self._hotkey_active = False
        self._held: tuple[str, float] | None = None
        self._last: tuple[str, float] = ("", -1e9)
        self._seq = 0
        self._anchor = QPoint()
        self._cache: OrderedDict[str, Any] = OrderedDict()
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        self._signals.checked.connect(self._on_checked)
        self._text = ""  # the item the card shows, for "I'm wearing this"
        card.equip_requested.connect(self.equip)
        card.replace_requested.connect(self.replace_worn)
        self._loading = QTimer(self, singleShot=True, interval=LOADING_MS)
        self._loading.timeout.connect(self._show_loading)
        self._slow = QTimer(self, singleShot=True, interval=TOO_SLOW_MS)
        self._slow.timeout.connect(self._show_too_slow)

    # -- triggers -----------------------------------------------------------------------------

    def on_clipboard_data_changed(self, read_text: Callable[[], str]) -> None:
        """Clipboard signal entry: the text is only read once PoE is the focused app."""
        if self.paused or not self._win32.is_poe_foreground():
            return
        if self.capture_sink is not None and self.capture_sink(read_text()):
            return
        self.on_clipboard_changed(read_text())

    def on_clipboard_changed(self, text: str) -> None:
        if self.paused or not text.strip() or not self._win32.is_poe_foreground():
            return
        key = _hash(text)
        now = self._clock()
        if key == self._last[0] and now - self._last[1] < DUPLICATE_MS:
            return
        self._last = (key, now)
        self._fullscreen_tip()
        if self._hotkey_active:
            self._held = (text, now)
            return
        self._evaluate(text, key)

    def on_hotkey(self) -> None:
        if self.paused:
            return
        if self._held and self._clock() - self._held[1] <= HOTKEY_KEEP_MS:
            text = self._held[0]
            self._evaluate(text, _hash(text))
        else:
            self._card.present(CardView("no_item"), anchor=self._cursor_pos())

    def show_last(self) -> None:
        """Tray → Show last card: active mode, so keyboard users can reach Pin and Close."""
        result = self._services.last_card()
        view = view_from_result(result, gear=self._gear_text()) if result is not None else None
        if view:
            self._card.present(view, active=True, anchor=self._cursor_pos())

    def hide_card(self) -> None:
        self._card.close_card()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self._cancel_pending()
            self._unregister_card_hotkey()
        else:
            self.reload_settings()

    def _fullscreen_tip(self) -> None:
        if self._win32.is_exclusive_fullscreen() and not self._services.get_setting(
            "ui.fullscreen_tip_shown", False
        ):
            self._services.set_setting("ui.fullscreen_tip_shown", True)
            self.tip_requested.emit(FULLSCREEN_TIP)

    # -- evaluation ---------------------------------------------------------------------------

    def _cancel_pending(self) -> None:
        self._seq += 1
        self._loading.stop()
        self._slow.stop()

    def _gear_text(self) -> str:
        live = self._services.live_state()
        if live.gear is None:
            return "no gear"
        age = live.snapshot_age_s
        return f"gear {_age(age)}" if age is not None else "gear synced"

    def _evaluate(self, text: str, key: str) -> None:
        self._cancel_pending()
        self._text = text
        self._anchor = self._cursor_pos()
        live = self._services.live_state()  # a new level/stage/character changes the verdict
        # a rewritten guide may reuse stage ids; its signature stops stale verdicts being served
        signature = self._services.get_setting("guides.signature", "")
        gear = live.gear.taken_at if live.gear else None  # a new sync changes PoB's numbers
        key = f"{signature}|{live.character}|{live.level}|{live.stage_id}|{gear}|{key}"
        if key in self._cache:
            self._cache.move_to_end(key)
            self._deliver(self._cache[key])
            return
        self._loading.start()
        self._slow.start()
        seq = self._seq
        self._pool.start(
            _Job(self._services, text, seq, key, self._signals, lambda: seq == self._seq)
        )

    def _on_done(self, seq: int, key: str, result: Any) -> None:
        if seq != self._seq:
            return  # a newer copy superseded this one
        self._loading.stop()
        self._slow.stop()
        if result is not None and not needs_check(result):
            self._remember(key, result)
        self._deliver(result, checking=needs_check(result))

    def _on_checked(self, seq: int, key: str, fast: Any, checked: Any) -> None:
        if seq != self._seq:
            return  # a newer copy superseded this one
        verdict = getattr(checked, "verdict", None)
        method = getattr(verdict, "method", None)
        if str(getattr(method, "value", method)) == "pob":  # a Rough fallback is re-checked
            self._remember(key, checked)
        self._deliver(checked)

    def _remember(self, key: str, result: Any) -> None:
        self._cache[key] = result
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)

    def _deliver(self, result: Any, checking: bool = False) -> None:
        view = (
            view_from_result(result, gear=self._gear_text(), checking=checking)
            if result is not None
            else CardView("parse_error")
        )
        if view is None:  # not an item: no card (and drop a "checking" card if one is up)
            self._card.close_card()
            return
        self._card.present(view, anchor=self._anchor)
        self.has_last_card.emit(True)

    def equip(self, slot: str) -> None:
        """The card's 'I'm wearing this' button: record the item in `slot`."""
        try:
            self._services.mark_equipped(slot, self._text)
        except ValueError as e:  # no build loaded, unknown slot
            self.tip_requested.emit(str(e))
            return
        self._cache.clear()  # PoB's numbers change with the worn item
        self._card.close_card()
        self.tip_requested.emit(f"{slot} noted. Your next PoB2 save replaces this.")

    def replace_worn(self, slot: str) -> None:
        """The card's 'Replace' button: the user confirmed this copy replaces their worn `slot`."""
        try:
            self._services.confirm_worn_replacement(slot, self._text)
        except ValueError as e:
            self.tip_requested.emit(str(e))
            return
        self._cache.clear()  # PoB's numbers change with the worn item
        self._card.close_card()
        self.tip_requested.emit(f"Replaced your worn {slot}.")

    def _show_loading(self) -> None:
        self._card.present(CardView("loading"), anchor=self._anchor)

    def _show_too_slow(self) -> None:
        self._card.present(CardView("too_slow"), anchor=self._anchor)

    # -- settings / hotkey --------------------------------------------------------------------

    def _register_card_hotkey(self, text: str) -> str | None:
        parsed = chord_to_win32(text)
        if parsed is None:
            return BAD_KEY
        if not self._hotkeys.register(CARD_HOTKEY_ID, parsed[0], parsed[1], self.on_hotkey):
            return f"Another app already uses {text}. Choose another key."
        self._hotkey_active = True
        return None

    def _unregister_card_hotkey(self) -> None:
        self._hotkeys.unregister(CARD_HOTKEY_ID)
        self._hotkey_active = False

    def reload_settings(self) -> str | None:
        """Apply card.trigger / card.hotkey. Returns a hotkey error, if any."""
        self._unregister_card_hotkey()
        if self.paused:
            return None  # resuming re-registers
        get = self._services.get_setting
        key = get("card.hotkey", "") or ""
        if get("card.trigger", "copy") != "hotkey" or not key:
            return None  # copy mode stays active when no hotkey is set
        return self._register_card_hotkey(key)

    def try_hotkey(self, text: str) -> str | None:
        """Try a new chord; on failure put the previous valid one back."""
        self._unregister_card_hotkey()
        error = self._register_card_hotkey(text)
        if error:
            previous = self._services.get_setting("card.hotkey", "") or ""
            if previous:
                self._register_card_hotkey(previous)
        return error


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


class PoeCoachApp(QObject):
    """Owns the window, tray, card and controller; ticks the facade once a second."""

    def __init__(
        self,
        services: Any,
        *,
        win32: Any = real_win32,
        hotkeys: Any = None,
        tick_ms: int = 1000,
    ) -> None:
        super().__init__()
        self.services = services
        self.hotkeys = hotkeys if hotkeys is not None else HotkeyHub(win32)
        self.card = VerdictCard(
            hotkeys=self.hotkeys,
            esc_closes=lambda: bool(services.get_setting("card.esc_closes", True)),
        )
        self.controller = CardController(services, self.card, self.hotkeys, win32=win32)
        self.window = MainWindow(
            services, self.controller.reload_settings, self.controller.try_hotkey
        )
        self.controller.capture_sink = self.window.character.on_clipboard_text
        self.tray = Tray()
        self.window.settings.settings_changed.connect(self.card.sync_esc)
        self.window.first_hidden_to_tray.connect(lambda: self.tray.tell(STILL_RUNNING))
        self.controller.tip_requested.connect(self.tray.tell)
        self.controller.has_last_card.connect(self.tray.set_has_last_card)
        self.card.visibility_changed.connect(self.tray.set_card_visible)
        self.tray.open_requested.connect(self._open)
        self.tray.settings_requested.connect(self.window.show_settings)
        self.tray.show_last_requested.connect(self.controller.show_last)
        self.tray.hide_card_requested.connect(self.controller.hide_card)
        self.tray.pause_toggled.connect(self.controller.set_paused)
        self.tray.quit_requested.connect(self.quit)
        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(
            lambda: self.controller.on_clipboard_data_changed(self.clipboard.text)
        )

        self.timer = QTimer(self, interval=tick_ms)
        self.timer.timeout.connect(self.tick)

    def _log_found(self) -> bool:
        flag = getattr(self.services, "log_found", True)
        return bool(flag() if callable(flag) else flag)

    def start(self) -> None:
        self.controller.reload_settings()
        self.tray.set_has_last_card(self.services.last_card() is not None)
        self._refresh()
        self.tray.show()
        self.timer.start()
        self.window.show()

    def tick(self) -> None:
        if self.services.tick():
            self._refresh()

    def _refresh(self) -> None:
        live = self.services.live_state()
        found = self._log_found()
        self.window.refresh(live, found)
        self.tray.update_status(live, not found)

    def _open(self) -> None:
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def quit(self) -> None:
        self.timer.stop()
        self.card.close_card()
        if self.window.character.capturing:
            self.window.character.end_capture()  # clears the persisted capture.active flag
        self.window.save_geometry()
        self.window.settings.shutdown()  # cancel a running engine download first
        QThreadPool.globalInstance().waitForDone(3000)  # bounded, never blocks quit forever
        self.hotkeys.close()
        self.tray.hide()
        self.services.close()
        QApplication.quit()


def main(argv: Sequence[str] | None = None) -> int:
    from poecoach.core.services import Services  # lazy: keeps `import poecoach.ui.app` light

    app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setQuitOnLastWindowClosed(False)
    for name in load_fonts():
        log.warning("bundled font failed to load: %s (falling back to Georgia/Segoe UI)", name)
    app.setStyleSheet(QSS)
    shell = PoeCoachApp(Services())
    if isinstance(shell.hotkeys, QAbstractNativeEventFilter):
        app.installNativeEventFilter(shell.hotkeys)
    try:
        shell.start()
        return app.exec()
    finally:
        shell.hotkeys.close()


if __name__ == "__main__":
    raise SystemExit(main())
