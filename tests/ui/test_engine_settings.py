"""Settings → Engine section against a fake engine facade (no network, no disk)."""

from __future__ import annotations

import threading
from dataclasses import replace

import pytest
from conftest import FakeEngineStatus, FakeServices, engine

from poecoach.core.models import LiveState
from poecoach.ui.character import ENGINE_OFF
from poecoach.ui.main_window import ENGINE_NOTE, MainWindow

MIB = 1024 * 1024


READY = FakeEngineStatus("ready", "v0.15.0", message="Ready.")


class EngineServices(FakeServices):
    def __init__(self, status: FakeEngineStatus) -> None:
        super().__init__()
        self.status = status
        self.install_result = READY
        self.release = threading.Event()
        self.release.set()  # clear() to hold the install open
        self.cancel_seen: threading.Event | None = None
        self.installs = 0
        self.rollbacks = 0

    def engine_status(self) -> FakeEngineStatus:
        return self.status

    def install_engine(self, progress=None, cancel=None) -> FakeEngineStatus:
        self.installs += 1
        self.cancel_seen = cancel
        progress(100 * MIB, 402 * MIB)
        self.release.wait(5)
        self.status = self.install_result
        return self.status

    def rollback_engine(self) -> FakeEngineStatus:
        self.rollbacks += 1
        self.status = replace(READY, active_version="v0.14.0", previous_version=None)
        return self.status


def make(qtbot, status: FakeEngineStatus) -> tuple[MainWindow, EngineServices]:
    svc = EngineServices(status)
    w = MainWindow(svc)
    qtbot.addWidget(w)
    w.show_settings("Engine")
    return w, svc


@pytest.mark.parametrize(
    ("status", "label", "enabled"),
    [
        (FakeEngineStatus(), "Download (402 MiB)", True),
        (replace(READY, active_version="v0.14.0"), "Up to date", False),
        (
            replace(READY, state="update_available", active_version="v0.14.0"),
            "Update to v0.15.0",
            True,
        ),
        (replace(READY, state="broken"), "Re-download", True),
    ],
)
def test_primary_button_follows_state(qtbot, status, label, enabled):
    w, _ = make(qtbot, status)
    s = w.settings
    assert s.engine_primary.text() == label
    assert s.engine_primary.isEnabled() is enabled
    assert not s.engine_progress_row.isVisibleTo(s)


def test_name_state_and_note(qtbot):
    w, _ = make(qtbot, FakeEngineStatus(message="Not downloaded yet."))
    s = w.settings
    assert s.engine_name.text() == "Path of Building 2 · Not installed"
    assert s.engine_state.text() == "Not downloaded yet."
    assert s.engine_note.text() == ENGINE_NOTE
    s.refresh_engine(READY)
    assert s.engine_name.text() == "Path of Building 2 · v0.15.0"


def test_nothing_downloads_without_a_click(qtbot):
    _, svc = make(qtbot, FakeEngineStatus())
    assert svc.installs == 0


def test_install_runs_off_thread_and_updates_progress(qtbot):
    w, svc = make(qtbot, FakeEngineStatus())
    s = w.settings
    svc.release.clear()
    s.engine_primary.click()
    assert s.engine_progress_row.isVisibleTo(s)
    assert not s.engine_primary.isEnabled()  # no double start
    qtbot.waitUntil(lambda: s.engine_bar.value() == 100 * MIB)
    assert s.engine_bar.maximum() == 402 * MIB
    assert s.engine_progress_text.text() == "100 / 402 MiB"
    svc.release.set()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))
    assert s.engine_primary.text() == "Up to date"
    assert s.engine_name.text() == "Path of Building 2 · v0.15.0"


def test_cancel_sets_the_event(qtbot):
    w, svc = make(qtbot, FakeEngineStatus())
    s = w.settings
    svc.release.clear()
    s.engine_primary.click()
    qtbot.waitUntil(lambda: svc.cancel_seen is not None)
    assert not svc.cancel_seen.is_set()
    s.engine_cancel.click()
    assert svc.cancel_seen.is_set()
    svc.release.set()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))


def test_failure_message_is_shown(qtbot):
    w, svc = make(qtbot, FakeEngineStatus())
    s = w.settings
    svc.install_result = FakeEngineStatus(message="Download failed: check your connection.")
    s.engine_primary.click()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))
    assert s.engine_state.text() == "Download failed: check your connection."
    assert s.engine_primary.text() == "Download (402 MiB)"
    assert s.engine_primary.isEnabled()


def test_unexpected_exception_does_not_hang_the_section(qtbot):
    w, svc = make(qtbot, FakeEngineStatus())
    s = w.settings

    def boom(progress=None, cancel=None):
        raise RuntimeError("x")

    svc.install_engine = boom
    s.engine_primary.click()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))
    assert "Try again" in s.engine_state.text()
    assert s.engine_primary.isEnabled()


def test_rollback_button_visibility_and_action(qtbot):
    w, svc = make(qtbot, replace(READY, previous_version="v0.14.0"))
    s = w.settings
    assert s.engine_rollback.isVisibleTo(s)
    assert s.engine_rollback.text() == "Roll back to v0.14.0"
    s.engine_rollback.click()
    qtbot.waitUntil(lambda: svc.rollbacks == 1 and not s.engine_progress_row.isVisibleTo(s))
    assert s.engine_name.text() == "Path of Building 2 · v0.14.0"
    assert not s.engine_rollback.isVisibleTo(s)


def test_no_rollback_button_without_previous_version(qtbot):
    w, _ = make(qtbot, READY)
    assert not w.settings.engine_rollback.isVisibleTo(w.settings)


def test_character_engine_line_changes_when_ready(qtbot):
    w, _ = make(qtbot, FakeEngineStatus())
    w.refresh(LiveState(character="C", engine=engine("unknown", None)))
    assert w.character.engine_text.text() == ENGINE_OFF
    w.settings.engine_primary.click()
    qtbot.waitUntil(lambda: "Exact numbers on" in w.character.engine_text.text())
    assert w.character.engine_text.text() == "✓ Exact numbers on · Path of Building 2 v0.15.0"
    assert not w.character.engine_button.isVisibleTo(w.character)
    w.refresh(LiveState(character="C", engine=engine("unknown", None)))  # a tick keeps it
    assert "Exact numbers on" in w.character.engine_text.text()


def test_character_engine_line_follows_facade_after_a_later_broken_state(qtbot):
    w, svc = make(qtbot, READY)
    live = LiveState(character="C", engine=engine("ready", "v9"))  # the live tick must not matter
    w.refresh(live)
    assert "v0.15.0" in w.character.engine_text.text()
    svc.status = replace(READY, state="broken")
    w.refresh(live)
    assert w.character.engine_text.text() == ENGINE_OFF
    assert w.character.engine_button.isVisibleTo(w.character)


def test_live_ready_does_not_turn_the_line_on_without_an_install(qtbot):
    w, _ = make(qtbot, FakeEngineStatus())
    w.refresh(LiveState(character="C", engine=engine("ready", "v9")))
    assert w.character.engine_text.text() == ENGINE_OFF


def test_shutdown_cancels_a_running_download(qtbot):
    w, svc = make(qtbot, FakeEngineStatus())
    s = w.settings
    svc.release.clear()
    s.engine_primary.click()
    qtbot.waitUntil(lambda: svc.cancel_seen is not None)
    s.shutdown()
    assert svc.cancel_seen.is_set()
    svc.release.set()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))
