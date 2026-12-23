"""Every unique the guide wants, by the stage that first lists it: a popup on the Progress page."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QScrollArea, QVBoxLayout, QWidget

from poecoach.ui.itemtip import Popup
from poecoach.ui.theme import GOOD, PIT, R_UNIQUE, Role
from poecoach.ui.widgets import stage_name, v4_label

MAX_HEIGHT = 420


class StageUniques(Popup):
    def __init__(self, uniques: Sequence[Any], parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAccessibleName("Uniques by stage")
        lay = QVBoxLayout(self)
        lay.addWidget(v4_label("Uniques", Role.HEADING, height=22))
        inner = QWidget()
        inner.setObjectName("uniques")
        inner.setStyleSheet(f"QWidget#uniques {{ background: {PIT}; }}")
        grid = QGridLayout(inner)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(2)
        grid.setColumnStretch(0, 1)
        right = Qt.AlignmentFlag.AlignRight
        line = 0
        for stage, rows in groupby(uniques, key=lambda u: u.stage):
            listed = list(rows)
            if line:
                grid.setRowMinimumHeight(line, 6)
                line += 1
            grid.addWidget(v4_label(stage_name(stage), Role.SMALL, "text2", elide=True), line, 0)
            start = min(u.from_level for u in listed)
            grid.addWidget(v4_label(f"Lv {start}+", Role.SMALL, "text2"), line, 1, right)
            for u in listed:
                line += 1
                name = v4_label(u.name, Role.BODY, elide=True, height=22)
                name.setStyleSheet(f"QLabel {{ color: {R_UNIQUE}; }}")
                where = v4_label("\u2713 Worn" if u.worn else u.label, Role.SMALL, "text2")
                if u.worn:
                    where.setStyleSheet(f"QLabel {{ color: {GOOD}; }}")
                grid.addWidget(name, line, 0)
                grid.addWidget(where, line, 1, right)
                name.setAccessibleName(
                    f"{u.name}, {u.label}, from level {u.from_level}{', worn' if u.worn else ''}"
                )
            line += 1
        self.area = QScrollArea()
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(inner)
        inner.ensurePolished()
        self.area.setFixedHeight(min(MAX_HEIGHT, grid.totalSizeHint().height()))
        lay.addWidget(self.area)
