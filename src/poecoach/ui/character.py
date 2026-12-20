"""Character tab (surfaces spec §1.2, independence plan §3): the paper doll, PoB-checked stats,
the selected slot, capture mode and the two dialogs behind `Quests` and `Compare with game`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import (
    QColor,
    QKeySequence,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import SlotView
from poecoach.ui.calibrate import CalibrateDialog
from poecoach.ui.capture import CaptureBanner
from poecoach.ui.my_build import SYNC_MESSAGES, describe_build
from poecoach.ui.ornament import paint_corners
from poecoach.ui.quests import QuestsDialog
from poecoach.ui.theme import CHAOS, COLD, FIRE, LIGHTNING, RULE, SUNK, TEXT2
from poecoach.ui.widgets import Job, JobSignals, make_label, set_props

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
# position (tile key) -> grid cell (row, col, rowspan, colspan), PoE2's reading order
CELLS = {
    "Weapon 1": (0, 0, 2, 1),
    "Helmet": (0, 1, 1, 1),
    "Amulet": (0, 2, 1, 1),
    "Body Armour": (1, 1, 2, 1),
    "Weapon 2": (1, 2, 1, 1),
    "Ring 1": (2, 0, 1, 1),
    "Ring 2": (2, 2, 1, 1),
    "Gloves": (3, 0, 1, 1),
    "Belt": (3, 1, 1, 1),
    "Boots": (3, 2, 1, 1),
}
WEAPON_SETS = {
    1: ("Weapon 1", "Weapon 2"),
    2: ("Weapon 1 Swap", "Weapon 2 Swap"),
    3: ("Weapon 1 Set 3", "Weapon 2 Set 3"),
}
SOURCE_WORDS = {"captured": "Captured", "pob": "From PoB", "unknown": "Unknown"}
ELEMENTS = (("fire", "Fire", FIRE), ("cold", "Cold", COLD), ("lightning", "Lightning", LIGHTNING),
            ("chaos", "Chaos", CHAOS))  # fmt: skip
WIDE_WIDTH = 1180  # below this the slot detail moves under the stats (surfaces §1.1)
NO_LOG = (
    "Can't find the game log",
    "poe-coach looks for Client.txt in your Steam or standalone Path of Exile 2 folder. "
    "Start the game once, then restart poe-coach.",
)
WAITING = (
    "Waiting for Path of Exile 2",
    "Play a character and poe-coach picks it up from the game log. Nothing to set up.",
)
NO_GEAR = (
    "No gear yet",
    "Import your character in Path of Building 2 and save, or paste a PoB code.",
)
NEED_POB = ("Stats need Path of Building", "poe-coach installs its own copy. Nothing else changes.")
NO_NUMBERS = ("No numbers yet", "Add your gear and they appear here.")
NO_GUIDE_DETAIL = (
    "No guide for this character. Load a build in the game's Build Planner, or paste a "
    "guide's PoB code (Settings → My build)."
)
ENGINE_OFF = "◆ Exact numbers are off. Go to Settings → Engine to download."
NUDGE = "Numbers look off? Compare with your character panel (1 min)"
OLD_TREE = "Old 0.5 tree"
CHECKING = "Checking with PoB…"


@dataclass(frozen=True)
class Marker:
    text: str
    tone: str  # good | warn | text2 | muted
    spoken: str


def _target(guide: Any, slot: str, level: int | None) -> Any:
    """The guide's target for `slot` at the character's current stage, or None."""
    if guide is None:
        return None
    stage = next((s for s in guide.stages if s.ordinal == guide.current), None)
    found = [t for t in (stage.targets if stage else ()) if t.slot == slot]
    now = [t for t in found if t.from_level is None or level is None or t.from_level <= level]
    return (now or found or [None])[0]


def marker_for(sv: SlotView, guide: Any, level: int | None) -> Marker:
    """The tile's guide marker: a glyph plus a word, never colour alone (surfaces §1.2)."""
    if guide is None:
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
    return Marker("— Not in your guide", "muted", "not in your guide")


def _ago(iso: str) -> str:
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    secs = max(0, int((datetime.now(UTC) - then).total_seconds()))
    if secs < 90:
        return "just now"
    mins = secs // 60
    if mins < 90:
        return f"{mins} min ago"
    hours = mins // 60
    return f"{hours} h ago" if hours < 48 else f"{hours // 24} days ago"


def _rarity(sv: SlotView) -> str | None:
    return sv.rarity.lower() if sv.rarity else None


class ElidedLabel(QLabel):
    """One line that shortens with '…' to the width it is given; the tile carries the full text."""

    def __init__(self) -> None:
        super().__init__()
        self._full = ""

    def setText(self, text: str) -> None:
        self._full = text
        self._elide()

    def full_text(self) -> str:
        return self._full

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(
            self._full, Qt.TextElideMode.ElideRight, max(self.width(), 1)
        )
        super().setText(shown if self.width() > 1 else self._full)


def _elided(role: str) -> ElidedLabel:
    lab = ElidedLabel()
    lab.setProperty("role", role)
    return lab


class SlotTile(QToolButton):
    """One doll slot: text only (no GGG art). Checkable, exclusive with the others."""

    def __init__(self, position: str) -> None:
        super().__init__()
        self.position = position
        self.slot = position  # the PoB slot it shows now (weapon tiles follow the set)
        self.setObjectName("tile")
        self.setCheckable(True)
        self.setSizePolicy(self.sizePolicy().Policy.Expanding, self.sizePolicy().Policy.Expanding)
        # The minimum size comes from the QSS rule in theme.py (a bare setMinimumSize loses to it).
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(1)
        top = QHBoxLayout()
        self.slot_label = _elided("slot")
        self.source_label = make_label("", "xs")
        top.addWidget(self.slot_label, 1)
        top.addWidget(self.source_label)
        self.name = _elided("tilename")
        self.base = _elided("xs")
        self.marker = _elided("xs")
        self.cue = make_label("", "cue")  # capture mode's "Copy now"
        self.cue.hide()
        lay.addLayout(top)
        for lab in (self.name, self.base, self.marker, self.cue):
            lay.addWidget(lab)
        lay.addStretch(1)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def show_slot(self, sv: SlotView, marker: Marker) -> None:
        self.slot = sv.slot
        known = sv.name is not None
        self.slot_label.setText(sv.label)
        self.source_label.setText(SOURCE_WORDS.get(sv.source, "Unknown"))
        self.name.setText(sv.name or "Not known yet")
        set_props(self.name, rarity=_rarity(sv) if known else "none")
        self.base.setText(
            " · ".join(p for p in (sv.base if sv.base != sv.name else None, sv.rarity) if p)
        )
        self.base.setVisible(bool(self.base.full_text()))  # an empty row would only steal height
        self.marker.setText(marker.text)
        set_props(self.marker, tone=marker.tone)
        set_props(self, empty=not known)
        parts = [sv.label, sv.name or "empty", _rarity(sv), marker.spoken]
        self.setAccessibleName(", ".join(p for p in parts if p))
        full = (sv.label, sv.name, sv.base if sv.base != sv.name else None)
        self.setToolTip("\n".join(p for p in full if p))  # labels are elided; this is the whole


class Doll(QFrame):
    """The doll's frame: gilt corner brackets on a sunk backdrop."""

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        paint_corners(painter, self.rect())


class StatsFrame(QFrame):
    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        paint_corners(painter, self.rect())


class ResistBar(QWidget):
    """Track with a cap tick; the value is always also written as text beside it."""

    def __init__(self, colour: str) -> None:
        super().__init__()
        self._colour = colour
        self._frac = 0.0
        self.setFixedHeight(10)
        self.setSizePolicy(self.sizePolicy().Policy.Expanding, self.sizePolicy().Policy.Fixed)

    def set_values(self, value: float, cap: float) -> None:
        self._frac = min(1.0, max(0.0, value / cap)) if cap > 0 else 0.0
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QColor(RULE))
        p.setBrush(QColor(SUNK))
        p.drawRect(r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._colour))
        p.drawRect(QRectF(r.x(), r.y(), r.width() * self._frac, r.height()))
        p.setPen(QColor(TEXT2))
        p.drawLine(int(r.right()), 0, int(r.right()), self.height())  # the cap tick


class StatsPanel(StatsFrame):
    open_engine_settings = Signal()
    try_again = Signal()
    compare = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(8)
        outer.addWidget(make_label("Stats", "h3"))
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)

        msg = QWidget()
        ml = QVBoxLayout(msg)
        ml.setContentsMargins(0, 0, 0, 0)
        self.msg_title = make_label("", "lg")
        self.msg_body = make_label("", "secondary", wrap=True)
        self.engine_button = QPushButton("Open Engine settings")
        self.retry_button = QPushButton("Try again")
        for w in (self.msg_title, self.msg_body):
            ml.addWidget(w)
        ml.addWidget(self.engine_button, 0, Qt.AlignmentFlag.AlignLeft)
        ml.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignLeft)
        ml.addStretch(1)
        self.engine_button.clicked.connect(self.open_engine_settings)
        self.retry_button.clicked.connect(self.try_again)

        nums = QWidget()
        nl = QVBoxLayout(nums)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(6)
        big = QHBoxLayout()
        self.dps_label = make_label("DPS", "secondary")
        self.dps = make_label("", "bignum")
        self.ehp = make_label("", "bignum")
        for caption, value in (
            (self.dps_label, self.dps),
            (make_label("Effective HP", "secondary"), self.ehp),
        ):
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(caption)
            col.addWidget(value)
            big.addLayout(col)
        nl.addLayout(big)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(2)
        self.values: dict[str, Any] = {}
        for i, (key, text) in enumerate(
            (
                ("life", "Life"),
                ("es", "Energy shield"),
                ("mana", "Mana"),
                ("spirit", "Spirit"),
                ("str", "Strength"),
                ("dex", "Dexterity"),
                ("int", "Intelligence"),
            )  # fmt: skip
        ):
            self.values[key] = make_label("", "num")
            grid.addWidget(make_label(text, "secondary"), i, 0)
            grid.addWidget(self.values[key], i, 1, Qt.AlignmentFlag.AlignRight)
        nl.addLayout(grid)
        head = QHBoxLayout()
        head.addWidget(make_label("Resistances", "h3"))
        self.penalty = make_label("", "xs")
        head.addWidget(self.penalty, 1, Qt.AlignmentFlag.AlignRight)
        nl.addLayout(head)
        self.res_rows: dict[str, tuple[Any, Any, ResistBar, Any]] = {}
        for key, _word, colour in ELEMENTS:
            row = QGridLayout()
            row.setHorizontalSpacing(6)
            row.setVerticalSpacing(0)
            swatch = make_label("◆")
            swatch.setStyleSheet(f"color: {colour};")
            text = make_label("", "num")
            bar = ResistBar(colour)
            gap = make_label("", "xs", "warn")
            row.addWidget(swatch, 0, 0)
            row.addWidget(text, 0, 1)
            row.addWidget(bar, 0, 2)
            row.addWidget(gap, 1, 1, 1, 2)
            holder = QWidget()
            holder.setLayout(row)
            holder.setContentsMargins(0, 0, 0, 0)
            nl.addWidget(holder)
            self.res_rows[key] = (holder, text, bar, gap)
        self.gear_mix = make_label("", "muted", wrap=True)
        self.compare_button = QPushButton("Compare with game")
        self.nudge = make_label(NUDGE, "secondary", wrap=True)
        self.nudge.hide()
        self.footer = make_label("", "muted", wrap=True)
        self.old_tree = make_label(OLD_TREE, "chip")
        self.old_tree.hide()
        nl.addWidget(self.gear_mix)
        nl.addWidget(self.nudge)
        nl.addWidget(self.compare_button, 0, Qt.AlignmentFlag.AlignLeft)
        foot = QHBoxLayout()
        foot.addWidget(self.footer, 1)
        foot.addWidget(self.old_tree)
        nl.addLayout(foot)
        nl.addStretch(1)
        self.compare_button.clicked.connect(self.compare)
        self.stack.addWidget(msg)
        self.stack.addWidget(nums)

    def show_message(self, title: str, body: str, *, engine: bool = False, error: bool = False,
                     retry: bool = False) -> None:  # fmt: skip
        self.msg_title.setText(title)
        self.msg_body.setText(body)
        set_props(self.msg_body, role="error" if error else "secondary")
        self.engine_button.setVisible(engine)
        self.retry_button.setVisible(retry)
        self.stack.setCurrentIndex(0)

    def show_numbers(self, stats: Any, act: int | None, computing: bool, mix: str) -> None:
        self.stack.setCurrentIndex(1)
        self.dps_label.setText(stats.dps_label)
        self.dps.setText(f"{stats.dps:,.0f}")
        self.ehp.setText(f"{stats.ehp:,.0f}")
        for key, attr in (("life", "life"), ("es", "es"), ("mana", "mana"), ("spirit", "spirit"),
                          ("str", "str_"), ("dex", "dex"), ("int", "int_")):  # fmt: skip
            self.values[key].setText(f"{getattr(stats, attr):,}")
        p = abs(stats.res_penalty)
        if act is None:
            self.penalty.setText(f"Assumes endgame, act unknown (−{p}%)")
        else:
            self.penalty.setText(f"Act {act} penalty −{p}%" if p else f"Act {act}: no penalty")
        for key, word, _ in ELEMENTS:
            holder, text, bar, gap = self.res_rows[key]
            holder.setVisible(key in stats.res)
            if key not in stats.res:
                continue
            value = stats.res[key]
            missing = 0.0 if key == "chaos" else stats.res_missing.get(key, 0.0)
            text.setText(f"{word} {value:g}%")
            bar.set_values(value, value + missing if missing > 0 else max(value, 75.0))
            gap.setText(f"◆ {missing:g}% under cap" if missing > 0 else "")
            gap.setVisible(missing > 0)
        self.gear_mix.setText(mix)
        version = (
            f"Path of Building {stats.engine_version or '?'} · "
            f"Passive tree {stats.tree_version or '?'}"
        )
        age = _ago(stats.computed_at) if stats.computed_at else ""
        self.footer.setText(CHECKING if computing else f"{version} · {age}" if age else version)
        self.old_tree.setVisible(stats.legacy_tree)

    def show_checking(self) -> None:
        """First computation: skeleton text, no numbers yet."""
        self.show_message(CHECKING, "")


class SlotDetail(QFrame):
    copy_requested = Signal(str)
    clear_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("panel")
        self._slot: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(6)
        lay.addWidget(make_label("Selected slot", "h3"))
        self.name = make_label("Select a slot to see it here.", "tilename", wrap=True)
        self.sub = make_label("", "secondary", wrap=True)
        self.well = QPlainTextEdit()
        self.well.setObjectName("well")
        self.well.setReadOnly(True)
        self.well.setAccessibleName("Item text")
        self.well.setMinimumHeight(120)
        self.guide_head = make_label("Your guide", "h3")
        self.guide = make_label("", wrap=True)
        self.copy_button = QPushButton("Copy this slot")
        self.clear_button = QPushButton("Clear captured")
        for w in (self.name, self.sub, self.well, self.guide_head, self.guide):
            lay.addWidget(w)
        row = QHBoxLayout()
        row.addWidget(self.copy_button)
        row.addWidget(self.clear_button)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(1)
        self.copy_button.clicked.connect(
            lambda: self._slot and self.copy_requested.emit(self._slot)
        )
        self.clear_button.clicked.connect(
            lambda: self._slot and self.clear_requested.emit(self._slot)
        )
        self.show_slot(None, None, None, None)

    def show_slot(
        self, sv: SlotView | None, marker: Marker | None, guide: Any, level: int | None
    ) -> None:
        self._slot = sv.slot if sv else None
        for w in (
            self.sub,
            self.well,
            self.guide_head,
            self.guide,
            self.copy_button,
            self.clear_button,
        ):
            w.setVisible(sv is not None)
        if sv is None:
            self.name.setText("Select a slot to see it here.")
            set_props(self.name, rarity="none")
            self.setAccessibleDescription(self.name.text())
            return
        self.name.setText(sv.name or f"{sv.label}: nothing known yet")
        set_props(self.name, rarity=_rarity(sv) if sv.name else "none")
        parts = [
            p
            for p in (
                sv.base if sv.base != sv.name else None,
                sv.rarity,
                SOURCE_WORDS.get(sv.source),
            )
            if p
        ]
        self.sub.setText(" · ".join(parts))
        self.well.setPlainText(sv.item_text or "")
        self.well.setVisible(bool(sv.item_text))
        self.guide.setText(self._guide_text(sv, marker, guide, level))
        self.clear_button.setVisible(sv.source == "captured")
        self.setAccessibleDescription(f"{self.name.text()}. {self.guide.text()}")

    @staticmethod
    def _guide_text(sv: SlotView, marker: Marker | None, guide: Any, level: int | None) -> str:
        if guide is None:
            return NO_GUIDE_DETAIL
        target = _target(guide, sv.slot, level)
        lines: list[str] = []
        if target is not None and target.unique_name:
            start = f" from level {target.from_level}" if target.from_level else ""
            lines.append(f"Target: {target.unique_name} (unique){start}")
        elif target is not None:
            lines.append(f"Target: {target.item_name or 'a rare'}")
        lines += [f"✓ you have it: {m}" for m in sv.mods_hit]
        lines += [f"✕ not on this item: {m}" for m in sv.mods_missing]
        if target is not None and not (sv.mods_hit or sv.mods_missing):
            lines += [f"• {p}" for p in target.priorities[:3]]
        if target is None:
            lines.append("This slot isn't in your guide's current stage.")
        if marker is not None:
            lines.append(marker.text)
        return "\n".join(lines)


class CharacterView(QWidget):
    open_engine_settings = Signal()
    open_my_build = Signal()
    open_tree = Signal()

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self._live: Any = None
        self._engine_ready = False
        self._computing = False
        self._dirty = False
        self._sig: Any = None
        self._key: Any = None
        self._guide: Any = None
        self._views: dict[str, SlotView] = {}
        self._set = 1
        self._cap: dict[str, Any] | None = None  # capture mode: {slot, label, single, index}
        self._nudged = False
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_job)
        self._quests: QuestsDialog | None = None
        self._calibrate: CalibrateDialog | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.setContentsMargins(24, 24, 24, 24)
        el.setSpacing(12)
        self.empty_title = make_label("", "xl")
        self.empty_body = make_label("", "secondary", wrap=True)
        el.addWidget(self.empty_title)
        el.addWidget(self.empty_body)
        el.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # no unnamed tab stop before the buttons
        page = QWidget()
        self._page = QVBoxLayout(page)
        self._page.setContentsMargins(24, 16, 24, 16)
        self._page.setSpacing(12)
        scroll.setWidget(page)
        self.stack.addWidget(scroll)
        self.stack.addWidget(empty)
        self._build_header()
        self.banner = CaptureBanner()
        self._page.addWidget(self.banner)
        self._build_body()
        self._wire()

    # -- building -------------------------------------------------------------------------

    def _build_header(self) -> None:
        row = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(0)
        self.name = make_label("", "xl")
        self.sub = make_label("", "secondary")
        left.addWidget(self.name)
        left.addWidget(self.sub)
        self.facts = {k: make_label("", "lg") for k in ("Act", "Zone", "Deaths")}
        self.stage = make_label("", "chip")
        row.addLayout(left, 1)
        for w in (self.facts["Act"], self.facts["Zone"], self.stage, self.facts["Deaths"]):
            row.addWidget(w, 0, Qt.AlignmentFlag.AlignVCenter)
            row.addSpacing(8)
        self._page.addLayout(row)
        self.engine_text = make_label("", "secondary", wrap=True)
        self.engine_text.setAccessibleName("Engine")
        self._page.addWidget(self.engine_text)
        src = QHBoxLayout()
        self.build = make_label("", "secondary", wrap=True, name="Current build")
        self.sync_button = QPushButton("Sync now")
        self.build_button = QPushButton("Change build source")
        self.quests_button = QPushButton("Quests")
        src.addWidget(self.build, 1)
        for b in (self.sync_button, self.build_button, self.quests_button):
            src.addWidget(b)
        self._page.addLayout(src)
        self.behind = make_label("", "warn", wrap=True)
        set_props(self.behind, tone="warn")
        self.behind.hide()
        self._page.addWidget(self.behind)
        self.sync_note = make_label("", "secondary")
        self._page.addWidget(self.sync_note)

    def _build_body(self) -> None:
        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        self.doll = Doll()
        self.doll.setObjectName("panel")
        dl = QVBoxLayout(self.doll)
        dl.setContentsMargins(16, 12, 16, 12)
        dl.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(make_label("Equipped", "h3"))
        top.addStretch(1)
        self.copy_gear = QPushButton("Copy your gear")
        top.addWidget(self.copy_gear)
        dl.addLayout(top)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        seg.addWidget(make_label("Weapon set", "secondary"))
        seg.addSpacing(8)
        self.set_buttons: dict[int, QToolButton] = {}
        # Own groups so tiles and set buttons never exclude each other; each group is one tab
        # stop (Tab enters on the checked button, arrow keys move inside it).
        self._set_group = QButtonGroup(self)
        self._tile_group = QButtonGroup(self)
        for n in (1, 2, 3):
            b = QToolButton()
            b.setText(f"Set {n}")
            b.setCheckable(True)
            b.setProperty("seg", True)
            b.setChecked(n == 1)
            b.setVisible(n != 3)
            b.clicked.connect(lambda _=False, n=n: self._pick_set(n))
            self.set_buttons[n] = b
            self._set_group.addButton(b)
            seg.addWidget(b)
        seg.addStretch(1)
        dl.addLayout(seg)
        self.no_gear = QFrame()
        ng = QVBoxLayout(self.no_gear)
        ng.setContentsMargins(0, 0, 0, 0)
        self.no_gear_title = make_label(NO_GEAR[0], "lg")
        self.no_gear_body = make_label(NO_GEAR[1], "secondary", wrap=True)
        ng.addWidget(self.no_gear_title)
        ng.addWidget(self.no_gear_body)
        nb = QHBoxLayout()
        self.open_build_button = QPushButton("Open My build")
        self.paste_button = QPushButton("Paste a PoB code")
        self.copy_gear_empty = QPushButton("Copy your gear")
        for b in (self.open_build_button, self.paste_button, self.copy_gear_empty):
            nb.addWidget(b)
        nb.addStretch(1)
        ng.addLayout(nb)
        dl.addWidget(self.no_gear)
        cells = QGridLayout()
        cells.setSpacing(8)
        self.tiles: dict[str, SlotTile] = {}
        for pos, (r, c, rs, cs) in CELLS.items():
            tile = SlotTile(pos)
            self.tiles[pos] = tile
            cells.addWidget(tile, r, c, rs, cs)
        for i, pos in enumerate(SMALL_SLOTS):
            tile = SlotTile(pos)
            set_props(tile, small=True)
            self.tiles[pos] = tile
            cells.addWidget(tile, 4, i, 1, 1)
        for tile in self.tiles.values():
            self._tile_group.addButton(tile)
        dl.addLayout(cells)
        self._small_cells = cells
        dl.addStretch(1)
        self.stats = StatsPanel()
        self.detail = SlotDetail()
        self._wide: bool | None = None
        self._layout_columns(True)
        self._page.addWidget(self.body, 1)

    def _layout_columns(self, wide: bool) -> None:
        if wide == self._wide:
            return
        self._wide = wide
        for w in (self.doll, self.stats, self.detail):
            self.grid.removeWidget(w)
        if wide:
            self.grid.addWidget(self.doll, 0, 0)
            self.grid.addWidget(self.stats, 0, 1)
            self.grid.addWidget(self.detail, 0, 2)
        else:
            self.grid.addWidget(self.doll, 0, 0, 2, 1)
            self.grid.addWidget(self.stats, 0, 1)
            self.grid.addWidget(self.detail, 1, 1)
        for i in range(3):
            self.grid.setColumnStretch(i, 1)

    def _wire(self) -> None:
        for tile in self.tiles.values():
            tile.toggled.connect(lambda on, t=tile: on and self._select(t))
        self.stats.open_engine_settings.connect(self.open_engine_settings)
        self.engine_button = self.stats.engine_button
        self.stats.try_again.connect(lambda: self.recompute(force=True))
        self.stats.compare.connect(self.open_calibration)
        self.open_build_button.clicked.connect(self.open_my_build)
        self.paste_button.clicked.connect(self.open_my_build)
        self.build_button.clicked.connect(self.open_my_build)
        self.quests_button.clicked.connect(self.open_quests)
        self.sync_button.clicked.connect(self._sync)
        for b in (self.copy_gear, self.copy_gear_empty):
            b.clicked.connect(lambda: self.start_capture())
        self.detail.copy_requested.connect(self.start_capture)
        self.detail.clear_requested.connect(self._clear)
        self.banner.skip_requested.connect(self._skip)
        self.banner.done_requested.connect(self.end_capture)
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        esc.activated.connect(lambda: self._cap is not None and self.end_capture())
        self.announce = make_label("", "secondary")
        self.announce.setAccessibleName("Status")
        self._page.addWidget(self.announce)

    # -- state in ---------------------------------------------------------------------------

    def update_state(self, live: Any, log_found: bool = True) -> None:
        """Re-render from a LiveState. Never touches focus."""
        self._live = live
        self.build.setText(describe_build(getattr(live, "gear", None)))
        if not log_found:
            self._empty(*NO_LOG)
            return
        if live is None or not live.character:
            self._empty(*WAITING)
            return
        self.stack.setCurrentIndex(0)
        self.name.setText(live.character)
        who = live.ascendancy or live.class_
        base = live.class_ if live.ascendancy and live.class_ != live.ascendancy else None
        who = f"{who} ({base})" if who and base else who
        self.sub.setText(
            " · ".join(
                s for s in (who, f"Level {live.level}" if live.level is not None else None) if s
            )
            or NOT_SEEN
        )
        facts = {
            "Act": f"Act {live.act}" if live.act is not None else None,
            "Zone": live.zone,
            "Deaths": f"Deaths this session: {live.deaths_session}",
        }
        for key, text in facts.items():
            self.facts[key].setText(text or NOT_SEEN)
            set_props(self.facts[key], role="lg" if text else "muted")
        self.stage.setText(live.stage_label or "")
        self.stage.setVisible(bool(live.stage_label))
        gear = live.gear
        behind = (live.level - gear.level_at) if gear and gear.level_at and live.level else 0
        self.behind.setText(f"◆ {behind} levels behind: sync in PoB2 for current gear.")
        self.behind.setVisible(behind >= 3)
        self.reload()

    def _empty(self, title: str, body: str) -> None:
        self.empty_title.setText(title)
        self.empty_body.setText(body)
        self.stack.setCurrentIndex(1)

    def set_engine(self, status: Any) -> None:
        """The engine line comes only from the facade's engine_status, never the live tick."""
        was = self._engine_ready
        self._engine_ready = status.state in ("ready", "update_available")
        if self._engine_ready:
            self.engine_text.setText(
                f"✓ Exact numbers on · Path of Building 2 {status.active_version or ''}".strip()
            )
        else:
            self.engine_text.setText(ENGINE_OFF)
        if self._live is not None:
            self.render_stats()
            if self._engine_ready and not was:
                self.recompute()

    # -- slots ------------------------------------------------------------------------------

    def reload(self, force: bool = False) -> None:
        """Re-read slots and guide; re-render only when something actually changed."""
        s = self._services
        views = {v.slot: v for v in s.character_slots()}
        guide = s.guide_view()
        live = self._live
        key = (tuple(views.values()), guide, live.level, live.act, live.gear, live.stage_label)
        if not force and key == self._key:
            return
        self._key = key
        self._views, self._guide = views, guide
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

    def render_doll(self) -> None:
        level = self._live.level if self._live else None
        self.no_gear.setVisible(
            all(v.source == "unknown" for v in self._views.values()) and not self._cap
        )
        for pos, tile in self.tiles.items():
            slot = WEAPON_SETS[self._set][pos == "Weapon 2"] if pos in WEAPON_SETS[1] else pos
            sv = self._view_of(slot)
            tile.show_slot(sv, marker_for(sv, self._guide, level))
            if pos in SMALL_SLOTS:
                tile.setVisible(sv.name is not None)  # flasks and charms only when known
        for n, b in self.set_buttons.items():
            b.setChecked(n == self._set)
        self._paint_capture()
        checked = next((t for t in self.tiles.values() if t.isChecked()), None)
        if checked is not None:
            self._select(checked)
        else:
            self._roving_tab_stop()

    def _pick_set(self, n: int) -> None:
        self._set = n
        self.render_doll()

    def _roving_tab_stop(self) -> None:
        """One Tab stop on the doll: the checked tile, else the first shown one."""
        shown = [t for t in self.tiles.values() if not t.isHidden()]
        stop = next((t for t in shown if t.isChecked()), shown[0] if shown else None)
        for t in self.tiles.values():
            t.setFocusPolicy(Qt.FocusPolicy.StrongFocus if t is stop else Qt.FocusPolicy.ClickFocus)

    def _select(self, tile: SlotTile) -> None:
        self._roving_tab_stop()
        sv = self._view_of(tile.slot)
        level = self._live.level if self._live else None
        self.detail.show_slot(sv, marker_for(sv, self._guide, level), self._guide, level)

    # -- stats ------------------------------------------------------------------------------

    def _signature(self) -> Any:
        live = self._live
        gear = tuple((v.slot, v.name, v.source, v.at) for v in self._views.values())
        return (live.level, live.act, live.gear, gear, self._engine_ready)

    def render_stats(self) -> None:
        if not self._engine_ready:
            self.stats.show_message(*NEED_POB, engine=True)
            return
        stats = self._services.build_stats()
        if stats is not None:
            self.stats.show_numbers(stats, self._live.act if self._live else None,
                                    self._computing, self._gear_mix())  # fmt: skip
            self._offer_calibration()
        elif self._computing:
            self.stats.show_checking()
        elif err := self._services.build_stats_error():
            self.stats.show_message("Couldn't check your build", err, error=True, retry=True)
        else:
            self.stats.show_message(*NO_NUMBERS)

    def _gear_mix(self) -> str:
        counts = {"captured": 0, "pob": 0, "unknown": 0}
        for slot in MAIN_SLOTS:
            counts[self._view_of(slot).source] += 1
        return (
            f"Gear: {counts['captured']} {SOURCE_WORDS['captured'].lower()} · "
            f"{counts['pob']} {SOURCE_WORDS['pob'].lower()} · "
            f"{counts['unknown']} {SOURCE_WORDS['unknown'].lower()}"
        )

    def recompute(self, force: bool = False) -> None:
        """Ask the engine for fresh numbers, off the UI thread. Only when something changed."""
        if self._live is None or not self._engine_ready:
            return
        sig = self._signature()
        if self._computing:
            self._dirty = self._dirty or force or sig != self._sig
            return
        if not force and sig == self._sig:
            return
        if not any(v.source != "unknown" for v in self._views.values()) and self._live.gear is None:
            self._sig = sig  # nothing to compute from
            return
        self._sig, self._computing = sig, True
        self.render_stats()
        QThreadPool.globalInstance().start(
            Job("stats", self._services.refresh_build_stats, self._signals)
        )

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        if tag == "sync":
            self.sync_button.setEnabled(True)
            self.sync_note.setText(
                "✕ Something went wrong. See the log." if error else SYNC_MESSAGES.get(result, "")
            )
            self.reload(force=True)
            return
        self._computing = False
        if self._dirty:
            self._dirty = False
            self._sig = None
            self.recompute()
        self.render_stats()

    def _sync(self) -> None:
        self.sync_button.setEnabled(False)
        self.sync_note.setText("Working…")
        QThreadPool.globalInstance().start(Job("sync", self._services.sync_my_build, self._signals))

    # -- calibration and quests -------------------------------------------------------------

    def open_calibration(self) -> None:
        if self._calibrate is None:
            self._calibrate = CalibrateDialog(self._services, self)
            self._calibrate.action.connect(self._cause_action)
        self._calibrate.show()
        self._calibrate.raise_()
        self._calibrate.edits[next(iter(self._calibrate.edits))].setFocus()

    def open_quests(self) -> None:
        self._quests = QuestsDialog(self._services, self)  # rebuilt: the log may have moved the act
        self._quests.changed.connect(lambda: self.recompute(force=True))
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
        if self._nudged:
            self.stats.nudge.show()
        elif self.isVisible() and self._services.calibration_due():
            self._services.mark_calibration_nudged()
            self._nudged = True
            self.stats.nudge.show()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._live is not None and self._engine_ready:
            self.render_stats()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._layout_columns(event.size().width() >= WIDE_WIDTH - 20)

    # -- capture mode -----------------------------------------------------------------------

    @property
    def capturing(self) -> bool:
        return self._cap is not None

    def start_capture(self, slot: str | None = None) -> None:
        """Walk the ten main slots in order, or capture just `slot`. Gems are never captured."""
        self._services.capture_begin()
        order = [slot] if slot else list(MAIN_SLOTS)
        self._cap = {"order": order, "i": 0, "got": 0}
        self.no_gear.hide()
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
        tile = self._tile_of(slot)
        if tile is not None:
            tile.setChecked(True)
        many = len(order) > 1
        self.banner.show_slot(
            self._view_of(slot).label,
            self._cap["i"] + 1 if many else None,
            len(order) if many else None,
        )
        self.banner.set_note("")
        self.banner.show()
        self.banner.setFocus()
        self._paint_capture()

    def _tile_of(self, slot: str) -> SlotTile | None:
        return next((t for t in self.tiles.values() if t.slot == slot), None)

    def _paint_capture(self) -> None:
        """Gilt outline plus a 'Copy now' word on the current tile; the rest go flat and dark.
        Only the tile background dims, so the text keeps its full contrast."""
        current = self._current() if self._cap else None
        for tile in self.tiles.values():
            active = current is not None and tile.slot == current
            dimmed = current is not None and not active
            set_props(tile, capturing=active, dimmed=dimmed)
            tile.cue.setText("◆ Copy now" if active else "")
            tile.cue.setVisible(active)
            tile.marker.setVisible(not active)  # the cue takes the marker's row
            tile.setAccessibleDescription("(not the current slot)" if dimmed else "")

    def on_clipboard_text(self, text: str) -> bool:
        """Capture mode owns the clipboard: returns True when the text was handled here."""
        if self._cap is None or not self.isVisible():  # a hidden window must not eat copies
            return False
        if not text.strip():
            return True
        slot = self._current()
        result = self._services.capture_item(text, slot=slot)
        if not result.ok:
            self.banner.set_note(result.message, error=True)
            return True
        if (result.slot or "").startswith("Jewel:"):
            self.banner.set_note(result.message)  # a jewel is stored, but the walk stays here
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

    def _skip(self) -> None:
        if self._cap is not None:
            self._services.capture_skip(self._current())
            self._advance()

    def end_capture(self) -> None:
        cap, self._cap = self._cap, None
        self._services.capture_end()
        self.banner.hide()
        if cap is not None and len(cap["order"]) > 1:
            self._announce(f"{cap['got']} of {len(cap['order'])} slots captured. Numbers updated.")
        self.copy_gear.setFocus()
        self.reload(force=True)  # also clears the capture highlight

    def _clear(self, slot: str) -> None:
        self._services.clear_captured(slot)
        self.reload(force=True)

    def _announce(self, text: str) -> None:
        self.announce.setText(text)
