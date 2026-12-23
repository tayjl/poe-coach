"""Ask page (docs/ai.md): one question, one streamed answer, and the saved chats at the left.

Optional: the AI explains the app's numbers and never makes them. What it writes is untrusted, so
it is only ever shown as plain text.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QPainter, QPaintEvent, QShowEvent, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from poecoach.ai import AiError, Chunk, ask, registry
from poecoach.ai.brief import MAX_QUESTION, CoachBrief, build_brief
from poecoach.ai.profile import AdapterProfile
from poecoach.ai.resolve import NONE_TEXT, Resolution, resolve
from poecoach.ui.character import BlockHead, Stone
from poecoach.ui.lootlist import fmt_age
from poecoach.ui.ornament import paint_focus_ring
from poecoach.ui.pairs_page import PairList, ctl_button
from poecoach.ui.theme import IRON_DIM, MOLTEN, Role, font
from poecoach.ui.widgets import Job, JobSignals, set_props, v4_label

READY = True  # the window gives the page a tab only when this is True

log = logging.getLogger(__name__)

SIDE_W, SIDE_W_COMPACT = 300, 248
FRAME_MS = 67  # new text is shown at most 15 times a second
STOP_WAIT_S = 0.5
DOUBLE_CLICK_S = 0.4  # Ask turns into Stop under the pointer
SUGGESTIONS = (
    "What should I fix first?",
    "Explain my last item check",
    "What does my guide want next?",
    "Which gear is my weakest?",
)
CAUTION = "AI can be wrong. Trust the app's own numbers."
STOPPED = "Stopped"
CUT_SHORT = "Cut short: the model's length limit"
NO_ANSWER = "No answer was saved"
CHANGED = "Your character or build changed. Ask again."
NOT_SAVED = "Not saved in Chats"
NOT_READ = "Chats couldn't be read. Try again."
NOT_DELETED = "Not deleted. Try again."
_FAILED = {"deleted": NOT_DELETED, "found": "Couldn't look for an AI"}
_NOTES = (STOPPED, CUT_SHORT, NO_ANSWER, NOT_SAVED)  # nothing broke: "!", not "✕"
_IN_SETTINGS = ("setup", "no_key", "key", "no_model", "not_found", "redirect", "url", "oauth_token")


class _Run:
    """One question. The worker writes to it and the page reads it, so an answer can't end up
    under another question, whatever the page shows by then."""

    def __init__(self, question: str, character: str | None, pair_gen: int) -> None:
        self.question, self.character, self.pair_gen = question, character, pair_gen
        self.cancel = threading.Event()
        self.started = time.monotonic()
        # written by the worker
        self.profile: AdapterProfile | None = None
        self.brief: CoachBrief | None = None
        self.thread_id: int | None = None
        self.saved = True
        self.pieces: deque[str] = deque()
        # the page's own
        self.text = ""
        self.end: Chunk | None = None

    @property
    def problem(self) -> str | None:
        return _problem(self.end) if self.end else None


def _problem(end: Chunk) -> str | None:
    if end.kind == "cancelled":
        return STOPPED
    if end.kind == "error":
        return end.text
    return CUT_SHORT if end.code == "cut_short" else None


def _save(services: Any, work: Callable[[sqlite3.Connection], Any]) -> Any:
    """None when it couldn't be saved: the answer still counts."""
    try:
        return services.run_db(work)
    except (sqlite3.Error, UnicodeError) as e:
        log.warning("AI chat not saved: %s", type(e).__name__)
        return None


def _answer(services: Any, run: _Run, signals: JobSignals) -> Chunk:
    """On the worker thread, from the choice of a backend to the saved answer."""
    try:
        found = resolve(registry.load(), services.get_setting)
        if found.profile is None:
            raise AiError("setup", found.text)
        run.profile = profile = found.profile
        brief = build_brief(services)
        if services.pair_gen != run.pair_gen:  # these are another character's facts
            raise AiError("changed", CHANGED)
    except AiError as e:
        return Chunk("error", str(e), e.code)
    if run.cancel.is_set():
        return Chunk("cancelled")
    run.brief = brief

    def begin(conn: sqlite3.Connection) -> int:
        thread_id = ask.new_thread(conn, run.question, run.character)
        ask.add_message(conn, thread_id, "user", run.question)
        return thread_id

    run.thread_id = _save(services, begin)
    signals.finished.emit("begun", run, None)
    said: list[str] = []
    end = Chunk("error", "Something went wrong.", "unexpected")
    for chunk in ask.ask(brief, run.question, profile, run.cancel):
        if chunk.kind == "text":
            said.append(chunk.text)
            run.pieces.append(chunk.text)
        else:
            end = chunk

    def finish(conn: sqlite3.Connection) -> int:
        return ask.add_message(
            conn,
            run.thread_id,
            "assistant",
            "".join(said),
            backend=profile.display_name,
            model=profile.default_model or None,
            problem=_problem(end),
        )

    run.saved = run.thread_id is not None and _save(services, finish) is not None
    return end


class _QuestionBox(QPlainTextEdit):
    """Enter sends, Shift+Enter starts a new line."""

    sent = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            if not event.isAutoRepeat():
                self.sent.emit()
        else:
            super().keyPressEvent(event)


class _ChatRow(QWidget):
    """The question over who it was about, and "!" when there is no whole answer."""

    def __init__(self, thread: ask.Thread, running: bool, owner: PairList, item: Any) -> None:
        super().__init__()
        self._owner, self._item = owner, item
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 4, 8, 4)
        lay.setSpacing(6)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.title = v4_label("", Role.BODY, elide=True, height=19)
        age, when = fmt_age(thread.created_at, datetime.now().astimezone())
        self.sub = v4_label("", Role.SMALL, "text2", elide=True, height=18)
        for label, value in (
            (self.title, thread.title),
            (self.sub, " · ".join(p for p in (thread.character, age) if p)),
        ):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(value)
            text.addWidget(label)
        self.sub.setToolTip(when)
        lay.addLayout(text, 1)
        self.mark = v4_label("!", Role.VALUE, "warn")
        self.mark.setToolTip("No full answer")
        self.mark.setVisible(not thread.whole and not running)
        lay.addWidget(self.mark)
        state = "answering" if running else "" if thread.whole else "no full answer"
        spoken = (thread.title, thread.character, when, state)
        item.setData(Qt.ItemDataRole.AccessibleTextRole, ", ".join(p for p in spoken if p))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if self._owner.hasFocus() and self._owner.currentItem() is self._item:
            paint_focus_ring(QPainter(self), QRectF(self.rect()), 1)


def _plain(role: Role, tone: str | None = None, *, wrap: bool = False, elide: bool = False) -> Any:
    label = v4_label("", role, tone, elide=elide)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    return label


class AskPage(QWidget):
    open_settings = Signal()  # the AI group in Settings

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._closed = False
        self._found: Resolution | None = None  # who would answer now; None: still looking
        self._run: _Run | None = None  # the question being answered, or the last one
        self._thread: threading.Thread | None = None
        self._shown: _Run | int | None = None  # a run, a saved chat's id, or the start page
        self._saved: tuple[str, str | None, ask.Message | None] | None = None  # the chat shown
        self._note = ""
        self._list_run = 0  # only the newest read of the list is shown
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_job)
        self._frames = QTimer(self)
        self._frames.setInterval(FRAME_MS)
        self._frames.timeout.connect(self._take_text)
        self._build()
        self.set_compact(False)
        self._render()

    # -- construction ---------------------------------------------------------------------------

    def _build(self) -> None:
        page = QHBoxLayout(self)
        page.setContentsMargins(8, 8, 8, 8)
        page.setSpacing(4)

        self.side = Stone()
        self.side.body.setContentsMargins(0, 7, 0, 11)
        head = QHBoxLayout()
        head.setContentsMargins(11, 0, 11, 0)
        head.addWidget(BlockHead("Chats"))
        self.side.body.addLayout(head)
        self.list = PairList()
        self.list.setObjectName("pairlist")  # the same look as the saved pairs
        self.list.setAccessibleName("Saved chats")
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side.body.addWidget(self.list, 1)
        self.side.body.addSpacing(8)
        foot = QHBoxLayout()
        foot.setContentsMargins(11, 0, 11, 0)
        foot.setSpacing(8)
        self.new_button = ctl_button("New question")
        self.delete_button = ctl_button("Delete")
        self.delete_button.setAccessibleName("Delete this chat")
        foot.addWidget(self.new_button, 1)
        foot.addWidget(self.delete_button)
        self.side.body.addLayout(foot)
        page.addWidget(self.side)

        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(self._build_home(), 1)
        right.addWidget(self._build_answer(), 1)
        right.addWidget(self._build_composer())
        page.addLayout(right, 1)

        self.list.currentRowChanged.connect(lambda row: self._open_item(self.list.item(row)))
        self.list.itemClicked.connect(self._open_item)
        self.list.itemActivated.connect(self._open_item)
        self.new_button.clicked.connect(self.new_question)
        self.delete_button.clicked.connect(self._on_delete)

    def _build_home(self) -> QWidget:
        self.home = Stone()
        lay = self.home.body
        lay.setContentsMargins(24, 20, 24, 16)
        self.home_title = v4_label("", Role.NAME, height=40)
        self.home_text = _plain(Role.BODY, "text2", wrap=True)
        lay.addWidget(self.home_title)
        lay.addWidget(self.home_text)
        lay.addSpacing(12)
        self.setup_button = ctl_button("Set up AI", primary=True)
        self.setup_button.clicked.connect(self.open_settings)
        lay.addWidget(self.setup_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.suggestions = [ctl_button(text) for text in SUGGESTIONS]
        for button in self.suggestions:
            button.clicked.connect(lambda _=False, b=button: self.submit(b.text()))
            lay.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
            lay.addSpacing(8)
        lay.addStretch(1)
        self.caution = v4_label(CAUTION, Role.SMALL, "text2", height=18)
        lay.addWidget(self.caution)
        return self.home

    def _build_answer(self) -> QWidget:
        self.answer = Stone()
        lay = self.answer.body
        lay.setContentsMargins(11, 11, 11, 7)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setTabChangesFocus(True)
        # read-only text still takes Tab, but has no caret of its own to show it
        self.view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.view.setStyleSheet(
            f"QPlainTextEdit {{ border: 1px solid {IRON_DIM}; padding: 3px 7px; }}"
            f"QPlainTextEdit:focus {{ border: 2px solid {MOLTEN}; padding: 2px 6px; }}"
        )
        lay.addWidget(self.view, 1)
        lay.addSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.status = _plain(Role.BODY, wrap=True)
        self.status.setAccessibleName("Answer status")
        self.settings_button = ctl_button("Settings")
        self.settings_button.setAccessibleName("Open the AI settings")
        self.settings_button.clicked.connect(self.open_settings)
        row.addWidget(self.status, 1, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.settings_button)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.about = _plain(Role.SMALL, "text2", elide=True)
        self.about.setFixedHeight(32)
        self.sent_button = ctl_button("Show facts")
        self.sent_button.setCheckable(True)
        self.sent_button.toggled.connect(self._on_facts)
        row.addWidget(self.about, 1)
        row.addWidget(self.sent_button)
        lay.addLayout(row)
        return self.answer

    def _build_composer(self) -> QWidget:
        self.composer = Stone()
        lay = self.composer.body
        lay.setContentsMargins(11, 11, 11, 7)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.box = _QuestionBox()
        self.box.setProperty("ctl", True)
        self.box.setTabChangesFocus(True)
        self.box.setPlaceholderText("Ask a question")
        self.box.setAccessibleName("Question")
        self.box.setAccessibleDescription("Enter sends. Shift+Enter starts a new line.")
        self.box.sent.connect(self._on_enter)
        self.box.textChanged.connect(self._on_typed)
        self.ask_button = ctl_button("Ask", primary=True)
        self.ask_button.setStyleSheet("QPushButton { min-width: 40px; }")  # one width: Ask, Stop
        self.ask_button.clicked.connect(self._on_ask)
        row.addWidget(self.box, 1)
        row.addWidget(self.ask_button, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(row)
        lay.addSpacing(4)
        self.who = _plain(Role.SMALL, "text2", elide=True)
        self.who.setFixedHeight(18)
        lay.addWidget(self.who)
        return self.composer

    # -- interface the window uses --------------------------------------------------------------

    def refresh(self) -> None:
        """The character may have changed: only the line under the question box says so. An
        answer keeps the character it was asked about."""
        self._render_composer()

    def set_compact(self, compact: bool) -> None:
        self.side.setFixedWidth(SIDE_W_COMPACT if compact else SIDE_W)

    def shutdown(self) -> None:
        """App quit, before the services close: a running answer is stopped and saved as stopped."""
        self._closed = True
        self._frames.stop()
        if self._run is not None:
            self._run.cancel.set()
        if self._thread is not None:
            self._thread.join(STOP_WAIT_S)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._look()
        self._read_list()

    def _look(self) -> None:
        get_setting = self._services.get_setting
        self._start("found", lambda: resolve(registry.load(), get_setting))

    # -- asking ---------------------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self._run is not None and self._run.end is None

    def _on_enter(self) -> None:
        if not self.busy:
            self.submit(self.box.toPlainText())

    def _on_typed(self) -> None:
        if self._note:
            self._note = ""
            self._render_composer()

    def _on_ask(self) -> None:
        if not self.busy:
            self.submit(self.box.toPlainText())
        elif time.monotonic() - self._run.started > DOUBLE_CLICK_S:
            self.stop()

    def submit(self, question: str) -> None:
        question = question.strip()
        if self.busy or self._closed or not question:
            return
        if len(question) > MAX_QUESTION:
            self._note = f"! Keep it under {MAX_QUESTION:,} characters"
            self._render_composer()
            return
        pair = self._services.pair_state().pair
        character = pair.character if pair else None
        run = self._run = _Run(question, character, self._services.pair_gen)
        self._note = ""
        if self.box.toPlainText().strip() == question:
            self.box.clear()
        self._show(run)
        self.box.setFocus()  # not the button: a second Space must not stop it
        self._frames.start()
        services, signals = self._services, self._signals
        job = Job("answered", lambda: _answer(services, run, signals), signals)
        # not the shared pool: an answer may take minutes and would hold up its other jobs
        self._thread = threading.Thread(target=job.run, daemon=True, name="ai-ask")
        self._thread.start()

    def stop(self) -> None:
        if self.busy:
            self._run.cancel.set()
            self._render_composer()
            self._render_status()

    def _take_text(self) -> None:
        """What has arrived since the last frame, in one go."""
        run = self._run
        pieces = []
        while run.pieces:
            pieces.append(run.pieces.popleft())
        if pieces:
            new = "".join(pieces)
            run.text += new
            if self._shown is run and not self.sent_button.isChecked():
                self._append(new)
        if self._shown is run:
            self._render_status()

    def _on_answered(self, end: Chunk | None, error: Exception | None) -> None:
        run = self._run
        if error is not None:  # the type only: its text could hold anything
            log.error("ask page: %s", type(error).__name__)
            end = Chunk("error", f"Something went wrong ({type(error).__name__}).", "unexpected")
        self._frames.stop()
        run.end = end
        self._take_text()
        # to try again without typing it again, unless something new is in the box
        if end.kind != "done" and not self.box.toPlainText():
            self.box.setPlainText(run.question)
            self.box.moveCursor(QTextCursor.MoveOperation.End)
        self._render_composer()
        self._read_list()
        if end.code in _IN_SETTINGS:
            self._look()  # it was there when the page opened

    # -- background results ---------------------------------------------------------------------

    def _start(self, tag: str, work: Callable[[], Any]) -> None:
        QThreadPool.globalInstance().start(Job(tag, work, self._signals))

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        if self._closed:
            return
        kind, _, number = tag.partition(":")
        if kind == "answered":
            self._on_answered(result, error)
        elif kind == "begun":
            self._read_list()
        elif error is not None:
            log.error("ask page, %s: %s", kind, type(error).__name__)
            self._note = f"! {_FAILED.get(kind, NOT_READ)}"
            self._render()
        elif kind == "found":
            self._found = result
            self._render()
        elif kind == "list" and int(number) == self._list_run:
            self._fill_list(result)
        elif kind == "chat" and int(number) == self._shown:
            self._on_chat(result)
        elif kind == "deleted":
            if self._thread_id(self._shown) == int(number):
                self.new_question()
            self._read_list()

    # -- saved chats ----------------------------------------------------------------------------

    def _read_list(self) -> None:
        self._list_run += 1
        services = self._services
        self._start(f"list:{self._list_run}", lambda: services.run_db(ask.threads))

    @staticmethod
    def _thread_id(shown: _Run | int | None) -> int | None:
        return shown.thread_id if isinstance(shown, _Run) else shown

    def _fill_list(self, threads: list[ask.Thread]) -> None:
        lst, scroll = self.list, self.list.verticalScrollBar().value()
        running = self._run.thread_id if self.busy else None
        lst.blockSignals(True)
        lst.clear()
        for thread in threads:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, thread)
            item.setSizeHint(QSize(0, 48))
            lst.addItem(item)
            lst.setItemWidget(item, _ChatRow(thread, thread.id == running, lst, item))
        if not threads:
            item = QListWidgetItem("None yet")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setSizeHint(QSize(0, 48))
            lst.addItem(item)
        lst.blockSignals(False)
        self._select_shown()
        lst.verticalScrollBar().setValue(scroll)

    def _select_shown(self) -> None:
        lst, wanted = self.list, self._thread_id(self._shown)
        row = -1
        for i in range(lst.count()):
            thread = lst.item(i).data(Qt.ItemDataRole.UserRole)
            if thread is not None and thread.id == wanted:
                row = i
        lst.blockSignals(True)
        lst.setCurrentRow(row)
        lst.blockSignals(False)
        self._render_delete()

    def _open_item(self, item: QListWidgetItem | None) -> None:
        thread = None if item is None else item.data(Qt.ItemDataRole.UserRole)
        if thread is None or thread.id == self._thread_id(self._shown):
            return
        if self._run is not None and self._run.thread_id == thread.id:
            self._show(self._run)  # still being answered, or with its facts still at hand
            return
        self._saved = None
        self._show(thread.id)
        services = self._services
        self._start(
            f"chat:{thread.id}",
            lambda: (thread, services.run_db(lambda conn: ask.messages(conn, thread.id))),
        )

    def _on_chat(self, result: tuple[ask.Thread, list[ask.Message]]) -> None:
        thread, messages = result
        question = next((m.content for m in messages if m.role == "user"), thread.title)
        answer = next((m for m in reversed(messages) if m.role == "assistant"), None)
        self._saved = (question, thread.character, answer)
        self._render_text()
        self._render()

    def _on_delete(self) -> None:
        thread_id = self._thread_id(self._shown)
        if thread_id is None or not self._confirm_delete():
            return
        services = self._services
        self._start(
            f"deleted:{thread_id}",
            lambda: services.run_db(lambda conn: ask.delete_thread(conn, thread_id)),
        )

    def _confirm_delete(self) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Delete chat")
        box.setText("Delete this chat? This can't be undone.")
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is delete

    def new_question(self) -> None:
        self._show(None)
        self.box.setFocus()

    # -- rendering ------------------------------------------------------------------------------

    def _show(self, what: _Run | int | None) -> None:
        self._shown = what
        self.sent_button.blockSignals(True)
        self.sent_button.setChecked(False)
        self.sent_button.blockSignals(False)
        self._name_facts_button()
        self._render_text()
        self._render()
        self._select_shown()

    def _render(self) -> None:
        missing = self._found is not None and self._found.profile is None
        home = self._shown is None
        self.home.setVisible(home)
        self.answer.setVisible(not home)
        # nobody to ask: no question box, unless an answer still runs and needs its Stop button
        self.composer.setVisible(not missing or self.busy)
        if home:
            self._render_home(missing)
        else:
            self._render_status()
        self._render_composer()
        self._render_delete()

    def _render_home(self, missing: bool) -> None:
        none = missing and self._found.source == "none"
        self.home_title.setText(
            "No AI set up" if none else "AI isn't ready" if missing else "Ask about your character"
        )
        text = "Optional. The rest of the app works without it." if none else ""
        if missing and not none:
            text = self._found.text
        self.home_text.setText(text)
        self.home_text.setToolTip(NONE_TEXT if none else "")
        self.home_text.setVisible(bool(text))
        self.setup_button.setVisible(missing)
        for button in self.suggestions:
            button.setVisible(not missing)
            button.setEnabled(not self.busy)

    def _render_text(self) -> None:
        shown = self._shown
        run = shown if isinstance(shown, _Run) else None
        if run is not None and self.sent_button.isChecked() and run.brief is not None:
            self.view.setAccessibleName("Facts for the question")
            self.view.clear()
            self._append(json.dumps(run.brief.to_dict(), indent=2, ensure_ascii=False))
            self.view.moveCursor(QTextCursor.MoveOperation.Start)
            return
        self.view.setAccessibleName("Question and answer")
        self.view.clear()
        if run is not None:
            question, text = run.question, run.text
        elif self._saved is not None:
            question, _, message = self._saved
            text = message.content if message else ""
        else:
            return  # still being read
        self._append(question, asked=True)
        self._append("\n\n")
        self._append(text)
        self.view.moveCursor(QTextCursor.MoveOperation.Start)

    def _append(self, text: str, asked: bool = False) -> None:
        """Plain text only, whatever it holds. Follows the end only for a reader who is there."""
        bar = self.view.verticalScrollBar()
        follow = bar.value() == bar.maximum()
        style = QTextCharFormat()
        style.setFont(font(Role.VALUE if asked else Role.BODY))
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text, style)
        if follow:
            bar.setValue(bar.maximum())

    def _render_status(self) -> None:
        run = self._shown if isinstance(self._shown, _Run) else None
        text, code, about = "", "", []
        facts = False
        if run is not None:
            name = run.profile.display_name if run.profile else ""
            code = run.end.code if run.end else ""
            if run.end is None:
                if run.cancel.is_set():
                    text = "Stopping…"
                elif run.text:
                    text = "Answering…"
                else:
                    text = f"Waiting for {name}…" if name else "Getting ready…"
            else:
                text = run.problem or ("Done" if run.saved else NOT_SAVED)
            about = [run.character, name, run.profile.default_model if run.profile else ""]
            facts = run.brief is not None
            if facts:
                n = len(run.brief.facts)
                failed = run.end is not None and run.end.kind == "error" and not run.text
                verb = "Prepared" if failed else "Sent"  # it may never have got there
                about.append(f"{verb}: question, {n} fact{'' if n == 1 else 's'}")
        elif self._saved is not None:
            _, character, message = self._saved
            text = NO_ANSWER if message is None else message.problem or ""
            about = [character]
            if message is not None:
                about += [message.backend, message.model]
        done = run is None or run.end is not None
        mark, tone = ("! ", "warn") if text in _NOTES else ("✕ ", "bad")
        if not done or text in ("", "Done"):
            mark, tone = ("✓ " if text and done else ""), "text2"
        if self.status.text() != f"{mark}{text}":
            self.status.setText(f"{mark}{text}")
        self.status.setAccessibleName(text)
        set_props(self.status, tone=tone)
        self.status.setVisible(bool(text))
        self.settings_button.setVisible(done and code in _IN_SETTINGS)
        line = " · ".join(p for p in about if p)
        if self.about.full_text() != line:
            self.about.setText(line)
        self.sent_button.setVisible(facts)

    def _on_facts(self, on: bool) -> None:
        self._name_facts_button()
        self._render_text()

    def _name_facts_button(self) -> None:
        self.sent_button.setText("Show answer" if self.sent_button.isChecked() else "Show facts")

    def _render_composer(self) -> None:
        stopping = self.busy and self._run.cancel.is_set()
        self.ask_button.setText("Stop" if self.busy else "Ask")
        self.ask_button.setEnabled(not stopping)
        for button in self.suggestions:
            button.setEnabled(not self.busy)
        pair = self._services.pair_state().pair
        found = self._found
        if self._note:
            line = self._note
        elif found is None:
            line = "Looking for an AI…"
        elif found.profile is None:
            line = ""
        else:
            line = f"{found.profile.display_name} answers"
            line += f" about {pair.character}" if pair else ""
        self.who.setText(line)
        set_props(self.who, tone="warn" if self._note else "text2")

    def _render_delete(self) -> None:
        shown = self._thread_id(self._shown)
        running = self.busy and self._shown is self._run
        self.delete_button.setEnabled(shown is not None and not running)
