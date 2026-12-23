"""The stats that would help most in one slot: a popup under the pinned item's button."""

from __future__ import annotations

import logging
import threading
from typing import Any

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QGridLayout, QVBoxLayout, QWidget

from poecoach.ui.answerview import pct_text
from poecoach.ui.itemtip import Popup
from poecoach.ui.theme import Role
from poecoach.ui.widgets import Job, JobSignals, v4_label

log = logging.getLogger(__name__)

WORKING = "Working it out"
CANT_TELL = "Can't tell for this item"
FAILED = "Didn't work. Try again."
NOTHING = "No single stat adds much here"
HOW = "Middle rolls for your level, each added alone"


def gain_text(gain: Any) -> str:
    numbers = ((gain.dps_pct, "DPS"), (gain.ehp_pct, "EHP"), (gain.movement_pct, "speed"))
    return " · ".join(f"{pct_text(n)} {what}" for n, what in numbers if n and abs(n) >= 0.5)


class BestStats(Popup):
    """Asks PoB as soon as it is made; closing it stops the asking."""

    filled = Signal()  # its size changed

    def __init__(self, services: Any, slot: str, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAccessibleName("Best stats")
        lay = QVBoxLayout(self)
        lay.addWidget(v4_label("Best stats", Role.HEADING, height=22))
        self.said = v4_label(WORKING, Role.SMALL, "text2")
        self.said.setWordWrap(True)
        lay.addWidget(self.said)
        self.rows = QGridLayout()
        self.rows.setHorizontalSpacing(12)
        self.rows.setColumnStretch(0, 1)
        lay.addLayout(self.rows)
        self._stop = threading.Event()
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_done)
        stop = self._stop

        def ask() -> Any:
            return services.best_stats(slot, lambda: not stop.is_set())

        QThreadPool.globalInstance().start(Job("best", ask, self._signals))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._stop.set()
        super().closeEvent(event)

    def _on_done(self, _tag: str, ranking: Any, error: Exception | None) -> None:
        if self._stop.is_set():
            return
        if error is not None:
            log.error("best stats failed", exc_info=error)
        gains = ranking.gains if ranking is not None else ()
        for i, gain in enumerate(gains):
            line = v4_label("\n".join(gain.lines), Role.BODY)
            line.setWordWrap(True)
            number = v4_label(gain_text(gain), Role.VALUE, "good")
            number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            self.rows.addWidget(line, i, 0)
            self.rows.addWidget(number, i, 1)
        said = FAILED if error is not None else CANT_TELL if ranking is None else NOTHING
        self.said.setText(HOW if gains else said)
        self.filled.emit()
