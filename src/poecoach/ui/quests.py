"""Quest rewards checklist (independence plan §3): grouped by act, auto acts collapsed."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.ui.widgets import make_label, set_props

NO_CHOICE = "None"  # PoB's own "Nothing" entry of a list quest, and its default
SOURCES = {"user": "Set by you", "pob": "From your PoB build", "auto": "Assumed done"}
INTRO = "Quest rewards change your numbers. Acts you have passed are filled in for you."


def _is_open(row: Any) -> bool:
    return row.kind == "choice" and row.reached and row.value == NO_CHOICE


def source_text(row: Any) -> str:
    if row.source == "auto":  # an unchosen list quest is not "assumed done"
        return SOURCES["auto"] if row.kind == "stat" and row.value == "done" else ""
    return SOURCES.get(row.source, "")


class QuestsDialog(QDialog):
    changed = Signal()  # a reward was set: the numbers need re-checking

    def __init__(self, services: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._services = services
        self.setWindowTitle("Quest rewards")
        self.setMinimumSize(520, 420)
        outer = QVBoxLayout(self)
        outer.addWidget(make_label(INTRO, "secondary", wrap=True))
        self.status = make_label("", "secondary", wrap=True)
        outer.addWidget(self.status)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        self._acts = QVBoxLayout(body)
        self._acts.setSpacing(8)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        row = QHBoxLayout()
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.close)
        row.addStretch(1)
        row.addWidget(self.close_button)
        outer.addLayout(row)

        self.headers: dict[int, QToolButton] = {}
        self.bodies: dict[int, QWidget] = {}
        self.sources: dict[str, Any] = {}  # quest key -> its source label
        self.controls: dict[str, Any] = {}  # quest key -> QCheckBox | {option: QRadioButton}
        self._rows: tuple[Any, ...] = ()
        self._build(services.quest_rewards())

    def _build(self, rows: tuple[Any, ...]) -> None:
        for act in sorted({r.act for r in rows}):
            act_rows = [r for r in rows if r.act == act]
            header = QToolButton()
            header.setCheckable(True)
            header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            body = QWidget()
            lay = QVBoxLayout(body)
            lay.setContentsMargins(24, 0, 0, 0)
            for r in act_rows:
                lay.addWidget(self._row_widget(r))
            expanded = any(_is_open(r) for r in act_rows)
            header.setChecked(expanded)
            body.setVisible(expanded)
            header.toggled.connect(body.setVisible)
            header.toggled.connect(lambda _on: self._refresh_labels(self._rows))
            self.headers[act], self.bodies[act] = header, body
            self._acts.addWidget(header)
            self._acts.addWidget(body)
        self._acts.addStretch(1)
        self._refresh_labels(rows)

    def _row_widget(self, r: Any) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 2)
        title = f"Act {r.act} · {r.label}"
        if r.kind == "points":
            lay.addWidget(
                make_label(
                    f"{title} (+{r.points} weapon set points, counted for you)", "muted", wrap=True
                )
            )
            return box
        source = make_label("", "muted")
        self.sources[r.key] = source
        if r.kind == "stat":
            check = QCheckBox(title)
            check.setChecked(r.value == "done")
            check.toggled.connect(lambda on, k=r.key: self._set(k, "done" if on else "not_done"))
            self.controls[r.key] = check
            lay.addWidget(check)
        else:
            group = QGroupBox(title)
            group.setAccessibleName(title)
            g = QVBoxLayout(group)
            buttons = QButtonGroup(group)
            radios: dict[str, QRadioButton] = {}
            for option in (*r.options, NO_CHOICE):
                radio = QRadioButton("Nothing yet" if option == NO_CHOICE else option)
                radio.setChecked(option == r.value)
                radio.toggled.connect(
                    lambda on, k=r.key, o=option: on and self._set(k, o)  # noqa: B023
                )
                buttons.addButton(radio)
                radios[option] = radio
                g.addWidget(radio)
            self.controls[r.key] = radios
            lay.addWidget(group)
        lay.addWidget(source)
        return box

    def _set(self, key: str, value: str) -> None:
        try:
            self._services.set_quest(key, value)
        except ValueError as e:
            self.status.setText(f"✗ {e}")
            set_props(self.status, role="error")
            return
        self.status.setText("")
        set_props(self.status, role="secondary")
        self._refresh_labels(self._services.quest_rewards())
        self.changed.emit()

    def _refresh_labels(self, rows: tuple[Any, ...]) -> None:
        self._rows = rows
        for r in rows:
            if r.key in self.sources:
                self.sources[r.key].setText(source_text(r))
        for act, header in self.headers.items():
            act_rows = [r for r in rows if r.act == act and r.kind != "points"]
            done = sum(1 for r in act_rows if r.value not in ("not_done", NO_CHOICE))
            auto = bool(act_rows) and all(r.source == "auto" for r in act_rows)
            note = " (filled from your progress)" if auto else ""
            text = f"Act {act} · {done} of {len(act_rows)}{note}"
            header.setText(("▾ " if header.isChecked() else "▸ ") + text)
            header.setAccessibleName(text)
