"""Settings  Game: which Client.txt is read, and whose prices are shown."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QCheckBox, QFileDialog, QFrame, QHBoxLayout, QVBoxLayout

from poecoach.ui.pairs_page import Combo, ctl_button
from poecoach.ui.theme import Role
from poecoach.ui.widgets import Job, JobSignals, set_props, v4_label

log = logging.getLogger(__name__)

OFF = "Off"
LOG_FILTER = "Client.txt (Client*.txt);;Text files (*.txt)"
NOT_FOUND = "Client.txt not found"
LOG_FAILED = "Can't read that file"
READING = "Reading"
QUESTIONS_TIP = "Did you put that on? One at a time, only in a town or your hideout."
PRICES_TIP = "From poe2scout.com, about once an hour. Nothing about you or your items is sent."


class GameSettings(QFrame):
    """One stone for the Settings page."""

    changed = Signal()  # something the pages show

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_job)
        self._busy = False
        self._error = ""
        self._leagues: list[tuple[str, str | None]] = []
        self.setObjectName("panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(0)
        lay.addWidget(v4_label("Game", Role.HEADING, height=22))
        lay.addSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.log_state = v4_label("", Role.SMALL, "text2", elide=True, height=32)
        self.log_state.setTextFormat(Qt.TextFormat.PlainText)
        self.log_auto = ctl_button("Find it")
        self.log_auto.setAccessibleName("Find the game log automatically")
        self.log_auto.setToolTip("Look for Client.txt again")
        self.log_choose = ctl_button("Choose")
        self.log_choose.setAccessibleName("Choose the game log")
        self.log_choose.setToolTip("Choose Client.txt, in the game's logs folder")
        row.addWidget(self._caption("Game log"))
        row.addWidget(self.log_state, 1)
        row.addWidget(self.log_auto)
        row.addWidget(self.log_choose)
        lay.addLayout(row)
        lay.addSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.prices = Combo("Prices")
        row.addWidget(self._caption("Prices"))
        row.addWidget(self.prices, 1)
        self.questions = QCheckBox("Town questions")
        self.questions.setToolTip(QUESTIONS_TIP)
        row.addWidget(self.questions)
        lay.addLayout(row)
        lay.addStretch(1)

        self.log_auto.clicked.connect(lambda: self._set_log(None))
        self.log_choose.clicked.connect(self._on_choose)
        self.prices.activated.connect(self._on_league)
        self.questions.clicked.connect(self._on_questions)
        self.setTabOrder(self.log_auto, self.log_choose)
        self.setTabOrder(self.log_choose, self.prices)
        self.setTabOrder(self.prices, self.questions)
        self.refresh()

    @staticmethod
    def _caption(text: str) -> Any:
        label = v4_label(text, Role.BODY, height=32)
        label.setFixedWidth(88)
        return label

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()  # the leagues arrive with the first price refresh

    def focus_log(self) -> None:
        self.log_choose.setFocus()

    def refresh(self) -> None:
        s = self._services
        path, found = s.log_path, s.log_found
        said = self._error or ("" if found else NOT_FOUND)
        if self._busy:
            said = ""
        self.log_state.setText(READING if self._busy else f"? {said}" if said else str(path))
        set_props(self.log_state, tone="bad" if said else "text2")
        # with a file that was found by itself there is nothing to look for again
        self.log_auto.setVisible(not found or s.get_setting("log.path") is not None)
        for button in (self.log_auto, self.log_choose):
            button.setEnabled(not self._busy)

        names, current = s.price_leagues()
        chosen = s.get_setting("prices.league")
        auto = f"Current league ({current})" if current and not chosen else "Current league"
        rows = [(auto, None), *((n, n) for n in names)]
        if chosen and chosen not in names:
            rows.append((chosen, chosen))
        rows.append((OFF, OFF))
        if rows != self._leagues:
            self._leagues = rows
            self.prices.clear()
            for text, data in rows:
                self.prices.addItem(text, data)
        at = chosen if s.get_setting("prices.enabled", True) else OFF
        self.prices.setCurrentIndex(next(i for i, (_, d) in enumerate(rows) if d == at))
        self.prices.setToolTip(PRICES_TIP)
        self.questions.setChecked(bool(s.get_setting("questions.enabled", True)))

    def _on_questions(self, on: bool) -> None:
        self._services.set_setting("questions.enabled", on)
        self.changed.emit()

    def _on_league(self, index: int) -> None:
        league = self.prices.itemData(index)
        self._services.set_setting("prices.enabled", league != OFF)
        if league != OFF:
            self._services.set_price_league(league)
        self.refresh()

    def _on_choose(self) -> None:
        now = self._services.log_path
        name, _ = QFileDialog.getOpenFileName(
            self, "Choose Client.txt", str(now.parent) if now else "", LOG_FILTER
        )
        if name:
            self._set_log(Path(name))

    def _set_log(self, path: Path | None) -> None:
        if self._busy:
            return
        self._busy, self._error = True, ""
        self.refresh()
        s = self._services
        QThreadPool.globalInstance().start(
            Job("log", lambda: s.set_client_log(path), self._signals)
        )

    def _on_job(self, _tag: str, _result: Any, error: Exception | None) -> None:
        self._busy = False
        if error is not None:
            if not isinstance(error, ValueError):
                log.error("changing the game log failed", exc_info=error)
            self._error = LOG_FAILED
        self.refresh()
