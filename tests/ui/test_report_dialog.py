from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QThreadPool, QUrl
from PySide6.QtWidgets import QApplication
from test_loot import NEW, LootServices, card, make, old_verdict

from poecoach.core.pairs import PairError
from poecoach.ui import report
from poecoach.ui.report import NOT_SAVED


@pytest.fixture(autouse=True)
def copied(monkeypatch):
    """What was put on the clipboard: never the real one."""
    files: list[str] = []
    monkeypatch.setattr(report.win32, "copy_file", lambda path, _hwnd: files.append(path) or True)
    return files


def opened(qtbot, services):
    page = make(qtbot, services)
    page.wrong.click()
    return page, page.report


def saved(dialog) -> None:
    dialog.save.click()
    QThreadPool.globalInstance().waitForDone(2000)
    QApplication.processEvents()


def test_three_clicks_from_the_answer_to_a_file_ready_to_paste(qtbot, monkeypatch, copied):
    services = LootServices(card())
    _page, d = opened(qtbot, services)
    assert "Better" in d.said.text() and not d.save.isEnabled()
    d.choices["worse"].click()
    d.why.setText("less life")
    saved(d)
    assert services.reports == [(NEW, "worse", "less life", 7)]
    assert [Path(path).name for path in copied] == ["poe-coach-report-1.txt"]
    assert "Ctrl+V" in d.status.text() and not d.save.isVisible() and not d.question.isVisible()
    shown = []
    monkeypatch.setattr(report.QDesktopServices, "openUrl", shown.append)
    d.show_file.click()
    assert shown == [QUrl.fromLocalFile("C:/Users/x/Downloads")]


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (PairError("stale_card", "That item was checked for another character."), "another char"),
        (OSError("disk full: C:/Users/x"), NOT_SAVED),
    ],
)
def test_a_failure_is_said_and_can_be_tried_again(qtbot, error, text):
    services = LootServices(card())
    services.report_error = error
    _page, d = opened(qtbot, services)
    d.choices["same"].click()
    saved(d)
    assert text in d.status.text() and "Users" not in d.status.text()
    assert d.save.isEnabled() and d.path is None


def test_with_the_clipboard_in_use_it_says_what_to_do(qtbot, monkeypatch):
    monkeypatch.setattr(report.win32, "copy_file", lambda *_: False)
    _page, d = opened(qtbot, LootServices(card()))
    d.choices["worse"].click()
    saved(d)
    assert "Drag it" in d.status.text() and "Ctrl+V" not in d.status.text()


def test_closed_while_saving_it_leaves_the_clipboard_alone(qtbot, copied):
    _page, d = opened(qtbot, LootServices(card()))
    d.choices["worse"].click()
    d.save.click()
    d.close()
    QThreadPool.globalInstance().waitForDone(2000)
    QApplication.processEvents()
    assert not copied


def test_enter_in_the_field_saves(qtbot):
    services = LootServices(card())
    _page, d = opened(qtbot, services)
    qtbot.keyClick(d.why, Qt.Key.Key_Return)
    assert not services.reports  # nothing chosen yet
    d.choices["unsure"].click()
    qtbot.keyClick(d.why, Qt.Key.Key_Return)
    QThreadPool.globalInstance().waitForDone(2000)
    assert [r[1] for r in services.reports] == ["unsure"]


def test_an_answer_of_an_older_version_is_not_reported(qtbot):
    page = make(qtbot, LootServices(card(verdict=old_verdict())))
    assert not page.wrong.isVisible()


def test_it_keeps_its_item_when_another_is_chosen(qtbot):
    other = NEW.replace("Gale", "Doom")
    services = LootServices(card(), card(2, text=other, item_name="Doom Loop"))
    page, d = opened(qtbot, services)
    page._on_current(services.page.cards[1])
    d.choices["worse"].click()
    saved(d)
    assert services.reports[0][0] == NEW
