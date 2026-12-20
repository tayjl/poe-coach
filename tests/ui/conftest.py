"""Fake services facade and fake Win32 for the UI tests. No real hotkeys, no game, no sqlite."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint  # noqa: E402

from poecoach.core.models import (  # noqa: E402
    EngineState,
    LiveState,
    Method,
    SnapshotRef,
    Verdict,
    VerdictKind,
    WornConflict,
)
from poecoach.ui.card import VerdictCard  # noqa: E402


@dataclass
class CardResult:
    status: str
    verdict: Verdict | None = None
    item_name: str | None = None
    item_base: str | None = None
    rarity: str | None = None
    worn_slot: str | None = None
    worn_conflict: WornConflict | None = None
    candidate_slots: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()


def verdict(kind: str = "upgrade", **kw: Any) -> Verdict:
    kw.setdefault("method", Method.ROUGH)
    kw.setdefault("stage_label", "ACT 3")
    return Verdict(kind=VerdictKind(kind), **kw)


def ok(kind: str = "upgrade", **kw: Any) -> CardResult:
    return CardResult("verdict", verdict(kind, **kw))


@dataclass(frozen=True)
class FakeEngineStatus:
    state: str = "not_installed"
    active_version: str | None = None
    pinned_version: str = "v0.15.0"
    download_bytes: int = 402 * 1024 * 1024
    previous_version: str | None = None
    message: str = "Exact numbers are off."


class FakeServices:
    def engine_status(self) -> FakeEngineStatus:
        return FakeEngineStatus()

    def legacy_tree_status(self) -> str:
        return "unavailable"

    def record_legacy_tree_consent(self) -> None:
        pass

    def install_legacy_tree(self, progress=None, cancel=None) -> tuple[str, str | None]:
        return ("installed", None)

    def remove_legacy_tree(self) -> tuple[str, str | None]:
        return ("not_installed", None)

    def __init__(self) -> None:
        self.settings: dict[str, Any] = {}
        self.live = LiveState()
        self.changed = False
        self.default = ok("upgrade", slot="Ring", reason="Matches guide priorities 1, 2 and 4")
        self.results: dict[str, CardResult] = {}
        self.delay_s = 0.0
        self.hang = threading.Event()  # set() releases a hanging evaluation
        self.hanging = False
        self.evaluated: list[str] = []
        self.last: CardResult | None = None
        self.closed = False
        self.log_found = True
        self.checked: dict[int, CardResult] = {}  # id(fast card) -> the PoB-checked card
        self.check_delay_s = 0.0
        self.checks: list[str] = []
        self.equipped: list[tuple[str, str]] = []
        self.replaced: list[tuple[str, str]] = []
        self.sync_result = "unchanged"
        self.saves: list[Path] = []
        self.paste_error: Exception | None = None
        self.pasted: list[tuple[str, str]] = []

    def check_item(self, text: str, result: CardResult) -> CardResult:
        self.checks.append(text)
        if self.check_delay_s:
            time.sleep(self.check_delay_s)
        return self.checked.get(id(result), result)

    # -- Character tab reads: empty by default (test_character.py fills them in) --
    def character_slots(self) -> list[Any]:
        return []

    def guide_view(self) -> Any:
        return None

    def build_stats(self) -> Any:
        return None

    def build_stats_error(self) -> str | None:
        return None

    def refresh_build_stats(self) -> bool:
        return False

    def calibration_due(self) -> bool:
        return False

    def mark_calibration_nudged(self) -> None:
        pass

    def capture_begin(self) -> None:
        self.settings["capture.active"] = True

    def capture_end(self) -> None:
        self.settings["capture.active"] = False

    def mark_equipped(self, slot: str, item_text: str) -> None:
        self.equipped.append((slot, item_text))

    def confirm_worn_replacement(self, slot: str, item_text: str) -> None:
        self.replaced.append((slot, item_text))

    def sync_my_build(self) -> str:
        return self.sync_result

    def list_my_build_saves(self) -> list[Path]:
        return self.saves

    folder: Path | None = None

    def my_build_folder(self) -> Path | None:
        return self.folder

    def paste_pob_code(self, text: str, role: str = "mine") -> SnapshotRef:
        if self.paste_error:
            raise self.paste_error
        self.pasted.append((role, text))
        return SnapshotRef(source="code", name="Pasted", level_at=40)

    def tick(self) -> bool:
        changed, self.changed = self.changed, False
        return changed

    def live_state(self) -> LiveState:
        return self.live

    def evaluate_item_text(self, text: str) -> CardResult:
        self.evaluated.append(text)
        if self.hanging:
            self.hang.wait(10)
        elif self.delay_s:
            time.sleep(self.delay_s)
        result = self.results.get(text, self.default)
        self.last = result
        return result

    def last_card(self) -> CardResult | None:
        return self.last

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self.settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        self.settings[key] = value

    def close(self) -> None:
        self.closed = True


class FakeWin32:
    def __init__(self) -> None:
        self.poe_foreground = True
        self.exclusive_fullscreen = False
        self.taken: set[tuple[int, int]] = set()  # (modifiers, vk) another app already owns
        self.registered: dict[int, tuple[int, int]] = {}

    def is_poe_foreground(self) -> bool:
        return self.poe_foreground

    def is_exclusive_fullscreen(self) -> bool:
        return self.exclusive_fullscreen

    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool:
        if (modifiers, vk) in self.taken:
            return False
        self.registered[hotkey_id] = (modifiers, vk)
        return True

    def unregister_hotkey(self, hotkey_id: int) -> None:
        self.registered.pop(hotkey_id, None)


class FakeHotkeys:
    """Same shape as app.HotkeyHub, no Win32 behind it."""

    def __init__(self) -> None:
        self.callbacks: dict[int, Any] = {}
        self.chords: dict[int, tuple[int, int]] = {}
        self.fail = False

    def register(self, hotkey_id: int, modifiers: int, vk: int, callback: Any) -> bool:
        if self.fail:
            return False
        self.callbacks[hotkey_id] = callback
        self.chords[hotkey_id] = (modifiers, vk)
        return True

    def unregister(self, hotkey_id: int) -> None:
        self.callbacks.pop(hotkey_id, None)
        self.chords.pop(hotkey_id, None)

    def close(self) -> None:
        self.callbacks.clear()

    def press(self, hotkey_id: int) -> None:
        self.callbacks[hotkey_id]()


@dataclass
class Clock:
    now: float = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Cursor:
    pos: QPoint = field(default_factory=lambda: QPoint(400, 300))

    def __call__(self) -> QPoint:
        return QPoint(self.pos)


@pytest.fixture
def services() -> FakeServices:
    return FakeServices()


@pytest.fixture
def win32() -> FakeWin32:
    return FakeWin32()


@pytest.fixture
def hotkeys() -> FakeHotkeys:
    return FakeHotkeys()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def cursor() -> Cursor:
    return Cursor()


@pytest.fixture
def card(qtbot, services, hotkeys, clock, cursor) -> VerdictCard:
    c = VerdictCard(
        hotkeys=hotkeys,
        esc_closes=lambda: bool(services.get_setting("card.esc_closes", True)),
        cursor_pos=cursor,
        clock=clock,
    )
    qtbot.addWidget(c)
    return c


def engine(status: str = "ready", version: str | None = "0.9") -> EngineState:
    return EngineState(version=version, status=status)


@pytest.fixture(autouse=True)
def _bundled_fonts(qapp):
    """Load the bundled fonts so layout tests measure the faces the app really uses."""
    from poecoach.ui.theme import load_fonts

    assert load_fonts() == []
