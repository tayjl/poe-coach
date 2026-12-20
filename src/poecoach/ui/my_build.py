"""Settings → My build: where your gear comes from (verdict-engine §5.2-5.4, §9)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import PobCodeError

NO_BUILD = "No build yet. Sync a PoB2 save or paste a PoB code."
SOURCES = {
    "save": "from a PoB2 save",
    "code": "from a pasted PoB code",
    "clipboard": "from the clipboard",
}
SYNC_MESSAGES = {
    "updated": "✓ Updated from your latest save.",
    "unchanged": "✓ Already up to date.",
    "none": "✕ No PoB2 save found. Check the folder below, or paste a PoB code.",
}
NO_FOLDER = "No Path of Building (PoE2) folder found."
NO_SAVES = "No saves found in the PoB2 Builds folder."
WORKING = "Working…"
UNEXPECTED = "✕ Something went wrong. See the log."

log = logging.getLogger(__name__)


class _Signals(QObject):
    finished = Signal(str, object, object)  # tag, result, the exception (or None)


class _Task(QRunnable):
    """Runs a services call off the UI thread; the page gets the outcome by queued signal."""

    def __init__(self, tag: str, fn: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self._tag, self._fn, self._signals = tag, fn, signals

    def run(self) -> None:
        try:
            result, error = self._fn(), None
        except Exception as e:  # shown on the page; never crash the pool thread
            result, error = None, e
        self._signals.finished.emit(self._tag, result, error)


def _label(text: str, role: str | None = None) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(True)
    return lab


def describe_build(ref: Any) -> str:
    """'Name · Level 42 · from a PoB2 save' for a SnapshotRef, or the no-build hint."""
    if ref is None:
        return NO_BUILD
    parts = [ref.name or "Unnamed build"]
    if ref.level_at is not None:
        parts.append(f"Level {ref.level_at}")
    parts.append(SOURCES.get(ref.source, ref.source))
    return " · ".join(parts)


def _set_message(lab: QLabel, text: str, error: bool) -> None:
    lab.setText(text)
    lab.setProperty("role", "error" if error else "secondary")
    lab.style().unpolish(lab)
    lab.style().polish(lab)


class MyBuildPage(QWidget):
    def __init__(self, services: Any, pool: QThreadPool | None = None) -> None:
        super().__init__()
        self._services = services
        self._pool = pool or QThreadPool.globalInstance()
        self._signals = _Signals()  # no parent: a running task may outlive the page
        self._signals.finished.connect(self._on_finished)
        self._saves_seq = 0
        self._paste_widgets: dict[str, tuple[QPlainTextEdit, QPushButton, QLabel]] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._build_current())
        outer.addWidget(self._build_saves())
        outer.addWidget(self._build_paste("mine"))
        outer.addWidget(self._build_paste("guide"))
        outer.addStretch(1)
        self.refresh_saves()

    # -- current build + sync -----------------------------------------------------------------

    def _build_current(self) -> QWidget:
        group = QGroupBox("Current build")
        g = QVBoxLayout(group)
        self.current = _label(NO_BUILD, "lg")
        self.current.setAccessibleName("Current build")
        self.sync_button = QPushButton("Sync now")
        self.sync_button.setAccessibleName("Sync my build from the newest PoB2 save")
        self.sync_message = _label("", "secondary")
        self.sync_message.setAccessibleName("Sync result")
        row = QHBoxLayout()
        row.addWidget(self.sync_button)
        row.addStretch(1)
        g.addWidget(self.current)
        g.addLayout(row)
        g.addWidget(self.sync_message)
        self.sync_button.clicked.connect(self._on_sync)
        return group

    def refresh(self, live: Any) -> None:
        """From the 1 s tick: show the build in LiveState.gear."""
        self._show_build(getattr(live, "gear", None))

    def _show_build(self, ref: Any) -> None:
        text = describe_build(ref)
        if text != self.current.text():
            self.current.setText(text)

    def _run(self, tag: str, fn: Callable[[], Any]) -> None:
        self._pool.start(_Task(tag, fn, self._signals))

    def _on_finished(self, tag: str, result: Any, error: Exception | None) -> None:
        if tag == "sync":
            self.sync_button.setEnabled(True)
            if error:
                log.error("sync failed", exc_info=error)
                _set_message(self.sync_message, UNEXPECTED, True)
                return
            text = SYNC_MESSAGES.get(result, result)
            if result == "none":  # say where we looked, so a wrong folder is obvious
                folder = self._services.my_build_folder()
                text += f" Looked in: {folder}" if folder else f" {NO_FOLDER}"
            _set_message(self.sync_message, text, result == "none")
            self._show_build(self._services.live_state().gear)
        elif tag.startswith("saves:"):
            if int(tag[6:]) == self._saves_seq:  # a newer listing supersedes this one
                self._fill_saves(result or [])
        else:
            self._paste_done(tag, result, error)

    def _on_sync(self) -> None:
        self.sync_button.setEnabled(False)
        _set_message(self.sync_message, WORKING, False)
        self._run("sync", self._services.sync_my_build)

    # -- save picker and folder ---------------------------------------------------------------

    def _build_saves(self) -> QWidget:
        s = self._services
        group = QGroupBox("PoB2 saves")
        g = QVBoxLayout(group)
        self.newest_radio = QRadioButton("Follow my newest save")
        self.file_radio = QRadioButton("Follow one save")
        self.save_combo = QComboBox()
        self.save_combo.setAccessibleName("Save to follow")
        self.folder_edit = QLineEdit(s.get_setting("mybuild.folder") or "")
        self.folder_edit.setAccessibleName("PoB2 Builds folder")
        self.folder_edit.setPlaceholderText("Automatic: your PoB2 Builds folder")
        self.saves_message = _label("", "secondary")
        for w in (self.newest_radio, self.file_radio, self.save_combo):
            g.addWidget(w)
        g.addWidget(_label("Builds folder (leave empty to find it automatically)", "secondary"))
        g.addWidget(self.folder_edit)
        g.addWidget(self.saves_message)
        (
            self.file_radio if s.get_setting("mybuild.mode") == "file" else self.newest_radio
        ).setChecked(True)
        self.save_combo.setEnabled(self.file_radio.isChecked())
        self.newest_radio.toggled.connect(self._on_mode)
        self.save_combo.activated.connect(self._on_save)
        self.folder_edit.editingFinished.connect(self._on_folder)
        return group

    def refresh_saves(self) -> None:
        """Re-list the saves the picker offers; keeps the chosen one selected."""
        self._saves_seq += 1
        self._run(f"saves:{self._saves_seq}", self._services.list_my_build_saves)

    def _fill_saves(self, saves: list[Any]) -> None:
        chosen = self._services.get_setting("mybuild.file")
        self.save_combo.clear()
        for path in saves:
            self.save_combo.addItem(path.name, str(path))
        index = self.save_combo.findData(str(chosen)) if chosen else -1
        self.save_combo.setCurrentIndex(index)
        self.saves_message.setText("" if saves else NO_SAVES)

    def _on_mode(self) -> None:
        file_mode = self.file_radio.isChecked()
        self._services.set_setting("mybuild.mode", "file" if file_mode else "newest")
        self.save_combo.setEnabled(file_mode)

    def _on_save(self, index: int) -> None:
        self._services.set_setting("mybuild.file", self.save_combo.itemData(index))

    def _on_folder(self) -> None:
        self._services.set_setting("mybuild.folder", self.folder_edit.text().strip() or None)
        self.refresh_saves()

    # -- pasted PoB codes ---------------------------------------------------------------------

    def _build_paste(self, role: str) -> QWidget:
        mine = role == "mine"
        group = QGroupBox("Paste PoB code for my build" if mine else "Paste PoB code for my guide")
        g = QVBoxLayout(group)
        box = QPlainTextEdit()
        box.setAccessibleName("PoB code for my build" if mine else "PoB code for my guide")
        box.setPlaceholderText("Paste a PoB2 code or its XML here")
        box.setFixedHeight(64)
        button = QPushButton("Use as my build" if mine else "Use as my guide")
        message = _label("", "secondary")
        message.setAccessibleName("Paste result")
        g.addWidget(box)
        row = QHBoxLayout()
        row.addWidget(button)
        if not mine:
            self.pin_check = QCheckBox("Pin this guide")
            self.pin_check.setToolTip("Keep this guide even when the game loads other builds")
            self.pin_check.setChecked(self._services.get_setting("guide.pinned") is True)
            self.pin_check.toggled.connect(
                lambda on: self._services.set_setting("guide.pinned", on)
            )
            row.addWidget(self.pin_check)
        row.addStretch(1)
        g.addLayout(row)
        g.addWidget(message)
        if mine:
            self.mine_box, self.mine_button, self.mine_message = box, button, message
        else:
            self.guide_box, self.guide_button, self.guide_message = box, button, message
        self._paste_widgets[role] = (box, button, message)
        button.clicked.connect(lambda: self._on_paste(role))
        return group

    def _on_paste(self, role: str) -> None:
        box, button, message = self._paste_widgets[role]
        text = box.toPlainText()
        button.setEnabled(False)
        _set_message(message, WORKING, False)
        self._run(role, lambda: self._services.paste_pob_code(text, role=role))

    def _paste_done(self, role: str, ref: Any, error: Exception | None) -> None:
        box, button, message = self._paste_widgets[role]
        button.setEnabled(True)
        if isinstance(error, (PobCodeError, ValueError)):  # already user-facing words
            _set_message(message, f"✕ {error}", True)
            return
        if error:
            log.error("paste failed", exc_info=error)
            _set_message(message, UNEXPECTED, True)
            return
        box.clear()
        _set_message(message, f"✓ Using {describe_build(ref)}", False)
        if role == "mine":
            self._show_build(ref)
