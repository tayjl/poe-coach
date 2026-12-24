"""Character tab (surfaces spec §1.2, independence plan §3): the paper doll, PoB-checked stats,
the selected slot, capture mode and the two dialogs behind `Quests` and `Compare with game`."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, replace
from functools import partial
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QMetaMethod,
    QObject,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QThreadPool,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QPainter,
    QPaintEvent,
    QPolygonF,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from poecoach.core.services import MainSkill, PairError, Setup, SkillDps, SlotView
from poecoach.ui import art
from poecoach.ui.beststats import BestStats
from poecoach.ui.calibrate import CalibrateDialog
from poecoach.ui.capture import CaptureBanner
from poecoach.ui.itemtip import ItemTip, TipContext
from poecoach.ui.ledger import (
    AttrRow,
    DefenceTable,
    HeroPair,
    NumberRow,
    PoolShelf,
)
from poecoach.ui.ornament import (
    FocusVisible,
    paint_focus_ring,
    plate_path,
)
from poecoach.ui.pairs_page import NO_POB, SYNC_MESSAGES, ctl_button, describe_build
from poecoach.ui.paperdoll import PAPERDOLL, WEAPON_SETS, PaperDoll
from poecoach.ui.picker import (
    ADD,
    EDIT_PAIRS,
    IN_GAME,
    SAVE_GONE,
    MismatchLine,
    PairMenu,
    RemadeLine,
    SkillMenu,
)
from poecoach.ui.quests import QuestsDialog
from poecoach.ui.rail import NextRail
from poecoach.ui.setup import AskBar, GemsPanel, slot_words
from poecoach.ui.stones import BlockHead, Stone
from poecoach.ui.theme import (
    BLOCK_TOP,
    BONE,
    BONE_2,
    CRIMSON,
    IRON_DIM,
    OXBLOOD,
    PIT,
    Role,
    left_width,
)
from poecoach.ui.widgets import Job, JobSignals, make_label, mod_words, set_props, stage_sign
from poecoach.ui.widgets import ago as _ago
from poecoach.ui.widgets import v4_label as _label

NOT_SEEN = "Not seen yet"
MAIN_SLOTS = (
    "Weapon 1",
    "Weapon 2",
    "Helmet",
    "Body Armour",
    "Gloves",
    "Boots",
    "Amulet",
    "Ring 1",
    "Ring 2",
    "Belt",
)
SMALL_SLOTS = ("Flask 1", "Flask 2", "Charm 1", "Charm 2")
NO_LOG = (
    "Can't find the game log",
    "poe-coach looks for Client.txt in your Steam or standalone Path of Exile 2 folder. "
    "Start the game once, or choose the file in Settings.",
)
WAITING = (
    "Waiting for Path of Exile 2",
    "Play a character and poe-coach picks it up from the game log. Nothing to set up.",
)
NO_GEAR = ("No gear yet", "Copy the gear you wear, or paste a PoB code.")
NO_NUMBERS = ("No numbers yet", "Add your gear and they appear here.")
ENGINE_OFF = "◆ No PoB numbers"
ENGINE_OFF_TIP = "Exact numbers are off. Go to Settings → Engine to download."
NO_POB_NUMBERS = "No PoB numbers"
CUE = "Numbers off?"
MAX_HIT_TIP = "Biggest single hit you survive. PoB, your build's settings."
NUDGE = "Numbers look off? Compare with your character panel (1 min)"
OLD_TREE = "Old 0.5 tree"
CHECKING = "Checking with PoB…"
NO_LEVEL = "Level not known yet. Enter an area in the game."
FULLSCREEN = "Set the game to Windowed Fullscreen, or poe-coach can't show over it."
NO_MATCH = "Those don't fit your gear. Check the three numbers."
_GEM_TEXT = re.compile(r"^Rarity: Gem", re.MULTILINE)
NOT_SAVED = "Not saved, try again"


@dataclass(frozen=True)
class Marker:
    text: str
    tone: str  # good | warn | text2 | muted
    spoken: str


@dataclass(frozen=True)
class Walk:
    """The gear being copied during setup, for the overlay: slot -> known."""

    key: str  # the same as long as it is one list: a character's, until they want setup again
    slots: tuple[tuple[str, bool], ...]
    next: str | None  # the slot to copy now; None when all are known
    words: str = ""  # how it is called
    note: str = ""  # what came of the last copy
    error: bool = False


GEAR_BLOCKED = "Choose the pair for this character first."
NO_STAGE = "No stage for your level"


def _target(guide: Any, slot: str, level: int | None) -> Any:
    """The guide's target for `slot` at the character's current stage, or None."""
    if guide is None:
        return None
    stage = next((s for s in guide.stages if s.ordinal == guide.current), None)
    found = [t for t in (stage.targets if stage else ()) if t.slot == slot]
    now = [t for t in found if t.from_level is None or level is None or t.from_level <= level]
    return (now or found or [None])[0]


def marker_for(sv: SlotView, guide: Any, level: int | None, no_stage: bool = False) -> Marker:
    """The tile's guide marker: a glyph plus a word, never colour alone (surfaces §1.2)."""
    if guide is None:
        if no_stage:  # a guide is chosen: saying "no guide" would be wrong
            return Marker(f"— {NO_STAGE}", "text2", NO_STAGE.lower())
        return Marker("— No guide", "muted", "no guide")
    target = _target(guide, sv.slot, level)
    wants = target.unique_name if target else None

    def wants_marker() -> Marker | None:
        if wants is None:
            return None
        if target.from_level is not None and level is not None and target.from_level > level:
            return Marker(
                f"⏳ {wants} at {target.from_level}",
                "text2",
                f"guide wants {wants} at level {target.from_level}",
            )
        return Marker(f"! Guide: {wants} now", "warn", f"guide wants {wants} now")

    ref = sv.guide
    if ref is not None and ref.status == "now":
        return Marker("✓ Matches your guide", "good", "matches your guide")
    if ref is not None and ref.status == "later":
        lvl = ref.from_level
        at = f"{lvl}" if lvl is not None else (ref.from_stage or "later")
        name = ref.unique_name or sv.name
        return Marker(f"⏳ {name} at {at}", "text2", f"guide wants {name} at {at}")
    if ref is not None and ref.status == "earlier":
        stage = ref.from_stage or ref.stage_label or "an earlier stage"
        return Marker(f"↻ Guide changed this at {stage}", "warn", f"guide changed this at {stage}")
    total = len(sv.mods_hit) + len(sv.mods_missing)
    if total:
        n = len(sv.mods_hit)
        return Marker(
            f"{n} of {total} guide mods",
            "warn" if n == 0 else "text2",
            f"{n} of {total} guide mods",
        )
    if (found := wants_marker()) is not None:
        return found
    if target is not None and target.priorities and sv.name is None:
        m = min(len(target.priorities), 3)
        return Marker(f"0 of {m} guide mods", "warn", f"0 of {m} guide mods")
    if target is not None and not target.priorities and ref is None:
        return Marker("\u2014 No guide stats", "muted", "the guide lists no stats")
    return Marker("— Not in your guide", "muted", "not in your guide")


def _short_marker(m: Marker) -> str | None:
    """The tip's one-line guide marker for a unique target or a guide change, else None."""
    glyph = m.text[:1]
    if glyph == "✓":
        return "✓ Guide item"
    if glyph == "!":
        return "! Guide item now"
    if glyph == "↻":
        return "↻ Guide moved on"
    if glyph == "⏳":
        return f"⏳ Guide item at {m.text.rpartition(' at ')[2]}"
    return None


def _rarity(sv: SlotView) -> str | None:
    return sv.rarity.lower() if sv.rarity else None


def _dark() -> bool:
    """Grain is for the dark theme only: skipped in light mode and high-contrast palettes."""
    return (
        QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light and not _high_contrast()
    )


def _high_contrast() -> bool:
    """The system's own high-contrast setting (not a guess from the palette)."""
    style = QGuiApplication.styleHints()  # keep it: the accessibility object dies with a temporary
    return style.accessibility().contrastPreference() == Qt.ContrastPreference.HighContrast


def _chip(text: str = "") -> QLabel:
    lab = _label(text, Role.STATUS, height=22)
    lab.setStyleSheet(
        f"QLabel {{ background: {BLOCK_TOP}; border: 1px solid {IRON_DIM}; padding: 0 7px;"
        f" color: {BONE}; }}"
    )
    return lab


class NamePlate(FocusVisible, QAbstractButton):
    """The OXBLOOD name plate, and the pair picker: one button. A name too wide for it ends in
    "…", and the tooltip and accessible name carry it whole."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(84)
        # a button's default policy would let a long name widen the whole column
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._who = ""  # class and level, for the spoken name
        self._pair = False
        self._parts = ("", "", "")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 0)  # the name box is 40 tall: 32 plus 4 px each side
        lay.setSpacing(0)
        self.name = _label("", Role.NAME, elide=True, height=40)
        self.sub = _label("", Role.BODY, "text2", elide=True, height=22)
        self.stage = _chip()
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(self.sub)
        row.addWidget(self.stage)
        row.addStretch(1)
        top = QHBoxLayout()
        top.addWidget(self.name, 1)
        top.addSpacing(20)  # room for the caret
        lay.addLayout(top)
        lay.addLayout(row)
        lay.addStretch(1)
        self.name.installEventFilter(self)

    def set_character(
        self, name: str, sub: str, stage: str, base: str = "", build: str = ""
    ) -> None:
        """`build` only when the character has more than one saved pair."""
        self.name.setText(name)
        self._parts = (sub, stage, build)
        self.sub.setToolTip(base)  # the base class, e.g. "Warrior"
        self.stage.setToolTip(stage)
        self.stage.setVisible(bool(stage))
        self._who = f"{sub} · {build}" if build else sub
        self._pair = True
        self._fit()
        self._sync()
        self.update()

    def _fit(self) -> None:
        """One line: the build name gives way first (180 px down to 60), then the zone."""
        who, stage, build = self._parts
        inner = self.width() - 28
        fm, chip = self.sub.fontMetrics(), self.stage.fontMetrics()
        pad = 18  # the chip's padding and border
        if build:
            chip_w = chip.horizontalAdvance(stage) + pad + 10 if stage else 0
            room = inner - chip_w - fm.horizontalAdvance(f"{who} · ")
            cut = fm.elidedText(build, Qt.TextElideMode.ElideMiddle, max(60, min(180, room)))
            who = f"{who} · {cut}"
        self.sub.setText(who)
        room = inner - fm.horizontalAdvance(who) - 10 - pad
        self.stage.setText(chip.elidedText(stage, Qt.TextElideMode.ElideRight, max(40, room)))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def set_prompt(self, title: str, sub: str) -> None:
        """No pair to name: what to do instead."""
        self.set_character(title, sub, "")
        self._pair = False
        self._sync()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.name and event.type() == QEvent.Type.Resize:
            self._sync()
        return False

    def _sync(self) -> None:
        full = self.name.full_text()
        if self._pair:
            who = self._who.replace(" · ", ", ").replace("Level ", "level ")
            text = ", ".join(t for t in (f"Pair: {full}", who) if t) + ". Change pair"
        else:
            text = f"{full}. {self._who}"
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            if self.name.text() != self.name.full_text():  # a cut name: show it whole
                QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), self.toolTip(), self)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        down = (
            event.key() == Qt.Key.Key_Down and event.modifiers() & Qt.KeyboardModifier.AltModifier
        )
        if down or event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)  # Space

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        r = QRectF(self.rect())
        path = plate_path(r)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(path, QColor(OXBLOOD))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setClipPath(path)
        p.fillRect(0, 0, self.width(), 1, QColor(CRIMSON))
        p.fillRect(0, 0, 1, self.height(), QColor(CRIMSON))
        p.setClipping(False)
        x = self.name.x() + self.name.fontMetrics().horizontalAdvance(self.name.text()) + 8
        x = min(x, self.name.geometry().right() + 8)
        y = self.name.geometry().center().y() - 2
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BONE_2))
        p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + 12, y), QPointF(x + 6, y + 7)]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.focus_visible:
            paint_focus_ring(p, r, 4)  # inside the deepest bottom cut (3 px)


class _Hair(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(1)

    def paintEvent(self, event: QPaintEvent) -> None:
        QPainter(self).fillRect(self.rect(), QColor(IRON_DIM))


# (compact, mismatch line) -> top edge + padding, bottom padding, gap at a hairline,
# gap above the attribute row (its ring room takes 3 px of it), space under that row
_LEDGER = {
    (False, False): (7, 7, 16, 13, 6),
    (False, True): (7, 4, 6, 3, 0),
    (True, False): (6, 5, 9, 6, 2),
    (True, True): (6, 4, 5, 2, 0),
}


class Ledger(Stone):
    """Defences, guard, offence and attributes, or the one line that says why there are none."""

    def __init__(self) -> None:
        super().__init__()
        self.head = BlockHead("Defences", "Max hit")
        self.head.aside.setToolTip(MAX_HIT_TIP)
        self.table = DefenceTable()
        self.guard, self.offence = NumberRow("guard"), NumberRow("offence")
        self.attrs = AttrRow()
        self.gaps = [QWidget() for _ in range(5)]
        self.above, self.under = QWidget(), QWidget()
        hairs = [_Hair() for _ in range(3)]
        g = self.gaps
        self.nums = QWidget()
        lay = QVBoxLayout(self.nums)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for w in (self.head, self.table, g[0], hairs[0], g[1], self.guard, g[2], hairs[1], g[3],
                  self.offence, g[4], hairs[2], self.above, self.attrs, self.under):  # fmt: skip
            lay.addWidget(w)
        self._offence_group = (g[2], hairs[1], g[3], self.offence)

        self.message = QWidget()
        ml = QVBoxLayout(self.message)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(0)
        self.msg_title = _label("", Role.VALUE, "text2")
        self.msg_title.setWordWrap(True)
        self.msg_body = _label("", Role.BODY, "text2")
        self.msg_body.setWordWrap(True)
        self.engine_button = QPushButton("Open Engine settings")
        self.retry_button = QPushButton("Try again")
        ml.addWidget(self.msg_title)
        ml.addWidget(self.msg_body)
        for b in (self.engine_button, self.retry_button):
            b.setObjectName("msgbutton")  # theme.py keeps these 28 px
            set_props(b, compact=True)
            b.setFixedHeight(28)
            ml.addSpacing(6)
            ml.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        ml.addStretch(1)
        self.body.addWidget(self.nums)
        self.body.addWidget(self.message)
        self.body.addStretch(1)

    def fit(self, compact: bool, mismatch: bool, capturing: bool, room: int) -> None:
        """Whole-pixel heights of spec §3. A column shorter than the spec's sizes (a native
        title bar, a capture banner) takes the difference out of the gaps, equally."""
        top, bottom, gap, above, under = _LEDGER[compact, mismatch]
        offence = not (capturing or (compact and mismatch))
        for w in self._offence_group:
            w.setVisible(offence)
        self.table.set_compact(compact, tight=mismatch)
        rows = 5 * (22 if compact else 29 if mismatch else 30)
        fixed = top + bottom + 26 + rows + 36 + 49 + under + (37 if offence else 0) + 2
        gaps = 5 if offence else 3  # beside the hairlines; `above` is the sixth
        short = fixed + gaps * gap + above - room
        if short > 0:
            cut = -(-short // (gaps + 1))
            gap, above = max(2, gap - cut), max(2, above - cut)
        for w in self.gaps:
            w.setFixedHeight(gap)
        self.above.setFixedHeight(above)
        self.under.setFixedHeight(under)
        self.body.setContentsMargins(11, top, 11, bottom)
        self.setFixedHeight(fixed + gaps * gap + above)


class StatsPanel(QWidget):
    """Hero and pools, the ledger, then the one-line foot."""

    open_engine_settings = Signal()
    try_again = Signal()
    compare = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._numbers = False
        # a main skill just picked, (None,) for automatic, until its numbers are in
        self.working: tuple[SkillDps | None] | None = None
        self._age = self._age_tip = self._note = ""
        self._old_tree = False
        self._behind = 0
        self._build_state = "ok"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        head = QWidget()
        hl = QVBoxLayout(head)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        self.hero, self.pools = HeroPair(), PoolShelf()
        hl.addWidget(self.hero)
        hl.addWidget(self.pools)
        self.ledger = Ledger()
        self.msg_title, self.msg_body = self.ledger.msg_title, self.ledger.msg_body
        self.engine_button = self.ledger.engine_button
        self.retry_button = self.ledger.retry_button

        self.foot = Stone()
        row = QHBoxLayout()
        row.setSpacing(6)
        self.compare_button = QPushButton("Compare with game")
        self.compare_button.setToolTip(NUDGE)
        self.cue = _label(CUE, Role.SMALL, "warn", height=28)
        self.cue.setToolTip(NUDGE)
        self.cue.hide()
        self._offer = False  # the calibration offer is waiting for the user
        self.line = _label("", Role.SMALL, "text2", elide=True, height=28)
        self.line.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.fix_button = QPushButton("Fix")
        self.fix_button.setAccessibleName("Fix the missing PoB save in Settings")
        self.foot_sync = QPushButton("Sync")
        self.foot_sync.setAccessibleName("Sync: load the changed save file")
        row.addWidget(self.compare_button)
        row.addWidget(self.cue, 1)  # spare width: the button keeps its own
        row.addWidget(self.line, 1)
        for b in (self.fix_button, self.foot_sync):
            b.setToolTip(b.accessibleName())
            row.addWidget(b)
        for b in (self.compare_button, self.fix_button, self.foot_sync):
            set_props(b, compact=True)
            b.setFixedHeight(28)
        self.foot.body.addLayout(row)
        for w in (head, self.ledger, self.foot):
            outer.addWidget(w)

        self.engine_button.clicked.connect(self.open_engine_settings)
        self.retry_button.clicked.connect(self.try_again)
        self.compare_button.clicked.connect(self.compare)
        self.compare_button.clicked.connect(lambda: self.offer(False))  # taken up
        self.set_compact(False)
        self.blank()

    def set_compact(self, compact: bool) -> None:
        self.hero.set_compact(compact)
        self.pools.set_compact(compact)
        top, bottom = (8, 7) if compact else (9, 9)
        self.foot.body.setContentsMargins(11, top, 11, bottom)
        self.foot.setFixedHeight(28 + top + bottom)

    def _sync_foot(self) -> None:
        """One line, the most pressing thing first: sync result, save problem, behind, age."""
        bad = self._build_state in ("missing", "changed")
        tone = "warn"
        if self._note:
            text = tip = self._note
            tone = "text2"
        elif bad:
            text = tip = f"! PoB save {self._build_state}"
        elif self._behind >= 3:
            text = f"! {self._behind} levels behind"
            tip = f"PoB save {self._behind} levels behind. Sync in PoB2 for current gear."
        elif self._numbers and self._old_tree:
            text, tip = f"! {OLD_TREE}", self._age_tip
        else:
            text, tip, tone = self._age, self._age_tip, "text2"
        self.line.setText(text)
        self.line.setToolTip(tip)
        set_props(self.line, tone=tone)
        self.compare_button.setEnabled(self._numbers)
        # the cue has the age's room; a result or a warning wins it back
        cue = self._offer and self._numbers and tone == "text2" and not self._note
        self.cue.setVisible(cue)
        self.line.setVisible(not cue)
        self.fix_button.setVisible(self._build_state == "missing")
        self.foot_sync.setVisible(self._build_state == "changed" or (self._behind >= 3 and not bad))

    def offer(self, on: bool) -> None:
        self._offer = on
        self._sync_foot()

    def set_behind(self, levels: int) -> None:
        self._behind = levels
        self._sync_foot()

    def set_build_state(self, state: str) -> None:
        self._build_state = state
        self._sync_foot()

    def set_sync_note(self, text: str) -> None:
        self._note = text
        self._sync_foot()

    def _no_numbers(self, why: str) -> None:
        self._numbers, self._age, self._age_tip = False, "", ""
        self.hero.set_stats(None, why, working=self.working)  # the focused line must not hide
        self.pools.set_stats(None, why)

    def blank(self) -> None:
        """No pair chosen: dashes and an empty ledger."""
        self._no_numbers("Choose a pair first")
        self._note, self._behind, self._build_state = "", 0, "ok"
        self.ledger.nums.hide()
        for w in (self.msg_title, self.msg_body, self.engine_button, self.retry_button):
            w.hide()
        self.ledger.message.hide()
        self._sync_foot()

    def show_message(self, title: str, body: str, *, engine: bool = False, error: bool = False,
                     retry: bool = False) -> None:  # fmt: skip
        self._no_numbers(title.lstrip("◆ ").rstrip("…."))
        self.msg_title.show()
        self.msg_title.setText(title)
        self.msg_title.setToolTip(ENGINE_OFF_TIP if engine else "")
        self.msg_body.setText(body)
        self.msg_body.setVisible(bool(body))
        set_props(self.msg_body, tone=None, role="error" if error else "secondary")
        self.engine_button.setVisible(engine)
        self.retry_button.setVisible(retry)
        self.ledger.nums.hide()
        self.ledger.message.show()
        self._sync_foot()

    def show_numbers(
        self,
        stats: Any,
        computing: bool,
        act: int | None = None,
        skill: MainSkill | None = None,
    ) -> None:
        self._numbers = True
        self.hero.set_stats(stats, skill=skill, working=self.working)
        for w in (self.pools, self.ledger.guard, self.ledger.offence, self.ledger.attrs):
            w.set_stats(stats)
        self.ledger.table.set_stats(stats, act=act)
        self.ledger.message.hide()
        self.ledger.nums.show()
        version = (
            f"Path of Building {stats.engine_version or '?'} · "
            f"Passive tree {stats.tree_version or '?'}"
        )
        age = _ago(stats.computed_at) if stats.computed_at else ""
        self._age = "PoB · checking" if computing else f"PoB · {age}" if age else "PoB"
        self._age_tip = f"{version} · {age}" if age else version
        self._old_tree = stats.legacy_tree
        self._sync_foot()

    def show_checking(self) -> None:
        """First computation: no numbers yet."""
        self.show_message(CHECKING, "")


class CharacterView(QWidget):
    open_engine_settings = Signal()
    # None: just open Settings · Pairs; int: edit that pair; str: add a pair for that character
    open_log_settings = Signal()
    open_pairs = Signal(object)
    pairs_changed_here = Signal()  # the picker or the mismatch button wrote something
    old_gear_cleared = Signal()  # a card worked out before this is now wrong
    open_tree = Signal()
    capture_changed = Signal(bool)  # a capture walk started (True) or ended (False)
    data_stale = Signal()  # something the page data is made from was written here
    choose_guide = Signal()
    engine_wanted = Signal()  # setup has begun: get the calculator meanwhile
    walk_changed = Signal(object)  # Walk | None: what the overlay shows during setup
    answered = Signal(object, bool)  # a short question in town, yes or no

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._live: Any = None
        self._engine_ready = False
        self._engine_version: str | None = None
        self._computing = False
        self._dirty = False
        self._sig: Any = None
        self._key: Any = None
        self._pair_state: Any = None
        self._pair_list: list[Any] = []
        self.pair_menu: PairMenu | None = None
        self.skill_menu: SkillMenu | None = None
        # (page's main skill when picked, the picked skill or None for automatic)
        self._picked: tuple[MainSkill | None, SkillDps | None] | None = None
        self._writing = False  # that pick is still being written
        self._shown_skill: MainSkill | None = None
        self._guide: Any = None
        self._views: dict[str, SlotView] = {}
        self._gear_gen: int | None = None  # pair_gen the gear on screen was read under
        self._remade_gen: int | None = None  # and the one the remade question was
        self._answering: bool | None = None  # `clear` of the remade answer being written
        self._set = 1
        self._pick_error = ""  # a failed pick while no pair is chosen
        self._cap: dict[str, Any] | None = None  # capture mode: {order, i, got, who, gen}
        self._asks: Setup | None = None  # what setup still needs; None = not its turn
        self._asks_who = ""  # whom the page last asked about
        self.closing = False  # the app is quitting: the services are about to go
        self._resume = False  # the player wants what was put off
        self._walks = 0  # how often they did
        self._answers: set[str] = set()  # "who" | "attributes" being written: no second click
        self._setup_on = False  # the page is laid out for setup
        self._ready = False  # setup has just ended: say so until the player has seen it
        self._editing = False  # the player opened their gems
        self._engine_state = ""
        self._downloading = False
        self._twin = ""  # the copy that may be a second one of the same
        self._walk: Walk | None = None
        self._walk_paused = ""  # the player closed it on the overlay: how to go on
        self._exclusive = False  # the game is in exclusive fullscreen
        self._compact = False
        self._said_no_stage = False  # what the doll's markers say now
        self._nudged = False
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_job)
        self._quests: QuestsDialog | None = None
        self._calibrate: CalibrateDialog | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        # The page paints its own PIT ground (and grain): the stacks must not cover it with GROUND.
        self.stack.setStyleSheet("QStackedWidget { background: transparent; }")
        outer.addWidget(self.stack)

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.setContentsMargins(24, 24, 24, 24)
        el.setSpacing(12)
        self.empty_title = make_label("", "xl")
        self.empty_body = make_label("", "secondary", wrap=True)
        self.log_button = ctl_button("Choose Client.txt")
        self.log_button.clicked.connect(self.open_log_settings)
        el.addWidget(self.empty_title)
        el.addWidget(self.empty_body)
        el.addWidget(self.log_button, 0, Qt.AlignmentFlag.AlignLeft)
        el.addStretch(1)

        page = QWidget()
        rows = QVBoxLayout(page)
        rows.setContentsMargins(8, 8, 8, 8)  # the masonry's outer margin; joints are 4 px
        rows.setSpacing(4)
        cols = QHBoxLayout()
        cols.setSpacing(4)
        rows.addLayout(cols, 1)
        self.ask = AskBar()
        rows.addWidget(self.ask)
        left, self._left = self._column()
        right, self._right = self._column()
        self.left_scroll, self.right_scroll = left, right
        cols.addWidget(left)
        cols.addWidget(right, 1)
        self.stack.addWidget(page)
        self.stack.addWidget(empty)
        self._build_header()
        self.banner = CaptureBanner()
        self._left.insertWidget(1, self.banner)  # directly under the plate
        self._build_body()
        self._wire()
        self._fit_columns()
        self.refresh()

    # -- building -------------------------------------------------------------------------

    @staticmethod
    def _column() -> tuple[QScrollArea, QVBoxLayout]:
        """A scrolling column of stones that sit 4 px apart on the page ground."""
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # no unnamed tab stop before the buttons
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)  # setWidget turns it on; the page ground shows through
        scroll.viewport().setAutoFillBackground(False)
        return scroll, lay

    def _build_header(self) -> None:
        self.plate = NamePlate()
        self.name, self.sub, self.stage = self.plate.name, self.plate.sub, self.plate.stage
        self._left.addWidget(self.plate)
        self.mismatch = MismatchLine()
        self.mismatch_box = QWidget()  # goes in the doll's toolbar: no number moves for it
        mb = QVBoxLayout(self.mismatch_box)
        mb.setContentsMargins(0, 0, 0, 0)
        mb.addWidget(self.mismatch)
        self.remade = RemadeLine()  # same place: only one of the two is ever shown
        mb.addWidget(self.remade)
        self.mismatch_box.hide()

    def _fit_columns(self) -> None:
        self.left_scroll.setFixedWidth(left_width(self.window().width()))

    def _build_body(self) -> None:
        self.toolbar = QWidget()
        self.toolbar.setFixedHeight(44)
        bar = QHBoxLayout(self.toolbar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        seg_box = QWidget()
        seg_box.setAccessibleName("Weapon set")  # the word is for screen readers, not the eye
        seg = QHBoxLayout(seg_box)
        seg.setContentsMargins(0, 0, 0, 0)
        seg.setSpacing(0)
        self.set_buttons: dict[int, QToolButton] = {}
        # Its own group: each group is one tab stop (Tab enters on the checked button, arrows move).
        self._set_group = QButtonGroup(self)
        for n in (1, 2, 3):
            b = QToolButton()
            b.setText(f"Set {n}")
            b.setCheckable(True)
            b.setProperty("seg", True)
            b.setFixedHeight(28)
            b.setChecked(n == 1)
            b.setVisible(n != 3)
            b.clicked.connect(lambda _=False, n=n: self._pick_set(n))
            self.set_buttons[n] = b
            self._set_group.addButton(b)
            seg.addWidget(b)
        self.tally = _label("", Role.STATUS, "text2")
        self.copy_gear = QPushButton("Copy your gear")
        self.guide_button = QPushButton()  # setup only: the guide in use, to change it
        self.paste_code = QPushButton("Paste a PoB code")  # setup only
        self.paste_code.setToolTip("Copy the code first. It has your gear, gems and passives.")
        self.finish_button = QPushButton("Finish setup")  # something is still open
        self.gems_button = QPushButton("Gems")  # after setup: change them
        ours = (self.guide_button, self.paste_code, self.finish_button, self.gems_button)
        for b in (*ours, self.copy_gear):
            set_props(b, compact=True)
            b.setFixedHeight(28)
        for b in ours:
            b.hide()
        bar.addWidget(seg_box)
        bar.addWidget(self.mismatch_box, 100)  # takes the spare width while it shows
        bar.addStretch(1)
        bar.addWidget(self.tally)
        for b in (*ours, self.copy_gear):
            bar.addWidget(b)
        self.no_gear = QFrame()
        ng = QVBoxLayout(self.no_gear)
        ng.setContentsMargins(0, 0, 0, 0)
        self.no_gear_title = make_label(NO_GEAR[0], "lg")
        self.no_gear_body = make_label(NO_GEAR[1], "secondary", wrap=True)
        ng.addWidget(self.no_gear_title)
        ng.addWidget(self.no_gear_body)
        nb = QHBoxLayout()
        self.open_build_button = QPushButton("Open Pairs")
        self.paste_button = QPushButton("Paste a PoB code")
        self.copy_gear_empty = QPushButton("Copy your gear")
        for b in (self.open_build_button, self.paste_button, self.copy_gear_empty):
            nb.addWidget(b)
        nb.addStretch(1)
        ng.addLayout(nb)
        self.doll = PaperDoll()
        self.tip = ItemTip(self.doll, self._tip_context)
        self.stats = StatsPanel()
        self._left.addWidget(self.stats)
        self.gems = GemsPanel(self._services.gems_to_add)
        self.gems.hide()
        self._left.addWidget(self.gems)
        self._left.addStretch(1)
        self._right.addWidget(self.toolbar)
        self._right.addWidget(self.no_gear)
        self._right.addWidget(self.doll, 1)  # the tray takes whatever height the column has
        self.announce = make_label("", "secondary")
        self.announce.setAccessibleName("Status")
        self.announce.hide()  # no empty line between the tray and the rail
        self.rail = NextRail()
        self._right.addWidget(self.announce)
        self._right.addWidget(self.rail)
        # urgent, and about the plate's character: the keyboard reaches it right after the plate
        chain = (self.plate, *self.mismatch.buttons, *self.remade.buttons, self.stats.hero.line)
        for first, then in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(first, then)

    def _wire(self) -> None:
        self.stats.open_engine_settings.connect(self.open_engine_settings)
        self.engine_button = self.stats.engine_button
        self.stats.try_again.connect(lambda: self.recompute(force=True))
        self.stats.compare.connect(self.open_calibration)
        self.stats.hero.line.clicked.connect(self.open_skills)
        for b in (self.open_build_button, self.paste_button):
            b.clicked.connect(lambda: self.open_pairs.emit(self._pair_id()))
        self.stats.fix_button.clicked.connect(lambda: self.open_pairs.emit(self._pair_id()))
        self.stats.foot_sync.clicked.connect(self._sync)
        self.plate.clicked.connect(self._on_plate)
        self.mismatch.button.clicked.connect(self._confirm_playing)
        self.mismatch.change_button.clicked.connect(self._on_plate)
        self.remade.clear_button.clicked.connect(lambda: self._answer_remade(True))
        self.remade.keep_button.clicked.connect(lambda: self._answer_remade(False))
        for b in (self.copy_gear, self.copy_gear_empty):
            b.clicked.connect(lambda: self.start_capture())
        self.doll.weapon_set_changed.connect(self._pick_set)
        self.tip.copy_requested.connect(self.start_capture)
        self.tip.clear_requested.connect(self._clear)
        self.tip.best_requested.connect(self._show_best_stats)
        self.banner.skip_requested.connect(self._skip)
        self.banner.empty_requested.connect(self._nothing_there)
        self.banner.done_requested.connect(self.end_capture)
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(self._escape)
        self.rail.go.connect(self._go)
        self.ask.answered.connect(self._answered)
        self.guide_button.clicked.connect(self.choose_guide)
        self.paste_code.clicked.connect(self._paste)
        self.gems_button.clicked.connect(self._open_gems)
        self.finish_button.clicked.connect(self.finish_setup)

    # -- state in ---------------------------------------------------------------------------

    def update_state(self, live: Any, log_found: bool = True) -> None:
        """Re-render from a LiveState. Never touches focus."""
        self._live = live
        self.stats.foot.setToolTip(describe_build(getattr(live, "gear", None)))
        gen = self._pair_gen()  # before the read: a switch in between refuses the answer
        state = self._services.pair_state()
        self._remade_gen = gen
        if self._pair_state is None or state != self._pair_state:
            self._pair_state = state
            self._picked = None  # it was the other pair's
            if self._cap is not None:
                if self._cap["who"] != self._who(state):
                    self.end_capture()  # the walk belongs to the pair it started on
                else:  # its build or guide changed: the gear is the character's, walk on
                    self._cap["gen"] = self._pair_gen()
            self.stats.set_sync_note("")
            self.reload_pairs()
        paired = self._render_pair(state)
        self._sync_setup()
        if not paired and log_found:  # a missing log is still said
            return
        if not log_found:
            self._empty(*NO_LOG)
            return
        if live is None or not live.character:
            self._empty(*WAITING)
            return
        self.stack.setCurrentIndex(0)
        if state.status not in ("ok", "other_character"):
            return
        self._render_plate()
        gear = live.gear
        behind = (live.level - gear.level_at) if gear and gear.level_at and live.level else 0
        self.stats.set_behind(behind)
        self.reload()

    def _render_plate(self) -> None:
        live, pair = self._live, getattr(self._pair_state, "pair", None)
        if live is None or not live.character or pair is None:
            return
        who = live.ascendancy or live.class_
        base = live.class_ if live.ascendancy and live.class_ != live.ascendancy else None
        sub = (
            " · ".join(
                s for s in (who, f"Level {live.level}" if live.level is not None else None) if s
            )
            or NOT_SEEN
        )
        stage = stage_sign(live.stage_label, self._services.page_data().panel)
        build = ""
        if sum(p.character == pair.character for p in self._pair_list) > 1:
            build = pair.build.label if pair.build else NO_POB
        where = " · ".join(s for s in (stage, live.zone) if s)
        self.plate.set_character(live.character, sub, where, base or "", build)

    # -- the chosen pair ---------------------------------------------------------------------

    def _pair_id(self) -> int | None:
        pair = getattr(self._pair_state, "pair", None)
        return pair.id if pair else None

    def _pair_gen(self) -> int | None:
        return getattr(self._services, "pair_gen", None)

    @staticmethod
    def _who(state: Any) -> Any:
        pair = getattr(state, "pair", None)
        return (pair.id, pair.character) if pair else None

    @property
    def _blocked(self) -> bool:
        """Nothing from the game may be recorded: no pair, or another character is playing."""
        return getattr(self._pair_state, "status", "ok") != "ok"

    def _render_pair(self, state: Any) -> bool:
        """Plate prompt, mismatch line and foot line. False when no pair is chosen."""
        chosen = state.status in ("ok", "other_character")
        self.doll.setEnabled(chosen)
        for b in self.set_buttons.values():
            b.setEnabled(chosen)
        for b in (self.copy_gear, self.copy_gear_empty):
            b.setEnabled(not self._blocked)
            b.setToolTip(GEAR_BLOCKED if self._blocked else "")
        other = state.status == "other_character"
        if other:
            self.mismatch.set_names(state.playing, state.pair.character)
        elif state.status == "ok" and state.remade:
            self.remade.set_name(state.pair.character)
        self._show_warning()
        pair = state.pair
        if chosen:
            self.stats.set_build_state(pair.build.state if pair.build else "ok")
            self._pick_error = ""
            self._show_steps()
            self._fit_ledger()
            return True
        if self._cap is not None:
            self.end_capture()
        self.stack.setCurrentIndex(0)
        self._blank()
        if state.status == "none_saved":
            self.plate.set_prompt("No character yet", "Choose one below")
        else:
            self._prompt_choice()
        return False

    def _blank(self) -> None:
        """No pair: dashes and empty wells, never another pair's numbers."""
        self._key = self._sig = None
        self._views, self._guide = {}, None
        self._picked = self.stats.working = None
        self.stats.blank()
        self.no_gear.hide()
        self.tally.hide()
        self.doll.unpin()
        self.doll.set_gear({}, self._set, {})
        for cell in self.doll.cells.values():
            cell.setAccessibleName(f"{cell.position}: not known")
        self.tip.refresh()
        self._show_steps()
        self._fit_ledger()

    # -- the Next rail ------------------------------------------------------------------------

    def refresh(self) -> None:
        """The window calls this when the page data changed; reads the cached value only."""
        self._show_steps()
        self._sync_setup()
        if self._live is not None and self._views and self._no_stage() != self._said_no_stage:
            self.render_doll()
        if self._live is not None and self._services.page_data().main_skill != self._shown_skill:
            self.render_stats()
        self.tip.values_landed()

    # -- the main skill -----------------------------------------------------------------------

    def open_skills(self) -> None:
        """The list to pick the main skill from, under its line."""
        data = self._services.page_data()
        skill = data.main_skill
        if skill is None or skill.state == "none" or self._picked is not None:
            return
        hero = self.stats.hero
        menu = self.skill_menu = SkillMenu(hero.line, skill, self.plate.width())
        picks: list[tuple] = []
        menu.picked.connect(picks.append)
        # Written once, when the list closes: a write per tick would reload the build each time
        # and be refused while PoB works. Queued, as Qt hides a menu before it triggers the row.
        menu.aboutToHide.connect(
            partial(self._write_skill, skill, data.pair_gen, picks),
            Qt.ConnectionType.QueuedConnection,
        )
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(hero.mapToGlobal(QPoint(0, int(hero.line.area.bottom()) + 4)))

    def _write_skill(self, skill: MainSkill, gen: int, picks: list[tuple]) -> None:
        """`skill` and `gen` are the ones the list was opened with: services refuses an old
        `gen`, so a pick never reaches another pair."""
        if not picks:
            return
        chosen = picks[-1]
        picks.clear()
        have = (skill.main, *skill.extras) if skill.state == "chosen" else ()
        if chosen == tuple((s.group, s.index) for s in have):
            return
        # services takes listed skills only: an extra PoB has no number for can't be kept
        listed = {(s.group, s.index) for s in skill.options}
        if chosen and chosen[0] not in listed:
            text = f"PoB has no number for {skill.main.name or skill.main.id}"
            self.stats.set_sync_note(f"✕ {text}")
            self._announce(text)
            return
        chosen = tuple(p for p in chosen if p in listed)
        if gen == self._pair_gen():  # the old number goes at once
            known = (*skill.options, *(s for s in (skill.main,) if s))
            main = next((s for s in known if chosen and (s.group, s.index) == chosen[0]), None)
            self._picked = (self._services.page_data().main_skill, main)
            self._writing = True
            self.render_stats()
        self._write_pair(lambda: self._services.set_main_skill(chosen, pair_gen=gen), "main_skill")

    def _no_stage(self) -> bool:
        """A guide is chosen but none of its stages fits the character."""
        return self._guide is None and self._services.page_data().no_stage

    def _show_steps(self) -> None:
        state = self._pair_state
        chosen = state is None or state.status in ("ok", "other_character")
        steps = self._services.page_data().next_steps if chosen else ()
        if getattr(self._live, "gear", None) is not None:
            # a slot the loaded build has no item for is known empty, as on the doll
            steps = tuple(s for s in steps if s.kind != "unread")
        self.rail.set_steps(() if self._setup_on else steps)

    def _go(self, target: str) -> None:
        kind, _, key = target.partition(":")
        if kind == "stat":
            ledger = self.stats.ledger
            if not ledger.nums.isHidden():
                _ = ledger.attrs.focus_stat(key) or ledger.table.focus_stat(key)
        elif kind == "slot":
            if key in WEAPON_SETS[1] and self._set != 1:
                self._pick_set(1)
            cell = next((c for c in self.doll.cells.values() if c.slot == key), None)
            if cell is not None and cell.isEnabled():
                if not cell.isChecked():
                    cell.click()
                cell.setFocus(Qt.FocusReason.ShortcutFocusReason)
        elif kind == "tab":
            tabs = self.parentWidget()
            while tabs is not None and not isinstance(tabs, QTabWidget):
                tabs = tabs.parentWidget()
            for i in range(tabs.count() if tabs else 0):
                if tabs.tabText(i).lower() == key:
                    tabs.setCurrentIndex(i)

    def _prompt_choice(self) -> None:
        saved = f"{len(self._pair_list)} saved" if self._pair_list else ""
        # a failed pick is said here: the stones that carry messages are hidden
        self.plate.set_prompt("Choose a pair", self._pick_error or saved)

    def reload_pairs(self) -> None:
        """The picker's rows, read off the UI thread (listing stats the save files)."""
        QThreadPool.globalInstance().start(Job("pairs", self._services.list_pairs, self._signals))

    def _on_plate(self) -> None:
        state = self._pair_state
        if state is None:
            return
        if state.status == "none_saved":
            self.ask.name.setFocus()
            return
        menu = self.pair_menu = PairMenu(self, self.plate.width())
        characters = [p.character for p in self._pair_list]
        for pair in self._pair_list:
            level = "" if pair.level is None else str(pair.level)
            note = " ".join(t for t in (pair.class_, level) if t)
            build = ""
            if characters.count(pair.character) > 1:  # class and level are the same for both
                note, build = "", pair.build.label if pair.build else NO_POB
            if pair.build is not None and pair.build.state == "missing":
                note = SAVE_GONE
            elif state.status != "ok" and pair.id in state.playing_pair_ids:
                note = IN_GAME
            menu.add_row(pair.name, note, pair.id, pair.active, build)
        menu.addSeparator()
        if state.playing and not state.playing_pair_ids:
            menu.add_row(ADD.format(name=state.playing), "", state.playing)
        menu.add_row(EDIT_PAIRS, "", None)
        menu.triggered.connect(self._on_menu)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.plate.mapToGlobal(QPoint(0, self.plate.height() + 2)))
        current = next((a for a in menu.actions() if a.property("active")), menu.actions()[0])
        menu.setActiveAction(current)

    def _on_menu(self, action: Any) -> None:
        data = action.data()
        if isinstance(data, int):
            if data != self._pair_id() or self._pair_state.status == "none_active":
                self._write_pair(lambda: self._services.activate_pair(data))
            return
        self.open_pairs.emit(data)

    def _confirm_playing(self) -> None:
        self.mismatch.button.setEnabled(False)
        self._write_pair(self._services.confirm_playing)

    def _answer_remade(self, clear: bool) -> None:
        if self._answering is not None:  # a second press while the first is still being written
            return
        self._answering = clear  # not disabled: that would move focus onto the other answer
        self._clear_not_saved()
        gen = self._remade_gen
        self._write_pair(lambda: self._services.answer_remade(clear, pair_gen=gen), "remade")

    def _show_warning(self) -> None:
        """The one warning line. Another character playing comes first; the remade question
        waits for it, and both step aside for a capture walk."""
        state = self._pair_state
        status = getattr(state, "status", "")
        other = status == "other_character"
        remade = status == "ok" and state.remade
        self.mismatch.setVisible(other)
        self.remade.setVisible(remade)
        self.mismatch_box.setVisible((other or remade) and self._cap is None)
        self._fit_toolbar()

    def _fit_toolbar(self) -> None:
        """A warning needs the row: the slot count waits (unknown slots still show on the doll),
        and so does the copy button while it is blocked anyway, or in a narrow window."""
        warned, asks = not self.mismatch_box.isHidden(), self._asks
        self.tally.setVisible(not (warned or self._setup_on) and self.no_gear.isHidden())
        self.copy_gear.setVisible(
            not self._setup_on and not (warned and (self._blocked or self._compact))
        )
        paired = asks is not None and asks.step != "who"
        self.guide_button.setVisible(self._setup_on and paired and "guide" != asks.step)
        self.paste_code.setVisible(self._setup_on and paired and not asks.has_build)
        plain = paired and not (self._setup_on or warned)
        # "Compare with game" is on the page anyway
        self.finish_button.setVisible(plain and bool(asks.later - {"check"}))
        if plain and asks.later:
            only = asks.later - {"check"} == {"attributes"}
            self.finish_button.setText("Attributes" if only else "Finish setup")
        # with a PoB build the gems are its own; not confirmed, they are part of the setup
        self.gems_button.setVisible(
            plain and not asks.has_build and not asks.later & {"gear", "gems"}
        )

    def _write_pair(self, fn: Any, tag: str = "pair_write") -> None:
        self._pick_error = ""
        QThreadPool.globalInstance().start(Job(tag, fn, self._signals))

    def _empty(self, title: str, body: str) -> None:
        self.empty_title.setText(title)
        self.empty_body.setText(body)
        self.log_button.setVisible(title == NO_LOG[0])
        self.stack.setCurrentIndex(1)

    def set_engine(self, status: Any) -> None:
        """The engine line comes only from the facade's engine_status, never the live tick."""
        was = (self._engine_ready, self._engine_version)
        moved, self._engine_state = status.state != self._engine_state, status.state
        self._engine_ready = status.state in ("ready", "update_available")
        self._engine_version = status.active_version
        if self._live is not None:
            self.render_stats()
            if self._engine_ready and was != (True, self._engine_version):
                self.recompute()
        if moved and self._pair_state is not None:
            self._sync_setup()

    # -- slots ------------------------------------------------------------------------------

    def _show_best_stats(self, slot: str) -> None:
        popup = BestStats(self._services, slot, self.tip.best_button)
        popup.filled.connect(lambda: self.tip.place_popup(popup, self.tip.best_button))
        self.tip.place_popup(popup, self.tip.best_button)
        popup.show()

    def reload(self, force: bool = False) -> None:
        """Re-read slots and guide; re-render only when something actually changed."""
        s = self._services
        self._gear_gen = self._pair_gen()  # before the read: a switch in between refuses writes
        views = {v.slot: v for v in s.character_slots()}
        guide = s.guide_view()
        live = self._live
        parts = (tuple(views.values()), guide, live.level, live.act, live.gear, live.stage_label)
        key = (self._pair_refs(), *parts)
        if not force and key == self._key:
            return
        self._key = key
        self._views, self._guide = views, guide
        self._sync_setup()
        if any(v.weapon_set == 3 for v in self._views.values()):
            self.set_buttons[3].show()
        else:
            self.set_buttons[3].hide()
            self._set = min(self._set, 2)
        self.render_doll()
        self.render_stats()
        self.recompute()

    def _view_of(self, slot: str) -> SlotView:
        return self._views.get(slot) or SlotView(slot=slot, label=slot)

    def _doll_views(self) -> dict[str, SlotView]:
        """PoB slot -> view. With a build loaded, a slot it has no item for is known to be empty
        ("pob"), not unknown: Belt or Charm 2 must not read as "?"."""
        views = dict(self._views)
        if self._live is None or self._live.gear is None:
            return views
        every = {*PAPERDOLL, *(s for pair in WEAPON_SETS.values() for s in pair)}
        for slot in every:
            have = views.get(slot)
            if have is None or (have.name is None and have.source == "unknown"):
                views[slot] = SlotView(
                    slot=slot,
                    label=have.label if have else slot,
                    weapon_set=have.weapon_set if have else None,
                    source="pob",
                )
        return views

    def render_doll(self) -> None:
        level = self._live.level if self._live else None
        self.no_gear.setVisible(
            all(v.source == "unknown" for v in self._views.values())
            and not (self._cap or self._setup_on)
        )
        views = self._doll_views()
        markers = {}
        self._said_no_stage = self._no_stage()
        for slot, sv in views.items():
            m = marker_for(sv, self._guide, level, self._said_no_stage)
            markers[slot] = (m.tone, m.spoken)
        self.doll.set_gear(views, self._set, markers)
        # no answer rests on a flask or a charm: without a build they are only the guide's business
        quiet = set()
        if getattr(self._live, "gear", None) is None:
            wanted = () if self._setup_on else SMALL_SLOTS
            quiet = set(SMALL_SLOTS) - {s for s in wanted if _target(self._guide, s, level)}
        self.doll.set_quiet(quiet)
        for n, b in self.set_buttons.items():
            b.setChecked(n == self._set)
        cells = [c for c in self.doll.cells.values() if not (c.quiet and c.unknown)]
        known = sum(c.ghost or c.view.source != "unknown" for c in cells)
        self.tally.setText(f"{known}/{len(cells)} known")
        self.tally.setToolTip(f"{known} of {len(cells)} slots known")
        self._fit_toolbar()
        self._paint_capture()
        self.tip.refresh()  # a pinned slot follows the weapon set and the new gear

    def _pick_set(self, n: int) -> None:
        self._set = n
        self.render_doll()

    def _escape(self) -> None:
        """Esc ends a capture walk, else drops the pinned item tip."""
        if self._cap is not None:
            self.end_capture()
        else:
            self.doll.unpin()

    def _tip_context(self, sv: SlotView) -> TipContext:
        """What the tip says about the guide for `sv`: the pips, or the one short marker."""
        level = self._live.level if self._live else None
        no_stage = self._no_stage()
        m = marker_for(sv, self._guide, level, no_stage)
        hits = len(sv.mods_hit)
        total = hits + len(sv.mods_missing)
        target = _target(self._guide, sv.slot, level)
        short = _short_marker(m)
        return TipContext(
            ago=_ago(sv.at) if sv.at else "",
            short=NO_STAGE if no_stage else short,  # said at a glance, once
            sentence=m.text if short else None,
            tone=m.tone,
            hits=hits,
            total=total,
            missing=tuple(map(mod_words, sv.mods_missing)),
            priorities=tuple(map(mod_words, target.priorities[:3])) if target is not None else (),
            pob=self._services.pob_item_values(sv),
            loading=self._computing,
        )

    # -- stats ------------------------------------------------------------------------------

    def _pair_refs(self) -> Any:
        """Which pair, build and guide the numbers on screen belong to."""
        pair = getattr(self._pair_state, "pair", None)
        return (pair.id, pair.build, pair.guide) if pair else None

    def _signature(self) -> Any:
        live = self._live
        gear = tuple((v.slot, v.name, v.source, v.at) for v in self._views.values())
        engine = (self._engine_ready, self._engine_version)
        return (self._pair_refs(), live.level, live.act, live.gear, gear, engine)

    def render_stats(self) -> None:
        if getattr(self._pair_state, "status", "ok") not in ("ok", "other_character"):
            return  # the blank page stands
        if not self._engine_ready:
            self._picked = self.stats.working = None
            self.stats.show_message(ENGINE_OFF, "", engine=True)
            return
        stats = self._services.build_stats()
        skill = self._shown_skill = self._services.page_data().main_skill
        if self._picked is not None and not self._writing:
            # done when the page has the new choice, or PoB stopped without any numbers
            arrived = stats is not None and skill is not None and skill != self._picked[0]
            if arrived or (stats is None and not self._computing):
                self._picked = None
        self.stats.working = None if self._picked is None else (self._picked[1],)
        if stats is not None:
            self.stats.show_numbers(stats, self._computing, self._live.act, skill)
            self._offer_calibration()
        elif self._computing:
            self.stats.show_checking()
        elif err := self._services.build_stats_error():
            self.stats.show_message("Couldn't check your build", err, error=True, retry=True)
        elif self._has_gear():
            self.stats.show_message(NO_POB_NUMBERS, "", retry=True)
        else:
            self.stats.show_message(*NO_NUMBERS)

    def _has_gear(self) -> bool:
        return self._live.gear is not None or any(
            v.source != "unknown" for v in self._views.values()
        )

    def recompute(self, force: bool = False) -> None:
        """Ask the engine for fresh numbers, off the UI thread. Only when something changed."""
        if self._live is None or not self._engine_ready:
            return
        if self._setup_on and self._asks is not None and self._asks.step in ("guide", "gear"):
            return  # half a character: its numbers would be nobody's
        sig = self._signature()
        if self._computing:
            self._dirty = self._dirty or force or sig != self._sig
            return
        if not force and sig == self._sig:
            return
        if not self._has_gear():
            self._sig = sig  # nothing to compute from
            return
        self._sig, self._computing = sig, True
        self.render_stats()
        self.tip.values_landed()  # an open tip now waits for this load
        QThreadPool.globalInstance().start(
            Job("stats", self._services.refresh_build_stats, self._signals)
        )

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        if tag == "pairs":
            if error is None:
                self._pair_list = result
                self._render_plate()
                if getattr(self._pair_state, "status", "") == "none_active":
                    self._prompt_choice()
            return
        if tag == "main_skill":
            self._writing = False
            if error is None:
                self.recompute(force=True)
                self.render_stats()
                self.data_stale.emit()
                return
            self._picked = None
            self.render_stats()
        self._answers.discard({"pair_write": "who"}.get(tag, tag))
        if tag in ("pair_write", "remade", "main_skill"):
            if tag == "remade":
                cleared, self._answering = self._answering, None
                # the line is about to go: hand its focus to the plate, one Tab before it
                if error is None and self.window().focusWidget() in self.remade.buttons:
                    self.plate.setFocus(Qt.FocusReason.OtherFocusReason)
                if error is None and cleared:
                    self.old_gear_cleared.emit()
            else:
                self.mismatch.button.setEnabled(True)
            if error is not None:
                text = str(error) if isinstance(error, ValueError) else "Something went wrong."
                if isinstance(error, sqlite3.OperationalError):
                    text = NOT_SAVED
                self.stats.set_sync_note(f"✕ {text}")
                self._announce(text, error=True)
                if getattr(self._pair_state, "status", "") == "none_active":
                    self._pick_error = f"✕ {text}"
                    self._prompt_choice()
            self.reload_pairs()
            self.pairs_changed_here.emit()
            return
        if tag == "sync":
            self.stats.foot_sync.setEnabled(True)
            self.stats.set_sync_note(
                "✕ Something went wrong. See the log." if error else SYNC_MESSAGES.get(result, "")
            )
            self.reload(force=True)
            self.pairs_changed_here.emit()
            return
        if tag == "attributes":
            self._attributes_done(result, error)
            return
        self._computing = False
        if self._dirty:
            self._dirty = False
            self._sig = None
            self.recompute()
        self.render_stats()
        self._sync_setup()
        self.tip.values_landed()
        if self._picked is not None:
            self.data_stale.emit()  # the page still names the old skill

    def _sync(self) -> None:
        self.stats.foot_sync.setEnabled(False)
        self.stats.set_sync_note("Working…")
        QThreadPool.globalInstance().start(Job("sync", self._services.sync_my_build, self._signals))

    # -- calibration and quests -------------------------------------------------------------

    def open_calibration(self) -> None:
        if self._calibrate is None:
            self._calibrate = CalibrateDialog(self._services, self, self._can_act)
            self._calibrate.action.connect(self._cause_action)
            self._calibrate.compared.connect(self._sync_setup)
        if not self._calibrate.isVisible():  # open, it has what the player typed
            self._calibrate.fill()
        self._calibrate.show()
        self._calibrate.raise_()
        self._calibrate.edits[next(iter(self._calibrate.edits))].setFocus()

    def _can_act(self, action: str) -> bool:
        """A cause is only given a button when something will answer it."""
        return action != "open_tree" or self.isSignalConnected(
            QMetaMethod.fromSignal(self.open_tree)
        )

    def open_quests(self) -> None:
        if self._quests is not None and isValid(self._quests):
            self._quests.close()
        self._quests = QuestsDialog(self._services, self)  # rebuilt: the log may have moved the act
        self._quests.changed.connect(lambda: self.recompute(force=True))
        self._quests.changed.connect(self.data_stale)
        self._quests.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._quests.show()
        self._quests.raise_()

    def _cause_action(self, action: str) -> None:
        if action == "open_quests":
            self.open_quests()
        elif action == "open_tree":
            self.open_tree.emit()
        elif action.startswith("capture:"):
            self.start_capture(action.partition(":")[2])

    def _offer_calibration(self) -> None:
        """Offer once per session (and only when due), and only once it is actually on screen."""
        if not self._nudged and self.isVisible() and self._services.calibration_due():
            self.stats.offer(True)
            if self.stats.cue.isVisible():  # not on another tab or an empty state
                self._services.mark_calibration_nudged()
                self._nudged = True

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._live is not None and self._engine_ready:
            self.render_stats()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_columns()
        self._fit_ledger()

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        self.stats.set_compact(compact)
        self.rail.set_compact(compact)
        self._fit_toolbar()
        self._fit_ledger()

    def _fit_ledger(self) -> None:
        capturing = self._cap is not None
        others = 84 + 4 + (117 if self._compact else 145) + 4 + 4 + self.stats.foot.height()
        if capturing:
            others += self.banner.sizeHint().height() + 4
        self.stats.ledger.fit(self._compact, False, capturing, self.height() - 16 - others)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PIT))
        brush = art.grain_brush() if _dark() else None
        if brush is not None:
            p.fillRect(self.rect(), brush)

    def _set_capturing_view(self, capturing: bool) -> None:
        """The banner sits under the plate and the warning line steps aside."""
        self._show_warning()
        self._fit_ledger()
        self.capture_changed.emit(capturing)

    # -- capture mode -----------------------------------------------------------------------

    @property
    def capturing(self) -> bool:
        return self._cap is not None

    def start_capture(self, slot: str | None = None) -> None:
        """Walk the ten main slots in order, or capture just `slot`. Gems are never captured."""
        if self._blocked:
            self._announce(GEAR_BLOCKED)
            return
        self._clear_not_saved()
        try:
            self._services.capture_begin()
        except sqlite3.OperationalError:  # another process holds the database
            self._say_not_saved()
            return
        order = [slot] if slot else list(MAIN_SLOTS)
        who, gen = self._who(self._pair_state), self._pair_gen()
        self._cap = {"order": order, "i": 0, "got": 0, "who": who, "gen": gen}
        self.no_gear.hide()
        self._set_capturing_view(True)
        self._show_capture_slot()

    def _current(self) -> str:
        assert self._cap is not None
        return self._cap["order"][self._cap["i"]]

    def _show_capture_slot(self) -> None:
        assert self._cap is not None
        slot, order = self._current(), self._cap["order"]
        if slot in sum(WEAPON_SETS.values(), ()):
            self._set = next(n for n, pair in WEAPON_SETS.items() if slot in pair)
            self.render_doll()
        many = len(order) > 1
        self.banner.show_slot(
            self._view_of(slot).label,
            self._cap["i"] + 1 if many else None,
            len(order) if many else None,
        )
        self.banner.set_note("")
        pair = getattr(self._services.pair_state(), "pair", None)
        no_pob = pair is not None and (pair.build is None or pair.build.kind == "planner")
        self.banner.empty.setVisible(no_pob)
        self.banner.show()
        self._fit_ledger()  # the banner's height follows its text
        self.banner.setFocus()
        self._paint_capture()

    def _paint_capture(self) -> None:
        """The cell the walk is waiting on shows a dashed ember frame and "Copy now"."""
        asks, slot = self._asks, None
        if self._cap is not None:
            slot = self._current()
        elif self._setup_on and asks is not None and asks.step == "gear" and asks.next:
            slot = asks.next.slot
        self.doll.set_awaiting([slot] if slot else [])

    def on_clipboard_text(self, text: str) -> bool:
        """Capture mode owns the clipboard: returns True when the text was handled here."""
        if self._cap is None:
            return self._setup_copy(text)
        if not self.isVisible():  # a hidden window must not eat copies
            return False
        if not text.strip():
            return True
        slot = self._current()
        try:
            who = self._cap["who"]
            result = self._services.capture_item(
                text, slot=slot, pair_id=who[0] if who else None, pair_gen=self._cap["gen"]
            )
        except PairError as e:  # changed before the tick said so: nothing was written
            if e.code == "stale_card" and self._who(self._services.pair_state()) == who:
                # same pair, new build or guide: keep the walk on this slot and ask again
                self._cap["gen"] = self._pair_gen()
                self.banner.set_note("Build changed, nothing saved. Copy it again.", error=True)
                return True
            self.end_capture()
            self.stats.set_sync_note(f"✕ {e}")
            self._announce(str(e))
            return True
        except sqlite3.OperationalError:  # nothing written: the walk waits on this slot
            self.banner.set_note(NOT_SAVED, error=True)
            return True
        if not result.ok:
            self.banner.set_note(result.message, error=True)
            return True
        if result.slot is None or result.slot.startswith("Jewel:"):
            self.banner.set_note(result.message)  # a gem or jewel is kept; the walk stays here
            return True
        self._views = {v.slot: v for v in self._services.character_slots()}
        sv = self._view_of(slot)
        note = f"{sv.label} captured: {sv.name or 'item'}"
        self._cap["got"] += 1
        self._announce(note)
        self._advance()
        self.banner.set_note(note)
        return True

    def _advance(self) -> None:
        assert self._cap is not None
        self._cap["i"] += 1
        if self._cap["i"] >= len(self._cap["order"]):
            self.end_capture()
        else:
            self._show_capture_slot()

    def _nothing_there(self) -> None:
        if self._cap is None:
            return
        try:
            self._services.nothing_worn(self._current(), pair_gen=self._cap["gen"])
        except PairError as e:
            self.banner.set_note(str(e), error=True)
        except sqlite3.OperationalError:
            self.banner.set_note(NOT_SAVED, error=True)
        else:
            self._cap["got"] += 1
            self._advance()

    def _skip(self) -> None:
        if self._cap is not None:
            self._services.capture_skip(self._current())
            self._advance()

    def end_capture(self) -> None:
        cap, self._cap = self._cap, None
        try:
            self._services.capture_end()
        except sqlite3.OperationalError:
            pass  # only the capture flag, reset at the next start; the page must still reset
        self._set_capturing_view(False)
        self.banner.hide()
        if cap is not None and len(cap["order"]) > 1:
            self._announce(f"{cap['got']} of {len(cap['order'])} slots captured. Numbers updated.")
        self.copy_gear.setFocus()
        self.reload(force=True)  # also clears the capture highlight
        if cap is not None and cap["got"]:
            self.data_stale.emit()

    def _say_not_saved(self) -> None:
        self.stats.set_sync_note(f"✕ {NOT_SAVED}")
        self._announce(NOT_SAVED)

    def _clear_not_saved(self) -> None:
        """A retry takes the last failure's message away."""
        if self.announce.text() == NOT_SAVED:
            self.stats.set_sync_note("")
            self._announce("")

    def _clear(self, slot: str) -> None:
        self._clear_not_saved()
        try:
            self._services.clear_captured(slot, pair_gen=self._gear_gen)
        except PairError as e:  # the gear on screen is another pair's: nothing deleted
            self.stats.set_sync_note(f"✕ {e}")
            self._announce(str(e))
            self.reload_pairs()
            self.pairs_changed_here.emit()
        except sqlite3.OperationalError:  # nothing deleted
            self._say_not_saved()
            return
        self.data_stale.emit()
        self.reload(force=True)

    def _announce(self, text: str, error: bool = False) -> None:
        if self._setup_on and text:
            self.ask.say(text, error)
            return
        self.announce.setText(text)
        self.announce.setVisible(bool(text))

    # -- setup (docs/design/easier-plan.md, S4) -----------------------------------------------

    def _sync_setup(self) -> None:
        """What the page asks for now. Called whenever something it depends on may have changed;
        with nothing left to ask, the page is the plain Character page."""
        if self.closing:
            return
        state = self._pair_state
        status = getattr(state, "status", "")
        asks = None
        if status == "none_saved" or (status == "ok" and not state.remade):
            asks = self._services.setup_state()
        before, self._asks = self._asks, asks
        # made again, it is another character too
        who = asks.who if asks is not None else "" if status == "ok" else self._asks_who
        if who != self._asks_who:
            self._asks_who, self._twin, self._editing = who, "", False
            self.ask.reset()
            self.gems.load(None, False)
            if self._walk is not None:
                self._walk = replace(self._walk, note="", error=False)
        self._editing = self._editing and asks is not None and not asks.has_build
        open_ = asks is not None and asks.step != "ready"
        # a PoB build has nearly all of it: then only a setup that has begun goes on
        started = self._setup_on or self._resume
        on = self._editing or (open_ and (started or not asks.has_build))
        self._resume = False
        if asks is None or open_:
            self._ready = False
        elif self._setup_on and not on and before is not None and before.step != "ready":
            self._ready = True
        if asks is not None and not (open_ or asks.done or asks.has_build):
            try:
                self._services.setup_done()
            except (PairError, sqlite3.OperationalError):
                pass  # it is asked once more than needed
        if on != self._setup_on:
            self._setup_on = on
            self.stats.setVisible(not on)
            self.gems.setVisible(on)
            self.announce.hide()
            self._show_steps()
            if self._views:
                self.render_doll()
        self._fit_toolbar()
        self._paint_capture()
        if on:
            self._show_question(asks)
        elif self._ready:
            self.ask.ask("ready", asks)
        elif asks is not None and self._cap is None and (q := self._question()) is not None:
            self.ask.put(q)
        else:
            self.ask.hide()
        self._show_walk(before)
        if before is not None and asks is not None and before.step != asks.step:
            self.recompute()  # it waited for the gear

    def _question(self) -> Any:
        """The short question for a town, once setup has nothing more to ask."""
        return self._services.page_data().panel.ask

    def _show_question(self, asks: Setup) -> None:
        step = "gems" if self._editing else asks.step
        paired = asks.step != "who"
        self.gems.load(self._services.own_gems() if paired else None, paired, asks.who)
        busy, failed, numbers = step == "engine" and self._downloading, "", {}
        if step in ("attributes", "check"):
            busy = self._computing or self._services.build_stats() is None
            busy = busy or "attributes" in self._answers
            failed = "" if self._computing else self._services.build_stats_error() or ""
            numbers = self._services.panel_numbers()
        moved = step != self.ask.step or self.ask.isHidden()
        paused = self._walk_paused if step == "gear" else ""
        self.ask.ask(
            step,
            asks,
            editing=self._editing,
            busy=busy,
            paused=paused,
            failed=failed,
            numbers=numbers,
        )
        self.ask.setVisible(self._cap is None)
        panel = self._services.page_data().panel
        if moved:  # the file is read once a question, not every second
            self._exclusive = self._services.game_display_mode() == "fullscreen"
        level = getattr(self._live, "level", None)
        self.ask.set_warning(
            FULLSCREEN if self._exclusive else NO_LEVEL if paired and level is None else ""
        )
        self.ask.set_next(self._next_in_guide(panel) if paired else "")
        self.guide_button.setText(
            self.guide_button.fontMetrics().elidedText(
                asks.guide or "Choose a guide", Qt.TextElideMode.ElideRight, 200
            )
        )
        self.guide_button.setToolTip(f"Guide: {asks.guide}" if asks.guide else "")

    @staticmethod
    def _next_in_guide(panel: Any) -> str:
        from poecoach.ui.overlay import step_words  # it is built from this module

        return step_words(panel)

    def _show_walk(self, before: Setup | None) -> None:
        """Tell the overlay which slot to copy, and once that all are."""
        asks, walk = self._asks, None
        step = asks.step if asks is not None and self._setup_on and not self._editing else ""
        if step == "gear" or (self._walk is not None and step == "gems"):
            slots = tuple((s.slot, s.state != "needed") for s in asks.slots)
            slot = asks.next if step == "gear" else None
            said = self._walk
            note, error = (said.note, said.error) if said is not None else ("", False)
            words = slot_words(slot) if slot else ""
            key = f"{asks.who} {self._walks}"
            walk = Walk(key, slots, slot and slot.slot, words, note, error)
        if walk != self._walk:
            self._walk = walk
            self.walk_changed.emit(walk)

    def _answered(self, step: str, answer: Any) -> None:
        """The player pressed something on the bar."""
        if step == "town":
            self.answered.emit(*answer)
            return
        if step != "engine":
            self._fetch_engine(step != "later")
        if step == "who":
            self._follow(answer)
        elif step == "guide":
            self.choose_guide.emit()
        elif step == "engine":
            self.engine_wanted.emit()
        elif step == "ready":
            self._ready = False
            self._sync_setup()
        elif step == "again":
            self.recompute(force=True)
            self._sync_setup()
        elif step == "check" and answer is None:
            self.open_calibration()
        elif step == "attributes" and "attributes" not in self._answers:
            self._answers.add("attributes")
            gen = self._asks.gen if self._asks is not None else None
            self._write_pair(
                lambda: self._services.set_attributes(answer, pair_gen=gen), "attributes"
            )
        elif step == "later" and self._editing:
            self._editing = False
            self.gems.forget()
            self._sync_setup()
        else:
            self._write_setup(step, answer)

    def _fetch_engine(self, start: bool) -> None:
        """The calculator's download starts by itself after the first answer, never when the app
        does, and once: a Cancel or a "Later" stands, also after a restart."""
        s = self._services
        if self._engine_state != "not_installed" or s.get_setting("setup.engine_asked"):
            return
        try:
            s.set_setting("setup.engine_asked", True)
        except sqlite3.OperationalError:
            return  # another process holds the database: with the next answer
        if start:
            self.engine_wanted.emit()

    def _follow(self, name: str) -> None:
        """Follow `name`: the pair it has, else a new one. Once, however often it is clicked."""
        if "who" in self._answers:
            return
        self._answers.add("who")
        s = self._services

        def follow() -> None:
            known = next((p for p in s.list_pairs() if p.character == name), None)
            if known is None:
                s.create_pair(name, activate=True)
            elif not known.active:
                s.activate_pair(known.id)

        self._write_pair(follow)

    def _write_setup(self, step: str, answer: Any) -> None:
        """The answers that are one small write."""
        s, asks = self._services, self._asks
        if asks is None:
            return
        gen = asks.gen
        if step == "gear" and answer == "twin":
            if self._twin:
                self._setup_copy(self._twin, twin=True)
            self.data_stale.emit()
            return
        try:
            if step == "later":
                s.setup_later(answer)
            elif step == "check":
                s.numbers_match(answer, pair_gen=gen)
            elif step == "gems":
                s.set_own_gems(self.gems.value(), pair_gen=gen)
                self._editing = False
            elif asks.next is not None:
                s.nothing_worn(asks.next.slot, pair_gen=gen)
        except PairError as e:
            self._announce(str(e), error=True)
            if e.code == "not_ready":  # a passive was taken meanwhile, say
                self.recompute(force=True)
            return
        except sqlite3.OperationalError:
            self._announce(NOT_SAVED, error=True)
            return
        self._sync_setup()
        if step == "gems":
            self.recompute(force=True)
        self.data_stale.emit()

    def _setup_copy(self, text: str, twin: bool = False) -> bool:
        """A copy in the game while setup asks for gear, or for gems: is it one of those?"""
        asks = self._asks
        if not self._setup_on or asks is None or self.stack.currentIndex() != 0:
            return False
        # The overlay says that a copy counts as worn, so this page may be hidden behind the game.
        # Closed there, or not to be seen, it doesn't count.
        gear = asks.step == "gear" and not self._editing and not self._walk_paused
        gems = self.isVisible() and (self._editing or asks.step == "gems")
        if not (gear or twin or (gems and _GEM_TEXT.search(text))):
            return False
        if not text.strip():
            return True
        self._twin = ""
        try:
            result = self._services.capture_worn(text, asks.gen, twin=twin)
        except PairError as e:
            self._say_copy(str(e), error=True)
            return True
        except sqlite3.OperationalError:
            self._say_copy(NOT_SAVED, error=True)
            return True
        if result.reason_code == "duplicate" and result.slot is not None:
            self._twin = text
        self._say_copy(result.message, error=not result.ok)
        if result.ok:
            self.reload(force=True)
            self._sync_setup()
        self.ask.offer_twin(bool(self._twin))
        return True

    def pause_walk(self, how: str) -> None:
        """The player closed the gear list on the overlay; `how` to go on, "" when it is back."""
        self._walk_paused = how
        if self._asks is not None:
            self._sync_setup()

    def _say_copy(self, text: str, error: bool) -> None:
        self.ask.say(text, error)
        if self._walk is not None:
            self._walk = replace(self._walk, note=text, error=error)
            self.walk_changed.emit(self._walk)

    def _attributes_done(self, fits: bool | None, error: Exception | None) -> None:
        if error is not None:
            known = isinstance(error, PairError)
            self.ask.say(str(error) if known else "Something went wrong.", error=True)
            if known and error.code == "not_ready":
                self.recompute(force=True)
        elif not fits:
            self.ask.say(NO_MATCH, error=True)
        else:
            self.recompute(force=True)
            self._sync_setup()
            self.data_stale.emit()

    def _paste(self) -> None:
        """The PoB code on the clipboard: the player pressed the button for it."""
        text = QGuiApplication.clipboard().text()
        self._write_pair(lambda: self._services.paste_pob_code(text))

    def _open_gems(self) -> None:
        self._editing = True
        self._sync_setup()

    def finish_setup(self) -> None:
        """Ask the steps that were put off again."""
        if self._asks is None or not self._asks.later:
            return
        try:
            self._services.setup_again()
        except sqlite3.OperationalError:
            self._say_not_saved()
            return
        self._resume, self._walks = True, self._walks + 1
        self._sync_setup()

    def set_download(self, running: bool, done: int = 0, total: int = 0) -> None:
        """The calculator is on its way, from the window that fetches it."""
        moved, self._downloading = running != self._downloading, running
        self.ask.set_download(running, done, total)
        if moved:
            self._sync_setup()

    def download_failed(self, text: str) -> None:
        if self._setup_on:
            self.ask.say(text, error=True)
