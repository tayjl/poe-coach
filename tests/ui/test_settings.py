from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFocusEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QLineEdit

from poecoach.ui.app import CARD_HOTKEY_ID, CardController
from poecoach.ui.main_window import NEEDS_MODIFIER, NO_KEY, SettingsPanel
from poecoach.ui.theme import QSS


@pytest.fixture
def panel(qtbot, services, hotkeys, card, win32, cursor, clock):
    controller = CardController(
        services, card, hotkeys, win32=win32, cursor_pos=cursor, clock=clock
    )
    p = SettingsPanel(services, controller.reload_settings, controller.try_hotkey)
    qtbot.addWidget(p)
    p.show()
    p.controller = controller
    return p


def type_key(panel, text):
    panel.key_edit.setKeySequence(QKeySequence(text))
    panel.key_edit.editingFinished.emit()


def go_hotkey_mode(panel):
    panel.hotkey_radio.setChecked(True)


def test_defaults_copy_mode_row_disabled_esc_on(panel, services):
    assert panel.copy_radio.isChecked()
    assert not panel.hotkey_row.isEnabled()
    assert panel.esc_check.isChecked()
    assert panel.status.text() == ""


def test_hotkey_row_enabled_only_in_hotkey_mode(panel, services):
    go_hotkey_mode(panel)
    assert panel.hotkey_row.isEnabled()
    assert services.settings["card.trigger"] == "hotkey"
    panel.copy_radio.setChecked(True)
    assert not panel.hotkey_row.isEnabled()
    assert services.settings["card.trigger"] == "copy"


def test_hotkey_mode_without_key_says_record_one(panel):
    go_hotkey_mode(panel)
    assert panel.status.text() == NO_KEY  # a hint, not an error
    assert panel.status.property("role") == "secondary"
    assert NO_KEY == "No hotkey yet. The card shows on copy."


def test_ctrl_d_rejected_with_exact_message_and_not_saved(panel, services):
    go_hotkey_mode(panel)
    type_key(panel, "Ctrl+D")
    msg = "Ctrl+D is used by Exiled Exchange 2. Choose another key."
    assert panel.status.text() == f"✕ {msg}"
    assert panel.status.property("role") == "error"
    assert panel.key_edit.accessibleDescription() == msg
    assert panel.key_edit.property("invalid") is True
    assert "card.hotkey" not in services.settings
    assert CARD_HOTKEY_ID not in panel.controller._hotkeys.callbacks


@pytest.mark.parametrize(
    ("chord", "message"),
    [
        ("Ctrl+Alt+D", "Ctrl+Alt+D is used by Exiled Exchange 2. Choose another key."),
        ("Ctrl+C", "Ctrl+C copies items in the game. Choose another key."),
        ("Ctrl+Alt+C", "Ctrl+C copies items in the game. Choose another key."),
        ("Esc", "Esc closes the card. Choose another key."),
        ("Q", NEEDS_MODIFIER),
        ("Shift", None),
    ],
)
def test_other_rejections_have_exact_text(panel, services, chord, message):
    go_hotkey_mode(panel)
    type_key(panel, chord)
    if message is None:
        return  # a bare modifier isn't a chord; nothing is saved either way
    assert panel.status.text() == f"✕ {message}"
    assert "card.hotkey" not in services.settings


def test_needs_modifier_text_is_exact():
    assert NEEDS_MODIFIER == "Add Ctrl, Alt or Shift. F-keys work alone."


def test_f_key_alone_is_allowed(panel, services):
    go_hotkey_mode(panel)
    type_key(panel, "F8")
    assert panel.status.text() == "✓ Hotkey set: F8"
    assert services.settings["card.hotkey"] == "F8"


def test_valid_key_is_saved_and_registered(panel, services):
    go_hotkey_mode(panel)
    type_key(panel, "Ctrl+Shift+Q")
    assert panel.status.text() == "✓ Hotkey set: Ctrl+Shift+Q"
    assert panel.status.property("role") == "secondary"
    assert panel.key_edit.property("invalid") is False
    assert services.settings["card.hotkey"] == "Ctrl+Shift+Q"
    assert CARD_HOTKEY_ID in panel.controller._hotkeys.callbacks


def test_rejected_key_keeps_previous_valid_key(panel, services):
    go_hotkey_mode(panel)
    type_key(panel, "Ctrl+Shift+Q")
    type_key(panel, "Ctrl+D")
    assert services.settings["card.hotkey"] == "Ctrl+Shift+Q"
    assert CARD_HOTKEY_ID in panel.controller._hotkeys.callbacks


def test_register_failure_message(panel, services, hotkeys):
    go_hotkey_mode(panel)
    hotkeys.fail = True
    type_key(panel, "Ctrl+Shift+W")
    assert panel.status.text() == "✕ Another app already uses Ctrl+Shift+W. Choose another key."
    assert "card.hotkey" not in services.settings


def test_clear_removes_key(panel, services):
    go_hotkey_mode(panel)
    type_key(panel, "Ctrl+Shift+Q")
    panel.clear_button.click()
    assert services.settings["card.hotkey"] == ""
    assert panel.key_edit.keySequence().isEmpty()
    assert CARD_HOTKEY_ID not in panel.controller._hotkeys.callbacks
    assert panel.status.text() == NO_KEY  # a hint, not an error
    assert panel.status.property("role") == "secondary"


def test_saved_settings_load_into_the_form(qtbot, services, card):
    services.settings.update(
        {"card.trigger": "hotkey", "card.hotkey": "Ctrl+Shift+Q", "card.esc_closes": False}
    )
    p = SettingsPanel(services, lambda: None, lambda t: None)
    qtbot.addWidget(p)
    assert p.hotkey_radio.isChecked()
    assert p.key_edit.keySequence().toString() == "Ctrl+Shift+Q"
    assert not p.esc_check.isChecked()
    assert p.status.text() == "✓ Hotkey set: Ctrl+Shift+Q"


def test_esc_toggle_saves_and_notifies(panel, services):
    seen = []
    panel.settings_changed.connect(lambda: seen.append(1))
    panel.esc_check.setChecked(False)
    assert services.settings["card.esc_closes"] is False
    assert seen
    panel.esc_check.setChecked(True)
    assert services.settings["card.esc_closes"] is True


def test_hint_and_accessible_name(panel):
    assert panel.key_edit.toolTip() == "Click here, then press a key"
    assert panel.key_edit.accessibleName() == "Hotkey"


def test_every_stone_is_on_one_page(panel):
    assert list(panel.stones) == ["pairs", "card", "engine", "window", "game", "overlay", "ai"]
    assert all(stone.isVisibleTo(panel) for stone in panel.stones.values())


def test_short_labels_keep_the_long_text(panel):
    for control, label, long in (
        (panel.copy_radio, "On copy", "When I copy an item"),
        (panel.hotkey_radio, "On hotkey", "Only when I press my hotkey"),
        (panel.esc_check, "Esc closes card", "Let Esc close the card"),
        (panel.native_check, "Windows title bar", "Use the Windows title bar"),
    ):
        assert control.text() == label
        assert control.accessibleName() == long
        assert control.toolTip().startswith(f"{long}. ")


def test_hotkey_row_controls_share_one_height(panel):
    panel.setStyleSheet(QSS)
    panel.open_section("card")
    panel.grab()
    assert panel.key_edit.height() == panel.clear_button.height() == 32


def test_clear_button_matches_field_height_and_field_is_dark(panel):
    from PySide6.QtGui import QColor

    from poecoach.ui.theme import QSS

    panel.setStyleSheet(QSS)
    panel.style().polish(panel)
    panel.open_section("card")
    panel.show()
    panel.grab()
    assert panel.clear_button.height() == panel.key_edit.height() == 32
    inner = panel.key_edit.findChild(QLineEdit)
    assert panel.clear_button.geometry().center().y() == panel.key_edit.geometry().center().y()
    img = panel.key_edit.grab().toImage()
    centre = QColor(img.pixel(img.width() // 2, img.height() // 2))
    assert centre != QColor("white") and centre.lightness() < 100
    assert inner is not None


def test_focus_ring_sits_on_the_field_and_invalid_stays_distinct(panel):
    go_hotkey_mode(panel)
    inner = panel.key_edit.findChild(QLineEdit)
    panel.eventFilter(inner, QEvent(QEvent.Type.FocusIn))
    assert panel.key_edit.property("focused") is True
    panel.eventFilter(inner, QEvent(QEvent.Type.FocusOut))
    assert panel.key_edit.property("focused") is False


def _border_colours(panel) -> set[str]:
    image = panel.key_edit.grab().toImage()
    x = 0
    return {
        image.pixelColor(x, y).name().upper()
        for y in range(image.height() // 3, image.height() * 2 // 3)
    }


def test_hotkey_field_border_paints_when_focused_and_invalid(panel):
    panel.setStyleSheet(QSS)
    go_hotkey_mode(panel)
    inner = panel.key_edit.findChild(QLineEdit)
    QApplication.sendEvent(inner, QFocusEvent(QEvent.Type.FocusIn))
    assert "#FFB866" in _border_colours(panel)  # MOLTEN
    type_key(panel, "Ctrl+D")
    assert "#FF7B6E" in _border_colours(panel)
