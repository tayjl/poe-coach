"""The item verdict card (Phase 1 UI spec §1)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QFontMetrics, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.platform.win32 import VK_ESCAPE
from poecoach.ui.theme import BAR_COLOURS, QSS

CARD_WIDTH = 300
SLOT_MAX_SHARE = 0.4  # of the bar; longer slot names are elided (full name in the tooltip)
CARD_MAX_HEIGHT = 420  # room for a PoB-checked card's lines, chips, warnings and buttons
ESC_HOTKEY_ID = 0x5043  # arbitrary, unique per app
TIMEOUT_MS = 10_000
SHORT_TIMEOUT_MS = 4_000
MOUSE_AWAY_MS = 300
KEEP_MARGIN = 48
MAX_CHIPS = 3
BAR_SPACING = 8
FOOTER_SPACING = 6
CHIP_MAX_WIDTH = CARD_WIDTH - 2 - 24 - 2  # card border, body margins, 2px safety
WORDS = {
    "guide_pick": "★ GUIDE PICK",
    "later": "⏳ KEEP FOR LATER",
    "unknown": "? NO VERDICT",
    "upgrade": "▲ UPGRADE",
    "sidegrade": "◆ SIDEGRADE",
    "fix_resists": "◆ FIX RESISTS",
    "skip": "▼ SKIP",
}
WORN_WORD = "✓ You're wearing this"
CHANGED_WORD = "? Changed worn item"
CHECKING = "Checking with PoB…"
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
NO_GUIDE_INFO = (
    "No guide found, so this only checks resistances. "
    "Load a build in the game's Build Planner for guide-aware advice."
)
ROUGH_TIP = (
    "Quick check against your guide's priorities and your resistances. Exact numbers come from "
    "Path of Building once it's set up (Settings → Engine)."
)

# Non-verdict states: (bar word, body text)
PLAIN_STATES = {
    "parse_error": ("? CAN'T READ ITEM", CANT_READ),
    "not_gear": ("? NO VERDICT", "Only gear gets a verdict for now."),
    "loading": ("⋯ CHECKING", "Checking this item…"),
    "too_slow": ("? CAN'T READ ITEM", "Checking took too long. Copy the item again."),
    "no_item": ("? NO ITEM", "Copy an item in the game first (Ctrl+C)."),
}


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
    gear: str | None = None  # footer: "gear 2h" or "no gear"
    conflict_slot: str | None = None  # worn cards: a changed copy of this slot's item; ask first


def _value(x: Any) -> str:
    return str(getattr(x, "value", x))


def view_from_result(
    result: Any, *, gear: str | None = None, checking: bool = False
) -> CardView | None:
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
        return CardView("verdict", verdict, no_guide, lines, None, candidates, checking, gear)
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
        self._esc_registered = False
        self._anchor = QPoint()
        self._deadline = 0.0
        self._outside_since: float | None = None
        self._timeout = TIMEOUT_MS
        self.view: CardView | None = None
        self._stage_full = ""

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
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)

        self.bar = QFrame(card)
        self.bar.setObjectName("bar")
        self.bar.setFixedHeight(32)
        bar_l = QHBoxLayout(self.bar)
        bar_l.setContentsMargins(12, 0, 12, 0)
        bar_l.setSpacing(BAR_SPACING)
        self.verdict_label = QLabel(self.bar)
        self.verdict_label.setObjectName("verdict")
        self.verdict_label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self.slot_label = QLabel(self.bar)
        self.slot_label.setObjectName("slot")
        bar_l.addWidget(self.verdict_label)
        bar_l.addStretch(1)
        bar_l.addWidget(self.slot_label)
        root.addWidget(self.bar)

        body = QWidget(card)
        body.setObjectName("body")
        body_l = QVBoxLayout(body)
        body_l.setContentsMargins(12, 10, 12, 6)
        body_l.setSpacing(6)
        # Reserved for 2.4 (PoB headline) and 3.2 (worth); hidden while there is no data.
        self.headline = QLabel(body)
        self.headline.setObjectName("headline")
        self.headline.setWordWrap(True)
        self.reason_label = QLabel(body)
        self.reason_label.setObjectName("reason")
        self.reason_label.setWordWrap(True)
        self.lines_label = QLabel(body)
        self.lines_label.setProperty("role", "lg")
        self.lines_label.setWordWrap(True)
        self.warnings_label = QLabel(body)
        self.warnings_label.setProperty("role", "help")
        self.warnings_label.setWordWrap(True)
        self.actions_box = QVBoxLayout()
        self.actions_box.setSpacing(4)
        self.info_label = QLabel(NO_GUIDE_INFO, body)
        self.info_label.setObjectName("info")
        self.info_label.setWordWrap(True)
        self.chips_box = QVBoxLayout()
        self.chips_box.setSpacing(4)
        self.worth = QWidget(body)
        self.worth.setObjectName("worth")
        for w in (self.headline, self.lines_label, self.reason_label, self.info_label):
            body_l.addWidget(w)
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
        self.stage_label = QLabel(self.footer)
        self.stage_label.setObjectName("stage")
        self.pin_button = QToolButton(self.footer)
        self.pin_button.setObjectName("pin")
        self.pin_button.setCheckable(True)
        self.pin_button.setText("Pin")
        self.pin_button.setAccessibleName("Keep card open")
        self.pin_button.setFixedHeight(24)
        self.pin_button.toggled.connect(self._on_pin)
        self.close_button = QToolButton(self.footer)
        self.close_button.setObjectName("close")
        self.close_button.setText("✕")
        self.close_button.setAccessibleName("Close card")
        self.close_button.setFixedHeight(24)
        self.close_button.clicked.connect(self.close_card)
        foot_l.addWidget(self.method_label)
        foot_l.addWidget(self.stage_label)
        foot_l.addStretch(1)
        foot_l.addWidget(self.pin_button)
        foot_l.addWidget(self.close_button)
        root.addWidget(self.footer)
        QWidget.setTabOrder(self.pin_button, self.close_button)

    # -- content ------------------------------------------------------------------------------

    def _set_chips(self, texts: list[str], glyph: str = "⚠ ") -> None:
        while self.chips_box.count():
            item = self.chips_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for text in texts[:MAX_CHIPS]:
            chip = QLabel(self)
            chip.setProperty("role", "chip")
            chip.ensurePolished()
            fm = QFontMetrics(chip.font())
            full = f"{glyph}{text}"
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
        while self.actions_box.count():
            item = self.actions_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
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

    def replace_button(self) -> QPushButton | None:
        return next((b for b in self.equip_buttons() if b.objectName() == "replace"), None)

    def equip_buttons(self) -> list[QPushButton]:
        return [
            self.actions_box.itemAt(i).widget()
            for i in range(self.actions_box.count())
            if self.actions_box.itemAt(i).widget()
        ]

    def _set_reason(self, text: str) -> None:
        self.reason_label.ensurePolished()  # QSS sets the font size; measure with it
        fm = QFontMetrics(self.reason_label.font())
        shown = elide_lines(fm, text, CARD_WIDTH - 24 - 2, 2)
        self.reason_label.setText(shown)
        self.reason_label.setToolTip(text if shown != text else "")

    def _set_stage(self, full: str) -> None:
        """Elide the footer stage text to the room left beside the method tag and buttons."""
        self._stage_full = full
        for w in (self.method_label, self.stage_label, self.pin_button, self.close_button):
            w.ensurePolished()
        room = (
            CARD_WIDTH
            - 2
            - 12
            - 4
            - 4 * FOOTER_SPACING
            - self.method_label.sizeHint().width()
            - self.pin_button.sizeHint().width()
            - self.close_button.sizeHint().width()
        )
        shown = self.stage_label.fontMetrics().elidedText(
            full, Qt.TextElideMode.ElideRight, max(0, room)
        )
        self.stage_label.setText(shown)
        self.stage_label.setToolTip(full if shown != full else "")

    def set_view(self, view: CardView) -> None:
        self.view = view
        v = view.verdict
        spoken: list[str]
        chips: list[str] = []
        if view.state == "verdict":
            kind = _value(v.kind)
            word, tone = WORDS[kind], kind if kind in BAR_COLOURS else "neutral"
            reason = v.reason or FALLBACK_REASONS.get(kind, "")
            slot = v.slot
            warnings = list(v.warnings)
            chips = list(v.chips)
            stage = v.stage_label if not view.no_guide else None
            checked = _value(v.method) == "pob"
            if view.checking:
                method = CHECKING
            else:
                method = "PoB-checked" if checked else "Rough"
            self.method_label.setText(method)
            self.method_label.setToolTip(ROUGH_TIP if method == "Rough" else "")
            footer = [f"· {stage or 'No guide'}"]
            if view.gear:
                footer.append(view.gear)
            if kind == "guide_pick":
                footer.append("Guide pick")
            self.stage_label.setText(" · ".join(footer))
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
        self.verdict_label.ensurePolished()  # QSS sets the bold 16px font; measure with it
        self.verdict_label.setMinimumWidth(self.verdict_label.sizeHint().width())
        self.bar.setProperty("tone", tone)
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.slot_label.ensurePolished()
        # The verdict word never shrinks; the slot name gets what is left of the bar.
        slot_room = CARD_WIDTH - 2 - 24 - BAR_SPACING - self.verdict_label.minimumWidth()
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
        use_lines = bool(view.lines)
        self.lines_label.setText("\n".join(view.lines))
        self.lines_label.setVisible(use_lines)
        self.reason_label.setVisible(not use_lines)
        self._set_reason(reason)
        self.info_label.setVisible(view.state == "verdict" and view.no_guide)
        if use_lines:
            self._set_chips(chips, "")
            self.warnings_label.setText("\n".join(f"⚠ {w}" for w in warnings))
        else:
            self._set_chips(chips + [f"⚠ {w}" for w in warnings], "")
            self.warnings_label.setText("")
        self.warnings_label.setVisible(use_lines and bool(warnings))
        self._set_actions(
            view.candidates if view.state in ("verdict", "worn") else (), view.conflict_slot
        )
        dps = getattr(v, "dps_pct", None) if v is not None else None
        ehp = getattr(v, "ehp_pct", None) if v is not None else None
        self.headline.setVisible(dps is not None or ehp is not None)
        if self.headline.isVisibleTo(self):
            parts = [f"{dps:+.0f}% DPS"] if dps is not None else []
            parts += [f"EHP {ehp:+.0f}%"] if ehp is not None else []
            self.headline.setText(" · ".join(parts))
        self.worth.setVisible(False)
        self.method_label.setVisible(has_footer_meta)
        self.stage_label.setVisible(has_footer_meta)
        self.pin_button.setVisible(view.state in ("verdict", "parse_error", "worn"))
        self._timeout = SHORT_TIMEOUT_MS if view.state in ("not_gear", "no_item") else TIMEOUT_MS

        if slot:
            spoken.append(slot)
        spoken += list(view.lines) if use_lines else [reason]
        spoken += chips[:MAX_CHIPS]
        spoken += [f"Warning: {w}" for w in (warnings if use_lines else warnings[:MAX_CHIPS])]
        if has_footer_meta:
            stage_text = stage if view.state == "verdict" and stage else "no guide"
            check = {"Rough": "Rough check", CHECKING: "Checking with PoB"}.get(
                self.method_label.text(), "PoB-checked"
            )
            spoken.append(f"{check}, {stage_text}")
        self.setAccessibleDescription(". ".join(s.rstrip(".") for s in spoken if s) + ".")

        layout = self.layout()
        layout.activate()
        height = layout.totalHeightForWidth(CARD_WIDTH)
        if height <= 0:
            height = layout.sizeHint().height()
        self.setFixedHeight(min(CARD_MAX_HEIGHT, height))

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
        if active != self._active or not (self.windowFlags() & Qt.WindowType.Tool):
            self._active = active
            flags = self._flags if active else self._flags | Qt.WindowType.WindowDoesNotAcceptFocus
            self.setWindowFlags(flags)  # hides the window; shown again below
            was_visible = False
        self.set_view(view)
        if anchor is None:
            anchor = self._cursor_pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if self._pinned and was_visible:
            pos = clamp_to_screen(self.pos(), self.size(), area)
        else:
            self._anchor = anchor
            pos = place_card(anchor, self.size(), area)
        self.move(pos)
        self._deadline = self._clock() + self._timeout
        self._outside_since = None
        self.show()
        if active:
            self.raise_()
            self.activateWindow()
            self.setFocus()
        self._sync()

    def close_card(self) -> None:
        self.hide()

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
        self._pinned = checked
        self.pin_button.setText("Pinned" if checked else "Pin")
        self._set_stage(self._stage_full)  # the button's width changed
        if not checked:
            self._deadline = self._clock() + self._timeout
            self._outside_since = None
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
        keep = (
            QRect(self._anchor, self._anchor)
            .united(self.frameGeometry())
            .adjusted(-KEEP_MARGIN, -KEEP_MARGIN, KEEP_MARGIN, KEEP_MARGIN)
        )
        if keep.contains(pos):
            self._outside_since = None
        elif self._outside_since is None:
            self._outside_since = now
        elif now - self._outside_since >= MOUSE_AWAY_MS:
            self.close_card()
            return
        if now >= self._deadline:
            self.close_card()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_card()
            return
        super().keyPressEvent(event)

    def event(self, event: Any) -> bool:
        if event.type() == event.Type.WindowDeactivate and self._active and not self._pinned:
            self.close_card()
        return super().event(event)
