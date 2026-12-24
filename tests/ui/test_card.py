"""The card's window: what it shows for each result, where it sits, how long it stays. The rows of
an answer are tested in test_answerview.py."""

from __future__ import annotations

import pytest
from conftest import CardResult, bar, fast, item_name, ok
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QApplication

from poecoach.core.models import Finding, GuideRef, WornConflict, WornRef
from poecoach.core.services import NO_STAGE
from poecoach.ui import theme
from poecoach.ui.answerview import NO_STAGE_INFO
from poecoach.ui.card import (
    ESC_HOTKEY_ID,
    LOADING,
    PLAIN_STATES,
    CardView,
    _zones,
    clamp_to_screen,
    expired,
    place_card,
    view_from_result,
)


def show(card, result, **kw):
    card.present(view_from_result(result), **kw)


def rows(card):
    return card.panel.row_a_label.full_text(), card.panel.row_b_label.full_text()


def worn(changed: bool = False) -> CardResult:
    conflict = WornConflict(slot="Ring 2", worn_name="Doom Loop", text="Replace?")
    return CardResult(
        "worn",
        item_name="Doom Loop",
        rarity="RARE",
        worn_slot="Ring 2",
        worn_conflict=conflict if changed else None,
        candidate_slots=("Ring 1", "Ring 2"),
    )


# -- from a result to the card -------------------------------------------------------------------


def test_a_verdict_fills_the_card(card):
    result = ok(
        "better",
        slot="Ring 2",
        slots=("Ring 2", "Ring 1"),
        dps_pct=22.1,
        ehp_pct=-0.3,
        main_skill="Earthshatter",
        compared_to=WornRef("Ring 2", "Doom Knot", "rare"),
        guide_match=(3, 4),
    )
    show(card, result)
    panel = card.panel
    assert (bar(card), item_name(card)) == ("▲ Better", "Eagle Loop")
    assert theme.R_RARE in panel.name_label.styleSheet()  # core says "RARE"
    assert (panel.dps_cell.text(), panel.ehp_cell.text()) == ("▲ +22% DPS", "0% EHP")
    assert panel.slot_cell.toolTip() == "Compared with your Ring 2: Doom Knot (Rare)"
    assert rows(card) == ("", "★ Guide: matches 3 of 4")
    assert (panel.stage_label.text(), panel.tag_label.text()) == ("Act 3", "PoB · Earthshatter")
    assert [b.text() for b in panel.save_buttons] == ["Ring 2", "Ring 1"]
    assert card.accessibleDescription() == panel.accessibleDescription()


def test_an_item_without_a_name_of_its_own_shows_its_base(card):
    result = ok()
    result.item_name = None
    show(card, result)
    assert item_name(card) == "Ruby Ring"


def test_until_pob_answers_the_card_says_checking(card):
    ref = GuideRef("later", "Ring1", "Death Rush", "ACT 3", "ACT 4", 34)
    card.present(view_from_result(fast("Death Rush", guide=ref), checking=True))
    assert card.view.checking and bar(card) == "⋯ Checking"
    assert card.panel.tag_label.text() == "Checking…"
    assert rows(card) == ("", "★ Guide: from Act 4, keep it")  # known without PoB


def test_a_check_that_failed_is_an_answer_not_an_endless_wait(card):
    show(card, fast())
    assert not card.view.checking and bar(card) == "? Can't tell"
    assert rows(card)[0] == "Path of Building gave no numbers"


@pytest.mark.parametrize(
    ("ref", "words"),
    [
        (GuideRef("now", "Ring1", "X", "ACT 3"), "★ Guide pick"),
        (GuideRef("later", "Ring1", "X", "ACT 3", "ACT 3", 34), "★ Guide: from level 34, keep it"),
        (GuideRef("earlier", "Ring1", "X", "ACT 3", "ACT 2"), "★ Guide: replaced after Act 2"),
        (GuideRef("earlier", "Ring1", "X", "ACT 3", "ACT 3"), "★ Guide: already replaced"),
        (GuideRef("not_listed", "Ring1", "X", "ACT 3"), "★ Guide: not listed"),
    ],
)
def test_the_guides_line_before_the_answer(card, ref, words):
    card.present(view_from_result(fast(guide=ref), checking=True))
    assert rows(card)[1] == words


def test_no_guide_and_no_stage_are_told_apart(card):
    show(card, ok(stage_label=None))
    assert card.panel.stage_label.text() == "No guide"
    result = ok(stage_label=None)
    result.lines = (NO_STAGE,)
    show(card, result)
    assert card.panel.stage_label.text() == NO_STAGE
    assert card.panel.stage_label.toolTip() == NO_STAGE_INFO


def test_a_stage_set_by_hand_says_so(card):
    result = ok()
    result.hand_stage = "ACT 3"
    show(card, result)
    assert card.panel.stage_label.text() == "Set by you · Act 3"


def test_worn_and_changed_worn_items(card, qtbot):
    show(card, worn())
    assert bar(card) == "✓ You're wearing this"
    assert card.panel.slot_cell.text() == "in Ring 2" and card.panel.save_buttons == []
    show(card, worn(changed=True), anchor=QPoint(10, 10))
    assert bar(card) == "? Changed worn item"
    assert [b.text() for b in card.panel.save_buttons] == ["Replace"]
    card.close_card()
    show(card, worn(changed=True))
    with qtbot.waitSignal(card.replace_requested) as got:
        card.panel.save_buttons[0].click()
    assert got.args == ["Ring 2"]


def test_the_save_buttons_say_which_slot(card, qtbot):
    show(card, ok(slots=("Ring 1", "Ring 2")))
    with qtbot.waitSignal(card.equip_requested) as got:
        card.panel.save_buttons[1].click()
    assert got.args == ["Ring 2"]


def test_not_an_item_shows_no_card():
    assert view_from_result(CardResult("not_item")) is None


@pytest.mark.parametrize(
    ("result", "state"),
    [
        (CardResult("not_gear"), "not_gear"),
        (CardResult("unreadable"), "parse_error"),
        (CardResult("verdict"), "parse_error"),
    ],
)
def test_results_without_an_item_card(result, state):
    assert view_from_result(result) == CardView(state)


@pytest.mark.parametrize("state", PLAIN_STATES)
def test_plain_cards_say_one_line_in_full(card, state):
    card.present(CardView(state))
    word, reason = PLAIN_STATES[state]
    assert bar(card) == word and card.plain.reason_label.text() == reason
    assert not card.panel.isVisible() and card.plain.close_button.isVisible()
    label = card.plain.reason_label
    assert label.height() >= label.heightForWidth(label.width())
    assert label.geometry().bottom() < card.height() < 180
    assert card.accessibleDescription().startswith(word.removeprefix("? "))


@pytest.mark.parametrize("state", ["outdated", "stale"])
def test_an_expired_card_keeps_its_item_and_place(card, state):
    show(card, ok(slots=("Ring 1", "Ring 2"), dps_pct=4.0), anchor=QPoint(100, 100))
    before = card.geometry()
    card.expire(state)
    assert card.view.state == state and card.geometry() == before
    assert item_name(card) == "Eagle Loop"
    assert bar(card) == {"outdated": "? Not checked", "stale": "? Not saved"}[state]
    assert not any(b.isEnabled() for b in card.panel.save_buttons)


def test_the_card_never_changes_size_while_it_is_worked_out(card):
    views = [
        LOADING,
        view_from_result(fast(), checking=True),
        view_from_result(ok("worse", dps_pct=-3.0, ehp_pct=1.0)),
        view_from_result(ok("cant_tell", Finding("no_build", "refuse"))),
        view_from_result(worn()),
        expired(view_from_result(ok()), "outdated"),
    ]
    sizes = []
    for view in views:
        card.present(view, anchor=QPoint(100, 100))
        sizes.append((card.pos().toTuple(), card.size().toTuple()))
    assert set(sizes) == {(sizes[0][0], (300, 180))}


def test_accessible_names(card):
    show(card, ok("worse", slot="Ring 1", dps_pct=-9.0, ehp_pct=4.0))
    assert card.accessibleName() == "Item verdict"
    assert card.accessibleDescription().startswith("Eagle Loop. Rare. Worse. Likely. vs Ring 1.")
    assert card.panel.close_button.accessibleName() == "Close card"


# -- the window ----------------------------------------------------------------------------------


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


def test_opening_focuses_no_button_and_tab_reaches_them(card, qtbot):
    show(card, ok(slots=("Ring 1",)), active=True)
    assert card.focusWidget() is card.panel
    order = [*card.panel.save_buttons, card.panel.pin_button, card.panel.close_button]
    for button in order:
        assert card.focusNextChild() and card.focusWidget() is button
    card.present(CardView("not_gear"), active=True)
    assert card.focusWidget() is card.plain
    assert card.focusNextChild() and card.focusWidget() is card.plain.close_button


def test_esc_key_closes_in_active_mode(card, qtbot):
    show(card, ok(), active=True)
    qtbot.keyClick(card, Qt.Key.Key_Escape)
    assert not card.isVisible()


def test_close_button_closes(card, qtbot):
    show(card, ok())
    qtbot.mouseClick(card.panel.close_button, Qt.MouseButton.LeftButton)
    assert not card.isVisible()


# -- Esc hotkey ---------------------------------------------------------------------------------


def test_esc_registered_only_while_unpinned_card_visible(card, hotkeys):
    assert ESC_HOTKEY_ID not in hotkeys.callbacks
    show(card, ok())
    assert hotkeys.chords[ESC_HOTKEY_ID] == (0, 0x1B)
    card.panel.pin_button.setChecked(True)
    assert ESC_HOTKEY_ID not in hotkeys.callbacks
    card.panel.pin_button.setChecked(False)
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
    card.panel.pin_button.setChecked(True)
    assert card.panel.pin_button.text() == "Pinned"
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


def test_new_copy_replaces_content_and_moves(card):
    show(card, ok("better", item="A"), anchor=QPoint(300, 200))
    first = card.pos()
    show(card, ok("worse", item="B"), anchor=QPoint(800, 500))
    assert (bar(card), item_name(card)) == ("▼ Worse", "B")
    assert card.pos() != first


def test_pinned_card_keeps_position_on_new_copy(card):
    show(card, ok("better", item="A"), anchor=QPoint(300, 200))
    card.panel.pin_button.setChecked(True)
    pos = card.pos()
    show(card, ok("worse", item="B"), anchor=QPoint(800, 500))
    assert card.pos() == pos and item_name(card) == "B" and card.isVisible()
    card.present(CardView("not_gear"), anchor=QPoint(800, 500))
    assert card.pos() == pos and card.pinned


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


MANY = tuple(
    Finding("side_loss", "note", key, 2, 1)
    for key in ("mana", "leech", "life_regen", "es_recharge", "stun_threshold", "mana_regen")
)
GUIDE_LED = ok(
    "worse",
    Finding("skill_stops", "gate", "Earthshatter"),
    *(Finding("resist_below_need", "note", e, 75, 40, 75) for e in ("fire", "cold", "lightning")),
    Finding("unread", "note", "Gain Arcane Surge when you use a Mana Flask"),
    lead="guide_pick",
)


def screen_area(monkeypatch, width, height):
    area = QRect(0, 0, width, height)
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: area)
    return area


def test_pinning_a_low_card_keeps_it_on_screen(card, monkeypatch):
    area = screen_area(monkeypatch, 800, 800)
    show(card, ok("better", *MANY), anchor=QPoint(100, 100))
    card.move(100, area.height() - card.height() - 16)
    before = card.height()
    card.panel.pin_button.setChecked(True)
    assert card.height() > before + 16  # it outgrew the room below
    assert card.pos() == QPoint(100, area.height() - card.height())


def test_pinning_a_card_that_fits_does_not_move_it(card, monkeypatch):
    screen_area(monkeypatch, 800, 800)
    show(card, ok("better", *MANY), anchor=QPoint(100, 100))
    pos = card.pos()
    card.panel.pin_button.setChecked(True)
    assert card.pos() == pos
    card.panel.pin_button.setChecked(False)
    assert card.pos() == pos and card.height() == 180


def test_warnings_that_open_by_themselves_stay_on_screen(card, monkeypatch):
    area = screen_area(monkeypatch, 800, 800)
    show(card, ok(item="A"), anchor=QPoint(100, 100))
    card.panel.pin_button.setChecked(True)
    card.move(100, area.height() - card.height())
    show(card, GUIDE_LED, anchor=QPoint(100, 100))
    assert card.height() > 180 and card.panel.height() == card.height()
    assert area.contains(card.geometry()), card.geometry()


LEFT = QRect(0, 0, 1920, 1040)
RIGHT = QRect(1920, 0, 1280, 400)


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
    show(card, ok(), anchor=QPoint(100, 100))
    card.panel.pin_button.setChecked(True)
    return card.pos()


@pytest.mark.parametrize("active", [False, True], ids=["copy", "show last card"])
def test_a_pinned_card_stays_on_its_own_screen(card, monkeypatch, active):
    pos = pinned_on_the_left(card, monkeypatch)
    show(card, GUIDE_LED, anchor=QPoint(2500, 100), active=active)
    assert card.pos() == pos


def test_a_card_pinned_under_show_last_stays_there_for_the_next_copy(card, monkeypatch):
    screens(monkeypatch, LEFT, RIGHT)
    show(card, ok(), anchor=QPoint(100, 100), active=True)
    card.panel.pin_button.setChecked(True)
    pos = card.pos()
    show(card, ok(), anchor=QPoint(2500, 100))
    assert card.pos() == pos


def test_a_pinned_card_whose_screen_has_gone_uses_the_cursors(card, monkeypatch):
    pinned_on_the_left(card, monkeypatch)
    screens(monkeypatch, RIGHT)
    show(card, GUIDE_LED, anchor=QPoint(2500, 100))
    assert RIGHT.contains(card.geometry()), card.geometry()


# -- clicks: only what the window knows; the rest is in test_answerview.test_save_guard -----------


def test_save_buttons_that_come_under_the_pointer_wait_half_a_second(card, clock):
    saved = []
    card.equip_requested.connect(saved.append)

    def click():
        card.panel.save_buttons[0].click()
        return [saved.pop()] if saved else []

    item = view_from_result(ok(slots=("Ring 1",)))
    card.present(item, anchor=QPoint(100, 100))
    assert click() == ["Ring 1"]  # a card that just opened is clickable at once
    card.present(item, anchor=QPoint(130, 100))  # it moved
    assert click() == []
    clock.now += 500
    assert click() == ["Ring 1"]
    card.present(CardView("too_slow"), anchor=QPoint(130, 100))
    card.present(item, anchor=QPoint(130, 100))  # a plain card had no buttons
    assert click() == []
    clock.now += 500
    card.present(item, anchor=QPoint(130, 100))  # nothing changed
    assert click() == ["Ring 1"]


# -- edge ----------------------------------------------------------------------------------------


def _row(card, y=0):
    img = card.grab().toImage()
    return [img.pixelColor(x, y).name().upper() for x in range(img.width())]


@pytest.mark.parametrize("view", [view_from_result(ok()), CardView("no_item")])
def test_the_edge_follows_capture_and_pause(card, view):
    card.present(view)
    assert set(_row(card)) == set(_row(card, 1)) == {theme.IRON}
    card.set_edge("waiting")
    row = _row(card)
    assert theme.EMBER in row and row[0] == theme.EMBER and row[5] != theme.EMBER  # 4 on, 3 off
    card.set_edge("paused")
    assert set(_row(card)) == {theme.IRON}


def test_poll_timer_runs_only_while_the_card_is_shown(card):
    assert not card._timer.isActive()
    show(card, ok())
    assert card._timer.isActive()
    card.close_card()
    assert not card._timer.isActive()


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
