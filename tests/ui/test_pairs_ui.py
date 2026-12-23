"""Settings → Pairs and the Character-page picker: only the user's choice switches the pair."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FakeServices, make_pair, source
from PySide6.QtCore import Qt, QThreadPool, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from test_character import live

from poecoach.core.models import SnapshotRef
from poecoach.core.pairs import DetectedCharacter, PairState, SourceInfo
from poecoach.core.services import PairError, PobCodeError, Setup
from poecoach.ui.main_window import MainWindow
from poecoach.ui.pairs_page import (
    NO_BUILD,
    SAVE_CHANGED,
    SAVE_MISSING,
    SYNC_MESSAGES,
    UNEXPECTED,
    WORKING,
    PairsPage,
    describe_build,
)
from poecoach.ui.picker import MIS_ACTION


def two_pairs(services: FakeServices) -> None:
    services.pairs = [
        make_pair(1, "TestChar", build=source(label="Lich build")),
        make_pair(2, "Vesper", active=False, build=source(label="Titan build"), class_="Titan"),
    ]
    services.state = PairState("ok", services.pairs[0], None, ())


@pytest.fixture
def window(qtbot, services) -> MainWindow:
    two_pairs(services)
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.resize(1180, 760)
    w.show()
    w.refresh(live())
    qtbot.waitUntil(lambda: len(w.character._pair_list) == 2)
    qtbot.waitUntil(lambda: w.settings.pairs.list.count() == 2)
    return w


def page_of(qtbot, services) -> PairsPage:
    p = PairsPage(services)
    qtbot.addWidget(p)
    p.show()
    qtbot.waitUntil(lambda: len(p._pairs) == len(services.pairs) and p._loaded_sel != "unset")
    QThreadPool.globalInstance().waitForDone()
    QApplication.processEvents()
    return p


def writes(services) -> list[str]:
    return [c[0] for c in services.calls]


def test_describe_build():
    assert describe_build(None) == NO_BUILD
    ref = SnapshotRef(source="save", name="Witch", level_at=42)
    assert describe_build(ref) == "Witch · Level 42 · from a PoB2 save"


# -- switching ----------------------------------------------------------------------------------


def test_only_a_choice_switches(qtbot, window, services):
    page = window.settings.pairs
    page.list.setCurrentRow(1)  # looking at a pair changes nothing
    window.refresh(live(character="TestChar", level=46))
    assert writes(services) == []
    assert page.editor.use_button.isVisibleTo(page)
    page.editor.use_button.click()
    qtbot.waitUntil(lambda: ("activate_pair", 2) in services.calls)
    qtbot.waitUntil(lambda: page.editor.active_label.isVisibleTo(page))


def open_menu(qtbot, window, key: Qt.Key | None = None):
    plate = window.character.plate
    plate.setFocus(Qt.FocusReason.TabFocusReason)
    if key is None:
        plate.click()
    else:
        QTest.keyClick(plate, key)
    menu = window.character.pair_menu
    qtbot.waitUntil(menu.isVisible)
    return menu


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Space])
def test_picker_by_keyboard(qtbot, window, services, key):
    menu = open_menu(qtbot, window, key)
    assert menu.accessibleName() == "Pairs"
    assert menu.activeAction().data() == 1  # opens on the chosen pair
    QTest.keyClick(menu, Qt.Key.Key_Down)
    assert menu.activeAction().data() == 2
    QTest.keyClick(menu, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: ("activate_pair", 2) in services.calls)


def test_picker_escape_and_reselecting_write_nothing(qtbot, window, services):
    QTest.keyClick(open_menu(qtbot, window), Qt.Key.Key_Escape)
    menu = open_menu(qtbot, window)
    QTest.keyClick(menu, Qt.Key.Key_Return)  # the pair already chosen
    assert services.calls == []


def test_plate_is_a_named_tab_stop(window):
    plate = window.character.plate
    assert plate.focusPolicy() & Qt.FocusPolicy.TabFocus
    assert plate.accessibleName() == "Pair: TestChar, Lich, level 45. Change pair"


def test_edit_pairs_opens_settings(qtbot, window):
    menu = open_menu(qtbot, window)
    edit = menu.actions()[-1]
    assert edit.data() is None
    edit.trigger()
    assert window.tabs.currentWidget() is window.settings
    assert window.focusWidget() is window.settings.pairs.list


# -- another character in the log ---------------------------------------------------------------


def test_new_character_shows_the_line_and_stays(qtbot, window, services):
    view = window.character
    services.state = PairState("other_character", services.pairs[0], "Stranger", ())
    window.refresh(live())
    assert view.mismatch.isVisibleTo(view)
    assert view.mismatch.text.full_text() == "! In game: Stranger"
    assert view.name.text() == "TestChar"
    assert view.mismatch.button.text() == MIS_ACTION
    assert view.mismatch.button.accessibleName() == "I'm on the chosen character, TestChar"
    assert not view.copy_gear.isEnabled()
    view.start_capture()
    assert view.capturing is False
    assert services.calls == []  # the log alone never switches
    menu = open_menu(qtbot, window)
    assert "Add Stranger…" in [a.text() for a in menu.actions()]
    menu.close()
    view.mismatch.button.click()
    qtbot.waitUntil(lambda: not view.mismatch.isVisibleTo(view))
    assert writes(services) == ["confirm_playing"]
    assert view.copy_gear.isEnabled()


def test_add_from_menu_prefills_the_character(qtbot, window, services):
    services.state = PairState("other_character", services.pairs[0], "Stranger", ())
    window.refresh(live())
    menu = open_menu(qtbot, window)
    next(a for a in menu.actions() if a.data() == "Stranger").trigger()
    editor = window.settings.pairs.editor
    assert window.tabs.currentWidget() is window.settings
    assert editor.character.currentText() == "Stranger"


@pytest.mark.parametrize(
    ("status", "title", "sub"),
    [
        ("none_saved", "No character yet", "Choose one below"),
        ("none_active", "Choose a pair", None),
    ],
)
def test_no_pair_chosen(qtbot, services, status, title, sub):
    services.pairs = [] if status == "none_saved" else [make_pair(active=False)]
    services.state = PairState(status, None, None, ())
    services.asks = Setup("who")
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.show()
    w.refresh(live())
    view = w.character
    assert view.name.text() == title
    assert view.ask.isVisible() is (status == "none_saved")
    qtbot.waitUntil(lambda: view.sub.text() == (sub or "1 saved"))
    assert view.stats.hero.dps.value == "–" and not view.doll.isEnabled()
    assert not view.rail.isVisibleTo(view)
    view.plate.click()
    if status == "none_saved":
        assert w.tabs.currentWidget() is w.character and view.ask.name.hasFocus()
    else:
        qtbot.waitUntil(view.pair_menu.isVisible)
        view.pair_menu.close()
    assert services.calls == []


# -- adding, editing, deleting, syncing ---------------------------------------------------------


@pytest.mark.parametrize("first", [True, False])
def test_add_a_pair_becomes_active_only_when_first(qtbot, services, first):
    if first:
        services.pairs, services.state = [], PairState("none_saved", None, None, ())
    services.detected = [DetectedCharacter("Newbie", "Witch", 3, None, True, False)]
    services.build_sources = [SourceInfo("save", "A", Path("C:/pob/a.xml"), None, None, None)]
    page = page_of(qtbot, services)
    page.new_pair()
    ed = page.editor
    assert ed.character.currentText() == ""  # nothing is preselected
    assert not ed.save_button.isEnabled()
    qtbot.waitUntil(lambda: ed.character.count() == 1)
    ed.character.setEditText("Newbie")
    ed.build.combo.setCurrentIndex(0)
    ed.build.combo.activated.emit(0)
    ed.save_button.click()
    qtbot.waitUntil(lambda: "create_pair" in writes(services))
    _, name, build, guide, activate = services.calls[-1]
    assert (name, build.kind, build.path, guide) == ("Newbie", "save", Path("C:/pob/a.xml"), None)
    assert activate is first


def test_edit_saves_both_sources_at_once(qtbot, services):
    services.pairs = [make_pair(build=source(label="Lich build"))]
    page = page_of(qtbot, services)
    ed = page.editor
    assert not ed.save_button.isVisibleTo(page)
    ed.guide.segments.buttons["code"].click()
    ed.guide.paste.setPlainText("eNrt-guide")
    ed.save_button.click()
    qtbot.waitUntil(lambda: "set_pair_sources" in writes(services))
    _, pair_id, build, guide = services.calls[-1]
    assert pair_id == 1
    assert build.path == Path("C:/pob/Lich build.xml")  # the current choice is passed to keep it
    assert guide.code == "eNrt-guide"


def test_cancel_writes_nothing(qtbot, services):
    services.pairs = [make_pair(build=source())]
    page = page_of(qtbot, services)
    page.editor.build.segments.buttons[None].click()
    page.editor.cancel_button.click()
    assert page.editor.build.segments.buttons["save"].isChecked()
    assert services.calls == []


@pytest.mark.parametrize(
    "error",
    [
        PairError("bad_source", "Choose a file or paste a code."),
        PobCodeError("That doesn't look like a PoB code."),
    ],
)
def test_errors_show_inline_and_keep_the_text(qtbot, services, error):
    services.pairs, services.state = [], PairState("none_saved", None, None, ())
    services.pair_error = error
    page = page_of(qtbot, services)
    page.new_pair()
    ed = page.editor
    ed.character.setEditText("Newbie")
    ed.build.segments.buttons["code"].click()
    ed.build.paste.setPlainText("https://pobb.in/abc")
    ed.save_button.click()
    qtbot.waitUntil(lambda: ed.message.full_text() == f"✕ {error}")
    assert ed.build.paste.toPlainText() == "https://pobb.in/abc"
    assert ed.isEnabled()


def test_delete_needs_confirmation(qtbot, services, monkeypatch):
    services.pairs = [make_pair()]
    page = page_of(qtbot, services)
    monkeypatch.setattr(PairsPage, "_confirm_delete", lambda self, pair: False)
    page.editor.delete_button.click()
    assert services.calls == []
    monkeypatch.setattr(PairsPage, "_confirm_delete", lambda self, pair: True)
    page.editor.delete_button.click()
    qtbot.waitUntil(lambda: ("delete_pair", 1) in services.calls)
    qtbot.waitUntil(lambda: page.list.item(0).text() == "No pairs yet")


def test_delete_dialog_defaults_to_cancel(qtbot, services):
    page = page_of(qtbot, services)
    box = page.delete_dialog(services.pairs[0])
    seen: list[bool] = []

    def press() -> None:
        seen.append(box.cancel_button.isDefault() and not box.delete_button.isDefault())
        QTest.keyClick(box, Qt.Key.Key_Escape)

    QTimer.singleShot(0, press)
    assert box.exec() == QDialog.DialogCode.Rejected
    assert seen == [True]


def changed_pair(services, state: str = "changed"):
    services.pairs = [make_pair(build=source(state=state))]
    services.state = PairState("ok", services.pairs[0], None, ())


@pytest.mark.parametrize("result", ["updated", "unchanged", "none"])
def test_sync_a_changed_save(qtbot, services, result):
    changed_pair(services)
    services.sync_result = result
    page = page_of(qtbot, services)
    ed = page.editor
    assert ed.message.full_text() == SAVE_CHANGED
    ed.sync_button.click()
    qtbot.waitUntil(lambda: ed.message.full_text() == SYNC_MESSAGES[result])
    assert services.calls == [("sync_my_build", 1)]


def test_sync_runs_off_the_ui_thread(qtbot, services):
    changed_pair(services)
    release, seen = threading.Event(), []

    def slow(pair_id=None) -> str:
        seen.append(threading.get_ident())
        release.wait(5)
        raise RuntimeError("db locked")

    services.sync_my_build = slow
    page = page_of(qtbot, services)
    page.editor.sync_button.click()
    assert page.editor.message.full_text() == WORKING
    assert not page.editor.isEnabled() and not page.add_button.isEnabled()
    release.set()
    qtbot.waitUntil(lambda: page.editor.message.full_text() == UNEXPECTED)
    assert page.editor.isEnabled()
    assert seen[0] != threading.get_ident()


def test_missing_save_is_marked_everywhere(qtbot, services):
    changed_pair(services, "missing")
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.show()
    w.refresh(live())
    view, page = w.character, w.settings.pairs
    qtbot.waitUntil(lambda: page.list.count() == 1 and len(view._pair_list) == 1)
    assert page.editor.message.full_text() == SAVE_MISSING
    assert "save file missing" in page.list.item(0).data(Qt.ItemDataRole.AccessibleTextRole)
    assert view.stats.line.full_text() == "! PoB save missing"
    view.stats.fix_button.click()
    assert w.tabs.currentWidget() is w.settings


def test_foot_sync_for_a_changed_save(qtbot, services):
    changed_pair(services)
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.show()
    w.refresh(live())
    view = w.character
    assert view.stats.foot_sync.isVisibleTo(view)
    view.stats.foot_sync.click()
    qtbot.waitUntil(view.stats.foot_sync.isEnabled)


def test_stored_code_and_browsed_save_are_listed(qtbot, services, monkeypatch):
    services.build_sources = [SourceInfo("code", "Lich · Spark", None, 7, 75, None)]
    services.pairs = [make_pair(build=replace(source("code", "Lich · Spark"), snapshot_id=7))]
    page = page_of(qtbot, services)
    combo = page.editor.build.combo
    qtbot.waitUntil(lambda: combo.currentText() == "Lich · Spark · Level 75")
    page.editor.build.segments.buttons["save"].click()
    monkeypatch.setattr(page.editor.build, "_browse", lambda: Path("D:/b/mine.xml"))
    browse = combo.findData("browse")
    combo.setCurrentIndex(browse)
    combo.activated.emit(browse)
    assert combo.currentText() == "mine"


def test_answering_the_remade_question_redraws_the_window(qtbot, window, services):
    services.state = replace(services.state, remade=True)
    window.refresh(live())
    view = window.character
    assert view.remade.isVisibleTo(view)
    seen = services.page_refreshes
    view.remade.keep_button.click()
    qtbot.waitUntil(lambda: not view.remade.isVisibleTo(view))
    assert ("answer_remade", False, None) in services.calls
    qtbot.waitUntil(lambda: services.page_refreshes > seen)  # Loot redraws from the page data
