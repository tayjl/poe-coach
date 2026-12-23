"""Capture-mode banner (independence plan §3): one slot at a time, never colour alone."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout

from poecoach.ui.theme import Role
from poecoach.ui.widgets import make_label, set_props, v4_label

_WEAPON = re.compile(r"Weapon set (\d): (.+)")
BUTTON_H = 24  # keeps the banner <= 53 px: 2 + 3 + 18 + 24 + 3 + 2 with no note


def spoken_slot(label: str) -> str:
    """How the banner names a slot: rings say which hand, weapons which set."""
    if label == "Ring 1":
        return "Ring 1 (left)"
    if label == "Ring 2":
        return "Ring 2 (right)"
    m = _WEAPON.fullmatch(label)
    return f"{m[2]} (set {m[1]})" if m else label


def banner_text(label: str) -> str:
    # Short enough never to elide at the smallest window: "Ctrl+C" is the one thing to read.
    return f"Hover {spoken_slot(label)} in game, press Ctrl+C"


class CaptureBanner(QFrame):
    skip_requested = Signal()
    empty_requested = Signal()
    done_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("banner")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Copy your gear")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 3, 10, 3)
        outer.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.text = v4_label("", Role.STATUS, elide=True, height=18)  # one line; tooltip has it all
        self.progress = v4_label("", Role.SMALL, "muted", height=BUTTON_H)
        top.addWidget(self.text, 1)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.progress)
        row.addStretch(1)
        self.empty = QPushButton("Nothing there")
        self.empty.setToolTip("You wear nothing in this slot")
        self.empty.hide()  # a PoB build knows its own empty slots
        self.skip = QPushButton("Skip slot")
        self.done = QPushButton("Done")
        for b in (self.empty, self.skip, self.done):
            set_props(b, compact=True)
            b.setFixedHeight(BUTTON_H)
            row.addWidget(b)
        self.note = make_label("", "secondary", wrap=True)  # the last copy's outcome
        self.note.hide()
        outer.addLayout(top)
        outer.addLayout(row)
        outer.addWidget(self.note)
        self.empty.clicked.connect(self.empty_requested)
        self.skip.clicked.connect(self.skip_requested)
        self.done.clicked.connect(self.done_requested)
        self.setTabOrder(self.empty, self.skip)
        self.setTabOrder(self.skip, self.done)
        self.hide()

    def show_slot(self, label: str, index: int | None, total: int | None) -> None:
        text = banner_text(label)
        self.text.setText(text)
        self.text.setToolTip(text)
        self.progress.setText(f"{index} of {total}" if index and total else "")
        self.setAccessibleDescription(text)

    def set_note(self, text: str, error: bool = False) -> None:
        self.note.setText(f"✕ {text}" if error and text else text)
        set_props(self.note, role="error" if error else "secondary")
        self.note.setVisible(bool(text))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.done_requested.emit()
        else:
            super().keyPressEvent(event)
