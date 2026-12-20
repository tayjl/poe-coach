"""Capture-mode banner (independence plan §3): one slot at a time, never colour alone."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from poecoach.ui.widgets import make_label, set_props

_WEAPON = re.compile(r"Weapon set (\d): (.+)")


def spoken_slot(label: str) -> str:
    """How the banner names a slot: rings say which hand, weapons which set."""
    if label == "Ring 1":
        return "Ring 1 (left)"
    if label == "Ring 2":
        return "Ring 2 (right)"
    m = _WEAPON.fullmatch(label)
    return f"{m[2]} weapon (set {m[1]})" if m else label


def banner_text(label: str) -> str:
    return f"Hover your {spoken_slot(label)} in game and press Ctrl+C."


class CaptureBanner(QFrame):
    skip_requested = Signal()
    done_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("banner")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Copy your gear")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(4)
        row = QHBoxLayout()
        self.text = make_label("", "lg", wrap=True)
        self.progress = make_label("", "muted")
        self.skip = QPushButton("Skip slot")
        self.done = QPushButton("Done")
        row.addWidget(self.text, 1)
        row.addWidget(self.progress)
        row.addWidget(self.skip)
        row.addWidget(self.done)
        self.note = make_label("", "secondary", wrap=True)  # the last copy's outcome
        outer.addLayout(row)
        outer.addWidget(self.note)
        self.skip.clicked.connect(self.skip_requested)
        self.done.clicked.connect(self.done_requested)
        self.setTabOrder(self.skip, self.done)
        self.hide()

    def show_slot(self, label: str, index: int | None, total: int | None) -> None:
        self.text.setText(banner_text(label))
        self.progress.setText(f"{index} of {total}" if index and total else "")
        self.setAccessibleDescription(self.text.text())

    def set_note(self, text: str, error: bool = False) -> None:
        self.note.setText(f"✕ {text}" if error and text else text)
        set_props(self.note, role="error" if error else "secondary")
        self.note.setVisible(bool(text))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.done_requested.emit()
        else:
            super().keyPressEvent(event)
