"""The paper doll: 14 symbol cells on the page ground (visual v4 S5b).

No text at rest (simplicity §3.1): a cell shows its symbol in the rarity ink, a rarity frame, "?"
for unknown, a bone nail when pinned and at most one pip. Everything else is the accessible name
and, later, the hover tip (S5c listens to `PaperDoll.hovered` and `PaperDoll.selected`).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QFocusEvent, QKeyEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QAbstractButton, QWidget

from poecoach.core.services import SlotView, ghost_off_hand, item_class
from poecoach.ui.art import grain_brush, symbol_for, symbol_image
from poecoach.ui.ornament import (
    FocusVisible,
    dashed_path,
    frame_path,
    paint_focus_ring,
)
from poecoach.ui.theme import (
    BLOCK,
    BLOCK_TOP,
    BONE,
    BONE_3,
    EMBER,
    GOOD,
    GROUND,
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
    WARN,
    Role,
    font,
)

UNIT = 78  # one cell, in design units
FOOTPRINT = (768, 676)
# position -> (x, y, cols, rows) in units; dict order is the reading order (Home / End)
PAPERDOLL: dict[str, tuple[int, int, int, int]] = {
    "Weapon 1": (0, 20, 2, 4),
    "Helmet": (306, 0, 2, 2),
    "Weapon 2": (612, 20, 2, 4),
    "Body Armour": (306, 176, 2, 3),
    "Amulet": (498, 156, 1, 1),
    "Ring 1": (192, 253, 1, 1),
    "Ring 2": (498, 253, 1, 1),
    "Gloves": (114, 350, 2, 2),
    "Boots": (498, 350, 2, 2),
    "Belt": (306, 428, 2, 1),
    "Flask 1": (151, 520, 1, 2),
    "Flask 2": (536, 520, 1, 2),
    "Charm 1": (296, 559, 1, 1),
    "Charm 2": (394, 559, 1, 1),
}
# weapon set -> (main hand, off hand) PoB slots
WEAPON_SETS = {
    1: ("Weapon 1", "Weapon 2"),
    2: ("Weapon 1 Swap", "Weapon 2 Swap"),
    3: ("Weapon 1 Set 3", "Weapon 2 Set 3"),
}
SOURCE_WORDS = {"captured": "Captured", "pob": "From PoB", "unknown": "Unknown"}
MARGIN = 16  # px of tray ground around the doll, each side
MAX_CELL = 66  # px
INSET = 6  # px of air between a silhouette and its frame
PIP = 17  # px square, bottom-left, 4 px in
NAIL = 6  # px square, top right, 5 px in

_INK = {"Normal": I_NORMAL, "Magic": I_MAGIC, "Rare": I_RARE, "Unique": I_UNIQUE}
_HOT = {"Normal": R_NORMAL, "Magic": R_MAGIC, "Rare": R_RARE, "Unique": R_UNIQUE}
_PIP_COLOUR = {"good": GOOD, "warn": WARN}
_PIP_SYMBOL = {"good": "mark-tick", "warn": "mark-warn"}
_NAV_KEYS = (
    Qt.Key.Key_Left,
    Qt.Key.Key_Right,
    Qt.Key.Key_Up,
    Qt.Key.Key_Down,
    Qt.Key.Key_Home,
    Qt.Key.Key_End,
)


def doll_scale(tray: QSize) -> float:
    return min((tray.width() - 2 * MARGIN) / FOOTPRINT[0],
               (tray.height() - 2 * MARGIN) / FOOTPRINT[1],
               MAX_CELL / UNIT)  # fmt: skip


def doll_size(scale: float) -> QSize:
    return QSize(round(FOOTPRINT[0] * scale), round(FOOTPRINT[1] * scale))


def slot_rect(slot: str, scale: float, origin: QPoint = QPoint(0, 0)) -> QRect:  # noqa: B008
    """Where a position sits; edges are rounded, not sizes, so neighbours never overlap."""
    x, y, cols, rows = PAPERDOLL[slot]
    x0, y0 = round(x * scale), round(y * scale)
    w = round((x + cols * UNIT) * scale) - x0
    h = round((y + rows * UNIT) * scale) - y0
    return QRect(origin.x() + x0, origin.y() + y0, w, h)


class SlotCell(FocusVisible, QAbstractButton):
    """One slot. Checkable: checked means pinned. Lit = hover, keyboard focus or pinned."""

    glance = Signal(object, bool)  # (cell, on): hover or keyboard focus began / ended
    focused = Signal(object)  # the doll keeps its one Tab stop on the last focused cell

    def __init__(self, position: str) -> None:
        super().__init__()
        self.position = position
        self.slot = position  # the PoB slot it shows now (weapons follow the set)
        self.view = SlotView(slot=position, label=position)
        self.tone: str | None = None
        self.ghost = False
        self.ghost_of: SlotView | None = None
        self.awaiting = False
        self.quiet = False  # nobody needs to know what is worn here
        self._hover = False
        self._glance = False
        self._klass: str | None = None
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # -- state -----------------------------------------------------------------------------

    @property
    def rarity(self) -> str:
        return (self.view.rarity or "Normal").title()

    @property
    def known(self) -> bool:
        return self.view.name is not None and not self.ghost

    @property
    def unknown(self) -> bool:
        return self.view.name is None and self.view.source == "unknown" and not self.ghost

    @property
    def lit(self) -> bool:
        return self._hover or self.focus_visible or self.isChecked()

    @property
    def pip(self) -> str | None:
        """The one pip: only `good` (✓) and `warn` (!). Partial, later and no-guide get none."""
        return self.tone if self.tone in _PIP_SYMBOL and not self.ghost else None

    def show_slot(
        self,
        view: SlotView,
        tone: str | None,
        spoken: str,
        label: str,
        ghost_of: SlotView | None = None,
    ) -> None:
        self.view, self.tone, self.slot = view, tone, view.slot
        self.ghost = ghost_of is not None
        self.ghost_of = ghost_of  # the two-hander that fills this hand, for the tip
        self._klass = item_class(view) if view.name is not None else None
        self.setAccessibleName(self._spoken(label, spoken, ghost_of))
        self.update()

    def set_awaiting(self, on: bool) -> None:
        if on != self.awaiting:
            self.awaiting = on
            self.update()

    def _spoken(self, label: str, spoken: str, ghost_of: SlotView | None) -> str:
        sv = self.view
        if ghost_of is not None:
            return f"{label}: taken by {ghost_of.name} (two-handed)"
        if sv.name is None:
            if sv.source == "unknown":
                return f"{label}: not known yet, Unknown, copy it now"
            return f"{label}: empty"
        kind = " ".join(p for p in (sv.rarity, sv.base if sv.base != sv.name else None) if p)
        parts = [f"{label}: {sv.name}", kind, SOURCE_WORDS.get(sv.source, "Unknown"), spoken]
        return ", ".join(p for p in parts if p)

    # -- events ----------------------------------------------------------------------------

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        super().enterEvent(event)
        self._hover = True
        self._sync_glance()

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        super().leaveEvent(event)  # type: ignore[arg-type]
        self._hover = False
        self._sync_glance()

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusInEvent(event)
        self.focused.emit(self)
        self._sync_glance()

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self._sync_glance()

    def _sync_glance(self) -> None:
        on = self._hover or self.focus_visible
        if on != self._glance:
            self._glance = on
            self.glance.emit(self, on)
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        elif key in _NAV_KEYS or key == Qt.Key.Key_X:
            event.ignore()  # the doll handles these; a button's own arrows jump focus by geometry
        else:
            super().keyPressEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(MAX_CELL, MAX_CELL)

    # -- painting --------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        r = QRectF(0, 0, w, h)
        dpr = self.devicePixelRatioF()
        lit = self.lit
        if self.known:
            ink, hot, rarity = _INK[self.rarity], _HOT[self.rarity], self.rarity
        else:
            ink, hot, rarity = IRON_DIM, IRON, "Normal"
        sym = symbol_for(self.slot, self._klass if self.known else None)
        amulet = sym == "amulet"  # its cord is meant to run off the edge, its stone is not
        inset = 0 if amulet else INSET
        box, at = (w - 2 * inset, h - 2 * inset), QPoint(inset, -4 if amulet else inset)
        rests = self.quiet and self.unknown and not lit and self.pip is None
        if not self.isEnabled() or rests:  # no pair chosen, or not asked for: the shape, quietly
            p.fillRect(self.rect(), QColor(PIT))
            p.drawImage(at, symbol_image(sym, *box, IRON_DIM, dpr))
            p.fillPath(frame_path(r, "Normal", 1), QColor(IRON_DIM))
            return
        p.fillRect(self.rect(), QColor(BLOCK if lit else PIT))
        colour = hot if lit else ink
        p.drawImage(at, symbol_image(sym, *box, colour, dpr, shade=self.known))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        thick = 2 if lit else 1
        if self.awaiting:
            p.fillPath(dashed_path(r, 2), QColor(EMBER))
            p.setPen(QColor(EMBER))
            p.setFont(font(Role.SMALL))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Copy now")
        elif self.unknown or self.ghost:
            p.fillPath(dashed_path(r, thick), QColor(IRON_DIM if self.ghost else IRON))
        else:
            # dim at rest so the numbers lead; a known-empty slot steps back whole
            p.fillPath(frame_path(r, rarity, thick), QColor(colour))
        if self.unknown and not self.awaiting:
            q = round(min(w, h) * 0.4)
            mark = symbol_image("unknown", q, q, BONE_3, dpr)
            p.drawImage(QPoint(w - q - 4, h - q - 4), mark)
        if (pip := self.pip) is not None:
            p.fillRect(QRect(4, h - 4 - PIP, PIP, PIP), QColor(BLOCK_TOP))
            mark = symbol_image(_PIP_SYMBOL[pip], 16, 16, _PIP_COLOUR[pip], dpr)
            p.drawImage(QPoint(4, h - 4 - PIP), mark)
        if self.isChecked():
            p.fillRect(QRect(w - 5 - NAIL, 5, NAIL, NAIL), QColor(BONE))
        if self.focus_visible:
            paint_focus_ring(p, r)


class PaperDoll(QWidget):
    """The doll: 14 cells laid out by `PAPERDOLL`, one Tab stop, arrow-key navigation.

    `hovered(cell | None)`: hover or keyboard focus started on a cell / ended (S5c shows the tip).
    `selected(cell | None)`: a cell was pinned (click, Enter, Space) / unpinned.
    `weapon_set_changed(int)`: the user pressed X; the owner re-renders with `set_gear`.
    """

    hovered = Signal(object)
    selected = Signal(object)
    weapon_set_changed = Signal(int)
    resized = Signal()  # the cells have moved

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("paperdoll")
        self.cells = {pos: SlotCell(pos) for pos in PAPERDOLL}
        self._views: Mapping[str, SlotView] = {}
        self._markers: Mapping[str, tuple[str, str]] = {}
        self._set = 1
        self._awaiting: frozenset[str] = frozenset()
        self._stop = self.cells["Weapon 1"]
        for cell in self.cells.values():
            cell.setParent(self)
            cell.clicked.connect(lambda _=False, c=cell: self._pin(c))
            cell.glance.connect(self._glance)
            cell.focused.connect(self._focus_stop)
            cell.show_slot(cell.view, None, "", cell.position)
        self._focus_stop(self._stop)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    @property
    def weapon_set(self) -> int:
        return self._set

    def sizeHint(self) -> QSize:  # noqa: N802
        return doll_size(MAX_CELL / UNIT) + QSize(2 * MARGIN, 2 * MARGIN)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return doll_size(0.5) + QSize(2 * MARGIN, 2 * MARGIN)

    def scale(self) -> float:
        return doll_scale(self.size())

    # -- data ------------------------------------------------------------------------------

    def set_gear(
        self,
        views: Mapping[str, SlotView],
        weapon_set: int = 1,
        markers: Mapping[str, tuple[str, str]] | None = None,
    ) -> None:
        """`views`: PoB slot -> view (missing = unknown). `markers`: slot -> (tone, spoken)."""
        self._views, self._set = views, weapon_set
        self._markers = markers if markers is not None else self._markers
        self._render()

    def _render(self) -> None:
        views = list(self._views.values())
        main, off = WEAPON_SETS[self._set]
        ghost = ghost_off_hand(views, self._set)
        for pos, cell in self.cells.items():
            slot = {"Weapon 1": main, "Weapon 2": off}.get(pos, pos)
            sv = self._views.get(slot) or SlotView(slot=slot, label=pos)
            tone, spoken = self._markers.get(slot, (None, ""))
            label = f"{pos} (Set {self._set})" if slot != pos else pos
            held = self._views[main] if ghost and pos == "Weapon 2" else None
            cell.show_slot(sv, tone, spoken, label, held)
            cell.set_awaiting(slot in self._awaiting)  # follows the PoB slot, not the position

    def set_awaiting(self, slots: Collection[str]) -> None:
        """Cells (by PoB slot) that are waiting for a capture: dashed ember, "Copy now"."""
        self._awaiting = frozenset(slots)
        for cell in self.cells.values():
            cell.set_awaiting(cell.slot in self._awaiting)

    def set_quiet(self, positions: Collection[str]) -> None:
        """Positions that show only their shape while nothing is known of them."""
        for pos, cell in self.cells.items():
            if cell.quiet != (pos in positions):
                cell.quiet = pos in positions
                cell.update()

    def pinned(self) -> SlotCell | None:
        return next((c for c in self.cells.values() if c.isChecked()), None)

    def set_pinned(self, position: str | None) -> None:
        for pos, cell in self.cells.items():
            cell.setChecked(pos == position)

    def unpin(self) -> None:
        """Esc (the page's shortcut) or the tip's close button."""
        if self.pinned() is not None:
            self.set_pinned(None)
            self.selected.emit(None)

    def pips(self) -> int:
        return sum(c.pip is not None for c in self.cells.values())

    # -- layout and paint ------------------------------------------------------------------

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        super().resizeEvent(event)  # type: ignore[arg-type]
        s = self.scale()
        size = doll_size(s)
        origin = QPoint(
            round((self.width() - size.width()) / 2), round((self.height() - size.height()) / 2)
        )
        for pos, cell in self.cells.items():
            cell.setGeometry(slot_rect(pos, s, origin))
        self.resized.emit()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(GROUND))
        p.fillRect(self.rect(), grain_brush())

    # -- interaction -----------------------------------------------------------------------

    def _pin(self, cell: SlotCell) -> None:
        for other in self.cells.values():
            if other is not cell and other.isChecked():
                other.setChecked(False)
        self.selected.emit(cell if cell.isChecked() else None)

    def _glance(self, cell: SlotCell, on: bool) -> None:
        if on:
            self.hovered.emit(cell)
            return
        # hover left one cell while keyboard focus (or hover) still glances another: show that one
        still = next((c for c in self.cells.values() if c is not cell and c._glance), None)
        self.hovered.emit(still)

    def _focus_stop(self, cell: SlotCell) -> None:
        """One Tab stop on the doll: the last focused cell."""
        self._stop = cell
        for c in self.cells.values():
            c.setFocusPolicy(Qt.FocusPolicy.StrongFocus if c is cell else Qt.FocusPolicy.ClickFocus)

    def event(self, event: QEvent) -> bool:
        # Alt-tabbing to the game must not leave a hover tip up; a pinned one stays (the user
        # asked for it, and Esc or the close button drops it).
        if event.type() == QEvent.Type.WindowDeactivate:
            self.hovered.emit(None)
        elif event.type() == QEvent.Type.WindowActivate:
            self.hovered.emit(next((c for c in self.cells.values() if c._glance), None))
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        current = next((c for c in self.cells.values() if c.hasFocus()), None)
        if key == Qt.Key.Key_X:
            # The owner renders, once: it answers with `set_gear(..., weapon_set)`.
            self._set = 2 if self._set == 1 else 1
            self.weapon_set_changed.emit(self._set)
        elif key in _NAV_KEYS and current is not None:
            target = self._neighbour(current, key)
            if target is not None:
                target.setFocus(Qt.FocusReason.TabFocusReason)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _neighbour(self, cur: SlotCell, key: Qt.Key) -> SlotCell | None:
        cells = list(self.cells.values())
        if key == Qt.Key.Key_Home:
            return cells[0]
        if key == Qt.Key.Key_End:
            return cells[-1]
        c = cur.geometry().center()
        step = {
            Qt.Key.Key_Left: (-1, 0),
            Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1),
            Qt.Key.Key_Down: (0, 1),
        }[key]
        best: tuple[float, SlotCell] | None = None
        for other in cells:
            if other is cur:
                continue
            d = other.geometry().center() - c
            along = d.x() * step[0] + d.y() * step[1]
            across = abs(d.x() * step[1]) + abs(d.y() * step[0])
            if along <= 0:
                continue
            score = along + 2 * across  # off-axis cells cost double
            if best is None or score < best[0]:
                best = (score, other)
        return best[1] if best else None


__all__ = ["PAPERDOLL", "PaperDoll", "SlotCell", "doll_scale", "slot_rect"]
