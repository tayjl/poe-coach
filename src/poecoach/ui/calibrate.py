"""Compare with game (independence plan §3): type what the character panel shows, see the gaps."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QRegularExpression, QThreadPool, Signal
from PySide6.QtGui import QColor, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from poecoach.ui.theme import ERROR_TEXT, TEXT
from poecoach.ui.widgets import Job, JobSignals, make_label, set_props

FIELD_LABELS = {
    "life": "Life",
    "es": "Energy shield",
    "mana": "Mana",
    "spirit": "Spirit",
    "fire": "Fire resistance (as shown)",
    "cold": "Cold resistance (as shown)",
    "lightning": "Lightning resistance (as shown)",
    "chaos": "Chaos resistance (as shown)",
    "str": "Strength",
    "dex": "Dexterity",
    "int": "Intelligence",
}
INTRO = (
    "Press C in the game to open your character panel. Change the numbers that are different there."
)
NO_READINGS = "Type at least one number from your character panel."
WORKING = "Comparing…"
MATCH = "✓ Your numbers match the game."
DIFFER = "✗ Some numbers differ from the game."
_NUMBER = QRegularExpression(r"-?\d{1,6}(\.\d{1,2})?")


def diff_text(ok: bool, diff: float) -> str:
    if ok:
        return "✓ Matches"
    return f"✗ App is {abs(diff):g} {'higher' if diff > 0 else 'lower'}"


class CalibrateDialog(QDialog):
    action = Signal(str)  # a cause's action: open_quests | open_tree | capture:<slot>
    compared = Signal()  # there is a new result

    def __init__(
        self,
        services: Any,
        parent: QWidget | None = None,
        can_act: Callable[[str], bool] = lambda _action: True,
    ) -> None:
        super().__init__(parent)
        self._services = services
        self._can_act = can_act
        self.setWindowTitle("Compare with game")
        self.setMinimumWidth(560)
        outer = QVBoxLayout(self)
        outer.setSpacing(12)
        outer.addWidget(make_label(INTRO, "secondary", wrap=True))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.edits: dict[str, QLineEdit] = {}
        validator = QRegularExpressionValidator(_NUMBER, self)
        for i, key in enumerate(services.calibration_fields()):
            edit = QLineEdit()
            edit.setValidator(validator)
            edit.setAccessibleName(FIELD_LABELS.get(key, key))
            self.edits[key] = edit
            row, col = divmod(i, 2)
            grid.addWidget(make_label(FIELD_LABELS.get(key, key), "secondary"), row, col * 2)
            grid.addWidget(edit, row, col * 2 + 1)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        outer.addLayout(grid)
        buttons = QHBoxLayout()
        self.compare = QPushButton("Compare")
        self.close_button = QPushButton("Close")
        buttons.addWidget(self.compare)
        buttons.addWidget(self.close_button)
        buttons.addStretch(1)
        outer.addLayout(buttons)
        self.status = make_label("", "secondary", wrap=True)
        self.status.setAccessibleName("Comparison result")
        outer.addWidget(self.status)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Stat", "Game", "App", "Difference"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName("Game and app numbers")
        self.table.hide()
        outer.addWidget(self.table)
        self.causes = QVBoxLayout()
        outer.addLayout(self.causes)

        self._signals = JobSignals()
        self._signals.finished.connect(self._on_done)
        self.compare.clicked.connect(self._on_compare)
        self.close_button.clicked.connect(self.close)
        self.compare.setDefault(True)

    def fill(self) -> None:
        """The app's own numbers in every box, so that only the different ones need typing. The
        last result goes: it was about other numbers."""
        self._say("")
        self.table.hide()
        self._clear_causes()
        numbers = self._services.panel_numbers()
        for key, edit in self.edits.items():
            edit.setText(f"{numbers[key]:.0f}" if key in numbers else "")

    def readings(self) -> dict[str, float]:
        return {
            k: float(e.text()) for k, e in self.edits.items() if e.text().strip() not in ("", "-")
        }

    def _on_compare(self) -> None:
        readings = self.readings()
        if not readings:
            self._say(NO_READINGS, error=True)
            return
        self.compare.setEnabled(False)
        self._say(WORKING)
        QThreadPool.globalInstance().start(
            Job("calibrate", lambda: self._services.calibrate(readings), self._signals)
        )

    def _say(self, text: str, error: bool = False) -> None:
        self.status.setText(f"✗ {text}" if error else text)
        set_props(self.status, role="error" if error else "secondary")

    def _on_done(self, _tag: str, result: Any, error: Exception | None) -> None:
        self.compare.setEnabled(True)
        if error is not None:
            self._say(str(error) or "The comparison failed.", error=True)
            return
        self.show_result(result)
        self.compared.emit()

    def show_result(self, result: Any) -> None:
        text = MATCH if result.ok else DIFFER
        if result.attributes_fixed:
            text += f" Fixed the attribute split on {result.attributes_fixed} passives."
        self._say(text)
        self.table.setRowCount(len(result.rows))
        self.table.setVisible(bool(result.rows))
        for r, row in enumerate(result.rows):
            cells = (row.label, f"{row.game:g}", f"{row.app:g}", diff_text(row.ok, row.diff))
            for c, cell in enumerate(cells):
                item = QTableWidgetItem(cell)
                # Explicit, so the cell never falls back to a black default on the dark table.
                item.setForeground(QColor(TEXT if row.ok or c < 3 else ERROR_TEXT))
                self.table.setItem(r, c, item)
        self.table.setFixedHeight(
            self.table.horizontalHeader().height() + 30 * len(result.rows) + 4
        )
        self._clear_causes()
        for cause in result.causes[:3]:
            row_widget = QWidget()
            h = QHBoxLayout(row_widget)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(make_label(f"◆ {cause.text}", wrap=True), 1)
            if cause.action and self._can_act(cause.action):
                button = QPushButton(_action_label(cause.action))
                button.clicked.connect(lambda _=False, a=cause.action: self.action.emit(a))
                h.addWidget(button)
            self.causes.addWidget(row_widget)

    def _clear_causes(self) -> None:
        while self.causes.count():
            item = self.causes.takeAt(0)
            old = item.widget() if item is not None else None
            if old is not None:
                old.deleteLater()


def _action_label(action: str) -> str:
    if action == "open_quests":
        return "Open quests"
    if action == "open_tree":
        return "Open tree"
    return f"Copy {action.partition(':')[2]}"
