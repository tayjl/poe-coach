"""Settings → AI (docs/ai.md): which backend answers, its model, address and key.

A key goes from the field straight to Windows Credential Manager. A saved one is never read back
here: the page only knows that it exists.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from poecoach.ai import AiError, keys, registry
from poecoach.ai.profile import AdapterProfile
from poecoach.ai.registry import Registry, SkippedFile
from poecoach.ai.resolve import (
    SETTING_ADAPTER,
    SETTING_MODELS,
    SETTING_URLS,
    Resolution,
    configured,
    resolve,
)
from poecoach.ui.pairs_page import Combo, ctl_button
from poecoach.ui.theme import BAD, MOLTEN, Role
from poecoach.ui.widgets import Job, JobSignals, set_props, v4_label

log = logging.getLogger(__name__)

AUTOMATIC = "Automatic"
LABEL_W, GAP_W, FIELDS_W = 88, 12, 660
NONE_FOUND = "None found. Optional: the app works without one."
FAILED = "Something went wrong. Try again."
SENT_TIP = "Your character's name is left out. Keys only go to their own address."


@dataclass(frozen=True)
class _State:
    """What the worker found out. It never holds a key."""

    registry: Registry
    profiles: tuple[tuple[AdapterProfile, str | None], ...]  # as set up, and what is wrong
    now: Resolution  # who would answer
    key: str  # of the chosen one: saved | environment | "" (none, or not needed)


def _read(get_setting: Callable[[str], Any]) -> _State:
    """Off the UI thread: it looks through PATH and asks Credential Manager."""
    reg = registry.load()
    profiles = []
    key = ""
    for raw in reg.profiles:
        try:
            profile = configured(raw, get_setting)
            problem = profile.problem()
        except AiError as e:
            profile, problem = raw, str(e)
        profiles.append((profile, problem))
        if profile.name == get_setting(SETTING_ADAPTER) and profile.kind == "http":
            key = _key_state(profile)
    return _State(reg, tuple(profiles), resolve(reg, get_setting), key)


def _key_state(profile: AdapterProfile) -> str:
    if keys.has_saved_key(profile.base_url):
        return "saved"
    try:
        found = keys.key_for(profile.base_url, profile.env_vars)
    except AiError:
        return ""
    return "environment" if found is not None else ""


class _Field(QLineEdit):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.setAccessibleName(name)
        self.setFixedHeight(32)
        self.setStyleSheet(
            f"QLineEdit:focus {{ border: 2px solid {MOLTEN}; padding: 1px 5px; }}"
            f'QLineEdit[invalid="true"] {{ border: 2px solid {BAD}; padding: 1px 5px; }}'
        )


class AiSettings(QFrame):
    """One stone for the Settings page."""

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._state: _State | None = None
        self._reads = 0  # only the newest read is shown
        self._stale = False  # a change isn't in _state yet: its address may be the old one
        self._busy = False  # a key is being saved or deleted
        self._error = ""
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_job)
        self.setObjectName("panel")
        self._build()
        self._render()

    # -- construction ---------------------------------------------------------------------------

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(0)
        lay.addWidget(v4_label("AI", Role.HEADING, height=22))
        lay.addSpacing(8)

        self.backend = Combo("AI that answers")
        self._row(lay, "Answers", self.backend)
        self.status = v4_label("", Role.SMALL, "text2", elide=True, height=18)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setContentsMargins(LABEL_W + GAP_W, 0, 0, 0)
        lay.addWidget(self.status)
        lay.addSpacing(8)

        self.model = _Field("Model")
        self.model_row = self._row(lay, "Model", self.model)

        self.address = _Field("Address")
        self.presets = [ctl_button(name) for name, _ in registry.OPENAI_STYLE_URLS]
        self.address_row = self._row(lay, "Address", self.address)
        presets = QHBoxLayout()
        presets.setContentsMargins(0, 0, 0, 0)
        presets.setSpacing(8)
        for button, (name, url) in zip(self.presets, registry.OPENAI_STYLE_URLS, strict=True):
            button.setAccessibleName(f"Use the address of {name}")
            button.setToolTip(url)
            button.clicked.connect(lambda _=False, u=url: self._use_address(u))
            presets.addWidget(button)
        presets.addStretch(1)
        holder = QWidget()
        holder.setLayout(presets)
        self.presets_row = self._row(lay, "", holder)

        self.key = _Field("API key")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setInputMethodHints(
            Qt.InputMethodHint.ImhHiddenText
            | Qt.InputMethodHint.ImhSensitiveData
            | Qt.InputMethodHint.ImhNoPredictiveText
        )
        self.key_saved = v4_label("✓ Key saved", Role.BODY, height=32)
        self.key_save = ctl_button("Save")
        self.key_save.setAccessibleName("Save the API key")
        self.key_delete = ctl_button("Delete")
        self.key_delete.setAccessibleName("Delete the saved API key")
        self.key_row = self._row(
            lay, "API key", self.key, self.key_saved, self.key_save, self.key_delete
        )

        self.sent = v4_label("", Role.SMALL, "text2", elide=True, height=18)
        self.sent.setTextFormat(Qt.TextFormat.PlainText)
        self.sent.setToolTip(SENT_TIP)
        lay.addWidget(self.sent)
        self.skipped = QVBoxLayout()
        self.skipped.setSpacing(0)
        lay.addLayout(self.skipped)

        self.backend.activated.connect(self._on_backend)
        self.model.editingFinished.connect(self._on_model)
        self.address.editingFinished.connect(self._on_address)
        self.key.textChanged.connect(self._sync_key)
        self.key.returnPressed.connect(self._on_save_key)
        self.key_save.clicked.connect(self._on_save_key)
        self.key_delete.clicked.connect(self._on_delete_key)

    @staticmethod
    def _row(lay: QVBoxLayout, label: str, *fields: QWidget) -> QWidget:
        row = QWidget()
        row.setMaximumWidth(FIELDS_W)
        inner = QHBoxLayout(row)
        inner.setContentsMargins(0, 0, 0, 8)
        inner.setSpacing(8)
        caption = v4_label(label, Role.BODY, "text2", height=32)
        caption.setFixedWidth(LABEL_W + GAP_W - 8)
        inner.addWidget(caption)
        for field in fields:
            inner.addWidget(field, 0 if isinstance(field, QPushButton) else 1)
        lay.addWidget(row)
        return row

    # -- interface the window uses --------------------------------------------------------------

    def focus_home(self) -> None:
        self.backend.setFocus()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()  # an agent may have been installed since

    def refresh(self) -> None:
        self._reads += 1
        self._stale = True
        self._sync_key()
        get_setting = self._services.get_setting
        self._start(f"read:{self._reads}", lambda: _read(get_setting))

    # -- background results ---------------------------------------------------------------------

    def _start(self, tag: str, work: Callable[[], Any]) -> None:
        QThreadPool.globalInstance().start(Job(tag, work, self._signals))

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        kind, _, number = tag.partition(":")
        if kind == "read":
            if int(number) != self._reads:
                return
            self._stale = False
            if error is None:
                self._state = result
        else:
            self._busy = False
        if error is not None:
            log.warning("AI settings, %s: %s", kind, type(error).__name__)
            self._error = str(error) if isinstance(error, AiError) else FAILED
        self._render()
        if kind == "key":
            self.refresh()

    # -- changes --------------------------------------------------------------------------------

    @property
    def chosen(self) -> AdapterProfile | None:
        """The backend picked here, with its saved model and address. None: Automatic."""
        name = self._services.get_setting(SETTING_ADAPTER)
        profiles = self._state.profiles if self._state else ()
        return next((p for p, _ in profiles if p.name == name), None)

    def _on_backend(self, index: int) -> None:
        self._services.set_setting(SETTING_ADAPTER, self.backend.itemData(index))
        self._error = ""
        self.key.setText("")  # it was typed for the other one
        for field in (self.model, self.address):
            set_props(field, invalid=False)
        self._render()
        self.refresh()

    def _on_model(self) -> None:
        self._change(SETTING_MODELS, self.model, "model")

    def _on_address(self) -> None:
        self._change(SETTING_URLS, self.address, "base_url")

    def _use_address(self, url: str) -> None:
        self.address.setText(url)
        self._on_address()

    def _change(self, setting: str, field: _Field, what: str) -> None:
        """Keep a model or address that can be used; an empty field goes back to the default."""
        profile, value = self.chosen, field.text().strip()
        if profile is None:
            return
        raw = self._state.registry.get(profile.name)
        try:
            checked = raw.with_choice(**{what: value})
        except AiError as e:
            self._error = str(e)
            set_props(field, invalid=True)
            self._render_status()
            self._sync_key()
            return
        set_props(field, invalid=False)
        self._error = ""
        attribute = "default_model" if what == "model" else "base_url"
        value = getattr(checked, attribute)
        saved = self._services.get_setting(setting)
        saved = dict(saved) if isinstance(saved, dict) else {}
        before = saved.pop(profile.name, None)
        if value != getattr(raw, attribute):
            saved[profile.name] = value
        if saved.get(profile.name) == before:
            self._render()
            return
        if what == "base_url":
            self.key.setText("")  # a key belongs to one address
        self._services.set_setting(setting, saved)
        self.refresh()

    def _on_save_key(self) -> None:
        profile, key = self.chosen, self.key.text()
        if not self.key_save.isEnabled() or profile is None or not key.strip():
            return
        self.key.setText("")  # unlike clear(), this empties the undo history too
        self._key_job(lambda: keys.save_key(profile.base_url, key))

    def _on_delete_key(self) -> None:
        profile = self.chosen
        if profile is not None:
            self._key_job(lambda: keys.delete_key(profile.base_url))

    def _key_job(self, work: Callable[[], None]) -> None:
        self._error, self._busy = "", True
        self._render()
        self._start("key", work)

    # -- rendering ------------------------------------------------------------------------------

    def _render(self) -> None:
        state, profile = self._state, self.chosen
        self.backend.setEnabled(state is not None)
        self._fill_backends()
        http = profile is not None and profile.kind == "http"
        self.model_row.setVisible(profile is not None)
        self.address_row.setVisible(http)
        self.presets_row.setVisible(http and profile.api_mode == "chat_completions")
        self.key_row.setVisible(http)
        if profile is not None:
            raw = state.registry.get(profile.name)
            needs_model = http and not raw.default_model
            self.model.setPlaceholderText(
                raw.default_model or ("Type a model name" if needs_model else "Its own choice")
            )
            changed = profile.default_model != raw.default_model
            self._put(self.model, profile.default_model if changed else "")
        if http:
            self._put(self.address, profile.base_url)
            saved = state.key == "saved"
            self.key.setVisible(not saved)
            self.key_save.setVisible(not saved)
            self.key_saved.setVisible(saved)
            self.key_delete.setVisible(saved)
            hint = "Paste a key"
            if keys.is_local(profile.base_url):
                hint = "Not needed on this PC"
            elif state.key == "environment":
                hint = "Found in the environment"
            self.key.setPlaceholderText(hint)
        self._sync_key()
        self._render_status()
        self._render_sent()
        self._render_skipped()

    @staticmethod
    def _put(field: _Field, text: str) -> None:
        # what is being typed, or was refused, stays
        if not field.hasFocus() and not field.property("invalid"):
            field.setText(text)

    def _fill_backends(self) -> None:
        combo, state = self.backend, self._state
        entries: list[tuple[str, str | None, str]] = [(AUTOMATIC, None, "The first one found")]
        for profile, problem in state.profiles if state else ():
            ready = "not ready" if problem else "ready"
            entries.append((f"{profile.display_name} · {ready}", profile.name, problem or "Ready"))
        chosen = self._services.get_setting(SETTING_ADAPTER) or None
        if chosen is not None and state and all(name != chosen for _, name, _ in entries):
            entries.append((f"{chosen} · gone", chosen, "Its adapter file is gone"))
        if [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] != [
            (text, name) for text, name, _ in entries
        ]:
            combo.clear()
            for text, name, _ in entries:
                combo.addItem(text, name)
        for i, (_, _, tip) in enumerate(entries):
            combo.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        combo.setCurrentIndex(next((i for i, e in enumerate(entries) if e[1] == chosen), 0))

    def _render_status(self) -> None:
        now = self._state.now if self._state else None
        if self._error:
            text, tone = f"✕ {self._error}", "bad"
        elif self._busy:
            text, tone = "Working…", "text2"
        elif now is None:
            text, tone = "Looking…", "text2"
        elif now.source == "none":
            text, tone = NONE_FOUND, "text2"
        elif now.profile is None:
            text, tone = f"! {now.text.replace(' in Settings', '')}", "warn"  # it is here
        elif now.source == "settings":
            text, tone = "✓ Ready", "text2"
        else:
            text, tone = f"✓ {now.text}", "text2"
        self.status.setText(text)
        set_props(self.status, tone=tone)

    def _render_sent(self) -> None:
        now = self._state.now if self._state else None
        profile = self.chosen or (now.profile if now else None)
        if profile is None:
            text = "Nothing is sent until you ask."
        else:
            where = profile.display_name
            if profile.kind == "http":
                where = keys.origin(profile.base_url).partition("://")[2]
                if keys.is_local(profile.base_url):
                    where += " on this PC"
            text = f"Asking sends your question and build facts to {where}."
        self.sent.setText(text)

    def _render_skipped(self) -> None:
        files: tuple[SkippedFile, ...] = self._state.registry.skipped if self._state else ()
        while item := self.skipped.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()
        for file in files:
            label = v4_label("", Role.SMALL, "warn", elide=True, height=18)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(f"! {file.file} skipped: {file.reason}")
            self.skipped.addWidget(label)

    def _sync_key(self) -> None:
        # a refused address is still in its field: the key would go to the one before it
        usable = not (self._busy or self._stale or self.address.property("invalid"))
        self.key_delete.setEnabled(usable)
        self.key_save.setEnabled(usable and bool(self.key.text().strip()))
