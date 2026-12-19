"""Main window: Now panel, placeholder tabs and Settings → Card trigger (Phase 1 UI spec §3)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, Signal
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
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.models import EngineStatus
from poecoach.ui.theme import QSS

HOTKEY_ROW_HEIGHT = 28

NOT_SEEN = "Not seen yet"
LATER = "These settings come in a later version."
PLACEHOLDERS = {
    "Guide": "Your guide's next steps will show here in a later version.",
    "Items": "Items you copy will show here in a later version.",
    "Prices": "Prices will show here in a later version.",
    "Ask": "Ask about your build here in a later version. AI is optional.",
}
NO_KEY = "Record a hotkey. Until then the card shows when you copy an item."
ENGINE_OFF = "◆ Exact numbers are off. Go to Settings → Engine to download."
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


class NowPanel(QWidget):
    open_engine_settings = Signal()

    def __init__(self) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(12)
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
        engine = live.engine
        if engine.status == EngineStatus.READY:
            text = f"✓ Exact numbers on · Path of Building 2 {engine.version or ''}"
            self.engine_text.setText(text.strip())
            self.engine_button.setVisible(False)
        else:
            self.engine_text.setText(ENGINE_OFF)
            self.engine_button.setVisible(True)


class SettingsPanel(QWidget):
    """Left list + pages. Only Card trigger has content in Phase 1."""

    settings_changed = Signal()

    SECTIONS = ("Card trigger", "Engine", "Prices", "AI")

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
        for _ in self.SECTIONS[1:]:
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
        self.resize(880, 600)
        self.setMinimumSize(720, 480)
        self.setStyleSheet(QSS)
        self.tabs = QTabWidget()
        self.now = NowPanel()
        self.settings = SettingsPanel(services, reload_settings, try_hotkey)
        self.tabs.addTab(self.now, "Now")
        for name, text in PLACEHOLDERS.items():
            page = QWidget()
            QVBoxLayout(page).addWidget(_label(text, "muted"), 0, Qt.AlignmentFlag.AlignCenter)
            self.tabs.addTab(page, name)
        self.tabs.addTab(self.settings, "Settings")
        self.setCentralWidget(self.tabs)
        self.now.open_engine_settings.connect(lambda: self.show_settings("Engine"))

    def show_settings(self, section: str = "Card trigger") -> None:
        self.tabs.setCurrentWidget(self.settings)
        self.settings.sections.setCurrentRow(SettingsPanel.SECTIONS.index(section))
        self.show()
        self.raise_()
        self.activateWindow()

    def refresh(self, live: Any, log_found: bool = True) -> None:
        self.now.update_state(live, log_found)

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.hide()
        if not self._services.get_setting("ui.tray_hint_shown", False):
            self._services.set_setting("ui.tray_hint_shown", True)
            self.first_hidden_to_tray.emit()
