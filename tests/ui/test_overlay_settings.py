"""Settings: the Overlay group. Fake services, no real hotkeys."""

from __future__ import annotations

import pytest
from conftest import FakeServices
from PySide6.QtCore import QEvent
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from poecoach.ui.overlay_settings import OverlaySettings


class Services(FakeServices):
    mode: str | None = None

    def game_display_mode(self) -> str | None:
        return self.mode


@pytest.fixture
def make(qtbot):
    def build(tried=None, taken=(), **settings):
        services = Services()
        services.settings.update({k.replace("__", "."): v for k, v in settings.items()})
        tried = tried if tried is not None else []

        def try_hotkey(kind, text):
            tried.append((kind, text))
            return f"{text} is used by another app. Pick another." if text in taken else None

        group = OverlaySettings(services, try_hotkey)
        qtbot.addWidget(group)
        group.heard = []
        group.changed.connect(group.heard.append)
        return group, services

    return build


def press(edit, keys: str) -> None:
    edit.setKeySequence(QKeySequence(keys))
    edit.editingFinished.emit()


def test_shows_what_is_saved(make):
    group, _ = make()
    assert group.key_edit.keySequence().toString() == "Ctrl+G"
    assert group.view_edit.keySequence().isEmpty() and not group.clear_button.isEnabled()
    assert not group.strip_check.isChecked()
    assert (
        group.opacity.buttons["solid"].isChecked() and group.text_size.buttons["auto"].isChecked()
    )
    group, _ = make(
        overlay__hotkey="F6",
        overlay__view_hotkey="F7",
        overlay__strip=True,
        overlay__opacity="see_through",
        overlay__text="large",
    )
    assert group.key_edit.keySequence().toString() == "F6"
    assert group.view_edit.keySequence().toString() == "F7"
    assert group.strip_check.isChecked() and group.opacity.buttons["see_through"].isChecked()
    assert group.text_size.buttons["large"].isChecked() and group.heard == []


def test_each_choice_is_saved_and_announced(make):
    group, services = make(overlay__geometry={"one": [1, 2]})
    group.strip_check.click()
    group.opacity.buttons["see_through"].click()
    group.text_size.buttons["normal"].click()
    group.reset_button.click()
    assert services.settings == {
        "overlay.strip": True,
        "overlay.opacity": "see_through",
        "overlay.text": "normal",
        "overlay.geometry": None,
    }
    assert group.heard == ["overlay.strip", "overlay.opacity", "overlay.text", "overlay.geometry"]


def test_hotkeys_are_tried_then_saved(make):
    tried = []
    group, services = make(tried)
    press(group.key_edit, "F6")
    press(group.view_edit, "Ctrl+H")
    assert tried == [("overlay", "F6"), ("view", "Ctrl+H")]
    assert services.settings == {"overlay.hotkey": "F6", "overlay.view_hotkey": "Ctrl+H"}
    group.clear_button.click()
    assert tried[-1] == ("view", "") and services.settings["overlay.view_hotkey"] is None
    assert group.view_edit.keySequence().isEmpty() and not group.clear_button.isEnabled()


def test_a_taken_hotkey_is_reported_and_the_old_one_kept(make):
    group, services = make(taken=("Ctrl+K",))
    press(group.key_edit, "Ctrl+K")
    assert group.status.full_text() == "✕ Ctrl+K is used by another app. Pick another."
    assert group.key_edit.keySequence().toString() == "Ctrl+G"
    assert services.settings == {} and group.heard == []
    press(group.key_edit, "Ctrl+J")
    assert group.status.full_text() == ""


@pytest.mark.parametrize(
    ("field", "keys", "whose"),
    [
        ("key_edit", "F7", "next view hotkey"),
        ("key_edit", "F8", "card hotkey"),
        ("view_edit", "Ctrl+G", "overlay hotkey"),
        ("view_edit", "F8", "card hotkey"),
    ],
)
def test_the_three_hotkeys_differ(make, field, keys, whose):
    tried = []
    group, _ = make(tried, overlay__view_hotkey="F7", card__hotkey="F8")
    press(getattr(group, field), keys)
    assert group.status.full_text() == f"✕ {keys} is your {whose}. Pick another."
    assert tried == [] and group.heard == []


def test_the_cards_key_rules_hold_here_too(make):
    group, _ = make()
    press(group.key_edit, "Ctrl+C")
    assert "copies items" in group.status.full_text()
    press(group.key_edit, "G")
    assert "Add Ctrl, Alt or Shift" in group.status.full_text()


def test_fullscreen_warning_goes_when_the_mode_changes(make, monkeypatch):
    group, services = make()
    services.mode = "fullscreen"
    group.show()
    assert group.warning.isVisible() and "Windowed Fullscreen" in group.warning.text()
    services.mode = "windowed_fullscreen"
    monkeypatch.setattr(group, "isActiveWindow", lambda: True)
    QApplication.sendEvent(group, QEvent(QEvent.Type.ActivationChange))
    assert not group.warning.isVisible()
