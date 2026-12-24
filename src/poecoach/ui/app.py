"""App wiring: clipboard gate, card controller, hotkeys, 1 s tick (Phase 1 UI spec)."""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from ctypes import wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import truststore
from PySide6.QtCore import (
    QAbstractNativeEventFilter,
    QObject,
    QPoint,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QCursor, QKeySequence
from PySide6.QtWidgets import QApplication, QMessageBox

from poecoach.core.services import PairError
from poecoach.platform import win32 as real_win32
from poecoach.platform.autostart import TRAY_ARG
from poecoach.ui.answerview import fix_text
from poecoach.ui.art import app_icon
from poecoach.ui.card import LOADING, CardView, VerdictCard, expired, view_from_result
from poecoach.ui.main_window import MainWindow
from poecoach.ui.overlaywindow import OverlayWindow
from poecoach.ui.strip import status_for
from poecoach.ui.theme import QSS, Role, font, load_fonts
from poecoach.ui.told import Told
from poecoach.ui.tray import STILL_RUNNING, Tray
from poecoach.ui.widgets import Job, JobSignals

log = logging.getLogger(__name__)

LOG_NAME = "app.log"
CARD_HOTKEY_ID = 0x5044
LOADING_MS = 120
TOO_SLOW_MS = 2000
NOT_SAVED = "Not saved, try again"
DB_IN_USE = "The database is in use by another program. Close it and try again."
HOTKEY_KEEP_MS = 30_000
DUPLICATE_MS = 250  # Windows can fire dataChanged twice for one copy
CACHE_SIZE = 32
FULLSCREEN_TIP = "Set Path of Exile 2 to Windowed Fullscreen to see the card."
UPKEEP_FIRST_S = 5.0  # after the start, which is busy enough
UPKEEP_EVERY_S = 60.0  # only a look: prices are asked for at most hourly
BAD_KEY = "That key can't be used as a hotkey. Choose another key."
NO_FIX = "Couldn't try it. Copy the item again."
OVERLAY_WAITS = "The guide overlay opens when you're back in the game."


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


NOT_IN_FULLSCREEN = "Set the game to Windowed Fullscreen to copy your gear."
WAITING = ("loading", "too_slow")  # card states that have no answer yet


class _Signals(QObject):
    done = Signal(int, str, object)
    checked = Signal(int, str, object, object)  # seq, key, the fast card, the PoB-checked card


def needs_check(result: Any) -> bool:
    """A gear card without its answer yet: that takes PoB."""
    verdict = getattr(result, "verdict", None)
    return verdict is not None and verdict.answer is None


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
        except Exception:  # the card then says there are no numbers
            log.exception("PoB check failed")
            checked = result
        self._signals.checked.emit(self._seq, self._key, result, checked)
        answer = checked.verdict.answer
        if answer is None or answer.checks_done or not self._is_current():
            return
        try:  # the card has its answer; this adds what would change it
            final = self._services.finish_checks(checked)
        except Exception:
            log.exception("certainty checks failed")
            return
        if final is not checked:
            self._signals.checked.emit(self._seq, self._key, checked, final)


class CardController(QObject):
    """Clipboard gate + evaluation off the UI thread + card trigger modes."""

    tip_requested = Signal(str)
    has_last_card = Signal(bool)
    worn_changed = Signal()  # the card recorded an item as worn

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
        self._pair = _pair_key(services.pair_state())
        self._pair_gen: int | None = None  # of the card on screen
        self._cache: OrderedDict[str, Any] = OrderedDict()
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        self._signals.checked.connect(self._on_checked)
        self._text = ""  # the item the card shows, for "I'm wearing this"
        self._card_basis: Any = None  # the card's CardResult.basis, for "Replace"
        self._shown: CardView | None = None  # what the running job last put on the card
        self._fast: Any = None  # its fast result, while PoB checks it
        card.equip_requested.connect(self.equip)
        card.replace_requested.connect(self.replace_worn)
        self._result: Any = None  # the card's CardResult
        self._fixes = JobSignals()
        self._fixes.finished.connect(self._on_fix)
        card.fix_requested.connect(self.find_fix)
        self._loading = QTimer(self, singleShot=True, interval=LOADING_MS)
        self._loading.timeout.connect(self._show_loading)
        self._slow = QTimer(self, singleShot=True, interval=TOO_SLOW_MS)
        self._slow.timeout.connect(self._show_too_slow)

    # -- triggers -----------------------------------------------------------------------------

    def sync_pair(self) -> None:
        """A card belongs to one pair, build and guide: close it when any of them changes."""
        pair = _pair_key(self._services.pair_state())
        if pair == self._pair:
            return
        self._pair = pair
        self.drop_cards()  # its results carry the old pair_gen

    def drop_cards(self) -> None:
        """Close the card and forget cached and pending ones: what they compare against changed."""
        self._cancel_pending()  # a job still running can no longer deliver or be cached
        self._cache.clear()
        self._card.close_card()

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

    def show_last(self, *, active: bool = True) -> None:
        """Tray → Show last card: active mode, so keyboard users can reach Pin and Close.
        The guide panel asks passively: it sits over the game, which must keep the focus."""
        result = self._services.last_card()
        checking = result is not None and result is self._fast
        view = view_from_result(result, checking=checking) if result is not None else None
        if view:
            if checking:  # asked for again: the check updates this one
                self._shown, self._anchor = view, self._cursor_pos()
            else:  # the running job's waiting card must not cover what was asked for
                self._loading.stop()
                self._slow.stop()
                # a waiting card still owed its answer (not one the player closed) gets it
                if (
                    self._shown is not None
                    and self._shown.state in WAITING
                    and not self._dismissed(view)
                ):
                    self._shown = None
            self._pair_gen = getattr(result, "pair_gen", None)
            self._text = getattr(result, "item_text", "")
            self._card_basis = getattr(result, "basis", None)
            self._result = result
            self._card.present(view, active=active, anchor=self._cursor_pos())

    def hide_card(self) -> None:
        self._card.close_card()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            view = self._card.view
            if self._card.isVisible() and (view.state in WAITING or view.checking):
                self._card.close_card()  # pinned too: its answer is cancelled below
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
        self._shown = self._fast = None
        self._loading.stop()
        self._slow.stop()

    def _evaluate(self, text: str, key: str) -> None:
        self.sync_pair()
        self._cancel_pending()
        self._anchor = self._cursor_pos()
        live = self._services.live_state()  # a new level/stage/character changes the verdict
        # a rewritten guide may reuse stage ids; its signature stops stale verdicts being served
        signature = self._services.get_setting("guides.signature", "")
        gear = live.gear.taken_at if live.gear else None  # a new sync changes PoB's numbers
        key = (
            f"{self._pair}|{signature}|{live.character}|{live.level}|{live.act}"
            f"|{live.stage_id}|{gear}|{key}"
        )
        if key in self._cache:
            kept = self._cache[key]
            if kept is None or self._services.show_again(kept):  # it is the last card again
                self._cache.move_to_end(key)
                self._deliver(kept)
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
        if self._outdated(result):
            return
        if result is not None and not needs_check(result):
            self._remember(key, result)
        if needs_check(result):
            self._fast = result
        self._deliver(result, checking=needs_check(result))

    def _on_checked(self, seq: int, key: str, fast: Any, checked: Any) -> None:
        if seq != self._seq:
            return  # a newer copy superseded this one
        if self._outdated(checked):
            return
        answer = checked.verdict.answer
        # without numbers, or without the later checks, it is worth asking again
        if checked.verdict.method == "pob" and answer is not None and answer.checks_done:
            self._remember(key, checked)
        self._fast = None
        self._deliver(checked)

    def _current(self, result: Any) -> bool:
        """Is what `result` was judged against still so? None (can't read) rests on nothing."""
        return result is None or result.basis == self._services.verdict_basis

    def _outdated(self, result: Any) -> bool:
        """The gear or build changed under the running check: say so, don't show or keep it."""
        view = None if self._current(result) else view_from_result(result)
        if view is None or view.item is None:  # what isn't gear rests on no build
            return False
        view = expired(view, "outdated")
        if not self._dismissed(view):
            self._card.present(view, anchor=self._anchor)
        self._cancel_pending()
        return True

    def _remember(self, key: str, result: Any) -> None:
        self._cache[key] = result
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)

    def _deliver(self, result: Any, checking: bool = False) -> None:
        view = (
            view_from_result(result, checking=checking)
            if result is not None
            else CardView("parse_error")
        )
        if self._dismissed(view):  # it stays closed; Show last card and Loot still have the result
            if view is not None:
                self.has_last_card.emit(True)
            return
        if view is None:  # not an item: no card (and drop a "checking" card if one is up)
            if self._shown is not None or not self._card.pinned:
                self._card.close_card()
            return
        self._pair_gen = getattr(result, "pair_gen", None)
        self._text = getattr(result, "item_text", "")
        self._card_basis = getattr(result, "basis", None)
        self._result = result
        self._shown = view
        self._card.present(view, anchor=self._anchor)
        self.has_last_card.emit(True)

    def _dismissed(self, view: CardView | None) -> bool:
        """The running job had a card up and may not put `view` on it: the card was given to
        something else, or closed. A waiting card that closed by itself still takes an answer."""
        if self._shown is None:
            return False
        if self._card.view is not self._shown:
            return True
        if self._card.isVisible():
            return False
        return not (self._card.closed_itself and self._shown.state in WAITING and view is not None)

    def equip(self, slot: str) -> None:
        """The card's 'I'm wearing this' button: record the item in `slot`."""
        try:
            self._services.mark_equipped(slot, self._text, pair_gen=self._pair_gen)
        except sqlite3.OperationalError:  # another process holds the database
            self.tip_requested.emit(NOT_SAVED)  # the card stays, to try again
            return
        except ValueError as e:  # another pair's card, no build loaded, unknown slot
            self._refused(e)
            return
        self.drop_cards()  # PoB's numbers change with the worn item, also a running check's
        self.worn_changed.emit()
        self.tip_requested.emit(f"{slot} noted. Your next PoB2 save replaces this.")

    def replace_worn(self, slot: str) -> None:
        """The card's 'Replace' button: the user confirmed this copy replaces their worn `slot`."""
        try:
            self._services.confirm_worn_replacement(
                slot, self._text, pair_gen=self._pair_gen, basis=self._card_basis
            )
        except sqlite3.OperationalError:  # another process holds the database
            self.tip_requested.emit(NOT_SAVED)  # the card stays, to try again
            return
        except ValueError as e:
            self._refused(e)
            return
        self.drop_cards()  # PoB's numbers change with the worn item, also a running check's
        self.worn_changed.emit()
        self.tip_requested.emit(f"Replaced your worn {slot}.")

    def check_again(self, text: str = "") -> None:
        """The card's "Try again": the same copy once more, with the card where it is. Loot's
        "Check again": a copy of before (`text`), with the card at the pointer."""
        at = self._anchor
        self._cache.clear()
        self._evaluate(text or self._text, _hash(text or self._text))
        if not text:
            self._anchor = at

    def find_fix(self) -> None:
        """The card's "What would make this work?": try it with the items copied lately."""
        result, view = self._result, self._card.view

        def ask() -> tuple[CardView | None, str]:
            try:
                return view, fix_text(self._services.what_would_work(result))
            except PairError as e:  # its words are for the player
                return view, str(e)
            except Exception:
                log.exception("the search for a second item failed")
                return view, NO_FIX

        self._pool.start(Job("fix", ask, self._fixes))

    def _on_fix(self, _tag: str, found: Any, _error: Exception | None) -> None:
        view, text = found
        if view is self._card.view:  # else the card shows something else by now
            self._card.panel.show_fix(text)

    def _refused(self, error: ValueError) -> None:
        code = getattr(error, "code", "")
        if code in ("stale_card", "outdated_card"):  # said on the card itself
            self._cache.clear()
            self._card.expire("stale" if code == "stale_card" else "outdated")
        else:
            self.tip_requested.emit(str(error))

    def _show_loading(self) -> None:
        self._show_waiting(LOADING)

    def _show_too_slow(self) -> None:
        self._show_waiting(CardView("too_slow"))

    def _show_waiting(self, view: CardView) -> None:
        if not self._dismissed(None):
            self._shown = view
            self._card.present(view, anchor=self._anchor)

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


def _pair_key(state: Any) -> tuple | None:
    pair = state.pair
    if pair is None:
        return None
    sources = (
        (s.kind, str(s.path), s.snapshot_id) if s else None for s in (pair.build, pair.guide)
    )
    return (pair.id, *sources)


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


class _Relay(QObject):
    def __init__(self, call: Callable[[], None], parent: QObject) -> None:
        super().__init__(parent)
        self._call = call

    @Slot()
    def fire(self) -> None:
        self._call()


class Upkeep(threading.Thread):
    """Keeps the bulk prices fresh, and finds the game log once the game has made it.
    A daemon: a slow answer must not hold up quitting."""

    def __init__(self, services: Any) -> None:
        super().__init__(name="upkeep", daemon=True)
        self._services = services
        self._stopped = threading.Event()  # not _stop: Thread has a method of that name

    def run(self) -> None:
        wait = UPKEEP_FIRST_S
        while not self._stopped.wait(wait):
            wait = UPKEEP_EVERY_S
            for work in (self._services.find_client_log, self._prices):
                try:
                    work()
                except Exception:  # what is already stored stays in use
                    if not self._stopped.is_set():
                        log.exception("upkeep failed")

    def _prices(self) -> None:
        if self._services.prices_due():
            self._services.refresh_prices()

    def stop(self) -> None:
        self._stopped.set()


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
        self._win32, self._looking = win32, False  # looking for the log beside the game
        self._looked = JobSignals()
        self._looked.finished.connect(lambda *_: setattr(self, "_looking", False))
        self._weighing = False  # which slot is weakest
        self._weighed = JobSignals()
        self._weighed.finished.connect(self._on_weighed)
        self.hotkeys = hotkeys if hotkeys is not None else HotkeyHub(win32)
        self.card = VerdictCard(
            hotkeys=self.hotkeys,
            esc_closes=lambda: bool(services.get_setting("card.esc_closes", True)),
        )
        self.controller = CardController(services, self.card, self.hotkeys, win32=win32)
        self.window = MainWindow(
            services,
            self.controller.reload_settings,
            self.controller.try_hotkey,
            lambda kind, text: self.overlay.try_hotkey(kind, text),  # made below
        )
        self.controller.capture_sink = self._capture
        # neither makes tick() return True; has_last_card also means a new Loot row
        self.controller.worn_changed.connect(self.window.refresh_gear)
        self.controller.has_last_card.connect(lambda _has: self.window.request_page_refresh())
        self.window.settings.pairs.changed.connect(self.controller.sync_pair)
        self.window.character.pairs_changed_here.connect(self.controller.sync_pair)
        self.window.character.old_gear_cleared.connect(self.controller.drop_cards)
        self.window.stage_set.connect(self.controller.drop_cards)
        self.tray = Tray()
        self.window.settings.settings_changed.connect(self.card.sync_esc)
        self.window.first_hidden_to_tray.connect(lambda: self.tray.tell(STILL_RUNNING))
        self.controller.tip_requested.connect(self.tray.tell)
        self.card.go_requested.connect(self._go)
        self.window.check_requested.connect(self.controller.check_again)
        self.controller.has_last_card.connect(self.tray.set_has_last_card)
        self.card.visibility_changed.connect(self.tray.set_card_visible)
        self.tray.open_requested.connect(self.show_window)
        self.tray.settings_requested.connect(self.window.show_settings)
        self.tray.show_last_requested.connect(self.controller.show_last)
        self.tray.hide_card_requested.connect(self.controller.hide_card)
        self.tray.pause_toggled.connect(self.controller.set_paused)
        self.tray.pause_toggled.connect(lambda _paused: self._sync_edge())
        self.tray.quit_requested.connect(self.quit)
        strip = self.window.strip  # its menu mirrors the tray's; both drive the same slots
        self.controller.has_last_card.connect(strip.set_has_last_card)
        strip.show_last_requested.connect(self.controller.show_last)
        strip.pause_toggled.connect(self.tray.pause_action.setChecked)
        self.tray.pause_toggled.connect(strip.set_paused)
        self.tray.pause_toggled.connect(lambda _paused: self._sync_strip())
        strip.quit_requested.connect(self.quit)
        self._wire_overlay()
        self._wire_told()
        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(
            lambda: self.controller.on_clipboard_data_changed(self.clipboard.text)
        )

        self.window.character.capture_changed.connect(lambda _on: self._sync_edge())
        self.timer = QTimer(self, interval=tick_ms)
        self.timer.timeout.connect(self.tick)
        self.upkeep = Upkeep(services)
        self._has_quit = False

    def _wire_overlay(self) -> None:
        get = self.services.get_setting
        self.overlay = OverlayWindow(
            self.hotkeys,
            geometry=get("overlay.geometry"),
            opacity=get("overlay.opacity", "solid"),
            text=get("overlay.text", "auto"),
            strip=bool(get("overlay.strip", False)),
            hint=not get("overlay.hint_shown", False),
        )
        self.overlay.hint_shown.connect(lambda: self.window._remember("overlay.hint_shown", True))
        self.overlay.blocked.connect(self.tray.tell)
        self.overlay.strip_shown.connect(lambda: self.card.isVisible() and self.card.raise_())
        self.window.settings.overlay.changed.connect(
            lambda key: self.overlay.apply_setting(key, get(key))
        )
        self.overlay.geometry_changed.connect(
            lambda places: self.window._remember("overlay.geometry", places)
        )
        # the card stays on top of a panel that appears after it
        self.overlay.visibility_changed.connect(
            lambda on: on and self.card.isVisible() and self.card.raise_()
        )
        self.tray.overlay_requested.connect(self._open_overlay)
        self.window.page_data_changed.connect(self._feed_overlay)
        self.window.character.walk_changed.connect(self.overlay.set_walk)
        self.overlay.walk_paused.connect(self._walk_paused)
        panel = self.overlay.panel
        panel.show_last_requested.connect(lambda: self.controller.show_last(active=False))
        panel.switch_requested.connect(
            # the Character tab's own write: off the UI thread, errors shown there
            lambda pair_id: self.window.character._write_pair(
                lambda: self.services.activate_pair(pair_id)
            )
        )
        for asked in (panel.add_guide_requested, panel.choose_guide_requested):
            asked.connect(self.window.choose_guide)
        panel.choose_character_requested.connect(self.window.show_pairs)
        panel.finish_setup_requested.connect(self.window.finish_setup)
        panel.retry_requested.connect(self._retry_numbers)
        panel.find_log_requested.connect(self._show_log_help)

    def _wire_told(self) -> None:
        """An answer, a gem or a reward, from the overlay or a page: one writer for all."""
        self.told, panel = Told(self.services), self.overlay.panel
        self.told.written.connect(self._on_told)
        self.told.refused.connect(self.tray.tell)
        self.told.settled.connect(self.window.request_page_refresh)  # shows what was read
        self.told.settled.connect(panel.settled)
        for source in (panel, *self.window.tellers()):
            for name, does in (
                ("answered", self.told.answer),
                ("gem_done", self.told.gem_done),
                ("gem_undone", self.told.undo_gem),
                ("reward_got", self.told.got_reward),
                ("trade_requested", self.told.open_trade),
            ):
                if (signal := getattr(source, name, None)) is not None:
                    signal.connect(does)

    def _on_told(self, what: str) -> None:
        if what != "no":
            self.controller.drop_cards()  # what they compare against changed
        self.window.refresh_gear()
        if what in ("gem", "reward"):
            self.window.character.recompute(force=True)  # that page sees neither

    def _feed_overlay(self) -> None:
        self.overlay.panel.set_panel(self.services.page_data().panel)

    def _walk_paused(self, why: str) -> None:
        key = self.overlay.hotkey
        how = f"Press {key} in the game" if key else "Open the overlay from the tray icon"
        said = {"closed": f"{how} to go on.", "fullscreen": NOT_IN_FULLSCREEN}
        self.window.character.pause_walk(said.get(why, ""))

    def _retry_numbers(self) -> None:
        """The panel's "Try again". Without an engine there is nothing to ask again, and only
        Settings may start its download."""
        if self.services.engine_status().state in ("ready", "update_available"):
            self.window.character.recompute(force=True)
        else:
            self.window.show_settings("engine")

    def _open_overlay(self) -> None:
        self.overlay.open()
        if not self.overlay.isVisible():  # it waits for the game: don't seem to do nothing
            self.tray.tell(OVERLAY_WAITS)

    def _show_log_help(self) -> None:
        self.window.show_settings("game")

    def _go(self, where: str) -> None:
        """The button of a card that can't tell (answerview.FIXES): where its fix is."""
        if where == "again":
            self.controller.check_again()
            return
        self.controller.hide_card()  # it would lie over the page
        if where.startswith("capture:"):
            self.window.copy_slot(where.partition(":")[2])
            return
        pair = self.services.pair_state().pair
        {
            "setup": self.window.finish_setup,
            "build": lambda: self.window.show_pairs(pair.id if pair else None),
            "engine": lambda: self.window.show_settings("engine"),
            "log": self._show_log_help,
            "skill": self.window.pick_main_skill,
        }[where]()

    def _log_found(self) -> bool:
        flag = getattr(self.services, "log_found", True)
        return bool(flag() if callable(flag) else flag)

    def start(self) -> None:
        self.controller.reload_settings()
        self.tray.set_has_last_card(self.services.last_card() is not None)
        self._refresh()
        self.window.request_page_refresh()
        self.tray.show()
        # after the card's key, and after the tray is up so the message is seen
        if msg := self.overlay.register_hotkey(
            self.services.get_setting("overlay.hotkey") or "Ctrl+G"
        ):
            self.tray.tell(msg)
            self.window.settings.overlay.show_error(msg)
        if msg := self.overlay.register_view_hotkey(
            self.services.get_setting("overlay.view_hotkey")
        ):
            self.tray.tell(msg)
            self.window.settings.overlay.show_error(msg)
        self.timer.start()
        self.upkeep.start()
        self.window.show()

    def _look_beside_the_game(self) -> None:
        """No log yet and the game is in front: its own folder has one, wherever that is."""
        if self._looking or self._log_found():
            return
        exe = self._win32.foreground_exe()
        if not self._win32.exe_matches_poe(exe):
            return
        self._looking = True
        work = Job("log", lambda: self.services.find_client_log(Path(exe)), self._looked)
        QThreadPool.globalInstance().start(work)

    def tick(self) -> None:
        self._look_beside_the_game()
        changed = self.services.tick()
        self.controller.sync_pair()
        self.overlay.tick()
        if not self._weighing and self.services.weakest_due():
            self._weighing = True
            QThreadPool.globalInstance().start(
                Job("weakest", self.services.weakest_slot, self._weighed)
            )
        if changed:
            self._refresh()
            self.window.request_page_refresh()

    def _on_weighed(self, _tag: str, _slot: Any, error: Exception | None) -> None:
        if error is not None:  # not again on every tick: until the app starts anew
            log.error("weakest slot not worked out", exc_info=error)
            return
        self._weighing = False
        self.window.request_page_refresh()

    def _capture(self, text: str) -> bool:
        """The clipboard in capture mode; a handled copy may have stored a worn item."""
        self.overlay.check_walk()
        handled = self.window.character.on_clipboard_text(text)
        if handled:
            self.window.refresh_gear()
        return handled

    def _sync_edge(self) -> None:
        paused = self.controller.paused
        self.card.set_edge(
            "paused" if paused else "waiting" if self.window.character.capturing else "normal"
        )

    def _sync_strip(self) -> None:
        self.window.strip.set_status(*status_for(self.controller.paused, not self._log_found()))

    def _refresh(self) -> None:
        live = self.services.live_state()
        found = self._log_found()
        self.window.refresh(live, found)
        self.tray.update_status(live, not found)
        self._sync_strip()

    def show_window(self) -> None:
        if self.window.isMinimized():
            self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def quit(self) -> None:
        if self._has_quit:  # the services are closed: nothing left to save or stop
            return
        self.timer.stop()
        self.upkeep.stop()
        self.card.close_card()
        self.overlay.shutdown()
        if self.window.character.capturing:
            self.window.character.end_capture()  # clears the persisted capture.active flag
        self.window.save_geometry()
        self.window.shutdown()  # cancel a running engine download first
        QThreadPool.globalInstance().waitForDone(3000)  # bounded, never blocks quit forever
        self.hotkeys.close()
        self.tray.hide()
        self.services.close()
        self._has_quit = True
        QApplication.quit()


def start_log(folder: Path) -> None:
    """Warnings and crashes go to `app.log` in the data folder: a windowed app has no console.
    It stays on this PC, at most 1 MB."""
    handlers: list[logging.Handler] = [logging.StreamHandler()] if sys.stderr else []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                folder / LOG_NAME, maxBytes=500_000, backupCount=1, encoding="utf-8", delay=True
            )
        )
    except OSError:
        pass  # the database will say what is wrong with the folder
    form = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.WARNING, format=form, handlers=handlers, force=True)

    def crashed(kind: Any, error: Any, trace: Any) -> None:
        log.critical("unhandled error", exc_info=(kind, error, trace))

    sys.excepthook = crashed  # Qt slots and pool jobs end up here too
    threading.excepthook = lambda a: crashed(a.exc_type, a.exc_value, a.exc_traceback)


def instance_name(db_path: Path) -> str:
    """One running copy per database: a second one would check items against stale gear."""
    path = os.path.normcase(os.path.abspath(db_path))
    return "poe-coach-" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]


def watch_event(handle: int, wake: Callable[[], None]) -> QObject:
    """Call `wake` each time the Windows event is set, for as long as the result is kept."""
    from PySide6.QtCore import QWinEventNotifier  # Windows only
    from shiboken6 import VoidPtr  # PySide takes no plain int for a HANDLE

    notifier = QWinEventNotifier(VoidPtr(handle))
    relay = _Relay(wake, notifier)
    notifier.activated.connect(relay.fire)  # a slot without arguments: it can't pass the HANDLE
    return notifier


def main(argv: Sequence[str] | None = None) -> int:
    from poecoach.core.services import BackupError, Services  # lazy: a light import
    from poecoach.storage.db import default_db_path

    args = list(argv) if argv is not None else sys.argv
    in_tray = TRAY_ARG in args  # started with Windows: no window until it is asked for
    claim = real_win32.claim_instance(instance_name(default_db_path()), wake=not in_tray)
    if claim is None:  # already running: that copy shows its window
        return 0
    start_log(default_db_path().parent)
    # Windows checks the certificates. Python alone knows only those Windows happens to have fetched
    # before, so on a new PC every download would fail.
    truststore.inject_into_ssl()
    app = QApplication([a for a in args if a != TRAY_ARG])
    app.setQuitOnLastWindowClosed(False)
    for name in load_fonts():
        log.warning("bundled font failed to load: %s (falling back to a system font)", name)
    app.setFont(font(Role.BODY))
    app.setWindowIcon(app_icon())
    app.setStyleSheet(QSS)
    try:
        services = Services()
    except (BackupError, sqlite3.DatabaseError, OSError) as e:  # or the app just never appears
        log.error("database not opened", exc_info=True)
        # the primary result code; extended ones (SQLITE_BUSY_SNAPSHOT, ...) add high bytes
        code = getattr(e, "sqlite_errorcode", 0) & 0xFF
        if isinstance(e, BackupError):
            text = str(e)
        elif code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            text = DB_IN_USE
        else:
            text = f"Could not open the database: {e}"
        QMessageBox.critical(None, "poe-coach", text)
        return 1
    shell = PoeCoachApp(services)
    if isinstance(shell.hotkeys, QAbstractNativeEventFilter):
        app.installNativeEventFilter(shell.hotkeys)
    try:
        unseen = Qt.WidgetAttribute.WA_DontShowOnScreen  # start() shows the window: no flash
        shell.window.setAttribute(unseen, in_tray)
        shell.start()
        if in_tray:
            shell.window.hide()
            shell.window.setAttribute(unseen, False)
        if claim:
            again = watch_event(claim, shell.show_window)  # noqa: F841 - kept while the app runs
        return app.exec()
    finally:
        shell.hotkeys.close()


if __name__ == "__main__":
    raise SystemExit(main())
