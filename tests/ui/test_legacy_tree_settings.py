"""Settings → Engine: the opt-in legacy 0.5 passive tree row."""

from __future__ import annotations

import pytest
from conftest import FakeServices

from poecoach.ui.main_window import LEGACY_FAILED, LEGACY_WARNING, MainWindow


class LegacyServices(FakeServices):
    def __init__(self, status: str, fail: bool = False, result: tuple | None = None) -> None:
        super().__init__()
        self.status = status
        self.fail = fail
        self.result = result  # canned (status, message) for install
        self.calls: list[str] = []

    def legacy_tree_status(self) -> str:
        return self.status

    def record_legacy_tree_consent(self) -> None:
        self.calls.append("consent")

    def install_legacy_tree(self, progress=None, cancel=None) -> tuple[str, str | None]:
        self.calls.append("install")
        if self.fail:
            raise RuntimeError("network down")
        if self.result is not None:
            self.status = self.result[0]
            return self.result
        self.status = "installed"
        return (self.status, None)

    def remove_legacy_tree(self) -> tuple[str, str | None]:
        self.calls.append("remove")
        self.status = "not_installed"
        return (self.status, None)


def make(qtbot, monkeypatch, status, accept=True, fail=False, result=None):
    svc = LegacyServices(status, fail, result)
    w = MainWindow(svc)
    qtbot.addWidget(w)
    w.show_settings("engine")
    monkeypatch.setattr(w.settings, "_confirm_legacy", lambda: accept)
    return w.settings, svc


def test_unavailable_disables_install(qtbot, monkeypatch):
    s, _ = make(qtbot, monkeypatch, "unavailable")
    assert not s.legacy_install.isEnabled()
    assert s.legacy_state.full_text() == "Needs the engine"


def test_not_installed_enables_install(qtbot, monkeypatch):
    s, _ = make(qtbot, monkeypatch, "not_installed")
    assert s.legacy_install.isEnabled()
    assert s.legacy_install.text() == "Install…"
    assert not s.legacy_remove.isVisibleTo(s)


def test_cancelled_dialog_does_nothing(qtbot, monkeypatch):
    s, svc = make(qtbot, monkeypatch, "not_installed", accept=False)
    s.legacy_install.click()
    assert svc.calls == []
    assert s.legacy_install.isEnabled()


def test_accept_records_consent_then_installs(qtbot, monkeypatch):
    s, svc = make(qtbot, monkeypatch, "not_installed")
    s.legacy_install.click()
    qtbot.waitUntil(lambda: s.legacy_remove.isVisibleTo(s))
    assert svc.calls == ["consent", "install"]
    assert s.legacy_state.full_text() == "✓ Installed"
    assert not s.legacy_install.isVisibleTo(s)


def test_remove_returns_to_not_installed(qtbot, monkeypatch):
    s, svc = make(qtbot, monkeypatch, "installed")
    assert s.legacy_remove.isVisibleTo(s)
    s.legacy_remove.click()
    qtbot.waitUntil(lambda: s.legacy_install.isVisibleTo(s))
    assert svc.calls == ["remove"]
    assert s.legacy_install.isEnabled()


def test_failure_shows_plain_message(qtbot, monkeypatch):
    s, svc = make(qtbot, monkeypatch, "not_installed", fail=True)
    s.legacy_install.click()
    qtbot.waitUntil(lambda: s.legacy_state.full_text() == f"✕ {LEGACY_FAILED}")
    assert svc.calls == ["consent", "install"]
    assert s.legacy_install.isEnabled()
    assert not s.legacy_progress_row.isVisibleTo(s)


@pytest.mark.parametrize("accept", [True, False])
def test_dialog_copy_and_defaults(qtbot, monkeypatch, accept):
    from PySide6.QtWidgets import QMessageBox

    s, _ = make(qtbot, monkeypatch, "not_installed")
    monkeypatch.undo()
    seen = {}

    def fake_exec(box):
        seen["text"] = box.text()
        seen["default"] = box.defaultButton().text()
        seen["escape"] = box.escapeButton().text()
        seen["clicked"] = box.buttons()[0 if accept else 1]
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: seen["clicked"])
    assert s._confirm_legacy() is accept
    assert seen["text"] == LEGACY_WARNING
    assert seen["default"] == seen["escape"] == "Cancel"


def test_cancel_result_shows_plain_status(qtbot, monkeypatch):
    s, svc = make(qtbot, monkeypatch, "not_installed", result=("not_installed", None))
    s.legacy_install.click()
    qtbot.waitUntil(lambda: "install" in svc.calls and not s.legacy_progress_row.isVisibleTo(s))
    assert s.legacy_state.full_text() == "Not installed"
    assert s.legacy_state.property("role") == "secondary"
    assert s.legacy_install.isEnabled()


def test_failure_message_shown_verbatim_with_error_prefix(qtbot, monkeypatch):
    msg = "The download didn't match what we expected. Try again later."
    s, _ = make(qtbot, monkeypatch, "not_installed", result=("not_installed", msg))
    s.legacy_install.click()
    qtbot.waitUntil(lambda: msg in s.legacy_state.full_text())
    assert s.legacy_state.full_text() == f"✕ {msg}"
    assert s.legacy_state.property("role") == "error"
    assert s.legacy_install.isEnabled()


def test_unexpected_exception_shows_legacy_failed(qtbot, monkeypatch):
    s, _ = make(qtbot, monkeypatch, "not_installed", fail=True)
    s.legacy_install.click()
    qtbot.waitUntil(lambda: s.legacy_state.full_text() == f"✕ {LEGACY_FAILED}")
    assert s.legacy_state.property("role") == "error"


def test_engine_job_disables_legacy_buttons(qtbot, monkeypatch):
    s, _ = make(qtbot, monkeypatch, "not_installed")
    assert s.engine_primary.isEnabled()
    s._set_engine_busy(True)
    assert not s.legacy_install.isEnabled()
    assert not s.engine_primary.isEnabled()
    s.refresh_engine()  # a refresh mid-job must not re-enable anything
    assert not s.legacy_install.isEnabled()
    s._set_engine_busy(False)
    assert s.legacy_install.isEnabled()
    assert s.engine_primary.isEnabled()


def test_legacy_job_disables_engine_buttons(qtbot, monkeypatch):
    s, _ = make(qtbot, monkeypatch, "installed")
    s._set_legacy_busy(True)
    assert not s.engine_primary.isEnabled()
    assert not s.legacy_remove.isEnabled()
    s.refresh_engine()
    assert not s.engine_primary.isEnabled()
    s._set_legacy_busy(False)
    assert s.engine_primary.isEnabled()
    assert s.legacy_remove.isEnabled()


def test_accessible_names(qtbot, monkeypatch):
    s, _ = make(qtbot, monkeypatch, "not_installed")
    for w in (s.legacy_install, s.legacy_remove, s.legacy_cancel, s.legacy_state):
        assert w.accessibleName()
