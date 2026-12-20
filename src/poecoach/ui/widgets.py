"""Small shared helpers for the Character-tab modules (labels, QSS properties, worker jobs)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Signal
from PySide6.QtWidgets import QLabel, QWidget


def make_label(
    text: str = "",
    role: str | None = None,
    tone: str | None = None,
    wrap: bool = False,
    name: str | None = None,
) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    if tone:
        lab.setProperty("tone", tone)
    lab.setWordWrap(wrap)
    if name:
        lab.setAccessibleName(name)
    return lab


def set_props(widget: QWidget, **props: Any) -> None:
    """Set dynamic QSS properties and re-polish only when one actually changed."""
    changed = False
    for key, value in props.items():
        if widget.property(key) != value:
            widget.setProperty(key, value)
            changed = True
    if changed:
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class JobSignals(QObject):
    finished = Signal(str, object, object)  # tag, result, the exception (or None)


class Job(QRunnable):
    """Runs a blocking services call off the UI thread; the outcome comes back by signal."""

    def __init__(self, tag: str, fn: Callable[[], Any], signals: JobSignals) -> None:
        super().__init__()
        self._tag, self._fn, self._signals = tag, fn, signals

    def run(self) -> None:
        try:
            result, error = self._fn(), None
        except Exception as e:  # shown to the user; never crash the pool thread
            result, error = None, e
        self._signals.finished.emit(self._tag, result, error)
