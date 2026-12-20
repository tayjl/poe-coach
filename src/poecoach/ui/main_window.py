"""Main window: Character shell, placeholder tabs and Settings (Phase 1 UI spec §3)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QByteArray, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from poecoach.ui.my_build import MyBuildPage, describe_build
from poecoach.ui.ornament import OrnamentTabBar
from poecoach.ui.theme import QSS

HOTKEY_ROW_HEIGHT = 28

NOT_SEEN = "Not seen yet"
LATER = "These settings come in a later version."
PLACEHOLDERS = {
    "Tree": "Your passive tree will show here in a later version.",
    "Guide": "Your guide's next steps will show here in a later version.",
    "Items": "Items you copy will show here in a later version.",
}
DEFAULT_SIZE = (1180, 760)
MIN_SIZE = (960, 640)
NO_KEY = "Record a hotkey. Until then the card shows when you copy an item."
ENGINE_OFF = "◆ Exact numbers are off. Go to Settings → Engine to download."
ENGINE_NOTE = (
    "MIT licence. Downloaded from the official PoB2 GitHub release and checked before use. "
    "Updates only when you click."
)
ENGINE_FAILED = "The engine step stopped unexpectedly. Try again."
LEGACY_STATE = {
    "installed": "Installed.",
    "not_installed": "Not installed.",
    "unavailable": "Needs the engine first.",
}
LEGACY_FAILED = "Couldn't change the legacy tree. Check your connection and try again."
LEGACY_WARNING = (
    "This adds the passive tree from before Path of Exile 2 1.0 (0.5), so builds saved on it "
    "can still be checked. These builds are outdated for 1.0: nodes, ascendancies and numbers "
    "may not match the current game. Use it only to look at old builds. Download: about 400 KB."
)
MIB = 1024 * 1024
log = logging.getLogger(__name__)
NEEDS_MODIFIER = (
    "Add Ctrl, Alt or Shift so the key doesn't clash with the game. F-keys work on their own."
)

_QT_F1, _QT_F24 = Qt.Key.Key_F1.value, Qt.Key.Key_F24.value


def check_hotkey(seq: QKeySequence) -> str | None:
    """The spec's static rejection rules. None means the chord is acceptable."""
    if seq.isEmpty():
        return NO_KEY
    combo = seq[0]
    key, mods = combo.key(), combo.keyboardModifiers()
    name = seq.toString(QKeySequence.SequenceFormat.PortableText)
    ctrl, alt = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
    if key == Qt.Key.Key_D and mods in (ctrl, ctrl | alt):
        return f"{name} is used by Exiled Exchange 2. Choose another key."
    if key == Qt.Key.Key_C and mods in (ctrl, ctrl | alt):
        return "Ctrl+C copies items in the game. Choose another key."
    if key == Qt.Key.Key_Escape:
        return "Esc closes the card. Choose another key."
    is_f_key = _QT_F1 <= key.value <= _QT_F24
    if mods == Qt.KeyboardModifier.NoModifier and not is_f_key:
        return NEEDS_MODIFIER
    return None


def _label(text: str, role: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    return lab


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class _EngineSignals(QObject):
    progress = Signal(int, int)
    done = Signal(object)  # the returned EngineStatus, or None if the job raised


class _EngineJob(QRunnable):
    """Runs a blocking facade call (install/rollback) off the UI thread."""

    def __init__(self, work: Callable[[], Any], signals: _EngineSignals) -> None:
        super().__init__()
        self._work = work
        self._signals = signals

    def run(self) -> None:
        try:
            result = self._work()
        except Exception:  # expected failures come back as a status; never crash the pool
            log.exception("engine job failed")
            result = None
        self._signals.done.emit(result)


class NowPanel(QWidget):
    open_engine_settings = Signal()

    def __init__(self) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(12)
        self.build = _label("", "secondary", wrap=True)  # shown in every state
        self.build.setAccessibleName("Current build")
        outer.addWidget(self.build)
        self.stack = QStackedWidget()

        form_page = QWidget()
        fl = QVBoxLayout(form_page)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(12)
        self.name = _label("", "xl")
        self.sub = _label("", "secondary")
        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.values: dict[str, QLabel] = {}
        for key in ("Act", "Zone", "Guide stage", "Deaths this session"):
            self.values[key] = _label("", "lg")
            form.addRow(_label(key, "secondary"), self.values[key])
        fl.addWidget(self.name)
        fl.addWidget(self.sub)
        fl.addLayout(form)
        self.engine_frame = QFrame()
        self.engine_frame.setObjectName("engine")
        el = QHBoxLayout(self.engine_frame)
        el.setContentsMargins(12, 12, 12, 12)
        self.engine_text = _label("", wrap=True)
        self.engine_button = QPushButton("Open Engine settings")
        self.engine_button.clicked.connect(self.open_engine_settings)
        el.addWidget(self.engine_text, 1)
        el.addWidget(self.engine_button)
        fl.addWidget(self.engine_frame)

        empty_page = QWidget()
        ell = QVBoxLayout(empty_page)
        ell.setContentsMargins(0, 0, 0, 0)
        ell.setSpacing(12)
        self.empty_title = _label("", "xl")
        self.empty_body = _label("", "secondary", wrap=True)
        ell.addWidget(self.empty_title)
        ell.addWidget(self.empty_body)
        ell.addStretch(1)

        self.stack.addWidget(form_page)
        self.stack.addWidget(empty_page)
        outer.addWidget(self.stack)
        outer.addStretch(1)  # Phase 4 adds "Next" actions and resist bars here

    def _set_value(self, key: str, text: str | None) -> None:
        lab = self.values[key]
        lab.setText(text if text else NOT_SEEN)
        lab.setProperty("role", "lg" if text else "muted")
        _repolish(lab)

    def update_state(self, live: Any, log_found: bool = True) -> None:
        """Re-render from a LiveState. Never touches focus."""
        self.build.setText(describe_build(getattr(live, "gear", None)))
        if not log_found:
            self.empty_title.setText("Can't find the game log")
            self.empty_body.setText(
                "poe-coach looks for Client.txt in your Steam or standalone Path of Exile 2 "
                "folder. Start the game once, then restart poe-coach."
            )
            self.stack.setCurrentIndex(1)
            return
        if live is None or not live.character:
            self.empty_title.setText("Waiting for Path of Exile 2")
            self.empty_body.setText(
                "Play a character and poe-coach picks it up from the game log. Nothing to set up."
            )
            self.stack.setCurrentIndex(1)
            return
        self.stack.setCurrentIndex(0)
        self.name.setText(live.character)
        sub = [live.class_, f"Level {live.level}" if live.level is not None else None]
        self.sub.setText(" · ".join(s for s in sub if s) or NOT_SEEN)
        self._set_value("Act", f"Act {live.act}" if live.act is not None else None)
        self._set_value("Zone", live.zone)
        self._set_value("Guide stage", getattr(live, "stage_label", None))
        self._set_value("Deaths this session", str(live.deaths_session))

    def set_engine(self, status: Any) -> None:
        """The engine line comes only from the facade's engine_status, never the live tick."""
        if status.state in ("ready", "update_available"):
            text = f"✓ Exact numbers on · Path of Building 2 {status.active_version or ''}"
            self.engine_text.setText(text.strip())
            self.engine_button.setVisible(False)
        else:
            self.engine_text.setText(ENGINE_OFF)
            self.engine_button.setVisible(True)


class SettingsPanel(QWidget):
    """Left list + pages. Only Card trigger has content in Phase 1."""

    settings_changed = Signal()
    engine_changed = Signal(object)  # the facade's EngineStatus after any refresh

    SECTIONS = ("Card trigger", "Engine", "My build", "Prices", "AI")

    def __init__(
        self,
        services: Any,
        reload_settings: Callable[[], str | None],
        try_hotkey: Callable[[str], str | None],
    ) -> None:
        super().__init__()
        self._services = services
        self._reload = reload_settings
        self._try_hotkey = try_hotkey
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 24, 24, 24)
        row.setSpacing(16)
        self.sections = QListWidget()
        self.sections.setFixedWidth(160)
        self.sections.addItems(self.SECTIONS)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_card_trigger())
        self.pages.addWidget(self._build_engine())
        self.my_build = MyBuildPage(services)
        self.pages.addWidget(self.my_build)
        for _ in self.SECTIONS[3:]:
            page = QWidget()
            QVBoxLayout(page).addWidget(_label(LATER, "secondary"), 0, Qt.AlignmentFlag.AlignTop)
            self.pages.addWidget(page)
        self.sections.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.sections.setCurrentRow(0)
        row.addWidget(self.sections)
        row.addWidget(self.pages, 1)

    def _build_card_trigger(self) -> QWidget:
        s = self._services
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox("Show the card")
        g = QVBoxLayout(group)
        g.setSpacing(6)
        self.copy_radio = QRadioButton("When I copy an item")
        self.hotkey_radio = QRadioButton("Only when I press my hotkey")
        g.addWidget(self.copy_radio)
        g.addWidget(
            _label(
                "Copy an item in Path of Exile 2 (Ctrl+C or Ctrl+Alt+C) and the card appears "
                "beside your cursor.",
                "help",
                True,
            )
        )
        g.addWidget(self.hotkey_radio)
        g.addWidget(
            _label(
                "Copy the item first, then press your hotkey. The card shows the item you "
                "copied in the last 30 seconds.",
                "help",
                True,
            )
        )
        self.hotkey_row = QWidget()
        hr = QHBoxLayout(self.hotkey_row)
        hr.setContentsMargins(0, 0, 0, 0)
        hr.addWidget(_label("Hotkey (click the box, then press a key)", "secondary"))
        self.key_edit = QKeySequenceEdit()
        self.key_edit.setMaximumSequenceLength(1)
        # Without this the QSS border of a QKeySequenceEdit never paints.
        self.key_edit.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.key_edit.setAccessibleName("Hotkey")
        # QKeySequenceEdit has no placeholder API (its inner line edit resets it), so the hint
        # lives in the label and tooltip.
        self.key_edit.setToolTip("Click here, then press a key")
        self.clear_button = QPushButton("Clear")
        self.clear_button.setAccessibleName("Clear hotkey")
        self.clear_button.setProperty("compact", True)  # QSS: no min-height/padding growth
        for control in (self.key_edit, self.clear_button):
            control.setFixedHeight(HOTKEY_ROW_HEIGHT)  # same height as the radios (24 + 2×2)
        inner = self.key_edit.findChild(QLineEdit)
        if inner is not None:  # the focus ring is drawn on the whole field, not the inner edit
            inner.installEventFilter(self)
        hr.addWidget(self.key_edit, 1)
        hr.addWidget(self.clear_button)
        g.addWidget(self.hotkey_row)
        self.status = _label("", "secondary", True)
        g.addWidget(self.status)
        self.esc_check = QCheckBox("Let Esc close the card")
        g.addWidget(self.esc_check)
        g.addWidget(
            _label(
                "While the card is showing, Esc closes it and the game doesn't get that key "
                "press. Turn this off and the card closes when you move the mouse away or "
                "after 10 seconds.",
                "help",
                True,
            )
        )
        outer.addWidget(group)
        outer.addStretch(1)

        hotkey_mode = s.get_setting("card.trigger", "copy") == "hotkey"
        (self.hotkey_radio if hotkey_mode else self.copy_radio).setChecked(True)
        saved = s.get_setting("card.hotkey", "") or ""
        self.key_edit.setKeySequence(QKeySequence(saved))
        self.esc_check.setChecked(bool(s.get_setting("card.esc_closes", True)))
        self._show_status(saved, None)
        self.hotkey_row.setEnabled(hotkey_mode)

        self.copy_radio.toggled.connect(self._on_mode)
        self.key_edit.editingFinished.connect(self._on_key)
        self.clear_button.clicked.connect(self._on_clear)
        self.esc_check.toggled.connect(self._on_esc)
        QWidget.setTabOrder(self.copy_radio, self.hotkey_radio)
        QWidget.setTabOrder(self.hotkey_radio, self.key_edit)
        QWidget.setTabOrder(self.key_edit, self.clear_button)
        QWidget.setTabOrder(self.clear_button, self.esc_check)
        return page

    # -- Engine -------------------------------------------------------------------------------

    def _build_engine(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox("Path of Building 2 engine")
        g = QVBoxLayout(group)
        g.setSpacing(6)
        self.engine_name = _label("", "lg")
        self.engine_state = _label("", "secondary", True)
        self.engine_note = _label(ENGINE_NOTE, "help", True)
        g.addWidget(self.engine_name)
        g.addWidget(self.engine_state)
        row = QHBoxLayout()
        self.engine_primary = QPushButton("Download")
        self.engine_rollback = QPushButton("Roll back")
        row.addWidget(self.engine_primary)
        row.addWidget(self.engine_rollback)
        row.addStretch(1)
        g.addLayout(row)
        self.engine_progress_row = QWidget()
        pr = QHBoxLayout(self.engine_progress_row)
        pr.setContentsMargins(0, 0, 0, 0)
        self.engine_bar = QProgressBar()
        self.engine_bar.setAccessibleName("Engine download progress")
        self.engine_bar.setTextVisible(False)
        self.engine_progress_text = _label("", "secondary")
        self.engine_cancel = QPushButton("Cancel")
        pr.addWidget(self.engine_bar, 1)
        pr.addWidget(self.engine_progress_text)
        pr.addWidget(self.engine_cancel)
        self.engine_progress_row.setVisible(False)
        g.addWidget(self.engine_progress_row)
        g.addWidget(self.engine_note)
        outer.addWidget(group)
        outer.addWidget(self._build_legacy())
        outer.addStretch(1)

        self._engine_cancel = threading.Event()
        self._engine_busy = False
        self._engine_primary_ok = False
        self._engine_signals = _EngineSignals()
        self._engine_signals.progress.connect(self._on_engine_progress)
        self._engine_signals.done.connect(self._on_engine_done)
        self.engine_primary.clicked.connect(self._on_engine_install)
        self.engine_rollback.clicked.connect(self._on_engine_rollback)
        self.engine_cancel.clicked.connect(self._engine_cancel.set)
        QWidget.setTabOrder(self.engine_primary, self.engine_rollback)
        QWidget.setTabOrder(self.engine_rollback, self.engine_cancel)
        self.refresh_engine()
        return page

    def refresh_engine(self, status: Any = None) -> None:
        """Re-render the Engine section from the facade (or from a status just returned)."""
        if status is None:
            status = self._services.engine_status()
        self.engine_status = status
        state = status.state
        self.engine_name.setText(
            f"Path of Building 2 · {status.active_version}"
            if status.active_version
            else "Path of Building 2 · Not installed"
        )
        self.engine_state.setText(status.message)
        label, enabled = {
            "not_installed": (f"Download ({status.download_bytes / MIB:.0f} MiB)", True),
            "update_available": (f"Update to {status.pinned_version}", True),
            "broken": ("Re-download", True),
        }.get(state, ("Up to date", False))
        self.engine_primary.setText(label)
        self._engine_primary_ok = enabled
        self.engine_rollback.setText(f"Roll back to {status.previous_version}")
        self.engine_rollback.setVisible(bool(status.previous_version))
        self._sync_job_buttons()
        self.engine_changed.emit(status)
        self.refresh_legacy()

    # -- Legacy 0.5 passive tree add-on ---------------------------------------------------------

    def _build_legacy(self) -> QWidget:
        group = QGroupBox("Legacy passive tree (0.5)")
        g = QVBoxLayout(group)
        g.setSpacing(6)
        self.legacy_state = _label("", "secondary", True)
        g.addWidget(self.legacy_state)
        row = QHBoxLayout()
        self.legacy_install = QPushButton("Install legacy 0.5 tree…")
        self.legacy_remove = QPushButton("Remove")
        row.addWidget(self.legacy_install)
        row.addWidget(self.legacy_remove)
        row.addStretch(1)
        g.addLayout(row)
        self.legacy_progress_row = QWidget()
        pr = QHBoxLayout(self.legacy_progress_row)
        pr.setContentsMargins(0, 0, 0, 0)
        self.legacy_bar = QProgressBar()
        self.legacy_bar.setAccessibleName("Legacy tree download progress")
        self.legacy_bar.setTextVisible(False)
        self.legacy_cancel = QPushButton("Cancel")
        self.legacy_cancel.setAccessibleName("Cancel legacy tree download")
        self.legacy_install.setAccessibleName("Install legacy 0.5 passive tree")
        self.legacy_remove.setAccessibleName("Remove legacy 0.5 passive tree")
        self.legacy_state.setAccessibleName("Legacy passive tree status")
        pr.addWidget(self.legacy_bar, 1)
        pr.addWidget(self.legacy_cancel)
        self.legacy_progress_row.setVisible(False)
        g.addWidget(self.legacy_progress_row)

        self._legacy_cancel = threading.Event()
        self._legacy_busy = False
        self._legacy_status = "unavailable"
        self._legacy_signals = _EngineSignals()
        self._legacy_signals.progress.connect(self._on_legacy_progress)
        self._legacy_signals.done.connect(self._on_legacy_done)
        self.legacy_install.clicked.connect(self._on_legacy_install)
        self.legacy_remove.clicked.connect(self._on_legacy_remove)
        self.legacy_cancel.clicked.connect(self._legacy_cancel.set)
        QWidget.setTabOrder(self.legacy_install, self.legacy_remove)
        QWidget.setTabOrder(self.legacy_remove, self.legacy_cancel)
        return group

    def refresh_legacy(self, status: str | None = None, message: str | None = None) -> None:
        if status is None:
            status = self._services.legacy_tree_status()
        self._legacy_status = status
        installed = status == "installed"
        # "✕ " so an error isn't signalled by colour alone (same glyph as the hotkey status).
        self.legacy_state.setText(
            f"✕ {message}" if message else LEGACY_STATE.get(status, LEGACY_STATE["unavailable"])
        )
        self.legacy_state.setProperty("role", "error" if message else "secondary")
        _repolish(self.legacy_state)
        self.legacy_install.setVisible(not installed)
        self.legacy_remove.setVisible(installed)
        self._sync_job_buttons()

    def _sync_job_buttons(self) -> None:
        """Engine and legacy jobs share the install lock: no button starts while either runs."""
        busy = self._engine_busy or self._legacy_busy
        self.engine_primary.setEnabled(self._engine_primary_ok and not busy)
        self.engine_rollback.setEnabled(not busy)
        self.legacy_install.setEnabled(self._legacy_status == "not_installed" and not busy)
        self.legacy_remove.setEnabled(not busy)

    def _confirm_legacy(self) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Legacy 0.5 passive tree")
        box.setText(LEGACY_WARNING)
        accept = box.addButton("Install anyway", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is accept

    def _on_legacy_install(self) -> None:
        if not self._confirm_legacy():
            return
        self._services.record_legacy_tree_consent()
        self._legacy_cancel.clear()
        self._set_legacy_busy(True)
        self.legacy_bar.setRange(0, 0)
        self.legacy_cancel.setFocus()
        sig, cancel, s = self._legacy_signals, self._legacy_cancel, self._services
        QThreadPool.globalInstance().start(
            _EngineJob(
                lambda: s.install_legacy_tree(
                    lambda done, total: sig.progress.emit(done, total), cancel
                ),
                sig,
            )
        )

    def _on_legacy_remove(self) -> None:
        self._set_legacy_busy(True)
        QThreadPool.globalInstance().start(
            _EngineJob(self._services.remove_legacy_tree, self._legacy_signals)
        )

    def _set_legacy_busy(self, busy: bool) -> None:
        self._legacy_busy = busy
        self.legacy_progress_row.setVisible(busy and not self.legacy_remove.isVisibleTo(self))
        self._sync_job_buttons()

    def _on_legacy_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.legacy_bar.setRange(0, total)
            self.legacy_bar.setValue(min(done, total))

    def _on_legacy_done(self, result: Any) -> None:
        had_focus = self.legacy_cancel.hasFocus()
        self._set_legacy_busy(False)
        if result is None:  # the job raised unexpectedly (already logged)
            self.refresh_legacy(message=LEGACY_FAILED)
        else:
            status, message = result  # a message is already plain user-facing words
            self.refresh_legacy(status, message)
        if had_focus:
            (
                self.legacy_remove if self.legacy_remove.isVisibleTo(self) else self.legacy_install
            ).setFocus()

    def _on_engine_install(self) -> None:
        self._engine_cancel.clear()
        self._set_engine_busy(True)
        self.engine_bar.setRange(0, 0)  # busy until the first progress report
        self.engine_progress_text.setText("")
        self.engine_cancel.setFocus()
        sig, cancel, s = self._engine_signals, self._engine_cancel, self._services
        self._start_engine_job(
            lambda: s.install_engine(lambda done, total: sig.progress.emit(done, total), cancel)
        )

    def _on_engine_rollback(self) -> None:
        self._set_engine_busy(True)
        self.engine_bar.setRange(0, 0)
        self.engine_progress_text.setText("")
        self._start_engine_job(self._services.rollback_engine)

    def shutdown(self) -> None:
        """App quit: stop a running download so the pool can drain."""
        self._engine_cancel.set()
        self._legacy_cancel.set()

    def _start_engine_job(self, work: Callable[[], Any]) -> None:
        QThreadPool.globalInstance().start(_EngineJob(work, self._engine_signals))

    def _set_engine_busy(self, busy: bool) -> None:
        self._engine_busy = busy
        self.engine_progress_row.setVisible(busy)
        self._sync_job_buttons()

    def _on_engine_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.engine_bar.setRange(0, total)
            self.engine_bar.setValue(min(done, total))
            self.engine_progress_text.setText(f"{done / MIB:.0f} / {total / MIB:.0f} MiB")

    def _on_engine_done(self, status: Any) -> None:
        had_focus = self.engine_cancel.hasFocus()
        self._set_engine_busy(False)
        if status is None:
            self.refresh_engine()
            self.engine_state.setText(ENGINE_FAILED)
        else:
            self.refresh_engine(status)
        if had_focus:
            self.engine_primary.setFocus()

    def _show_status(self, saved: str, error: str | None) -> None:
        hotkey_mode = self.hotkey_radio.isChecked()
        if error is None and hotkey_mode and not saved:
            error = NO_KEY
        if error:
            self.status.setText(f"✕ {error}")
            self.status.setProperty("role", "error")
            self.key_edit.setAccessibleDescription(error)
        else:
            self.status.setText(f"✓ Hotkey set: {saved}" if hotkey_mode and saved else "")
            self.status.setProperty("role", "secondary")
            self.key_edit.setAccessibleDescription("")
        _repolish(self.status)
        self.key_edit.setProperty("invalid", bool(error) and error != NO_KEY)
        _repolish(self.key_edit)

    def eventFilter(self, obj: Any, event: Any) -> bool:
        if event.type() in (event.Type.FocusIn, event.Type.FocusOut):
            self.key_edit.setProperty("focused", event.type() == event.Type.FocusIn)
            _repolish(self.key_edit)
        return super().eventFilter(obj, event)

    def _on_mode(self) -> None:
        hotkey_mode = self.hotkey_radio.isChecked()
        self._services.set_setting("card.trigger", "hotkey" if hotkey_mode else "copy")
        self.hotkey_row.setEnabled(hotkey_mode)
        saved = self._services.get_setting("card.hotkey", "") or ""
        self._show_status(saved, self._reload())
        self.settings_changed.emit()

    def _on_key(self) -> None:
        seq = self.key_edit.keySequence()
        if seq.isEmpty():
            return
        saved = self._services.get_setting("card.hotkey", "") or ""
        text = seq.toString(QKeySequence.SequenceFormat.PortableText)
        error = check_hotkey(seq) or self._try_hotkey(text)
        if error is None:  # a rejected key is never saved; the previous valid one stays
            self._services.set_setting("card.hotkey", text)
            saved = text
        self._show_status(saved, error)
        self.settings_changed.emit()

    def _on_clear(self) -> None:
        self.key_edit.clear()
        self._services.set_setting("card.hotkey", "")
        self._show_status("", self._reload())
        self.settings_changed.emit()

    def _on_esc(self, checked: bool) -> None:
        self._services.set_setting("card.esc_closes", checked)
        self.settings_changed.emit()


class MainWindow(QMainWindow):
    first_hidden_to_tray = Signal()

    def __init__(
        self,
        services: Any,
        reload_settings: Callable[[], str | None] = lambda: None,
        try_hotkey: Callable[[str], str | None] = lambda text: None,
    ) -> None:
        super().__init__()
        self._services = services
        self.setWindowTitle("poe-coach")
        self.setMinimumSize(*MIN_SIZE)
        self.resize(*DEFAULT_SIZE)
        saved = services.get_setting("ui.main_geometry")
        if isinstance(saved, str):  # a bad value just leaves the default size
            self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii", "ignore")))
        self.setStyleSheet(QSS)
        self.tabs = QTabWidget()
        self.tabs.setTabBar(OrnamentTabBar())
        # `now` is the Character tab's content until step 3.2 builds the real view.
        self.now = NowPanel()
        self.settings = SettingsPanel(services, reload_settings, try_hotkey)
        self.tabs.addTab(self.now, "Character")
        for name, text in PLACEHOLDERS.items():
            page = QWidget()
            label = _label(text, "muted")
            label.setAccessibleName(f"{name} (coming soon)")
            QVBoxLayout(page).addWidget(label, 0, Qt.AlignmentFlag.AlignCenter)
            self.tabs.addTab(page, name)
        self.tabs.addTab(self.settings, "Settings")
        for i in range(self.tabs.count()):
            self.tabs.tabBar().setAccessibleTabName(i, self.tabs.tabText(i))
        self.setCentralWidget(self.tabs)
        self.now.open_engine_settings.connect(lambda: self.show_settings("Engine"))
        self.settings.engine_changed.connect(self.now.set_engine)
        self.now.set_engine(services.engine_status())

    def show_settings(self, section: str = "Card trigger") -> None:
        self.tabs.setCurrentWidget(self.settings)
        self.settings.sections.setCurrentRow(SettingsPanel.SECTIONS.index(section))
        self.show()
        self.raise_()
        self.activateWindow()

    def refresh(self, live: Any, log_found: bool = True) -> None:
        self.now.update_state(live, log_found)
        self.settings.my_build.refresh(live)
        self.now.set_engine(self._services.engine_status())  # no network; picks up broken/rollback

    def save_geometry(self) -> None:
        data = bytes(self.saveGeometry().toBase64().data()).decode("ascii")
        self._services.set_setting("ui.main_geometry", data)

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.save_geometry()
        self.hide()
        if not self._services.get_setting("ui.tray_hint_shown", False):
            self._services.set_setting("ui.tray_hint_shown", True)
            self.first_hidden_to_tray.emit()
