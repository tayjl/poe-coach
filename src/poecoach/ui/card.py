"""The item verdict card (Phase 1 UI spec §1)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import NO_STAGE
from poecoach.platform.win32 import VK_ESCAPE
from poecoach.ui.ornament import dashed_path, paint_gouge, ring_path
from poecoach.ui.theme import (
    BAD,
    BAR_COLOURS,
    BLOCK,
    BONE,
    BONE_2,
    CHAOS,
    COLD,
    EMBER,
    ES,
    FIRE,
    GOOD,
    IRON,
    IRON_DIM,
    LIFE,
    LIGHTNING,
    QSS,
    WARN,
    Role,
    apply_font,
)
from poecoach.ui.widgets import MarkLabel

CARD_WIDTH = 300
SLOT_MAX_SHARE = 0.4  # of the bar; longer slot names are elided (full name in the tooltip)
ESC_HOTKEY_ID = 0x5043  # arbitrary, unique per app
TIMEOUT_MS = 10_000
SHORT_TIMEOUT_MS = 4_000
MOUSE_AWAY_MS = 300
KEEP_MARGIN = 48
MAX_CHIPS = 2  # simplicity pass: a card shows at most two badges
MAX_GAPS = 2
MAX_LINES = 4  # the pinned details
ELEMENT_COLOURS = {"fire": FIRE, "cold": COLD, "lightning": LIGHTNING, "chaos": CHAOS}
BAR_SPACING = 8
FOOTER_SPACING = 6
EDGE = 2  # the stone's iron edge, painted in paintEvent
CHIP_MAX_WIDTH = CARD_WIDTH - 2 * EDGE - 24 - 2  # card edge, body margins, 2px safety
DELTA_SPACING = 12  # between delta chips in a row
DELTA_ROWS = 3  # the spec wants two; with the real fonts DPS, EHP, a gap and life need three
DELTA_ROOM = CARD_WIDTH - 2 * EDGE - 24  # a delta row's width: card edge and body margins gone
WORDS = {
    "guide_pick": "★ Guide pick",
    "later": "⏳ Keep for later",
    "unknown": "? No verdict",
    "upgrade": "▲ Upgrade",
    "sidegrade": "◆ Sidegrade",
    "fix_resists": "◆ Fix resists",
    "skip": "▼ Skip",
}
WORN_WORD = "✓ You're wearing this"
CHANGED_WORD = "? Changed worn item"
CHECKING = "Checking…"
SPOKEN = {
    "guide_pick": "Guide pick",
    "later": "Keep for later",
    "unknown": "No verdict",
    "upgrade": "Upgrade",
    "sidegrade": "Sidegrade",
    "fix_resists": "Fix resists",
    "skip": "Skip",
}
FALLBACK_REASONS = {
    "upgrade": "Better for your current stage.",
    "sidegrade": "About as good as what your guide asks for.",
    "fix_resists": "Helps your resistances, but weaker otherwise.",
    "skip": "Not useful for your current stage.",
}
CANT_READ = "poe-coach couldn't read this item. It may be a new or non-English item."
NO_GUIDE = "No guide"
NO_GUIDE_INFO = (
    "No guide found, so this only checks resistances. "
    "Load a build in the game's Build Planner for guide-aware advice."
)
ROUGH_TIP = (
    "Quick check against your guide's priorities and your resistances. Exact numbers come from "
    "Path of Building once it's set up (Settings → Engine)."
)

# Non-verdict states: (bar word, one line of body text)
PLAIN_STATES = {
    "parse_error": ("? Can't read item", CANT_READ),
    "not_gear": ("? No verdict", "Only gear gets a verdict for now."),
    "loading": ("⋯ Checking", ""),  # the bar already says it
    "too_slow": ("? Can't read item", "Checking took too long. Copy the item again."),
    "no_item": ("? No item", "Copy an item in the game first (Ctrl+C)."),
    "stale": ("? Not saved", "Card was for another pair"),
    "outdated": ("? Not checked", "Your build changed. Copy the item again."),
    "no_guide": ("? No verdict", "No guide"),
    "no_stage": ("? No verdict", NO_STAGE),
}
# core's reasons for a Rough check that has no main skill number; shown bare and wrapped, as
# behind "PoB check unavailable:" the one-line warning chip would cut them
_MAIN_WHY = {
    f"PoB check unavailable: {why}": why[0].upper() + why[1:]
    for why in (
        "pick your main skill",
        "your main skill is gone, pick another",
        "no damage skill found",
        "PoB has no DPS number for your main skill",
    )
}
EdgeState = Literal["normal", "waiting", "paused"]


@dataclass(frozen=True)
class CardView:
    """What to draw: one of verdict | parse_error | not_gear | loading | too_slow | no_item."""

    state: str
    verdict: Any = None  # poecoach.core.models.Verdict, duck-typed
    no_guide: bool = False
    lines: tuple[str, ...] = ()  # the card's text in order, composed by the backend
    slot: str | None = None  # worn cards: the slot the copy matched
    candidates: tuple[str, ...] = ()  # slots for the "I'm wearing this" buttons
    checking: bool = False  # the PoB check is still running
    conflict_slot: str | None = None  # worn cards: a changed copy of this slot's item; ask first


def _value(x: Any) -> str:
    return str(getattr(x, "value", x))


def _sentence(text: str) -> str:
    """Guide files shout their stage names; the card says them in sentence case."""
    return text.capitalize() if text.isupper() else text


def _signed(x: float) -> str:
    n = round(x)
    return f"{'+' if n > 0 else '−'}{abs(n)}"


def _tinted(text: str, colour: str, role: Role) -> QLabel:
    lab = QLabel(text)
    apply_font(lab, role)
    lab.setStyleSheet(f"QLabel {{ color: {colour}; background: transparent; }}")
    return lab


def chip_of(parts: list[tuple[str, str, Role]], name: str, tip: str = "") -> QWidget:
    """A row of coloured parts, e.g. "▲ +6% EHP": the glyph says better or worse, the number
    keeps its category colour (spec §2)."""
    chip = QWidget()
    chip.setObjectName("delta")
    chip.setAccessibleName(name)
    chip.setToolTip(tip)
    lay = QHBoxLayout(chip)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    for text, colour, role in parts:
        lab = _tinted(text, colour, role)
        lab.setFixedHeight(22)
        lab.ensurePolished()  # _set_deltas fits the chips by their real width
        lay.addWidget(lab)
    return chip


def _signed_chip(
    number: str, colour: str, word: str, up: bool, name: str, tip: str = ""
) -> QWidget:
    glyph = ("▲", GOOD) if up else ("▼", BAD)
    return chip_of(
        [(*glyph, Role.STATUS), (number, colour, Role.VALUE), (word, BONE_2, Role.STATUS)],
        name,
        tip,
    )


def delta_chips(v: Any) -> list[tuple[str, QWidget]]:
    """The Verdict's own numbers as (kind, chip), most important first: DPS, EHP, the resist
    gaps, life, then ES. kind is "num" or "gap". Zero or missing numbers are left out."""
    out: list[tuple[str, QWidget]] = []
    for attr, colour, word, name, tip, pct in (
        ("dps_pct", BONE, "DPS", "DPS", "Damage per second", "%"),
        ("ehp_pct", BONE, "EHP", "EHP", "Effective HP", "%"),
        (None, "", "", "", "", ""),  # the gap chips go here
        ("life", LIFE, "life", "Life", "", ""),
        ("es", ES, "ES", "Energy shield", "", ""),
    ):
        if attr is None:
            out += [("gap", chip) for chip in _gap_chips(v)]
            continue
        value = getattr(v, attr, None)
        if value and round(value):
            sign = f"{_signed(value)}{pct}"
            out.append(("num", _signed_chip(sign, colour, word, value > 0, f"{name} {sign}", tip)))
    return out


def _gap_chips(v: Any) -> list[QWidget]:
    """ "◆ 12 → 0 fire gap" for each element whose gap under its real cap changed, largest first.
    The gap before comes from PoB (`res_gaps_before`). Without it the chip shows only the gap
    after, for each element the swap moved: the card never guesses the cap."""
    deltas = getattr(v, "res_deltas", None) or {}
    gaps = getattr(v, "res_gaps", None) or {}
    before_gaps = getattr(v, "res_gaps_before", None) or {}
    moves: list[tuple[str, int | None, int, bool, float]] = []  # element, before, after, narrowed
    for element, delta in deltas.items():
        after_gap = round(gaps.get(element, 0))
        if before_gaps:
            before = round(before_gaps.get(element, 0))
            if before != after_gap:
                moves.append(
                    (element, before, after_gap, after_gap < before, abs(before - after_gap))
                )
        elif round(delta):
            moves.append((element, None, after_gap, delta > 0, abs(delta)))
    moves.sort(key=lambda m: -m[4])
    chips = []
    for element, before, now, narrowed, _size in moves[:MAX_GAPS]:
        colour = ELEMENT_COLOURS.get(element, BONE)
        parts = [("◆", GOOD if narrowed else WARN, Role.STATUS)]
        if before is not None:
            parts += [(f"{before}", colour, Role.VALUE), ("→", BONE_2, Role.STATUS)]
        parts += [(f"{now}", colour, Role.VALUE), (f"{element} gap", BONE_2, Role.STATUS)]
        said = f"{before} to {now}" if before is not None else f"{now}"
        chips.append(chip_of(parts, f"{element} resistance gap {said}"))
    return chips


# Lines a chip already says (verdict/explain.py numbers_line and resist_line), by chip kind.
_CHIPPED = {"num": ("DPS ",), "gap": ("Closes your", "Narrows your", "Opens a")}
UNCHANGED = "Resists unchanged"  # says nothing a chip could; never pinned


def view_from_result(result: Any, *, checking: bool = False) -> CardView | None:
    """Map a CardResult to a view; None means 'not an item': show no card."""
    status = _value(result.status)
    verdict = result.verdict
    candidates = tuple(getattr(result, "candidate_slots", ()) or ())
    if status == "not_item":
        return None
    if status == "not_gear":
        return CardView("not_gear")
    if status == "worn":
        conflict = getattr(result, "worn_conflict", None)
        slot = conflict.slot if conflict else getattr(result, "worn_slot", None)
        lines = tuple(getattr(result, "lines", ()) or ())  # the backend words the question
        return CardView(
            "worn",
            slot=slot,
            lines=lines,
            candidates=() if conflict else candidates,
            conflict_slot=conflict.slot if conflict else None,
        )
    if status in ("verdict", "no_guide") and verdict is not None:
        lines = tuple(verdict.lines)
        if _value(verdict.kind) == "unknown" and not lines:
            return CardView("parse_error", verdict)  # keeps a backend reason, if any
        no_guide = status == "no_guide" or getattr(verdict, "stage_label", None) is None
        return CardView("verdict", verdict, no_guide, lines, None, candidates, checking)
    if status == "no_guide":  # the backend's line says a guide is chosen
        return CardView("no_stage" if getattr(result, "lines", ()) else "no_guide")
    return CardView("parse_error")


def _fits(fm: QFontMetrics, text: str, width: int, lines: int) -> bool:
    rect = fm.boundingRect(QRect(0, 0, width, 10_000), int(Qt.TextFlag.TextWordWrap), text)
    return rect.height() <= lines * fm.lineSpacing()


def elide_lines(fm: QFontMetrics, text: str, width: int, lines: int) -> str:
    if _fits(fm, text, width, lines):
        return text
    lo, hi = 0, len(text)
    while lo < hi:  # longest prefix that still fits with the ellipsis
        mid = (lo + hi + 1) // 2
        if _fits(fm, text[:mid].rstrip() + "…", width, lines):
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def _clear(layout: QLayout) -> None:
    """Empty a layout. Hidden at once: until it is deleted a widget would still be drawn."""
    while layout.count():
        if widget := layout.takeAt(0).widget():
            widget.hide()
            widget.deleteLater()


def _settle(layout: QLayout) -> None:
    """Bring the sizes under `layout` up to date before they are measured. On a visible card Qt
    only on the next event pass shows an added widget (a hidden one takes no room) and drops a
    nested widget's cached size hint."""
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if widget := item.widget():
            if not widget.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
                widget.show()
            if inner := widget.layout():
                _settle(inner)
            widget.updateGeometry()
        elif inner := item.layout():
            _settle(inner)
    layout.invalidate()


def _zones(screen: QRect) -> list[QRect]:
    w, h = screen.width(), screen.height()
    x, y = screen.x(), screen.y()
    return [
        QRect(x + int(w * 0.30), y + int(h * 0.25), int(w * 0.40), int(h * 0.50)),  # centre
        QRect(x, y + int(h * 0.75), int(w * 0.18), h - int(h * 0.75)),  # left globe
        QRect(x + w - int(w * 0.18), y + int(h * 0.75), int(w * 0.18), h - int(h * 0.75)),
    ]


def place_card(cursor: QPoint, size: QSize, screen: QRect) -> QPoint:
    """Top-left for a card of `size` near `cursor` that stays on screen and off the no-go zones."""
    zones = _zones(screen)
    w, h = size.width(), size.height()

    def ok(x: int, y: int) -> bool:
        r = QRect(x, y, w, h)
        return screen.contains(r) and not any(r.intersects(z) for z in zones)

    cx, cy = cursor.x(), cursor.y()
    for x, y in (
        (cx + 16, cy + 16),
        (cx - 16 - w, cy + 16),
        (cx + 16, cy - 16 - h),
        (cx - 16 - w, cy - 16 - h),
    ):
        if ok(x, y):
            return QPoint(x, y)
    # No ideal candidate: take the nearest allowed spot on a coarse grid.
    best: tuple[int, QPoint] | None = None
    for x in range(screen.left(), screen.right() - w + 2, 16):
        for y in range(screen.top(), screen.bottom() - h + 2, 16):
            if ok(x, y):
                d = (x - cx - 16) ** 2 + (y - cy - 16) ** 2
                if best is None or d < best[0]:
                    best = (d, QPoint(x, y))
    if best:
        return best[1]
    return clamp_to_screen(QPoint(cx + 16, cy + 16), size, screen)


def clamp_to_screen(pos: QPoint, size: QSize, screen: QRect) -> QPoint:
    x = max(screen.left(), min(pos.x(), screen.right() + 1 - size.width()))
    y = max(screen.top(), min(pos.y(), screen.bottom() + 1 - size.height()))
    return QPoint(x, y)


class VerdictCard(QWidget):
    """Frameless always-on-top card. Passive by default so the game keeps keyboard focus."""

    visibility_changed = Signal(bool)
    pinned_changed = Signal(bool)
    reshaped = Signal()  # Pin or an update moved it or its save buttons, or changed what they save
    equip_requested = Signal(str)  # a PoB slot: "I'm wearing this" was clicked
    replace_requested = Signal(str)  # a PoB slot: "Replace" on a changed worn item was clicked

    def __init__(
        self,
        *,
        hotkeys: Any = None,
        esc_closes: Callable[[], bool] = lambda: True,
        cursor_pos: Callable[[], QPoint] = QCursor.pos,
        clock: Callable[[], float] = lambda: time.monotonic() * 1000,
    ) -> None:
        super().__init__()
        self._hotkeys = hotkeys
        self._esc_closes = esc_closes
        self._cursor_pos = cursor_pos
        self._clock = clock
        self._active = False
        self._pinned = False
        self._has_lines = False
        self._esc_registered = False
        self._anchor = QPoint()
        self._deadline = 0.0
        self._outside_since: float | None = None
        self._mouse_seen = False  # mouse-away counts only once the mouse has been at the card
        self.closed_itself = False  # mouse away or time-out, not the player
        self._timeout = TIMEOUT_MS
        self.view: CardView | None = None
        self._stage_full = ""
        self._skill = ""  # the main skill a PoB-checked foot names
        self._edge: EdgeState = "normal"

        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setWindowFlags(self._flags | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setFixedWidth(CARD_WIDTH)
        self.setAccessibleName("Item verdict")
        self.setStyleSheet(QSS)
        self._build()

        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    # -- construction -------------------------------------------------------------------------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(self)
        card.setObjectName("card")
        outer.addWidget(card)
        root = QVBoxLayout(card)
        root.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        root.setSpacing(0)

        self.bar = QFrame(card)
        self.bar.setObjectName("bar")
        self.bar.setFixedHeight(32)
        bar_l = QHBoxLayout(self.bar)
        bar_l.setContentsMargins(12, 0, 12, 0)
        bar_l.setSpacing(BAR_SPACING)
        self.verdict_label = MarkLabel(self.bar)
        self.verdict_label.setObjectName("verdict")
        apply_font(self.verdict_label, Role.HEADING)  # small caps over sentence case
        self.verdict_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self.slot_label = QLabel(self.bar)
        self.slot_label.setObjectName("slot")
        apply_font(self.slot_label, Role.SMALL)
        bar_l.addWidget(self.verdict_label)
        bar_l.addStretch(1)
        bar_l.addWidget(self.slot_label)
        root.addWidget(self.bar)

        body = QWidget(card)
        body.setObjectName("body")
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(12, 10, 12, 6)
        body_l.setSpacing(6)
        self.reason_label = QLabel(body)
        self.reason_label.setObjectName("reason")
        apply_font(self.reason_label, Role.BODY)
        self.lines_label = QLabel(body)
        apply_font(self.lines_label, Role.STATUS)
        self.lines_label.setProperty("tone", "text2")
        self.lines_label.setWordWrap(True)
        self.warnings_label = QLabel(body)
        apply_font(self.warnings_label, Role.STATUS)
        self.warnings_label.setProperty("tone", "warn")
        self.warnings_label.setWordWrap(True)
        self.actions_box = QVBoxLayout()
        self.actions_box.setSpacing(4)
        self.deltas_box = QVBoxLayout()  # up to three rows of delta chips
        self.deltas_box.setSpacing(2)
        self._delta_rows = []
        for _ in range(DELTA_ROWS):
            row = QHBoxLayout()
            row.setSpacing(DELTA_SPACING)
            self.deltas_box.addLayout(row)
            self._delta_rows.append(row)
        self.chips_box = QVBoxLayout()
        self.chips_box.setSpacing(4)
        self.worth = QWidget(body)
        self.worth.setObjectName("worth")
        body_l.addLayout(self.deltas_box)
        body_l.addWidget(self.reason_label)
        body_l.addWidget(self.lines_label)
        body_l.addLayout(self.chips_box)
        body_l.addWidget(self.warnings_label)
        body_l.addLayout(self.actions_box)
        body_l.addWidget(self.worth)
        root.addWidget(body)

        self.footer = QFrame(card)
        self.footer.setObjectName("footer")
        self.footer.setFixedHeight(28)
        foot_l = QHBoxLayout(self.footer)
        foot_l.setContentsMargins(12, 0, 4, 0)
        foot_l.setSpacing(FOOTER_SPACING)
        self.method_label = QLabel(self.footer)
        self.method_label.setObjectName("method")
        apply_font(self.method_label, Role.SMALL)
        self.stage_label = QLabel(self.footer)
        self.stage_label.setObjectName("stage")
        apply_font(self.stage_label, Role.SMALL)
        self.pin_button = QToolButton(self.footer)
        self.pin_button.setObjectName("pin")
        apply_font(self.pin_button, Role.SMALL)
        self.pin_button.setCheckable(True)
        self._set_pin_text("Pin")
        self.pin_button.setAccessibleName("Keep card open")
        self.pin_button.setFixedHeight(24)
        self.pin_button.toggled.connect(self._on_pin)
        self.close_button = QToolButton(self.footer)
        self.close_button.setObjectName("close")
        apply_font(self.close_button, Role.SMALL)
        self.close_button.setText("×")  # the app font has no ✕
        self.close_button.setAccessibleName("Close card")
        self.close_button.setFixedHeight(24)
        self.close_button.setFixedWidth(28)  # the style's hint is ~50 px, which starves the stage
        self.close_button.clicked.connect(self.close_card)
        foot_l.addWidget(self.method_label)
        foot_l.addWidget(self.stage_label)
        foot_l.addStretch(1)
        foot_l.addWidget(self.pin_button)
        foot_l.addWidget(self.close_button)
        root.addWidget(self.footer)
        QWidget.setTabOrder(self.pin_button, self.close_button)

    # -- painting -----------------------------------------------------------------------------

    def set_edge(self, state: EdgeState) -> None:
        """normal, paused: solid IRON edge. waiting (a capture awaits a copy): dashed EMBER."""
        if state != self._edge:
            self._edge = state
            self.update()

    def paintEvent(self, event: Any) -> None:
        # One BLOCK stone, square, no grain. Filled paths, so 2 px stays crisp.
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        r = QRectF(self.rect())
        waiting = self._edge == "waiting"
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(EMBER if waiting else IRON))
        p.drawPath(dashed_path(r, EDGE) if waiting else ring_path(r, 0, 0, EDGE))
        # The rule above the footer, in the body's bottom margin.
        top = self.footer.mapTo(self, QPoint(0, 0)).y()
        paint_gouge(p, QRectF(EDGE + 12, top - 5, CARD_WIDTH - 2 * EDGE - 24, 4), IRON_DIM)
        p.end()

    # -- content ------------------------------------------------------------------------------

    def _set_deltas(self, v: Any) -> set[str]:
        """Fill the delta rows, each chip in the first row it fits. A chip that fits neither
        is left out (a card has room for three rows). Returns the kinds shown."""
        for row in self._delta_rows:
            _clear(row)
        shown: set[str] = set()
        used = [0] * DELTA_ROWS
        for kind, chip in delta_chips(v) if v is not None else []:
            need = chip.sizeHint().width()
            for i, row in enumerate(self._delta_rows):
                width = used[i] + (DELTA_SPACING if used[i] else 0) + need
                if width <= DELTA_ROOM:
                    used[i] = width
                    row.addWidget(chip)
                    shown.add(kind)
                    break
            else:
                chip.deleteLater()
        for row in self._delta_rows:
            row.addStretch(1)
        return shown

    def _set_chips(self, texts: list[str], warnings: list[str]) -> None:
        """The badges are capped; the warnings never are."""
        _clear(self.chips_box)
        for text in [*texts[:MAX_CHIPS], *(f"⚠ {w}" for w in warnings)]:
            chip = QLabel(self)
            chip.setObjectName("chip")  # apply_font owns the "role" property
            apply_font(chip, Role.STATUS)  # before ensurePolished: the elide width needs the font
            chip.ensurePolished()
            fm = QFontMetrics(chip.font())
            full = text
            width = CARD_WIDTH - 24 - 24
            chip.setText(fm.elidedText(full, Qt.TextElideMode.ElideRight, width))
            # Padding, border and fallback-font glyphs make the real hint wider than the metrics.
            while chip.sizeHint().width() > CHIP_MAX_WIDTH and width > 40:
                width -= 2
                chip.setText(fm.elidedText(full, Qt.TextElideMode.ElideRight, width))
            chip.setToolTip(full)
            self.chips_box.addWidget(chip)

    def chips(self) -> list[QLabel]:
        return [
            self.chips_box.itemAt(i).widget()
            for i in range(self.chips_box.count())
            if self.chips_box.itemAt(i).widget()
        ]

    def _set_actions(self, slots: tuple[str, ...], replace_slot: str | None = None) -> None:
        _clear(self.actions_box)
        if replace_slot:
            button = QPushButton("Replace")
            button.setObjectName("replace")
            button.setToolTip(f"Use this copy as your worn {replace_slot}")
            button.clicked.connect(lambda _=False: self.replace_requested.emit(replace_slot))
            self.actions_box.addWidget(button)
        for slot in slots:
            text = "I'm wearing this" if len(slots) == 1 else f"Wearing it in {slot}"
            button = QPushButton(text)
            button.setToolTip(f"Tell poe-coach this item is in your {slot}")
            button.clicked.connect(lambda _=False, s=slot: self.equip_requested.emit(s))
            self.actions_box.addWidget(button)
        for button in self.equip_buttons():
            apply_font(button, Role.BUTTON)

    def replace_button(self) -> QPushButton | None:
        return next((b for b in self.equip_buttons() if b.objectName() == "replace"), None)

    def equip_buttons(self) -> list[QPushButton]:
        return [
            self.actions_box.itemAt(i).widget()
            for i in range(self.actions_box.count())
            if self.actions_box.itemAt(i).widget()
        ]

    def _set_reason(self, text: str) -> None:
        self.reason_label.ensurePolished()  # apply_font set the font at build time; measure with it
        fm = QFontMetrics(self.reason_label.font())
        shown = elide_lines(fm, text, CARD_WIDTH - 24 - 2 * EDGE, 1)
        self.reason_label.setText(shown)
        self.reason_label.setToolTip(text if shown != text else "")

    def _set_pin_text(self, text: str) -> None:
        # The style's hint for a tool button is far wider than its text; fit it so the stage reads.
        self.pin_button.setText(text)
        self.pin_button.setFixedWidth(self.pin_button.fontMetrics().horizontalAdvance(text) + 16)

    def _set_stage(self, full: str) -> None:
        """Elide the footer stage text to the room left beside the method tag and buttons; a
        skill name in the tag comes first: it loses "PoB · " and the stage shrinks to a third
        before the name is cut."""
        self._stage_full = full
        for w in (self.method_label, self.stage_label, self.pin_button, self.close_button):
            w.ensurePolished()
        room = (
            CARD_WIDTH
            - 2 * EDGE
            - 12
            - 4
            - 4 * FOOTER_SPACING
            # their fixed widths: the stylesheet's min-width: 0 resets minimumWidth()
            - self.pin_button.maximumWidth()
            - self.close_button.maximumWidth()
        )
        if self._skill:
            fm = self.method_label.fontMetrics()
            text = f"PoB · {self._skill}"
            self.method_label.setText(text)
            # the tag's padding and border, which the elided text has to leave room for
            chrome = self.method_label.sizeHint().width() - fm.horizontalAdvance(text)
            stage = self.stage_label.fontMetrics().horizontalAdvance(full) + 2
            if fm.horizontalAdvance(text) > max(room - stage, room // 2) - chrome:
                text = self._skill
            width = room - min(stage, room // 3) - chrome
            self.method_label.setText(fm.elidedText(text, Qt.TextElideMode.ElideRight, width))
        room -= self.method_label.sizeHint().width()
        shown = self.stage_label.fontMetrics().elidedText(
            full, Qt.TextElideMode.ElideRight, max(0, room)
        )
        self.stage_label.setText(shown)
        self.stage_label.setToolTip(full if shown != full else "")

    def set_view(self, view: CardView, area: QRect | None = None) -> None:
        """`area`: the screen the card is about to move to, if not the one it is on."""
        self.view = view
        v = view.verdict
        spoken: list[str]
        chips: list[str] = []
        self._skill = ""
        wrap = bool(view.lines)  # warnings in the wrapping label, not one-line chips
        if view.state == "verdict":
            kind = _value(v.kind)
            word, tone = WORDS[kind], kind if kind in BAR_COLOURS else "neutral"
            reason = v.reason or FALLBACK_REASONS.get(kind, "")
            slot = v.slot
            warnings = [_MAIN_WHY.get(w, w) for w in v.warnings]
            wrap = wrap or any(w in _MAIN_WHY for w in v.warnings)
            chips = list(v.chips)
            stage = v.stage_label if not view.no_guide else None
            checked = _value(v.method) == "pob"
            if view.checking:
                method = CHECKING
            else:
                method = "PoB" if checked else "Rough"
            self.method_label.setText(method)
            self.method_label.setToolTip(ROUGH_TIP if method == "Rough" else "")
            if method == "PoB" and v.main_skill:
                self._skill = v.main_skill
                self.method_label.setToolTip(f"Checked with Path of Building for {self._skill}")
            self.stage_label.setText(_sentence(stage or NO_GUIDE))
            spoken = [SPOKEN[kind]]
        elif view.state == "worn":
            word = CHANGED_WORD if view.conflict_slot else WORN_WORD
            reason, tone, slot, warnings = "", "neutral", view.slot, []
            self.method_label.setText("")
            self.stage_label.setText("")
            spoken = ["Changed worn item" if view.conflict_slot else "You're wearing this"]
        else:
            word, reason = PLAIN_STATES[view.state]
            if view.state == "parse_error" and v is not None and v.reason:
                reason = v.reason
            tone, slot, warnings = "neutral", None, []
            self.method_label.setText("")
            self.stage_label.setText("")
            spoken = [word.lstrip("?⋯ ").capitalize()]
        has_footer_meta = view.state == "verdict"
        self.verdict_label.setText(word)
        self.verdict_label.ensurePolished()  # font set by apply_font; polish, then measure
        self.verdict_label.setMinimumWidth(self.verdict_label.sizeHint().width())
        self.bar.setProperty("tone", tone)
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.slot_label.ensurePolished()
        # The verdict word never shrinks; the slot name gets what is left of the bar.
        slot_room = CARD_WIDTH - 2 * EDGE - 24 - BAR_SPACING - self.verdict_label.minimumWidth()
        self.slot_label.setText(
            self.slot_label.fontMetrics().elidedText(
                slot or "",
                Qt.TextElideMode.ElideRight,
                max(0, min(int(CARD_WIDTH * SLOT_MAX_SHARE), slot_room)),
            )
        )
        self.slot_label.setToolTip(slot or "")
        self.slot_label.setVisible(bool(slot))
        self._set_stage(self.stage_label.text() if has_footer_meta else "")
        # Cards from the verdict engine carry their own lines; older ones fall back to the reason.
        # Numbers ride in the delta chips; the reason is for cards without any; the engine's lines
        # are the pinned details.
        use_lines = bool(view.lines)
        shown_kinds = self._set_deltas(v if view.state == "verdict" else None)
        has_deltas = bool(shown_kinds)
        # A line is dropped only when the chip that says the same thing is on the card.
        said = tuple(p for kind in shown_kinds for p in _CHIPPED[kind])
        shown_lines = [
            line
            for line in view.lines
            if not (said and line.startswith(said))
            and line != UNCHANGED
            and not (
                line.startswith("Needs level")
                and any(c.startswith("Needs level") for c in chips[:MAX_CHIPS])
            )
        ][:MAX_LINES]
        self.lines_label.setText("\n".join(shown_lines))
        self._has_lines = bool(shown_lines)
        self.reason_label.setVisible(not has_deltas and bool(reason))
        self._set_reason(reason)
        if view.state == "verdict" and view.no_guide:
            self.stage_label.setToolTip(NO_GUIDE_INFO)
        self._set_chips(chips, [] if wrap else warnings)  # otherwise the label holds them
        self.warnings_label.setText("\n".join(f"⚠ {w}" for w in warnings) if wrap else "")
        self.warnings_label.setVisible(wrap and bool(warnings))
        self._set_actions(
            view.candidates if view.state in ("verdict", "worn") else (), view.conflict_slot
        )
        self.worth.setVisible(False)
        self.method_label.setVisible(has_footer_meta)
        self.stage_label.setVisible(has_footer_meta)
        self.pin_button.setVisible(view.state in ("verdict", "parse_error", "worn"))
        self._timeout = SHORT_TIMEOUT_MS if view.state in ("not_gear", "no_item") else TIMEOUT_MS

        if slot:
            spoken.append(slot)
        spoken += list(view.lines) if use_lines else [reason]
        spoken += chips[:MAX_CHIPS]
        spoken += [f"Warning: {w}" for w in warnings]
        if has_footer_meta:
            stage_text = stage if view.state == "verdict" and stage else "no guide"
            check = {"Rough": "Rough check", CHECKING: "Checking with PoB"}.get(
                self.method_label.text(), "PoB-checked"
            )
            if self._skill:
                check = f"{check} for {self._skill}"
            spoken.append(f"{check}, {stage_text}")
        self.setAccessibleDescription(". ".join(s.rstrip(".") for s in spoken if s) + ".")

        self._fit(area)

    def _fit(self, area: QRect | None = None) -> None:
        """Details (the lines) show only while pinned; then size the card to its content."""
        self.lines_label.setVisible(self._pinned and self._has_lines)
        layout = self.layout()
        _settle(layout)
        layout.activate()
        height = layout.totalHeightForWidth(CARD_WIDTH)
        if height <= 0:
            height = layout.sizeHint().height()
        # only the screen limits it: any lower cap squashes a full card's warnings
        area = area or self.screen().availableGeometry()
        self.setFixedHeight(min(area.height(), height))

    # -- showing ------------------------------------------------------------------------------

    @property
    def pinned(self) -> bool:
        return self._pinned

    @property
    def active_mode(self) -> bool:
        return self._active

    def present(
        self, view: CardView, *, active: bool = False, anchor: QPoint | None = None
    ) -> None:
        """Show or update the card. `anchor` is the cursor position at copy time."""
        was_visible = self.isVisible()
        stays = self._pinned and was_visible  # pinned: its own place, on its own screen
        before = self._click_targets() if was_visible else None
        old_anchor = self._anchor
        if active != self._active or not (self.windowFlags() & Qt.WindowType.Tool):
            self._active = active
            flags = self._flags if active else self._flags | Qt.WindowType.WindowDoesNotAcceptFocus
            self.setWindowFlags(flags)  # hides the window; shown again below
            was_visible = False
        if anchor is None:
            anchor = self._cursor_pos()
        own = QGuiApplication.screenAt(self.geometry().center()) if stays else None
        screen = own or QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.set_view(view, area)
        if stays:
            pos = clamp_to_screen(self.pos(), self.size(), area)
        else:
            self._anchor = anchor
            pos = place_card(anchor, self.size(), area)
        self.move(pos)
        self._deadline = self._clock() + self._timeout
        self._outside_since = None
        self.show()
        carried = was_visible and old_anchor == self._anchor and self._mouse_seen
        self._mouse_seen = carried or self._keep_area().contains(self._cursor_pos())
        if active:
            self.raise_()
            self.activateWindow()
            self.setFocus()
        self._sync()
        if before is not None and self._click_targets() != before:
            self.reshaped.emit()

    def _click_targets(self) -> tuple[QRect, list[tuple[str, QRect]]]:
        """Where the card and its save buttons are on screen, and what each one saves."""
        # Qt lays a child widget's own layout out only on the next event pass
        for widget in (self.bar.parentWidget(), self.worth.parentWidget()):
            widget.layout().activate()
        return self.geometry(), [
            (b.toolTip(), QRect(b.mapToGlobal(QPoint()), b.size())) for b in self.equip_buttons()
        ]

    def close_card(self) -> None:
        self.closed_itself = False
        self.hide()

    def _close_by_itself(self) -> None:
        self.close_card()
        self.closed_itself = True

    def _keep_area(self) -> QRect:
        return (
            QRect(self._anchor, self._anchor)
            .united(self.frameGeometry())
            .adjusted(-KEEP_MARGIN, -KEEP_MARGIN, KEEP_MARGIN, KEEP_MARGIN)
        )

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self.visibility_changed.emit(True)
        self._sync()

    def hideEvent(self, event: Any) -> None:
        super().hideEvent(event)
        self._sync()
        self.visibility_changed.emit(False)

    # -- dismissal ----------------------------------------------------------------------------

    def _on_pin(self, checked: bool) -> None:
        before = self.geometry()
        self._pinned = checked
        self._set_pin_text("Pinned" if checked else "Pin")
        self._set_stage(self._stage_full)  # the button's width changed
        if not checked:
            self._deadline = self._clock() + self._timeout
            self._outside_since = None
        self._fit()
        # the details grow it downwards; Pinned and × must not leave the screen
        area = self.screen().availableGeometry()
        self.move(clamp_to_screen(self.pos(), self.size(), area))
        if self.geometry() != before:
            self.reshaped.emit()
        self._sync()
        self.pinned_changed.emit(checked)

    def sync_esc(self) -> None:
        """Re-read the 'card.esc_closes' setting (call after it changes)."""
        self._sync()

    def _sync(self) -> None:
        """Run the poll timer and the temporary Esc hotkey only while they're needed."""
        passive_unpinned = self.isVisible() and not self._pinned and not self._active
        if passive_unpinned and not self._timer.isActive():
            self._timer.start()
        elif not passive_unpinned and self._timer.isActive():
            self._timer.stop()
        want_esc = passive_unpinned and self._hotkeys is not None and bool(self._esc_closes())
        if want_esc and not self._esc_registered:
            # If registration fails, the other dismiss rules still apply.
            self._esc_registered = bool(
                self._hotkeys.register(ESC_HOTKEY_ID, 0, VK_ESCAPE, self.close_card)
            )
        elif not want_esc and self._esc_registered:
            self._hotkeys.unregister(ESC_HOTKEY_ID)
            self._esc_registered = False

    def _tick(self) -> None:
        if not self.isVisible() or self._pinned or self._active:
            return
        now = self._clock()
        pos = self._cursor_pos()
        if self.frameGeometry().contains(pos):
            self._deadline = now + self._timeout
        if self._keep_area().contains(pos):
            self._mouse_seen = True
            self._outside_since = None
        elif self._mouse_seen and self._outside_since is None:
            self._outside_since = now
        elif self._mouse_seen and now - self._outside_since >= MOUSE_AWAY_MS:
            self._close_by_itself()
            return
        if now >= self._deadline:
            self._close_by_itself()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_card()
            return
        super().keyPressEvent(event)

    def event(self, event: Any) -> bool:
        if event.type() == event.Type.WindowDeactivate and self._active and not self._pinned:
            self.close_card()
        return super().event(event)
