"""Report a wrong answer: what should it be, then a file that is ready to paste in a chat."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThreadPool, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import CardHistoryRow
from poecoach.platform import win32
from poecoach.ui.lootlist import ROW_WORDS, certainty_of, row_key
from poecoach.ui.theme import Role
from poecoach.ui.widgets import Job, JobSignals, make_label, set_props, v4_label

CHOICES = (("better", "Better"), ("worse", "Worse"), ("same", "The same"), ("unsure", "Not sure"))
INSIDE = "The file has the item, your gear, gems and passives. No names, account or notes."
NOT_SAVED = "Not saved. Is there room on the disk?"


class ReportDialog(QDialog):
    def __init__(
        self,
        services: Any,
        row: CardHistoryRow,
        pair_gen: int | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._services, self._row, self._gen = services, row, pair_gen
        self.path: Path | None = None
        self.setWindowTitle("Report a wrong answer")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setFixedWidth(440)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 16)
        outer.setSpacing(10)
        name = v4_label(row.item_name, Role.TIP_NAME, elide=True)
        outer.addWidget(name)
        said = " · ".join(filter(None, (ROW_WORDS[row_key(row)][0], certainty_of(row))))
        self.said = v4_label(f"The app says: {said}", Role.LABEL, "text2")
        outer.addWidget(self.said)

        self.question = QWidget()
        ask = QVBoxLayout(self.question)
        ask.setContentsMargins(0, 4, 0, 0)
        ask.setSpacing(10)
        ask.addWidget(v4_label("What should it say?", Role.LABEL))
        row_ = QHBoxLayout()
        row_.setSpacing(6)
        self._group = QButtonGroup(self)
        self.choices: dict[str, QPushButton] = {}
        for key, text in CHOICES:
            button = QPushButton(text)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            set_props(button, ctl=True, seg=True)
            self._group.addButton(button)
            self.choices[key] = button
            row_.addWidget(button, 1)
        self._group.buttonClicked.connect(lambda _: self._sync())
        ask.addLayout(row_)
        self.why = QLineEdit()
        self.why.setPlaceholderText("Why? (optional)")
        self.why.setAccessibleName("Why? Optional")
        self.why.setMaxLength(300)
        self.why.setFixedHeight(32)
        ask.addWidget(self.why)
        ask.addWidget(make_label(INSIDE, "xs", "text2", wrap=True))
        outer.addWidget(self.question)

        self.status = make_label("", "secondary", wrap=True)
        self.status.hide()
        outer.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.save = QPushButton("Save report")
        self.show_file = QPushButton("Show the file")
        self.close_button = QPushButton("Cancel")
        set_props(self.save, ctl=True, primary=True)
        for button in (self.show_file, self.close_button):
            set_props(button, ctl=True)
        self.show_file.hide()
        buttons.addStretch(1)
        for button in (self.save, self.show_file, self.close_button):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        self.save.setDefault(True)  # Enter in the field
        outer.addLayout(buttons)

        self._signals = JobSignals()
        self._signals.finished.connect(self._on_done)
        self.save.clicked.connect(self._on_save)
        self.show_file.clicked.connect(self._on_show)
        self.close_button.clicked.connect(self.close)
        self._sync()
        self.setFocus()  # on the first choice it would look chosen

    def choice(self) -> str:
        return next((k for k, b in self.choices.items() if b.isChecked()), "")

    def _sync(self, busy: bool = False) -> None:
        self.save.setEnabled(bool(self.choice()) and not busy)

    def _on_save(self) -> None:
        said, note = self.choice(), self.why.text()
        self._sync(busy=True)
        row, gen = self._row, self._gen
        work = lambda: self._services.save_report(  # noqa: E731
            row.item_text, row.verdict, said, note, pair_gen=gen
        )
        QThreadPool.globalInstance().start(Job("report", work, self._signals))

    def _say(self, text: str, error: bool = False) -> None:
        self.status.setText(f"✗ {text}" if error else text)
        set_props(self.status, role="error" if error else "secondary")
        self.status.show()

    def _on_done(self, _tag: str, path: Any, error: Exception | None) -> None:
        if error is not None:
            told = isinstance(error, ValueError) and str(error)  # a PairError says it itself
            busy = isinstance(error, sqlite3.OperationalError)
            self._say(told or ("Not saved. Try again." if busy else NOT_SAVED), error=True)
            self._sync()
            return
        self.path = path
        if self.isHidden():  # closed meanwhile: leave the player's clipboard alone
            return
        copied = win32.copy_file(str(path), int(self.winId()))
        send = "Press Ctrl+V in a chat to send it." if copied else "Drag it into a chat to send it."
        self.question.hide()
        self.save.hide()
        self._say(f"✓ Saved in {path.parent.name}{' and copied' if copied else ''}. {send}")
        self.show_file.show()
        self.close_button.setText("Close")
        self.close_button.setFocus()
        self.adjustSize()

    def _on_show(self) -> None:
        if self.path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent)))
