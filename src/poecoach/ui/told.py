"""What the player tells the app in passing: an answer in town, a gem or a reward they have now.
The overlay and the pages both write through here, one at a time and off the UI thread."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from functools import partial
from typing import Any

from PySide6.QtCore import QObject, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from poecoach.ui.widgets import Job, JobSignals

log = logging.getLogger(__name__)

NOT_SAVED = "Not saved, try again"
FAILED = "That didn't work. Try again."


class Told(QObject):
    written = Signal(str)  # what it was: answer | no | gem | reward
    refused = Signal(str)  # why nothing was written, for the player
    settled = Signal()  # after either: the buttons may work again

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._busy = False
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_done)

    def answer(self, question: Any, yes: bool) -> None:
        tag = "answer" if yes else "no"
        self._write(tag, lambda: self._services.answer_question(question, yes))

    def gem_done(self, change: Any) -> None:
        self._write("gem", partial(self._services.gem_done, change, self._gen()))

    def undo_gem(self) -> None:
        self._write("gem", partial(self._services.undo_gem, self._gen()))

    def got_reward(self, key: str) -> None:
        self._write("reward", partial(self._services.got_reward, key, self._gen()))

    def open_trade(self, name: str) -> None:
        """The trade site's search for a unique, in the player's own browser."""
        if url := self._services.unique_trade_url(name):
            QDesktopServices.openUrl(QUrl(url))

    def _gen(self) -> int:
        """Of what is on screen, not of now: a pair switched meanwhile refuses the write."""
        return self._services.page_data().pair_gen

    def _write(self, tag: str, work: Callable[[], Any]) -> None:
        if self._busy:
            return
        self._busy = True

        def write() -> None:
            work()
            try:
                self._services.refresh_page_data()  # before the next press: it is on the new page
            except Exception:  # it is written: saying "try again" would be wrong
                log.exception("page not re-read after %s", tag)

        QThreadPool.globalInstance().start(Job(tag, write, self._signals))

    def _on_done(self, tag: str, _result: Any, error: Exception | None) -> None:
        self._busy = False
        if error is None:
            self.written.emit(tag)
        elif isinstance(error, sqlite3.OperationalError):
            self.refused.emit(NOT_SAVED)
        elif isinstance(error, ValueError):  # a PairError's words are for the player
            self.refused.emit(str(error))
        else:
            log.error("%s not written", tag, exc_info=error)
            self.refused.emit(FAILED)
        self.settled.emit()
