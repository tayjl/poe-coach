"""Behaviour fixes from the tracked-pairs review, and coverage lost with the My build page."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FakeEngineStatus, make_pair, source
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication
from test_character import CharServices, live, ready
from test_pairs_ui import changed_pair, page_of, two_pairs

from poecoach.core.pairs import PairState
from poecoach.core.services import PairError, PobCodeError
from poecoach.ingest.pobcode import LINK_MESSAGE
from poecoach.ui.app import CardController
from poecoach.ui.character import CharacterView
from poecoach.ui.main_window import MainWindow
from poecoach.ui.pairs_page import BROWSE, SYNC_MESSAGES, UNEXPECTED


def settle(qtbot) -> None:
    QThreadPool.globalInstance().waitForDone()
    for _ in range(3):
        QApplication.processEvents()
        qtbot.wait(5)


@pytest.fixture
def chars() -> CharServices:
    services = CharServices()
    two_pairs(services)
    return services


def window_of(qtbot, services) -> MainWindow:
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.resize(1180, 760)
    w.show()
    w.activateWindow()
    w.refresh(live())
    settle(qtbot)
    return w


def use(services, index: int, status: str = "ok", playing: str | None = None) -> None:
    services.state = PairState(status, services.pairs[index], playing, ())


# -- 1: the gear walk belongs to one pair ---------------------------------------------------------


def test_gear_walk_ends_when_the_pair_changes(qtbot, chars):
    w = window_of(qtbot, chars)
    view = w.character
    view.start_capture()
    use(chars, 1)
    w.refresh(live(character="Vesper"))
    assert not view.capturing
    assert not view.on_clipboard_text("an item")  # the verdict card gets it
    assert chars.captured == []


def test_copy_before_the_next_tick_records_nothing(qtbot, chars):
    w = window_of(qtbot, chars)
    view = w.character
    view.start_capture()
    use(chars, 1)  # switched, the window has not heard yet
    assert view.on_clipboard_text("an item")
    assert not view.capturing
    assert chars.captured == []


# -- 2: a pair change means new numbers ------------------------------------------------------------


@pytest.mark.parametrize("change", ["guide", "pair"])
def test_numbers_recompute_after_a_pair_change(qtbot, chars, change):
    view = CharacterView(chars)
    qtbot.addWidget(view)
    view.show()
    ready(view)
    view.update_state(live())
    settle(qtbot)
    before = chars.refreshed
    if change == "guide":
        chars.pairs[0] = replace(chars.pairs[0], guide=source("code", "Guide", snapshot_id=9))
        use(chars, 0)
    else:  # the other pair follows the same save
        chars.pairs[1] = replace(chars.pairs[1], build=chars.pairs[0].build)
        use(chars, 1)
    view.update_state(live())
    settle(qtbot)
    assert chars.refreshed == before + 1


# -- 3: the card writes the item it shows ----------------------------------------------------------


def test_equip_uses_the_item_on_the_card(qtbot, card, services, hotkeys, win32, cursor, clock):
    pool = QThreadPool()
    c = CardController(
        services, card, hotkeys, win32=win32, cursor_pos=cursor, clock=clock, pool=pool
    )
    c.on_clipboard_changed("Rarity: Rare\nRing A")
    qtbot.waitUntil(card.isVisible)
    services.hanging = True
    clock.now += 5000
    c.on_clipboard_changed("Rarity: Rare\nStaff B")  # still being checked
    c.equip("Ring 1")
    services.hang.set()
    pool.waitForDone(2000)
    assert services.equipped == [("Ring 1", "Rarity: Rare\nRing A")]


# -- 4: Tab leaves the title strip -----------------------------------------------------------------


@pytest.mark.parametrize("page", ["character", "settings"])
def test_tab_moves_past_the_title_menu(qtbot, services, page):
    w = window_of(qtbot, services)
    if page == "settings":
        w.show_pairs()
        settle(qtbot)
    menu = next(
        b for b in w.findChildren(QAbstractButton) if b.accessibleName() == "poe-coach menu"
    )
    menu.setFocus(Qt.FocusReason.TabFocusReason)
    assert QApplication.focusWidget() is menu
    QTest.keyClick(menu, Qt.Key.Key_Tab)
    assert QApplication.focusWidget() is w.strip.cog  # then on into the page
    QTest.keyClick(w.strip.cog, Qt.Key.Key_Tab)
    assert getattr(w, page).isAncestorOf(QApplication.focusWidget())


# -- 5: focus alone keeps the new-pair draft -------------------------------------------------------


def test_focusing_the_list_keeps_the_draft(qtbot, chars):
    page = page_of(qtbot, chars)
    page.activateWindow()
    assert QTest.qWaitForWindowActive(page)
    page.new_pair()
    page.editor.character.setEditText("Newbie")
    page.list.setFocus(Qt.FocusReason.BacktabFocusReason)
    assert page._adding
    assert page.editor.character.currentText() == "Newbie"
    QTest.keyClick(page.list, Qt.Key.Key_Down)  # moving is a choice
    assert not page._adding


def test_clicking_the_first_row_after_focus_opens_it(qtbot, chars):
    page = page_of(qtbot, chars)
    page.activateWindow()
    assert QTest.qWaitForWindowActive(page)
    page.new_pair()
    page.list.setFocus(Qt.FocusReason.BacktabFocusReason)
    rect = page.list.visualItemRect(page.list.item(0))
    QTest.mouseClick(page.list.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert not page._adding and page._sel == 1


# -- 6: picker errors with no pair chosen ----------------------------------------------------------


def test_picker_error_shows_with_no_pair(qtbot, chars):
    chars.pairs = [replace(p, active=False) for p in chars.pairs]
    chars.state = PairState("none_active", None, None, ())
    chars.pair_error = PairError("unknown_pair", "That pair is gone.")
    w = window_of(qtbot, chars)
    view = w.character
    view.plate.click()
    next(a for a in view.pair_menu.actions() if a.data() == 2).trigger()
    view.pair_menu.close()
    settle(qtbot)
    w.refresh(live())
    settle(qtbot)
    assert view.sub.isVisibleTo(view)
    assert "That pair is gone." in view.sub.full_text()


# -- 7: a failed write stays with its pair ---------------------------------------------------------


def test_a_failed_write_is_not_shown_on_another_pair(qtbot, chars):
    changed_pair(chars)
    chars.pairs.append(make_pair(2, "Vesper", active=False))
    release = threading.Event()

    def slow(pair_id=None) -> str:
        release.wait(5)
        raise PairError("unreadable_save", "Can't read that save file.")

    chars.sync_my_build = slow
    page = page_of(qtbot, chars)
    page.editor.sync_button.click()
    page.edit(2)
    release.set()
    settle(qtbot)
    assert "save file" not in page.editor.message.full_text()
    assert page.editor.isEnabled()


# -- 8: focus survives a write ---------------------------------------------------------------------


@pytest.mark.parametrize("action", ["save", "sync", "use", "delete", "delete_last"])
def test_focus_is_kept_after_a_write(qtbot, chars, monkeypatch, action):
    changed_pair(chars)
    if action != "delete_last":
        chars.pairs.append(make_pair(2, "Vesper", active=False, build=source()))
    page = page_of(qtbot, chars)
    page.activateWindow()
    assert QTest.qWaitForWindowActive(page)
    monkeypatch.setattr(type(page), "_confirm_delete", lambda self, pair: True)
    ed = page.editor
    if action == "save":
        ed.build.segments.buttons[None].click()
        button = ed.save_button
    elif action == "use":
        page.list.setCurrentRow(1)
        button = ed.use_button
    else:
        button = ed.sync_button if action == "sync" else ed.delete_button
    button.setFocus()
    assert page.focusWidget() is button
    button.click()
    settle(qtbot)
    expected = page.add_button if action == "delete_last" else page.list
    assert page.focusWidget() is expected  # the window's own focus, active or not


# -- 9: the walk keeps the page clear --------------------------------------------------------------


def test_offence_and_mismatch_stay_hidden_during_the_walk(qtbot, chars):
    w = window_of(qtbot, chars)
    view = w.character
    view.start_capture()
    w.refresh(live(level=46))
    assert not view.stats.ledger.offence.isVisibleTo(view)
    use(chars, 0, "other_character", "Stranger")
    w.refresh(live(level=47))
    assert view.capturing
    assert not view.mismatch.isVisibleTo(view)
    view.end_capture()
    assert view.mismatch.isVisibleTo(view)


# -- 10: a cleared prefill stays cleared -----------------------------------------------------------


def test_a_cleared_prefill_stays_cleared(qtbot, chars):
    page = page_of(qtbot, chars)
    page.new_pair("Stranger")
    page.editor.character.setEditText("")
    page.reload()
    settle(qtbot)
    assert page.editor.character.currentText() == ""


# -- 11: the link error fits -----------------------------------------------------------------------


def test_link_error_fits_the_small_window(qtbot, services):
    services.pairs, services.state = [], PairState("none_saved", None, None, ())
    services.pair_error = PobCodeError(LINK_MESSAGE)
    w = window_of(qtbot, services)
    w.resize(960, 640)
    w.show_pairs()
    settle(qtbot)
    page = w.settings.pairs
    page.new_pair("Newbie")
    ed = page.editor
    ed.build.segments.buttons["code"].click()
    ed.build.paste.setPlainText("https://pobb.in/abc")
    ed.save_button.click()
    settle(qtbot)
    msg = ed.message
    assert "links" in msg.full_text().lower()
    assert msg.text() == msg.full_text()
    assert msg.fontMetrics().horizontalAdvance(msg.text()) <= msg.contentsRect().width()
    assert LINK_MESSAGE in msg.toolTip()


# -- coverage lost with test_my_build.py -----------------------------------------------------------


def test_a_bad_guide_paste_keeps_the_text(qtbot, services):
    services.pairs = [make_pair(build=source())]
    services.pair_error = PobCodeError("That doesn't look like a PoB code.")
    page = page_of(qtbot, services)
    page.activateWindow()
    assert QTest.qWaitForWindowActive(page)
    ed = page.editor
    ed.guide.segments.buttons["code"].click()
    ed.guide.paste.setPlainText("nonsense")
    ed.save_button.click()
    settle(qtbot)
    assert "That doesn't look like a PoB code." in ed.message.full_text()
    assert ed.guide.paste.toPlainText() == "nonsense"
    assert QApplication.focusWidget() is ed.guide.paste


@pytest.mark.parametrize("error", [None, RuntimeError("db locked")])
def test_character_page_sync(qtbot, chars, error):
    changed_pair(chars)
    calls: list[object] = []

    def sync(pair_id=None) -> str:
        calls.append(pair_id)
        if error:
            raise error
        return "updated"

    chars.sync_my_build = sync
    w = window_of(qtbot, chars)
    view = w.character
    view.set_engine(FakeEngineStatus(state="ready", active_version="0.9"))
    view.stats.foot_sync.click()
    settle(qtbot)
    assert calls == [None]
    expected = UNEXPECTED if error else SYNC_MESSAGES["updated"]
    assert view.stats.line.full_text() == expected


def test_no_pob_saves_leaves_only_browse(qtbot, services):
    services.pairs, services.state = [], PairState("none_saved", None, None, ())
    services.build_sources = []
    page = page_of(qtbot, services)
    page.new_pair()
    combo = page.editor.build.combo
    assert [combo.itemText(i) for i in range(combo.count())] == [BROWSE]
    assert combo.currentIndex() == -1
    assert not page.editor.save_button.isEnabled()
    assert Path  # (paths only come from Browse)
