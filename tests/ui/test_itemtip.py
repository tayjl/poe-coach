"""S5c: the item tip on the Character page (glance on hover/focus, details when pinned)."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QApplication, QWidget
from test_simplicity import _reset_qss, page  # noqa: F401
from words import visible_words

from poecoach.core.services import _LABELS, item_glance
from poecoach.ui.capture import banner_text
from poecoach.ui.character import MAIN_SLOTS
from poecoach.ui.itemtip import MIN_WIDTH, WIDTH, M, place_tip
from poecoach.ui.paperdoll import PAPERDOLL

# 20: the glance carries the meta line too, so that pinning moves nothing
HOVER_WORDS, HOVER_HEIGHT, PINNED_WORDS = 16, 190, 45


@pytest.fixture
def view(qtbot, titan_slots):
    return page(qtbot, titan_slots)


def hover(view, slot: str):
    cell = view.doll.cells[slot]
    view.tip.show_cell(cell, pinned=False)
    return cell


def test_doll_shows_no_words_at_rest(view):
    assert visible_words(view.doll) == []


def test_hover_glance_fits_the_budget_for_every_titan_slot(view, titan_slots):
    for sv in titan_slots:
        pos = next(p for p, c in view.doll.cells.items() if c.slot == sv.slot)
        hover(view, pos)
        n = visible_words(view.tip)
        # the budget is for the glance; the item's own numbers come on top of it
        first = view.tip.body.layout().itemAt(0).widget()  # old blocks may await deletion
        stats = first if first.objectName() == "itemstats" else None
        own = visible_words(stats) if stats else []
        room = stats.height() + view.tip.body.spacing() if stats else 0
        assert len(n) - len(own) <= HOVER_WORDS, (sv.slot, n)
        assert view.tip.height() - room <= HOVER_HEIGHT, (sv.slot, view.tip.height())
        assert view.tip.isVisible()


def test_pinned_tip_fits_the_budget_for_every_titan_slot(view, titan_slots):
    for sv in titan_slots:
        pos = next(p for p, c in view.doll.cells.items() if c.slot == sv.slot)
        view.tip.show_cell(view.doll.cells[pos], pinned=True)
        n = visible_words(view.tip)
        assert len(n) <= PINNED_WORDS, (sv.slot, n)
        assert not view.tip.well.isVisibleTo(view.tip)


def test_glance_never_shows_more_than_six_chips_and_uses_accessible_names(view, titan_slots):
    for sv in titan_slots:
        g = item_glance(sv)
        pos = next(p for p, c in view.doll.cells.items() if c.slot == sv.slot)
        hover(view, pos)
        names = {w.accessibleName() for w in view.tip.findChildren(QWidget)}
        if g is not None:
            assert len(g.shown) <= 6
            for c in g.shown:
                assert c.accessible in names, (sv.slot, c.accessible)


def test_unknown_and_empty_slots_get_a_name_only_body(view):
    empty = [c for c in view.doll.cells.values() if not c.known and not c.ghost]
    assert empty
    for cell in empty:
        view.tip.show_cell(cell, pinned=False)
        assert view.tip.name.text() in ("Nothing equipped", "Not known yet")
        assert view.tip.height() <= 90, cell.position
        assert view.tip.meta.isHidden()


def test_game_text_button_reveals_the_raw_text_and_hides_again(view, titan_slots):
    cell = view.doll.cells["Helmet"]
    cell.click()
    assert view.tip.pinned is cell
    assert view.tip.game_button.isVisibleTo(view.tip)
    assert not view.tip.well.isVisibleTo(view.tip)
    view.tip.game_button.click()
    assert view.tip.well.isVisibleTo(view.tip)
    assert "Rarity" in view.tip.well.toPlainText()
    view.tip.game_button.click()
    assert not view.tip.well.isVisibleTo(view.tip)


def test_tip_stays_inside_the_doll_and_off_the_stats_column(view):
    stats_rect = view.stats.mapTo(view, QPoint(0, 0))
    stats_right = stats_rect.x() + view.stats.width()
    for pos, cell in view.doll.cells.items():
        view.tip.show_cell(cell, pinned=True)
        assert view.doll.rect().contains(view.tip.geometry()), pos
        left = view.tip.mapTo(view, QPoint(0, 0)).x()
        assert left >= stats_right, pos


def test_keyboard_tab_into_the_doll_arrows_move_and_the_tip_follows_focus(view, qtbot):
    win = view.window()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow)
    stop = view.doll._stop
    stop.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: view.tip.cell is stop)
    qtbot.keyClick(stop, Qt.Key.Key_Right)
    moved = win.focusWidget()
    assert moved is not stop and moved in view.doll.cells.values()
    qtbot.waitUntil(lambda: view.tip.cell is moved)


def test_enter_pins_and_escape_unpins(view, qtbot):
    cell = view.doll.cells["Helmet"]
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(cell, Qt.Key.Key_Return)
    assert view.tip.pinned is cell and cell.isChecked()
    assert view.tip.close_button.isVisibleTo(view.tip)
    qtbot.keyClick(cell, Qt.Key.Key_Escape)
    assert view.tip.pinned is None and not cell.isChecked()


def test_mouse_focus_draws_no_ring(view, qtbot):
    cell = view.doll.cells["Helmet"]
    qtbot.mouseClick(cell, Qt.MouseButton.LeftButton)
    assert not cell.focus_visible


def test_closing_the_pinned_tip_returns_focus_to_the_cell(view):
    cell = view.doll.cells["Gloves"]
    cell.click()
    view.tip.close_button.click()
    assert view.tip.pinned is None and not cell.isChecked()


def test_pinned_tip_follows_the_weapon_set(view, qtbot):
    cell = view.doll.cells["Weapon 1"]
    cell.click()
    first = view.tip.name.text()
    view.set_buttons[2].click()
    assert view.doll.weapon_set == 2
    assert view.tip.pinned is cell
    assert view.tip.cell is cell
    assert view.tip.name.text() != first or view.doll.cells["Weapon 1"].slot == "Weapon 1 Swap"


def test_place_tip_goes_right_then_under_then_left():
    tray = QRect(0, 0, 700, 600)
    slot = QRect(300, 200, 60, 60)
    name, pos = place_tip(slot, QSize(WIDTH, 150), tray)
    assert name == "right" and pos.x() > slot.right()
    assert tray.contains(QRect(pos, QSize(WIDTH, 150)))
    edge = QRect(630, 200, 60, 60)
    name, pos = place_tip(edge, QSize(WIDTH, 150), tray)
    assert name == "under" and pos.y() > edge.bottom()
    assert pos.x() + WIDTH == tray.right() + 1 - M
    low = QRect(630, 500, 60, 60)
    name, pos = place_tip(low, QSize(WIDTH, 150), tray)
    assert name == "left" and pos.x() + WIDTH < low.left()
    tight = QRect(0, 0, 330, 200)
    _, pos = place_tip(QRect(130, 70, 60, 60), QSize(WIDTH, 150), tight)
    assert tight.contains(QRect(pos, QSize(WIDTH, 150)))


def test_hover_leaving_to_the_focused_cell_shows_that_cell(view, qtbot):
    focused = view.doll.cells["Helmet"]
    focused.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: view.tip.cell is focused)
    view.doll.hovered.emit(view.doll.cells["Belt"])
    qtbot.waitUntil(lambda: view.tip.cell is view.doll.cells["Belt"])
    view.doll.hovered.emit(focused)
    qtbot.waitUntil(lambda: view.tip.cell is focused)
    QApplication.processEvents()


# -- S5b/S5c review fixes: real heights, no overlap, Game text well ---------------------------

SIZES = ((960, 640), (1000, 700), (1180, 760))


def sized(qtbot, titan_slots, size):
    view = page(qtbot, titan_slots, size=size)
    QApplication.processEvents()
    return view


def tip_cases(view):
    """Every cell as hover, pinned, and pinned with Game text open (where it has any)."""
    tip = view.tip
    for pos, cell in view.doll.cells.items():
        view.doll.unpin()
        tip.game_button.setChecked(False)
        tip.show_cell(cell, pinned=False)
        yield pos, "hover", cell
        cell.click()
        assert tip.pinned is cell
        yield pos, "pinned", cell
        if tip.game_button.isVisibleTo(tip):
            tip.game_button.setChecked(True)
            assert tip.well.isVisibleTo(tip)
            yield pos, "game", cell
    view.doll.unpin()
    tip.game_button.setChecked(False)


def test_pinned_tip_is_as_tall_as_its_layout_and_its_buttons_are_usable(view, titan_slots):
    lay = view.tip.layout()
    view.doll.unpin()
    for sv in titan_slots:
        pos = next(p for p, c in view.doll.cells.items() if c.slot == sv.slot)
        cell = view.doll.cells[pos]
        for game in (False, True):
            view.tip.game_button.setChecked(game)
            view.tip.show_cell(cell, pinned=True)
            tip = view.tip
            assert tip.height() >= lay.totalHeightForWidth(tip.width()), (pos, game)
            for b in (tip.copy_button, tip.game_button, tip.clear_button):
                if b.isVisibleTo(tip):
                    assert b.height() >= b.sizeHint().height(), (pos, b.text())
            if tip.well.isVisibleTo(tip):
                assert tip.well.height() >= 54, pos
    view.tip.game_button.setChecked(False)


@pytest.mark.parametrize("size", SIZES)
def test_hover_then_click_pins_a_full_height_tip(qtbot, titan_slots, size):
    view = sized(qtbot, titan_slots, size)
    tip = view.tip
    for pos, cell in view.doll.cells.items():
        view.doll.unpin()
        view.doll.hovered.emit(None)
        view.doll.hovered.emit(cell)
        qtbot.waitUntil(lambda c=cell: tip.isVisible() and tip.cell is c)
        QApplication.processEvents()
        cell.click()
        QApplication.processEvents()
        assert tip.pinned is cell
        assert tip.height() >= tip.layout().totalHeightForWidth(tip.width()), (pos, size)
        for b in (tip.copy_button, tip.game_button, tip.clear_button):
            if b.isVisibleTo(tip):
                assert b.height() >= 28, (pos, b.text(), b.height())


@pytest.mark.parametrize("size", SIZES)
def test_captured_item_buttons_fit_and_keep_their_full_names(qtbot, titan_slots, size):
    view = sized(qtbot, titan_slots, size)
    tip = view.tip
    buttons = (tip.copy_button, tip.game_button, tip.clear_button)
    for pos, cell in view.doll.cells.items():
        if not cell.known or not cell.view.item_text:
            continue
        cell.view = replace(cell.view, source="captured")
        cell.click()
        QApplication.processEvents()
        for b in buttons:
            assert b.isVisibleTo(tip), (pos, b.text())
            assert b.width() >= b.sizeHint().width(), (pos, b.text(), b.width())
            assert b.height() >= 28, (pos, b.text(), b.height())
    assert [b.text() for b in buttons] == ["Copy", "Text", "Clear"]
    full = ["Copy this slot", "Game text", "Clear captured"]
    assert [b.accessibleName() for b in buttons] == full
    assert [b.toolTip() for b in buttons] == full


@pytest.mark.parametrize(
    "start,end", [((1180, 760), (960, 640)), ((960, 640), (1180, 760))], ids=["shrink", "grow"]
)
def test_pinned_tip_is_replaced_when_the_window_resizes(qtbot, titan_slots, start, end):
    view = sized(qtbot, titan_slots, start)
    win = view.window()
    tip = view.tip
    for pos, cell in view.doll.cells.items():
        for game in (False, True):
            win.resize(*start)
            QApplication.processEvents()
            view.doll.unpin()
            tip.game_button.setChecked(False)
            cell.click()
            tip.game_button.setChecked(game)
            QApplication.processEvents()
            before = view.doll.size()
            win.resize(*end)
            QApplication.processEvents()
            assert view.doll.size() != before
            assert tip.pinned is cell and tip.isVisible()
            assert not tip.geometry().intersects(cell.geometry()), (pos, game)
            assert view.doll.rect().contains(tip.geometry()), (pos, game)


@pytest.mark.parametrize("size", SIZES)
def test_no_tip_covers_its_own_cell_and_all_stay_inside_the_doll_and_window(
    qtbot, titan_slots, size
):
    view = sized(qtbot, titan_slots, size)
    win = view.window()
    for pos, mode, cell in tip_cases(view):
        tip = view.tip.geometry()
        assert not tip.intersects(cell.geometry()), (pos, mode, size)
        assert view.doll.rect().contains(tip), (pos, mode, size)
        top_left = view.tip.mapTo(win, QPoint(0, 0))
        assert win.rect().contains(QRect(top_left, view.tip.size())), (pos, mode, size)
        if mode == "game":
            assert view.tip.well.height() >= 54, (pos, size)


def test_game_text_on_a_centre_cell_goes_narrow_beside_it_and_scrolls(qtbot, titan_slots):
    view = sized(qtbot, titan_slots, (960, 640))
    cell = view.doll.cells["Body Armour"]
    cell.click()
    view.tip.game_button.click()
    well = view.tip.well
    assert well.isVisibleTo(view.tip) and 54 <= well.height() <= 180
    assert MIN_WIDTH <= view.tip.width() < WIDTH  # no room for the full width at 960x640
    assert well.isReadOnly()
    assert not view.tip.geometry().intersects(cell.geometry())


def test_hover_tip_goes_when_the_window_is_deactivated_and_the_pinned_one_stays(view, qtbot):
    cell = view.doll.cells["Helmet"]
    hover(view, "Helmet")
    QApplication.sendEvent(view.doll, QEvent(QEvent.Type.WindowDeactivate))
    assert not view.tip.isVisible()
    cell.click()
    assert view.tip.pinned is cell and view.tip.isVisible()
    QApplication.sendEvent(view.doll, QEvent(QEvent.Type.WindowDeactivate))
    assert view.tip.isVisible() and view.tip.pinned is cell


@pytest.mark.parametrize("size", [(960, 640), (1180, 760)])
def test_banner_text_is_never_elided_so_ctrl_c_always_shows(qtbot, titan_slots, size):
    view = sized(qtbot, titan_slots, size)
    view.start_capture()
    qtbot.waitUntil(lambda: view.banner.isVisibleTo(view))
    labels = {*_LABELS.values(), *PAPERDOLL, *MAIN_SLOTS, "Ring 1", "Ring 2"}
    for label in labels:
        view.banner.show_slot(label, 10, 10)
        text = view.banner.text
        assert text.full_text() == banner_text(label)
        assert text.text() == text.full_text(), (label, size, text.width())
        assert "Ctrl+C" in text.text()
