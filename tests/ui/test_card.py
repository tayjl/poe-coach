from __future__ import annotations

import pytest
from conftest import CardResult, ok
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget

from poecoach.core.models import Method
from poecoach.ui import theme
from poecoach.ui.card import (
    EDGE,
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
    "upgrade": ("▲ Upgrade", theme.GOOD),
    "sidegrade": ("◆ Sidegrade", theme.WARN),
    "fix_resists": ("◆ Fix resists", theme.WARN),
    "skip": ("▼ Skip", theme.BAD),
}


def show(card, result, **kw):
    card.present(view_from_result(result), **kw)


def full_reason(card):
    """The reason text. The headless test platform has no fonts, so long ones get elided."""
    return card.reason_label.toolTip() or card.reason_label.text()


def full_stage(card):
    """The footer stage text as drawn: elided text counts as wrong, so a tooltip can't hide it."""
    assert not card.stage_label.text().endswith("…"), card.stage_label.text()
    assert card.stage_label.width() >= card.stage_label.fontMetrics().horizontalAdvance(
        card.stage_label.text()
    )
    return card.stage_label.text()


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
    assert full_stage(card) == "Act 3"
    assert card.pin_button.isVisibleTo(card)


def test_slot_hidden_when_none(card):
    show(card, ok("skip", slot=None))
    assert not card.slot_label.isVisibleTo(card)


@pytest.mark.parametrize("given", [0, 1, 3, 5])
def test_warnings_are_never_dropped(card, given):
    show(card, ok(warnings=tuple(f"warning {i}" for i in range(given))))
    chips = card.chips()
    assert len(chips) == given
    assert all(c.text().startswith("⚠ ") for c in chips)


def test_warnings_are_not_pushed_out_by_the_badges(card):
    show(card, ok(chips=("Corrupted", "Needs level 70"), warnings=("Cold res 0",)))
    assert [c.text() for c in card.chips()] == ["Corrupted", "Needs level 70", "⚠ Cold res 0"]


def test_chips_use_the_mapped_font(card):
    show(card, ok(warnings=("warning one",)))
    want = theme.font(theme.Role.STATUS)
    for chip in card.chips():
        assert chip.font().pixelSize() == want.pixelSize()
        assert chip.font().pointSizeF() == want.pointSizeF()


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


def test_worth_hidden_and_reason_shown_without_numbers(card):
    show(card, ok())
    assert not card.worth.isVisibleTo(card)
    assert card.reason_label.isVisibleTo(card)


def test_delta_chips_replace_the_reason(card):
    show(card, ok(dps_pct=12.0, ehp_pct=-4.0, life=0))
    texts = [
        lab.text() for lab in card.findChildren(QLabel) if lab.parent().objectName() == "delta"
    ]
    assert texts == ["▲", "+12%", "DPS", "▼", "−4%", "EHP"]  # life 0 is left out
    assert not card.reason_label.isVisibleTo(card)


def delta_chips_of(card):
    """The delta chips on the card, row by row (a replaced chip lingers as a child)."""
    rows = card._delta_rows
    return [r.itemAt(i).widget() for r in rows for i in range(r.count()) if r.itemAt(i).widget()]


def delta_texts(card):
    return [
        "".join(lab.text() for lab in chip.findChildren(QLabel)) for chip in delta_chips_of(card)
    ]


def test_gap_chip_uses_the_real_cap_before_the_swap(card):
    # a raised max resist: the gap before is 12 although after-minus-delta says 7 against 75
    show(
        card,
        ok(
            res_after={"fire": 80.0},
            res_deltas={"fire": 12.0},
            res_gaps={},
            res_gaps_before={"fire": 12},
        ),
    )
    assert delta_texts(card) == ["◆12→0fire gap"]


def test_gap_chip_without_the_before_gap_shows_only_the_after_state(card):
    show(card, ok(res_after={"fire": 80.0}, res_deltas={"fire": 12.0}, res_gaps={"fire": 3.0}))
    assert delta_texts(card) == ["◆3fire gap"]


def test_gap_chip_is_left_out_when_nothing_moved(card):
    show(card, ok(res_deltas={"fire": 0.0}, res_gaps={}, res_gaps_before={"fire": 0}))
    assert delta_texts(card) == []


WORST = dict(
    dps_pct=14.0,
    ehp_pct=16.0,
    life=122,
    es=134,
    res_after={"fire": 75.0, "cold": 70.0},
    res_deltas={"fire": 42.0, "cold": 30.0},
    res_gaps={"cold": 5.0},
    res_gaps_before={"fire": 12, "cold": 35},
    chips=("Corrupted", "Needs level 70"),
    warnings=("Lightning res 12% under cap",),
)


@pytest.mark.parametrize("pinned", [False, True])
def test_worst_case_chips_stay_inside_the_card_content(card, pinned):
    show(card, ok(slot="Ring 2", lines=("vs your Ring 2: A (Rare)",), **WORST))
    card.pin_button.setChecked(pinned)
    card.grab()  # forces the layout pass
    content = QRect(EDGE + 12, 0, card.width() - 2 * (EDGE + 12), card.height())
    chips = delta_chips_of(card) + card.chips()
    assert len(chips) >= 4  # numbers, the gap and the badges are not all dropped
    for chip in chips:
        rect = QRect(chip.mapTo(card, QPoint(0, 0)), chip.size())
        assert content.left() <= rect.left() and rect.right() <= content.right(), chip
    assert card.height() <= card.maximumHeight()


def test_stage_reads_in_full_beside_pin_and_close(card):
    show(card, ok(slot="Ring 2"))
    assert full_stage(card) == "Act 3"
    card.pin_button.setChecked(True)  # "Pinned" is the wider button
    assert full_stage(card) == "Act 3"


@pytest.mark.parametrize("kind", ["upgrade", "sidegrade", "fix_resists", "skip"])
def test_empty_reason_uses_fallback(card, kind):
    show(card, ok(kind, reason=""))
    assert full_reason(card) == FALLBACK_REASONS[kind]


def test_unknown_with_empty_reason_is_cant_read(card):
    show(card, ok("unknown", reason=""))
    assert card.verdict_label.text() == "? Can't read item"
    assert card.bar.property("tone") == "neutral"
    assert "couldn't read this item" in full_reason(card)
    assert not card.method_label.isVisibleTo(card)
    assert not card.stage_label.isVisibleTo(card)
    assert card.pin_button.isVisibleTo(card)


def test_unreadable_status_without_verdict_is_cant_read(card):
    show(card, CardResult("unreadable"))
    assert card.verdict_label.text() == "? Can't read item"


def test_not_gear(card):
    show(card, CardResult("not_gear"))
    assert card.verdict_label.text() == "? No verdict"
    assert full_reason(card) == "Only gear gets a verdict for now."
    assert not card.pin_button.isVisibleTo(card)
    assert card.close_button.isVisibleTo(card)


def test_not_item_shows_no_card():
    assert view_from_result(CardResult("not_item")) is None


def test_no_guide_shows_info_and_no_guide_stage(card):
    show(card, ok("fix_resists", slot="Helmet", stage_label=None))
    assert card.stage_label.text() == "No guide"
    assert card.stage_label.toolTip() == NO_GUIDE_INFO
    assert card.method_label.text() == "Rough"
    assert card.verdict_label.text() == "◆ Fix resists"


def test_no_guide_status_with_stage_label_still_no_guide(card):
    r = ok("upgrade")
    show(card, CardResult("no_guide", r.verdict))
    assert card.stage_label.text() == "No guide"


@pytest.mark.parametrize(
    ("lines", "text"),
    [((), "No guide"), (("No stage for your level",), "No stage for your level")],
)
def test_a_card_without_a_verdict_says_why(card, lines, text):
    show(card, CardResult("no_guide", lines=lines))
    assert card.verdict_label.text() == "? No verdict"
    assert full_reason(card) == text
    assert card.reason_label.text() == text  # one line, not cut


@pytest.mark.parametrize(
    ("state", "word", "text", "pin"),
    [
        ("loading", "⋯ Checking", "", False),
        ("too_slow", "? Can't read item", "Checking took too long. Copy the item again.", False),
        ("no_item", "? No item", "Copy an item in the game first (Ctrl+C).", False),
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


def test_opened_away_from_the_mouse_it_waits_for_the_time_out(card, cursor, clock):
    cursor.pos = QPoint(1500, 900)
    card.present(view_from_result(ok()), anchor=QPoint(500, 400))
    card._tick()
    clock.now += 1_000
    card._tick()
    assert card.isVisible()
    cursor.pos = QPoint(500, 400)  # once the mouse has been there, leaving closes it
    card._tick()
    cursor.pos = QPoint(1500, 900)
    card._tick()
    clock.now += 301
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
    assert card.verdict_label.text() == "▼ Skip"
    assert card.slot_label.text() == "Amulet"
    assert card.pos() != first


def test_pinned_card_keeps_position_on_new_copy(card):
    card.present(view_from_result(ok("upgrade")), anchor=QPoint(300, 200))
    card.pin_button.setChecked(True)
    pos = card.pos()
    card.present(view_from_result(ok("skip", slot="Amulet")), anchor=QPoint(800, 500))
    assert card.pos() == pos
    assert card.verdict_label.text() == "▼ Skip"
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


# -- one card, many contents in quick succession -----------------------------------------------

CONTENTS = {
    "loading": CardView("loading"),
    "verdict": view_from_result(ok(slot="Ring", reason="Because.")),
    "numbers": view_from_result(
        ok(slot="Ring", dps_pct=4.0, ehp_pct=-3.0, life=20, chips=("Corrupted",), warnings=("w",))
    ),
    "wear one": view_from_result(
        CardResult("worn", worn_slot="Ring 1", candidate_slots=("Ring 1",))
    ),
    "wear two": view_from_result(
        CardResult("worn", worn_slot="Ring 2", candidate_slots=("Ring 1", "Ring 2"))
    ),
    "not checked": CardView("outdated"),
    "details": view_from_result(ok(slot="Ring", lines=("Adds 40 life", "Loses 12 spirit"))),
    "long warnings": view_from_result(
        ok(slot="Ring", lines=("Adds 40 life",), warnings=("w " * 60, "x " * 60))
    ),
}


def assert_laid_out(card):
    """Real geometry once Qt has delivered what is posted (deferred deletes stay pending)."""
    height = card.height()  # as set by present(): the card was placed on screen by this
    QApplication.processEvents()
    layout = card.layout()
    need = layout.totalHeightForWidth(card.width())
    need = need if need > 0 else layout.sizeHint().height()
    assert (height, card.height()) == (need, need)
    for child in card.findChildren(QWidget):
        if child.isVisibleTo(card):
            rect = QRect(child.mapTo(card, QPoint(0, 0)), child.size())
            assert card.rect().contains(rect), (child, rect, card.size())
            if isinstance(child, QLabel) and child.wordWrap():
                assert child.height() >= child.heightForWidth(child.width()), child.text()
    buttons = [b for b in card.findChildren(QAbstractButton) if b.isVisibleTo(card)]
    assert set(card.equip_buttons()) <= set(buttons)
    for i, a in enumerate(buttons):
        assert a.height() >= a.sizeHint().height() or a.parent() is card.footer, a.text()
        for b in buttons[i + 1 :]:
            first = QRect(a.mapTo(card, QPoint(0, 0)), a.size())
            assert not first.intersects(QRect(b.mapTo(card, QPoint(0, 0)), b.size())), (
                a.text(),
                b.text(),
            )


@pytest.mark.parametrize("pinned", [False, True], ids=["unpinned", "pinned"])
@pytest.mark.parametrize("events", [False, True], ids=["at once", "events between"])
@pytest.mark.parametrize("first", CONTENTS)
def test_quick_content_changes_never_squash_the_card(card, first, events, pinned):
    card.present(CONTENTS["verdict"])
    card.pin_button.setChecked(pinned)
    for second in CONTENTS:
        card.present(CONTENTS[first])
        if events:
            QApplication.processEvents()
        card.present(CONTENTS[second])
        assert_laid_out(card)


@pytest.mark.parametrize("name", CONTENTS)
def test_a_newly_opened_card_is_as_high_as_its_content(card, name):
    card.present(CONTENTS[name])
    assert_laid_out(card)


DETAILS = tuple(f"Detail line {i}" for i in range(4))
FULLEST = view_from_result(
    CardResult(
        "verdict",
        ok(
            lines=DETAILS,
            chips=("Corrupted", "Needs level 70"),
            warnings=tuple(f"warning {i} " + "and more " * 6 for i in range(3)),
            **{k: v for k, v in WORST.items() if k not in ("chips", "warnings")},
        ).verdict,
        candidate_slots=("Ring 1", "Ring 2"),
    )
)


def screen_area(monkeypatch, width, height):
    area = QRect(0, 0, width, height)
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: area)
    return area


@pytest.mark.parametrize("size", [(800, 800), (960, 540)], ids=["800x800", "960x540"])
def test_the_fullest_pinned_card_is_not_squashed(card, monkeypatch, size):
    area = screen_area(monkeypatch, *size)
    card.present(FULLEST, anchor=QPoint(100, 100))
    card.pin_button.setChecked(True)
    assert card.lines_label.isVisibleTo(card) and len(card.equip_buttons()) == 2
    assert_laid_out(card)
    assert area.contains(card.geometry()), card.geometry()


def test_pinning_a_low_card_keeps_it_on_screen(card, monkeypatch):
    area = screen_area(monkeypatch, 800, 800)
    card.present(view_from_result(ok(lines=DETAILS)), anchor=QPoint(100, 100))
    card.move(100, area.height() - card.height() - 16)
    before = card.height()
    card.pin_button.setChecked(True)
    assert card.height() > before + 16  # it outgrew the room below
    assert card.pos() == QPoint(100, area.height() - card.height())


def test_pinning_a_card_that_fits_does_not_move_it(card, monkeypatch):
    screen_area(monkeypatch, 800, 800)
    card.present(view_from_result(ok(lines=DETAILS)), anchor=QPoint(100, 100))
    pos = card.pos()
    card.pin_button.setChecked(True)
    assert card.pos() == pos
    card.pin_button.setChecked(False)
    assert card.pos() == pos


def test_a_pinned_card_that_grows_stays_on_screen(card, monkeypatch):
    area = screen_area(monkeypatch, 800, 800)
    card.present(view_from_result(ok()), anchor=QPoint(100, 100))
    card.pin_button.setChecked(True)
    card.move(100, area.height() - card.height())
    card.present(FULLEST, anchor=QPoint(100, 100))
    assert area.contains(card.geometry()), card.geometry()


@pytest.mark.parametrize(("old", "new"), [(1200, 300), (300, 1200)], ids=["shorter", "taller"])
def test_the_height_limit_is_that_of_the_screen_it_will_show_on(card, monkeypatch, old, new):
    def screen(height):
        area = QRect(0, 0, 800, height)
        return type("Screen", (), {"availableGeometry": lambda _: area})()

    monkeypatch.setattr(card, "screen", lambda: screen(old))  # where the card still is
    monkeypatch.setattr(QGuiApplication, "screenAt", lambda _: screen(new))
    card.present(FULLEST, anchor=QPoint(100, 100))
    natural = card.layout().totalHeightForWidth(card.width())
    assert 300 < natural < 1200
    assert card.height() == min(new, natural)


def worn(*slots):
    return view_from_result(CardResult("worn", worn_slot=slots[0], candidate_slots=slots))


@pytest.mark.parametrize(
    "first, second, moved",
    [
        (worn("Ring 1"), worn("Ring 1"), 0),
        (worn("Ring 1"), worn("Ring 2"), 1),  # same shape, the button saves another slot
        (worn("Ring 1"), worn("Ring 1", "Ring 2"), 1),
        (CardView("loading"), worn("Ring 1"), 1),
    ],
    ids=["same", "other slot", "another button", "buttons appear"],
)
def test_an_update_reports_save_buttons_that_changed(card, first, second, moved):
    said = []
    card.reshaped.connect(lambda: said.append(1))
    card.present(first, anchor=QPoint(100, 100))
    assert said == []  # a newly opened card is clickable at once
    card.present(second, anchor=QPoint(100, 100))
    assert len(said) == moved


def test_the_save_buttons_have_the_theme_button_font(card):
    card.present(worn("Ring 1", "Ring 2"))
    assert [b.property("role") for b in card.equip_buttons()] == ["button", "button"]


LEFT = QRect(0, 0, 1920, 1040)
RIGHT = QRect(1920, 0, 1280, 300)  # lower than the fullest card


def screens(monkeypatch, *areas):
    def screen(area):
        return type("Screen", (), {"availableGeometry": lambda _: area})()

    def at(point):
        return next((screen(a) for a in areas if a.contains(point)), None)

    monkeypatch.setattr(QGuiApplication, "screenAt", at)
    monkeypatch.setattr(QGuiApplication, "primaryScreen", lambda: screen(areas[0]))


def pinned_on_the_left(card, monkeypatch):
    screens(monkeypatch, LEFT, RIGHT)
    monkeypatch.setattr(card, "screen", lambda: QGuiApplication.screenAt(card.geometry().center()))
    card.present(view_from_result(ok()), anchor=QPoint(100, 100))
    card.pin_button.setChecked(True)
    return card.pos()


@pytest.mark.parametrize("active", [False, True], ids=["copy", "show last card"])
def test_a_pinned_card_stays_on_its_own_screen(card, monkeypatch, active):
    pos = pinned_on_the_left(card, monkeypatch)
    card.present(FULLEST, anchor=QPoint(2500, 100), active=active)
    assert card.pos() == pos
    assert card.height() == card.layout().totalHeightForWidth(card.width()) > RIGHT.height()


def test_a_card_pinned_under_show_last_stays_there_for_the_next_copy(card, monkeypatch):
    screens(monkeypatch, LEFT, RIGHT)
    card.present(view_from_result(ok()), anchor=QPoint(100, 100), active=True)
    card.pin_button.setChecked(True)
    pos = card.pos()
    card.present(view_from_result(ok()), anchor=QPoint(2500, 100))
    assert card.pos() == pos


def test_a_pinned_card_whose_screen_has_gone_uses_the_cursors(card, monkeypatch):
    pinned_on_the_left(card, monkeypatch)
    screens(monkeypatch, RIGHT)
    card.present(FULLEST, anchor=QPoint(2500, 100))
    assert RIGHT.contains(card.geometry()), card.geometry()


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


def _top_row(card, y=0):
    img = card.grab().toImage()
    return [img.pixelColor(x, y).name().upper() for x in range(img.width())]


def test_stone_is_square_with_an_iron_edge(card):
    show(card, ok("upgrade"))
    img = card.grab().toImage()
    for x, y in ((0, 0), (img.width() - 1, 0), (0, img.height() - 1)):
        assert img.pixelColor(x, y).name().upper() == theme.IRON
    assert img.pixelColor(1, 1).name().upper() == theme.IRON  # 2 px thick
    assert set(_top_row(card)) == {theme.IRON}


def test_paused_edge_is_solid_iron(card):
    show(card, ok("upgrade"))
    card.set_edge("paused")
    assert set(_top_row(card)) == {theme.IRON}
    assert set(_top_row(card, 1)) == {theme.IRON}


def test_waiting_edge_is_dashed_ember_along_the_top(card):
    show(card, ok("upgrade"))
    card.set_edge("waiting")
    row = _top_row(card)
    assert set(row) == {theme.EMBER, theme.BLOCK}
    assert row[0] == theme.EMBER and row[5] == theme.BLOCK  # 4 on, 3 off
    card.set_edge("normal")
    assert set(_top_row(card)) == {theme.IRON}


def test_poll_timer_runs_only_while_the_card_is_shown(card):
    assert not card._timer.isActive()
    show(card, ok("upgrade"))
    assert card._timer.isActive()
    card.close_card()
    assert not card._timer.isActive()


# -- main skill -----------------------------------------------------------------------------------

SKILL = {"method": Method.POB, "dps_pct": -2.0, "ehp_pct": 4.0, "main_skill": "Ice Shot"}
LONG = "Lightning Conduit of the Endlessly Drowned Choir and Its Echoes"


def test_the_foot_names_the_main_skill(card):
    show(card, ok(**SKILL))
    assert card.method_label.text() == "PoB · Ice Shot"
    assert card.method_label.toolTip() == "Checked with Path of Building for Ice Shot"
    assert "PoB-checked for Ice Shot" in card.accessibleDescription()
    assert full_stage(card) == "Act 3"


def test_a_very_long_skill_name_is_elided_never_wrapped(card):
    show(card, ok(**{**SKILL, "main_skill": None}))
    height, foot = card.height(), card.footer.height()
    show(card, ok(**{**SKILL, "main_skill": LONG}))
    text = card.method_label.text()
    assert text.startswith("Lightning") and text.endswith("…") and "\n" not in text
    assert card.method_label.toolTip() == f"Checked with Path of Building for {LONG}"
    assert (card.height(), card.footer.height()) == (height, foot)
    assert full_stage(card) == "Act 3"
    card.layout().activate()
    assert card.method_label.geometry().right() < card.stage_label.x()
    assert card.stage_label.geometry().right() < card.pin_button.x()
    card.pin_button.setChecked(True)  # a wider button: both still fit
    assert card.method_label.text().endswith("…")


def test_the_card_shows_no_extras(card):
    show(card, ok(**SKILL))
    want = delta_texts(card)
    show(card, ok(**SKILL, extra_dps=(("Snipe", -3.0), ("Spark", None))))
    assert delta_texts(card) == want
    assert not any("Snipe" in lab.text() for lab in card.findChildren(QLabel))


@pytest.mark.parametrize(
    "why",
    [
        "pick your main skill",
        "your main skill is gone, pick another",
        "no damage skill found",
        "PoB has no DPS number for your main skill",
    ],
)
@pytest.mark.parametrize("lines", [(), ("vs your Ring 2: Doom Knot (rare)",)])
def test_no_main_skill_is_rough_with_cores_reason_uncut(card, why, lines):
    show(card, ok(warnings=(f"PoB check unavailable: {why}",), lines=lines))
    said = why[0].upper() + why[1:]
    label = card.warnings_label
    assert card.method_label.text() == "Rough" and card.chips() == []
    assert label.text() == f"⚠ {said}" and label.isVisibleTo(card)
    card.layout().activate()
    assert label.height() >= label.heightForWidth(label.width())
    assert label.mapTo(card, label.rect().bottomLeft()).y() < card.footer.y()
    assert f"Warning: {said}." in card.accessibleDescription()


def button_widths(card):
    card.layout().activate()
    card.footer.layout().activate()
    return card.pin_button.width(), card.close_button.width()


@pytest.mark.parametrize("stage", ["ACT 3", "EARLY ENDGAME", "A VERY LONG LEAGUE START STAGE NAME"])
def test_a_long_skill_name_never_crushes_the_buttons(card, stage):
    show(card, ok(**SKILL, stage_label=None))
    QApplication.processEvents()
    want = button_widths(card)  # nothing competing for the foot
    for name in ("Ice Shot", "Hammer of the Gods", LONG):
        show(card, ok(**{**SKILL, "main_skill": name}, stage_label=stage))
        QApplication.processEvents()
        assert button_widths(card) == want, (name, card.method_label.text())
        assert card.method_label.toolTip() == f"Checked with Path of Building for {name}"
        assert card.stage_label.geometry().right() < card.pin_button.x()


def test_the_longest_reason_wraps_uncut(card):
    show(card, ok())
    QApplication.processEvents()
    want = button_widths(card)
    why = "PoB check unavailable: PoB has no DPS number for your main skill"
    card.warnings_label.setContentsMargins(0, 0, 40, 0)  # fonts that run wider: force the wrap
    show(card, ok(warnings=(why,)))
    QApplication.processEvents()
    label = card.warnings_label
    card.layout().activate()
    assert label.height() >= label.heightForWidth(label.width())
    assert label.height() > 1.5 * label.fontMetrics().height()
    assert label.mapTo(card, label.rect().bottomLeft()).y() < card.footer.y()
    assert card.footer.geometry().bottom() < card.height()
    assert button_widths(card) == want


@pytest.mark.parametrize(
    ("name", "stage", "shown"),
    [
        ("Ice Shot", "ACT 3", "PoB · Ice Shot"),
        ("Hammer of the Gods", "ACT 3", "Hammer of the Gods"),
        ("Hammer of the Gods", "EARLY ENDGAME", "Hammer of"),
        (LONG, "ACT 3", "Lightning"),
    ],
)
def test_the_foot_gives_the_skill_name_the_room_first(card, name, stage, shown):
    show(card, ok(**{**SKILL, "main_skill": name}, stage_label=stage))
    text = card.method_label.text()
    assert text.startswith(shown), text
    assert text == shown or shown in ("Hammer of", "Lightning")
    assert card.method_label.toolTip() == f"Checked with Path of Building for {name}"
    assert f"PoB-checked for {name}" in card.accessibleDescription()
    full = stage.capitalize() if stage != "ACT 3" else "Act 3"
    if stage == "ACT 3":
        assert full_stage(card) == full
    else:  # shortened for the name, whole in the tooltip
        assert card.stage_label.text() == full or card.stage_label.toolTip() == full


def test_closing_by_hand_forgets_that_it_once_closed_itself(card, cursor, clock):
    show(card, ok())
    cursor.pos = card.frameGeometry().topLeft() - QPoint(5, 5)
    clock.now += 60_000
    card._tick()
    assert card.closed_itself
    show(card, ok())
    card.close_card()
    assert not card.closed_itself


@pytest.mark.parametrize("same_item", [True, False])
def test_the_mouse_having_been_there_carries_over_only_at_the_same_anchor(
    card, cursor, clock, same_item
):
    cursor.pos = QPoint(100, 100)
    card.present(view_from_result(ok()), anchor=QPoint(100, 100))  # the mouse is at the card
    cursor.pos = QPoint(1500, 900)
    card.present(view_from_result(ok()), anchor=QPoint(100 if same_item else 500, 100))
    card._tick()
    clock.now += 301
    card._tick()
    assert card.isVisible() is not same_item
