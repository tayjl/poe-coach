"""Main window: the page tabs, Settings behind the cog, and the page-data refresh."""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QEvent, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QHideEvent,
    QKeySequence,
    QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from poecoach.platform import autostart
from poecoach.ui import ask, loot, progress, skills, tree
from poecoach.ui.ai_settings import AiSettings
from poecoach.ui.character import CharacterView
from poecoach.ui.game_settings import GameSettings
from poecoach.ui.guidepicker import GuidePicker, guide_files
from poecoach.ui.overlay_settings import OverlaySettings
from poecoach.ui.pairs_page import PairsPage, ctl_button
from poecoach.ui.strip import TitleStrip
from poecoach.ui.theme import QSS, Role
from poecoach.ui.widgets import Job, JobSignals, Radio, set_props, v4_label

HOTKEY_ROW_HEIGHT = 32

# After Character, in tab order. A module's READY says whether it gets a tab.
PAGES = (
    ("Skills", skills, skills.SkillsPage),
    ("Tree", tree, tree.TreePage),
    ("Progress", progress, progress.ProgressPage),
    ("Loot", loot, loot.LootPage),
    ("Ask", ask, ask.AskPage),
)
DEFAULT_SIZE = (1180, 760)
MIN_SIZE = (960, 640)
COMPACT_BELOW = (1100, 700)  # narrower or shorter than this
NATIVE_HELP = (
    "Turn this on if the window won't drag, snap or resize as it should. "
    "poe-coach then uses the normal Windows frame."
)
NO_KEY = "No hotkey yet. The card shows on copy."
ENGINE_NOTE = (
    "MIT licence. Downloaded from the official PoB2 GitHub release and checked before use. "
    "Updates only when you click."
)
NOT_INSTALLED = "No PoB numbers until installed"
ENGINE_FAILED = "The engine step stopped unexpectedly. Try again."
LEGACY_STATE = {
    "installed": "✓ Installed",
    "not_installed": "Not installed",
    "unavailable": "Needs the engine",
}
LEGACY_FAILED = "Couldn't change it. Try again."  # the row has about 300 px at 960
LEGACY_FAILED_TIP = "Couldn't change the legacy tree. Check your connection and try again."
LEGACY_WARNING = (
    "This adds the passive tree from before Path of Exile 2 1.0 (0.5), so builds saved on it "
    "can still be checked. These builds are outdated for 1.0: nodes, ascendancies and numbers "
    "may not match the current game. Use it only to look at old builds. Download: about 400 KB."
)
MIB = 1024 * 1024
log = logging.getLogger(__name__)
NEEDS_MODIFIER = "Add Ctrl, Alt or Shift. F-keys work alone."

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


def _stone(heading: str) -> tuple[QFrame, QVBoxLayout]:
    stone = QFrame()
    stone.setObjectName("panel")
    lay = QVBoxLayout(stone)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(0)
    lay.addWidget(v4_label(heading, Role.HEADING, height=22))
    lay.addSpacing(8)
    return stone, lay


def _scroll_page(page: QWidget) -> QScrollArea:
    """A page scrolls when it is taller than the window; its rows are never squeezed."""
    area = QScrollArea()
    area.setObjectName("pagescroll")
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    area.setWidget(page)
    return area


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


class SettingsPanel(QWidget):
    """One page: Pairs and the open pair on top, Card, Engine and Window below."""

    settings_changed = Signal()
    engine_changed = Signal(object)  # the facade's EngineStatus after any refresh
    engine_download = Signal(bool, int, int)  # running, done, total
    engine_failed = Signal(str)
    native_title_bar_changed = Signal(bool)

    def __init__(
        self,
        services: Any,
        reload_settings: Callable[[], str | None],
        try_hotkey: Callable[[str], str | None],
        try_overlay_hotkey: Callable[[str, str], str | None] = lambda kind, text: None,
    ) -> None:
        super().__init__()
        self.overlay = OverlaySettings(services, try_overlay_hotkey)
        self._services = services
        self._reload = reload_settings
        self._try_hotkey = try_hotkey
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.pairs = PairsPage(services)
        self.pairs.setMinimumHeight(290)  # four saved pairs before the list scrolls
        lay.addWidget(self._build_page())

    def _build_page(self) -> QScrollArea:
        card, engine, window = (
            self._build_card_trigger(),
            self._build_engine(),
            self._build_window(),
        )
        card.layout().addStretch(1)  # it grows with a taller Engine; its rows stay at the top
        self.game = GameSettings(self._services)
        self.ai = AiSettings(self._services)
        self.stones = {
            "pairs": self.pairs.stone,
            "card": card,
            "engine": engine,
            "window": window,
            "game": self.game,
            "overlay": self.overlay,
            "ai": self.ai,
        }
        host = QWidget()
        host.setMaximumWidth(1180)  # a wider window shows ground; fields stop growing
        outer = QVBoxLayout(host)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(4)
        outer.addWidget(self.pairs, 1)
        bottom = QHBoxLayout()
        bottom.setSpacing(4)
        bottom.addWidget(card)
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(engine)
        right.addWidget(window)
        bottom.addLayout(right, 1)
        outer.addLayout(bottom)
        last = QHBoxLayout()
        last.setSpacing(4)
        last.addWidget(self.overlay)
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(self.game)
        right.addWidget(self.ai, 1)
        last.addLayout(right, 1)
        outer.addLayout(last)
        self.area = _scroll_page(host)
        self.area.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        # keyboard order across the stones; each stone orders its own controls
        ed = self.pairs.editor
        for first, second in (
            (self.pairs.add_button, self.pairs.list),
            (self.pairs.list, ed.character),
            (ed.delete_button, self.copy_radio),
            (self.esc_check, self.engine_primary),
            (self.legacy_cancel, self.native_check),
            (self.start_check, self.overlay.key_edit),
            (self.overlay.reset_button, self.game.log_auto),
            (self.game.questions, self.ai.backend),
        ):
            QWidget.setTabOrder(first, second)
        return self.area

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        left = max(412, min(480, self.width() - 700))
        self.stones["card"].setFixedWidth(left)
        self.overlay.setFixedWidth(left)
        self.pairs.set_left(left)

    def open_section(self, key: str) -> None:
        """Scroll a stone into view and put focus where a link to it expects it."""
        if key == "pairs":
            self.area.verticalScrollBar().setValue(0)
            self.pairs.focus_home()
            return
        self.area.ensureWidgetVisible(self.stones[key], 0, 8)
        if key == "engine":
            self._focus_engine()
        elif key == "game":
            self.game.focus_log()
        elif key == "ai":
            self.ai.focus_home()

    def _focus_engine(self) -> None:
        """The Engine stone's first button that can be pressed."""
        buttons = (
            self.engine_primary,
            self.engine_rollback,
            self.engine_cancel,
            self.legacy_install,
            self.legacy_remove,
            self.legacy_cancel,
        )
        for button in buttons:
            if button.isVisibleTo(self) and button.isEnabled():
                button.setFocus()
                break

    def _build_card_trigger(self) -> QWidget:
        s = self._services
        stone, g = _stone("Card")
        self.copy_radio = Radio("On copy")
        self.copy_radio.setAccessibleName("When I copy an item")
        self.copy_radio.setToolTip(
            "When I copy an item. Copy an item in Path of Exile 2 (Ctrl+C or Ctrl+Alt+C) and "
            "the card appears beside your cursor."
        )
        self.hotkey_radio = Radio("On hotkey")
        self.hotkey_radio.setAccessibleName("Only when I press my hotkey")
        self.hotkey_radio.setToolTip(
            "Only when I press my hotkey. Copy the item first, then press your hotkey. The card "
            "shows the item you copied in the last 30 seconds."
        )
        for radio in (self.copy_radio, self.hotkey_radio):
            radio.setFixedHeight(28)
        g.addWidget(self.copy_radio)
        g.addSpacing(4)
        g.addWidget(self.hotkey_radio)
        g.addSpacing(8)
        self.hotkey_row = QWidget()
        hr = QHBoxLayout(self.hotkey_row)
        hr.setContentsMargins(0, 0, 0, 0)
        hr.setSpacing(8)
        caption = v4_label("Hotkey", Role.BODY, "text2", height=32)
        caption.setFixedWidth(100 - 8)
        hr.addWidget(caption)
        self.key_edit = QKeySequenceEdit()
        self.key_edit.setMaximumSequenceLength(1)
        # Without this the QSS border of a QKeySequenceEdit never paints.
        self.key_edit.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.key_edit.setAccessibleName("Hotkey")
        # QKeySequenceEdit has no placeholder API (its inner line edit resets it).
        self.key_edit.setToolTip("Click here, then press a key")
        self.key_edit.setFixedSize(200, HOTKEY_ROW_HEIGHT)
        self.clear_button = ctl_button("Clear")
        self.clear_button.setAccessibleName("Clear hotkey")
        inner = self.key_edit.findChild(QLineEdit)
        if inner is not None:  # the focus ring is drawn on the whole field, not the inner edit
            inner.installEventFilter(self)
        hr.addWidget(self.key_edit)
        hr.addWidget(self.clear_button)
        hr.addStretch(1)
        g.addWidget(self.hotkey_row)
        g.addSpacing(4)
        self.status = v4_label("", Role.SMALL, elide=True, height=18)
        g.addWidget(self.status)
        g.addSpacing(4)
        self.esc_check = QCheckBox("Esc closes card")
        self.esc_check.setAccessibleName("Let Esc close the card")
        self.esc_check.setFixedHeight(28)
        self.esc_check.setToolTip(
            "Let Esc close the card. While the card is showing, Esc closes it and the game "
            "doesn't get that key press. Turn this off and the card closes when you move the "
            "mouse away or after 10 seconds."
        )
        g.addWidget(self.esc_check)

        hotkey_mode = s.get_setting("card.trigger", "copy") == "hotkey"
        (self.hotkey_radio if hotkey_mode else self.copy_radio).setChecked(True)
        self._tab_to_checked_radio()
        self.copy_radio.toggled.connect(self._tab_to_checked_radio)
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
        return stone

    def _tab_to_checked_radio(self) -> None:
        """Tab stops on the checked radio only, so Space there never changes the setting."""
        for radio in (self.copy_radio, self.hotkey_radio):
            policy = Qt.FocusPolicy.StrongFocus if radio.isChecked() else Qt.FocusPolicy.ClickFocus
            radio.setFocusPolicy(policy)

    def _build_window(self) -> QWidget:
        stone, g = _stone("Window")
        self.native_check = QCheckBox("Windows title bar")
        self.native_check.setAccessibleName("Use the Windows title bar")
        self.native_check.setFixedHeight(28)
        self.native_check.setToolTip(f"Use the Windows title bar. {NATIVE_HELP}")
        self.native_check.setChecked(bool(self._services.get_setting("ui.native_title_bar", True)))
        self.start_check = QCheckBox("Start with Windows")
        self.start_check.setFixedHeight(28)
        self.start_check.setToolTip("Start with Windows. It waits in the tray, without a window.")
        self.start_check.setChecked(autostart.is_enabled())
        self.start_check.setVisible(autostart.is_available())
        self.start_error = v4_label("", Role.SMALL, "bad", elide=True, height=28)
        row = QHBoxLayout()
        row.setSpacing(24)
        row.addWidget(self.native_check)
        row.addWidget(self.start_check)
        row.addWidget(self.start_error, 1)
        g.addLayout(row)
        self.native_check.toggled.connect(self._on_native)
        self.start_check.clicked.connect(self._on_start)
        QWidget.setTabOrder(self.native_check, self.start_check)
        return stone

    def _on_start(self, checked: bool) -> None:
        error = autostart.set_enabled(checked)
        self.start_error.setText(f"? {error}" if error else "")
        self.start_check.setChecked(autostart.is_enabled())  # Windows has the last word

    def _on_native(self, checked: bool) -> None:
        self._services.set_setting("ui.native_title_bar", checked)
        self.native_title_bar_changed.emit(checked)

    # -- Engine -------------------------------------------------------------------------------

    def _build_engine(self) -> QWidget:
        stone, g = _stone("Engine")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.engine_name = v4_label("", Role.BODY, elide=True, height=32)
        self.engine_name.setToolTip(ENGINE_NOTE)
        self.engine_primary = ctl_button("Download")
        self.engine_primary.setToolTip(ENGINE_NOTE)
        self.engine_rollback = ctl_button("Roll back")
        row.addWidget(self.engine_name, 1)
        self.engine_current = v4_label("Up to date", Role.SMALL, "text2", height=32)
        row.addWidget(self.engine_primary)
        row.addWidget(self.engine_current)
        row.addWidget(self.engine_rollback)
        g.addLayout(row)
        g.addSpacing(4)
        # the note and the progress bar take turns in one slot, so no state moves the page
        slot = QWidget()
        slot.setFixedHeight(32)
        sl = QVBoxLayout(slot)
        sl.setContentsMargins(0, 0, 0, 0)
        self.engine_state = v4_label("", Role.SMALL, "text2", elide=True, height=18)
        sl.addWidget(self.engine_state)
        self.engine_progress_row = QWidget()
        pr = QHBoxLayout(self.engine_progress_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(8)
        self.engine_bar = QProgressBar()
        self.engine_bar.setAccessibleName("Engine download progress")
        self.engine_bar.setTextVisible(False)
        self.engine_bar.setFixedHeight(8)
        self.engine_bar.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.engine_progress_text = v4_label("", Role.SMALL, "text2")
        self.engine_cancel = ctl_button("Cancel")
        pr.addWidget(self.engine_bar, 1)
        pr.addWidget(self.engine_progress_text)
        pr.addWidget(self.engine_cancel)
        self.engine_progress_row.setVisible(False)
        sl.addWidget(self.engine_progress_row)
        g.addWidget(slot)
        g.addSpacing(4)
        self._build_legacy(g)

        self._engine_cancel = threading.Event()
        self._engine_busy = False
        self._engine_before: str | None = None  # the version a rollback started from
        self._engine_primary_ok = False
        self._engine_signals = _EngineSignals()
        self._engine_signals.progress.connect(self._on_engine_progress)
        self._engine_signals.done.connect(self._on_engine_done)
        self.engine_primary.clicked.connect(self._on_engine_install)
        self.engine_rollback.clicked.connect(self._on_engine_rollback)
        self.engine_cancel.clicked.connect(self._engine_cancel.set)
        QWidget.setTabOrder(self.engine_primary, self.engine_rollback)
        QWidget.setTabOrder(self.engine_rollback, self.engine_bar)
        QWidget.setTabOrder(self.engine_bar, self.engine_cancel)
        QWidget.setTabOrder(self.engine_cancel, self.legacy_install)
        self.refresh_engine()
        return stone

    def refresh_engine(self, status: Any = None, failed: bool = False) -> None:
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
        message = status.message
        if state == "not_installed" and message.startswith("Engine not installed"):
            message = NOT_INSTALLED  # the size is on the button; say what is missing
        # an up-to-date engine says so beside its name: no second line
        note = message if failed or state != "ready" else ""
        self._show_engine_note(note, failed or state == "broken")
        label, enabled = {
            "not_installed": (f"Download · {status.download_bytes / MIB:.0f} MiB", True),
            "update_available": (f"Update to {status.pinned_version}", True),
            "broken": ("Re-download", True),
        }.get(state, ("Up to date", False))
        self.engine_primary.setText(label)
        self._engine_primary_ok = enabled
        self.engine_primary.setVisible(enabled)
        self.engine_current.setVisible(not enabled)
        self.engine_rollback.setText(f"Roll back to {status.previous_version}")
        self.engine_rollback.setVisible(bool(status.previous_version))
        self._sync_job_buttons()
        self.engine_changed.emit(status)
        self.refresh_legacy()

    def _show_engine_note(self, note: str, error: bool) -> None:
        # "✕ " so an error isn't signalled by colour alone
        self.engine_state.setText(f"✕ {note}" if error else note)
        set_props(self.engine_state, tone="bad" if error else "text2")
        self.engine_state.setVisible(bool(note) and not self._engine_busy)

    # -- Legacy 0.5 passive tree add-on ---------------------------------------------------------

    def _build_legacy(self, g: QVBoxLayout) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(v4_label("Legacy tree 0.5", Role.BODY, height=32))
        self.legacy_state = v4_label("", Role.SMALL, elide=True, height=32)
        self.legacy_install = ctl_button("Install…")
        self.legacy_remove = ctl_button("Remove")
        row.addWidget(self.legacy_state, 1)
        row.addWidget(self.legacy_install)
        row.addWidget(self.legacy_remove)
        g.addLayout(row)
        self.legacy_progress_row = QWidget()
        pr = QHBoxLayout(self.legacy_progress_row)
        pr.setContentsMargins(0, 8, 0, 0)
        pr.setSpacing(8)
        self.legacy_bar = QProgressBar()
        self.legacy_bar.setAccessibleName("Legacy tree download progress")
        self.legacy_bar.setTextVisible(False)
        self.legacy_bar.setFixedHeight(8)
        self.legacy_cancel = ctl_button("Cancel")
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

    def refresh_legacy(self, status: str | None = None, message: str | None = None) -> None:
        if status is None:
            status = self._services.legacy_tree_status()
        self._legacy_status = status
        installed = status == "installed"
        detail = LEGACY_FAILED_TIP if message == LEGACY_FAILED else ""
        self.legacy_state.setToolTip(detail)  # before the text, so eliding can't replace it
        self.legacy_state.setAccessibleDescription(detail)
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

    def start_engine(self) -> None:
        """Setup asks for the download, from another page: the keyboard stays there."""
        if self._engine_primary_ok and not (self._engine_busy or self._legacy_busy):
            self._install_engine()

    def _on_engine_install(self) -> None:
        self._install_engine()
        self.engine_bar.setFocus()  # not Cancel: a second Space on Download must not cancel

    def _install_engine(self) -> None:
        self._engine_before = None  # an install has worked when the engine ends up ready
        self._engine_cancel.clear()
        self._set_engine_busy(True)
        self.engine_bar.setRange(0, 0)  # busy until the first progress report
        self.engine_progress_text.setText("")
        self.engine_download.emit(True, 0, self.engine_status.download_bytes)
        sig, cancel, s = self._engine_signals, self._engine_cancel, self._services
        self._start_engine_job(
            lambda: s.install_engine(lambda done, total: sig.progress.emit(done, total), cancel)
        )

    def _on_engine_rollback(self) -> None:
        self._engine_before = self.engine_status.active_version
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
        self.engine_state.setVisible(not busy and bool(self.engine_state.full_text()))
        self.engine_progress_row.setVisible(busy)
        self._sync_job_buttons()

    def _on_engine_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.engine_bar.setRange(0, total)
            self.engine_bar.setValue(min(done, total))
            self.engine_progress_text.setText(f"{done / MIB:.0f} / {total / MIB:.0f} MiB")
            self.engine_download.emit(True, done, total)

    def _on_engine_done(self, status: Any) -> None:
        self.engine_download.emit(False, 0, 0)
        had_focus = self.engine_cancel.hasFocus() or self.engine_bar.hasFocus()
        self._set_engine_busy(False)
        if status is None:
            self.refresh_engine()
            self._show_engine_note(ENGINE_FAILED, True)
            self.engine_failed.emit(ENGINE_FAILED)
        elif self._engine_before is None:
            failed = status.state != "ready" and not self._engine_cancel.is_set()
            self.refresh_engine(status, failed)
            if failed:
                self.engine_failed.emit(status.message)
        else:
            self.refresh_engine(status, status.active_version == self._engine_before)
        if had_focus:
            self._focus_engine()

    def _show_status(self, saved: str, error: str | None) -> None:
        hotkey_mode = self.hotkey_radio.isChecked()
        if error:
            self.status.setText(f"✕ {error}")
            self.status.setProperty("role", "error")
            self.key_edit.setAccessibleDescription(error)
        else:
            hint = f"✓ Hotkey set: {saved}" if saved else NO_KEY
            self.status.setText(hint if hotkey_mode else "")
            self.status.setProperty("role", "secondary")
            self.key_edit.setAccessibleDescription("")
        _repolish(self.status)
        self.key_edit.setProperty("invalid", bool(error))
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
    page_data_changed = Signal()  # the pages have re-read services.page_data()
    stage_set = Signal()  # the player chose another guide stage
    check_requested = Signal(str)  # Loot: check this item text once more

    def __init__(
        self,
        services: Any,
        reload_settings: Callable[[], str | None] = lambda: None,
        try_hotkey: Callable[[str], str | None] = lambda text: None,
        try_overlay_hotkey: Callable[[str, str], str | None] = lambda kind, text: None,
    ) -> None:
        super().__init__()
        self._services = services
        self._log_found = True
        self._pages: list[QWidget] = []  # filled below; resizeEvent can run first
        self._compact: bool | None = None
        self._page_data: Any = None  # what the pages last showed
        self._page_running = self._page_again = self._closed = False
        self._page_signals = JobSignals()
        self._page_signals.finished.connect(self._on_page_job)
        self.setWindowTitle("poe-coach")
        self.setMinimumSize(*MIN_SIZE)
        self.resize(*DEFAULT_SIZE)
        saved = services.get_setting("ui.main_geometry")
        if isinstance(saved, str):  # a bad value just leaves the default size
            self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii", "ignore")))
        self.setStyleSheet(QSS)
        self.tabs = QTabWidget()
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # hidden tab bar: a Tab trap
        self.character = CharacterView(services)
        self.settings = SettingsPanel(services, reload_settings, try_hotkey, try_overlay_hotkey)
        self.tabs.addTab(self.character, "Character")
        pages: list[QWidget] = [self.character]
        for title, module, page_class in PAGES:
            if module.READY:
                pages.append(page_class(services))
                self.tabs.addTab(pages[-1], title)
        self.tabs.addTab(self.settings, "Settings")  # last, and opened by the cog, not a tab
        self.tabs.tabBar().hide()  # the strip's own tab list replaces it
        self.strip = TitleStrip(self.tabs, self.settings)
        self.strip.set_native(bool(services.get_setting("ui.native_title_bar", True)))
        self.settings.native_title_bar_changed.connect(self.strip.set_native)
        self.strip.settings_requested.connect(self.show_settings)
        self.strip.hide_requested.connect(self.close)
        self.strip.close_requested.connect(self.close)
        self.strip.minimise_requested.connect(self.showMinimized)
        self.strip.maximise_requested.connect(
            lambda: self.showNormal() if self.isMaximized() else self.showMaximized()
        )
        self.setMenuWidget(self.strip)
        self.setCentralWidget(self.tabs)
        self.character.open_engine_settings.connect(lambda: self.show_settings("engine"))
        self.character.open_log_settings.connect(lambda: self.show_settings("game"))
        self.character.open_pairs.connect(self.show_pairs)
        self.settings.pairs.changed.connect(self._on_pairs_changed)
        self.character.pairs_changed_here.connect(self._on_pairs_changed)
        self.character.pairs_changed_here.connect(self.settings.pairs.reload)
        self.setAcceptDrops(True)  # a guide zip
        self._picker: GuidePicker | None = None
        self.settings.game.changed.connect(self.request_page_refresh)
        self.settings.engine_changed.connect(self.character.set_engine)
        self.settings.engine_download.connect(self.character.set_download)
        self.settings.engine_failed.connect(self.character.download_failed)
        self.character.engine_wanted.connect(self.settings.start_engine)
        self.character.choose_guide.connect(self.choose_guide)
        self.character.set_engine(services.engine_status())
        self._pages = pages
        for page in pages:
            # a page that wrote something says so (CharacterView gains this signal in its step)
            if again := getattr(page, "check_requested", None):
                again.connect(self.check_requested)
            if stale := getattr(page, "data_stale", None):
                stale.connect(self.request_page_refresh)
            if page is not self.character:  # wired above
                if opens := getattr(page, "open_pairs", None):
                    opens.connect(self.show_pairs)
                if choose := getattr(page, "choose_guide", None):
                    choose.connect(self.choose_guide)
                if stage := getattr(page, "stage_set", None):
                    stage.connect(self.stage_set)
                if quest := getattr(page, "quest_set", None):
                    quest.connect(lambda: self.character.recompute(force=True))
                if engine := getattr(page, "open_engine_settings", None):
                    engine.connect(lambda: self.show_settings("engine"))
            if isinstance(page, ask.AskPage):
                page.open_settings.connect(lambda: self.show_settings("ai"))
            if isinstance(page, tree.TreePage):
                self.character.open_tree.connect(lambda page=page: self.tabs.setCurrentWidget(page))
        for keys, step in (("Ctrl+Tab", 1), ("Ctrl+Shift+Tab", -1)):
            QShortcut(QKeySequence(keys), self, lambda step=step: self._step_page(step))
        self._fit_pages()

    def tellers(self) -> list[QWidget]:
        """The pages the player can tell something on (ui/told.py)."""
        return self._pages

    def _on_pairs_changed(self) -> None:
        """A pair was written here: re-read now instead of waiting for the tick."""
        self.character.reload_pairs()
        self.refresh(self._services.live_state(), self._log_found)
        self.request_page_refresh()

    def _step_page(self, step: int) -> None:
        """Ctrl+Tab: the next page tab; from Settings, the first or last one."""
        n, i = len(self._pages), self.tabs.currentIndex()
        if i >= n:
            i = -1 if step > 0 else n
        self.tabs.setCurrentIndex((i + step) % n)

    # -- page data ----------------------------------------------------------------------------

    def request_page_refresh(self) -> None:
        """Re-read the page data off the GUI thread. One job at a time; a request made during a
        run gets exactly one more run after it."""
        if self._closed:
            return
        self._show_page_data()  # a pair switch empties the cache: drop the old pair at once
        if self._page_running:
            self._page_again = True
            return
        self._page_running = True
        QThreadPool.globalInstance().start(
            Job("page", self._services.refresh_page_data, self._page_signals)
        )

    def refresh_gear(self) -> None:
        """Worn gear was written elsewhere. Loot reads it itself, so equal page data must not
        leave its button behind."""
        for page in self._pages:
            if isinstance(page, loot.LootPage):
                page.refresh()
        self.request_page_refresh()

    def _on_page_job(self, _tag: str, _changed: Any, error: Exception | None) -> None:
        self._page_running = False
        if self._closed:
            return
        if error is not None:
            log.error("page data refresh failed", exc_info=error)
        self._show_page_data()
        if self._page_again:
            self._page_again = False
            self.request_page_refresh()

    def _show_page_data(self) -> None:
        data = self._services.page_data()  # the cached value only
        if data == self._page_data:
            return
        self._page_data = data
        for page in self._pages:
            if refresh := getattr(page, "refresh", None):
                refresh()
        self.page_data_changed.emit()

    def _fit_pages(self) -> None:
        compact = self.width() < COMPACT_BELOW[0] or self.height() < COMPACT_BELOW[1]
        if compact == self._compact or not self._pages:
            return
        self._compact = compact
        for page in self._pages:
            if set_compact := getattr(page, "set_compact", None):
                set_compact(compact)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_pages()

    def shutdown(self) -> None:
        """App quit: late page results are dropped and running downloads stop."""
        self._closed = self.character.closing = True
        if self._picker is not None:
            self._picker.done(0)  # also while it is writing: it would keep the app from quitting
        for page in self._pages:
            if isinstance(page, ask.AskPage):
                page.shutdown()  # stops and saves a running answer
        self.settings.shutdown()

    def show_pairs(self, target: Any = None) -> None:
        """Settings → Pairs: a pair id edits it, a string adds a pair for that character. The
        first one is asked for on the Character page."""
        if not target and self._services.pair_state().status == "none_saved":
            self.tabs.setCurrentWidget(self.character)
            self._to_front()
            return
        self.show_settings("pairs")
        if isinstance(target, str):
            self.settings.pairs.new_pair(target)
        elif isinstance(target, int):
            self.settings.pairs.edit(target)

    def finish_setup(self) -> None:
        """The overlay's button: the Character page, asking for what is still open."""
        self.tabs.setCurrentWidget(self.character)
        self.character.finish_setup()
        self._to_front()

    def copy_slot(self, slot: str) -> None:
        """The Character page, waiting for a copy of what is worn in `slot`."""
        self.tabs.setCurrentWidget(self.character)
        self._to_front()
        self.character.start_capture(slot)

    def pick_main_skill(self) -> None:
        """The Character page with the list of skills open."""
        self.tabs.setCurrentWidget(self.character)
        self._to_front()
        self.character.open_skills()

    def show_settings(self, section: str = "pairs") -> None:
        self.tabs.setCurrentWidget(self.settings)
        self.settings.open_section(section)
        self._to_front()

    def _to_front(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def choose_guide(self, files: Sequence[Path] = ()) -> None:
        """The guide picker for the chosen pair. Without a pair a dropped guide can still be
        added; there is nothing to choose one for."""
        pair = self._services.pair_state().pair
        pair_id = pair.id if pair is not None else None
        if pair_id is None and not files:
            self.show_pairs("")
            return
        self._to_front()
        if self._picker is not None and self._picker.pair_id != pair_id:
            self._picker.reject()  # it is another character's; it stays while it is writing
        if self._picker is not None:
            if files:
                self._picker.offer(files)
            return
        name = pair.character if pair is not None else ""
        self._picker = GuidePicker(self._services, pair_id, self, files, name)
        self._picker.chosen.connect(self._on_guide_chosen)
        self._picker.finished.connect(self._on_picker_closed)
        self._picker.open()

    def _on_guide_chosen(self, _result: Any) -> None:
        self.settings.pairs.reload()
        self._on_pairs_changed()
        self.stage_set.emit()  # an update keeps the pair, but what its cards were judged by changed

    def _on_picker_closed(self, _result: int) -> None:
        self._picker = None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if guide_files(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        if files := guide_files(event.mimeData()):
            event.acceptProposedAction()
            self.choose_guide(files=files)

    def refresh(self, live: Any, log_found: bool = True) -> None:
        self._log_found = log_found
        self.character.update_state(live, log_found)
        self.settings.pairs.refresh(live)
        self.character.set_engine(
            self._services.engine_status()
        )  # no network; picks up broken/rollback
        for page in self._pages:
            if update := getattr(page, "update_live", None):
                update(live)

    def save_geometry(self) -> None:
        data = bytes(self.saveGeometry().toBase64().data()).decode("ascii")
        self._remember("ui.main_geometry", data)

    def _remember(self, key: str, value: Any) -> None:
        """A window setting: closing and quitting go on if another process holds the database."""
        try:
            self._services.set_setting(key, value)
        except sqlite3.OperationalError:
            log.warning("%s not saved", key, exc_info=True)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange:
            self.strip.set_maximised(self.isMaximized())
        super().changeEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        # Hidden to the tray (close/tray toggle) must not keep swallowing copies; a minimise
        # is spontaneous and the window stays "visible", so capture survives that.
        if not event.spontaneous() and self.character.capturing:
            self.character.end_capture()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Quitting: quit() saved the position and closed the services. Writing now would raise,
        # and an ignored close vetoes the quit.
        if self._closed:
            return
        event.ignore()
        self.save_geometry()
        self.hide()
        if not self._services.get_setting("ui.tray_hint_shown", False):
            self._remember("ui.tray_hint_shown", True)
            self.first_hidden_to_tray.emit()
