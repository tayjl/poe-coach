from __future__ import annotations

import pytest
from conftest import CardResult, ok
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QApplication

from poecoach.ui import theme
from poecoach.ui.card import (
    ESC_HOTKEY_ID,
    FALLBACK_REASONS,
    NO_GUIDE_INFO,
    CardView,
    _zones,
    clamp_to_screen,
    place_card,
    view_from_result,
)

KINDS = {
    "upgrade": ("▲ UPGRADE", theme.GOOD),
    "sidegrade": ("◆ SIDEGRADE", theme.WARN),
    "fix_resists": ("◆ FIX RESISTS", theme.WARN),
    "skip": ("▼ SKIP", theme.BAD),
}


def show(card, result, **kw):
    card.present(view_from_result(result), **kw)


def full_reason(card):
    """The reason text. The headless test platform has no fonts, so long ones get elided."""
    return card.reason_label.toolTip() or card.reason_label.text()


def full_stage(card):
    """The footer stage text; elided (full text in the tooltip) when the font is wide."""
    return card.stage_label.toolTip() or card.stage_label.text()


@pytest.mark.parametrize("kind", KINDS)
def test_each_verdict_kind_renders_bar_word_colour_slot_and_method(card, kind):
    show(card, ok(kind, slot="Ring", reason="Because."))
    word, colour = KINDS[kind]
    assert card.verdict_label.text() == word
    assert card.bar.property("tone") == kind
    assert theme.BAR_COLOURS[kind] == colour
    assert colour in card.styleSheet()
    assert card.slot_label.text() == "Ring" and card.slot_label.isVisibleTo(card)
    assert card.method_label.text() == "Rough"
    assert full_stage(card) == "· ACT 3"
    assert card.pin_button.isVisibleTo(card)


def test_slot_hidden_when_none(card):
    show(card, ok("skip", slot=None))
    assert not card.slot_label.isVisibleTo(card)


@pytest.mark.parametrize(("given", "shown"), [(0, 0), (1, 1), (3, 3), (5, 3)])
def test_warning_chips_capped_at_three(card, given, shown):
    show(card, ok(warnings=tuple(f"warning {i}" for i in range(given))))
    chips = card.chips()
    assert len(chips) == shown
    assert all(c.text().startswith("⚠ ") for c in chips)


def test_long_reason_is_elided_with_full_text_in_tooltip(card):
    long = "Matches guide priority one two three four five six seven eight nine ten " * 4
    show(card, ok(reason=long))
    assert card.reason_label.text().endswith("…")
    assert len(card.reason_label.text()) < len(long)
    assert card.reason_label.toolTip() == long
    assert card.height() <= 240


def test_short_reason_has_no_tooltip(card):
    show(card, ok(reason="Short."))
    assert card.reason_label.text() == "Short."
    assert card.reason_label.toolTip() == ""


def test_headline_and_worth_hidden_without_numbers(card):
    show(card, ok())
    assert not card.headline.isVisibleTo(card)
    assert not card.worth.isVisibleTo(card)


def test_headline_shows_when_numbers_exist(card):
    show(card, ok(dps_pct=12.0, ehp_pct=4.0))
    assert card.headline.isVisibleTo(card)
    assert card.headline.text() == "+12% DPS · EHP +4%"


@pytest.mark.parametrize("kind", ["upgrade", "sidegrade", "fix_resists", "skip"])
def test_empty_reason_uses_fallback(card, kind):
    show(card, ok(kind, reason=""))
    assert full_reason(card) == FALLBACK_REASONS[kind]


def test_unknown_with_empty_reason_is_cant_read(card):
    show(card, ok("unknown", reason=""))
    assert card.verdict_label.text() == "? CAN'T READ ITEM"
    assert card.bar.property("tone") == "neutral"
    assert "couldn't read this item" in full_reason(card)
    assert not card.method_label.isVisibleTo(card)
    assert not card.stage_label.isVisibleTo(card)
    assert card.pin_button.isVisibleTo(card)


def test_unreadable_status_without_verdict_is_cant_read(card):
    show(card, CardResult("unreadable"))
    assert card.verdict_label.text() == "? CAN'T READ ITEM"


def test_not_gear(card):
    show(card, CardResult("not_gear"))
    assert card.verdict_label.text() == "? NO VERDICT"
    assert full_reason(card) == "Only gear gets a verdict for now."
    assert not card.pin_button.isVisibleTo(card)
    assert card.close_button.isVisibleTo(card)


def test_not_item_shows_no_card():
    assert view_from_result(CardResult("not_item")) is None


def test_no_guide_shows_info_and_no_guide_stage(card):
    show(card, ok("fix_resists", slot="Helmet", stage_label=None))
    assert card.info_label.isVisibleTo(card)
    assert card.info_label.text() == NO_GUIDE_INFO
    assert full_stage(card) == "· No guide"
    assert card.method_label.text() == "Rough"
    assert card.verdict_label.text() == "◆ FIX RESISTS"


def test_no_guide_status_with_stage_label_still_no_guide(card):
    r = ok("upgrade")
    show(card, CardResult("no_guide", r.verdict))
    assert full_stage(card) == "· No guide"


@pytest.mark.parametrize(
    ("state", "word", "text", "pin"),
    [
        ("loading", "⋯ CHECKING", "Checking this item…", False),
        ("too_slow", "? CAN'T READ ITEM", "Checking took too long. Copy the item again.", False),
        ("no_item", "? NO ITEM", "Copy an item in the game first (Ctrl+C).", False),
    ],
)
def test_plain_states(card, state, word, text, pin):
    card.present(CardView(state))
    assert card.verdict_label.text() == word
    assert full_reason(card) == text
    assert card.pin_button.isVisibleTo(card) is pin
    assert not card.method_label.isVisibleTo(card)


def test_accessible_names(card):
    show(
        card,
        ok(
            "upgrade",
            slot="Ring",
            reason="Matches guide priorities 1, 2 and 4",
            warnings=("Lightning res 12% under cap",),
        ),
    )
    assert card.accessibleName() == "Item verdict"
    assert card.accessibleDescription() == (
        "Upgrade. Ring. Matches guide priorities 1, 2 and 4. "
        "Warning: Lightning res 12% under cap. Rough check, ACT 3."
    )
    assert card.pin_button.accessibleName() == "Keep card open"
    assert card.close_button.accessibleName() == "Close card"


def test_passive_show_does_not_take_focus(card):
    show(card, ok(), anchor=QPoint(100, 100))
    assert card.isVisible()
    assert card.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert card.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert card.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert QApplication.activeWindow() is not card


def test_active_mode_clears_does_not_accept_focus(card):
    show(card, ok(), active=True)
    assert not card.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert card.active_mode


def test_tab_cycles_pin_then_close_with_visible_focus_style(card, qtbot):
    show(card, ok(), active=True)
    card.pin_button.setFocus()
    assert card.focusWidget() is card.pin_button
    assert card.focusNextChild()
    assert card.focusWidget() is card.close_button
    # the shared QSS draws a 2 px focus ring on buttons
    assert f"border: 2px solid {theme.FOCUS}" in card.styleSheet()
    assert "QToolButton:focus" in card.styleSheet()


def test_esc_key_closes_in_active_mode(card, qtbot):
    show(card, ok(), active=True)
    qtbot.keyClick(card, Qt.Key.Key_Escape)
    assert not card.isVisible()


def test_close_button_closes(card, qtbot):
    show(card, ok())
    qtbot.mouseClick(card.close_button, Qt.MouseButton.LeftButton)
    assert not card.isVisible()


# -- Esc hotkey ---------------------------------------------------------------------------------


def test_esc_registered_only_while_unpinned_card_visible(card, hotkeys):
    assert ESC_HOTKEY_ID not in hotkeys.callbacks
    show(card, ok())
    assert hotkeys.chords[ESC_HOTKEY_ID] == (0, 0x1B)
    card.pin_button.setChecked(True)
    assert ESC_HOTKEY_ID not in hotkeys.callbacks
    card.pin_button.setChecked(False)
    assert ESC_HOTKEY_ID in hotkeys.callbacks
    card.close_card()
    assert ESC_HOTKEY_ID not in hotkeys.callbacks


def test_esc_hotkey_press_closes_card(card, hotkeys):
    show(card, ok())
    hotkeys.press(ESC_HOTKEY_ID)
    assert not card.isVisible()
    assert ESC_HOTKEY_ID not in hotkeys.callbacks


def test_esc_not_registered_when_setting_off(card, hotkeys, services):
    services.settings["card.esc_closes"] = False
    show(card, ok())
    assert card.isVisible()
    assert hotkeys.callbacks == {}


def test_esc_released_when_setting_flipped_off_while_showing(card, hotkeys, services):
    show(card, ok())
    assert ESC_HOTKEY_ID in hotkeys.callbacks
    services.settings["card.esc_closes"] = False
    card.sync_esc()
    assert hotkeys.callbacks == {}


def test_esc_not_registered_in_active_mode(card, hotkeys):
    show(card, ok(), active=True)
    assert hotkeys.callbacks == {}


def test_failed_esc_registration_leaves_other_dismissals(card, hotkeys, clock):
    hotkeys.fail = True
    show(card, ok())
    clock.now += 10_001
    card._tick()
    assert not card.isVisible()


# -- dismissal ----------------------------------------------------------------------------------


def test_mouse_away_300ms_hides(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    show(card, ok())
    clock.now += 100
    card._tick()
    assert card.isVisible()
    cursor.pos = QPoint(1500, 900)  # far outside the keep zone
    card._tick()  # starts the 300 ms
    clock.now += 299
    card._tick()
    assert card.isVisible()
    clock.now += 2
    card._tick()
    assert not card.isVisible()


def test_returning_to_keep_zone_cancels_mouse_away(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    show(card, ok())
    cursor.pos = QPoint(1500, 900)
    card._tick()
    clock.now += 250
    cursor.pos = QPoint(500, 400)
    card._tick()
    clock.now += 250
    cursor.pos = QPoint(500, 400)
    card._tick()
    assert card.isVisible()


def test_pinned_stays_when_cursor_leaves_and_after_timeout(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    show(card, ok())
    card.pin_button.setChecked(True)
    assert card.pin_button.text() == "Pinned"
    cursor.pos = QPoint(1500, 900)
    clock.now += 60_000
    card._tick()
    clock.now += 60_000
    card._tick()
    assert card.isVisible()


def test_timeout_10s_hides(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    show(card, ok())
    clock.now += 9_990
    card._tick()
    assert card.isVisible()
    clock.now += 20
    card._tick()
    assert not card.isVisible()


def test_hovering_resets_timeout(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    show(card, ok())
    clock.now += 9_000
    cursor.pos = card.frameGeometry().center()
    card._tick()
    clock.now += 9_000
    cursor.pos = QPoint(500, 400)  # moved off the card, still inside the keep zone
    card._tick()
    assert card.isVisible()
    clock.now += 1_100
    card._tick()
    assert not card.isVisible()


@pytest.mark.parametrize("result", [CardResult("not_gear")])
def test_short_timeout_for_not_gear(card, cursor, clock, result):
    cursor.pos = QPoint(500, 400)
    show(card, result)
    clock.now += 4_100
    card._tick()
    assert not card.isVisible()


def test_no_item_uses_short_timeout(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    card.present(CardView("no_item"))
    clock.now += 4_100
    card._tick()
    assert not card.isVisible()


def test_active_card_ignores_mouse_and_timeout(card, cursor, clock):
    cursor.pos = QPoint(500, 400)
    show(card, ok(), active=True)
    cursor.pos = QPoint(1500, 900)
    clock.now += 60_000
    card._tick()
    assert card.isVisible()


# -- replace / position -------------------------------------------------------------------------


def test_new_copy_replaces_content_and_moves(card, cursor):
    cursor.pos = QPoint(300, 200)
    card.present(view_from_result(ok("upgrade", slot="Ring")), anchor=cursor())
    first = card.pos()
    card.present(view_from_result(ok("skip", slot="Amulet")), anchor=QPoint(800, 500))
    assert card.verdict_label.text() == "▼ SKIP"
    assert card.slot_label.text() == "Amulet"
    assert card.pos() != first


def test_pinned_card_keeps_position_on_new_copy(card):
    card.present(view_from_result(ok("upgrade")), anchor=QPoint(300, 200))
    card.pin_button.setChecked(True)
    pos = card.pos()
    card.present(view_from_result(ok("skip", slot="Amulet")), anchor=QPoint(800, 500))
    assert card.pos() == pos
    assert card.verdict_label.text() == "▼ SKIP"
    assert card.isVisible()


# -- placement ----------------------------------------------------------------------------------

SCREEN = QRect(0, 0, 1920, 1080)
CURSORS = [QPoint(x, y) for x in (0, 16, 960, 1903, 1919) for y in (0, 16, 540, 1063, 1079)] + [
    QPoint(100, 1000),
    QPoint(1800, 1000),
    QPoint(960, 300),
    QPoint(960, 800),
    QPoint(700, 540),
]


@pytest.mark.parametrize("size", [QSize(300, 90), QSize(300, 150), QSize(300, 240)])
@pytest.mark.parametrize("cursor_pos", CURSORS, ids=lambda p: f"{p.x()}x{p.y()}")
def test_placement_stays_on_screen_and_off_zones(cursor_pos, size):
    pos = place_card(cursor_pos, size, SCREEN)
    rect = QRect(pos, size)
    assert SCREEN.contains(rect)
    assert not any(rect.intersects(z) for z in _zones(SCREEN))


def test_placement_prefers_right_below():
    pos = place_card(QPoint(100, 100), QSize(300, 150), SCREEN)
    assert pos == QPoint(116, 116)


def test_placement_flips_left_near_right_edge():
    pos = place_card(QPoint(1800, 100), QSize(300, 150), SCREEN)
    assert pos == QPoint(1800 - 16 - 300, 116)


def test_clamp_to_screen():
    assert clamp_to_screen(QPoint(5000, 5000), QSize(300, 100), SCREEN) == QPoint(1620, 980)
    assert clamp_to_screen(QPoint(-50, -50), QSize(300, 100), SCREEN) == QPoint(0, 0)


def test_footer_buttons_fit_inside_footer(qtbot, card):
    show(card, ok("upgrade", slot="Ring"))
    qtbot.waitUntil(card.isVisible)
    for button in (card.pin_button, card.close_button):
        rect = button.geometry()
        assert rect.top() >= 0 and rect.bottom() < card.footer.height()


def test_long_slot_name_is_elided_with_full_tooltip(card):
    name = "Two-Hand Mace of the Long Name"
    show(card, ok("upgrade", slot=name))
    assert card.slot_label.text().endswith("…") and card.slot_label.text() != name
    assert card.slot_label.toolTip() == name
    assert card.slot_label.fontMetrics().horizontalAdvance(card.slot_label.text()) <= (
        card.width() * 0.4
    )


def _all_states():
    long_slot = "Two-Handed Mace of the Extraordinarily Long Slot Name"
    for kind in KINDS:
        yield ok(kind, slot="Ring")
        yield ok(kind, slot=long_slot, stage_label="ACT 3 · A VERY LONG STAGE LABEL INDEED")
        yield ok(kind, slot=long_slot, stage_label=None)  # no guide
        yield ok(kind, warnings=("w " * 60,))
    for status in ("parse_error", "not_gear", "loading", "too_slow", "no_item"):
        yield CardResult(status)


@pytest.mark.parametrize("result", list(_all_states()))
def test_labels_never_clip_or_elide_with_tooltip(card, result):
    view = (
        view_from_result(result)
        if result.status in ("verdict", "no_guide")
        else CardView(result.status)
    )
    card.present(view)
    card.grab()  # forces the layout pass
    assert card.width() == 300
    v = card.verdict_label
    assert v.width() >= v.sizeHint().width()
    if card.stage_label.isVisibleTo(card):
        s = card.stage_label
        assert s.width() >= s.fontMetrics().horizontalAdvance(s.text())
        assert s.text().endswith("…") <= bool(s.toolTip())  # elided text always has a tooltip
    for chip in card.chips():
        assert chip.sizeHint().width() <= chip.width()
        assert chip.toolTip()
