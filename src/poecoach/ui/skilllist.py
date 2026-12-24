"""The Skills page's rows: cut-stone pips, one line per skill and the change buttons of "Next".

Widgets only: they take the page data's rows and changes. No services calls, no timer.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from poecoach.ui.art import symbol_image
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.setup import AnswerButton
from poecoach.ui.theme import (
    BLOCK_HI,
    BLOCK_TOP,
    BONE_2,
    BONE_3,
    EMBER,
    IRON,
    IRON_DIM,
    PIT,
    WARN,
    Role,
    font,
)
from poecoach.ui.widgets import DASH, set_props, v4_label

if TYPE_CHECKING:  # row types only: at run time the UI imports core.services
    from poecoach.core.skillspage import GemRow, SkillChange, SkillRow

# sizes, kept here for the visual review
PIP_FULL = 10  # the full stone and the "not in the guide" square
PIP_OPEN = 12  # hollow and half stones (2 px stroke); also every pip's box
PIP_GAP = 4
MAX_PIPS = 7  # an eighth support and more become "+n"
STATE_W = 14
SUPPORTS_W = 132  # 7 pips and "+n"
LEVEL_W = 34
COL_GAP = 10
ROW_PAD_LEFT, ROW_PAD_RIGHT = 8, 8  # the left one includes the 2 px EMBER line
ROW_H, ROW_H_COMPACT = 36, 30
TAG_W, TAG_H = 54, 28
CHIP_H = 22
CHIP_COLS, CHIP_COLS_COMPACT = 3, 2
CHIP_INDENT = 32
CHANGE_H, CHANGE_H_COMPACT = 48, 42
WELL, WELL_COMPACT = 34, 30

_KINDS = {"full": PIP_FULL, "extra": PIP_FULL, "hollow": PIP_OPEN, "half": PIP_OPEN}


class Pip(QWidget):
    """A cut stone: full = in use, hollow = to add, half = lower rank, square = not in guide."""

    def __init__(self, kind: str, colour: str, name: str, state: str, tip: str = "") -> None:
        super().__init__()
        self.kind, self.colour = kind, colour
        self.setFixedSize(PIP_OPEN, PIP_OPEN)
        self.setAccessibleName(f"{name}, {state}")
        self.setToolTip(f"{name}\n{tip or state.capitalize()}")

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        n = _KINDS[self.kind]
        image = symbol_image(f"pip-{self.kind}", n, n, self.colour, self.devicePixelRatioF())
        QPainter(self).drawImage(QPointF((PIP_OPEN - n) / 2, (PIP_OPEN - n) / 2), image)


def not_due(row: SkillRow, level: int | None) -> bool:
    """A skill the guide starts above my level: nothing of it is "to change" yet. A "missing"
    row was already judged by core."""
    return row.state != "missing" and level is not None and (row.from_level or 0) > level


def _wanted(gem: GemRow) -> bool:
    return gem.state in ("missing", "upgrade")


def gem_pip(
    gem: GemRow,
    guide_only: bool,
    compared: bool = False,
    start: int | None = None,
    off: bool = False,
) -> Pip:
    """`guide_only`: the skill is not in my build, so no gem of it is "in use".
    `start`: the level the guide starts the skill at, when that is still above mine.
    `off`: my skill, turned off in PoB; its gems are owned, so never hollow."""
    if off:
        return Pip("full", IRON, gem.name, "off in PoB")
    if _wanted(gem):
        kind, state = "hollow", "to add"
        tip = ""
        if gem.state == "upgrade":
            kind, state = "half", "lower rank in use"
            tip = f"Replaces {gem.replaces}" if gem.replaces else ""
        if start is None:
            return Pip(kind, WARN, gem.name, state, tip)
        return Pip(kind, IRON, gem.name, f"from level {start}", tip)
    if gem.state == "extra":
        return Pip("extra", BONE_3, gem.name, "not in the guide")
    if gem.state is None and guide_only:
        return Pip("hollow", IRON, gem.name, "in the guide")
    if gem.state is None and compared:  # unknown is never "in use"
        return Pip("hollow", IRON, gem.name, "not known")
    return Pip("full", BONE_2, gem.name, "in use")


def _state_pip(row: SkillRow, no_build: bool, compared: bool, needs: bool) -> Pip | None:
    """Nothing in front of a skill that is fine: a full stone there would say less than none."""
    if not row.enabled:
        return None  # "off in PoB" by the name says it
    if row.state == "missing":
        return Pip("hollow", WARN, row.name, "to add")
    if needs:
        return Pip("half", WARN, row.name, "needs changes")
    if row.state == "extra":
        return Pip("extra", BONE_3, row.name, "not in the guide")
    if row.state == "later":
        tip = f"From level {row.from_level}"
        return Pip("hollow", IRON, row.name, "later in the guide", tip)
    if no_build:
        return Pip("hollow", IRON, row.name, "in the guide")
    if compared and row.state is None:
        return Pip("hollow", IRON, row.name, "not known")
    return None


def _spoken(row: SkillRow, compared: bool, due: bool) -> str:
    parts = [row.name]
    if row.main:
        parts.append("main skill")
    if row.state != "later":
        parts.append("level not known" if row.level is None else f"level {row.level}")
    n = len(row.supports)
    parts.append(f"{n} support{'' if n == 1 else 's'}")
    if row.state == "missing":
        parts.append("skill to add")
    elif row.state == "extra":
        parts.append("not in the guide")
    elif row.state == "later":
        parts.append(f"from level {row.from_level}")
    elif compared and row.state is None and row.enabled:
        parts.append("not known")
    elif compared and row.enabled:
        parts.append(f"{sum(due and g.state == 'missing' for g in row.supports)} to add")
        if up := sum(due and g.state == "upgrade" for g in row.supports):
            parts.append(f"{up} to upgrade")
        if not due:
            parts.append(f"from level {row.from_level}")
    if not row.enabled:
        parts.append("off in PoB")
    return ", ".join(parts)


def _ignore_width(widget: QWidget) -> None:
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)


def paint_caret(p: QPainter, x: float, height: int, hover: bool) -> None:
    """The 8 by 5 triangle that says a press opens a list."""
    y = height / 2 - 2
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(EMBER if hover else BONE_2))
    p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + 8, y), QPointF(x + 4, y + 5)]))


class MainTag(FocusVisible, QAbstractButton):
    """`Main` and a caret, on the main skill's row: it opens the list of skills. One for the
    whole list, moved between rows, so the list it opened outlives a rebuild."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedSize(TAG_W, TAG_H)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAccessibleName("Main skill. Change")
        self.hide()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
            self.click()  # Qt itself clicks on Space only
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(font(Role.SMALL))
        p.setPen(QColor(BONE_2))
        said = "Main"
        width = p.fontMetrics().horizontalAdvance(said)
        x = (TAG_W - width - 5 - 8) // 2
        p.drawText(self.rect().adjusted(x, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, said)
        paint_caret(p, x + width + 5, TAG_H, self.underMouse())
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 1)


class _Head(FocusVisible, QAbstractButton):
    """The row's one line. Its list holds the keyboard handling."""

    def __init__(self, owner: SkillList, row: _Row) -> None:
        super().__init__()
        self._owner, self.row = owner, row

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._owner.key(self.row, event.key()):
            event.ignore()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if self.focus_visible:
            paint_focus_ring(QPainter(self), QRectF(self.rect()), 1)


class _Row(QWidget):
    def __init__(
        self,
        owner: SkillList,
        row: SkillRow,
        no_build: bool,
        compared: bool,
        level: int | None,
        tag: MainTag | None,
    ) -> None:
        super().__init__()
        self.data = row
        self.open = False
        self.guide_only = no_build or row.state in ("missing", "later")
        self.compared = compared
        due = not not_due(row, level)
        self.start = None if due else row.from_level
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 1, 0, 0)  # the hairline above
        lay.setSpacing(0)

        self.head = head = _Head(owner, self)
        head.setAccessibleName(_spoken(row, compared, due))
        line = QHBoxLayout(head)
        line.setContentsMargins(ROW_PAD_LEFT, 0, ROW_PAD_RIGHT, 0)
        line.setSpacing(COL_GAP)

        state = QWidget()
        state.setFixedWidth(STATE_W)
        box = QHBoxLayout(state)
        box.setContentsMargins(1, 0, 1, 0)
        needs = due and row.state != "missing" and any(map(_wanted, row.supports))
        self.state_pip = _state_pip(row, no_build, compared, needs)
        if self.state_pip:
            box.addWidget(self.state_pip)
        line.addWidget(state)

        names = QHBoxLayout()
        names.setSpacing(4 if tag else 8)
        tone = "muted" if not row.enabled else "text2" if row.state == "later" else None
        self.name = v4_label(
            row.name, Role.VALUE if row.main else Role.BODY, tone, elide=True, height=28
        )
        if not row.enabled:
            self.name.setToolTip("Turned off in PoB")
        names.addWidget(self.name)
        self.since = None
        note = f"From {row.from_level}" if row.state == "later" else ""
        if not row.enabled:
            note = "off in PoB"
        if note:
            self.since = v4_label(note, Role.SMALL, "text2")
            names.addWidget(self.since)
        if tag:
            names.addWidget(tag)
            tag.show()
        elif row.main:
            names.addWidget(v4_label("Main", Role.SMALL, "text2"))
        names.addStretch(1)
        line.addLayout(names, 1)

        pips = QWidget()
        pips.setFixedWidth(SUPPORTS_W)
        box = QHBoxLayout(pips)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(PIP_GAP)
        self.pips = [self._pip(g) for g in row.supports[:MAX_PIPS]]
        for pip in self.pips:
            box.addWidget(pip)
        self.more = None
        if rest := row.supports[MAX_PIPS:]:
            said = [self._pip(g) for g in rest]  # not shown: for what each would say
            due_now = [p.colour == WARN for p in said]
            tone = "warn" if any(due_now) else "text2"
            self.more = v4_label(f"+{len(rest)}", Role.SMALL, tone)
            self.more.setToolTip(
                "\n".join(
                    p.accessibleName() if amber else g.name
                    for g, p, amber in zip(rest, said, due_now, strict=True)
                )
            )
            box.addWidget(self.more)
        box.addStretch(1)
        line.addWidget(pips)

        level = row.level  # my gem's; the guide's unlock level is no gem level
        self.level = v4_label(
            DASH if level is None else str(level),
            Role.VALUE,
            "muted" if level is None or not row.enabled else None,
        )
        self.level.setFixedWidth(LEVEL_W)
        self.level.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if row.state == "later":
            self.level.setToolTip(f"From level {row.from_level}")
        elif level is None:
            self.level.setToolTip("Gem level not known")
        line.addWidget(self.level)
        lay.addWidget(head)

        self.detail = QWidget()
        inner = QVBoxLayout(self.detail)
        inner.setContentsMargins(CHIP_INDENT, 0, ROW_PAD_RIGHT, 8)
        inner.setSpacing(0)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(0)
        inner.addLayout(self.grid)
        self.chips = [self._chip(g) for g in row.supports]
        self.quality = None
        if row.quality is not None:
            self.quality = v4_label(f"{row.quality}% quality", Role.LABEL, "text2", height=CHIP_H)
            inner.addWidget(self.quality)
        self.detail.hide()
        lay.addWidget(self.detail)

    def _pip(self, gem: GemRow) -> Pip:
        return gem_pip(gem, self.guide_only, self.compared, self.start, not self.data.enabled)

    def _chip(self, gem: GemRow) -> QWidget:
        chip = QWidget()
        chip.setFixedHeight(CHIP_H)
        _ignore_width(chip)
        box = QHBoxLayout(chip)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        box.addWidget(self._pip(gem))
        tone = None if _wanted(gem) and self.start is None else "text2"
        chip.label = v4_label(gem.name, Role.LABEL, tone, elide=True, height=20)
        box.addWidget(chip.label, 1)
        return chip

    def set_compact(self, compact: bool) -> None:
        self.head.setFixedHeight((ROW_H_COMPACT if compact else ROW_H) - 1)  # less the hairline
        cols = CHIP_COLS_COMPACT if compact else CHIP_COLS
        for i, chip in enumerate(self.chips):
            self.grid.removeWidget(chip)
            self.grid.addWidget(chip, i // cols, i % cols)
        for col in range(CHIP_COLS):
            self.grid.setColumnStretch(col, int(col < cols))

    def set_open(self, on: bool) -> None:
        self.open = on
        self.detail.setVisible(on and bool(self.chips or self.quality))
        self.head.setAccessibleDescription("Open" if on else "Closed")
        self.update()

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        self.update()

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        if self.open:
            p.fillRect(self.rect(), QColor(BLOCK_HI))
        p.fillRect(0, 0, self.width(), 1, QColor(IRON_DIM))
        if self.open or self.underMouse():
            p.fillRect(0, 0, 2, self.height(), QColor(EMBER))


class SkillList(QScrollArea):
    """The rows, all closed at rest, one open at a time. One tab stop: Up/Down move."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[_Row] = []
        self.compact = False
        self._shown: tuple = ()
        self._current = 0
        self.setAccessibleName("Skills")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # the Loot list's scroll bar
        self.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget > QWidget#skillrows"
            " { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 6px; }"
            f"QScrollBar::handle:vertical {{ background: {IRON}; min-height: 24px; }}"
        )
        self.viewport().setAutoFillBackground(False)
        body = QWidget()
        body.setObjectName("skillrows")
        self._lay = QVBoxLayout(body)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._lay.addStretch(1)
        self.setWidget(body)
        body.setAutoFillBackground(False)
        self.tag = MainTag(self)
        # over the first row's own hairline, so it stays when that row scrolls away
        self.rule = QFrame(self.viewport())
        self.rule.setStyleSheet(f"background: {IRON_DIM};")
        self.rule.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.rule.hide()

    def set_rows(
        self,
        rows: Sequence[SkillRow],
        no_build: bool,
        compared: bool,
        level: int | None = None,
        tagged: bool = False,
    ) -> None:
        """The same rows again change nothing; new ones keep the open and current skill."""
        shown = (tuple(rows), no_build, compared, level, tagged)
        if shown == self._shown:
            return
        self._shown = shown
        current = self._key(self._current)
        opened = next((self._key(i) for i, r in enumerate(self.rows) if r.open), None)
        focused = any(r.head.hasFocus() for r in self.rows)
        tag_focused = self.tag.hasFocus()
        self.tag.hide()
        self.tag.setParent(self)  # out of the row that is about to go
        for row in self.rows:
            row.hide()
            row.setParent(None)
            row.deleteLater()
        self.rows = []
        main = next((i for i, r in enumerate(rows) if r.main), None) if tagged else None
        for i, data in enumerate(rows):
            row = _Row(self, data, no_build, compared, level, self.tag if i == main else None)
            row.set_compact(self.compact)
            row.head.clicked.connect(self._clicked)
            self._lay.insertWidget(len(self.rows), row)
            self.rows.append(row)
        self.rule.setVisible(bool(self.rows))
        self.rule.raise_()
        keys = [self._key(i) for i in range(len(self.rows))]
        self._set_current(keys.index(current) if current in keys else 0)
        if opened in keys:
            self.rows[keys.index(opened)].set_open(True)
        if tag_focused and main is not None:
            self.tag.setFocus(Qt.FocusReason.OtherFocusReason)
        elif (focused or tag_focused) and self.rows:
            self.current_head().setFocus(Qt.FocusReason.OtherFocusReason)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.rule.setGeometry(0, 0, self.viewport().width(), 1)

    def reset(self) -> None:
        """Forget what was open: the next rows are another pair's."""
        self.set_rows((), False, False)
        self._current = 0

    def _key(self, index: int) -> tuple[str, int] | None:
        """A skill's name and which of that name it is."""
        if not 0 <= index < len(self.rows):
            return None
        name = self.rows[index].data.name
        return name, sum(r.data.name == name for r in self.rows[:index])

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        for row in self.rows:
            row.set_compact(compact)

    def current_head(self) -> QAbstractButton | None:
        return self.rows[self._current].head if self.rows else None

    def open_index(self) -> int | None:
        return next((i for i, r in enumerate(self.rows) if r.open), None)

    def _set_current(self, index: int) -> None:
        self._current = index
        for i, row in enumerate(self.rows):  # a roving tab stop
            row.head.setFocusPolicy(
                Qt.FocusPolicy.StrongFocus if i == index else Qt.FocusPolicy.ClickFocus
            )
        if self.rows:  # the tag comes after the list, whichever row holds it
            QWidget.setTabOrder(self.rows[index].head, self.tag)

    def show_row(self, index: int, on: bool = True) -> None:
        """Open (or close) a row, move the tab stop there and scroll to it."""
        self._set_current(index)
        for i, row in enumerate(self.rows):
            row.set_open(on and i == index)
        self._reveal(self.rows[index])

    def _reveal(self, row: _Row) -> None:
        # the body takes its new height from a posted layout request
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        bar = self.verticalScrollBar()
        top, bottom = row.y(), row.y() + row.height()
        bar.setValue(min(top, max(bar.value(), bottom - self.viewport().height())))

    def _clicked(self) -> None:
        head = self.sender()
        row = head.row
        self.show_row(self.rows.index(row), not row.open)

    def key(self, row: _Row, key: int) -> bool:
        i = self.rows.index(row)
        k = Qt.Key
        moves = {k.Key_Up: i - 1, k.Key_Down: i + 1, k.Key_Home: 0, k.Key_End: len(self.rows) - 1}
        if key in moves:
            to = max(0, min(moves[key], len(self.rows) - 1))
            self._set_current(to)
            self.rows[to].head.setFocus(Qt.FocusReason.TabFocusReason)
            self._reveal(self.rows[to])
        elif key in (k.Key_Return, k.Key_Enter, k.Key_Space):
            self.show_row(i, not row.open)
        elif key == k.Key_Right:
            self.show_row(i)
        elif key in (k.Key_Left, k.Key_Escape) and row.open:
            self.show_row(i, False)
        else:
            return False
        return True


class ChangeButton(FocusVisible, QAbstractButton):
    """One change in "Next": pip well, the gem over the skill it goes to, "Done", a go mark."""

    done = Signal(object)  # the change: the player has it in the game now

    def __init__(self) -> None:
        super().__init__()
        self.change: SkillChange | None = None
        self.static = False  # the next stage's: nothing to open yet
        self.pip: Pip | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 26, 0)  # 26: the go mark and its air
        lay.setSpacing(10)
        self.well = QLabel()
        self.well.setStyleSheet(f"background: {PIT};")
        self._well = QHBoxLayout(self.well)
        self._well.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.well)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addStretch(1)
        self.gem = v4_label("", Role.VALUE, elide=True, height=20)
        self.where = v4_label("", Role.SMALL, "text2", elide=True, height=16)
        text.addWidget(self.gem)
        self.done_button = AnswerButton("Done")  # a double-click must not reach the next gem
        set_props(self.done_button, link=True)
        self.done_button.setStyleSheet("QPushButton { min-height: 0; max-height: 18px; }")
        self.done_button.setFixedHeight(20)
        self.done_button.setToolTip("I socketed it in the game")
        self.done_button.clicked.connect(lambda: self.done.emit(self.change))
        under = QHBoxLayout()  # not beside the gem: its name needs the width
        under.setSpacing(6)
        under.addWidget(self.where, 1)
        under.addWidget(self.done_button)
        text.addLayout(under)
        text.addStretch(1)
        lay.addLayout(text, 1)
        self.set_compact(False)

    def set_compact(self, compact: bool) -> None:
        self.setFixedHeight(CHANGE_H_COMPACT if compact else CHANGE_H)
        side = WELL_COMPACT if compact else WELL
        self.well.setFixedSize(side, side)

    def set_change(self, change: SkillChange) -> None:
        where = "New skill" if change.kind == "add_skill" else change.skill
        upgrade = change.kind == "upgrade_support"
        state = "lower rank in use" if upgrade else "to add"
        tip = f"Replaces {change.replaces}" if upgrade and change.replaces else ""
        if self.pip:
            self.pip.hide()
            self.pip.deleteLater()
        colour = IRON if change.stage else WARN  # amber is only what is "to change" now
        self.pip = Pip("half" if upgrade else "hollow", colour, change.gem, state, tip)
        self.pip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._well.addWidget(self.pip, 0, Qt.AlignmentFlag.AlignCenter)
        self.change = change
        self.static = change.stage is not None
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if self.static else Qt.FocusPolicy.StrongFocus)
        self.setAccessibleDescription("Next stage" if self.static else "")
        self.done_button.setVisible(not self.static)
        self.done_button.setAccessibleName(f"{change.gem} is in")
        self.gem.setText(change.gem)
        self.where.setText(where)
        self.setToolTip("\n".join(t for t in (change.gem, where, tip) if t))
        self.setAccessibleName(f"{change.gem}, {state}, {where}")

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.static:
            event.ignore()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # Qt clicks on Space only
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        over = self.underMouse() and not self.static
        p.fillRect(self.rect(), QColor(BLOCK_TOP if over or self.isDown() else BLOCK_HI))
        p.fillRect(0, 0, self.width(), 1, QColor(IRON_DIM))
        p.fillRect(0, 0, 1, self.height(), QColor(IRON_DIM))
        if not self.static:
            mark = symbol_image("go", 10, 10, EMBER if over else IRON, self.devicePixelRatioF())
            p.drawImage(QPointF(self.width() - 20, self.height() / 2 - 5), mark)
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 0)
