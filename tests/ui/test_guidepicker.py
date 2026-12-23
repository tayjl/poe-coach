"""The guide picker: what it lists, what one click does, and that it asks before replacing."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import make_pair
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QThreadPool, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QWidget

from poecoach.core.pairs import PairState
from poecoach.core.services import (
    GuideDownload,
    KnownGuide,
    PairError,
    PobCodeError,
    SourceChoice,
)
from poecoach.ui import guidepicker
from poecoach.ui.guidepicker import NOTHING_COPIED, GuidePicker, guide_files
from poecoach.ui.main_window import MainWindow
from poecoach.ui.widgets import ElidedLabel

ZIP = Path("C:/Users/x/Downloads/guide.zip")


def at(hours: float = 0) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


def waiting(title="[1.0] Fake Contagion Lich", state="new", path=ZIP, **kw) -> GuideDownload:
    there = kw.pop("there", (6, title))
    given = dict(there=there[0], there_titles=there[1:]) if state == "older_there" else {}
    given |= {k: kw[k] for k in ("replaces", "whole") if k in kw}
    return GuideDownload((path,), title, "Fake", 6, at(), state, **{"replaces": 6} | given)


def known(title="[1.0] Fake Cyclone", used=False, name="a", stages=6) -> KnownGuide:
    choice = SourceChoice("planner", path=Path(f"C:/bp/{name}.build"))
    return KnownGuide(title, "Fake", stages, at(30), choice, used)


def drop_event(kind, path=ZIP):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path))])
    copy, left = Qt.DropAction.CopyAction, Qt.MouseButton.LeftButton
    none = Qt.KeyboardModifier.NoModifier
    if kind is QDragEnterEvent:
        event = kind(QPoint(5, 5), copy, data, left, none)
    else:
        event = kind(QPointF(5, 5), copy, data, left, none)
    event.ignore()
    return event, data


@pytest.fixture
def window(qtbot, services):
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.show()
    yield w
    if w._picker is not None:
        w._picker.reject()
    QThreadPool.globalInstance().waitForDone()
    w.shutdown()


@pytest.fixture
def picker(qtbot, window):
    def make(**kw) -> GuidePicker:
        window.choose_guide(**kw)
        p = window._picker
        settle(qtbot, p)
        return p

    return make


def settle(qtbot, p):
    qtbot.waitUntil(lambda: p.message.full_text() not in ("Working", "Reading"))
    # Qt shows widgets added to a visible window a moment later
    qtbot.waitUntil(lambda: bool(p.lines.count()) and all(r.isVisible() for r in p.rows))


def titles(p) -> list[tuple[str, str]]:
    return [(r.title.full_text(), r.button.text() if r.button.isVisible() else "") for r in p.rows]


def test_downloads_come_first_and_the_one_in_use_has_no_button(services, picker):
    services.downloads = (waiting(), waiting("Old news", state="added"))
    services.guides = (known(used=True), known("Other", name="b"))
    p = picker()
    assert titles(p) == [("[1.0] Fake Contagion Lich", "Use"), ("[1.0] Fake Cyclone", ""),
                         ("Other", "Use")]  # fmt: skip
    assert p.rows[0].line.full_text() == "Fake · 6 stages · just now"
    assert p.rows[1].used.isVisible() and not p.rows[2].used.isVisible()
    assert p.rows[0].button.accessibleName() == "Use [1.0] Fake Contagion Lich"


def test_one_click_follows_a_download(qtbot, services, window, picker):
    services.downloads = (waiting(),)
    p = picker()
    before = services.page_refreshes
    with qtbot.waitSignal(p.chosen):
        p.rows[0].button.click()
    assert services.calls == [("add_guide", (ZIP,), False, 1)]
    assert window._picker is None  # done: it closed itself
    qtbot.waitUntil(lambda: services.page_refreshes > before)


def test_an_older_copy_is_replaced_only_after_a_yes(qtbot, services, picker):
    services.downloads = (waiting(state="older_there"),)
    p = picker()
    row = p.rows[0]
    assert row.button.text() == "Update"
    row.button.click()
    asked = "Replace your 6 stages with these 6? The old files are kept."
    assert services.calls == [] and row.line.full_text() == asked
    assert (row.button.text(), row.cancel.isVisible()) == ("Replace", True)
    row.cancel.click()
    assert (row.button.text(), row.cancel.isVisible()) == ("Update", False)
    row.button.click()
    p.reload()  # coming back to the window must not turn the question into a yes or a no
    qtbot.waitUntil(lambda: p.rows[0] is not row)
    assert p.rows[0].button.text() == "Replace"
    with qtbot.waitSignal(p.chosen):
        p.rows[0].button.click()
    assert services.calls == [("add_guide", (ZIP,), True, 1)]


@pytest.mark.parametrize(
    ("kw", "said"),
    [
        (dict(whole=False, replaces=1), "Replace 1 of your 6 stages?"),
        (dict(there=(1, "One"), replaces=1), 'Replace 1 stage of "One"?'),
        (dict(there=(9, "One", "Two")), 'Replace 6 stages of "One" and "Two"?'),
        (dict(there=(8, "[1.0] Fake Contagion")), "Replace your 8 stages with these 6?"),
    ],
)
def test_the_question_says_what_goes(services, picker, kw, said):
    services.downloads = (waiting(state="older_there", **kw),)
    row = picker().rows[0]
    row.button.click()
    assert row.line.full_text() == f"{said} The old files are kept."


def test_it_is_for_the_character_it_names(qtbot, services, window, picker):
    services.downloads = (waiting(),)
    first = picker()
    assert first.who.text() == "for TestChar"
    closed = []
    first.finished.connect(closed.append)
    other = make_pair(2, "Other")
    services.pairs.append(other)
    services.state = PairState("ok", other, None, ())  # chosen in the overlay meanwhile
    p = picker()
    assert p is not first and p.who.text() == "for Other" and closed
    with qtbot.waitSignal(p.chosen):
        p.rows[0].button.click()
    assert services.calls == [("add_guide", (ZIP,), False, 2)]


def test_it_stays_until_a_write_is_done(qtbot, services, window, picker):
    services.downloads = (waiting(),)
    p = picker()
    hold = threading.Event()
    real = services.add_guide
    services.add_guide = lambda *a, **kw: (hold.wait(10), real(*a, **kw))[1]
    p.rows[0].button.click()
    p.reject()
    assert window._picker is p and not p.close_button.isEnabled()
    with qtbot.waitSignal(p.chosen):
        hold.set()
    assert window._picker is None


def test_quitting_closes_it_even_while_it_writes(qtbot, services, window, picker):
    services.downloads = (waiting(),)
    hold = threading.Event()
    services.add_guide = lambda *a, **kw: hold.wait(10)
    picker().rows[0].button.click()
    window.shutdown()
    assert window._picker is None
    hold.set()
    QThreadPool.globalInstance().waitForDone(5000)
    qtbot.wait(20)  # its result comes to a window that is gone


def test_a_new_guide_drops_the_cards_judged_by_the_old_one(qtbot, services, window, picker):
    services.downloads = (waiting(),)
    p = picker()
    with qtbot.waitSignal(window.stage_set):
        p.rows[0].button.click()


def test_a_known_guide_and_a_code(qtbot, services, window, picker, qapp):
    services.guides = (known(),)
    p = picker()
    with qtbot.waitSignal(p.chosen):
        p.rows[0].button.click()
    assert services.calls == [("set_pair_guide", 1, services.guides[0].choice)]
    p = picker()
    qapp.clipboard().setText("eNabc")
    with qtbot.waitSignal(p.chosen):
        p.code_button.click()
    assert services.calls[-1] == ("set_pair_guide", 1, SourceChoice("code", code="eNabc"))


def test_problems_are_said_and_it_stays_open(qtbot, services, window, picker, qapp):
    p = picker()
    assert not p.rows
    qapp.clipboard().clear()
    p.code_button.click()
    assert p.message.full_text() == NOTHING_COPIED and services.calls == []
    qapp.clipboard().setText("hello")
    services.pair_error = PobCodeError("That isn't a PoB code.")
    p.code_button.click()
    qtbot.waitUntil(lambda: p.message.full_text() == "That isn't a PoB code.")
    assert window._picker is p and p.code_button.isEnabled()


def test_a_dropped_zip_is_offered_first(qtbot, services, window):
    services.downloads = (waiting(), waiting("Other", path=Path("C:/o.zip")))
    services.described = waiting()
    event, _data = drop_event(QDragEnterEvent)
    window.dragEnterEvent(event)
    assert event.isAccepted()
    event, _data = drop_event(QDropEvent)
    window.dropEvent(event)
    p = window._picker
    settle(qtbot, p)
    assert [t for t, _ in titles(p)] == ["[1.0] Fake Contagion Lich", "Other"]  # once, not twice
    assert services.calls == []  # nothing is added without a click
    services.described = PairError("bad_guide", "No build guide in there.")
    event, _data = drop_event(QDropEvent, "C:/photos.zip")
    p.dropEvent(event)
    qtbot.waitUntil(lambda: p.message.full_text() == "No build guide in there.")


def test_only_guide_files_can_be_dropped(window):
    event, _data = drop_event(QDragEnterEvent, "C:/a.png")
    window.dragEnterEvent(event)
    assert not event.isAccepted()
    assert guide_files(QMimeData()) == []


def test_without_a_character_a_dropped_guide_is_only_added(qtbot, services, window):
    services.pairs, services.state = [], PairState("none_saved", None, None, ())
    window.choose_guide()
    assert window._picker is None and window.tabs.currentWidget() is window.character
    services.described = waiting()
    services.guides = (known(),)
    window.choose_guide(files=[ZIP])
    p = window._picker
    settle(qtbot, p)
    assert titles(p) == [("[1.0] Fake Contagion Lich", "Add"), ("[1.0] Fake Cyclone", "")]
    assert not p.code_button.isVisible()
    p.rows[0].button.click()
    qtbot.waitUntil(lambda: p.message.full_text() == "\u2713 Added Fake Guide")
    assert services.calls == [("add_guide", (ZIP,), False, None)] and window._picker is p


def test_coming_back_from_the_browser_finds_the_new_zip(qtbot, services, picker, monkeypatch):
    opened = []
    monkeypatch.setattr(guidepicker.QDesktopServices, "openUrl", lambda u: opened.append(u.host()))
    p = picker()
    for button in p.sites:
        button.click()
    assert opened == ["mobalytics.gg", "maxroll.gg"]
    services.downloads = (waiting(),)
    monkeypatch.setattr(p, "isActiveWindow", lambda: True)
    p.changeEvent(QEvent(QEvent.Type.ActivationChange))
    qtbot.waitUntil(lambda: len(p.rows) == 1)


def test_a_guide_that_got_there_meanwhile_is_not_replaced(qtbot, services, picker):
    services.downloads = (waiting(),)
    p = picker()
    services.downloads = (waiting(state="older_there"),)
    services.pair_error = PairError("guide_there", "You have an older copy of this guide.")
    p.rows[0].button.click()
    qtbot.waitUntil(lambda: p.rows[0].button.text() == "Update")
    assert "Update" in p.message.full_text()


def test_the_list_is_as_high_as_its_rows(services, picker):
    services.downloads = (waiting(),)
    services.guides = (known(), known("Other", name="b"))
    p = picker()
    assert p.area.verticalScrollBar().maximum() == 0
    assert p.area.height() >= 3 * guidepicker.ROW_H


def test_long_lists_and_names_fit(qtbot, services, picker):
    long = "A very long guide title that goes on and on, with a class, a league and a version " * 2
    services.downloads = tuple(waiting(long, path=Path(f"C:/{i}.zip")) for i in range(5))
    services.guides = tuple(known(long, name=str(i)) for i in range(9))
    p = picker()
    assert p.width() == guidepicker.WIDTH and p.height() <= 640
    assert p.inner.width() <= p.area.viewport().width()
    for row in p.rows:
        assert row.title.width() > 200 and row.button.geometry().right() < row.width()
    for w in p.findChildren(QWidget):
        if w.isVisible() and hasattr(w, "text") and w.text() and not isinstance(w, ElidedLabel):
            if not p.inner.isAncestorOf(w):
                assert w.width() >= w.minimumSizeHint().width(), w.text()
