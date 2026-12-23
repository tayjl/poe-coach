"""Settings: the Overlay group (overlay spec §9). It saves through the services and says which
setting changed; whoever holds the overlay applies it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from poecoach.ui.answerview import ShapeLabel
from poecoach.ui.overlaywindow import FULLSCREEN
from poecoach.ui.pairs_page import Segments, ctl_button
from poecoach.ui.theme import Role, apply_font
from poecoach.ui.widgets import set_props, v4_label

_CAPTION = 116
_KEYS = {  # setting -> (what it is called in a clash, what it is without a saved value)
    "overlay.hotkey": ("overlay hotkey", "Ctrl+G"),
    "overlay.view_hotkey": ("next view hotkey", ""),
    "card.hotkey": ("card hotkey", ""),
}


class _KeyEdit(QKeySequenceEdit):
    """The card's hotkey field: one chord, with the focus ring on the whole field."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setMaximumSequenceLength(1)
        # without this the QSS border of a QKeySequenceEdit never paints
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAccessibleName(name)
        self.setToolTip("Click here, then press a key")
        self.setFixedSize(160, 32)
        self.findChild(QLineEdit).installEventFilter(self)

    def eventFilter(self, obj: Any, event: QEvent) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            set_props(self, focused=event.type() == QEvent.Type.FocusIn)
        return super().eventFilter(obj, event)


class OverlaySettings(QWidget):
    """`try_hotkey(kind, text)`, kind "overlay" or "view", registers a key ("" = none) and returns
    an error, or None when it worked; after an error the old key is still on."""

    changed = Signal(str)  # the setting's key, once it is saved

    def __init__(self, services: Any, try_hotkey: Callable[[str, str], str | None]) -> None:
        super().__init__()
        from poecoach.ui.main_window import _stone  # main_window.py imports this module

        self._services = services
        self._try_hotkey = try_hotkey
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        stone, g = _stone("Overlay")
        outer.addWidget(stone)

        self.warning = ShapeLabel(f"⚠ {FULLSCREEN}")
        apply_font(self.warning, Role.SMALL)
        self.warning.setProperty("tone", "warn")
        self.warning.setWordWrap(True)
        self.warning.setContentsMargins(0, 0, 0, 8)
        self.warning.hide()
        g.addWidget(self.warning)

        self.key_edit = _KeyEdit("Overlay hotkey")
        self.view_edit = _KeyEdit("Next view hotkey")
        self.clear_button = ctl_button("Clear")
        self.clear_button.setAccessibleName("Clear next view hotkey")
        g.addLayout(self._row("Hotkey", self.key_edit))
        g.addSpacing(8)
        g.addLayout(self._row("Next view hotkey", self.view_edit, self.clear_button))
        g.addSpacing(4)
        self.status = v4_label("", Role.SMALL, elide=True, height=18)
        self.status.setProperty("tone", "bad")
        g.addWidget(self.status)
        g.addSpacing(4)

        self.strip_check = QCheckBox("Always show next steps")
        self.strip_check.setFixedHeight(28)
        self.strip_check.setToolTip(
            "A small strip with the guide's next two steps while the overlay is closed. "
            "Clicks go through it to the game."
        )
        g.addWidget(self.strip_check)
        g.addSpacing(8)
        self.opacity = Segments("Opacity", (("solid", "Solid"), ("see_through", "See-through")))
        self.text_size = Segments(
            "Text size", (("auto", "Auto"), ("normal", "Normal"), ("large", "Large"))
        )
        for segments in (self.opacity, self.text_size):
            segments.setFixedWidth(240)
        g.addLayout(self._row("Opacity", self.opacity))
        g.addSpacing(8)
        g.addLayout(self._row("Text size", self.text_size))
        g.addSpacing(8)
        self.reset_button = ctl_button("Reset position")
        g.addLayout(self._row("", self.reset_button))

        get = services.get_setting
        for key, edit in (
            ("overlay.hotkey", self.key_edit),
            ("overlay.view_hotkey", self.view_edit),
        ):
            edit.setKeySequence(QKeySequence(self._saved(key)))
            edit.editingFinished.connect(lambda k=key, e=edit: self._on_key(k, e))
        self.clear_button.setEnabled(bool(self._saved("overlay.view_hotkey")))
        self.strip_check.setChecked(bool(get("overlay.strip", False)))
        for key, segments in (("overlay.opacity", self.opacity), ("overlay.text", self.text_size)):
            kinds = list(segments.buttons)
            value = get(key)
            segments.set_kind(value if value in kinds else kinds[0])
            segments.picked.connect(lambda value, k=key: self._save(k, value))
        self.clear_button.clicked.connect(self._on_clear)
        self.strip_check.toggled.connect(lambda on: self._save("overlay.strip", on))
        self.reset_button.clicked.connect(lambda: self._save("overlay.geometry", None))

    @staticmethod
    def _row(caption: str, *fields: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        label = v4_label(caption, Role.BODY, "text2", height=32)
        label.setFixedWidth(_CAPTION)
        row.addWidget(label)
        for field in fields:
            row.addWidget(field)
        row.addStretch(1)
        return row

    def _saved(self, key: str) -> str:
        return self._services.get_setting(key) or _KEYS[key][1]

    def _save(self, key: str, value: Any) -> None:
        self._services.set_setting(key, value)
        self.changed.emit(key)

    def show_error(self, message: str) -> None:
        """Also for a hotkey that could not be registered at the start; "" clears it."""
        self.status.setText(f"✕ {message}" if message else "")

    def _refusal(self, key: str, seq: QKeySequence) -> str | None:
        from poecoach.ui.main_window import check_hotkey

        if error := check_hotkey(seq):
            return error
        text = seq.toString(QKeySequence.SequenceFormat.PortableText)
        for other, (name, _) in _KEYS.items():
            if other != key and QKeySequence(self._saved(other)) == seq:
                return f"{text} is your {name}. Pick another."
        return self._try_hotkey("view" if key == "overlay.view_hotkey" else "overlay", text)

    def _on_key(self, key: str, edit: _KeyEdit) -> None:
        seq = edit.keySequence()
        if seq.isEmpty():  # nothing pressed: Clear is what removes a key
            edit.setKeySequence(QKeySequence(self._saved(key)))
            return
        error = self._refusal(key, seq)
        self.show_error(error or "")
        if error:
            edit.setKeySequence(QKeySequence(self._saved(key)))
            return
        if key == "overlay.view_hotkey":
            self.clear_button.setEnabled(True)
        self._save(key, seq.toString(QKeySequence.SequenceFormat.PortableText))

    def _on_clear(self) -> None:
        self._try_hotkey("view", "")
        self.view_edit.clear()
        self.clear_button.setEnabled(False)
        self.show_error("")
        self._save("overlay.view_hotkey", None)

    # -- the fullscreen warning --------------------------------------------------------------------

    def _check_display(self) -> None:
        self.warning.setVisible(self._services.game_display_mode() == "fullscreen")

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._check_display()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        """Back from the game, where the mode may have changed."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isVisible():
            if self.isActiveWindow():
                self._check_display()
