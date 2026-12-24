"""Loot page (redesign spec §4): the verdict card and what it replaces at the left, the filter
and the checked-item list at the right."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QFocusEvent,
    QFontMetrics,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from poecoach.core.services import (
    CardHistoryRow,
    Glance,
    Method,
    SlotView,
    item_class,
    item_glance,
    item_glance_text,
)
from poecoach.ui.answerview import OTHER_BUILD, can_be_fixed, notes_of
from poecoach.ui.art import symbol_for, symbol_image
from poecoach.ui.card import item_view
from poecoach.ui.character import BlockHead, NamePlate, Stone
from poecoach.ui.ledger import HeroPair
from poecoach.ui.lootlist import (
    ROW_WORDS,
    LootFilter,
    LootList,
    certainty_of,
    fmt_delta,
    old_tip,
    paint_tilde,
    paint_verdict_mark,
    row_key,
)
from poecoach.ui.ornament import FocusVisible, frame_path, paint_focus_ring, stone_edges
from poecoach.ui.prices import worth_text
from poecoach.ui.report import ReportDialog
from poecoach.ui.theme import (
    BLOCK_HI,
    BLOCK_TOP,
    BONE,
    BONE_2,
    CHAOS,
    COLD,
    CRIMSON,
    EMBER,
    ES,
    FIRE,
    I_MAGIC,
    I_NORMAL,
    I_RARE,
    I_UNIQUE,
    IRON,
    LIGHTNING,
    PIT,
    R_MAGIC,
    R_NORMAL,
    R_RARE,
    R_UNIQUE,
    Role,
    apply_font,
)
from poecoach.ui.widgets import set_props, v4_label

READY = True  # the window gives the page a tab only when this is True

SIDE_W, SIDE_W_COMPACT = 372, 356
_INK = {"Normal": I_NORMAL, "Magic": I_MAGIC, "Rare": I_RARE, "Unique": I_UNIQUE}
_LIT = {"Normal": R_NORMAL, "Magic": R_MAGIC, "Rare": R_RARE, "Unique": R_UNIQUE}
_CHIP_COLOURS = {
    "fire": FIRE,
    "cold": COLD,
    "lightning": LIGHTNING,
    "chaos": CHAOS,
    "es": ES,
}
_METHOD_TIPS = {
    Method.POB: ("PoB", "Checked with Path of Building."),
    # only on rows from an older version: every answer now rests on PoB
    Method.ROUGH: ("Rough", "Quick estimate from the item's own lines. Not checked with PoB."),
}
_NOT_SAVED = "Not saved, try again"
_PAD = 11  # a stone's side inset


def _slots_for(row: CardHistoryRow) -> list[str]:
    """Where the item can be worn, the row's own slot first."""
    slots = list(row.candidate_slots) or ([row.slot] if row.slot else [])
    return sorted(slots, key=lambda s: s != row.slot)


def _show(widget: QWidget, rect: QRect) -> None:
    widget.setGeometry(rect)
    widget.show()


def _text(parent: QWidget, role: Role, colour: str = BONE, *, elide: bool = True) -> Any:
    label = v4_label("", role, elide=elide)
    label.setParent(parent)
    _colour(label, colour)
    return label


def _colour(label: QLabel, colour: str) -> None:
    label.setStyleSheet(f"QLabel {{ color: {colour}; background: transparent; }}")


def _tag_width(like: QLabel, text: str) -> int:
    return like.fontMetrics().horizontalAdvance(text) + 12


def _ordered(glance: Glance | None, other: Glance | None) -> list[Any]:
    """The shown chips; stats both items have come first, in the same order on both sides."""
    if glance is None:
        return []
    theirs = {c.label for c in other.shown} if other else set()
    common = sorted(c.label for c in glance.shown if c.label in theirs)
    return sorted(
        glance.shown,
        key=lambda c: (0, common.index(c.label)) if c.label in common else (1, 0),
    )


class _Raised(Stone):
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK_HI))
        stone_edges(p, self.rect())


class _Mark(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.key, self.old = "cant_tell", False

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        paint_verdict_mark(QPainter(self), QRectF(self.rect()), self.key, outline=self.old)


class _Tile(QWidget):
    """An item's silhouette in its rarity frame."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.symbol, self.rarity, self.ink = "unknown", "Normal", I_NORMAL

    def set_item(self, symbol: str, rarity: str, ink: dict[str, str]) -> None:
        self.symbol, self.rarity = symbol, rarity if rarity in ink else "Normal"
        self.ink = ink[self.rarity]
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PIT))
        side = self.width() - 12
        dpr = self.devicePixelRatioF()
        p.drawImage(QPoint(6, 6), symbol_image(self.symbol, side, side, self.ink, dpr))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillPath(frame_path(QRectF(self.rect()), self.rarity, 1), QColor(self.ink))


class _Chips(QWidget):
    """An item's stats in two columns: the number, then its short label."""

    ROW = 21

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.cells = [(_text(self, Role.VALUE, elide=False), _text(self, Role.SMALL, BONE_2))
                      for _ in range(6)]  # fmt: skip
        self.shown: list[tuple[str, str]] = []

    def set_chips(self, chips: list[Any], width: int) -> int:
        """Lay them out `width` wide; returns the height used."""
        self.shown = [(c.value, c.label) for c in chips[: len(self.cells)]]
        col = (width - 12) // 2
        for i, (value, label) in enumerate(self.cells):
            on = i < len(self.shown)
            value.setVisible(on)
            label.setVisible(on)
            if not on:
                continue
            chip = chips[i]
            x, y = (i % 2) * (col + 12), (i // 2) * self.ROW
            value.setText(chip.value)
            _colour(value, _CHIP_COLOURS.get(chip.colour, BONE))
            value.setToolTip(chip.accessible)
            w = value.fontMetrics().horizontalAdvance(chip.value) + 1
            value.setGeometry(x, y, w, self.ROW)
            label.setText(chip.label)
            label.setGeometry(x + w + 5, y, col - w - 5, self.ROW)
        return (len(self.shown) + 1) // 2 * self.ROW


class _Button(FocusVisible, QPushButton):
    # the slot menu borrows the focus: the ring is as it was when the menu closes
    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        if event.reason() == Qt.FocusReason.PopupFocusReason:
            QPushButton.focusInEvent(self, event)
        else:
            super().focusInEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        if event.reason() == Qt.FocusReason.PopupFocusReason:
            QPushButton.focusOutEvent(self, event)
        else:
            super().focusOutEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.focus_visible:
            paint_focus_ring(QPainter(self), QRectF(self.rect()), 0)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


class _DeltaPair(HeroPair):
    """Character's hero showing two changes; a rough one has its "~" set apart."""

    def __init__(self) -> None:
        self._rough: tuple[QWidget, ...] = ()
        super().__init__()

    def set_compact(self, compact: bool) -> None:
        super().set_compact(compact)
        # this one spans the card, edge on edge: the side margins keep the numbers in place
        m = self._lay.contentsMargins()
        self._lay.setContentsMargins(11, m.top(), 12, m.bottom())
        self.line.fit()

    def set_changes(self, row: CardHistoryRow) -> None:
        rough = []
        for cell, pct in ((self.dps, row.dps_pct), (self.ehp, row.ehp_pct)):
            pct = pct if row.verdict else None
            text, colour = fmt_delta(pct, False)
            tip = f"{cell.label} change with this item"
            if pct is None:
                tip = f"No {cell.label} change was worked out for this item"
            cell.lead = 0
            cell.set_value(text, tip, colour)
            if row.method == Method.ROUGH and pct is not None:
                rough.append(cell)
                spoken = fmt_delta(pct, True)[0]
                cell.setAccessibleName(f"{cell.label} {spoken}. {tip}")
        self._rough = tuple(rough)
        if self.dps in rough:  # left-aligned: the number makes room for its "~"
            self.dps.lead = QFontMetrics(self.dps.face).horizontalAdvance("~") + 3
        extras = [(name, *fmt_delta(pct, False)) for name, pct in row.extra_dps]
        self.set_skill(row.main_skill if row.verdict else None, extras)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        for cell in self._rough:
            p.setFont(cell.face)
            x = cell.x() + cell.lead
            if cell is self.ehp:
                x = cell.x() + cell.width() - p.fontMetrics().horizontalAdvance(cell.value)
            paint_tilde(p, x, cell.y(), cell.value_height)


class LootPage(QWidget):
    data_stale = Signal()  # the page wrote something (mark_equipped): re-read the page data
    check_requested = Signal(str)  # an item text to check once more, on the card

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self.compact = False
        self.data: Any = None
        self.row: CardHistoryRow | None = None  # the item in the card
        self.slot_menu: QMenu | None = None
        self.report: ReportDialog | None = None
        self._asked: tuple[CardHistoryRow, int | None] | None = None  # the menu's item
        self._gen: int | None = None  # PageData.pair_gen of the list `row` is from
        self._slots: dict[str, SlotView] = {}
        self._replace: str | None = None  # the slot "Replace" would write
        self._note: tuple[str, str, int | None] | None = None  # text, tooltip, row id
        self._paired = True
        self._build()
        self.list.current_changed.connect(self._on_current)
        self.filter.changed.connect(self.list.set_filter)
        self._apply_sizes()
        self.refresh()

    # -- construction ---------------------------------------------------------------------------

    def _build(self) -> None:
        page = QHBoxLayout(self)
        page.setContentsMargins(8, 8, 8, 8)
        page.setSpacing(4)

        self.side = QWidget()
        left = QVBoxLayout(self.side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        self.plate = NamePlate()  # a prompt only: the pair is picked on Character
        self.plate.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plate.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._build_card()
        self._build_worn()
        self._build_foot()
        self._build_empty()
        for w in (self.plate, self.card, self.worn, self.foot, self.empty, self.blank):
            left.addWidget(w, 1 if w is self.blank else 0)
        self._left_end = left.count()
        left.addStretch(0)
        page.addWidget(self.side)

        self.main = QWidget()
        right = QVBoxLayout(self.main)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        bar = Stone()
        bar.setFixedHeight(44)
        bar.body.setContentsMargins(7, 8, 7, 8)
        self.filter = LootFilter()
        bar.body.addWidget(self.filter)
        self.list = LootList()
        right.addWidget(bar)
        right.addWidget(self.list, 1)
        page.addWidget(self.main, 1)
        page.addStretch(0)  # keeps the plate at the left when the list is hidden

        chain = [
            self.wear,
            self.again,
            self.wrong,
            self.trade,
            *self.filter.buttons.values(),
            self.list.view,
        ]
        for a, b in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(a, b)

    def _build_card(self) -> None:
        self.card = card = _Raised()
        self.mark = _Mark(card)
        self.word = _text(card, Role.NAME)
        self.wrong = _Button("Wrong?", card)
        set_props(self.wrong, link=True)
        self.wrong.setToolTip("Report a wrong answer")
        self.wrong.setAccessibleName("Report a wrong answer")
        self.wrong.clicked.connect(self._on_wrong)
        self.again = _Button("Check again", card)
        self.again.setProperty("compact", True)
        self.again.setToolTip("What was missing may be there now")
        apply_font(self.again, Role.BUTTON)
        self.again.clicked.connect(self._on_again)
        self.tile = _Tile(card)
        self.name = _text(card, Role.TIP_NAME)
        self.sub = _text(card, Role.LABEL, BONE_2)
        self.tag_row = QWidget(card)
        self.tags: list[QLabel] = []
        self.hero = _DeltaPair()
        self.hero.setParent(card)
        self.chips = _Chips(card)
        self.more = _text(card, Role.SMALL, BONE_2)
        self.worth = _text(card, Role.LABEL, BONE)
        self.trade = _Button("Search on trade", card)
        self.trade.setProperty("compact", True)
        self.trade.setToolTip("Opens the trade site in your browser")
        apply_font(self.trade, Role.BUTTON)
        self.trade.clicked.connect(self._on_trade)

    def _build_worn(self) -> None:
        self.worn = worn = Stone()
        worn.setAccessibleName("The item it replaces")
        self.worn_head = BlockHead("Replaces")
        self.worn_head.setParent(worn)
        self.worn_tile = _Tile(worn)
        self.worn_name = _text(worn, Role.HEADING)
        self.worn_sub = _text(worn, Role.LABEL, BONE_2)
        self.worn_none = _text(worn, Role.LABEL, BONE_2)
        self.worn_chips = _Chips(worn)

    def _build_foot(self) -> None:
        self.foot = Stone()
        self.wear = _Button("I'm wearing this", self.foot)
        self.wear.setProperty("primary", True)
        apply_font(self.wear, Role.BUTTON)
        # no focus border from the app sheet: the ring is painted, for the keyboard only
        self.wear.setStyleSheet(
            "QPushButton { padding: 0 12px; min-height: 0; }"
            f"QPushButton:focus {{ border: 1px solid {CRIMSON}; }}"
            f"QPushButton:hover {{ border-color: {EMBER}; }}"
        )
        self.wear.clicked.connect(self._on_wear)
        self.note = _text(self.foot, Role.SMALL, BONE_2)
        self.method = _text(self.foot, Role.SMALL, BONE_2, elide=False)

    def _build_empty(self) -> None:
        self.empty = _Raised()
        lay = self.empty.body
        self.empty_count = v4_label("0", Role.HERO)
        lay.addWidget(self.empty_count)
        lay.addSpacing(-10)  # the digit's own line has room to spare below it
        lay.addWidget(v4_label("items checked", Role.LABEL, "text2"))
        lay.addSpacing(10)
        self.empty_hint = v4_label("", Role.LABEL, "text2", elide=True)  # a refused write
        lay.addWidget(self.empty_hint)
        lay.addStretch(1)
        self.blank = Stone()

    # -- interface the window uses --------------------------------------------------------------

    def refresh(self) -> None:
        """Re-render from the cached page data and the worn gear; never re-reads page data."""
        self.data = self._services.page_data()
        state = self._services.pair_state()
        self._paired = state.status not in ("none_active", "none_saved")
        if state.status == "none_saved":
            self.plate.set_prompt("No character yet", "Choose one on the Character tab")
        elif not self._paired:
            self.plate.set_prompt("Choose a pair", "On the Character tab")
        cards = self.data.cards if self._paired else ()
        self._slots = self._read_slots() if cards else {}
        self.list.set_rows(cards, datetime.now().astimezone())
        self.filter.set_rows(cards)

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        self._apply_sizes()
        self._render()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()  # ages count from now, and gear may have changed elsewhere

    # -- rendering ------------------------------------------------------------------------------

    def _apply_sizes(self) -> None:
        c = self.compact
        self.side.setFixedWidth(SIDE_W_COMPACT if c else SIDE_W)
        self.card.setFixedHeight(309 if c else 384)
        self.worn.setFixedHeight(220 if c else 262)
        self.foot.setFixedHeight(43 if c else 46)
        self.empty.setFixedHeight(150)
        self.hero.set_compact(c)
        self.filter.set_compact(c)
        self.list.set_compact(c)

    def _read_slots(self) -> dict[str, SlotView]:
        return {v.slot: v for v in self._services.character_slots()}

    def _label(self, slot: str) -> str:
        view = self._slots.get(slot)
        return view.label if view else slot

    def _on_current(self, row: CardHistoryRow | None) -> None:
        if self.slot_menu is not None:
            self.slot_menu.close()  # it was opened for the item that was in the card
        self.row = row
        self._gen = None if row is None else self.data.pair_gen  # of the rows on screen
        if self._note and self._note[2] != (row.id if row else None):
            self._note = None
        self._render()

    def _render(self) -> None:
        row = self.row
        self.plate.setVisible(not self._paired)
        self.main.setVisible(self._paired)
        for w in (self.card, self.worn, self.foot):
            w.setVisible(self._paired and row is not None)
        for w in (self.empty, self.blank):
            w.setVisible(self._paired and row is None)
        self.layout().activate()
        if row is None:
            text, tip = self._note[:2] if self._note else ("", "")
            self.empty_hint.setVisible(bool(text))
            self.empty_hint.setText(text)
            self.empty_hint.setToolTip(tip)
            return
        width = SIDE_W_COMPACT if self.compact else SIDE_W
        self._render_card(row, width)
        self._render_worn(row, width)
        self._render_foot(row, width)

    def _render_card(self, row: CardHistoryRow, width: int) -> None:
        c = self.compact
        verdict = row.verdict
        key = row_key(row) if verdict else "cant_tell"
        text, colour = ROW_WORDS[key]
        word = " · ".join(filter(None, (text, certainty_of(row))))
        self.card.setAccessibleName(f"Verdict: {word}")
        self.mark.key, self.mark.old = key, bool(old_tip(row))
        self.mark.setGeometry(_PAD, 19, 16, 16)
        self.mark.update()
        x = _PAD + 24
        self.word.setText(word)
        _colour(self.word, colour)
        tips = (verdict.reason, old_tip(row)) if verdict else ("No stored verdict for this item",)
        self.word.setToolTip("\n".join(filter(None, tips)))
        w = self.wrong.sizeHint().width()
        answer = verdict.answer if verdict else None
        self.wrong.setVisible(answer is not None)
        self.wrong.setGeometry(width - _PAD - w, 14, w, 26)
        stuck = verdict is None or (answer is not None and can_be_fixed(answer))
        self.again.setVisible(stuck and bool(row.item_text))
        if not self.again.isHidden():
            wide = self.again.sizeHint().width()
            self.again.setGeometry(width - _PAD - w - 8 - wide, 15, wide, 24)
            w += 8 + wide
        self.word.setGeometry(x, 7, width - x - _PAD - w - 6, 40)

        rarity = (row.rarity or "").title()
        side, top = (88, 51) if c else (128, 54)
        view = SlotView(slot=row.slot or "", label="", item_text=row.item_text)
        self.tile.set_item(symbol_for(row.slot or "", item_class(view)), rarity, _LIT)
        self.tile.setGeometry(_PAD, top, side, side)

        x = _PAD + side + 14
        room = width - x - _PAD
        y = top + side // 2 - 21
        self.name.setText(row.item_name)
        self.name.setToolTip(row.item_name)
        _colour(self.name, _LIT.get(rarity, R_NORMAL))
        self.name.setGeometry(x, y, room, 24)
        label = self._label(row.slot) if row.slot else ""
        self.sub.setText(" · ".join(t for t in (label, rarity) if t))
        self.sub.setGeometry(x, y + 24, room, 18)
        notes: tuple[str, ...] = ()
        if verdict:  # an older check has its own badges
            view = item_view(verdict, name=row.item_name)
            notes = tuple(notes_of(view)) if verdict.answer else verdict.chips
        self._render_tags(notes, x, y + 42 + (2 if c else 5), room)

        self.hero.set_changes(row)
        y = top + side + (5 if c else 7)
        _show(self.hero, QRect(0, y, width, self.hero.height()))

        glance = item_glance_text(row.item_text)
        y += self.hero.height() + (4 if c else 7)
        worn = self._worn_glance(row)
        chips = _ordered(glance, worn[1] if worn else None)
        used = self.chips.set_chips(chips, width - 2 * _PAD)
        self.chips.setGeometry(_PAD, y, width - 2 * _PAD, used)
        more = glance.more if glance else 0
        self.more.setVisible(more > 0)
        self.more.setText(f"+{more} more")
        self.more.setToolTip(f"{more} more stats on this item")
        self.more.setGeometry(_PAD, y + used + 1, width - 2 * _PAD, 18)

        price, tip = worth_text(verdict.worth if verdict else None)
        w = self.trade.sizeHint().width()
        y = self.card.height() - 32
        self.trade.setGeometry(width - _PAD - w, y, w, 24)
        self.trade.setVisible(bool(row.item_text))
        self.worth.setText(price)
        self.worth.setToolTip(tip)
        self.worth.setGeometry(_PAD, y, width - 2 * _PAD - w - 8, 24)

    def _render_tags(self, chips: tuple[str, ...], x: int, y: int, room: int) -> None:
        for tag in self.tags:
            tag.hide()
            tag.deleteLater()
        self.tags = []
        self.tag_row.setVisible(bool(chips))
        self.tag_row.setGeometry(x, y, room, 20)
        self.tag_row.setAccessibleName(", ".join(chips))

        def make(text: str) -> tuple[QLabel, int]:
            tag = v4_label(text, Role.SMALL)
            tag.setParent(self.tag_row)
            tag.setIndent(0)  # with a border Qt adds one, and the text loses its end
            tag.setStyleSheet(
                f"QLabel {{ background: {BLOCK_TOP}; border: 1px solid {IRON};"
                f" color: {BONE}; padding: 0 5px; }}"
            )
            return tag, _tag_width(tag, text)

        def place(tag: QLabel, at: int, w: int) -> None:
            tag.setGeometry(at, 0, min(w, room - at), 20)
            tag.show()
            self.tags.append(tag)

        at = 0
        for i, text in enumerate(chips):
            tag, w = make(text)
            rest = len(chips) - i - 1
            keep = 4 + _tag_width(tag, f"+{rest}") if rest else 0
            if at + w + keep > room:
                tag.hide()
                tag.deleteLater()
                plus, w = make(f"+{rest + 1}")
                plus.setToolTip("\n".join(chips[i:]))
                place(plus, at, w)
                return
            place(tag, at, w)
            at += w + 4

    def _worn_glance(self, row: CardHistoryRow) -> tuple[SlotView, Glance] | None:
        """The worn item's stats, only while it is still the one the check compared with."""
        ref = row.verdict.compared_to if row.verdict else None
        view = self._slots.get(ref.slot) if ref else None
        if view is None or view.name != ref.name:
            return None
        glance = item_glance(view)
        return (view, glance) if glance else None

    def _render_worn(self, row: CardHistoryRow, width: int) -> None:
        self.worn_head.setGeometry(_PAD, 7, width - 2 * _PAD, 26)
        ref = row.verdict.compared_to if row.verdict else None
        view = self._slots.get(ref.slot) if ref else None
        gone = ref is not None and (view is None or view.name != ref.name)
        self.worn_head.title.setText("Compared with" if gone else "Replaces")
        self.worn.setAccessibleName(f"The item it {'was compared with' if gone else 'replaces'}")
        for w in (self.worn_tile, self.worn_name, self.worn_sub):
            w.setVisible(ref is not None)
        self.worn_none.setVisible(ref is None)
        self.worn_chips.setVisible(ref is not None)
        if ref is None:
            known = row.verdict is not None
            self.worn_none.setText("Nothing worn in this slot" if known else "–")
            self.worn_none.setToolTip("" if known else "No stored verdict for this item")
            self.worn_none.setGeometry(_PAD, 37, width - 2 * _PAD, 20)
            return
        side = 48 if self.compact else 64
        current = self._worn_glance(row)
        rarity = ref.rarity.title()
        view = current[0] if current else SlotView(slot=ref.slot, label="")
        self.worn_tile.set_item(symbol_for(ref.slot, item_class(view)), rarity, _INK)
        self.worn_tile.setGeometry(_PAD, 37, side, side)
        x = _PAD + side + 14
        y = 37 + side // 2 - 20
        self.worn_name.setText(ref.name)
        self.worn_name.setToolTip(ref.name)
        self.worn_name.setGeometry(x, y, width - x - _PAD, 22)
        where = self._label(ref.slot)
        if gone:  # or it reads as still worn
            where = f"Was in {where}"
        self.worn_sub.setText(" · ".join(t for t in (where, rarity) if t))
        self.worn_sub.setGeometry(x, y + 22, width - x - _PAD, 18)
        chips = _ordered(current[1], item_glance_text(row.item_text)) if current else []
        used = self.worn_chips.set_chips(chips, width - 2 * _PAD)
        self.worn_chips.setGeometry(_PAD, 37 + side + 8, width - 2 * _PAD, used)

    def _render_foot(self, row: CardHistoryRow, width: int) -> None:
        word, tip = _METHOD_TIPS[row.method]
        if row.method == Method.ROUGH and row.verdict and row.verdict.answer:
            word, tip = "", ""  # no numbers at all: the word on the card says it
        self.method.setText(word)
        self.method.setToolTip(tip)
        self.method.setAccessibleName(f"{word}. {tip}" if word else "")
        method_w = self.method.sizeHint().width()

        slots = _slots_for(row)
        usable = bool(slots and row.item_text)
        match = self._services.worn_match(row.item_text) if usable else None
        self._replace = match.slot if match and match.kind == "changed" else None
        usable = match is not None and match.kind != "exact"  # exact: it is already on
        if self._replace:
            text = f"Update {self._label(self._replace)}"
            tip = f"Use this copy as your worn {self._label(self._replace)}"
        else:
            text = "I'm wearing this…" if len(slots) > 1 else "I'm wearing this"
            tip = (
                f"Record this as your worn {self._label(slots[0])}"
                if len(slots) == 1
                else "Record this as worn. Choose the slot"
            )
        self.wear.setText(text)
        self.wear.setToolTip(tip)
        self.wear.setAccessibleName(f"{text}. {tip}")
        if not usable and self.wear.hasFocus():  # or Qt moves it as if by Tab, with a ring
            self.list.view.setFocus(Qt.FocusReason.OtherFocusReason)
        self.wear.setVisible(usable)

        note, note_tip = "", ""
        if self._note:
            note, note_tip = self._note[:2]
        elif self._replace:
            note = "Same item, new stats"
            note_tip = (
                f"This looks like a changed version of your worn "
                f"{self._label(self._replace)}. Replace?"
            )
        elif match and match.kind == "exact":  # why there is no button, and where to undo it
            held = self._label(match.slot)
            note = f"Worn: {held}"
            note_tip = (
                f"This item is your worn {held}. Clear it on Character, "
                "or change it in PoB if it comes from your PoB save."
            )

        x = _PAD
        if usable:
            w = self.wear.sizeHint().width()
            x += w + 8
        # a note too long to sit beside the button takes a line above it: the foot grows upwards,
        # so the button stays under the pointer, and the worn block gives up the room
        over = usable and self.note.fontMetrics().horizontalAdvance(note) > (
            width - x - method_w - _PAD - 8
        )
        extra = 18 if over else 0
        base = 43 if self.compact else 46
        self.worn.setFixedHeight((220 if self.compact else 262) - extra)
        self.foot.setFixedHeight(base + extra)
        y = (base - 28) // 2 + extra
        self.method.setGeometry(width - _PAD - method_w, y, method_w, 28)
        if usable:
            self.wear.setGeometry(_PAD, y, w, 28)
        self.note.setText(note)
        self.note.setToolTip(note_tip)
        if over:
            self.note.setGeometry(_PAD, y - 20, width - 2 * _PAD, 18)
        else:
            self.note.setGeometry(x, y, width - x - method_w - _PAD - 8, 28)

    def _on_again(self) -> None:
        if self.row is not None and self.row.item_text:
            self.check_requested.emit(self.row.item_text)

    def _on_wrong(self) -> None:
        if self.row is None:
            return
        if self.report is not None:
            self.report.deleteLater()
        self.report = ReportDialog(self._services, self.row, self._gen, self)
        self.report.show()

    def _on_trade(self) -> None:
        if self.row and (url := self._services.trade_url(self.row.item_text)):
            QDesktopServices.openUrl(QUrl(url))

    # -- "I'm wearing this" ---------------------------------------------------------------------

    def _on_wear(self) -> None:
        row, gen = self.row, self._gen
        if row is None:
            return
        slots = _slots_for(row)
        if self._replace:
            self._write(row, gen, self._replace, replace=True)
        elif len(slots) == 1:
            self._write(row, gen, slots[0])
        else:
            menu = self.slot_menu = QMenu(self)
            menu.setAccessibleName("Slot")
            for slot in slots:
                view = self._slots.get(slot)
                known = view is not None and view.source != "unknown"
                worn = (view and view.name) or ("Empty" if known else "Not known")
                menu.addAction(f"{self._label(slot)} · {worn}").setData(slot)
            self._asked = row, gen
            # a bound method: a closure over self would let the menu own the page
            menu.triggered.connect(self._on_slot)
            menu.aboutToHide.connect(self._menu_closed)
            menu.popup(self.wear.mapToGlobal(QPoint(0, self.wear.height())))
            menu.setActiveAction(menu.actions()[0])

    def _on_slot(self, action: QAction) -> None:
        if self._asked:
            self._write(*self._asked, action.data())

    def _menu_closed(self) -> None:
        if self.slot_menu is not None:
            self.slot_menu.deleteLater()
            self.slot_menu = None

    def _write(
        self, row: CardHistoryRow, gen: int | None, slot: str, *, replace: bool = False
    ) -> None:
        """Record the item that was in the card when the button was pressed, and no other."""
        if self.row is None or self.row.item_text != row.item_text:
            return
        self._slots = self._read_slots()
        # the worn gear moved since the button was drawn: show the new question, write nothing
        match = self._services.worn_match(row.item_text)
        changed = match.slot if match.kind == "changed" else None
        if match.kind == "exact" or changed != (slot if replace else None):
            self._render()
            return
        write = self._services.confirm_worn_replacement if replace else self._services.mark_equipped
        try:
            write(slot, row.item_text, pair_gen=gen)
        except sqlite3.OperationalError:  # another process holds the database
            self._note = (_NOT_SAVED, _NOT_SAVED, row.id)
            self._render()
            return
        except ValueError as e:  # another pair's card, another character, unknown slot
            if getattr(e, "code", "") == "stale_card":
                text = OTHER_BUILD
                self.refresh()
            else:
                text = str(e)
            self._note = (text, text, self.row.id if self.row else None)
            self._render()
            return
        said = (
            f"Replaced your worn {self._label(slot)}."
            if replace
            else f"{self._label(slot)} noted. Your next PoB2 save replaces this."
        )
        self._note = ("Saved", said, row.id)
        self._slots = self._read_slots()
        self._render()
        self.data_stale.emit()
