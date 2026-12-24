"""The guide panel's contents: head, stage row, tabs, body and foot, drawn from a `GuidePanel`.

A plain widget with no window flags, hotkey or hide rule: whatever holds it decides those. It only
reads the panel model it is given; looking at another stage changes nothing outside this widget.
The one timer runs while a pop-up is open.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPaintEvent,
)
from PySide6.QtWidgets import QAbstractButton, QWidget

from poecoach.core.models import Outcome
from poecoach.ui.answerview import pct_text, whole
from poecoach.ui.overlay_views import (
    Body,
    Button,
    Head,
    Metrics,
    MoreLine,
    Note,
    Pop,
    PopLine,
    Row,
    Section,
    State,
    View,
    answer_figures,
    answer_of,
    answer_word,
    current_answer,
    draw_text,
    face,
    gear_view,
    hint_words,
    item_pop_key,
    looking_view,
    metrics_for,
    paint_mark,
    plural,
    question_view,
    resistance,
    rewards_view,
    skills_view,
    slot_name,
    text_width,
    tree_view,
    walk_view,
)
from poecoach.ui.theme import (
    BAD,
    BLOCK,
    BLOCK_HI,
    BONE,
    BONE_2,
    EMBER,
    GOOD,
    GROUND,
    IRON,
    PIT,
    R_UNIQUE,
    WARN,
    Role,
)
from poecoach.ui.widgets import SET_BY_YOU, by_hand_text

if TYPE_CHECKING:  # model types only: at run time the UI reads core through services
    from poecoach.core.guidepanel import GuidePanel, PanelAdvice, PanelStep, WeakSlot
    from poecoach.ui.answerview import AnswerView
    from poecoach.ui.character import Walk

VIEWS = ("next", "gear", "skills", "tree")
AWAY_MS = 1000  # a pop-up closes this long after the pointer leaves the panel
_POLL_MS = 200
_EDGE = 3  # 1 px PIT outside 2 px IRON
_TOP_LEVEL = 100  # no stage starts above it

_KEY = Pop(
    "What the marks mean",
    (
        PopLine("Guide from your guide file", "guide", BONE),
        PopLine("Advice from your Path of Building numbers", "advice", BONE),
        PopLine("done", "ok", GOOD),
        PopLine("to do", "get", WARN),
        PopLine("later", "later"),
        PopLine("the guide sets no stats", "open"),
        PopLine("not checked", "unknown"),
    ),
)


# ---------------------------------------------------------------------------------------- chrome


class _Part(QWidget):
    """A fixed strip of the panel: repainted only when what it says changes."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.m: Metrics = metrics_for(1920, 1080)
        self.state: tuple = ()

    def set_state(self, *state) -> None:
        if state != self.state:
            self.state = state
            self.apply()
            self.update()

    def apply(self) -> None:
        pass


class _HeadBar(_Part):
    """The drag handle: a press on it reaches the holder."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.help = Button(self, "icon", "help")
        self.flip = Button(self, "icon", "flip")
        self.close_ = Button(self, "icon", "close")
        self.help.setAccessibleName("What the marks mean")
        self.flip.setAccessibleName("Move to the other side")
        for button in (self.help, self.flip, self.close_):
            button.setToolTip(button.accessibleName())

    def resizeEvent(self, event) -> None:  # noqa: N802
        x = self.width() - 4
        for button in (self.close_, self.flip, self.help):
            x -= 28
            button.setGeometry(x, (self.height() - 28) // 2, 28, 28)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if not self.state:
            return
        title, author = self.state
        p, k, h = QPainter(self), self.m.k, self.height()
        p.fillRect(self.rect(), QColor(GROUND))
        paint_mark(p, "guide", 9, (h - 16) / 2, 16, BONE)
        heading = face(Role.HEADING, k)
        x, end = 31, self.help.x() - 6
        width = min(text_width(heading, title) + 2, end - x)
        cut = draw_text(p, QRectF(x, 0, width, h), title, heading, BONE)
        self.setToolTip(title if cut else "")
        if author and self.m.mode != "compact":
            room = QRectF(x + width + 8, 0, end - x - width - 8, h)
            if room.width() > 30:
                draw_text(p, room, f"by {author}", face(Role.SMALL, k), BONE_2)


class _LevelBox(QAbstractButton):
    """The player's level; while looking at another stage, the way back."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.m = metrics_for(1920, 1080)
        self.level, self.note, self.looking = "?", "", False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_state(self, level: str, note: str, looking: bool) -> None:
        if (level, note, looking) != (self.level, self.note, self.looking):
            self.level, self.note, self.looking = level, note, looking
            self.setAccessibleName("Back to your stage" if looking else f"{note} {level}")
            self.setToolTip("Back to your stage" if looking else "")
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.looking:
            super().mousePressEvent(event)
        else:
            event.ignore()

    def lines(self) -> tuple[tuple[int, int], tuple[int, int]]:
        """(top, height) of the level and of the note under it."""
        big, small = face(Role.FIGURE, self.m.k), face(Role.SMALL, self.m.k)
        top_h, low_h = QFontMetrics(big).height() - 2, QFontMetrics(small).height()
        # a short bar takes its room from the digits' line, never from the note's tails
        top_h = min(top_h, self.height() - low_h)
        top = (self.height() - top_h - low_h) // 2
        return (top, top_h), (top + top_h, low_h)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k, w = QPainter(self), self.m.k, self.width()
        if self.looking:
            p.fillRect(self.rect(), QColor(EMBER if self.underMouse() else IRON))
            p.fillRect(self.rect().adjusted(1, 1, -1, -1), QColor(PIT))
        big, small = face(Role.FIGURE, k), face(Role.SMALL, k)
        (top, top_h), (low, low_h) = self.lines()
        mid = Qt.AlignmentFlag.AlignHCenter
        draw_text(p, QRectF(0, top, w, top_h), self.level, big, BONE, mid)
        note = self.note
        x = 0
        if self.looking:
            x = (w - text_width(small, note) - 15) // 2
            paint_mark(p, "back", x, low + (low_h - 11) / 2, 11, BONE_2)
            x += 15
            mid = Qt.AlignmentFlag.AlignLeft
        draw_text(p, QRectF(x, low, w - x, low_h), note, small, BONE_2, mid)


class _StageBar(_Part):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.prev = Button(self, "icon", "prev")
        self.next = Button(self, "icon", "next")
        self.prev.setAccessibleName("Earlier stage")
        self.next.setAccessibleName("Later stage")
        self.level = _LevelBox(self)

    def resizeEvent(self, event) -> None:  # noqa: N802
        w, h = self.width(), self.height()
        box = round(68 * self.m.k)
        self.level.setGeometry(w - box - 4, 2, box, h - 4)
        self.prev.setGeometry(3, (h - 28) // 2, 28, 28)
        self.next.setGeometry(w - box - 36, (h - 28) // 2, 28, 28)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k, h = QPainter(self), self.m.k, self.height()
        p.fillRect(self.rect(), QColor(BLOCK_HI))
        if not self.state:
            return
        label, sub = self.state
        big, small = face(Role.VALUE, k), face(Role.BODY, k)
        x = 35
        room = self.next.x() - x - 4
        mid = Qt.AlignmentFlag.AlignHCenter
        if text_width(small, sub) > room:
            small = face(Role.SMALL, k)
        top_h, low_h = QFontMetrics(big).height(), QFontMetrics(small).height()
        top = (h - top_h - low_h) // 2
        cut = draw_text(p, QRectF(x, top, room, top_h), label, big, BONE, mid)
        cut |= draw_text(p, QRectF(x, top + top_h, room, low_h), sub, small, BONE_2, mid)
        self.setToolTip(f"{label}\n{sub}" if cut else "")


class _Tab(QAbstractButton):
    def __init__(self, parent: QWidget, name: str) -> None:
        super().__init__(parent)
        self.name = name
        self.m = metrics_for(1920, 1080)
        self.count, self.selected = None, False
        self.setText(name)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_state(self, count: int | None, selected: bool, enabled: bool) -> None:
        if (count, selected, enabled) != (self.count, self.selected, self.isEnabled()):
            self.count, self.selected = count, selected
            self.setEnabled(enabled)
            self.setText(self.name if count is None else f"{self.name} {count}")
            self.update()

    def width_for(self) -> int:
        return text_width(face(Role.TAB, self.m.k), self.text()) + 4

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k = QPainter(self), self.m.k
        p.fillRect(self.rect(), QColor(BLOCK if self.selected else PIT))
        if self.selected:
            p.fillRect(0, self.height() - 2, self.width(), 2, QColor(EMBER))
        lit = self.selected or (self.isEnabled() and self.underMouse())
        colour = IRON if not self.isEnabled() else BONE if lit else BONE_2
        f = face(Role.TAB, k)
        if self.count is None:
            draw_text(p, QRectF(self.rect()), self.name, f, colour, Qt.AlignmentFlag.AlignHCenter)
            return
        name = self.name + " "
        x = (self.width() - text_width(f, self.text())) // 2
        h = self.height()
        draw_text(p, QRectF(x, 0, text_width(f, name) + 2, h), name, f, colour)
        x += text_width(f, name)
        number = str(self.count)
        ink = IRON if self.count == 0 else colour
        draw_text(p, QRectF(x, 0, text_width(f, number) + 2, h), number, f, ink)


class _TabBar(_Part):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.tabs = {name: _Tab(self, name.capitalize()) for name in VIEWS}

    def place(self) -> None:
        """Sized by content, the spare width shared out."""
        pad = 3 if self.m.mode == "compact" else 6
        widths = [t.width_for() + 2 * pad for t in self.tabs.values()]
        spare, x = self.width() - sum(widths), 0
        for i, (tab, width) in enumerate(zip(self.tabs.values(), widths, strict=True)):
            width += spare // len(widths) + (1 if i < spare % len(widths) else 0)
            tab.setGeometry(x, 0, width, self.height())
            x += width

    def resizeEvent(self, event) -> None:  # noqa: N802
        self.place()


class _LastItem(QAbstractButton):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.m = metrics_for(1920, 1080)
        self.lead, self.name = "", ""
        self.answer = ("", "", BONE_2)  # mark, words, colour
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_state(self, lead: str, name: str, answer=("", "", BONE_2)) -> None:
        if (lead, name, answer) != (self.lead, self.name, self.answer):
            self.lead, self.name, self.answer = lead, name, answer
            self.setText(" ".join(filter(None, (lead, name, answer[1]))))
            self.setEnabled(bool(name))
            self.setToolTip("\n".join(filter(None, (name, answer[1]))))
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k, h = QPainter(self), self.m.k, self.height()
        small = face(Role.SMALL, k)
        hover = self.isEnabled() and self.underMouse()
        mark, word, colour = self.answer
        bold = face(Role.BODY, k, 600)
        end = self.width()
        if word:  # never cut: the name gives way
            end -= text_width(small, word) + 1
            draw_text(p, QRectF(end, 0, self.width() - end, h), word, small, colour)
            end -= round(12 * k) + 4
            paint_mark(p, mark, end, (h - 12 * k) / 2, 12 * k, colour)
            end -= 8
        width = text_width(small, self.lead) + 8
        if self.lead == "Last item" and word and end - width < text_width(bold, self.name):
            width = 0  # the name says it is the last item; "Earlier:" always stays
        draw_text(p, QRectF(0, 0, width, h), self.lead, small, BONE if hover else BONE_2)
        draw_text(p, QRectF(width, 0, end - width, h), self.name, bold, BONE)


class _Foot(_Part):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.last = _LastItem(self)

    def apply(self) -> None:
        self._place()

    def _place(self) -> None:
        cap = self._cap()
        self.last.setGeometry(9, 0, max(cap.x() - 17, 0), self.height())

    def _cap(self) -> QRect:
        hotkey = self.state[0] if self.state else ""
        width = text_width(face(Role.SMALL, self.m.k), hotkey) + 12 if hotkey else 0
        high = round(20 * self.m.k)
        return QRect(self.width() - width - 6, (self.height() - high) // 2, width, high)

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._place()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(GROUND))
        if not self.state or not self.state[0]:
            return
        cap = self._cap()
        p.fillRect(cap, QColor(IRON))
        p.fillRect(cap.adjusted(1, 1, -1, -2), QColor(PIT))
        small = face(Role.SMALL, self.m.k)
        draw_text(p, QRectF(cap), self.state[0], small, BONE, Qt.AlignmentFlag.AlignHCenter)


# ------------------------------------------------------------------------------------------ Next


def _step_texts(s: PanelStep, verbs: bool, mods: str, hints: Sequence[str] = ()) -> tuple[str, str]:
    """`mods` is the step's gear row as "1 of 3 guide mods", `hints` what a unique needs."""
    if s.view == "gear":
        rare = "unique" if s.kind == "get_unique" else "rare"
        where = slot_name(s.target, s.where) or s.name
        if s.kind == "improve":
            return (f"Improve {where}" if verbs else where), mods
        name = s.name if s.name != where or s.kind == "get_unique" else f"rare {where.lower()}"
        return (f"Get {name}" if verbs else name), " · ".join((where, *(hints or (rare,))))
    if s.view == "tree":
        return f"{plural(s.points or 0, 'point')} to spend", f"next: {s.name}"
    if s.kind == "add_skill":
        return (f"Add {s.name}" if verbs else s.name), "new skill" if verbs else "skill"
    verb = "Swap in" if s.kind == "swap_support" else "Add"
    return f"{verb} {s.name}", f"support for {s.where}"


def step_words(panel: GuidePanel) -> str:
    """The guide's next step in one line; empty without one."""
    if panel.status != "ok" or not panel.steps:
        return ""
    title, sub = _step_texts(panel.steps[0], True, "")
    return f"{title}, {sub}" if panel.steps[0].kind in ("add_support", "swap_support") else title


def _next_guide(panel: GuidePanel) -> list:
    verbs = panel.compared
    of = "finished" if panel.finished else "do now" if verbs else "for this stage"
    rows: list = [Head("guide", "Guide", of)]
    if panel.undo:
        rows.append(
            Row(
                f"{panel.undo} added",
                mark="ok",
                mark_colour=GOOD,
                weight=400,
                button="Undo",
                press=("undo_gem",),
            )
        )
    if panel.finished:
        rows.append(
            State("Guide complete", "Nothing left in this guide. Advice still updates.", "ok", GOOD)
        )
        return rows
    said = by_hand_text(panel, " in the app")
    ready = [Note(said)] if said else []
    for number, step in enumerate(panel.steps[:3], 1):
        row = next((g for g in panel.gear if g.slot == step.target), None)
        mods = f"{row.hit} of {row.total} guide mods" if row else ""
        unique = row.hint if row and step.kind == "get_unique" else None
        title, sub = _step_texts(step, verbs, mods, hint_words(unique, panel.level))
        button, press = "", None
        if step.change is not None:
            button, press = "Done", ("gem_done", step.change)
        elif unique is not None and not unique.gone:
            button, press = "Trade", ("trade", row.unique)
        rows.append(
            Row(
                title,
                sub,
                "first" if number == 1 else "tall",
                step=str(number),
                colour=R_UNIQUE if step.kind == "get_unique" and not verbs else BONE,
                action=("view", step.view),
                spoken=f"{number}. {title}, {sub}",
                button=button,
                press=press,
            )
        )
    counts = panel.counts
    if not panel.steps:
        known = (counts.gear, counts.skills, counts.tree)
        if None in known:
            said = (
                "Some gear not checked: hover it in game, Ctrl+C",
                "Skills not checked",
                "Tree not checked",
            )
            rows += [Note(text) for count, text in zip(known, said, strict=True) if count is None]
        elif panel.stage:
            done = f"Done for Lv {panel.stage.lvl_min}–{panel.stage.lvl_max}"
            sub = ""
            if panel.stage.position == panel.stage.total:
                sub = "Last stage of this guide"
            elif panel.stage.lvl_max < _TOP_LEVEL:
                sub = f"Next stage at Lv {panel.stage.lvl_max + 1}"
            rows.append(Row(done, sub, "tall", mark="ok", mark_colour=GOOD))
        return rows + ready
    if not verbs:
        return rows + ready
    shown = {step.view for step in panel.steps}
    links, total = [], 0
    for view, count in (("gear", counts.gear), ("skills", counts.skills)):
        rest = (count or 0) - (view in shown)
        if rest > 0:
            total += rest
            links.append((f"{view.capitalize()} {rest}", view))
    if links:
        rows.append(MoreLine(f"{total} more:", tuple(links)))
    return rows + ready


def _next_advice(panel: GuidePanel) -> list:
    head = Head("advice", "Advice", "from your numbers, not the guide")
    if panel.numbers == "loading":
        line = "Guide steps are ready. Advice appears when Path of Building has finished."
        return [head, State("Checking your numbers", line, "wait")]
    if panel.numbers == "failed" or panel.own_numbers is False:
        line = "Path of Building did not start. Guide steps still work."
        return [head, State("Can't tell", line, button="Try again", action=("retry",))]
    if panel.numbers == "no_build" and not panel.answers:
        line = "Finish setup to compare your gear."
        return [
            head,
            State(
                "Can't tell",
                line,
                button="Finish setup",
                action=("finish_setup",),
                primary=True,
            ),
        ]
    rows: list = [head]
    for a in panel.advice[:2]:
        if a.kind == "item":
            if view := current_answer(panel):
                rows.append(_item_row(a, view))
            continue
        rows.append(
            Row(
                f"{slot_name(a.slot, a.label)}: add {a.element} resistance",
                "the guide leaves it open",
                "tall",
                figure=f"{a.value} / {a.cap}%",
                figure_colour=BAD,
                action=("open", a.slot),
                short=f"{slot_name(a.slot, a.label)}: add {a.element} res",
                spoken=f"{a.label}: add {resistance(a.element)}, {a.value} of {a.cap}%",
            )
        )
    if panel.weakest is not None and len(rows) < 3:
        rows.append(_weakest_row(panel.weakest))
    return rows if len(rows) > 1 else []


def _weakest_row(weak: WeakSlot) -> Row:
    pct, unit = max((weak.dps_pct, "DPS"), (weak.ehp_pct, "EHP"))
    where, line = slot_name(weak.slot, weak.label), "for a rare with 3 good stats"
    return Row(
        f"Weakest slot: {where}",
        line,
        "tall",
        figure=f"{pct_text(pct)} {unit}",
        figure_colour=GOOD,
        action=("view", "gear"),
        full="\n".join(weak.stats),
        spoken=f"Weakest slot: {weak.label}, {pct_text(pct)} {unit} {line}",
    )


def _item_row(a: PanelAdvice, view: AnswerView) -> Row:
    gains = [(value, text) for value, text in answer_figures(view) if whole(value) > 0]
    figure = max(gains)[1] if gains else ""
    where, word = slot_name(a.slot, a.label), answer_word(view)[1]
    return Row(
        f"Wear {view.name}",
        f"{where} · {word}",
        "tall",
        figure=figure,
        figure_colour=GOOD,
        mark="" if figure else "▲",  # better for another reason than its numbers
        mark_colour=GOOD,
        action=("item", a.slot),
        spoken=", ".join(filter(None, (f"Wear {view.name}", where, word, figure))),
    )


def next_view(panel: GuidePanel) -> View:
    sections = [rewards_view(panel.rewards)] if panel.rewards else []
    sections.append(Section(tuple(_next_guide(panel))))
    if advice := _next_advice(panel):
        sections.append(Section(tuple(advice), dashed=True))
    return View(tuple(sections))


def blocked_view(panel: GuidePanel) -> View:
    """A state that leaves nothing to list: one mark, headline, line and at most one button."""
    if panel.status == "other_character":
        switch = panel.switch_to is not None
        state = State(
            "Playing another character",
            f"In game: {panel.playing}. poe-coach is following {panel.character}.",
            button="Switch character" if switch else "Choose character",
            action=("switch", panel.switch_to) if switch else ("choose_character",),
            primary=True,
        )
    elif panel.status == "no_guide":
        state = State(
            "No guide yet",
            "A guide is a Path of Building code or a .build file from the game's Build Planner.",
            button="Add a guide",
            action=("add_guide",),
            primary=True,
        )
    elif panel.status == "guide_missing":
        state = State(
            "Guide file is missing",
            f"{panel.guide_file or 'The file'} is no longer in its folder.",
            button="Choose again",
            action=("choose_guide",),
            primary=True,
        )
    elif panel.status == "no_log":
        state = State(
            "Game log not found",
            "poe-coach reads your level from the game's log.",
            button="Find it",
            action=("find_log",),
            primary=True,
        )
    elif panel.status == "level_unknown":
        state = State(
            "Level unknown",
            "Enter an area in the game. Until then you can look through the guide with the "
            "arrows above.",
            extra="poe-coach reads your level from the game's log.",
        )
    else:  # no_stage
        line = []
        if panel.first_level is not None:
            line.append(f"This guide starts at Lv {panel.first_level}.")
        if panel.level is not None:
            line.append(f"You are Lv {panel.level}.")
        state = State(
            "No stage for your level",
            " ".join(line),
            button="Show the first stage" if panel.stages else "",
            action=("look_first",),
        )
    return View((Section((state,)),))


_VIEW_OF = {
    "next": next_view,
    "gear": gear_view,
    "skills": skills_view,
    "tree": tree_view,
}


# ------------------------------------------------------------------------------------- the panel


class OverlayPanel(QWidget):
    """The guide panel. Give it `set_panel(GuidePanel)`; it asks for things through signals."""

    close_requested = Signal()
    flip_requested = Signal()
    show_last_requested = Signal()
    add_guide_requested = Signal()
    choose_guide_requested = Signal()
    choose_character_requested = Signal()
    finish_setup_requested = Signal()
    retry_requested = Signal()
    find_log_requested = Signal()
    switch_requested = Signal(int)  # the pair to follow instead
    # these write something: the buttons wait for what comes of it
    answered = Signal(object, bool)  # the question, yes or no
    gem_done = Signal(object)  # the SkillChange
    gem_undone = Signal()
    reward_got = Signal(str)  # its key
    trade_requested = Signal(str)  # a unique's name

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.view = "next"
        self._panel: GuidePanel | None = None
        self._walk: Walk | None = None  # gear being copied: shown in place of the guide
        self._look: int | None = None  # ordinal of the stage being looked at
        self._running = True
        self._sent = False  # a button that writes was pressed: no second one before its result
        self._hotkey = "Ctrl+G"
        self._screen, self._text = (1920, 1080), "auto"
        self._drawn: tuple = ()
        self._away = 0
        self.head = _HeadBar(self)  # public: the holder drags the panel by it
        self.stage_bar = _StageBar(self)
        self.tab_bar = _TabBar(self)
        self.body = Body(self)
        self.foot = _Foot(self)
        self.pointer_timer = QTimer(self)
        self.pointer_timer.setInterval(_POLL_MS)
        self.pointer_timer.timeout.connect(self._check_pointer)

        self.head.help.clicked.connect(lambda: self.body.toggle_pop("key"))
        self.head.flip.clicked.connect(self._flip)
        self.head.close_.clicked.connect(self._close)
        self.stage_bar.prev.clicked.connect(lambda: self.step_stage(-1))
        self.stage_bar.next.clicked.connect(lambda: self.step_stage(1))
        self.stage_bar.level.clicked.connect(self.back_to_stage)
        for name, tab in self.tab_bar.tabs.items():
            tab.clicked.connect(lambda _=False, v=name: self.show_view(v))
        self.foot.last.clicked.connect(self._show_last)
        self.body.activated.connect(self._activate)
        self.body.pop_changed.connect(self._pop_changed)
        self.set_screen(1920, 1080)

    # -- what the holder calls -------------------------------------------------------------------

    def set_screen(self, width: int, height: int) -> None:
        """Size the panel for a screen, in Qt logical pixels."""
        self._screen = (width, height)
        m = metrics_for(width, height, self._text)
        parts = (self.head, self.stage_bar, self.tab_bar, self.foot)
        for part in parts:
            part.m = m
            part.state = ()
        self.stage_bar.level.m = self.foot.last.m = m
        for tab in self.tab_bar.tabs.values():
            tab.m = m
        for button in (self.head.help, self.head.flip, self.head.close_):
            button.k = m.k
        self.setFixedSize(m.width, m.height)
        self._place_parts()
        self.body.set_metrics(m)
        self._drawn = ()
        self._render()

    def _place_parts(self) -> None:
        """The stage and the tabs belong to the guide: without them the body has their room."""
        m, guide = self.head.m, self._walk is None
        y, inner = _EDGE, m.width - 2 * _EDGE
        stage, tabs = (m.stage, m.tabs) if guide else (0, 0)
        for part, h in (
            (self.head, m.head),
            (self.stage_bar, stage),
            (self.tab_bar, tabs),
            (self.body, m.height - 2 * _EDGE - m.head - stage - tabs - m.foot),
            (self.foot, m.foot),
        ):
            part.setVisible(h > 0)
            part.setGeometry(_EDGE, y, inner, h)
            y += h

    def set_text(self, size: str) -> None:
        """The player's text size: "auto" | "normal" | "large"."""
        if size != self._text:
            self._text = size
            self.set_screen(*self._screen)

    @property
    def model(self) -> GuidePanel | None:
        return self._panel

    def set_panel(self, panel: GuidePanel) -> None:
        self.settled()
        if panel == self._panel:
            return
        old = self._panel
        if old is not None and (panel.stages, panel.character) != (old.stages, old.character):
            self._look = None  # another guide or character
        self._panel = panel
        stage = panel.stage
        if stage is not None and self._look == stage.ordinal:
            self._look = None
        if self.isVisible():
            self._render()

    def settled(self) -> None:
        """What a button wrote is done, or refused: the buttons work again."""
        if self._sent:
            self._sent = False
            self.body.set_buttons(True)

    def set_walk(self, walk: Walk | None) -> None:
        """The gear being copied during setup, or None: the guide."""
        moved, self._walk = (walk is None) != (self._walk is None), walk
        if moved:
            self.body.close_pop()
            self._place_parts()
        if self.isVisible():
            self._render()

    def set_running(self, running: bool) -> None:
        """False: the level is only the last one known."""
        if running == self._running:
            return
        self._running = running
        if self.isVisible():
            self._render()

    def set_hotkey(self, text: str) -> None:
        self._hotkey = text
        label = f"Close ({text})" if text else "Close"
        self.head.close_.setAccessibleName(label)
        self.head.close_.setToolTip(label)
        if self.isVisible():
            self._render()

    def show_view(self, view: str) -> None:
        """ "next" | "gear" | "skills" | "tree". The look at another stage is kept."""
        self.body.close_pop()
        if view != self.view:
            self.view = view
            self._render()
            self.body.scroll_top()

    def step_stage(self, step: int) -> None:
        """Look at an earlier (-1) or later (+1) stage. Only this widget changes."""
        panel = self._panel
        if panel is None or not panel.stages:
            return
        at = self._stage_index()
        to = step - 1 if at is None else at + step
        if at is None and step > 0:
            to = 0
        if not 0 <= to < len(panel.stages):
            return
        ordinal = panel.stages[to].ordinal
        current = panel.stage.ordinal if panel.stage else None
        self._set_look(None if ordinal == current else ordinal)

    def back_to_stage(self) -> None:
        self._set_look(None)

    @property
    def looking(self) -> bool:
        return self._look is not None

    # -- inside ----------------------------------------------------------------------------------

    def _set_look(self, ordinal: int | None) -> None:
        self.body.close_pop()
        if ordinal != self._look:
            self._look = ordinal
            self._render()
            self.body.scroll_top()

    def _stage_index(self) -> int | None:
        """The shown stage's place in `stages`; None in a state that has no stage."""
        panel = self._panel
        ordinal = self._look
        if ordinal is None:
            ordinal = panel.stage.ordinal if panel.stage else None
        return next((i for i, s in enumerate(panel.stages) if s.ordinal == ordinal), None)

    def _render(self) -> None:
        panel, walk = self._panel, self._walk
        if panel is None and walk is None:
            return
        drawn = (panel, walk, self.view, self._look, self._running, self._hotkey)
        if drawn == self._drawn:
            return
        self._drawn = drawn
        if walk is not None:
            got = sum(known for _, known in walk.slots)
            self.head.set_state(f"Your gear: {got} of {len(walk.slots)}", None)
            self.body.set_view(walk_view(walk))
            self.foot.last.set_state("", "")
            self.foot.set_state(self._hotkey)
            return
        compact = self.body.m.mode == "compact"
        at = self._stage_index()
        looking = self._look is not None and at is not None
        blocked = panel.status != "ok" and not looking

        title = "Guide overlay" if panel.status == "no_guide" else panel.title or "Guide"
        self.head.set_state(title, panel.author)

        level = "?" if panel.level is None else str(panel.level)
        if looking or (at is not None and panel.stage):
            stage = panel.stages[at]
            of = f"{at + 1} of {len(panel.stages)}"
            of = of if compact else f"Stage {of}"
            label = stage.label
            if looking:
                sub = f"Just looking · {of}"
            else:
                by_hand = panel.stage.by_hand  # then its level range says little
                sub = SET_BY_YOU + of if by_hand else f"{of} · Lv {stage.lvl_min}–{stage.lvl_max}"
        elif panel.status == "no_guide":
            label, sub = "No guide", ""
        elif panel.status == "other_character":
            label, sub = "No stage", ""
        elif panel.status == "level_unknown" or panel.level is None:
            label, sub = "Level unknown", "No stage yet"
        else:
            label = "No stage"
            start = panel.first_level
            sub = "" if start is None else f"Guide starts at Lv {start}"
        self.stage_bar.set_state(label, sub)
        self.stage_bar.prev.setEnabled(at is not None and at > 0)
        self.stage_bar.next.setEnabled(
            bool(panel.stages) and (at is None or at < len(panel.stages) - 1)
        )
        if looking:
            note = "go back"
        else:
            last_known = not self._running and panel.level is not None
            note = "last known" if last_known else "your level"
        self.stage_bar.level.set_state(level, note, looking)

        counts = panel.counts
        numbered = not looking and not blocked and panel.compared
        for name, tab in self.tab_bar.tabs.items():
            count = getattr(counts, name, None) if numbered else None
            tab.set_state(count, name == self.view and not blocked, not blocked)
        self.tab_bar.place()

        if looking:
            view = looking_view(self.view, panel.stages[at])
        elif blocked:
            view = blocked_view(panel)
        else:
            view = _VIEW_OF[self.view](panel)
        if panel.ask is not None and not looking:
            view.sections = (question_view(panel.ask), *view.sections)
        view.pops["key"] = _KEY
        self.body.set_view(view)

        last = panel.last
        if last is None:
            self.foot.last.set_state("No item checked yet", "")
        else:
            mark, word, colour = "", "", BONE_2
            view = answer_of(last)
            if view:
                mark, word, colour = answer_word(view)
            # without numbers no answer is current; "Can't tell" is all a missing build can say
            unsure = view is None or view.answer.outcome is Outcome.CANT_TELL
            current = last.current and (panel.answers or (panel.numbers == "no_build" and unsure))
            self.foot.last.set_state(
                "Last item" if current else "Earlier:",
                last.name,
                (mark, word, colour if current else BONE_2),
            )
        self.foot.set_state(self._hotkey)

    def _activate(self, action: tuple) -> None:
        kind, *rest = action
        if kind == "pop":
            self.body.toggle_pop(rest[0])
        elif kind == "view":
            self.show_view(rest[0])
        elif kind == "open":
            self.show_view("gear")
            self.body.open_pop(("open", rest[0]))
        elif kind == "item":
            self.show_view("gear")
            self.body.open_pop(item_pop_key(rest[0], self.body.view.pops))
        elif kind == "switch":
            self.body.close_pop()
            self.switch_requested.emit(rest[0])
        elif kind == "look_first":
            self.body.close_pop()
            self.step_stage(1)
        elif kind == "trade":
            self.trade_requested.emit(rest[0])
        elif kind in ("answer", "gem_done", "undo_gem", "reward"):
            if self._sent:
                return
            self._sent = True
            self.body.close_pop()
            self.body.set_buttons(False)
            {
                "answer": self.answered,
                "gem_done": self.gem_done,
                "undo_gem": self.gem_undone,
                "reward": self.reward_got,
            }[kind].emit(*rest)
        else:
            self.body.close_pop()
            {
                "add_guide": self.add_guide_requested,
                "choose_guide": self.choose_guide_requested,
                "choose_character": self.choose_character_requested,
                "finish_setup": self.finish_setup_requested,
                "retry": self.retry_requested,
                "find_log": self.find_log_requested,
            }[kind].emit()

    def _flip(self) -> None:
        self.body.close_pop()
        self.flip_requested.emit()

    def _close(self) -> None:
        self.back_to_stage()  # it always opens on now
        self.body.close_pop()
        self.close_requested.emit()

    def _show_last(self) -> None:
        self.body.close_pop()
        self.show_last_requested.emit()

    # -- pop-up rules and painting ---------------------------------------------------------------

    def reset(self) -> None:
        """The holder calls this when the user closes the panel by hotkey: back to now,
        nothing unfolded. An automatic hide (Alt+Tab) does not call it."""
        self.back_to_stage()
        self.body.close_pop()

    def _pop_changed(self, is_open: bool) -> None:
        self._away = 0
        if is_open:
            self.pointer_timer.start()
        else:
            self.pointer_timer.stop()

    def next_view(self) -> None:
        self.show_view(VIEWS[(VIEWS.index(self.view) + 1) % len(VIEWS)])

    def _pointer_inside(self) -> bool:
        return self.rect().contains(self.mapFromGlobal(QCursor.pos()))

    def _check_pointer(self) -> None:
        self._away = 0 if self._pointer_inside() else self._away + _POLL_MS
        if self._away >= AWAY_MS:
            self.body.close_pop()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.body.close_pop()  # any other click in the panel
        event.ignore()  # the holder may drag by the head

    def showEvent(self, event) -> None:  # noqa: N802
        self._render()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.body.close_pop()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PIT))
        p.fillRect(self.rect().adjusted(1, 1, -1, -1), QColor(IRON))
        p.fillRect(self.rect().adjusted(_EDGE, _EDGE, -_EDGE, -_EDGE), QColor(PIT))
