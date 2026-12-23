"""The Loot page's filter segment and checked-item list (redesign spec 4.1, 4.2).

Widgets only: they take history rows and a `now`, and emit signals. No services calls, no timer.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from PySide6.QtCore import QEvent, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QHelpEvent,
    QIcon,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QListView,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.models import Lead, Outcome
from poecoach.core.services import CardHistoryRow, Method, SlotView, item_class
from poecoach.ui.answerview import ANSWERS, pct_text, whole
from poecoach.ui.art import symbol_for, symbol_image
from poecoach.ui.character import Stone
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.theme import (
    BAD,
    BLOCK_HI,
    BONE,
    BONE_2,
    BONE_3,
    EMBER,
    GOOD,
    I_MAGIC,
    I_NORMAL,
    I_RARE,
    I_UNIQUE,
    IRON,
    IRON_DIM,
    PIT,
    R_MAGIC,
    R_NORMAL,
    R_RARE,
    R_UNIQUE,
    Role,
    apply_font,
    font,
)
from poecoach.ui.widgets import v4_label

MAX_ROWS = 50
DASH = "–"

# What a row says: the build's outcome, or the guide's lead over it. key -> (word, colour)
ROW_WORDS = {str(o): (word, colour) for o, (_, word, _, colour) in ANSWERS.items()} | {
    str(Lead.GUIDE_PICK): ("Guide pick", BONE),
    str(Lead.GUIDE_KEEP): ("Keep your guide pick", BONE),
}
# the same for a check from before there were answers, by its kind
_OLD = {
    "upgrade": "better",
    "skip": "worse",
    "sidegrade": "trade_off",
    "fix_resists": "trade_off",
    "later": "not_yet",
    "guide_pick": "guide_pick",
    "unknown": "cant_tell",
}
OLD_TIP = "Checked by an older version. Copy it again for a new answer."
NO_ANSWER_TIP = "Not checked. Copy it again for an answer."

# key, word, the row keys it counts (the first one gives the mark); "Can't tell" is only under All
FILTERS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("all", "All", ()),
    ("better", "Better", ("better",)),
    ("guide_pick", "Guide pick", ("guide_pick", "guide_keep")),
    ("trade_off", "Trade-off", ("trade_off",)),
    ("same", "Same", ("same",)),
    ("not_yet", "Not yet", ("not_yet",)),
    ("worse", "Worse", ("worse",)),
)
_KEYS = {key: keys for key, _, keys in FILTERS}
_INK = {"normal": I_NORMAL, "magic": I_MAGIC, "rare": I_RARE, "unique": I_UNIQUE}
_LIT = {"normal": R_NORMAL, "magic": R_MAGIC, "rare": R_RARE, "unique": R_UNIQUE}

# corners in a 16 x 16 box
_UP = ((8, 2), (15, 14), (1, 14))
_DOWN = ((1, 2), (15, 2), (8, 14))
_DIAMOND = ((8, 1), (15, 8), (8, 15), (1, 8))
_STAR = ((8, 0), (10, 6), (16, 8), (10, 10), (8, 16), (6, 10), (0, 8), (6, 6))
_HOURGLASS = ((2, 1), (14, 1), (14, 3), (9, 8), (14, 13), (14, 15))
_HOURGLASS += ((2, 15), (2, 13), (7, 8), (2, 3))
_BARS = (((1, 4), (15, 4), (15, 7), (1, 7)), ((1, 10), (15, 10), (15, 13), (1, 13)))
_MARKS = {
    "better": (_UP,),
    "guide_pick": (_STAR,),
    "guide_keep": (_STAR,),
    "trade_off": (_DIAMOND,),
    "same": _BARS,
    "not_yet": (_HOURGLASS,),
    "worse": (_DOWN,),
}

# row columns (x, width)
_MARK_X = 10
_ICON_X, _ICON = 36, 34
_NAME_X, _NAME_W = 80, 220
_DPS_X, _EHP_X, _DELTA_W = 310, 400, 80
_AGE_W, _RIGHT = 40, 11


def row_key(row: CardHistoryRow) -> str:
    """Its ROW_WORDS key."""
    a = row.verdict.answer if row.verdict else None
    if a is None:
        return _OLD[str(row.kind)]
    return str(a.outcome if a.lead is Lead.BUILD else a.lead)


def old_tip(row: CardHistoryRow) -> str:
    """Why a row has no answer of its own; empty for one that has."""
    if row.verdict and row.verdict.answer:
        return ""
    return NO_ANSWER_TIP if row_key(row) == Outcome.CANT_TELL else OLD_TIP


def certainty_of(row: CardHistoryRow) -> str:
    """ "Likely" or "Sure" when the build's own answer leads, else empty."""
    a = row.verdict.answer if row.verdict else None
    if a is None or a.lead is not Lead.BUILD or a.certainty is None:
        return ""
    return str(a.certainty).capitalize()


def paint_verdict_mark(
    painter: QPainter, rect: QRectF, key: str, colour: str | None = None, *, outline: bool = False
) -> None:
    """The 16 x 16 shape of a ROW_WORDS key at the centre of `rect`; `outline` for an old row."""
    at = rect.center() - QPointF(8, 8)
    path = QPainterPath()
    for shape in _MARKS.get(key, ()):
        path.addPolygon(QPolygonF([at + QPointF(x, y) for x, y in shape]))
        path.closeSubpath()
    if key == Outcome.CANT_TELL:
        path.addText(at + QPointF(4, 14), font(Role.HEADING), "?")
    ink = QColor(colour or ROW_WORDS[key][1])
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if outline:
        painter.strokePath(path, QPen(ink, 1.5))
    else:
        painter.fillPath(path, ink)
    painter.restore()


def fmt_delta(pct: float | None, rough: bool) -> tuple[str, str]:
    """A DPS/EHP change as (text, colour): "+4%", "~−11%", "0%" or the dash for unknown."""
    if pct is None:
        return DASH, BONE_2
    n = whole(pct)
    colour = GOOD if n > 0 else BAD if n < 0 else BONE_2
    return ("~" if rough else "") + pct_text(pct), colour


def skill_tip(row: CardHistoryRow) -> str:
    """ "Ice Shot −2% · Snipe −3%": each skill's own change, never a sum."""
    rough = row.method == Method.ROUGH
    skills = ((row.main_skill, row.dps_pct), *row.extra_dps)
    return " · ".join(f"{name} {fmt_delta(pct, rough)[0]}" for name, pct in skills)


def fmt_age(at: str, now: datetime) -> tuple[str, str]:
    """(short age, full local date and time) of an ISO stamp; `now` must carry a zone."""
    try:
        then = datetime.fromisoformat(at).astimezone()
    except ValueError:
        return DASH, "Time not recorded"
    mins = max(0, int((now - then).total_seconds())) // 60
    if mins < 1:
        short = "now"
    elif mins < 60:
        short = f"{mins}m"
    elif mins < 24 * 60:
        short = f"{mins // 60}h"
    else:
        short = f"{mins // (24 * 60)}d"
    return short, f"{then.day} {then:%b %Y, %H:%M}"


def paint_tilde(painter: QPainter, number_x: float, top: float, height: float) -> None:
    """The rough estimate's "~", apart from the number so it cannot run into a minus sign:
    it ends 3 px left of `number_x`, in the painter's font."""
    width = painter.fontMetrics().horizontalAdvance("~")
    painter.setPen(QColor(BONE_2))
    painter.drawText(
        QRectF(number_x - 3 - width, top, width, height), Qt.AlignmentFlag.AlignVCenter, "~"
    )


def _mark_icon(key: str) -> QIcon:
    icon = QIcon()
    # Qt's own greying leaves a mark brighter than its disabled word
    for mode, colour in ((QIcon.Mode.Normal, None), (QIcon.Mode.Disabled, BONE_3)):
        pix = QPixmap(38, 32)  # 19 x 16: the mark, then 3 px of air before the word
        pix.setDevicePixelRatio(2)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        paint_verdict_mark(p, QRectF(0, 0, 16, 16), key, colour)
        p.end()
        icon.addPixmap(pix, mode)
    return icon


class _Segment(FocusVisible, QPushButton):
    """One choice of the group. The chosen look comes from the app's `seg` style."""

    step = Signal(int)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        move = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if move:
            self.step.emit(move)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        # painted: the app's :checked border outranks its :focus one
        if self.focus_visible:
            p = QPainter(self)
            paint_focus_ring(p, QRectF(self.rect()), 0)


class LootFilter(QWidget):
    """The FILTERS, each with its count."""

    changed = Signal(str)  # a FILTERS key

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("Show")
        self._current = "all"
        self._rows: list[str] = []  # row_key of each
        self._compact = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        group = QButtonGroup(self)
        self.buttons: dict[str, _Segment] = {}
        for key, _, keys in FILTERS:
            b = _Segment()
            b.setCheckable(True)
            b.setAutoExclusive(True)  # also what makes its accessible role "radio"
            b.setProperty("seg", True)
            apply_font(b, Role.BUTTON)
            # the padding gives the focus border's extra pixel back
            b.setStyleSheet(
                "QPushButton { padding: 0 5px; min-height: 0; }"
                "QPushButton:focus { padding: 0 4px; }"
                f"QPushButton:disabled {{ color: {BONE_3}; border-color: {IRON_DIM}; }}"
            )
            b.setFixedHeight(28)
            if keys:
                b.setIcon(_mark_icon(keys[0]))
                b.setIconSize(QSize(19, 16))
            b.clicked.connect(lambda _=False, key=key: self._choose(key))
            b.step.connect(lambda move, key=key: self._step(key, move))
            group.addButton(b)
            lay.addWidget(b)
            self.buttons[key] = b
        self.buttons["all"].setChecked(True)
        self.set_compact(False)

    def current(self) -> str:
        return self._current

    def set_compact(self, compact: bool) -> None:
        """Compact has no room for every count: only All keeps its own, the rest say it on hover."""
        self._compact = compact
        self.setFixedWidth(568 if compact else 680)
        self.buttons["all"].setFixedWidth(50 if compact else 60)
        self._write()

    def set_rows(self, rows: Sequence[CardHistoryRow]) -> None:
        """Recount. A chosen filter that has emptied falls back to All."""
        self._rows = [row_key(r) for r in rows[:MAX_ROWS]]
        self._write()

    def _write(self) -> None:
        for key, word, keys in FILTERS:
            n = sum(1 for r in self._rows if not keys or r in keys)
            b = self.buttons[key]
            whole_text = f"{word} {n}"
            short = self._compact and key != "all"
            b.setText(word if short else whole_text)
            b.setToolTip(whole_text if short else "")
            b.setAccessibleName(f"{'About the same' if key == 'same' else word}: {n}")
            b.setEnabled(key == "all" or n > 0)
        if not self.buttons[self._current].isEnabled():
            self._choose("all")
        self._focus_policies()

    def _choose(self, key: str) -> None:
        self.buttons[key].setChecked(True)
        if key != self._current:
            self._current = key
            self._focus_policies()
            self.changed.emit(key)

    def _step(self, key: str, move: int) -> None:
        keys = [k for k, b in self.buttons.items() if b.isEnabled()]
        new = keys[(keys.index(key) + move) % len(keys)]
        self._choose(new)
        self.buttons[new].setFocus(Qt.FocusReason.TabFocusReason)

    def _focus_policies(self) -> None:
        # one tab stop for the group: Tab enters on the chosen button
        for key, b in self.buttons.items():
            chosen = key == self._current
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus if chosen else Qt.FocusPolicy.ClickFocus)


class _Header(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(24)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setFont(font(Role.SMALL))
        p.setPen(QColor(BONE_2))
        for x, word in ((_DPS_X, "DPS"), (_EHP_X, "EHP")):
            cell = QRect(x, 0, _DELTA_W, self.height())
            p.drawText(cell, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, word)


class _RowPainter(QStyledItemDelegate):
    def __init__(self, view: _Rows) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(0, self._view.row_height)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        row = self._view.rows[index.row()]
        r = option.rect
        current = index.row() == self._view.currentIndex().row()
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.translate(r.topLeft())
        w, h = r.width(), r.height()
        if current or hover:
            p.fillRect(0, 0, w, h, QColor(BLOCK_HI))
        p.fillRect(0, 0, w, 1, QColor(IRON_DIM))
        if current:
            p.fillRect(0, 0, 2, h, QColor(EMBER))
        key = row_key(row)
        paint_verdict_mark(p, QRectF(_MARK_X, 0, 16, h), key, outline=bool(old_tip(row)))

        well = QRect(_ICON_X, (h - _ICON) // 2, _ICON, _ICON)
        p.fillRect(well, QColor(PIT))
        rarity = (row.rarity or "").lower()
        ink = (_LIT if current else _INK).get(rarity, R_NORMAL if current else I_NORMAL)
        dpr = p.device().devicePixelRatioF()
        p.drawImage(well.topLeft(), symbol_image(_symbol(row), _ICON, _ICON, ink, dpr))

        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        p.setFont(font(Role.BODY))
        p.setPen(QColor(BONE_2 if key == Outcome.WORSE and not hover else BONE))
        name = p.fontMetrics().elidedText(row.item_name, Qt.TextElideMode.ElideRight, _NAME_W)
        p.drawText(QRect(_NAME_X, 0, _NAME_W, h), left, name)
        p.setFont(font(Role.VALUE))
        for x, pct in ((_DPS_X, row.dps_pct), (_EHP_X, row.ehp_pct)):
            text, colour = fmt_delta(pct, False)
            p.setPen(QColor(colour))
            p.drawText(QRect(x, 0, _DELTA_W, h), right, text)
            if row.method == Method.ROUGH and pct is not None:
                paint_tilde(p, x + _DELTA_W - p.fontMetrics().horizontalAdvance(text), 0, h)
        p.setFont(font(Role.SMALL))
        p.setPen(QColor(BONE_2))
        age = fmt_age(row.at, self._view.now)[0]
        p.drawText(self._view.age_rect(h), right, age)
        p.restore()


def _word(row: CardHistoryRow) -> str:
    return ROW_WORDS[row_key(row)][0]


def _symbol(row: CardHistoryRow) -> str:
    slot = row.slot or ""
    view = SlotView(slot=slot, label=slot, item_text=row.item_text)
    return symbol_for(slot, item_class(view))


class _Rows(FocusVisible, QListView):
    """A plain list view, so keys, wheel, dragging and per-row accessibility are Qt's own."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[CardHistoryRow] = []
        self.now = datetime.now().astimezone()
        self.row_height = 42
        self.setAccessibleName("Checked items")
        self.setModel(QStandardItemModel(self))
        self.setItemDelegate(_RowPainter(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # the 6 px handle: the app's scroll bar is wider and has a track
        self.setStyleSheet(
            "QListView { background: transparent; border: none; outline: 0; }"
            "QScrollBar:vertical { background: transparent; width: 6px; }"
            f"QScrollBar::handle:vertical {{ background: {IRON}; min-width: 0;"
            " min-height: 24px; }"
        )

    def age_rect(self, height: int) -> QRect:
        """The age cell in viewport coordinates, kept clear of the handle when there is one."""
        bar = self.verticalScrollBar()
        # from the stone's edge: its 1 px pad and the handle are already outside the viewport
        right = _RIGHT - 1 + (8 - bar.width() if bar.isVisible() else 0)
        return QRect(self.viewport().width() - right - _AGE_W, 0, _AGE_W, height)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.focus_visible:
            p = QPainter(self.viewport())
            paint_focus_ring(p, QRectF(self.viewport().rect()))

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        super().scrollContentsBy(dx, dy)
        if self.focus_visible:
            self.viewport().update()  # or the ring scrolls away with the pixels

    def viewportEvent(self, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            text = self.tip_at(event.pos().x(), event.pos().y())
            if text:
                QToolTip.showText(event.globalPos(), text, self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def tip_at(self, x: int, y: int) -> str:
        index = self.indexAt(QPointF(x, y).toPoint())
        if not index.isValid():
            return ""
        row = self.rows[index.row()]
        if x < _ICON_X:
            return old_tip(row) or " · ".join(filter(None, (_word(row), certainty_of(row))))
        if _NAME_X <= x < _NAME_X + _NAME_W:
            return row.item_name
        if row.main_skill and _DPS_X <= x < _DPS_X + _DELTA_W:
            return skill_tip(row)
        for left, pct, what in ((_DPS_X, row.dps_pct, "DPS"), (_EHP_X, row.ehp_pct, "EHP")):
            if left <= x < left + _DELTA_W and pct is None:
                return f"No {what} change was worked out for this item"
        if x >= self.age_rect(0).x():
            return fmt_age(row.at, self.now)[1]
        return ""


def _empty_prompt() -> QWidget:
    """What a list with nothing in it asks for, in its middle."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.addStretch(1)
    words = (("Ctrl+C", Role.HERO, None), ("on an item in game", Role.BODY, "text2"))
    for text, role, tone in words:
        lay.addWidget(v4_label(text, role, tone), 0, Qt.AlignmentFlag.AlignHCenter)
    lay.addStretch(1)
    return box


class LootList(Stone):
    """The checked items, newest first, narrowed by `set_filter`."""

    current_changed = Signal(object)  # CardHistoryRow, or None when nothing is shown

    def __init__(self) -> None:
        super().__init__()
        self.body.setContentsMargins(1, 1, 1, 1)
        self.header = _Header()
        self.view = _Rows()
        self.body.addWidget(self.header)
        self.body.addWidget(self.view, 1)
        self.prompt = _empty_prompt()
        self.body.addWidget(self.prompt, 1)
        self.header.hide()
        self.prompt.hide()
        self._all: list[CardHistoryRow] = []
        self._filter = "all"
        self._loading = False
        self.view.selectionModel().currentChanged.connect(self._moved)

    def current(self) -> CardHistoryRow | None:
        i = self.view.currentIndex().row()
        return self.view.rows[i] if 0 <= i < len(self.view.rows) else None

    def set_compact(self, compact: bool) -> None:
        self.view.row_height = 40 if compact else 42
        self.view.scheduleDelayedItemsLayout()

    def set_rows(self, rows: Sequence[CardHistoryRow], now: datetime) -> None:
        """New data, newest first; ages count from `now`. An older row that was current stays."""
        keep = self.current() if self.view.currentIndex().row() > 0 else None
        self._all = list(rows[:MAX_ROWS])
        self.view.now = now
        self._fill(keep.id if keep else None)

    def set_filter(self, key: str) -> None:
        if key != self._filter:
            self._filter = key
            self._fill(None)

    def _fill(self, keep: int | None) -> None:
        keys = _KEYS[self._filter]
        rows = [r for r in self._all if not keys or row_key(r) in keys]
        self._loading = True
        model = self.view.model()
        model.clear()
        self.view.rows = rows
        for row in rows:
            rough = row.method == Method.ROUGH
            dps = fmt_delta(row.dps_pct, rough)[0]
            if row.main_skill:
                dps += f" for {row.main_skill}"
            sure = "older check" if old_tip(row) else certainty_of(row).lower()
            said = ", ".join(filter(None, (_word(row), sure)))
            name = (
                f"{said}: {row.item_name}, DPS {dps},"
                f" EHP {fmt_delta(row.ehp_pct, rough)[0]}, {fmt_age(row.at, self.view.now)[0]}"
            )
            item = QStandardItem(name)
            item.setData(name, Qt.ItemDataRole.AccessibleTextRole)
            model.appendRow(item)
        self.header.setVisible(bool(rows))
        self.view.setVisible(bool(rows))
        self.prompt.setVisible(not rows)
        if rows:
            at = next((i for i, r in enumerate(rows) if r.id == keep), 0)
            self.view.setCurrentIndex(model.index(at, 0))
            self.view.doItemsLayout()
            self.view.scrollTo(model.index(at, 0))
        self._loading = False
        self.current_changed.emit(self.current())

    def _moved(self) -> None:
        if not self._loading:
            self.view.viewport().update()
            self.current_changed.emit(self.current())
