"""The guide panel's body: rows, pop-ups and the Gear, Skills and Tree views.

A view is plain data (`View`: stones of item specs, plus its pop-ups) painted by `Body`. Equal
data is never drawn again, so the panel stays cheap beside the game. No services calls, no window
flags, no timer.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QAbstractButton, QWidget

from poecoach.core.models import Lead, Outcome
from poecoach.ui.answerview import (
    ANSWERS,
    GUIDE_WORDS,
    AnswerView,
    certainty_word,
    pct_text,
    row_a,
    row_b,
    warnings_of,
)
from poecoach.ui.art import symbol_for, symbol_image
from poecoach.ui.card import item_view
from poecoach.ui.character import Stone, Walk, _ago
from poecoach.ui.ornament import dashed_path, frame_path, paint_gouge
from poecoach.ui.paperdoll import FOOTPRINT, PAPERDOLL, slot_rect
from poecoach.ui.prices import GONE, hint_parts, worth_text
from poecoach.ui.setup import question_words
from poecoach.ui.skilllist import MAX_PIPS, PIP_FULL, PIP_OPEN, not_due
from poecoach.ui.theme import (
    BAD,
    BLOCK_HI,
    BONE,
    BONE_2,
    CRIMSON,
    EMBER,
    GOOD,
    IRON,
    IRON_DIM,
    OXBLOOD,
    PIT,
    R_UNIQUE,
    ROLES,
    WARN,
    Role,
    font,
)
from poecoach.ui.tree import _why
from poecoach.ui.widgets import DASH, mod_words

if TYPE_CHECKING:  # row types only: at run time the UI reads core through services
    from poecoach.core.guidepanel import GearRow, GuidePanel, LastItem, OpenSlot, UniqueHint
    from poecoach.core.models import GuideTarget, StageView
    from poecoach.core.questions import Question, Reward
    from poecoach.core.skillspage import GemRow, SkillRow


# --------------------------------------------------------------------------------- sizes and text


@dataclass(frozen=True)
class Metrics:
    mode: str  # compact | normal | large
    width: int
    height: int
    k: float  # type and fixed column scale
    head: int
    stage: int
    tabs: int
    foot: int
    row: int
    tall: int
    first: int
    sh: int  # section head


def metrics_for(screen_w: int, screen_h: int, text: str = "auto") -> Metrics:
    """The panel's size for a screen in Qt logical pixels (spec §6). `text` is the player's own
    size: normal | large; anything else goes by the screen."""
    cap = round(0.62 * screen_h)
    if text == "large" or (text != "normal" and screen_w >= 1600 and screen_h >= 1300):
        # on a small screen it stays out of the middle, with Compact's shorter words
        width = min(420, round(0.28 * screen_w) - 16)
        mode = "large" if width >= 400 else "compact"
        return Metrics(mode, width, min(740, cap), 1.15, 46, 50, 42, 34, 40, 50, 74, 32)
    if screen_w < 1600:
        return Metrics("compact", 300, min(536, cap), 1.0, 36, 40, 32, 28, 30, 38, 56, 26)
    return Metrics("normal", 360, min(640, cap), 1.0, 40, 44, 36, 30, 36, 44, 64, 28)


def face(role: Role, k: float = 1.0, weight: int | None = None) -> QFont:
    f = font(role)
    if k != 1:
        f.setPointSizeF(ROLES[role][0] * k * 0.75)
    if weight:
        f.setWeight(QFont.Weight(weight))
    return f


def text_width(f: QFont, text: str) -> int:
    return QFontMetrics(f).horizontalAdvance(text)


def draw_text(
    p: QPainter,
    rect: QRectF,
    text: str,
    f: QFont,
    colour: str,
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
) -> bool:
    """One line, ending in "…" when it does not fit. True if it was cut."""
    p.setFont(f)
    p.setPen(QColor(colour))
    shown = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(int(rect.width()), 0))
    p.drawText(rect, (align | Qt.AlignmentFlag.AlignVCenter).value, shown)
    return shown != text


def wrapped_height(f: QFont, text: str, width: int) -> int:
    flags = Qt.TextFlag.TextWordWrap.value
    return QFontMetrics(f).boundingRect(QRect(0, 0, max(width, 1), 10_000), flags, text).height()


def draw_wrapped(p: QPainter, rect: QRectF, text: str, f: QFont, colour: str) -> None:
    p.setFont(f)
    p.setPen(QColor(colour))
    p.drawText(rect, Qt.TextFlag.TextWordWrap.value, text)


# ------------------------------------------------------------------------------------------ marks

# strokes and shapes in a 16 x 16 square
_LINES = {
    "ok": (((2.5, 8.5), (6, 12), (13.5, 4)),),
    "plus": (((8, 2), (8, 14)), ((2, 8), (14, 8))),
    "close": (((3, 3), (13, 13)), ((13, 3), (3, 13))),
    "open": (((4.5, 8), (11.5, 8)),),
    "advice": (((8, 2), (14, 8), (8, 14), (2, 8), (8, 2)),),
    "flip": (
        ((2, 5.5), (13, 5.5)),
        ((10, 2.5), (13, 5.5), (10, 8.5)),
        ((14, 10.5), (3, 10.5)),
        ((6, 7.5), (3, 10.5), (6, 13.5)),
    ),
    "back": (((6, 3), (2, 7), (6, 11)), ((2, 7), (11, 7), (14, 10), (14, 13), (7, 13))),
    # the answers' own marks, by their character in ANSWERS
    "=": (((3, 5.5), (13, 5.5)), ((3, 10.5), (13, 10.5))),
    "⚠": (((8, 2), (14.5, 14), (1.5, 14), (8, 2)), ((8, 6), (8, 9.5)), ((8, 10.5), (8, 12.2))),
}
_STAR = "8,1 10,5.7 15,6.2 11.2,9.5 12.4,14.5 8,11.9 3.6,14.5 4.8,9.5 1,6.2 6,5.7"
_FILLS = {
    "guide": _STAR,
    "up": "8,2 14,10 10,10 10,14 6,14 6,10 2,10",
    "prev": "11,2 11,14 3,8",
    "next": "5,2 5,14 13,8",
    "extra": "3,3 13,3 13,13 3,13",
    "★": _STAR,
    "▲": "8,2.5 14.5,13.5 1.5,13.5",
    "▼": "1.5,2.5 14.5,2.5 8,13.5",
    "◆": "8,1.5 14.5,8 8,14.5 1.5,8",
    "⏳": "2.5,1.5 13.5,1.5 8,8 13.5,14.5 2.5,14.5 8,8",
}
_GLYPHS = ("★", "▲", "▼", "◆", "=", "⏳", "?", "⚠")


def paint_mark(p: QPainter, kind: str, x: float, y: float, side: float, colour: str) -> None:
    """A source or state mark as paths, so no glyph has to exist in the font."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.scale(side / 16, side / 16)
    ink = QColor(colour)
    pen = QPen(ink, 2)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    ring = QRectF(2.5, 2.5, 11, 11)
    if kind in _FILLS:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        points = [QPointF(*map(float, pair.split(","))) for pair in _FILLS[kind].split()]
        p.drawPolygon(QPolygonF(points))
    elif kind in _LINES:
        for stroke in _LINES[kind]:
            p.drawPolyline([QPointF(*pt) for pt in stroke])
    elif kind in ("get", "part"):
        p.drawEllipse(ring)
        if kind == "part":
            p.setBrush(ink)
            p.drawPie(ring, 90 * 16, 180 * 16)
    elif kind == "later":
        pen.setDashPattern([1.3, 1.2])
        p.setPen(pen)
        p.drawEllipse(ring)
    elif kind in ("unknown", "help", "?"):
        if kind == "help":
            p.setPen(QPen(ink, 1.4))
            p.drawEllipse(QRectF(1.5, 1.5, 13, 13))
        path = QPainterPath(QPointF(5.7, 6.2))
        path.cubicTo(QPointF(5.7, 2.8), QPointF(10.5, 2.8), QPointF(10.5, 6.2))
        path.cubicTo(QPointF(10.5, 8), QPointF(8, 8), QPointF(8, 10))
        p.setPen(QPen(ink, 1.7))
        p.drawPath(path)
        p.fillRect(QRectF(7.1, 11, 1.8, 1.8), ink)
    elif kind == "wait":
        for left in (1.5, 6.5, 11.5):
            p.fillRect(QRectF(left, 7, 3, 3), ink)
    p.restore()


def paint_pip(p: QPainter, kind: str, x: float, y: float, dpr: float) -> None:
    """The Skills page's cut stones (`skilllist.Pip`), plus a dashed ring for "later", which
    would otherwise differ from "to add" by colour alone."""
    if kind == "later":
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(IRON), 2)
        pen.setDashPattern([1.3, 1.1])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(x + 1, y + 1, PIP_OPEN - 2, PIP_OPEN - 2))
        p.restore()
        return
    n = PIP_FULL if kind in ("full", "extra") else PIP_OPEN
    colour = {"full": BONE_2, "extra": BONE_2, "hollow": WARN, "half": WARN}[kind]
    image = symbol_image(f"pip-{kind}", n, n, colour, dpr)
    p.drawImage(QPointF(x + (PIP_OPEN - n) / 2, y + (PIP_OPEN - n) / 2), image)


# ------------------------------------------------------------------------------------- view data


@dataclass(frozen=True)
class Head:
    mark: str  # guide | advice
    source: str
    of: str


@dataclass(frozen=True)
class Row:
    title: str
    sub: str = ""
    kind: str = "row"  # row | tall | first
    step: str = ""  # "1" on Next
    mark: str = ""
    mark_colour: str = BONE_2
    figure: str = ""  # "63 / 75%", left of the title
    figure_colour: str = BAD
    slot: str = ""
    colour: str = BONE
    weight: int = 600
    right: str = ""
    right_colour: str = BONE_2
    chip: str = ""
    pips: tuple[str, ...] | None = None  # not None: the row keeps the pip and word columns
    octagon: tuple[str, bool] | None = None  # number, can be taken now
    points: tuple[str, str] | None = None  # "2 points", "now"
    action: tuple | None = None  # None: not a button, no hover
    spoken: str = ""
    short: str = ""  # used when the title does not fit
    short_sub: str = ""
    full: str = ""  # always in the tooltip: a slot's full name where the column shortens it
    button: str = ""  # a small button at the right, with its own action
    press: tuple | None = None


@dataclass(frozen=True)
class MoreLine:
    lead: str
    links: tuple[tuple[str, str], ...]  # (text, view)


@dataclass(frozen=True)
class State:
    headline: str
    line: str
    mark: str = "unknown"
    mark_colour: str = BONE_2
    extra: str = ""  # a second, smaller line
    extra_colour: str = BONE_2
    button: str = ""
    action: tuple | None = None
    primary: bool = False
    other: str = ""  # a second button: the other answer
    other_action: tuple | None = None


@dataclass(frozen=True)
class Note:
    text: str


@dataclass(frozen=True)
class Figures:
    cells: tuple[tuple[str, str, str], ...]  # value, label, colour


@dataclass(frozen=True)
class Key:
    entries: tuple[tuple[str, str], ...]  # (pip kind, word)


@dataclass(frozen=True)
class WalkDoll:
    """The gear as the inventory lays it out, while it is being copied."""

    slots: tuple[tuple[str, bool], ...]  # (slot, known)
    next: str | None


@dataclass(frozen=True)
class Section:
    items: tuple
    dashed: bool = False  # Advice: a dashed left edge


@dataclass(frozen=True)
class PopLine:
    text: str
    mark: str = ""
    mark_colour: str = BONE_2
    colour: str = BONE
    right: str = ""
    right_colour: str = BONE_2
    small: bool = False
    bold: bool = False


@dataclass(frozen=True)
class PopCompare:
    """A line in three columns: a guide mod, the worn item's value and the new one's."""

    text: str
    cells: tuple[tuple[str, str, str], tuple[str, str, str]]  # mark, its colour, value
    small: bool = False
    right: str = ""  # as PopLine, for the spoken name


@dataclass(frozen=True)
class Pop:
    title: str
    lines: tuple[PopLine | PopCompare, ...]
    mark: str = ""


@dataclass
class View:
    sections: tuple[Section, ...]
    pops: dict[Hashable, Pop] = field(default_factory=dict)


# ---------------------------------------------------------------------------------- item widgets


class Item(QAbstractButton):
    """One painted line of a stone. Never takes focus: the game keeps the keyboard."""

    def __init__(self, parent: QWidget, spec, m: Metrics) -> None:
        super().__init__(parent)
        self.m, self.spec, self.open = m, None, False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.set_spec(spec)

    def set_spec(self, spec) -> None:
        if spec != self.spec:
            self.spec = spec
            self.apply()
            self.update()

    def apply(self) -> None:
        pass

    def set_open(self, on: bool) -> None:
        if on != self.open:
            self.open = on
            self.update()

    def height_for(self, width: int) -> int:
        raise NotImplementedError

    def hitButton(self, pos) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if getattr(self.spec, "action", None) is None:
            event.ignore()  # a plain line: the press reaches the panel and closes a pop-up
        else:
            super().mousePressEvent(event)


class HeadItem(Item):
    def apply(self) -> None:
        self.setText(f"{self.spec.source} {self.spec.of}")

    def _under(self, width: int) -> bool:
        k = self.m.k
        used = 37 + text_width(face(Role.HEADING, k), self.spec.source) + 2
        return used + text_width(face(Role.SMALL, k), self.spec.of) > width - 6

    def height_for(self, width: int) -> int:
        return self.m.sh + (16 if self._under(width) else 0)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k = QPainter(self), self.m.k
        under = self._under(self.width())
        h = self.height() - (16 if under else 0)
        paint_mark(p, self.spec.mark, 11, (h - 14) / 2, 14, BONE)
        heading = face(Role.HEADING, k)
        x, width = 31, text_width(heading, self.spec.source) + 2
        draw_text(p, QRectF(x, 0, width, h), self.spec.source, heading, BONE)
        x += width + 6
        room = QRectF(x, 0, self.width() - x - 6, h)
        if under:
            room = QRectF(31, h - 4, self.width() - 37, 16)
        cut = draw_text(p, room, self.spec.of, face(Role.SMALL, k), BONE_2)
        self.setToolTip(self.spec.of if cut else "")


class RowItem(Item):
    activated = Signal(tuple)
    button: Button | None = None

    def apply(self) -> None:
        s = self.spec
        if self.button is not None:
            self.button.hide()
            self.button.deleteLater()
            self.button = None
        if s.button:
            self.button = Button(self, "small", k=self.m.k)
            self.button.setText(s.button)
            self.button.setAccessibleName(f"{s.button}: {s.title}")
            self.button.clicked.connect(lambda _=False: self.activated.emit(self.spec.press))
            self.button.show()
            self._place()
        words = (s.step, s.figure, s.slot, s.title, s.sub, s.right, s.chip)
        self.setText(" ".join(w for w in (*words, *(s.points or ())) if w))
        self.setAccessibleName(s.spoken or ", ".join(w for w in words if w))

    def height_for(self, width: int) -> int:
        kind = self.spec.kind
        return {"row": self.m.row, "tall": self.m.tall, "first": self.m.first}[kind]

    def _place(self) -> None:
        if self.button is not None:
            wide, high = self.button.width_for(), min(round(26 * self.m.k), self.height() - 2)
            edge = 12 if self.spec.kind == "first" else 6
            self.button.setGeometry(
                self.width() - edge - wide, (self.height() - high) // 2, wide, high
            )

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._place()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, s, k = QPainter(self), self.spec, self.m.k
        w, h = self.width(), self.height()
        x, end = 11, w - 6
        hover = s.action is not None and (self.underMouse() or self.open)
        if s.kind == "first":
            p.fillRect(QRect(6, 0, w - 12, h), QColor(BLOCK_HI))
            x, end = 17, w - 12
        elif hover:
            p.fillRect(self.rect(), QColor(BLOCK_HI))
        if hover:
            p.fillRect(QRect(6 if s.kind == "first" else 0, 0, 2, h), QColor(EMBER))
        cut = False
        if s.step:
            big = face(Role.FIGURE if s.kind == "first" else Role.VALUE, k)
            colour = BONE if s.kind == "first" else BONE_2
            draw_text(p, QRectF(x, 0, 20, h), s.step, big, colour, Qt.AlignmentFlag.AlignHCenter)
            x += 28
        if s.octagon:
            x += self._octagon(p, x, h) + 8
        if s.mark:
            paint_mark(p, s.mark, x, (h - 16 * k) / 2, 16 * k, s.mark_colour)
            x += round(16 * k) + 8
        if s.figure:
            number = face(Role.VALUE, k)
            width = max(round(74 * k), text_width(number, s.figure))
            draw_text(p, QRectF(x, 0, width, h), s.figure, number, s.figure_colour)
            x += width + 8
        if s.slot:
            body = face(Role.BODY, k)
            width = max(round(62 * k), text_width(body, s.slot))  # "Weapon II" is just over
            cut |= draw_text(p, QRectF(x, 0, width, h), s.slot, body, BONE_2)
            x += width + 8
        end = self._right(p, end, h)
        room = max(end - x, 0)
        first = s.kind == "first"
        title = face(Role.FIGURE, k) if first else face(Role.BODY, k, s.weight)
        sub = face(Role.BODY, k)
        name, under = s.title, s.sub
        if s.short and text_width(title, name) > room:
            name = s.short
        if s.short_sub and text_width(sub, under) > room:
            under = s.short_sub
        if under:
            top_h, sub_h = QFontMetrics(title).height(), QFontMetrics(sub).height()
            top = (h - top_h - sub_h) / 2
            cut |= draw_text(p, QRectF(x, top, room, top_h), name, title, s.colour)
            cut |= draw_text(p, QRectF(x, top + top_h, room, sub_h), under, sub, BONE_2)
        else:
            cut |= draw_text(p, QRectF(x, 0, room, h), name, title, s.colour)
        said = "\n".join(filter(None, (s.title, s.sub))) if cut else ""
        self.setToolTip("\n".join(filter(None, (s.full, said))))

    def _right(self, p: QPainter, end: int, h: int) -> int:
        """Draws what stands at the right and returns where the title must stop."""
        s, k = self.spec, self.m.k
        small = face(Role.SMALL, k)
        right = Qt.AlignmentFlag.AlignRight
        if self.button is not None:
            end = self.button.x() - 8
        if s.points:
            bold = face(Role.SMALL, k, 600)
            width = max(text_width(bold, s.points[0]), text_width(small, s.points[1]))
            line = QFontMetrics(small).height()
            top = (h - 2 * line) / 2
            draw_text(p, QRectF(end - width, top, width, line), s.points[0], bold, BONE, right)
            draw_text(
                p, QRectF(end - width, top + line, width, line), s.points[1], small, BONE_2, right
            )
            return end - width - 8
        if s.pips is not None:
            column = round(78 * k)
            if not s.chip:
                draw_text(
                    p, QRectF(end - column, 0, column, h), s.right, small, s.right_colour, right
                )
                end -= column + 8
        if s.chip:
            width, high = text_width(small, s.chip) + 14, round(20 * k)
            box = QRect(end - width, (h - high) // 2, width, high)
            p.fillRect(box, QColor(IRON))
            p.fillRect(box.adjusted(1, 1, -1, -1), QColor(PIT))
            draw_text(p, QRectF(box), s.chip, small, BONE, Qt.AlignmentFlag.AlignHCenter)
            end -= width + 8
        elif s.right and s.pips is None:
            width = text_width(small, s.right) + 1
            draw_text(p, QRectF(end - width, 0, width, h), s.right, small, s.right_colour, right)
            end -= width + 8
        if s.pips:
            shown = s.pips[:MAX_PIPS]
            more = f"+{len(s.pips) - MAX_PIPS}" if len(s.pips) > MAX_PIPS else ""
            if more:
                width = text_width(small, more) + 1
                draw_text(p, QRectF(end - width, 0, width, h), more, small, BONE_2)
                end -= width + 4
            end -= len(shown) * (PIP_OPEN + 4) - 4
            for i, kind in enumerate(shown):
                at = end + i * (PIP_OPEN + 4)
                paint_pip(p, kind, at, (h - PIP_OPEN) / 2, self.devicePixelRatioF())
            end -= 8
        return end

    def _octagon(self, p: QPainter, x: int, h: int) -> int:
        number, now = self.spec.octagon
        side = round(26 * self.m.k)
        c, y = side * 0.27, (h - side) / 2
        pts = [(c, 0), (side - c, 0), (side, c), (side, side - c)]
        pts += [(side - c, side), (c, side), (0, side - c), (0, c)]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(WARN if now else IRON), 2)
        if not now:
            pen.setDashPattern([1.5, 1.2])
        p.setPen(pen)
        p.setBrush(QColor(PIT))
        p.drawPolygon(QPolygonF([QPointF(x + dx, y + dy) for dx, dy in pts]))
        p.restore()
        box = QRectF(x, y, side, side)
        value = face(Role.BODY, self.m.k, 600)
        draw_text(p, box, number, value, BONE, Qt.AlignmentFlag.AlignHCenter)
        return side


class Button(QAbstractButton):
    """A small painted button: an icon, or a text (`link`, `small`, `plain`, `primary`)."""

    def __init__(self, parent: QWidget, style: str, mark: str = "", k: float = 1.0) -> None:
        super().__init__(parent)
        self.style_, self.mark, self.k = style, mark, k
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.style_ in ("small", "plain", "primary"):
            event.accept()  # one press, one answer: the next row's button is here by now
        else:
            super().mouseDoubleClickEvent(event)

    def width_for(self) -> int:
        pad = {"link": 8, "small": 18}.get(self.style_, 28)
        return text_width(face(Role.BODY, self.k), self.text()) + pad

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        hover = self.isEnabled() and self.underMouse()
        if self.style_ in ("small", "plain", "primary"):
            fill, edge = (OXBLOOD, CRIMSON) if self.style_ == "primary" else (PIT, IRON)
            p.fillRect(self.rect(), QColor(EMBER if hover else edge))
            p.fillRect(self.rect().adjusted(1, 1, -1, -1), QColor(fill))
        elif hover:
            p.setPen(QColor(EMBER))
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self.mark:
            colour = BONE if hover else BONE_2 if self.isEnabled() else IRON
            side = 16
            paint_mark(
                p,
                self.mark,
                (self.width() - side) / 2,
                (self.height() - side) / 2,
                side,
                colour,
            )
            return
        f = face(Role.SMALL if self.style_ == "link" else Role.BODY, self.k)
        f.setUnderline(self.style_ == "link")
        quiet = self.style_ == "link" and not hover or not self.isEnabled()
        colour = BONE_2 if quiet else BONE
        draw_text(p, QRectF(self.rect()), self.text(), f, colour, Qt.AlignmentFlag.AlignHCenter)


class MoreItem(Item):
    activated = Signal(tuple)

    def apply(self) -> None:
        for child in self.findChildren(Button, options=Qt.FindChildOption.FindDirectChildrenOnly):
            child.hide()
            child.deleteLater()
        self.links = []
        for text, view in self.spec.links:
            button = Button(self, "link", k=self.m.k)
            button.setText(text)
            button.clicked.connect(lambda _=False, v=view: self.activated.emit(("view", v)))
            button.show()
            self.links.append(button)
        self.setText(" ".join([self.spec.lead, *(t for t, _ in self.spec.links)]))
        self._place()

    def _place(self) -> None:
        x = 11 + text_width(face(Role.SMALL, self.m.k), self.spec.lead) + 6
        for button in self.links:
            button.setGeometry(x, 1, button.width_for(), 28)
            x += button.width() + 8

    def height_for(self, width: int) -> int:
        return 30

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        lead = face(Role.SMALL, self.m.k)
        draw_text(p, QRectF(11, 1, self.width() - 11, 28), self.spec.lead, lead, BONE_2)


class StateItem(Item):
    activated = Signal(tuple)
    button: Button | None = None
    other: Button | None = None

    def apply(self) -> None:
        s = self.spec
        for old in filter(None, (self.button, self.other)):
            old.hide()
            old.deleteLater()
        self.button = self._made(s.button, "primary" if s.primary else "plain", s.action)
        self.other = self._made(s.other, "plain", s.other_action)
        self.setText(" ".join(w for w in (s.headline, s.line, s.extra) if w))

    def _made(self, text: str, style: str, action: tuple | None) -> Button | None:
        if not text:
            return None
        button = Button(self, style, k=self.m.k)
        button.setText(text)
        button.setAccessibleName(f"{text}: {self.spec.headline}" if self.spec.other else text)
        button.clicked.connect(lambda _=False: self.activated.emit(action))
        button.show()
        return button

    def _layout(self, width: int) -> tuple[list[tuple[int, int]], int]:
        """(top, height) of the headline, line, extra line and button, and the whole height."""
        s, k, inner = self.spec, self.m.k, width - 28
        parts = [
            wrapped_height(face(Role.FIGURE, k), s.headline, inner - 28),
            wrapped_height(face(Role.BODY, k), s.line, inner) if s.line else 0,
            wrapped_height(face(Role.SMALL, k), s.extra, inner) if s.extra else 0,
            32 if s.button else 0,
        ]
        y, out = 8, []
        for part in parts:
            out.append((y, part))
            y += part + 6 if part else 0
        return out, y + 4

    def height_for(self, width: int) -> int:
        return self._layout(width)[1]

    def resizeEvent(self, event) -> None:  # noqa: N802
        if self.button:
            top = self._layout(self.width())[0][3][0]
            self.button.setGeometry(14, top, self.button.width_for(), 32)
            if self.other:
                x = 14 + self.button.width() + 8
                self.other.setGeometry(x, top, self.other.width_for(), 32)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, s, k = QPainter(self), self.spec, self.m.k
        (head, line, extra, _), _total = self._layout(self.width())
        inner = self.width() - 28
        paint_mark(p, s.mark, 14, head[0] + 3, 20, s.mark_colour)
        draw_wrapped(
            p,
            QRectF(42, head[0], inner - 28, head[1]),
            s.headline,
            face(Role.FIGURE, k),
            BONE,
        )
        draw_wrapped(p, QRectF(14, line[0], inner, line[1]), s.line, face(Role.BODY, k), BONE_2)
        if s.extra:
            rect = QRectF(14, extra[0], inner, extra[1])
            draw_wrapped(p, rect, s.extra, face(Role.SMALL, k), s.extra_colour)


class NoteItem(Item):
    def apply(self) -> None:
        self.setText(self.spec.text)

    def height_for(self, width: int) -> int:
        return wrapped_height(face(Role.SMALL, self.m.k), self.spec.text, width - 22) + 12

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        rect = QRectF(11, 6, self.width() - 22, self.height() - 12)
        draw_wrapped(QPainter(self), rect, self.spec.text, face(Role.SMALL, self.m.k), BONE_2)


class FiguresItem(Item):
    def apply(self) -> None:
        self.setText(" ".join(f"{value} {label}" for value, label, _ in self.spec.cells))

    def height_for(self, width: int) -> int:
        big, small = face(Role.FIGURE, self.m.k), face(Role.SMALL, self.m.k)
        return QFontMetrics(big).height() + QFontMetrics(small).height() + 14

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k = QPainter(self), self.m.k
        big, small = face(Role.FIGURE, k), face(Role.SMALL, k)
        top_h, low_h = QFontMetrics(big).height(), QFontMetrics(small).height()
        width = (self.width() - 22 - 4) // 2
        for i, (value, label, colour) in enumerate(self.spec.cells):
            box = QRect(11 + i * (width + 4), 2, width, top_h + low_h + 6)
            p.fillRect(box, QColor(IRON_DIM))
            p.fillRect(box.adjusted(1, 1, -1, -1), QColor(PIT))
            x, inner = box.x() + 8, width - 12
            draw_text(p, QRectF(x, box.y() + 3, inner, top_h), value, big, colour)
            draw_text(p, QRectF(x, box.y() + 3 + top_h, inner, low_h), label, small, BONE_2)


class KeyItem(Item):
    def apply(self) -> None:
        self.setText(" ".join(word for _, word in self.spec.entries))

    def _places(self, width: int) -> list[tuple[int, int]]:
        small = face(Role.SMALL, self.m.k)
        x, y, out = 11, 4, []
        for _, word in self.spec.entries:
            need = PIP_OPEN + 5 + text_width(small, word)
            if x > 11 and x + need > width - 6:
                x, y = 11, y + 20
            out.append((x, y))
            x += need + 12
        return out

    def height_for(self, width: int) -> int:
        return self._places(width)[-1][1] + 24

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, small = QPainter(self), face(Role.SMALL, self.m.k)
        for (kind, word), (x, y) in zip(self.spec.entries, self._places(self.width()), strict=True):
            paint_pip(p, kind, x, y + 4, self.devicePixelRatioF())
            rect = QRectF(x + PIP_OPEN + 5, y, text_width(small, word) + 2, 20)
            draw_text(p, rect, word, small, BONE_2)


class WalkDollItem(Item):
    """Known slots lit, the next one in ember, the others dashed. No words: the line under it
    names the slot."""

    def apply(self) -> None:
        known = [slot for slot, on in self.spec.slots if on]
        self.setText(f"{len(known)} of {len(self.spec.slots)} copied")

    def _scale(self, width: int) -> float:
        return (width - 32) / FOOTPRINT[0]

    def height_for(self, width: int) -> int:
        foot = max(slot_rect(slot, self._scale(width)).bottom() for slot in _WALK_SLOTS)
        return foot + 25

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, dpr = QPainter(self), self.devicePixelRatioF()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for slot, known in self.spec.slots:
            r = slot_rect(slot, self._scale(self.width())).translated(16, 12)
            waits = slot == self.spec.next
            p.fillRect(r, QColor(BLOCK_HI if known else PIT))
            ink = BONE if known else EMBER if waits else IRON_DIM
            symbol = symbol_for(slot, None)
            image = symbol_image(symbol, max(r.width() - 6, 1), max(r.height() - 6, 1), ink, dpr)
            p.drawImage(r.topLeft() + QPoint(3, 3), image)
            if known:
                p.fillPath(frame_path(QRectF(r), "Normal", 1), QColor(BONE_2))
            else:
                path = dashed_path(QRectF(0, 0, r.width(), r.height()), 2 if waits else 1)
                p.fillPath(path.translated(r.topLeft()), QColor(EMBER if waits else IRON))


_WALK_SLOTS = tuple(s for s in PAPERDOLL if not s.startswith(("Flask", "Charm")))


def walk_view(walk: Walk) -> View:
    """The overlay while gear is copied: what is known, and what to point at now."""
    if walk.next is None:
        state = State("All copied", "Next: your gems, in poe-coach.", "ok", GOOD)
    else:
        said = walk.note or "Any order is fine."
        colour = (BAD if walk.error else GOOD) if walk.note else BONE_2
        if walk.error:
            said = f"✕ {said}"
        how = "Point at it, press Ctrl+C"
        state = State(walk.words, how, "next", EMBER, extra=said, extra_colour=colour)
    return View((Section((WalkDoll(walk.slots, walk.next),)), Section((state,))))


_WIDGETS: dict[type, type[Item]] = {
    WalkDoll: WalkDollItem,
    Head: HeadItem,
    Row: RowItem,
    MoreLine: MoreItem,
    State: StateItem,
    Note: NoteItem,
    Figures: FiguresItem,
    Key: KeyItem,
}


# ----------------------------------------------------------------------------- the body and pop-up


class _Slab(Stone):
    def __init__(self) -> None:
        super().__init__()
        self.dashed = False

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.dashed:
            p = QPainter(self)
            p.setClipRect(0, 0, 2, self.height())
            p.fillPath(dashed_path(QRectF(0, 0, 2, self.height()), 2), QColor(IRON))


class _Cover(QWidget):
    """Hides the rows that do not fit whole; says how many are below, its gouge that there is
    more."""

    text = ""
    k = 1.0

    def text_fits(self) -> bool:
        return self.height() - 3 >= QFontMetrics(face(Role.SMALL, self.k)).height()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PIT))
        if self.text and self.text_fits():  # a sliver keeps the gouge alone, never cut letters
            box = QRectF(0, 0, self.width(), self.height() - 3)
            small, mid = face(Role.SMALL, self.k), Qt.AlignmentFlag.AlignHCenter
            draw_text(p, box, self.text, small, BONE_2, mid)
        paint_gouge(p, QRectF(11, self.height() - 3, self.width() - 22, 2))


class PopBox(QWidget):
    def __init__(self, parent: QWidget, pop: Pop, m: Metrics) -> None:
        super().__init__(parent)
        self.pop, self.m = pop, m
        self.setAccessibleName(
            ", ".join([pop.title, *(f"{ln.text} {ln.right}".strip() for ln in pop.lines)])
        )

    def _layout(self, width: int):
        """[(line, top, height, text width)] and the whole height; texts wrap, nothing is cut."""
        k = self.m.k
        inner = width - 24
        title = face(Role.BODY, k, 600)
        y = 10 + wrapped_height(title, self.pop.title, inner - (20 if self.pop.mark else 0)) + 4
        out = []
        columns = 2 * (self._column() + 8)
        for n, line in enumerate(self.pop.lines):
            f = self._face(line)
            if n and isinstance(line, PopCompare) != isinstance(self.pop.lines[n - 1], PopCompare):
                y += 4  # around the columns
            if isinstance(line, PopCompare):
                room = inner - columns
                high = max(wrapped_height(f, line.text, room), 18 if line.small else 22)
                out.append((line, y, high, room))
                y += high
                continue
            room = inner - (22 if line.mark else 0)
            if line.right:
                right = text_width(face(Role.SMALL, k), line.right) + 8
                if right < room / 2 or text_width(f, line.text) <= room - right:
                    room -= right
            high = max(wrapped_height(f, line.text, room), 22 if not line.small else 18)
            if line.right and room == inner - (22 if line.mark else 0):
                high += 18  # the note on the right goes on its own line below
            out.append((line, y, high, room))
            y += high
        return out, y + 10

    def _face(self, line: PopLine | PopCompare) -> QFont:
        bold = 600 if getattr(line, "bold", False) else None
        return face(Role.SMALL if line.small else Role.BODY, self.m.k, bold)

    def _column(self) -> int:
        """The width both value columns share: the widest cell."""
        return max(
            (
                text_width(self._face(line), value) + (19 if mark else 0) + 1
                for line in self.pop.lines
                if isinstance(line, PopCompare)
                for mark, _, value in line.cells
            ),
            default=0,
        )

    def height_for(self, width: int) -> int:
        return self._layout(width)[1]

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.accept()  # a press in the box keeps it open

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k, w = QPainter(self), self.m.k, self.width()
        p.fillRect(self.rect(), QColor(IRON))
        p.fillRect(self.rect().adjusted(2, 2, -2, -2), QColor(BLOCK_HI))
        rows, _ = self._layout(w)
        x = 12
        title = face(Role.BODY, k, 600)
        if self.pop.mark:
            paint_mark(p, self.pop.mark, x, 12, 14, BONE)
            x += 20
        high = wrapped_height(title, self.pop.title, w - x - 12)
        draw_wrapped(p, QRectF(x, 10, w - x - 12, high), self.pop.title, title, BONE)
        for line, top, height, room in rows:
            x = 12
            f = self._face(line)
            if isinstance(line, PopCompare):
                draw_wrapped(p, QRectF(x, top + 1, room, height), line.text, f, BONE_2)
                column = self._column()
                for n, (mark, colour, value) in enumerate(line.cells):
                    at = w - 12 - (2 - n) * column - (1 - n) * 8
                    if mark:
                        paint_mark(p, mark, at, top + 4, 14, colour)
                        at += 19
                    ink = BONE if mark else BONE_2
                    draw_text(p, QRectF(at, top + 1, column, 20), value, f, ink)
                continue
            if line.mark:
                paint_mark(p, line.mark, x, top + 3, 15, line.mark_colour)
                x += 22
            text = wrapped_height(f, line.text, room)
            draw_wrapped(p, QRectF(x, top + 1, room, text), line.text, f, line.colour)
            if line.right:
                below = height >= text + 18 and room == w - 24 - (22 if line.mark else 0)
                y = top + text if below else top
                rect = QRectF(12, y, w - 24, 18 if below else 22)
                small = face(Role.SMALL, k)
                right = Qt.AlignmentFlag.AlignRight
                draw_text(p, rect, line.right, small, line.right_colour, right)


class _PopLayer(QWidget):
    """An opaque PIT strip the full width of the body, so no sliver of a row shows beside the
    box. A press on it beside the box closes the pop-up."""

    dismissed = Signal()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(PIT))

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.accept()
        self.dismissed.emit()


class Body(QWidget):
    """The stones of the current view. Scrolls by whole rows, holds at most one pop-up."""

    activated = Signal(tuple)  # a row, link or button was pressed: its action
    pop_changed = Signal(bool)  # a pop-up opened or closed

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.m = metrics_for(1920, 1080)
        self.view = View(())
        self._slabs: list[tuple[_Slab, list[Item]]] = []
        self._tops: list[int] = [0]  # scroll stops: the top of every item
        self._edges: list[int] = [0]  # the bottom of every item and stone, unscrolled
        self._content = QWidget(self)
        self._height = 0
        self._step = 0
        self._cover = _Cover(self)
        self._cover.hide()
        self.layer: _PopLayer | None = None
        self.box: PopBox | None = None
        self.pop_key: Hashable = None

    # -- content ---------------------------------------------------------------------------------

    def set_metrics(self, m: Metrics) -> None:
        if m != self.m:
            self.m = m
            view, self.view = self.view, View(())
            self._clear()
            self.set_view(view)

    def set_view(self, view: View) -> None:
        if view.sections == self.view.sections and view.pops == self.view.pops:
            return
        same_rows = view.sections == self.view.sections
        shape = [[type(i) for i in s.items] for s in view.sections]
        have = [[type(i.spec) for i in items] for _, items in self._slabs]
        key, at_top = self.pop_key, self.box is not None and self._anchor(self.pop_key) is None
        self.close_pop()
        self.view = view
        if not same_rows:
            if shape == have:
                for section, (slab, items) in zip(view.sections, self._slabs, strict=True):
                    slab.dashed = section.dashed
                    for spec, item in zip(section.items, items, strict=True):
                        item.set_spec(spec)
            else:
                self._clear()
                self._build(view)
            self._arrange()
        if key in view.pops and (at_top or self._anchor(key) is not None):
            self.open_pop(key)

    def _clear(self) -> None:
        for slab, _ in self._slabs:
            slab.hide()
            slab.setParent(None)
            slab.deleteLater()
        self._slabs, self._step = [], 0

    def _build(self, view: View) -> None:
        for section in view.sections:
            slab = _Slab()
            slab.dashed = section.dashed
            slab.setParent(self._content)
            items = []
            for spec in section.items:
                item = _WIDGETS[type(spec)](slab, spec, self.m)
                if isinstance(item, (MoreItem, StateItem, RowItem)):
                    item.activated.connect(self.activated)
                if not isinstance(item, (MoreItem, StateItem)):
                    item.clicked.connect(lambda _=False, i=item: self.activated.emit(i.spec.action))
                items.append(item)
            slab.show()
            for item in items:
                item.show()
            self._slabs.append((slab, items))

    def _arrange(self) -> None:
        width, y = self.width(), 0
        tops, edges = [], []
        for n, (slab, items) in enumerate(self._slabs):
            top, inner = y, 1
            for item in items:
                high = item.height_for(width)
                item.setGeometry(1, inner, width - 1, high)
                tops.append(top + inner if inner > 1 else top)
                inner += high
                if not isinstance(item.spec, Head):  # never a heading with all its rows hidden
                    edges.append(top + inner)
            high = inner + 2
            if n == len(self._slabs) - 1:
                high = max(high, self.height() - top)  # the last stone reaches the foot
                last = items[-1]
                if isinstance(last.spec, Key):  # the key sits at the foot of its stone
                    last.move(1, high - last.height() - 1)
                    edges[-1] = top + high - 1
            slab.setGeometry(0, top, width, high)
            edges.append(top + high)
            y = top + high + 4
        self._tops, self._edges = tops or [0], sorted(set(edges)) or [0]
        content = max(y - 4, 0)
        used = max((e for e in self._edges), default=0)
        # the last stone's empty foot needs no scrolling
        if self._slabs:
            slab, items = self._slabs[-1]
            used = slab.y() + max(i.y() + i.height() for i in items) + 1
        self._height = used
        self._content.setGeometry(0, 0, width, max(content, self.height()))
        self._scroll_to(self._step)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.close_pop()
        self._arrange()

    # -- scrolling -------------------------------------------------------------------------------

    def _stops(self) -> list[int]:
        """Scroll offsets: item tops, up to the first that shows the last item."""
        if self._height <= self.height():
            return [0]
        out = [0]
        for top in self._tops[1:]:
            out.append(top)
            if self._height - top <= self.height() - 6:
                break
        return out

    def _scroll_to(self, step: int) -> None:
        stops = self._stops()
        self._step = max(0, min(step, len(stops) - 1))
        offset = stops[self._step]
        self._content.move(0, -offset)
        more = self._height - offset > self.height()
        if more:
            room = self.height() - 6
            fit = max((e - offset for e in self._edges if 0 <= e - offset <= room), default=room)
            self._cover.setGeometry(0, fit, self.width(), self.height() - fit)
            below = sum(
                isinstance(i.spec, Row) and i.parentWidget().y() + i.y() + i.height() - offset > fit
                for i in self.items()
            )
            self._cover.text = f"{below} more below" if below else ""
            self._cover.k = self.m.k
            self._cover.update()
            self._cover.raise_()
        self._cover.setVisible(more)

    def set_buttons(self, on: bool) -> None:
        for item in self.items():
            for button in item.findChildren(Button):
                button.setEnabled(on)

    def scroll_top(self) -> None:
        self._scroll_to(0)

    def can_scroll_down(self) -> bool:
        return not self._cover.isHidden()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.accept()
        delta = event.angleDelta().y()
        if delta:
            self.close_pop()
            self._scroll_to(self._step + (1 if delta < 0 else -1))

    # -- pop-ups ---------------------------------------------------------------------------------

    def items(self) -> list[Item]:
        return [item for _, items in self._slabs for item in items]

    def _anchor(self, key: Hashable) -> Item | None:
        for item in self.items():
            if getattr(item.spec, "action", None) == ("pop", key):
                return item
        return None

    def toggle_pop(self, key: Hashable) -> None:
        if key == self.pop_key:
            self.close_pop()
        else:
            self.open_pop(key)

    def _reveal(self, item: Item) -> None:
        """Scrolls by whole rows until the item is in sight."""
        top = item.parentWidget().y() + item.y()
        last = len(self._stops()) - 1
        while self._step < last:
            limit = self._cover.y() if not self._cover.isHidden() else self.height()
            if top + item.height() + self._content.y() <= limit:
                break
            self._scroll_to(self._step + 1)
        while self._step and top + self._content.y() < 0:
            self._scroll_to(self._step - 1)

    def open_pop(self, key: Hashable) -> None:
        self.close_pop()
        pop = self.view.pops.get(key)
        if pop is None:
            return
        anchor = self._anchor(key)
        width, body = self.width(), self.height()
        if anchor is not None:
            self._reveal(anchor)
        layer = _PopLayer(self)
        box = PopBox(layer, pop, self.m)
        high = min(box.height_for(width - 16), body - 4)
        offset = -self._content.y()
        limit = self._cover.y() if not self._cover.isHidden() else body
        edges = [0, *(e - offset for e in self._edges if 0 < e - offset <= body), body]
        if anchor is None:  # the key: top of the body, in every view
            start, end = 0, min((e for e in edges if e >= high + 4), default=body)
            y = 2
        else:
            anchor.set_open(True)
            row_top = anchor.parentWidget().y() + anchor.y() - offset
            row_end = row_top + anchor.height()
            if row_end + high + 4 <= limit:  # under its row
                start, end = (
                    row_end,
                    min((e for e in edges if e >= row_end + high + 4), default=body),
                )
                y = 2
            elif row_top - high - 4 >= 0:  # above it
                start = max(e for e in edges if e <= row_top - high - 4)
                end = row_top
                y = end - start - high - 2
            else:  # neither: the bottom of the body
                start, end = max(e for e in edges if e <= max(body - high - 4, 0)), body
                y = end - start - high - 2
        layer.setGeometry(0, start, width, end - start)
        box.setGeometry(8, y, width - 16, high)
        layer.dismissed.connect(self.close_pop)
        layer.show()
        box.show()
        layer.raise_()
        self.layer, self.box, self.pop_key = layer, box, key
        self.pop_changed.emit(True)

    def close_pop(self) -> None:
        if self.layer is None:
            return
        for item in self.items():
            item.set_open(False)
        self.layer.hide()
        self.layer.setParent(None)
        self.layer.deleteLater()
        self.layer = self.box = None
        self.pop_key = None
        self.pop_changed.emit(False)


# ----------------------------------------------------------------------------------------- views

_STATES = {
    "worn": ("ok", GOOD),
    "partial": ("part", WARN),
    "get": ("get", WARN),
    "later": ("later", BONE_2),
    "open": ("open", BONE_2),
    "unknown": ("unknown", BONE_2),
}
NO_STATS = "No set stats"  # the guide names a base at most
_MOD_MARKS = {"hit": ("ok", GOOD), "missing": ("get", WARN), "unknown": ("unknown", BONE_2)}


def plural(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def resistance(element: str) -> str:
    return f"{element.capitalize()} resistance"


# the services' weapon labels are sentences; the panel's slot column takes a word
_SHORT_SLOTS = {
    "Weapon 1": "Weapon",
    "Weapon 2": "Off hand",
    "Weapon 1 Swap": "Weapon II",
    "Weapon 2 Swap": "Off II",
    "Body Armour": "Body",
}


def slot_name(slot: str, label: str | None = None) -> str:
    return _SHORT_SLOTS.get(slot, label or slot)


def _full_name(slot: str, label: str) -> str:
    """For the tooltip, where the short slot word doesn't say which set it is."""
    return label if slot.endswith("Swap") else ""


def from_source(source: str | None, at: str | None) -> str:
    if source == "pob":
        return "From PoB"
    if source == "captured":
        return " ".join(filter(None, ("Captured", _ago(at) if at else "")))
    return ""


# ------------------------------------------------------------------- the last checked item's answer
# The card's own verdict in the card's own words: nothing here is worked out again.


def answer_of(last: LastItem | None) -> AnswerView | None:
    """None until the item has an answer."""
    if last is None or last.verdict is None or last.verdict.answer is None:
        return None
    return item_view(last.verdict, name=last.name)


def answer_word(view: AnswerView) -> tuple[str, str, str]:
    """(mark, "Better · Likely", colour)"""
    a = view.answer
    if a.lead is not Lead.BUILD:
        mark, word = GUIDE_WORDS[a.lead].split(" ", 1)
        return mark, word, BONE
    mark, word, _, colour = ANSWERS[a.outcome]
    return mark, " · ".join(filter(None, (word, certainty_word(view)))), colour


def current_answer(panel: GuidePanel) -> AnswerView | None:
    """The answer that still holds; none without numbers."""
    if not panel.answers or panel.last is None or not panel.last.current:
        return None
    return answer_of(panel.last)


def answer_figures(view: AnswerView) -> list[tuple[float, str]]:
    """The card's numbers, as "+6% DPS"."""
    return [
        (value, f"{pct_text(value)} {unit}")
        for value, unit in ((view.dps_pct, "DPS"), (view.ehp_pct, "EHP"))
        if value is not None
    ]


def _said(text: str, colour: str) -> PopLine:
    """A line of the card; the font has none of its marks, so the first one is painted."""
    mark = next((g for g in _GLYPHS if f"{g} " in text), "")
    return PopLine(text.replace(f"{mark} ", "") if mark else text, mark, colour, colour, small=True)


def _answer_pop(slot: str, label: str, view: AnswerView, row: GearRow | None) -> Pop:
    a = view.answer
    mark, word, colour = answer_word(view)
    numbers = (
        ""
        if a.outcome is Outcome.CANT_TELL
        else " · ".join(text for _, text in answer_figures(view))
    )
    lines: list[PopLine | PopCompare] = [
        PopLine(word, mark, colour, colour, right=numbers, right_colour=BONE, bold=True)
    ]
    if a.lead is Lead.BUILD:
        reason, ink, _ = row_a(a)
        lines += [_said(reason, ink)] if reason else []
        # the columns below count the guide's mods
        view = replace(view, guide_matches=None)
    if guide := row_b(view)[0]:
        lines.append(_said(guide, row_b(view)[1]))
    if a.lead is not Lead.BUILD:
        lines += [_said(w.text, WARN) for w in warnings_of(a)]
    if row and row.compare:
        lines.append(PopCompare("", (("", "", "You wear"), ("", "", "New")), small=True))
        hits = []
        for hit in ("worn_hit", "new_hit"):
            known = [getattr(c, hit) for c in row.compare]
            hits.append(DASH if None in known else f"{sum(known)} of {len(known)}")
        for c in row.compare:
            cells = []
            for value, hit in ((c.worn, c.worn_hit), (c.new, c.new_hit)):
                state = "unknown" if hit is None else "hit" if hit else "missing"
                cells.append((*_MOD_MARKS[state], DASH if value is None else value))
            lines.append(PopCompare(mod_words(c.text), tuple(cells)))
        lines.append(PopCompare("Guide mods", tuple(("", "", n) for n in hits), small=True))
    if row:
        lines += _wear_line(row)
    return Pop(f"{slot_name(slot, label)} · {view.name}", tuple(lines))


def _wear_line(row: GearRow) -> list[PopLine]:
    if not row.worn_name:
        return []
    source = from_source(row.worn_source, row.worn_at)
    text = " · ".join(filter(None, (f"You wear {row.worn_name}", source)))
    return [PopLine(text, colour=BONE_2, small=True)]


def _wanted(row: GearRow) -> str:
    """The unique, else "Rare". A slot without stats, a flask and a charm go by the base."""
    if row.unique or not row.base:
        return row.unique or "Rare"
    return row.base if not row.mods or row.slot.startswith(("Flask", "Charm")) else "Rare"


def _gear_status(row: GearRow) -> tuple[str, str, str]:
    """(word, colour, chip)"""
    if row.state == "later":
        return "", BONE_2, f"Lv {row.from_level}" if row.from_level else "Later"
    if row.state == "unknown":
        return "Copy item to check", BONE_2, ""
    if row.state == "get":
        return "Get", WARN, ""
    if row.state == "open":
        return NO_STATS, BONE_2, ""
    colour = GOOD if row.state == "worn" else WARN
    if row.total:
        return f"{row.hit} of {row.total} mods", colour, ""
    return "Worn", colour, ""


def _no_stats(base: str | None) -> list[PopLine]:
    """A slot the guide lists without a stat to look for."""
    said = PopLine("The guide lists no stats here", colour=BONE_2, small=True)
    return [PopLine(base), said] if base else [said]


def _gear_pop(row: GearRow) -> Pop:
    lines: list[PopLine] = []
    if row.unique:
        mark, colour = _STATES[row.state]
        kind = f"unique {row.base.lower()}" if row.base else "unique"
        if row.state == "later" and row.from_level:
            kind = f"from Lv {row.from_level}"
        lines.append(PopLine(row.unique, mark, colour, R_UNIQUE, kind))
        lines += [PopLine(text, colour=BONE_2, small=True) for text in hint_parts(row.hint)]
    else:
        lines += [PopLine(mod_words(mod.text), *_MOD_MARKS[mod.state]) for mod in row.mods]
        if row.more:
            lines.append(PopLine("Also in the guide", colour=BONE_2, small=True))
            lines += [
                PopLine(mod_words(mod.text), *_MOD_MARKS[mod.state], small=True) for mod in row.more
            ]
        if not row.mods:
            lines += _no_stats(row.base)
    if row.state == "unknown":
        lines.append(
            PopLine("Copy item to check: hover it in game, Ctrl+C", colour=BONE_2, small=True)
        )
    else:
        lines += _wear_line(row)
    return Pop(f"{slot_name(row.slot, row.label)} · the guide wants", tuple(lines))


def hint_words(hint: UniqueHint | None, level: int | None) -> list[str]:
    """What stands in the way of a unique, in a word or two each: its level, its price."""
    if hint is None:
        return []
    if hint.gone:
        return [GONE.lower()]
    above = hint.level is not None and (level is None or hint.level > level)
    return [*([f"Lv {hint.level}"] if above else []), *filter(None, (worth_text(hint.price)[0],))]


def question_view(q: Question) -> Section:
    """The one question of the moment, above everything else."""
    *said, yes, no = question_words(q)
    return Section(
        (
            State(
                *said,
                button=yes,
                action=("answer", q, True),
                primary=True,
                other=no,
                other_action=("answer", q, False),
            ),
        )
    )


def rewards_view(rewards: Sequence[Reward]) -> Section:
    """What the zone the player is in gives for good."""
    rows = [
        Row(
            r.who,
            f"Pick one of {r.choices}" if r.choices else r.text,
            "tall",
            mark="get",
            mark_colour=WARN,
            full=r.text if r.choices else "",
            button="Got it",
            press=("reward", r.key),
            spoken=f"{r.who}: {r.text}",
        )
        for r in rewards
    ]
    return Section((Head("guide", "In this area", "a reward you keep"), *rows))


def open_pop_for(slot: OpenSlot) -> Pop:
    line = PopLine(
        resistance(slot.element),
        "get",
        WARN,
        right=f"{slot.value} / {slot.cap}%",
        right_colour=BAD,
    )
    return Pop(f"{slot_name(slot.slot, slot.label)} · the guide leaves it open", (line,), "advice")


def gear_view(panel: GuidePanel) -> View:
    pops: dict[Hashable, Pop] = {}
    rows: list = [Head("guide", "Guide", "gear for this stage · what you wear")]
    for g in panel.gear:
        mark, mark_colour = _STATES[g.state]
        word, colour, chip = _gear_status(g)
        key = ("gear", g.slot)
        pops[key] = _gear_pop(g)
        rows.append(
            Row(
                _wanted(g),
                mark=mark,
                mark_colour=mark_colour,
                slot=slot_name(g.slot, g.label),
                full=_full_name(g.slot, g.label),
                colour=R_UNIQUE if g.unique else BONE_2,
                weight=600 if g.unique else 400,
                right=word,
                right_colour=colour,
                chip=chip,
                action=("pop", key),
                spoken=", ".join(
                    filter(
                        None,
                        (slot_name(g.slot, g.label), _wanted(g), word or chip or g.state),
                    )
                ),
            )
        )
    sections = [Section(tuple(rows))]
    if panel.open_slots:
        extra: list = [Head("advice", "Advice", "slots the guide leaves open")]
        for slot in panel.open_slots:
            key = ("open", slot.slot)
            pops[key] = open_pop_for(slot)
            extra.append(
                Row(
                    resistance(slot.element),
                    mark="advice",
                    slot=slot_name(slot.slot, slot.label),
                    right=f"{slot.value} / {slot.cap}%",
                    right_colour=BAD,
                    action=("pop", key),
                )
            )
        sections.append(Section(tuple(extra), dashed=True))
    if (view := current_answer(panel)) and (slot := view.answer.slot):
        row = next((g for g in panel.gear if g.slot == slot), None)
        label = next((x.label for x in (*panel.gear, *panel.open_slots) if x.slot == slot), slot)
        pops[item_pop_key(slot, pops)] = _answer_pop(slot, label, view, row)
    return View(tuple(sections), pops)


def item_pop_key(slot: str, pops: dict[Hashable, Pop]) -> Hashable:
    """The slot's own row; a slot without one opens at the top of the body."""
    return next((k for k in (("gear", slot), ("open", slot)) if k in pops), ("last", slot))


def _gem_kind(gem: GemRow, later: bool) -> str:
    if gem.state == "extra":
        return "extra"
    if gem.state in ("missing", "upgrade"):
        if later:
            return "later"
        return "half" if gem.state == "upgrade" else "hollow"
    return "later" if later and gem.state is None else "full"


def _skill_row(row: SkillRow, level: int | None, compared: bool) -> tuple[Row, Pop]:
    later = row.state == "later" or not_due(row, level)
    kinds = tuple(_gem_kind(g, later) for g in row.supports) if compared else ()
    add = sum(k == "hollow" for k in kinds)
    swap = sum(k == "half" for k in kinds)
    extra = sum(k == "extra" for k in kinds)
    word, colour, chip, pips = "", BONE_2, "", kinds
    if later and row.from_level:
        chip = f"Lv {row.from_level}"
    elif row.state == "missing" and compared:
        word, colour = "skill to add", WARN
    elif add:
        word, colour = f"{add} to add", WARN
    elif swap:
        word, colour = f"{swap} to swap", WARN
    elif extra:
        word = f"{extra} not in guide"
    if not compared:
        word, pips = plural(len(row.supports), "support"), ()
    lines = []
    for gem in row.supports:
        if not compared:
            lines.append(PopLine(gem.name))
            continue
        kind = _gem_kind(gem, later)
        mark, mark_colour, note = {
            "full": ("ok", GOOD, ""),
            "hollow": ("get", WARN, "add"),
            "half": ("get", WARN, f"replaces {gem.replaces}" if gem.replaces else "swap"),
            "later": ("later", BONE_2, f"Lv {row.from_level}" if row.from_level else "later"),
            "extra": ("extra", BONE_2, "not in the guide"),
        }[kind]
        lines.append(PopLine(gem.name, mark, mark_colour, right=note))
    spoken = f"{row.name}: {plural(len(row.supports), 'support')}"
    if word or chip:
        spoken += f", {word or f'later at {chip}'}"
    spec = Row(
        row.name,
        colour=BONE_2 if later else BONE,
        right=word,
        right_colour=colour,
        chip=chip,
        pips=pips,
        action=("pop", ("skill", row.name)),
        spoken=spoken,
    )
    return spec, Pop(f"{row.name} · supports", tuple(lines))


def skills_view(panel: GuidePanel) -> View:
    page = panel.skills
    if page is None:
        state = State("Not known yet", "Your skills have not been read yet.")
        return View((Section((Head("guide", "Guide", "skills and supports"), state)),))
    compared = page.missing not in ("no_build", "neither")
    pops: dict[Hashable, Pop] = {}
    sections = []
    changes = [c for c in page.changes if c.stage is None]
    if changes:
        rows: list = [Head("guide", "Guide", "change now")]
        for change in changes:
            mark, sub = "plus", f"to {change.skill}"
            title = f"Add {change.gem}"
            if change.kind == "add_skill":
                title, sub = f"Add {change.skill}", "new skill"
            elif change.kind == "upgrade_support":
                mark, title = "up", change.gem
                sub = f"replaces {change.replaces} on {change.skill}"
            short = ""
            if change.kind == "upgrade_support":
                short = f"replaces {change.replaces}"
            rows.append(
                Row(
                    title,
                    sub,
                    "tall",
                    short_sub=short,
                    mark=mark,
                    mark_colour=WARN,
                    action=("pop", ("skill", change.skill)),
                )
            )
        sections.append(Section(tuple(rows)))
    rows = [Head("guide", "Guide", "skills and supports")]
    swaps = False
    for skill in page.rows:
        if skill.state == "extra":
            continue  # not the guide's skill
        spec, pop = _skill_row(skill, panel.level, compared)
        swaps = swaps or "half" in (spec.pips or ())
        if page.build_at:
            source = f"Your gems · From PoB, {_ago(page.build_at)}"
            pop = Pop(pop.title, (*pop.lines, PopLine(source, colour=BONE_2, small=True)))
        rows.append(spec)
        pops[("skill", skill.name)] = pop
    if len(rows) == 1:
        rows.append(Note("The guide lists no skills for this stage."))
    elif compared:
        entries = [("full", "In use"), ("hollow", "Add")]
        entries += [("half", "Swap")] if swaps else []
        entries += [("later", "Later"), ("extra", "Not in guide")]
        rows.append(Key(tuple(entries)))
    sections.append(Section(tuple(rows)))
    return View(tuple(sections), pops)


_DIRECTIONS = {
    "n": "above",
    "ne": "up and right of",
    "e": "right of",
    "se": "down and right of",
    "s": "below",
    "sw": "down and left of",
    "w": "left of",
    "nw": "up and left of",
}
_NO_NEXT = {
    "complete": "Tree matches the guide",
    "no_route": "No route from your tree",
    "asc_full": "Ascendancy is full",
    "weapon_set": "Can't work out the next point",
    "no_class": "Can't work out the next point",
    "unknown_node": "Can't work out the next point",
}


def tree_view(panel: GuidePanel) -> View:
    page = panel.tree
    head = Head("guide", "Guide", "next points, in order")
    if page is None:
        return View((Section((head, State("Tree unknown", "Your tree has not been read yet."))),))
    # without a build there are no points to speak of
    built = panel.numbers != "no_build"
    used = "?" if page.used is None else str(page.used)
    left = "?" if page.left is None or not built else str(page.left)
    cells = (
        (used, "points used", BONE),
        (left, "to spend", WARN if page.left and built else BONE),
    )
    rows: list = [head, Figures(cells)]
    for number, run in enumerate(page.next[:3], 1):
        direction = ""
        if run.ref and run.direction:
            direction = f"{_DIRECTIONS[run.direction]} {run.ref}"
        now = run.now and built
        when = "now" if now else f"Lv {run.from_level}" if run.from_level else ""
        if not run.now and run.from_level and (panel.level or 0) >= run.from_level:
            when = "no points yet"  # the level is there, the points are not
        rows.append(
            Row(
                run.target or "Unnamed passive",
                direction,
                "tall",
                octagon=(str(number), now),
                points=(plural(run.points, "point"), when),
            )
        )
    if page.next:
        rows.append(Note("Search a name in the game's passive tree."))
    elif page.next_reason == "level" and page.next_level:
        rows.append(Note(f"Next point at Lv {page.next_level}"))
    elif page.next_reason == "log_incomplete":
        rows.append(State("Tree unknown", "Paste a PoB code to see your points."))
    elif page.next_reason in _NO_NEXT:
        rows.append(Note(_NO_NEXT[page.next_reason]))
    if (page.used is None or page.left is None) and page.next_reason != "log_incomplete":
        rows.append(Note(_why(page)))
    return View((Section(tuple(rows)),))


# ------------------------------------------------------------------------ looking at another stage
# Names only (spec §3.7): no comparison, order words, counts, state marks or Advice.

_NOT_NOW = Head("guide", "Guide", "not for now")


def _later_chip(level: int | None) -> str:
    return f"Lv {level}" if level else ""


def _target_word(t: GuideTarget) -> str:
    if t.unique_name:
        return "unique"
    return plural(len(t.priorities), "mod") if t.priorities else NO_STATS


def _passives(n: int) -> str:
    return plural(n, "passive")


def looking_view(view: str, stage: StageView) -> View:
    pops: dict[Hashable, Pop] = {}
    rows: list = [_NOT_NOW]
    if view == "next":
        if stage.targets:
            t = stage.targets[0]
            sub = f"{slot_name(t.slot, t.label)} · {'unique' if t.unique_name else 'rare'}"
            colour = R_UNIQUE if t.unique_name else BONE
            rows.append(Row(t.unique_name or "Rare", sub, "tall", colour=colour))
        if stage.skills:
            s = stage.skills[0]
            rows.append(Row(s.name, plural(len(s.supports), "support"), "tall"))
        if stage.passives:
            rows.append(Row(_passives(stage.passives), "in this stage", "tall"))
    elif view == "gear":
        for i, t in enumerate(stage.targets):
            key = ("look", i)
            lines = [PopLine(t.unique_name, colour=R_UNIQUE)] if t.unique_name else []
            if not t.unique_name:
                lines += [PopLine(mod_words(text)) for text in t.priorities]
                lines += [] if t.priorities else _no_stats(t.item_name)
            pops[key] = Pop(f"{slot_name(t.slot, t.label)} · guide for {stage.label}", tuple(lines))
            chip = _later_chip(t.from_level)
            rows.append(
                Row(
                    t.unique_name or "Rare",
                    slot=slot_name(t.slot, t.label),
                    full=_full_name(t.slot, t.label),
                    colour=R_UNIQUE if t.unique_name else BONE_2,
                    weight=600 if t.unique_name else 400,
                    right="" if chip else _target_word(t),
                    chip=chip,
                    action=("pop", key),
                )
            )
    elif view == "skills":
        for i, s in enumerate(stage.skills):
            key = ("look", i)
            pops[key] = Pop(f"{s.name} · supports", tuple(PopLine(n) for n in s.supports))
            chip = _later_chip(s.from_level)
            rows.append(
                Row(
                    s.name,
                    right="" if chip else plural(len(s.supports), "support"),
                    chip=chip,
                    action=("pop", key),
                )
            )
    else:
        rows.append(Note(f"{_passives(stage.passives)} in this stage"))
        rows.append(Note("Steps are worked out for the stage you are at."))
    if len(rows) == 1:
        rows.append(Note("The guide lists nothing here for this stage."))
    return View((Section(tuple(rows)),), pops)
