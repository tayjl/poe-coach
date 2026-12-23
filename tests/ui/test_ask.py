"""The Ask page with a fake backend and a real, temporary database. Nothing is sent anywhere."""

import sqlite3
import threading
import time

import pytest
from conftest import FakeServices, make_pair
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from poecoach.ai import AiError, Chunk, ask, registry
from poecoach.ai.brief import MAX_QUESTION, CoachBrief, Fact
from poecoach.ai.resolve import NONE_TEXT, Resolution
from poecoach.core.pairs import PairState
from poecoach.storage import db
from poecoach.ui import ask as page_module
from poecoach.ui.ask import AskPage

CLAUDE = next(p for p in registry.BUILT_IN if p.name == "claude")
READY = Resolution(CLAUDE, "path", "Using Claude Code: it is installed.")
BRIEF = CoachBrief((Fact("gap.fire", {"now": 40}), Fact("character", {"level": 45})))


class AskServices(FakeServices):
    pair_gen = 1

    def __init__(self, conn):
        super().__init__()
        self._conn, self._lock = conn, threading.RLock()

    def run_db(self, work):
        with self._lock:
            return work(self._conn)

    def switch(self, name):
        self.pair_gen += 1
        self.state = PairState("ok", make_pair(2, name), None, ())


class Backend:
    """Stands in for ai.ask.ask: the test hands out the pieces."""

    def __init__(self):
        self.asked, self.chunks = [], []
        self.ready = threading.Condition()
        self.stubborn = False

    def say(self, *chunks):
        with self.ready:
            self.chunks += [Chunk("text", c) if isinstance(c, str) else c for c in chunks]
            self.ready.notify()

    def __call__(self, brief, question, profile, cancel):
        self.asked.append((question, brief, profile.name))
        while True:
            with self.ready:
                self.ready.wait_for(lambda: self.chunks, 0.02)
                chunk = self.chunks.pop(0) if self.chunks else None
            if cancel.is_set() and not self.stubborn:
                chunk = Chunk("cancelled", "Stopped.", "cancelled")
            if chunk is None:
                continue
            yield chunk
            if chunk.kind != "text":
                return


@pytest.fixture
def services(tmp_path):
    conn = db.open(tmp_path / "coach.db")
    db.migrate(conn)
    yield AskServices(conn)
    conn.close()


@pytest.fixture
def backend(monkeypatch):
    fake = Backend()
    monkeypatch.setattr(page_module, "resolve", lambda *a: fake.found)
    monkeypatch.setattr(page_module.registry, "load", lambda: None)
    monkeypatch.setattr(page_module, "build_brief", lambda services: BRIEF)
    monkeypatch.setattr(page_module.ask, "ask", fake)
    fake.found = READY
    return fake


@pytest.fixture
def page(qtbot, services, backend):
    made = AskPage(services)
    qtbot.addWidget(made)
    made.resize(1180, 716)
    made.show()
    qtbot.waitUntil(lambda: made._found is not None and made.list.count() == 1)
    yield made
    backend.stubborn = False
    made.shutdown()
    if made._thread:
        made._thread.join(5)


def finished(page):
    return lambda: not page.busy


def rows(page):
    found = [page.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(page.list.count())]
    return [t for t in found if t is not None]


def say_all(qtbot, page, backend, question, *chunks):
    before = len(rows(page))
    page.submit(question)
    backend.say(*chunks)
    qtbot.waitUntil(finished(page))
    qtbot.waitUntil(lambda: len(rows(page)) == before + 1)


def test_the_start_page(page):
    assert page.home.isVisible() and not page.answer.isVisible()
    assert len([b for b in page.suggestions if b.isVisible()]) == 4
    assert "wrong" in page.caution.text() and page.caution.isVisible()
    assert page.who.full_text() == "Claude Code answers about TestChar"


def test_streams_then_saves(qtbot, page, backend, services):
    page.box.setPlainText("Fix first?")
    qtbot.keyClick(page.box, Qt.Key.Key_Return)
    assert page.busy and page.ask_button.text() == "Stop"
    assert page.box.toPlainText() == ""
    backend.say("Fire ")
    qtbot.waitUntil(lambda: "Fire " in page.view.toPlainText())
    assert page.status.text() == "Answering…"
    backend.say("first [gap.fire].", Chunk("done"))
    qtbot.waitUntil(finished(page))
    assert page.view.toPlainText() == "Fix first?\n\nFire first [gap.fire]."
    assert page.status.text() == "✓ Done" and page.ask_button.text() == "Ask"
    assert page.about.full_text() == "TestChar · Claude Code · Sent: question, 2 facts"
    assert backend.asked == [("Fix first?", BRIEF, "claude")]
    qtbot.waitUntil(lambda: len(rows(page)) == 1 and rows(page)[0].whole)
    (thread,) = services.run_db(ask.threads)
    assert (thread.title, thread.character) == ("Fix first?", "TestChar")
    question, answer = services.run_db(lambda c: ask.messages(c, thread.id))
    assert (question.role, answer.content) == ("user", "Fire first [gap.fire].")
    assert (answer.backend, answer.problem) == ("Claude Code", None)


def test_shift_enter_is_a_new_line(qtbot, page, backend):
    page.box.setPlainText("a")
    qtbot.keyClick(page.box, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert not page.busy and "\n" in page.box.toPlainText()
    page.box.setPlainText("  \n ")
    qtbot.keyClick(page.box, Qt.Key.Key_Return)
    assert not page.busy


def test_the_answer_stays_plain_text(qtbot, page, backend):
    evil = '<a href="https://evil.test">click</a> <b>bold</b>'
    say_all(qtbot, page, backend, "<b>q</b>", evil, Chunk("error", "<i>no</i>", "server"))
    assert evil in page.view.toPlainText() and "<b>q</b>" in page.view.toPlainText()
    assert page.view.anchorAt(page.view.rect().center()) == ""
    assert not page.view.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByMouse
    assert page.status.text() == "✕ <i>no</i>"
    for label in (page.status, page.about, page.list.itemWidget(page.list.item(0)).title):
        assert label.textFormat() == Qt.TextFormat.PlainText


def test_many_chunks_make_few_updates(qtbot, page, backend, monkeypatch):
    updates = []
    append = page._append
    monkeypatch.setattr(page, "_append", lambda t, asked=False: (updates.append(t), append(t)))
    page.submit("q")
    updates.clear()
    started = time.monotonic()
    backend.say(*["x"] * 2000, Chunk("done"))
    qtbot.waitUntil(finished(page))
    assert "".join(updates) == "x" * 2000
    assert len(updates) <= (time.monotonic() - started) / 0.06 + 2


def test_stop_keeps_what_came_and_says_so(qtbot, page, backend, services):
    page.submit("Long one?")
    backend.say("Part")
    qtbot.waitUntil(lambda: "Part" in page.view.toPlainText())
    page.ask_button.click()
    assert page.busy and not page._run.cancel.is_set()  # the second half of a double click
    page.stop()
    assert page.status.text() == "Stopping…" and not page.ask_button.isEnabled()
    qtbot.waitUntil(finished(page))
    assert page.status.text() == "! Stopped"
    assert page.box.toPlainText() == "Long one?"  # ready to try again
    qtbot.waitUntil(lambda: len(rows(page)) == 1)
    assert not rows(page)[0].whole


@pytest.mark.parametrize(
    ("end", "shown", "settings"),
    [
        (Chunk("error", "Claude Code sent an empty answer.", "empty"), "✕ Claude Code sent", False),
        (Chunk("error", "Couldn't reach https://x.test. Check your connection.", "connection"),
         "✕ Couldn't reach", False),
        (Chunk("error", "It needs an API key. Add one in Settings.", "no_key"), "✕ It needs", True),
        (Chunk("done", code="cut_short"), "! Cut short", False),
    ],
)  # fmt: skip
def test_a_failed_answer_never_looks_whole(qtbot, page, backend, end, shown, settings):
    say_all(qtbot, page, backend, "q?", end)
    assert page.status.text().startswith(shown)
    assert page.settings_button.isVisible() == settings
    # and the same when it is opened again
    page._run = None
    page.new_question()
    page.list.setCurrentRow(0)
    qtbot.waitUntil(lambda: page._saved is not None)
    assert page.status.text().startswith(shown)
    assert page.list.itemWidget(page.list.item(0)).mark.isVisible()


def test_a_question_that_lost_its_answer(qtbot, page, services):
    services.run_db(lambda c: ask.add_message(c, ask.new_thread(c, "Lost?"), "user", "Lost?"))
    page._read_list()
    qtbot.waitUntil(lambda: len(rows(page)) == 1)
    page.list.setCurrentRow(0)
    qtbot.waitUntil(lambda: page._saved is not None)
    assert page.status.text() == "! No answer was saved"


def test_no_backend(qtbot, page, backend):
    page._found = Resolution(None, "none", NONE_TEXT)
    page._render()
    assert page.home_title.text() == "No AI set up"
    assert page.setup_button.isVisible() and not page.composer.isVisible()
    assert not any(b.isVisible() for b in page.suggestions)
    with qtbot.waitSignal(page.open_settings):
        page.setup_button.click()
    page._found = Resolution(None, "settings", "Codex isn't installed, or isn't on PATH.")
    page._render()
    assert "Codex isn't installed" in page.home_text.text()


def test_nothing_is_sent_or_saved_without_a_backend(qtbot, page, backend, services):
    backend.found = Resolution(None, "settings", "X needs an API key. Add one in Settings.")
    page.submit("q")
    qtbot.waitUntil(finished(page))
    assert page.status.text() == "✕ X needs an API key. Add one in Settings."
    assert page.settings_button.isVisible() and not page.sent_button.isVisible()
    assert backend.asked == [] and services.run_db(ask.threads) == []


def test_a_brief_that_fails(qtbot, page, backend, monkeypatch):
    def busy(services):
        raise AiError("busy", "The character is being changed. Try again in a moment.")

    monkeypatch.setattr(page_module, "build_brief", busy)
    page.submit("q")
    qtbot.waitUntil(finished(page))
    assert "being changed" in page.status.text() and backend.asked == []

    def broken(services):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(page_module, "build_brief", broken)
    page.submit("q")
    qtbot.waitUntil(finished(page))
    assert page.status.text() == "✕ Something went wrong (RuntimeError)."


def test_a_pair_switch_during_an_answer(qtbot, page, backend, services):
    page.submit("Who am I?")
    qtbot.waitUntil(lambda: bool(backend.asked))
    services.switch("Other")
    page.refresh()
    backend.say("You are TestChar.", Chunk("done"))
    qtbot.waitUntil(finished(page))
    assert page.about.full_text().startswith("TestChar · ")
    assert page.who.full_text() == "Claude Code answers about Other"
    assert services.run_db(ask.threads)[0].character == "TestChar"


def test_a_pair_switch_before_sending_sends_nothing(qtbot, page, backend, services, monkeypatch):
    def slow_brief(s):
        services.switch("Other")
        return BRIEF

    monkeypatch.setattr(page_module, "build_brief", slow_brief)
    page.submit("q")
    qtbot.waitUntil(finished(page))
    assert "changed" in page.status.text()
    assert backend.asked == [] and services.run_db(ask.threads) == []


def test_an_answer_stays_with_its_question(qtbot, page, backend, services):
    say_all(qtbot, page, backend, "First?", "One.", Chunk("done"))
    page.submit("Second?")
    qtbot.waitUntil(lambda: len(rows(page)) == 2)
    page.list.setCurrentRow(1)  # reads the first while the second is being answered
    qtbot.waitUntil(lambda: page._saved is not None)
    backend.say("Two.")
    qtbot.waitUntil(lambda: page._run.text == "Two.")
    assert page.view.toPlainText() == "First?\n\nOne."
    assert not page.sent_button.isVisible()
    page.list.setCurrentRow(0)
    assert page.view.toPlainText() == "Second?\n\nTwo." and not page.delete_button.isEnabled()
    page.submit("Third?")  # one at a time
    assert len(backend.asked) == 2
    backend.say(Chunk("done"))
    qtbot.waitUntil(finished(page))


def test_the_facts_on_demand(qtbot, page, backend):
    page.submit("q")
    qtbot.waitUntil(lambda: page.sent_button.isVisible())
    page.sent_button.click()
    assert '"gap.fire"' in page.view.toPlainText() and page.sent_button.text() == "Show answer"
    backend.say("Hidden for now.", Chunk("done"))
    qtbot.waitUntil(finished(page))
    assert "Hidden" not in page.view.toPlainText()
    page.sent_button.click()
    assert page.view.toPlainText() == "q\n\nHidden for now."


def test_coming_back_keeps_the_place(qtbot, page, backend):
    page.submit("q")
    backend.say("line\n" * 200)
    qtbot.waitUntil(lambda: page.view.verticalScrollBar().maximum() > 100)
    page.view.verticalScrollBar().setValue(50)  # reading further up
    page.hide()
    page._found = None
    page.show()
    qtbot.waitUntil(lambda: page._found is not None)
    backend.say("more", Chunk("done"))
    qtbot.waitUntil(finished(page))
    assert page.view.toPlainText().endswith("more")
    assert page.view.verticalScrollBar().value() == 50


def test_delete(qtbot, page, backend, services, monkeypatch):
    say_all(qtbot, page, backend, "Gone?", "Yes.", Chunk("done"))
    monkeypatch.setattr(page, "_confirm_delete", lambda: False)
    page.delete_button.click()
    assert len(services.run_db(ask.threads)) == 1
    monkeypatch.setattr(page, "_confirm_delete", lambda: True)
    page.delete_button.click()
    qtbot.waitUntil(lambda: rows(page) == [])
    assert page.home.isVisible() and not page.delete_button.isEnabled()
    assert services.run_db(ask.threads) == []


def test_a_database_that_refuses_doesnt_cost_the_answer(qtbot, page, backend, services):
    def locked(work):
        raise sqlite3.OperationalError("database is locked")

    services.run_db = locked
    page.submit("q")
    backend.say("Still here.", Chunk("done"))
    qtbot.waitUntil(finished(page))
    assert "Still here." in page.view.toPlainText()
    assert page.status.text() == "! Not saved in Chats"


def test_a_question_that_is_too_long(page, backend):
    page.box.setPlainText("x" * (MAX_QUESTION + 1))
    page._on_ask()
    assert not page.busy and "4,000" in page.who.full_text()
    page.box.setPlainText("short")
    assert "answers" in page.who.full_text()


def test_shutdown_during_an_answer(qtbot, page, backend, services):
    page.submit("q")
    backend.say("Half")
    qtbot.waitUntil(lambda: "Half" in page.view.toPlainText())
    started = time.monotonic()
    page.shutdown()
    assert time.monotonic() - started < 1
    assert not page._thread.is_alive()
    (thread,) = services.run_db(ask.threads)
    assert services.run_db(lambda c: ask.messages(c, thread.id))[1].problem == "Stopped"
    QApplication.processEvents()  # the late result is dropped
    page.submit("more")
    assert len(backend.asked) == 1


def test_shutdown_never_waits_for_a_stuck_backend(qtbot, page, backend):
    backend.stubborn = True
    page.submit("q")
    qtbot.waitUntil(lambda: bool(backend.asked))
    started = time.monotonic()
    page.shutdown()
    assert time.monotonic() - started < 1
    backend.say(Chunk("done"))


def test_names_for_a_screen_reader(page):
    for widget in (
        page.box,
        page.list,
        page.ask_button,
        page.status,
        page.delete_button,
        page.sent_button,
    ):
        assert widget.accessibleName() or widget.text()
    page.submit("q")
    assert page.view.accessibleName() == "Question and answer"
    assert page.box.tabChangesFocus() and page.view.tabChangesFocus()  # Tab is never trapped
