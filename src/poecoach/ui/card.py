"""The item card's window: where it sits, how long it stays, Pin and Esc. What it says about an
item is `answerview.AnswerPanel`; a copy without one gets a small plain box."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QGuiApplication, QKeyEvent, QPainter
from PySide6.QtWidgets import QFrame, QLabel, QToolButton, QWidget

from poecoach.core.models import Answer, Finding, GuideRef, Outcome, Verdict
from poecoach.platform.win32 import VK_ESCAPE
from poecoach.ui.answerview import (
    COPY_AGAIN,
    ROOM,
    WIDTH,
    AnswerPanel,
    AnswerView,
    ShapeLabel,
    X,
    paint_edge,
)
from poecoach.ui.prices import worth_text
from poecoach.ui.theme import BLOCK, BLOCK_HI, IRON, PIT, QSS, Role, apply_font

ESC_HOTKEY_ID = 0x5043  # arbitrary, unique per app
TIMEOUT_MS = 10_000
SHORT_TIMEOUT_MS = 4_000
MOUSE_AWAY_MS = 300
KEEP_MARGIN = 48

# States without an item on the card: (bar word, one line under it)
PLAIN_STATES = {
    "parse_error": (
        "? Can't read item",
        "poe-coach couldn't read this item. It may be a new or non-English item.",
    ),
    "not_gear": ("? Not gear", "Only gear is compared for now."),
    "too_slow": ("? Too slow", f"Checking took too long. {COPY_AGAIN}."),
    "no_item": ("? No item", "Copy an item in the game first (Ctrl+C)."),
}
EdgeState = Literal["normal", "waiting", "paused"]


@dataclass(frozen=True)
class CardView:
    """What to draw. `state`: verdict | worn | loading | outdated | stale, all with an `item`, or
    a PLAIN_STATES key."""

    state: str
    item: AnswerView | None = None
    says: tuple[str, str] | None = None  # (word, line) instead of the PLAIN_STATES ones

    @property
    def checking(self) -> bool:
        """PoB is still at work on it."""
        return self.state == "verdict" and self.item is not None and self.item.answer is None


LOADING = CardView("loading", AnswerView(""))


def _when(ref: GuideRef | None) -> str | None:
    """When a unique the guide lists for later or earlier is worn."""
    if ref is None:
        return None
    if ref.from_stage and ref.from_stage != ref.stage_label:
        return ref.from_stage
    return f"level {ref.from_level}" if ref.status == "later" and ref.from_level else None


def item_view(v: Verdict, **kw: Any) -> AnswerView:
    """A stored or fresh verdict as the card draws it; `kw` is what the verdict doesn't know."""
    ref = v.compared_to
    return AnswerView(
        answer=v.answer,
        dps_pct=v.dps_pct,
        ehp_pct=v.ehp_pct,
        life=v.life,
        es=v.es,
        compared_to=f"{ref.name} ({ref.rarity.capitalize()})" if ref and ref.name else None,
        stage=v.stage_label,
        main_skill=v.main_skill,
        guide_matches=v.guide_match,
        worth=v.worth,
        guide=v.guide.status if v.guide else None,
        guide_stage=_when(v.guide),
        **kw,
    )


def view_from_result(result: Any, *, checking: bool = False) -> CardView | None:
    """Map a CardResult to a view; None means 'not an item': show no card."""
    status = str(getattr(result.status, "value", result.status))
    if status == "not_item":
        return None
    about = {
        "name": result.item_name or result.item_base or "",
        "rarity": (result.rarity or "").capitalize(),
        "item_key": result.item_text,
    }
    if status == "worn":
        changed = result.worn_conflict
        slot = changed.slot if changed else result.worn_slot
        view = AnswerView(worn_slot=slot, replace_slot=slot if changed else None, **about)
        return CardView("worn", view)
    if status == "verdict" and result.verdict is not None:
        view = item_view(
            result.verdict,
            no_stage=bool(result.lines),
            set_by_hand=result.hand_stage is not None,
            save_slots=tuple(result.candidate_slots),
            fixable=result.fixable,
            **about,
        )
        if view.answer is None and not checking:  # the check failed: say so, never wait for ever
            no_numbers = Finding("no_numbers", "refuse")
            failed = Answer(Outcome.CANT_TELL, findings=(no_numbers,), guide=view.guide)
            view = replace(view, answer=failed)
        return CardView("verdict", view)
    if status != "not_gear":
        return CardView("parse_error")
    price, tip = worth_text(result.worth)
    said = (price.replace(" ex", " ex each", 1), f"{about['name']}\n{tip}") if price else None
    return CardView("not_gear", says=said)


def expired(view: CardView, state: str) -> CardView:
    """The same card once it can't be saved: its build changed ("outdated"), or it belongs to
    another pair ("stale")."""
    assert view.item is not None
    mark = {"outdated": True} if state == "outdated" else {"not_saved": True}
    return CardView(state, replace(view.item, **mark))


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


class _PlainBox(QWidget):
    """A state without an item: the word, one line, and the × where the item card has it."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setStyleSheet(QSS)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # as AnswerPanel: Tab goes on to the ×
        self.waiting = False
        self.frame = QFrame(self)  # "card": the theme's tool button rules apply inside it
        self.frame.setObjectName("card")
        self.close_button = QToolButton(self.frame)
        self.close_button.setObjectName("close")
        apply_font(self.close_button, Role.SMALL)
        self.close_button.setText("×")
        self.close_button.setAccessibleName("Close card")
        self.close_button.setGeometry(264, 3, 28, 24)
        self.word_label = ShapeLabel(self.frame)
        apply_font(self.word_label, Role.HEADING)
        self.word_label.setStyleSheet(f"QLabel {{ color: {PIT}; background: transparent; }}")
        self.word_label.setGeometry(X, 28, ROOM, 32)
        self.reason_label = QLabel(self.frame)
        apply_font(self.reason_label, Role.BODY)
        self.reason_label.setWordWrap(True)
        self.reason_label.setTextFormat(Qt.TextFormat.PlainText)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self.setFocus()  # or Qt gives it to the ×, ring and all

    def set_text(self, word: str, reason: str) -> None:
        self.word_label.setText(word)
        self.reason_label.setText(reason)
        self.reason_label.ensurePolished()
        fm = QFontMetrics(self.reason_label.font())
        wrap = int(Qt.TextFlag.TextWordWrap)
        height = fm.boundingRect(QRect(0, 0, ROOM, 10_000), wrap, reason).height()
        self.reason_label.setGeometry(X, 70, ROOM, height)
        self.setFixedSize(WIDTH, 82 + height)
        self.frame.setFixedSize(self.size())

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        p.fillRect(0, 0, WIDTH, 28, QColor(BLOCK_HI))
        p.fillRect(0, 28, WIDTH, 32, QColor(IRON))
        paint_edge(p, QRectF(self.rect()), self.waiting)
        p.end()


class VerdictCard(QWidget):
    """Frameless always-on-top card. Passive by default so the game keeps keyboard focus."""

    visibility_changed = Signal(bool)
    equip_requested = Signal(str)  # a PoB slot: "I'm wearing this" was clicked
    replace_requested = Signal(str)  # a PoB slot: "Replace" on a changed worn item was clicked
    fix_requested = Signal()  # "What would make this work?" was clicked
    go_requested = Signal(str)  # the button of a "Can't tell" (answerview.FIXES)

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
        self._esc_registered = False
        self._anchor = QPoint()
        self._deadline = 0.0
        self._outside_since: float | None = None
        self._mouse_seen = False  # mouse-away counts only once the mouse has been at the card
        self.closed_itself = False  # mouse away or time-out, not the player
        self._timeout = TIMEOUT_MS
        self.view: CardView | None = None
        self.edge: EdgeState = "normal"

        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setWindowFlags(self._flags | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAccessibleName("Item verdict")

        self.panel = AnswerPanel(self, clock=clock)
        self.panel.equip_requested.connect(self.equip_requested)
        self.panel.replace_requested.connect(self.replace_requested)
        self.panel.fix_requested.connect(self.fix_requested)
        self.panel.go_requested.connect(self.go_requested)
        self.panel.pin_toggled.connect(self._on_pin)
        self.panel.detail_changed.connect(self._on_detail)
        self.panel.close_requested.connect(self.close_card)
        self.plain = _PlainBox(self)
        self.plain.close_button.clicked.connect(self.close_card)
        self.plain.hide()

        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)

    # -- content ------------------------------------------------------------------------------

    def set_edge(self, state: EdgeState) -> None:
        """normal, paused: solid IRON edge. waiting (a capture awaits a copy): dashed EMBER."""
        if state != self.edge:
            self.edge = state
            self.panel.set_edge(state)
            self.plain.waiting = state == "waiting"
            self.plain.update()

    def set_view(self, view: CardView) -> None:
        self.view = view
        if view.item is not None:
            self.panel.set_view(view.item)  # still hidden if it was: a new card's click counts
            said = self.panel.accessibleDescription()
        else:
            word, reason = view.says or PLAIN_STATES[view.state]
            self.plain.set_text(word, reason)
            said = f"{word.removeprefix('? ')}. {reason}"
        self.setAccessibleDescription(said)
        self.panel.setVisible(view.item is not None)
        self.plain.setVisible(view.item is None)
        short = view.state in ("not_gear", "no_item") and not view.says
        self._timeout = SHORT_TIMEOUT_MS if short else TIMEOUT_MS
        self._fit()

    def _on_detail(self) -> None:
        """The panel grew or shrank by itself: "What would make this work?" was answered."""
        if self.isVisible() and self.pinned:
            self._refit()

    def _refit(self) -> None:
        """The details grow it downwards; Pinned and × must not leave the screen."""
        self._fit()
        if screen := self.screen():  # None while its monitor is being unplugged
            self.move(clamp_to_screen(self.pos(), self.size(), screen.availableGeometry()))

    def _fit(self) -> None:
        self.setFixedSize((self.plain if self.panel.isHidden() else self.panel).size())

    # -- showing ------------------------------------------------------------------------------

    @property
    def pinned(self) -> bool:
        return self.panel.pinned

    @property
    def active_mode(self) -> bool:
        return self._active

    def present(
        self, view: CardView, *, active: bool = False, anchor: QPoint | None = None
    ) -> None:
        """Show or update the card. `anchor` is the cursor position at copy time."""
        was_visible = self.isVisible()
        stays = self.pinned and was_visible  # pinned: its own place, on its own screen
        before = self.pos() if was_visible else None
        was_plain = self.panel.isHidden()
        old_anchor = self._anchor
        self.set_view(view)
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
        if stays:
            pos = clamp_to_screen(self.pos(), self.size(), area)
        else:
            self._anchor = anchor
            pos = place_card(anchor, self.size(), area)
        self.move(pos)
        if before is not None and (was_plain or self.pos() != before):
            self.panel.guard_clicks()  # its buttons just came under the pointer
        self._deadline = self._clock() + self._timeout
        self._outside_since = None
        self.show()
        carried = was_visible and old_anchor == self._anchor and self._mouse_seen
        self._mouse_seen = carried or self._keep_area().contains(self._cursor_pos())
        if active:
            self.raise_()
            self.activateWindow()
            (self.plain if self.panel.isHidden() else self.panel).setFocus()
        self._sync()

    def expire(self, state: str) -> None:
        """The item shown can't be saved any more: say so on its card, where it is."""
        if self.view is not None and self.view.item is not None:
            self.set_view(expired(self.view, state))
            self._deadline = self._clock() + self._timeout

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
        if not checked:
            self._deadline = self._clock() + self._timeout
            self._outside_since = None
        self._refit()
        self._sync()

    def sync_esc(self) -> None:
        """Re-read the 'card.esc_closes' setting (call after it changes)."""
        self._sync()

    def _sync(self) -> None:
        """Run the poll timer and the temporary Esc hotkey only while they're needed."""
        passive_unpinned = self.isVisible() and not self.pinned and not self._active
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
        if not self.isVisible() or self.pinned or self._active:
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
        if event.type() == event.Type.WindowDeactivate and self._active and not self.pinned:
            self.close_card()
        return super().event(event)
