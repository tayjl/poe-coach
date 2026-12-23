"""The item tip (visual v4 S5c): a glance on hover or keyboard focus, the details when pinned.

Numbers over sentences (simplicity §3.2): the glance is the name in its rarity colour, up to six
number chips and "+N more". Pinned, "+N more" unfolds into the other chips and mod lines, with the
missing guide mods and the raw game text on demand. Pinning never moves what is already shown.
The tip is a child of the doll, so it can never cover the stats column.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPolygon, QRegion, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import (
    Chip,
    Glance,
    ItemStats,
    SlotView,
    item_glance,
    item_glance_text,
    item_stats,
)
from poecoach.ui.ornament import frame_path, taper_rule
from poecoach.ui.paperdoll import SOURCE_WORDS, PaperDoll, SlotCell
from poecoach.ui.theme import (
    BONE,
    BONE_2,
    CHAOS,
    COLD,
    ES,
    FIRE,
    GOOD,
    GROUND,
    IRON,
    LIFE,
    LIGHTNING,
    PIT,
    R_MAGIC,
    R_NORMAL,
    R_RARE,
    R_UNIQUE,
    WARN,
    Role,
    apply_font,
    apply_legacy_font,
)
from poecoach.ui.widgets import MarkLabel, set_props

WIDTH = 268
PAD = 14  # px inside the tip, left and right
CLOSE = 28
DWELL_MS = 120
CUT = 7  # px cut off the corners of a Magic or Unique tip
WELL_MAX = 180
MIN_WIDTH = 200  # the narrowest tip, for a centre cell with no room at its sides
WELL_MIN = 54  # three lines: below this the well is not worth opening
MISSING_SHOWN = 3
EXTRA_MIN = 36  # px of the pinned details left in view when they have to scroll
M, GAP = 8, 10  # px kept clear of the doll's edge, and between tip and cell
_HOT = {"Normal": R_NORMAL, "Magic": R_MAGIC, "Rare": R_RARE, "Unique": R_UNIQUE}
_CHIP_COLOUR = {
    "fire": FIRE,
    "cold": COLD,
    "lightning": LIGHTNING,
    "chaos": CHAOS,
    "life": LIFE,
    "es": ES,
    "neutral": BONE,
}
NOT_KNOWN = ("Not known yet", "Hover it in game, Ctrl+C")
EMPTY = "Nothing equipped"
TWO_HANDED = "Two-handed: fills both hands"
WAITING = "Stats load with PoB"
NO_STATS = "No PoB stats"
NO_MODS = "No modifiers"


@dataclass(frozen=True)
class TipContext:
    """What the tip needs from the page besides the slot: the guide's view and the item's age."""

    ago: str = ""  # "3 min ago"
    short: str | None = None  # unique target: the one-line marker for the glance ("✓ Guide item")
    sentence: str | None = None  # unique target or guide change: the full marker, pinned only
    tone: str = "text2"  # good | warn | text2: the colour of `short` and `sentence`
    hits: int = 0
    total: int = 0  # guide mods the slot is judged on (hits + missing)
    missing: tuple[str, ...] = ()
    priorities: tuple[str, ...] = ()  # the guide's top mods, for an empty slot
    pob: dict | None = None  # PoB's own numbers for this item, once it has worked them out
    loading: bool = False  # a PoB load is under way: an absent `pob` is still to come


def place_tip(
    slot: QRect,
    tip: QSize,
    tray: QRect,
    nail: QRect | None = None,
    m: int = M,
    gap: int = GAP,
) -> tuple[str, QPoint]:
    """Where the tip goes: right of the slot, under it against the tray's right edge, left, or
    over; the first that fits inside the tray (less `m`) wins. Otherwise each is clamped in and the
    least harmful is taken: it must not cover the pinned nail, then it covers the least of the
    slot."""
    inner = tray.adjusted(m, m, -m, -m)

    def clamp_x(x: int) -> int:
        return max(inner.left(), min(x, inner.right() + 1 - tip.width()))

    def clamp_y(y: int) -> int:
        return max(inner.top(), min(y, inner.bottom() + 1 - tip.height()))

    centred = slot.center().x() - tip.width() // 2
    tries = {
        "right": QPoint(slot.right() + 1 + gap, clamp_y(slot.top())),
        "under": QPoint(inner.right() + 1 - tip.width(), slot.bottom() + 1 + gap),
        "left": QPoint(slot.left() - gap - tip.width(), clamp_y(slot.top())),
        "over": QPoint(clamp_x(centred), slot.top() - gap - tip.height()),
    }
    for name, pos in tries.items():
        if inner.contains(QRect(pos, tip)):
            return name, pos
    scored = []
    for name, pos in tries.items():
        spot = QPoint(clamp_x(pos.x()), clamp_y(pos.y()))
        rect = QRect(spot, tip)
        over = rect.intersected(slot)
        covers = nail is not None and rect.intersects(nail)
        scored.append(((covers, over.width() * over.height()), name, spot))
    _, name, spot = min(scored, key=lambda s: s[0])
    return name, spot


def _can_rank(sv: SlotView) -> bool:
    """Only the set in use is compared; a unique can't roll other stats, a flask has none."""
    fixed = (sv.rarity or "").upper() == "UNIQUE" or sv.slot.startswith(("Flask", "Charm"))
    return not fixed and sv.weapon_set != 2


class Popup(QFrame):
    """A popup that keeps Esc for itself, so it closes before the page's shortcut drops the box."""

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
            event.accept()
            return True
        return super().event(event)


def place_under(
    popup: Popup, button: QPushButton, x: int, width: int, area: QWidget | None = None
) -> None:
    """Under `button`, or over it where the window ends. `x` is on the screen. `area` is the part
    that scrolls: it gives way when neither side has the room."""
    popup.setObjectName("itempopup")
    popup.setStyleSheet(f"QFrame#itempopup {{ background: {PIT}; border: 1px solid {IRON}; }}")
    popup.setFixedWidth(width)
    popup.ensurePolished()
    lay = popup.layout()
    high = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else 0
    high = high or lay.totalSizeHint().height()  # 0 when nothing in it wraps
    window = button.window()
    top = button.mapToGlobal(QPoint(0, 0)).y() - 4
    under = button.mapToGlobal(QPoint(0, button.height() + 4)).y()
    below = window.mapToGlobal(window.rect().bottomLeft()).y() - under
    room = max(below, top - window.mapToGlobal(QPoint(0, 0)).y())
    if area is not None and high > room:
        area.setFixedHeight(max(0, area.height() - (high - room)))
        high = room
    popup.setFixedHeight(high)
    popup.move(x, under if high <= below else top - high)


class _Rule(QWidget):
    """The 2 px tip rule in the rarity colour, tapering to a point."""

    def __init__(self) -> None:
        super().__init__()
        self.colour = R_NORMAL
        self.setFixedHeight(2)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        taper_rule(QPainter(self), QRectF(self.rect()), self.colour)


class _Pips(QWidget):
    """Up to five 8 px squares: filled GOOD for a hit, a 1 px IRON outline for a miss."""

    SIZE, GAP = 8, 3

    def __init__(self, hits: int, total: int) -> None:
        super().__init__()
        self._hits, self._total = hits, total
        self.setFixedSize(total * (self.SIZE + self.GAP) - self.GAP, self.SIZE)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        for i in range(self._total):
            r = QRect(i * (self.SIZE + self.GAP), 0, self.SIZE, self.SIZE)
            if i < self._hits:
                p.fillRect(r, QColor(GOOD))
            else:
                p.setPen(QColor(IRON))
                p.drawRect(r.adjusted(0, 0, -1, -1))


class _Wrapped(MarkLabel):
    """A label that wraps instead of cutting its text off."""

    def full_text(self) -> str:
        return self.text()


def _text(text: str, role: Role = Role.STATUS, tone: str | None = None) -> _Wrapped:
    lab = _Wrapped()
    apply_font(lab, role)
    lab.setWordWrap(True)
    lab.setText(text)
    if tone:
        lab.setProperty("tone", tone)
    return lab


def _guide_chip(line: str) -> Chip | None:
    """The chip of one guide mod, by the same rules as the item's own; None if it has none."""
    g = item_glance_text(
        f"Item Class: Rings\nRarity: Rare\nGuide\nRing\n--------\nItem Level: 1\n--------\n{line}"
    )
    return g.chips[0] if g and len(g.chips) == 1 and not g.other else None


def _chip(c: Chip, tone: str | None = None) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5)
    value = MarkLabel(c.value)
    apply_font(value, Role.VALUE)
    value.setStyleSheet(f"QLabel {{ color: {WARN if tone else _CHIP_COLOUR[c.colour]}; }}")
    lay.addWidget(value)
    lay.addWidget(_text(c.label, tone=tone or "text2"), 1)
    box.setToolTip(c.accessible)  # the abbreviation's full words
    box.setAccessibleName(c.accessible)
    return box


class ItemTip(QFrame):
    """Hover or focus glance, and the pinned details. Follows `doll.hovered` and `doll.selected`."""

    copy_requested = Signal(str)
    clear_requested = Signal(str)
    best_requested = Signal(str)

    def __init__(self, doll: PaperDoll, context: Callable[[SlotView], TipContext]) -> None:
        super().__init__(doll)
        self.setObjectName("itemtip")
        self.setFixedWidth(WIDTH)
        self._doll, self._context = doll, context
        self._hover: SlotCell | None = None
        self._pinned: SlotCell | None = None
        self._cell: SlotCell | None = None  # what the tip shows now
        self._rarity = "Normal"
        self._grids: list[QWidget] = []
        # (held room, loading note, known chip, blank chips, widths of the chips to come)
        self._held: list[tuple[QGridLayout, QLabel, QWidget | None, list[QWidget], list[int]]] = []
        # pinned: the missing mods by guide rank, the first thing to give up room
        self._missing: list[QWidget] = []
        self._missing_all: tuple[str, ...] = ()
        self._more_missing: QPushButton | None = None
        # what is shown: (cell, item text) -> where it went, and the PoB numbers it was filled with
        self._shown: tuple | None = None
        self._spot: tuple[int, str, QPoint] | None = None  # width, side, top left
        self._pob: dict | None = None
        self._waiting = False
        self._loading = False
        self._rankable = False  # "Best stats" makes sense for the shown item
        self._anchored = False  # PoB's numbers arrived under this item: it must not move now
        self._timer = QTimer(self, singleShot=True, interval=DWELL_MS)
        self._timer.timeout.connect(self._apply)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(PAD, 12, PAD, 12)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.name = _text("", Role.VALUE)
        self.name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.close_button = QToolButton()
        self.close_button.setText("×")  # the app font has no ✕
        # Exactly CLOSE square (+ 1 px border each side): the app's button padding would
        # otherwise widen it past the room held for it left of the name.
        self.close_button.setStyleSheet(
            f"QToolButton {{ min-width: {CLOSE - 2}px; max-width: {CLOSE - 2}px;"
            f" min-height: {CLOSE - 2}px; max-height: {CLOSE - 2}px; padding: 0; }}"
        )
        self.close_button.setAccessibleName("Close item details")
        self.close_button.setToolTip("Close item details")
        self.close_button.clicked.connect(self.unpin)
        # The button's room is held while it is hidden, and mirrored left of the name, so the
        # name stays centred and nothing shifts on pinning.
        policy = self.close_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.close_button.setSizePolicy(policy)
        head.addSpacing(CLOSE)
        head.addWidget(self.name, 1)
        head.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        self.meta = _text("", Role.SMALL, "muted")
        self.meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rule = _Rule()
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.more = _text("", Role.SMALL, "muted")  # glance only: what pinning unfolds
        self.more.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Pinned only, under everything the glance shows; scrolls when the doll is too short.
        self.extra = QScrollArea()
        self.extra.setFrameShape(QFrame.Shape.NoFrame)
        self.extra.setWidgetResizable(True)
        self.extra.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.extra.setAccessibleName("More item details")
        inside = QWidget()
        self.extra_lay = QVBoxLayout(inside)
        self.extra_lay.setSpacing(6)
        self.extra_lay.setContentsMargins(0, 0, 0, 0)
        self.extra.setWidget(inside)
        inside.setAutoFillBackground(False)
        self.extra.viewport().setAutoFillBackground(False)
        # Short labels: the full wording does not fit three across the tip.
        self.copy_button = QPushButton("Copy")
        self.game_button = QPushButton("Text")
        self.game_button.setCheckable(True)
        self.clear_button = QPushButton("Clear")
        self.best_button = QPushButton("Best stats")
        for b, full in (
            (self.best_button, "The stats that would help most in this slot"),
            (self.copy_button, "Copy this slot"),
            (self.game_button, "Game text"),
            (self.clear_button, "Clear captured"),
        ):
            b.setAccessibleName(full)
            b.setToolTip(full)
        self.action_row = QWidget()
        row = QHBoxLayout(self.action_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        for b in (self.copy_button, self.game_button, self.clear_button):
            set_props(b, compact=True)
            b.setFixedHeight(28)
            row.addWidget(b)
        row.addStretch(1)
        set_props(self.best_button, compact=True)
        self.best_button.setFixedHeight(28)
        self.well = QPlainTextEdit()
        self.well.setObjectName("well")
        apply_legacy_font(self.well, "well")
        self.well.setReadOnly(True)
        self.well.setAccessibleName("Item text")
        self.well.setMaximumHeight(WELL_MAX)  # _place sets the height it gets
        for w in (self.meta, self.rule):
            lay.addWidget(w)
        lay.insertLayout(0, head)
        lay.addLayout(self.body)
        lay.addWidget(self.more)
        lay.addWidget(self.extra)
        lay.addWidget(self.action_row)
        lay.addWidget(self.best_button, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.well)
        lay.addStretch(1)
        self.copy_button.clicked.connect(
            lambda: self._cell and self.copy_requested.emit(self._slot())
        )
        self.clear_button.clicked.connect(
            lambda: self._cell and self.clear_requested.emit(self._slot())
        )
        self.best_button.clicked.connect(
            lambda: self._cell and self.best_requested.emit(self._slot())
        )
        self.game_button.toggled.connect(self._toggle_text)
        self.hide()
        doll.hovered.connect(self._on_hover)
        doll.selected.connect(self._on_select)
        doll.resized.connect(self._replace)

    # -- state ----------------------------------------------------------------------------

    @property
    def pinned(self) -> SlotCell | None:
        return self._pinned

    @property
    def cell(self) -> SlotCell | None:
        return self._cell

    def _slot(self) -> str:
        assert self._cell is not None
        return self._cell.view.slot

    def refresh(self) -> None:
        """The doll's items changed (new gear, another weapon set): show what is there now."""
        self._apply()

    def values_landed(self) -> None:
        """PoB may have new numbers: refill the tip only if the shown item's changed."""
        cell = self._cell
        if cell is None:
            return
        ctx = self._context(cell.view)
        if (ctx.pob, ctx.loading) != (self._pob, self._loading):
            self.show_cell(cell, pinned=cell is self._pinned)

    def unpin(self, _checked: bool = False) -> None:
        """The close button (Esc is the page's shortcut): drop the pin, keep focus on the cell."""
        cell = self._pinned
        self._doll.unpin()
        if cell is not None:
            cell.setFocus(Qt.FocusReason.OtherFocusReason)

    def _on_hover(self, cell: SlotCell | None) -> None:
        self._hover = cell
        if cell is None or self.isVisible():
            self._timer.stop()
            self._apply()
        else:
            self._timer.start()

    def _on_select(self, cell: SlotCell | None) -> None:
        self._pinned = cell
        self._timer.stop()
        self._apply()

    def _apply(self) -> None:
        target = self._hover or self._pinned
        if target is None:
            self._cell = self._shown = self._spot = None
            self.hide()
            return
        self.show_cell(target, pinned=target is self._pinned)

    # -- content --------------------------------------------------------------------------

    def _clear_body(self) -> None:
        self._grids.clear()
        self._held.clear()
        self._missing.clear()
        self._more_missing = None
        for lay in (self.body, self.extra_lay):
            while (item := lay.takeAt(0)) is not None:
                if (w := item.widget()) is not None:
                    w.setParent(None)
                    w.deleteLater()

    def show_cell(self, cell: SlotCell, pinned: bool) -> None:
        """Fill the tip for `cell` (a glance, or the details when `pinned`) and place it."""
        sv = cell.view
        ctx = self._context(sv)
        self._cell = cell
        if (shown := (cell, sv.item_text)) != self._shown:
            self._shown, self._anchored = shown, False
        elif (ctx.pob, ctx.loading) != (self._pob, self._loading):
            self._anchored = True
        self._pob, self._loading, self._waiting = ctx.pob, ctx.loading, False
        self._clear_body()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not pinned)
        item = sv if cell.known else cell.ghost_of
        self._rarity = (item.rarity or "Normal").title() if item and item.name else "Normal"
        if self._rarity not in _HOT:
            self._rarity = "Normal"
        hot = _HOT[self._rarity]
        self.rule.colour = hot
        self.rule.update()
        title, note = self._title(cell, item)
        self.name.setText(title)
        # Said in the tooltip, not on the meta line: nearly every item is from PoB.
        origin = SOURCE_WORDS["pob"] if cell.known and sv.source == "pob" else ""
        self.name.setToolTip(f"{title}\n{origin}" if origin else title)
        self.name.setAccessibleDescription(origin)
        self.meta.setToolTip(origin)
        self.name.setStyleSheet(f"QLabel {{ color: {hot if item else BONE_2}; }}")
        meta = self._meta(cell, ctx) if cell.known else ""
        self.meta.setText(meta)
        self.meta.setVisible(bool(meta))
        self.more.setText("")
        if note:
            self.body.addWidget(_text(note, Role.SMALL, "muted"))
        if cell.known:
            self._fill_item(item_glance(sv), item_stats(sv, ctx.pob), ctx)
        elif ctx.priorities:
            for text in ctx.priorities[:MISSING_SHOWN]:
                self.extra_lay.addWidget(_text(text, tone="text2"))
        self._fill_actions(cell)
        # On a visible tip new widgets stay hidden until the next event pass, and the layout
        # would measure without them.
        for part in (self.body, self.extra_lay):
            for i in range(part.count()):
                part.itemAt(i).widget().show()
        label = sv.label if sv.label else cell.position
        self.setAccessibleName(f"{label} details" if pinned else f"{label}: {title}")
        self.setAccessibleDescription("Press Esc to close" if pinned else "")
        self.extra.verticalScrollBar().setValue(0)
        self._place(cell, pinned)
        self.show()
        self.raise_()

    @staticmethod
    def _title(cell: SlotCell, item: SlotView | None) -> tuple[str, str]:
        if cell.ghost:
            return (item.name if item and item.name else "", TWO_HANDED)
        if cell.unknown:
            return NOT_KNOWN
        if cell.view.name is None:
            return EMPTY, ""
        return cell.view.name, ""

    @staticmethod
    def _meta(cell: SlotCell, ctx: TipContext) -> str:
        sv = cell.view
        parts = (
            sv.base if sv.base and sv.base != sv.name else None,
            None if sv.source == "pob" else SOURCE_WORDS.get(sv.source, "Unknown"),
            ctx.ago or None,
        )
        return " · ".join(p for p in parts if p)

    def _fill_item(self, g: Glance | None, st: ItemStats | None, ctx: TipContext) -> None:
        """The glance goes in `body`; what pinning unfolds goes in `extra_lay`, below it."""
        first = None
        if st is not None:
            self._waiting = st.waiting and ctx.loading
            if self._waiting:
                self.body.addWidget(self._stats_row(st.chips, WAITING, st.expected, st.coming))
            elif st.waiting or st.missing:  # no load to wait for, or PoB had nothing
                self.body.addWidget(self._stats_row(st.chips, NO_STATS))
            elif st.chips:
                grid = self._grid(st.chips)
                grid.setObjectName("itemstats")
                self.body.addWidget(grid)
            elif g is not None and not g.mod_lines:
                self.body.addWidget(_text(NO_MODS, Role.SMALL, "muted"))
            if st.level or (st.pending and ctx.loading):  # hold its line until PoB answers
                self.extra_lay.addWidget(self._line(f"Level {st.level}" if st.level else " "))
            if st.skill:
                self.extra_lay.addWidget(self._line(f"Skill: {st.skill}"))
        if g is not None:
            if not g.shown and g.other:  # flasks and charms: no chips, so the first game line
                first = g.other[0]
                self.body.addWidget(self._line(first))
            if g.shown:
                self.body.addWidget(self._grid(g.shown))
            # "Bonded:" lines are conditional: they are read in the game text only
            if (more := g.more - len(g.bonded) - (first is not None)) > 0:
                self.more.setText(f"+{more} more")
        self._fill_guide(ctx)
        if g is not None:
            self._fill_rest(g, first)
        if ctx.missing:  # after the item's own lines, so those do not read as missing
            self._fill_missing(ctx.missing)

    def _fill_rest(self, g: Glance, first: str | None) -> None:
        if rest := g.chips[len(g.shown) :]:
            self.extra_lay.addWidget(self._grid(rest))
        lines = [t for t in g.detail_other if t not in g.bonded]
        for line in lines:
            if line != first:
                self.extra_lay.addWidget(self._line(line))
        if left := len(g.other) - len(lines):
            self.extra_lay.addWidget(self._note(f"+{left} more in game text"))

    def _stats_row(
        self,
        chips: tuple[Chip, ...],
        note: str,
        expected: int = 0,
        coming: tuple[Chip, ...] = (),
    ) -> QWidget:
        """What is known so far (at most one chip) and a note. Room for `expected` chips is held
        and the known one (quality, which comes last) takes its final place in it, so nothing
        moves when the numbers land (`_tighten` lays it out)."""
        block = QWidget()
        block.setObjectName("itemstats")
        beside = _text(note, Role.SMALL, "muted")
        if not expected:
            lay = QHBoxLayout(block)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            for c in chips:
                lay.addWidget(_chip(c))
            lay.addWidget(beside, 1)
            return block
        grid = QGridLayout(block)
        grid.setContentsMargins(0, 0, 0, 0)
        blank = Chip(" ", " ", "", "stat", "neutral", 1)
        known = _chip(chips[-1]) if chips else None
        spares = [_chip(blank) for _ in range(expected - len(chips))]
        for w in (beside, known, *spares):
            if w is not None:
                w.setParent(block)
        self._natural(spares[0] if spares else known)  # polishes it, so its height is the real one
        grid.setRowMinimumHeight(0, (spares[0] if spares else known).sizeHint().height())
        self._held.append((grid, beside, known, spares, [self._natural(_chip(c)) for c in coming]))
        return block

    def _grid(self, chips: tuple[Chip, ...]) -> QWidget:
        grid = QWidget()
        self._grids.append(grid)
        gl = QGridLayout(grid)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setHorizontalSpacing(12)
        gl.setVerticalSpacing(4)
        gl.setColumnStretch(0, 1)
        gl.setColumnStretch(1, 1)
        for i, c in enumerate(chips):
            gl.addWidget(_chip(c), i // 2, i % 2)
        return grid

    def _columns(self, count: int) -> None:
        """Two chips across wherever both columns fit at their own width, so no label wraps and
        a narrow tip stays short. Else `count`: two on the full tip, one on a narrow one."""
        self._tighten(count == 1)
        gap = 12 if count == 2 else 8
        for grid in self._grids:
            gl = grid.layout()
            assert isinstance(gl, QGridLayout)
            chips = [gl.takeAt(0).widget() for _ in range(gl.count())]
            wide = [self._natural(c) for c in chips]
            need = max(wide[::2]), max(wide[1::2], default=0)
            fits = sum(need) + gap <= self.width() - 2 * PAD
            across = 2 if fits else count
            for i, chip in enumerate(chips):
                gl.addWidget(chip, i // across, i % across)
            for column, width in enumerate(need):
                gl.setColumnMinimumWidth(column, width if fits else 0)
            gl.setHorizontalSpacing(gap)
            gl.setColumnStretch(1, across - 1)

    def _tighten(self, narrow: bool) -> None:
        """A narrow tip is a tall one: less air between its rows, so the doll still holds it."""
        lay = self.layout()
        assert lay is not None
        lay.setContentsMargins(PAD, 8 if narrow else 12, PAD, 8 if narrow else 12)
        for part in (lay, self.body, self.extra_lay):
            part.setSpacing(3 if narrow else 6)
        for grid in self._grids:
            grid.layout().setVerticalSpacing(1 if narrow else 4)
        for held in self._held:
            self._hold(*held, narrow)

    def _hold(
        self,
        grid: QGridLayout,
        note: QLabel,
        known: QWidget | None,
        spares: list[QWidget],
        widths: list[int],
        narrow: bool,
    ) -> None:
        """Lay the held room out as the numbers will sit, by `_columns`' rule: two a row, or one on
        a narrow tip unless the text already sizes every chip and two still fit."""
        while grid.takeAt(0) is not None:
            pass
        expected = len(spares) + (known is not None)
        at = expected - 1 if known is not None else None
        gap = 8 if narrow else 12
        sized = len(widths) + (known is not None) == expected
        if known is not None:
            widths = [*widths, *[0] * (at - len(widths)), self._natural(known)]
        need = max(widths[::2], default=0), max(widths[1::2], default=0)
        fits = sum(need) + gap <= self.width() - 2 * PAD
        across = 2 if not narrow or (fits and sized and expected > 1) else 1
        grid.setHorizontalSpacing(gap)
        grid.setVerticalSpacing(1 if narrow else 4)
        grid.setColumnStretch(0, int(at != 0))  # a lone chip: the note gets all the rest
        grid.setColumnStretch(1, across - 1)
        if at == 0:  # beside it, or under it where a narrow tip has no room
            taken = {0, 1}
            grid.addWidget(note, int(narrow), across - 1)
        else:  # the first row, up to the known chip
            span = 1 if at == 1 and across == 2 else across
            taken = set(range(span)) | {at}
            column = max(need[0], (self.width() - 2 * PAD - gap) // 2)
            note.ensurePolished()
            text = note.fontMetrics().horizontalAdvance(note.text())
            if span < across and column < text <= column + gap:
                span = across  # a few px into the gap beats wrapping, which would add a line
            grid.addWidget(note, 0, 0, 1, span)
        if known is not None:
            grid.addWidget(known, at // across, at % across)
        free = iter(spares)
        for i in range(expected):
            if i not in taken:
                grid.addWidget(next(free), i // across, i % across)
        for spare in spares:
            spare.setVisible(grid.indexOf(spare) >= 0)
        # a wide chip to come pushes the second column right, as it will when it lands
        for column, width in enumerate(need):
            grid.setColumnMinimumWidth(column, width if fits and across == 2 else 0)

    @staticmethod
    def _natural(chip: QWidget) -> int:
        """The width a chip takes on one line."""
        value, label = chip.findChildren(QLabel)
        value.ensurePolished()
        label.ensurePolished()
        text = label.fontMetrics().horizontalAdvance(label.text())
        return value.sizeHint().width() + chip.layout().spacing() + text + 1

    def _fill_missing(self, missing: tuple[str, ...]) -> None:
        """The count and the first few as short chips; the guide's full wording on hover."""
        block = QWidget()
        lay = QVBoxLayout(block)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        title = _text(f"Missing {len(missing)}", tone="warn")
        title.setWordWrap(False)
        title.ensurePolished()
        more = QPushButton()
        more.setObjectName("moremissing")
        more.setAutoDefault(True)  # Enter presses it, not only Space
        # as tall as the title, so it takes no room whether it shows or not
        more.setStyleSheet(f"QPushButton {{ min-height: 0; padding: 0 4px; color: {WARN}; }}")
        apply_font(more, Role.SMALL)
        more.setFixedHeight(title.sizeHint().height())
        more.clicked.connect(lambda: self._list_missing(more))
        more.hide()  # until the fit has dropped something
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(more)
        lay.addLayout(head)
        self._more_missing, self._missing_all = more, missing
        # one a row: rank order reads top to bottom, and no label has to wrap in half the width
        for line in missing[:MISSING_SHOWN]:
            if chip := _guide_chip(line):
                row = _chip(chip, "warn")
                row.setToolTip("")  # the block's full list shows
            else:  # no short form: the guide's own words
                row = _text(line, tone="warn")
                row.setAccessibleName(line)
            row.setObjectName("missingmod")
            self._missing.append(row)
            lay.addWidget(row)
        block.setToolTip("\n".join(missing))
        block.setAccessibleName(f"Missing {len(missing)}")
        block.setAccessibleDescription("\n".join(missing))
        self.extra_lay.addWidget(block)

    def _list_missing(self, button: QPushButton) -> None:
        """Every missing mod in a popup under `button`: it moves nothing, and Esc closes it."""
        popup = Popup(button, Qt.WindowType.Popup)
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        popup.setAccessibleName("Missing mods")
        lay = QVBoxLayout(popup)
        for line in self._missing_all:
            lay.addWidget(_text(line, tone="warn"))
        self.place_popup(popup, button)
        popup.show()

    def place_popup(self, popup: Popup, button: QPushButton) -> None:
        # between the box's edges, so inside the window too
        x = self.mapToGlobal(QPoint(PAD, 0)).x()
        place_under(popup, button, x, self.width() - 2 * PAD)

    @staticmethod
    def _line(text: str) -> _Wrapped:
        return _text(text, tone="text2")

    @staticmethod
    def _note(text: str) -> _Wrapped:
        lab = _text(text, Role.SMALL, "muted")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return lab

    def _fill_guide(self, ctx: TipContext) -> None:
        if ctx.short:
            self.body.addWidget(_text(ctx.short, tone=ctx.tone))
        if ctx.total:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(8)
            rl.addWidget(_text("Guide", tone="text2"))
            if ctx.total <= 5:
                rl.addWidget(_Pips(ctx.hits, ctx.total))
            rl.addWidget(_text(f"{ctx.hits}/{ctx.total}", tone="text2"))
            rl.addStretch(1)
            row.setAccessibleName(f"Guide: {ctx.hits} of {ctx.total} mods")
            (self.extra_lay if ctx.short else self.body).addWidget(row)
        if ctx.sentence:
            self.extra_lay.addWidget(_text(ctx.sentence, tone=ctx.tone))

    def _fill_actions(self, cell: SlotCell) -> None:
        item_text = cell.view.item_text if cell.known else None
        self.copy_button.setVisible(not cell.ghost)
        self.game_button.setVisible(bool(item_text))
        self.clear_button.setVisible(cell.known and cell.view.source == "captured")
        self._rankable = bool(item_text) and _can_rank(cell.view)
        if item_text:
            self.well.setPlainText(item_text)

    def _toggle_text(self, on: bool) -> None:
        if self._cell is not None:
            self._place(self._cell, self._pinned is self._cell)

    def _replace(self) -> None:
        self._anchored = False  # the doll changed size
        if self._cell is not None and not self.isHidden():
            self._place(self._cell, self._pinned is self._cell)

    # -- frame and placement --------------------------------------------------------------

    def _height(self) -> int:
        lay = self.layout()
        assert lay is not None
        for i in range(self.body.count()):  # a changed row spacing has not reached these yet
            part = self.body.itemAt(i).widget()
            part.updateGeometry()
            if inner := part.layout():
                inner.invalidate()
        self.body.invalidate()
        lay.invalidate()
        lay.activate()
        if lay.hasHeightForWidth():
            return lay.totalHeightForWidth(self.width())
        return lay.sizeHint().height()

    def _set_state(self, pinned: bool) -> None:
        self.close_button.setVisible(pinned)
        self.more.setVisible(not pinned and bool(self.more.text()))
        self.extra.setVisible(pinned and self.extra_lay.count() > 0)
        self.action_row.setVisible(pinned)
        self.best_button.setVisible(pinned and self._rankable)

    def _extra_height(self) -> int:
        """Give the pinned details their full height at this width, and return it."""
        # nested parts are measured before the style and the next event pass reach them
        for w in self.extra.widget().findChildren(QWidget):
            w.ensurePolished()
            w.updateGeometry()
            if inner := w.layout():
                inner.invalidate()
        lay = self.extra_lay
        lay.invalidate()
        width = self.width() - 2 * PAD
        tall = (
            lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        )
        self.extra.setFixedHeight(tall)
        # a bar left from a taller measure narrows the lines, which wrap and keep it there
        self.extra.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.extra.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return tall

    def _end_on_a_line(self) -> None:
        """Shorten the scrolling details so that their bottom edge slices no line of text."""
        inside = self.extra.widget()
        width = self.width() - 2 * PAD - self.extra.verticalScrollBar().sizeHint().width()
        inside.resize(width, self.extra_lay.totalHeightForWidth(width))
        self.extra_lay.activate()
        for part in inside.findChildren(QWidget):
            if inner := part.layout():
                inner.activate()
        lines = []  # (top, bottom) of every line of text in the details
        for lab in inside.findChildren(QLabel):
            if lab.isHidden():
                continue
            top, step = lab.mapTo(inside, QPoint(0, 0)).y(), lab.fontMetrics().lineSpacing()
            count = max(1, lab.height() // step)
            tall = lab.height() / count
            lines += [(top + round(i * tall), top + round((i + 1) * tall)) for i in range(count)]
        edge = self.extra.height()
        while cut := [top for top, bottom in lines if top < edge < bottom]:
            edge = min(cut)
        self.extra.setFixedHeight(edge)

    def _place(self, cell: SlotCell, pinned: bool) -> None:
        """Size the tip to its layout and put it where it never covers its own cell.

        Width and top left corner come from the pinned layout, in every state, so pinning and
        Game text only add things below what is there. Room beside the cell: full width. Else
        above or under it, if the pinned tip (and a readable Game text well) fits there. Else
        narrower, beside it. Details that still do not fit give up missing mods from the end (the
        count and tooltip keep them all), then scroll; the well takes what is left.
        """
        lay = self.layout()
        assert lay is not None
        slot = cell.geometry()
        inner = self._doll.rect().adjusted(M, M, -M, -M)
        beside = max(slot.left() - GAP - inner.left(), inner.right() + 1 - (slot.right() + 1 + GAP))
        above, under = (
            slot.top() - GAP - inner.top(),
            inner.bottom() + 1 - (slot.bottom() + 1 + GAP),
        )
        has_text = cell.known and bool(cell.view.item_text)
        self.well.hide()
        self._set_state(True)
        spot = self._spot if self._anchored else None
        self.setFixedWidth(spot[0] if spot else WIDTH)
        self._columns(1 if self.width() < WIDTH else 2)
        reserve = lay.spacing() + WELL_MIN if has_text else 0
        for w in self._missing:
            w.show()
        top = self._missing[0] if self._missing else None
        if isinstance(top, _Wrapped):
            top.setText(top.accessibleName())
            top.setToolTip("")
        if self._more_missing is not None:
            self._more_missing.hide()
        extra = self._extra_height()
        full = self._height()
        room = inner.height()
        if spot:  # the same item again: it stays put and only grows downwards
            _, side, pos = spot
            bottom = slot.top() - GAP if side == "over" else inner.bottom() + 1
            room = bottom - pos.y()
        elif beside < WIDTH:
            if full + reserve <= max(above, under) or beside < MIN_WIDTH:
                room = max(above, under)
            else:
                self.setFixedWidth(beside)
                self._columns(1)
                reserve = lay.spacing() + WELL_MIN if has_text else 0
                extra = self._extra_height()
                full = self._height()
        for w in reversed(self._missing[1:]):  # the top-ranked one always stays
            if full + reserve <= room:
                break
            w.hide()
            extra = self._extra_height()
            full = self._height()
        if isinstance(top, _Wrapped):
            words = top.accessibleName().split()
            while full + reserve > room and len(words) > 3:
                words.pop()
                top.setText(" ".join(words) + "\u2026")
                top.setToolTip(top.accessibleName())
                extra = self._extra_height()
                full = self._height()
        if (more := self._more_missing) is not None:
            if sum(not w.isHidden() for w in self._missing) < len(self._missing_all):
                total = len(self._missing_all)  # the list it opens shows them all
                more.setText(f"All {total}")
                more.setAccessibleName(f"Show all {total} missing mods")
                more.show()
                self.setTabOrder(self.close_button, more)
                self.setTabOrder(more, self.copy_button)
        if (over := full + reserve - room) > 0 and self.extra_lay.count():
            self.extra.setFixedHeight(max(EXTRA_MIN, extra - over))
            self.extra.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.extra.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
            self._end_on_a_line()
            full = self._height()
        if not spot:
            held = min(full + reserve, room)
            # always the pinned nail: the spot must not depend on whether the cell is pinned yet
            nail = QRect(slot.right() - 10, slot.top() + 5, 6, 6)
            side, pos = place_tip(slot, QSize(self.width(), held), self._doll.rect(), nail, M, GAP)
            self._spot = (self.width(), side, pos)
        if pinned and has_text and self.game_button.isChecked():
            bottom = slot.top() - GAP if side == "over" else inner.bottom() + 1
            left = bottom - pos.y() - full - lay.spacing()
            self.well.setFixedHeight(max(WELL_MIN, min(WELL_MAX, left)))
            self.well.show()
        self._set_state(pinned)
        self.setFixedHeight(self._height())
        self.move(pos)
        self._set_mask()

    def _set_mask(self) -> None:
        if self._rarity not in ("Magic", "Unique"):
            self.clearMask()
            return
        w, h, c = self.width(), self.height(), CUT
        pts = [(c, 0), (w - c, 0), (w, c), (w, h - c), (w - c, h), (c, h), (0, h - c), (0, c)]
        self.setMask(QRegion(QPolygon([QPoint(x, y) for x, y in pts])))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._set_mask()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(GROUND))  # the 3 px dark band
        p.fillRect(r.adjusted(3, 3, -3, -3), QColor(PIT))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        inset = QRectF(r).adjusted(3, 3, -3, -3)
        p.fillPath(frame_path(inset, self._rarity, 1), QColor(_HOT[self._rarity]))


__all__ = ["ItemTip", "TipContext", "place_tip"]
