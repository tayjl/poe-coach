"""Settings → Pairs: the saved character + build pairs, their editor and the delete dialog."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QAccessible, QAccessibleEvent, QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import PairError, PobCodeError, SourceChoice
from poecoach.ui.ornament import paint_focus_ring
from poecoach.ui.theme import BONE_2, CRIMSON, IRON, Role
from poecoach.ui.widgets import Job, JobSignals, set_props, v4_label

NO_BUILD = "No build yet. Sync a PoB2 save or paste a PoB code."
SOURCES = {
    "save": "from a PoB2 save",
    "code": "from a pasted PoB code",
    "clipboard": "from the clipboard",
}
SYNC_MESSAGES = {
    "updated": "✓ Synced",
    "unchanged": "✓ Already up to date",
    "none": "✕ Can't read that save file.",
}
WORKING = "Working…"
UNEXPECTED = "✕ Something went wrong. See the log."
LINKS_REFUSED = "✕ No links. Paste the PoB code."
NO_PAIRS = "No pairs yet"
NO_POB = "No PoB"
NO_NUMBERS = "Gear by Ctrl+C · no PoB numbers"
NO_NUMBERS_TIP = (
    "A .build file lists wanted items, not worn ones. Worn gear comes from Ctrl+C in game, "
    "and verdicts are rough."
)
GUIDE_UNSET = "From game"
GUIDE_UNSET_TIP = "Uses the build guide this character has selected in the game."
SAVE_MISSING = "! Save file missing · choose another"
SAVE_CHANGED = "! Save changed since last sync"
GUIDE_MISSING = "! Guide file missing · choose another"
BROWSE = "Browse…"
PASTE_NEW = "Paste new code…"

LABEL_W, GAP_W = 88, 12
BUILD_KINDS = (("save", "PoB save"), ("code", "PoB code"), ("planner", ".build"), (None, "None"))
GUIDE_KINDS = ((None, GUIDE_UNSET), ("planner", ".build"), ("code", "PoB code"))
PLACEHOLDERS = {
    ("build", "save"): "Choose a save",
    ("build", "code"): "Choose a code",
    ("build", "planner"): "Choose a .build file",
    ("guide", "planner"): "Choose a guide",
    ("guide", "code"): "Choose a guide",
}

log = logging.getLogger(__name__)


def describe_build(ref: Any) -> str:
    """'Name · Level 42 · from a PoB2 save' for a SnapshotRef, or the no-build hint."""
    if ref is None:
        return NO_BUILD
    parts = [ref.name or "Unnamed build"]
    if ref.level_at is not None:
        parts.append(f"Level {ref.level_at}")
    parts.append(SOURCES.get(ref.source, ref.source))
    return " · ".join(parts)


def _age(at: str | None) -> str:
    try:
        then = datetime.fromisoformat(at or "")
    except ValueError:
        return ""
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    seconds = max(0, (datetime.now(UTC) - then).total_seconds())
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} d ago"


def _source_text(info: Any) -> str:
    if info.kind != "code":
        return info.label
    level = None if info.level is None else f"Level {info.level}"
    return " · ".join(p for p in (info.label, level, _age(info.at)) if p)


def ctl_button(text: str, name: str = "", primary: bool = False) -> QPushButton:
    """A 32 px button (QSS `ctl`)."""
    button = QPushButton(text)
    button.setProperty("ctl", True)
    if primary:
        button.setProperty("primary", True)
    if name:
        button.setAccessibleName(name)
        button.setToolTip(name)
    return button


def dim_behind(window: QWidget) -> QWidget:
    """A dark sheet over `window` while a dialog is up; the caller deletes it."""
    dim = QWidget(window)
    dim.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    dim.setStyleSheet("background: rgba(0, 0, 0, 150);")
    dim.setGeometry(window.rect())
    dim.show()
    return dim


class Combo(QComboBox):
    """A 32 px combo whose shown text is elided, with the full text as tooltip."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setProperty("ctl", True)
        self.setAccessibleName(name)
        self.setItemDelegate(QStyledItemDelegate(self))  # lets QSS size the popup rows
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.elide_mode = Qt.TextElideMode.ElideRight
        self.currentTextChanged.connect(self.setToolTip)

    def shown_text(self) -> str:
        text = self.currentText() or self.placeholderText()
        return self.fontMetrics().elidedText(text, self.elide_mode, self.width() - 46)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        p.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        if not self.isEditable():
            opt.currentText = self.shown_text()
            p.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)
        # 10x6, centred in the 28 px drop-down column
        x, y = self.width() - 19, self.height() / 2 - 3
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BONE_2 if self.isEnabled() else IRON))
        p.drawPolygon([QPointF(x, y), QPointF(x + 10, y), QPointF(x + 5, y + 6)])


class Segments(QWidget):
    """Equal-width checkable buttons sharing 1 px borders; one tab stop, arrows move."""

    picked = Signal(object)

    def __init__(self, name: str, kinds: tuple[tuple[str | None, str], ...]) -> None:
        super().__init__()
        self.setAccessibleName(name)
        self.setFixedHeight(32)
        self._group = QButtonGroup(self)
        self.buttons: dict[str | None, QPushButton] = {}
        for kind, text in kinds:
            b = ctl_button(text)
            b.setParent(self)
            b.setCheckable(True)
            b.setProperty("seg", True)
            b.toggled.connect(lambda on, k=kind: on and self.picked.emit(k))
            self._group.addButton(b)
            self.buttons[kind] = b

    def set_kind(self, kind: str | None) -> None:
        self.blockSignals(True)
        self.buttons[kind].setChecked(True)
        self.blockSignals(False)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        n = len(self.buttons)
        total = self.width() + n - 1
        x = 0
        for i, b in enumerate(self.buttons.values()):
            w = total // n + (1 if i < total % n else 0)
            b.setGeometry(x, 0, w, 32)
            x += w - 1

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        widest = max(b.sizeHint().width() for b in self.buttons.values())
        return QSize(widest * len(self.buttons) - len(self.buttons) + 1, 32)


class PairList(QListWidget):
    """Qt makes row 0 current when a list gets focus. Here that only shows the focus ring:
    opening a pair takes a click, an arrow key or Enter."""

    def focusInEvent(self, event: Any) -> None:  # noqa: N802
        blocked = self.blockSignals(True)
        super().focusInEvent(event)
        self.blockSignals(blocked)


class PairRow(QWidget):
    """Marker (filled = active), name over build label, and "!" for a save that needs a look."""

    def __init__(self, pair: Any) -> None:
        super().__init__()
        self.active = pair.active
        self.owner: QListWidget | None = None
        self.item: QListWidgetItem | None = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 4, 8, 4)
        lay.setSpacing(6)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.name = v4_label(pair.name, Role.BODY, elide=True, height=19)
        build = pair.build.label if pair.build else NO_POB
        self.build = v4_label(build, Role.SMALL, "text2", elide=True, height=18)
        self.build.elide_mode = Qt.TextElideMode.ElideMiddle
        self.build.setText(build)
        text.addWidget(self.name)
        text.addWidget(self.build)
        lay.addLayout(text, 1)
        if pair.active:
            lay.addWidget(v4_label("Active", Role.SMALL, "text2"))
        state = pair.build.state if pair.build else "ok"
        self.mark = v4_label("!", Role.VALUE, "warn")
        self.mark.setFixedSize(16, 22)
        self.mark.setVisible(state != "ok")
        lay.addWidget(self.mark)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        square = QRectF(8, self.height() / 2 - 4, 8, 8)
        if self.active:
            p.fillRect(square, QColor(CRIMSON))
        else:
            p.setPen(QColor(IRON))
            p.drawRect(square.adjusted(0, 0, -1, -1))
        owner = self.owner
        if owner is not None and owner.hasFocus() and owner.currentItem() is self.item:
            paint_focus_ring(p, QRectF(self.rect()), 1)


def _row_spoken(pair: Any) -> str:
    level = "" if pair.level is None else f"level {pair.level}"
    who = " ".join(p for p in (pair.class_, level) if p)
    parts = [pair.name, who, pair.build.label if pair.build else NO_POB]
    if pair.active:
        parts.append("active")
    state = pair.build.state if pair.build else "ok"
    if state != "ok":
        parts.append(f"save file {state}")
    return ", ".join(p for p in parts if p)


@dataclass(frozen=True)
class Source:
    """One side of the draft: the chosen kind, and which file, stored code or new paste."""

    kind: str | None = None
    value: Any = None  # Path (save, planner) | snapshot id (code) | "new" | None
    text: str = ""  # the pasted code, when value is "new"

    @classmethod
    def of(cls, source: Any) -> Source:
        if source is None:
            return cls()
        value = source.snapshot_id if source.kind == "code" else source.path
        return cls(source.kind, value)

    @property
    def complete(self) -> bool:
        if self.kind is None:
            return True
        if self.value == "new":
            return bool(self.text.strip())
        return self.value is not None

    def choice(self) -> SourceChoice | None:
        if self.kind is None:
            return None
        if self.kind != "code":
            return SourceChoice(self.kind, path=self.value)
        if self.value == "new":
            return SourceChoice("code", code=self.text)
        return SourceChoice("code", snapshot_id=self.value)


class SourceField(QWidget):
    """Segments, the matching combo and, for a new code, the paste box."""

    edited = Signal()

    def __init__(
        self,
        side: str,  # "build" | "guide"
        label: str,
        group_name: str,
        kinds: tuple[tuple[str | None, str], ...],
        names: dict[str, str],
    ) -> None:
        super().__init__()
        self.side, self.names = side, names
        self.draft = Source()
        self.saved = Source()
        self.infos: list[Any] = []
        self.current: Any = None  # the pair's PairSource, listed even when its file is gone
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.segments = Segments(group_name, kinds)
        if side == "guide":
            self.segments.buttons[None].setToolTip(GUIDE_UNSET_TIP)
        lay.addLayout(_form_row(label, self.segments))
        self.source_row = QWidget()
        row = QHBoxLayout(self.source_row)
        row.setContentsMargins(LABEL_W + GAP_W, 0, 0, 0)
        row.setSpacing(8)
        self.combo = Combo("")
        self.combo.elide_mode = Qt.TextElideMode.ElideMiddle
        self.combo.view().setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.no_numbers = v4_label(NO_NUMBERS, Role.SMALL, "muted", elide=True, height=32)
        self.no_numbers.setToolTip(NO_NUMBERS_TIP)
        row.addWidget(self.combo, 1)
        row.addWidget(self.no_numbers, 1)
        self.extra = QHBoxLayout()
        row.addLayout(self.extra)
        lay.addWidget(self.source_row)
        self.paste = QPlainTextEdit()
        self.paste.setProperty("ctl", True)
        self.paste.setTabChangesFocus(True)
        self.paste.setPlaceholderText("Paste a PoB2 code or XML")
        target = "this build" if side == "build" else "the guide"
        self.paste.setAccessibleName(f"New PoB code for {target}")
        self.paste_row = QWidget()
        pr = QHBoxLayout(self.paste_row)
        pr.setContentsMargins(LABEL_W + GAP_W, 0, 0, 0)
        pr.addWidget(self.paste)
        lay.addWidget(self.paste_row)
        self.note = v4_label(NO_NUMBERS, Role.SMALL, "muted", elide=True, height=18)
        self.note.setToolTip(NO_NUMBERS_TIP)
        self.note.setContentsMargins(LABEL_W + GAP_W, 0, 0, 0)
        lay.addWidget(self.note)
        self.segments.picked.connect(self._on_kind)
        self.combo.activated.connect(self._on_pick)
        self.paste.textChanged.connect(self._on_text)

    @property
    def dirty(self) -> bool:
        return self.draft != self.saved

    def load(self, source: Any, default: str | None) -> None:
        self.current = source
        self.saved = Source.of(source)
        self.draft = self.saved if source is not None else Source(default)
        if source is None and default is not None:
            self.saved = Source(default)
        self.paste.blockSignals(True)
        self.paste.clear()
        self.paste.blockSignals(False)

    def render(self, infos: list[Any]) -> None:
        self.infos = infos
        kind = self.draft.kind
        self.segments.set_kind(kind)
        self.source_row.setVisible(not (self.side == "guide" and kind is None))
        self.combo.setVisible(kind is not None)
        self.no_numbers.setVisible(kind is None and self.side == "build")
        self.note.setVisible(kind == "planner" and self.side == "build")
        self.paste_row.setVisible(self.draft.value == "new")
        if kind is not None:
            self._fill(kind)
            # "Paste new code…" alone, already chosen, says nothing the paste box doesn't
            if kind == "code" and self.draft.value == "new" and self.combo.count() == 1:
                self.source_row.hide()

    def _fill(self, kind: str) -> None:
        combo = self.combo
        combo.clear()
        combo.setAccessibleName(self.names[kind])
        combo.setPlaceholderText(PLACEHOLDERS[self.side, kind])
        entries = [
            (_source_text(i), i.snapshot_id if kind == "code" else i.path)
            for i in self.infos
            if i.kind == kind
        ]
        current = self.current
        if current is not None and current.kind == kind:
            value = Source.of(current).value
            if all(v != value for _, v in entries):
                entries.insert(0, (current.label, value))
        if self.draft.value not in (None, "new") and all(v != self.draft.value for _, v in entries):
            entries.insert(0, (Path(self.draft.value).stem, self.draft.value))  # browsed
        if kind == "save":
            entries.append((BROWSE, "browse"))
        elif kind == "code":
            entries.append((PASTE_NEW, "new"))
        for text, value in entries:
            combo.addItem(text, value)
            combo.setItemData(combo.count() - 1, text, Qt.ItemDataRole.ToolTipRole)
        index = next((i for i, (_, v) in enumerate(entries) if v == self.draft.value), -1)
        combo.setCurrentIndex(index)
        combo.setToolTip(combo.currentText())

    def _on_kind(self, kind: str | None) -> None:
        if kind == self.saved.kind:
            self.draft = self.saved
        else:
            empty_codes = kind == "code" and not any(i.kind == "code" for i in self.infos)
            self.draft = Source(kind, "new" if empty_codes else None, self.paste.toPlainText())
        self.render(self.infos)
        self.edited.emit()

    def _on_pick(self, index: int) -> None:
        value = self.combo.itemData(index)
        if value == "browse":
            value = self._browse() or self.draft.value  # cancelled: back to what it was
        text = self.paste.toPlainText() if value == "new" else ""
        self.draft = Source(self.draft.kind, value, text)
        self.render(self.infos)
        self.edited.emit()

    def _on_text(self) -> None:
        if self.draft.value == "new":
            self.draft = Source("code", "new", self.paste.toPlainText())
            self.edited.emit()

    def _browse(self) -> Path | None:
        path, _ = QFileDialog.getOpenFileName(self, "PoB2 save", "", "PoB2 saves (*.xml)")
        return Path(path) if path else None


def _form_row(label: str, field: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(GAP_W)
    lab = v4_label(label, Role.BODY, "text2", height=32)
    lab.setFixedWidth(LABEL_W)
    lab.setBuddy(field)
    row.addWidget(lab)
    row.addWidget(field, 1)
    return row


class ActiveMark(QWidget):
    """A filled square and the word: a state, not a label missing its value."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(32)
        self.setToolTip("This pair is active")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        square = QFrame()
        square.setFixedSize(8, 8)
        square.setStyleSheet(f"background: {CRIMSON};")
        lay.addWidget(square)
        lay.addWidget(v4_label("Active", Role.BODY, height=32))


class PairEditor(QFrame):
    """One pair being looked at or added. Nothing is written until Save."""

    edited = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("panel")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(0)

        self.character = Combo("Character")
        self.character.setEditable(True)
        self.character.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.character.lineEdit().setPlaceholderText("Character name")
        self.fixed_name = v4_label("", Role.BODY, elide=True, height=32)
        self.fixed_level = v4_label("", Role.BODY, "text2", height=32)
        who = QWidget()
        w = QHBoxLayout(who)
        w.setContentsMargins(0, 0, 0, 0)
        w.setSpacing(16)
        w.addWidget(self.character, 1)
        w.addWidget(self.fixed_name, 1)
        w.addWidget(self.fixed_level)
        lay.addLayout(_form_row("Character", who))
        self._after_who = lay.count()  # where each section's message goes
        lay.addSpacing(16)

        self.build = SourceField(
            "build",
            "Build",
            "Build source",
            BUILD_KINDS,
            {"save": "PoB save file", "code": "PoB code", "planner": ".build file"},
        )
        self.guide = SourceField(
            "guide",
            "Guide",
            "Guide",
            GUIDE_KINDS,
            {"code": "Guide PoB code", "planner": "Guide .build file"},
        )
        self.sync_button = ctl_button("Sync", "Sync: load the changed save file", primary=True)
        self.build.extra.addWidget(self.sync_button)
        lay.addWidget(self.build)
        lay.addSpacing(16)
        lay.addWidget(self.guide)

        self.message = v4_label("", Role.SMALL, "muted", elide=True, height=18)
        self.message.setContentsMargins(LABEL_W + GAP_W, 0, 0, 0)
        self.message_box = QWidget()
        mb = QVBoxLayout(self.message_box)
        mb.setContentsMargins(0, 8, 0, 0)
        mb.addWidget(self.message)
        lay.addWidget(self.message_box)
        self._message_at = ("guide", False)
        lay.addSpacing(16)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.setContentsMargins(LABEL_W + GAP_W, 0, 0, 0)  # starts at the field column
        self.save_button = ctl_button("Save", primary=True)
        self.cancel_button = ctl_button("Cancel")
        self.use_button = ctl_button("Use this pair", primary=True)
        self.active_label = ActiveMark()
        self.delete_button = ctl_button("Delete", "Delete this pair")
        for widget in (self.save_button, self.cancel_button, self.use_button, self.active_label):
            foot.addWidget(widget)
        foot.addStretch(1)
        foot.addWidget(self.delete_button)
        lay.addLayout(foot)
        lay.addStretch(1)  # the stone fills its row; its rows stay at the top
        self.build.edited.connect(self.edited)
        self.guide.edited.connect(self.edited)
        self.character.editTextChanged.connect(lambda _t: self.edited.emit())

    def say(
        self,
        text: str,
        tone: str = "muted",
        tip: str = "",
        at: str = "guide",
        beside: bool = False,
    ) -> None:
        """One message, shown under what it is about: "character" | "build" | "guide".
        `beside` puts it next to that section's list instead, where it adds no height."""
        side = {"build": self.build, "guide": self.guide}.get(at)
        beside = beside and side is not None and not side.source_row.isHidden()
        if (at, beside) != self._message_at:
            self._message_at = (at, beside)
            lay = self.layout()
            lay.removeWidget(self.message_box)
            self.message_box.layout().setContentsMargins(0, 0 if beside else 8, 0, 0)
            self.message.setContentsMargins(0 if beside else LABEL_W + GAP_W, 0, 0, 0)
            if beside:
                side.extra.addWidget(self.message_box)
            else:
                index = self._after_who if side is None else lay.indexOf(side) + 1
                lay.insertWidget(index, self.message_box)
        self.message.setToolTip(tip)
        self.message.setText(text)
        set_props(self.message, tone=tone)
        self.message_box.setVisible(bool(text))
        self.message.setAccessibleDescription(text)


class PairsPage(QWidget):
    changed = Signal()  # a pair was written: the window re-reads

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._signals = JobSignals()  # no parent: a running job may outlive the page
        self._signals.finished.connect(self._on_job)
        self._seq = 0
        self._bad_code: str | None = None  # the side whose paste box is refused
        self._pairs: list[Any] = []
        self._detected: list[Any] = []
        self._builds: list[Any] = []
        self._guides: list[Any] = []
        self._sel: int | None = None  # pair id, or None for a new pair
        self._loaded_sel: Any = "unset"  # what the editor's draft was last loaded from
        self._adding = False
        self._prefill = ""
        self._busy = False
        self._write_sel: int | None = None  # the pair the running write is for
        self._had_focus = False
        self._result: tuple[str, str, str] | None = None  # text, tone, tooltip
        self._state = services.pair_state()

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.stone = QFrame()
        self.stone.setObjectName("panel")
        col = QVBoxLayout(self.stone)
        col.setContentsMargins(0, 12, 0, 0)  # the list is the stone's body, down to its edge
        col.setSpacing(8)
        self.list = PairList()
        self.list.setObjectName("pairlist")
        self.list.setAccessibleName("Saved pairs")
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(48)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.add_button = ctl_button("Add pair")
        head = QHBoxLayout()
        head.setContentsMargins(14, 0, 14, 0)
        head.addWidget(v4_label("Pairs", Role.HEADING, height=32))
        head.addStretch(1)
        head.addWidget(self.add_button)
        col.addLayout(head)
        col.addWidget(self.list, 1)
        row.addWidget(self.stone)
        self.editor = PairEditor()
        row.addWidget(self.editor, 1)

        self.list.currentRowChanged.connect(self._on_row)
        self.list.itemClicked.connect(self._open_item)
        self.list.itemActivated.connect(lambda i: (self._open_item(i), self._focus_first()))
        self.add_button.clicked.connect(lambda: self.new_pair())
        self.editor.edited.connect(self._on_edit)
        self.editor.save_button.clicked.connect(self._save)
        self.editor.cancel_button.clicked.connect(self._cancel)
        self.editor.use_button.clicked.connect(self._use)
        self.editor.delete_button.clicked.connect(self._delete)
        self.editor.sync_button.clicked.connect(self._sync)
        self._render_list()
        self._render(load=True)
        self.reload()

    def set_left(self, width: int) -> None:
        self.stone.setFixedWidth(width)

    # -- loading ------------------------------------------------------------------------------

    def reload(self) -> None:
        """Re-read pairs, characters and sources off the UI thread (they stat files)."""
        self._seq += 1
        s = self._services
        self._start(
            f"load:{self._seq}",
            lambda: (
                s.list_pairs(),
                s.detected_characters(),
                s.list_build_sources(),
                s.list_guide_sources(),
            ),
        )

    def refresh(self, live: Any = None) -> None:
        """From the tick: reload only when the pair state moved."""
        state = self._services.pair_state()
        if state != self._state:
            self._state = state
            self.reload()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self.reload()  # saves and .build files may have changed

    def _start(self, tag: str, fn: Any) -> None:
        QThreadPool.globalInstance().start(Job(tag, fn, self._signals))

    def _write(self, tag: str, fn: Any) -> None:
        focused = self.window().focusWidget()  # asked before the control is disabled
        self._had_focus = focused is not None and self.isAncestorOf(focused)
        self._busy = True
        self._write_sel = self._sel
        self._bad_code = None
        self._result = (WORKING, "muted", "")
        self._render()
        self._start(tag, fn)

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        if tag.startswith("load:"):
            if int(tag[5:]) != self._seq:
                return  # a newer load supersedes this one
            if error:
                log.error("loading pairs failed", exc_info=error)
                self._result = (UNEXPECTED, "bad", "")
                self._render()
                return
            self._pairs, self._detected, self._builds, self._guides = result
            self._state = self._services.pair_state()
            self._choose()
            return
        self._busy = False
        self._result = None
        if error:
            if self._sel == self._write_sel:
                self._failed(error)
                return
            log.warning("pair change failed", exc_info=error)  # another pair is on screen now
            self._render()
            return
        if tag == "sync":
            text = SYNC_MESSAGES.get(result, "")
            self._result = (text, "bad" if result == "none" else "good", "", "build")
            self._loaded_sel = "unset"
        elif tag == "save":
            self._adding, self._sel = False, result.id
            self._loaded_sel = "unset"
        elif tag == "delete":
            self._pairs = [p for p in self._pairs if p.id != self._write_sel]
            self._sel, self._loaded_sel = None, "unset"
            self._render_list()
        self._announce()
        self._render()
        self._keep_focus()
        self.reload()
        self.changed.emit()

    def _keep_focus(self) -> None:
        """A write disables the control it came from; put focus back on the pairs."""
        if self._had_focus:
            self.focus_home()

    def focus_home(self) -> None:
        """The pair list, or Add pair when there is nothing in it."""
        has_pairs = any(p.id is not None for p in self._pairs)
        (self.list if has_pairs else self.add_button).setFocus()

    def _failed(self, error: Exception) -> None:
        tip = ""
        if isinstance(error, PairError | PobCodeError | ValueError):  # already user-facing words
            text = f"✕ {error}"
            if "doesn't open links" in str(error):  # too long for one line
                text, tip = LINKS_REFUSED, str(error)
        else:
            log.error("pair change failed", exc_info=error)
            text = UNEXPECTED
        ed = self.editor
        bad_name = getattr(error, "code", "") == "bad_character"
        field = ed.guide if ed.guide.dirty and not ed.build.dirty else ed.build
        at = "character" if bad_name else field.side
        if text == UNEXPECTED:
            at = "guide"  # not about any one field: stays above the buttons
        self._result = (text, "bad", tip or text, at)
        self._bad_code = at if isinstance(error, PobCodeError) else None
        self._render()
        self._announce()
        if bad_name:
            ed.character.setFocus()
        else:
            (field.paste if field.draft.value == "new" else field.combo).setFocus()

    def _announce(self) -> None:
        QAccessible.updateAccessibility(
            QAccessibleEvent(self.editor.message, QAccessible.Event.Alert)
        )

    # -- selection ----------------------------------------------------------------------------

    def _pair(self) -> Any:
        return next((p for p in self._pairs if p.id == self._sel), None)

    def _choose(self) -> None:
        """Keep the selection if it still exists, else the active pair, the first, or a new one."""
        if not self._adding and self._pair() is None:
            active = next((p for p in self._pairs if p.active), None)
            first = active or (self._pairs[0] if self._pairs else None)
            self._sel = first.id if first else None
            self._loaded_sel = "unset"
        self._render_list()
        self._render(load=self._loaded_sel != self._sel or not self.dirty)

    def edit(self, pair_id: int) -> None:
        self._adding, self._sel, self._result = False, pair_id, None
        self._render_list()
        self._render(load=True)

    def new_pair(self, character: str = "") -> None:
        self._adding, self._sel, self._result = True, None, None
        self._prefill = character
        self._render_list()
        self._render(load=True)
        self.editor.character.setFocus()

    def _on_row(self, row: int) -> None:
        self._open_item(self.list.item(row))

    def _open_item(self, item: QListWidgetItem | None) -> None:
        pair_id = None if item is None else item.data(Qt.ItemDataRole.UserRole)
        if pair_id is not None and (self._adding or pair_id != self._sel):
            self.edit_selected(pair_id)

    def edit_selected(self, pair_id: int) -> None:
        self._adding, self._sel, self._result = False, pair_id, None
        self._render(load=True)

    def _focus_first(self) -> None:
        build = self.editor.build.segments
        next(b for b in build.buttons.values() if b.isChecked()).setFocus()

    # -- rendering ----------------------------------------------------------------------------

    def _render_list(self) -> None:
        lst = self.list
        scroll = lst.verticalScrollBar().value()
        lst.blockSignals(True)
        lst.clear()
        for pair in self._pairs:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, pair.id)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, _row_spoken(pair))
            item.setSizeHint(QSize(0, 48))
            lst.addItem(item)
            row = PairRow(pair)
            row.owner, row.item = lst, item
            build = pair.build.label if pair.build else NO_POB
            row.setToolTip(f"{pair.name}\n{build}")
            lst.setItemWidget(item, row)
            if pair.id == self._sel:
                lst.setCurrentItem(item)
        if not self._pairs:
            item = QListWidgetItem(NO_PAIRS)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setSizeHint(QSize(0, 48))
            lst.addItem(item)
        if self._sel is None:
            lst.setCurrentRow(-1)
        lst.verticalScrollBar().setValue(scroll)
        lst.blockSignals(False)

    @property
    def dirty(self) -> bool:
        ed = self.editor
        if self._sel is None:
            return bool(ed.character.currentText().strip() or ed.build.dirty or ed.guide.dirty)
        return ed.build.dirty or ed.guide.dirty

    def _render(self, load: bool = False) -> None:
        ed, pair = self.editor, self._pair()
        new = pair is None
        ed.blockSignals(True)
        if load:
            self._loaded_sel = self._sel
            ed.build.load(pair.build if pair else None, "save" if new else None)
            ed.guide.load(pair.guide if pair else None, None)
        self._render_character(pair, load)
        ed.build.render(self._builds)
        ed.guide.render(self._guides)
        ed.blockSignals(False)
        ed.setAccessibleName("New pair" if new else f"Pair: {pair.name}")
        self._render_foot()
        self.list.setEnabled(not self._busy)
        self.add_button.setEnabled(not self._busy)
        ed.setEnabled(not self._busy)

    def _render_character(self, pair: Any, load: bool) -> None:
        ed = self.editor
        ed.character.setVisible(pair is None)
        ed.fixed_name.setVisible(pair is not None)
        ed.fixed_level.setVisible(pair is not None)
        if pair is not None:
            ed.fixed_name.setText(pair.character)
            level = None if pair.level is None else str(pair.level)
            ed.fixed_level.setText(" ".join(p for p in (pair.class_, level) if p))
            return
        typed = ed.character.currentText()
        if load:  # the prefill is used once: a cleared field stays cleared
            typed, self._prefill = self._prefill or typed, ""
        ed.character.clear()
        ed.character.addItems([d.name for d in self._detected])
        ed.character.setCurrentIndex(-1)
        ed.character.setEditText(typed)

    def _render_foot(self) -> None:
        ed, pair = self.editor, self._pair()
        new = pair is None
        dirty = not new and (ed.build.dirty or ed.guide.dirty)
        complete = ed.build.draft.complete and ed.guide.draft.complete
        ed.save_button.setText("Save pair" if new else "Save")
        ed.save_button.setVisible(new or dirty)
        ed.save_button.setEnabled(
            complete and (not new or bool(ed.character.currentText().strip()))
        )
        ed.cancel_button.setVisible((new and bool(self._pairs)) or dirty)
        ed.use_button.setVisible(not new and not dirty and not pair.active)
        ed.active_label.setVisible(not new and not dirty and pair.active)
        ed.delete_button.setVisible(not new)
        build = None if new else pair.build
        ed.sync_button.setVisible(
            build is not None and build.kind == "save" and build.state == "changed" and not dirty
        )
        self._render_message(pair, dirty)

    def _render_message(self, pair: Any, dirty: bool) -> None:
        ed = self.editor
        for side in (ed.build, ed.guide):
            set_props(side.paste, invalid=bool(self._result) and self._bad_code == side.side)
        if self._result:
            ed.say(*self._result, beside=self._bad_code == self._result[-1])
            return
        if pair is None:
            ed.say("")
            return
        build, guide = pair.build, pair.guide
        if not dirty and build is not None and build.state == "missing":
            ed.say(SAVE_MISSING, "warn", str(build.path or ""), "build")
        elif not dirty and build is not None and build.state == "changed":
            ed.say(SAVE_CHANGED, "warn", str(build.path or ""), "build")
        elif not dirty and guide is not None and guide.state == "missing":
            ed.say(GUIDE_MISSING, "warn", str(guide.path or ""))
        else:
            ed.say("")

    def _on_edit(self) -> None:
        self._result = None
        self._render_foot()

    # -- writes -------------------------------------------------------------------------------

    def _save(self) -> None:
        ed, s = self.editor, self._services
        build, guide = ed.build.draft.choice(), ed.guide.draft.choice()
        if self._sel is None:
            character = ed.character.currentText()
            # only the first pair (or with none chosen) starts being followed
            activate = s.pair_state().status in ("none_saved", "none_active")
            self._write("save", lambda: s.create_pair(character, build, guide, activate=activate))
        else:
            pair_id = self._sel
            self._write("save", lambda: s.set_pair_sources(pair_id, build, guide))

    def _cancel(self) -> None:
        self._adding, self._result = False, None
        self._loaded_sel = "unset"
        if self._sel is None:
            self._choose()
        else:
            self._render(load=True)

    def _use(self) -> None:
        pair_id, s = self._sel, self._services
        self._write("use", lambda: s.activate_pair(pair_id))

    def _sync(self) -> None:
        pair_id, s = self._sel, self._services
        self._write("sync", lambda: s.sync_my_build(pair_id))

    def _delete(self) -> None:
        pair, s = self._pair(), self._services
        if pair is not None and self._confirm_delete(pair):
            pair_id = pair.id
            self._write("delete", lambda: s.delete_pair(pair_id))

    def delete_dialog(self, pair: Any) -> QDialog:
        box = QDialog(self)
        box.setWindowTitle("Delete pair")
        box.setAccessibleName("Delete pair")
        box.setFixedWidth(400)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)
        lay.addWidget(v4_label("Delete this pair?", Role.VALUE, height=22))
        lay.addWidget(v4_label(pair.name, Role.BODY, elide=True, height=19))
        build = pair.build.label if pair.build else NO_POB
        label = v4_label(build, Role.SMALL, "text2", elide=True, height=18)
        label.elide_mode = Qt.TextElideMode.ElideMiddle
        lay.addWidget(label)
        lay.addWidget(v4_label("Your PoB files stay on disk.", Role.SMALL, "muted", height=18))
        lay.addSpacing(8)
        foot = QHBoxLayout()
        foot.addStretch(1)
        box.delete_button = ctl_button("Delete", primary=True)
        box.cancel_button = ctl_button("Cancel")
        box.delete_button.setAutoDefault(False)
        box.cancel_button.setDefault(True)
        box.delete_button.clicked.connect(box.accept)
        box.cancel_button.clicked.connect(box.reject)
        foot.addWidget(box.delete_button)
        foot.addWidget(box.cancel_button)
        lay.addLayout(foot)
        box.cancel_button.setFocus()
        return box

    def _confirm_delete(self, pair: Any) -> bool:
        dim = dim_behind(self.window())
        box = self.delete_dialog(pair)
        try:
            return box.exec() == QDialog.DialogCode.Accepted
        finally:
            dim.deleteLater()
            box.deleteLater()
