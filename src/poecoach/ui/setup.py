"""Setup on the Character page (docs/design/easier-plan.md, S4): the bar that asks for one thing at
a time, and the gems panel. There is no setup screen: both sit where the page already is."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QIntValidator,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import CaptureSlot, OwnGems, PobGem, Setup
from poecoach.ui.stones import BlockHead, Stone
from poecoach.ui.theme import (
    BLOCK_HI,
    BONE,
    CHAOS,
    COLD,
    EMBER,
    FIRE,
    LIGHTNING,
    Role,
    apply_font,
    font,
)
from poecoach.ui.widgets import DASH, set_props, stage_name, v4_label

MIB = 1024 * 1024
MAX_GEM_LEVEL = 20
FROM_GUIDE, YOURS = "From the guide", "Yours"
NO_GEMS = "Copy your skill gems in the game, or add them here."
PICK_FIRST = "They show up here with your guide."
COPY_HOW = "In the game, point at it and press Ctrl+C. Any order is fine."
NOT_ENGLISH_HINT = "Play until you gain a level or type your name. The game has to be in English."
ATTRIBUTES = (("str", "Strength"), ("dex", "Dexterity"), ("int", "Intelligence"))
# what the "check" step shows of the app's numbers: key, its short name, colour
CHECKED = (
    ("life", "Life", BONE),
    ("es", "Energy shield", BONE),
    ("fire", "Fire", FIRE),
    ("cold", "Cold", COLD),
    ("lightning", "Lightning", LIGHTNING),
    ("chaos", "Chaos", CHAOS),
)
_SLOT_NAMES = {
    "Weapon 1": "Main hand weapon",
    "Weapon 2": "Off hand",
    "Ring 1": "Left ring",
    "Ring 2": "Right ring",
    "Weapon 1 Swap": "Main hand, set 2",
    "Weapon 2 Swap": "Off hand, set 2",
}

# step -> (title, the line under it)
ASKS = {
    "who": ("Who are you playing?", "Not there? Type the name and press Enter."),
    "guide": ("Which guide do you follow?", "From Mobalytics, Maxroll or a file."),
    "gear": ("Copy your gear", COPY_HOW),
    "gems": ("Are these your gems?", "Untick what you don't have. Ctrl+C on a gem sets its level."),
    "engine": ("Get the calculator", "Path of Building works out the numbers. No need to open it."),
    "attributes": ("Your three attributes", "Press C in the game to see them."),
    "check": ("Does the game show these?", "Press C in the game to compare."),
    "ready": ("Ready", "Copy any item in the game to check it."),
}
EDIT_GEMS = "Your gems"
# what "Ready" says while something items can't be judged without is still open
OPEN = {
    "gear": "Items can be checked once your gear is copied.",
    "engine": "Items can be checked once the calculator is here.",
}


def slot_words(slot: CaptureSlot) -> str:
    """How setup names a slot: "Left ring", "Main hand weapon"."""
    return _SLOT_NAMES.get(slot.slot, slot.label)


def question_words(q: Any) -> tuple[str, str, str, str]:
    """(title, the line under it, yes, no) of a short question in town."""
    if q.kind == "stage":
        found = f"You have found {q.mark} of its {q.total} uniques."
        return f"Switch to {stage_name(q.name)}?", found, "Switch", "Not yet"
    where = _SLOT_NAMES.get(q.key, q.key)
    line = f"{where}, in place of {q.old}." if q.old else f"{where}."
    return f"Did you put on {q.name}?", line, "Yes", "No"


class Flow(QWidget):
    """Its children side by side, wrapping onto the next line."""

    def __init__(self, gap: int = 4) -> None:
        super().__init__()
        self._gap = gap
        self.items: list[QWidget] = []

    def add(self, item: QWidget, at: int | None = None) -> None:
        item.setParent(self)
        self.items.insert(len(self.items) if at is None else at, item)
        item.show()
        self.place()

    def place(self) -> None:
        x = y = line = 0
        for item in self.items:
            if item.isHidden():
                continue
            size = item.sizeHint()
            width = min(max(size.width(), item.minimumWidth()), max(self.width(), 1))
            if x and x + width > self.width():
                x, y, line = 0, y + line + self._gap, 0
            item.setGeometry(x, y, width, size.height())
            x, line = x + width + self._gap, max(line, size.height())
        self.setFixedHeight(y + line)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.place()


class Chip(QPushButton):
    """As wide as its name, struck out or not: the others must not move when one is switched."""

    def sizeHint(self) -> QSize:  # noqa: N802
        width = QFontMetrics(font(Role.BODY)).horizontalAdvance(self.text()) + 18
        return QSize(width, super().sizeHint().height())


class AddGem(QLineEdit):
    """A field that finds a gem by any part of its name."""

    picked = Signal(object)  # PobGem
    left = Signal()  # the player went elsewhere

    def __init__(self, hint: str, gems: Callable[[], Sequence[PobGem]]) -> None:
        super().__init__()
        self._gems, self._known = gems, {}
        self.setPlaceholderText(hint)
        self.setAccessibleName(hint)
        self.setFixedHeight(28)
        self.returnPressed.connect(self._enter)

    def focusInEvent(self, event: Any) -> None:  # noqa: N802
        if self.completer() is None:  # the list is long: only made when it is needed
            self._known = {g.name: g for g in self._gems()}
            found = QCompleter(list(self._known), self)
            found.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            found.setFilterMode(Qt.MatchFlag.MatchContains)
            found.activated[str].connect(self._pick)
            self.setCompleter(found)
        super().focusInEvent(event)

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:  # not its own list
            self.left.emit()

    def _enter(self) -> None:
        found = self.completer()
        if self.text().strip() and found is not None and found.completionCount():
            self._pick(found.currentCompletion())

    def _pick(self, name: str) -> None:
        if name in self._known and self.isEnabled():
            self.setEnabled(False)  # Enter in the list also reaches the field
            QTimer.singleShot(0, partial(self._clear, self._known[name]))

    def _clear(self, gem: PobGem) -> None:
        self.setEnabled(True)
        self.clear()
        self.picked.emit(gem)


class GemRow(QWidget):
    """One skill: a tick, its level, and its supports as chips that switch on and off."""

    changed = Signal()

    def __init__(
        self, group: Sequence[PobGem], top: int, supports: Callable[[], Sequence[PobGem]]
    ) -> None:
        super().__init__()
        self._skill, self._supports, self._top = group[0], list(group[1:]), top
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 5, 0, 6)
        lay.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(4)
        self.check = QCheckBox(self._skill.name)
        apply_font(self.check, Role.VALUE)
        self.check.setChecked(self._skill.enabled)
        self.lower, self.higher = QToolButton(), QToolButton()
        self.lower.setText("−")
        self.higher.setText("+")
        for button, word in ((self.lower, "Lower"), (self.higher, "Higher")):
            button.setAccessibleName(f"{word} level of {self._skill.name}")
            set_props(button, step=True)
            button.setFixedSize(26, 26)
        self.level = v4_label("", Role.BODY, "text2", height=26)
        self.level.setFixedWidth(42)
        self.level.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.check, 1)
        for w in (self.lower, self.level, self.higher):
            head.addWidget(w)
        self.chips = Flow()
        lay.addLayout(head)
        lay.addWidget(self.chips)
        self.more = QPushButton("+ Support")
        self.more.setAccessibleName(f"Add a support to {self._skill.name}")
        set_props(self.more, chip=True)
        self.find = AddGem("Support", supports)
        self.find.setFixedWidth(170)
        self.find.hide()
        self._chips: dict[str, QPushButton] = {}
        for gem in self._supports:
            self.chips.add(self._chip(gem))
        self.chips.add(self.more)
        self.chips.add(self.find)
        self.find.hide()
        self.check.toggled.connect(self._toggle_skill)
        self.lower.clicked.connect(partial(self._move, -1))
        self.higher.clicked.connect(partial(self._move, 1))
        self.more.clicked.connect(partial(self._search, True))
        self.find.picked.connect(self._add)
        self.find.left.connect(partial(self._search, False))
        self._sync()

    @property
    def name(self) -> str:
        return self._skill.name

    def value(self) -> tuple[PobGem, ...]:
        return (self._skill, *self._supports)

    def _chip(self, gem: PobGem) -> QPushButton:
        chip = Chip(gem.name)
        chip.setCheckable(True)
        chip.setChecked(gem.enabled)
        set_props(chip, chip=True)
        self._strike(chip)
        chip.toggled.connect(partial(self._toggle_support, gem.name, chip))
        self._chips[gem.name] = chip
        return chip

    @staticmethod
    def _strike(chip: QPushButton) -> None:
        """Off is said by the line through the name, not by colour alone."""
        f = font(Role.BODY)
        f.setStrikeOut(not chip.isChecked())
        chip.setFont(f)

    def _toggle_support(self, name: str, chip: QPushButton, on: bool) -> None:
        self._supports = [
            dataclasses.replace(g, enabled=on) if g.name == name else g for g in self._supports
        ]
        self._strike(chip)
        self.changed.emit()

    def _toggle_skill(self, on: bool) -> None:
        self._skill = dataclasses.replace(self._skill, enabled=on)
        self._sync()
        self.changed.emit()

    def _move(self, by: int, _checked: bool = False) -> None:
        level = min(max((self._skill.level or self._top) + by, 1), MAX_GEM_LEVEL)
        # as high as the character can use: then it follows the next level-ups
        self._skill = dataclasses.replace(self._skill, level=None if level == self._top else level)
        self._sync()
        self.changed.emit()

    def _sync(self) -> None:
        level, on = self._skill.level or self._top, self._skill.enabled
        self.level.setText(f"Lv {level}")
        self.lower.setEnabled(on and level > 1)
        self.higher.setEnabled(on and level < MAX_GEM_LEVEL)
        self.level.setEnabled(on)
        self.chips.setEnabled(on)

    def _search(self, on: bool, _checked: bool = False) -> None:
        self.more.setVisible(not on)
        self.find.setVisible(on)
        self.chips.place()
        if on:
            self.find.setFocus()

    def _add(self, gem: PobGem) -> None:
        self._search(False)
        if gem.name in self._chips:
            self._chips[gem.name].setChecked(True)
            return
        self._supports.append(gem)
        self.chips.add(self._chip(gem), at=len(self.chips.items) - 2)
        self.changed.emit()


class GemsPanel(Stone):
    """The skills the character has. What the player changes here counts once they say so."""

    changed = Signal()

    def __init__(self, gems_to_add: Callable[[bool], Sequence[PobGem]]) -> None:
        super().__init__()
        self._to_add = gems_to_add
        self._own: OwnGems | None = None
        self._who = ""  # whose gems they are
        self.rows: list[GemRow] = []
        self.head = BlockHead("Gems")
        self.empty = v4_label(PICK_FIRST, Role.BODY, "text2")
        self.empty.setWordWrap(True)
        self._list = QVBoxLayout()
        self._list.setSpacing(0)
        self.add_skill = AddGem("Add a skill", partial(gems_to_add, False))
        self.add_skill.picked.connect(self._add)
        self.body.addWidget(self.head)
        self.body.addWidget(self.empty)
        self.body.addLayout(self._list)
        self.body.addSpacing(6)
        self.body.addWidget(self.add_skill)
        self.body.addSpacing(4)
        self.body.addStretch(1)

    def value(self) -> tuple[tuple[PobGem, ...], ...]:
        return tuple(row.value() for row in self.rows)

    @property
    def dirty(self) -> bool:
        return self.value() != (self._own.groups if self._own else ())

    def load(self, own: OwnGems | None, usable: bool = True, who: str = "") -> None:
        """What is known now of `who`. The player's unsaved ticks stay, but only for the character
        they were made for; a gem copied meanwhile goes in."""
        if who != self._who:
            self._who, self._own = who, None
            self._fill(())
        self.head.set_aside((YOURS if own.mine else FROM_GUIDE) if own else "")
        self.empty.setText(NO_GEMS if usable else PICK_FIRST)
        self.add_skill.setVisible(usable)
        if own != self._own or not self.rows:
            groups = own.groups if own else ()
            if self._own is not None and own is not None and self.dirty:
                groups = self._merged(own.groups)
            self._own = own
            if groups != self.value() or (own and any(r._top != own.top for r in self.rows)):
                self._fill(groups)
        self.empty.setVisible(not self.rows)

    def forget(self) -> None:
        """Drop what the player changed and didn't save."""
        self._fill(self._own.groups if self._own else ())

    def _merged(self, new: Sequence[tuple[PobGem, ...]]) -> tuple[tuple[PobGem, ...], ...]:
        """`new` with what the player changed since the last one."""
        before = {g[0].name: g for g in self._own.groups} if self._own else {}
        now = {g[0].name: g for g in self.value()}
        out = {}
        for group in new:
            name = group[0].name
            old, had = before.get(name), now.get(name)
            if had is None or had == old:
                out[name] = group
                continue
            # a copied gem says it is there, and its level; other supports say nothing about that
            skill = had[0] if old is not None and old[0] == group[0] else group[0]
            same = old is not None and had[1:] == old[1:]
            out[name] = (skill, *(group[1:] if same else had[1:]))
        for name, had in now.items():  # added, or changed and no longer listed
            if name not in out and had != before.get(name):
                out[name] = had
        return tuple(out.values())

    def _fill(self, groups: Sequence[Sequence[PobGem]]) -> None:
        for row in self.rows:
            self._list.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = []
        for group in groups:
            self._row(group)

    def _row(self, group: Sequence[PobGem]) -> None:
        row = GemRow(group, self._own.top if self._own else 1, partial(self._to_add, True))
        row.changed.connect(self.changed)
        self.rows.append(row)
        self._list.addWidget(row)

    def _add(self, gem: PobGem) -> None:
        had = next((r for r in self.rows if r.name == gem.name), None)
        if had is not None:
            had.check.setChecked(True)
            return
        self._row((gem,))
        self.empty.hide()
        self.changed.emit()


class AnswerButton(QPushButton):
    """A double-click is one answer: by its second click the bar already asks the next thing."""

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        event.accept()


class AskBar(QFrame):
    """The one question of the moment, along the bottom of the page. Its last line shows the
    calculator's download and the next step of the guide."""

    # (step, answer): who + name, guide, gear + "empty" | "twin", gems, engine, attributes + their
    # numbers, check + the numbers that match, or None to say what differs, ready; ("later", step)
    # puts a step off; "again" works the numbers out anew; "town": (the question, yes or no)
    answered = Signal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self.step = ""
        self._said = self._busy = False
        self.setAccessibleName("Setup")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(17, 8, 14, 6)
        outer.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(12)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.title = v4_label("", Role.FIGURE, height=28)
        self.line = v4_label("", Role.BODY, "text2", elide=True, height=20)
        words.addWidget(self.title)
        words.addWidget(self.line)
        row.addLayout(words, 1)
        self.pages = {
            "who": self._who(),
            "guide": self._guide(),
            "gear": self._gear(),
            "gems": self._gems(),
            "engine": self._engine(),
            "attributes": self._attributes(),
            "check": self._check(),
            "ready": self._ready(),
            "town": self._town(),
        }
        for page in self.pages.values():
            page.hide()
            row.addWidget(page)
        self.later = AnswerButton("Later")
        set_props(self.later, link=True)
        self.later.clicked.connect(lambda: self.answered.emit("later", self.step))
        row.addWidget(self.later)
        outer.addLayout(row)
        self.foot = QWidget()
        self.foot.setFixedHeight(20)
        foot = QHBoxLayout(self.foot)
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(8)
        self.download = QWidget()
        got = QHBoxLayout(self.download)
        got.setContentsMargins(0, 0, 0, 0)
        got.setSpacing(8)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(120, 8)
        self.bar.setAccessibleName("Calculator download")
        self.size_label = v4_label("", Role.SMALL, "text2")
        got.addWidget(v4_label("Calculator", Role.SMALL, "text2"))
        got.addWidget(self.bar)
        got.addWidget(self.size_label)
        self.download.hide()
        self.warn = v4_label("", Role.SMALL, "warn", elide=True)
        self.next = v4_label("", Role.SMALL, elide=True)
        self.next.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        foot.addWidget(self.download)
        foot.addWidget(self.warn, 1)
        foot.addWidget(self.next, 1)
        outer.addWidget(self.foot)
        self.hide()

    # -- the pages, one per question --------------------------------------------------------------

    @staticmethod
    def _page(*widgets: QWidget) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for w in widgets:
            lay.addWidget(w)
        return page

    def _button(self, text: str, step: str, answer: object = None, primary: bool = True) -> Any:
        button = AnswerButton(text)
        set_props(button, ctl=True, primary=primary)
        button.clicked.connect(lambda: self.answered.emit(step, answer))
        return button

    def _who(self) -> QWidget:
        self.people = [AnswerButton() for _ in range(4)]
        for button in self.people:
            set_props(button, ctl=True)
            button.clicked.connect(partial(self._chosen, button))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name")
        self.name.setAccessibleName("Your character's name")
        self.name.setMaxLength(60)
        self.name.setFixedSize(130, 32)
        self.name.returnPressed.connect(self._typed)
        return self._page(*self.people, self.name)

    def _chosen(self, button: QPushButton) -> None:
        self.answered.emit("who", button.property("who"))

    def _typed(self) -> None:
        if name := self.name.text().strip():
            self.answered.emit("who", name)

    def _guide(self) -> QWidget:
        self.guide_button = self._button("Choose a guide", "guide")
        return self._page(self.guide_button)

    def _gear(self) -> QWidget:
        self.count = v4_label("", Role.FIGURE, height=32)
        self.twin = self._button("I wear two of these", "gear", "twin")
        self.nothing = self._button("Nothing there", "gear", "empty", primary=False)
        self.nothing.setToolTip("You wear nothing in this slot")
        return self._page(self.count, self.twin, self.nothing)

    def _gems(self) -> QWidget:
        self.gems_button = self._button("These are right", "gems")
        return self._page(self.gems_button)

    def _engine(self) -> QWidget:
        self.engine_button = self._button("Download", "engine")
        return self._page(self.engine_button)

    def _attributes(self) -> QWidget:
        self.fields: dict[str, QLineEdit] = {}
        widgets: list[QWidget] = []
        for key, word in ATTRIBUTES:
            field = QLineEdit()
            field.setAccessibleName(word)
            field.setValidator(QIntValidator(0, 9999, field))
            field.setFixedSize(64, 32)
            field.returnPressed.connect(self._numbers)
            field.textChanged.connect(self._sync_done)
            self.fields[key] = field
            label = v4_label(word, Role.BODY, "text2")
            label.setBuddy(field)
            widgets += [label, field]
        self.done = AnswerButton("Done")
        set_props(self.done, ctl=True, primary=True)
        self.done.clicked.connect(self._numbers)
        page = self._page(*widgets, self.done)
        self._asking = {"attributes": (*widgets, self.done)}
        self._retry = {"attributes": self._again(page)}
        return page

    def _again(self, page: QWidget) -> QPushButton:
        """In the page's place while there are no numbers to compare with."""
        button = self._button("Try again", "again")
        page.layout().addWidget(button)
        button.hide()
        return button

    def _check(self) -> QWidget:
        self._numbers_shown: Mapping[str, float] = {}
        self.figures: dict[str, Any] = {}
        widgets: list[QWidget] = []
        for key, word, colour in CHECKED:
            cell = QWidget()
            lay = QVBoxLayout(cell)
            lay.setContentsMargins(0, 0, 6, 0)
            lay.setSpacing(0)
            figure = self.figures[key] = v4_label("", Role.VALUE, height=22)
            figure.setStyleSheet(f"color: {colour}")
            for label in (v4_label(word, Role.SMALL, "text2", height=18), figure):
                label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                lay.addWidget(label)
            widgets.append(cell)
        self.same = AnswerButton("Yes")
        set_props(self.same, ctl=True, primary=True)
        self.same.clicked.connect(lambda: self.answered.emit("check", dict(self._numbers_shown)))
        self.differ = self._button("No", "check", primary=False)
        page = self._page(*widgets, self.same, self.differ)
        self._asking["check"] = (*widgets, self.same, self.differ)
        self._retry["check"] = self._again(page)
        return page

    def _ready(self) -> QWidget:
        return self._page(self._button("OK", "ready"))

    def _town(self) -> QWidget:
        self.question: Any = None
        self.yes, self.no = AnswerButton(), AnswerButton()
        for button, yes in ((self.yes, True), (self.no, False)):
            set_props(button, ctl=True, primary=yes)
            button.clicked.connect(partial(self._told, yes))
        return self._page(self.yes, self.no)

    def _told(self, yes: bool, _checked: bool = False) -> None:
        self.answered.emit("town", (self.question, yes))

    # -- what it shows ----------------------------------------------------------------------------

    def put(self, question: Any) -> None:
        """A short question in town: the bar without the setup around it."""
        if question != self.question or self.step != "town":
            self.question, self.step, self._busy = question, "town", False
            for name, page in self.pages.items():
                page.setVisible(name == "town")
            self.later.hide()
            title, line, yes, no = question_words(question)
            self.title.setText(title)
            self._set_line(line)
            self.yes.setText(yes)
            self.no.setText(no)
        self.foot.hide()
        self.show()

    def ask(
        self,
        step: str,
        setup: Setup,
        *,
        editing: bool = False,
        busy: bool = False,
        paused: str = "",
        failed: str = "",
        numbers: Mapping[str, float] | None = None,
    ) -> None:
        """`editing`: the player opened their gems themselves. `busy`: the answer can't be taken
        yet: the calculator is being fetched, or the numbers aren't in. `paused`: the player
        closed the list on the overlay, and how to go on. `failed`: why there are no numbers.
        `numbers`: the app's, for the "check" step."""
        moved = step != self.step
        self.foot.show()
        held = self.window().focusWidget()
        focused = moved and held is not None and self.isAncestorOf(held)
        self.step, self._busy = step, busy
        for name, page in self.pages.items():
            page.setVisible(name == step)
        title, line = ASKS[step]
        self.later.setVisible(step not in ("who", "ready"))
        self.later.setText("Close" if editing else "No guide" if step == "guide" else "Later")
        self.gems_button.setText("Save" if editing else "These are right")
        if step == "who":
            line = self._show_people(setup) or line
        elif step == "gear" and setup.next is not None:
            title = f"Copy your {slot_words(setup.next).lower()}"
            self.count.setText(f"{setup.got} of {len(setup.slots)}")
            line = paused or line
            self._said = self._said and not paused
        elif step == "gems" and editing:
            title = EDIT_GEMS
        elif step == "engine":
            self.engine_button.setVisible(not busy)
            title = "Getting the calculator" if busy else title
        elif step in self._asking:
            line = failed or ("Working out your numbers first." if busy else line)
            for w in self._asking[step]:
                w.setVisible(not failed)
            self._retry[step].setVisible(bool(failed))
            self._sync_done()
            self._show_figures(numbers or {})
        elif step == "ready":
            line = next((said for key, said in OPEN.items() if key in setup.later), line)
        if moved:
            self.offer_twin(False)
        self.title.setText(title)
        if moved or not self._said:
            self._set_line(line)
        if focused:
            self._focus_first()
        self.show()

    def reset(self) -> None:
        """Another character: nothing typed or said about the last one stays."""
        self.step, self._said = "", False
        self.offer_twin(False)
        for field in (self.name, *self.fields.values()):
            field.clear()

    def _show_people(self, setup: Setup) -> str:
        """The likeliest characters. Returns what to say when there are none."""
        shown = setup.characters[: 3 if self.width() < 1100 else 4]
        for i, button in enumerate(self.people):
            button.setVisible(i < len(shown))
            if i >= len(shown):
                continue
            who = shown[i]
            about = " ".join(str(p) for p in (who.class_, who.level) if p)
            full = f"{who.name} · {about}" if about else who.name
            button.setProperty("who", who.name)
            button.setText(button.fontMetrics().elidedText(full, Qt.TextElideMode.ElideMiddle, 180))
            button.setToolTip(full)
            button.setAccessibleName(full)
            set_props(button, primary=who.playing)
        return "" if shown else NOT_ENGLISH_HINT

    def _focus_first(self) -> None:
        """The pressed button is gone: the keyboard goes on with the new question."""
        page = self.pages[self.step]
        for w in page.findChildren(QWidget):
            if w.isVisibleTo(self) and w.isEnabled() and w.focusPolicy() & Qt.FocusPolicy.TabFocus:
                w.setFocus(Qt.FocusReason.OtherFocusReason)
                return

    def _set_line(self, text: str, tone: str = "text2") -> None:
        self._said = False
        self.line.setText(text)
        set_props(self.line, tone=tone)

    def say(self, text: str, error: bool = False) -> None:
        """What came of the last answer, in place of the line until the next question."""
        self._set_line(f"✕ {text}" if error else text, "bad" if error else "good")
        self._said = True

    def offer_twin(self, on: bool) -> None:
        self.twin.setVisible(on)

    def set_download(self, running: bool, done: int = 0, total: int = 0) -> None:
        self.download.setVisible(running)
        self.bar.setRange(0, max(total, 0))
        self.bar.setValue(min(done, total))
        self.size_label.setText(f"{done / MIB:.1f} of {total / MIB:.1f} MB" if total else "")

    def set_warning(self, text: str) -> None:
        self.warn.setText(f"! {text}" if text else "")

    def set_next(self, text: str) -> None:
        self.next.setText(f"Next in your guide: {text}" if text else "")

    def _show_figures(self, numbers: Mapping[str, float]) -> None:
        self._numbers_shown = {key: numbers[key] for key in self.figures if key in numbers}
        for key, label in self.figures.items():
            value = numbers.get(key)
            unit = "" if key in ("life", "es") else "%"
            text = DASH if value is None else f"{value:,.0f}{unit}".replace("-", "\u2212")
            label.setText(text)
        for button in (self.same, self.differ):
            button.setEnabled(not self._busy and bool(self._numbers_shown))

    # -- the three numbers ------------------------------------------------------------------------

    def _readings(self) -> Mapping[str, float] | None:
        texts = {key: field.text() for key, field in self.fields.items()}
        return {k: float(t) for k, t in texts.items()} if all(texts.values()) else None

    def _sync_done(self, _text: str = "") -> None:
        self.done.setEnabled(not self._busy and self._readings() is not None)

    def _numbers(self) -> None:
        if self.done.isEnabled():
            self.answered.emit("attributes", self._readings())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK_HI))
        p.fillRect(0, 0, 3, self.height(), QColor(EMBER))
