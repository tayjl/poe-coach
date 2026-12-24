"""The Skills tab (skills-tree spec 2): my gems against the guide's, one line per skill."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPaintEvent, QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from poecoach.core.services import PageData
from poecoach.core.services import SkillsPage as SkillsData
from poecoach.ui.character import BlockHead, NamePlate, Stone, _ago
from poecoach.ui.ledger import HeroPair
from poecoach.ui.loot import SIDE_W, SIDE_W_COMPACT
from poecoach.ui.picker import SkillMenu
from poecoach.ui.skilllist import (
    LEVEL_W,
    ROW_PAD_RIGHT,
    ChangeButton,
    SkillList,
    not_due,
    paint_caret,
)
from poecoach.ui.theme import BONE, IRON_DIM, WARN, Role, apply_font
from poecoach.ui.widgets import (
    DASH,
    Job,
    JobSignals,
    set_props,
    stage_name,
    stage_sign,
    v4_label,
)

if TYPE_CHECKING:  # row types only: at run time the UI imports core.services
    from poecoach.core.services import MainSkill
    from poecoach.core.skillspage import SkillChange, SkillRow

log = logging.getLogger(__name__)

READY = True  # the window gives the page a tab only when this is True

MAX_CHANGES = 5
COUNT_H, COUNT_H_COMPACT = 89, 72  # the hero pair's stone
FOOT_H = 60
NO_GEMS_TIP = "Confirm your gems in setup, or paste a PoB code there."
NOT_SAVED = "Not saved, try again"
PICK_MAIN = "! Pick main skill"
_ROW_ORDER = {"later": 2, "extra": 3}  # after the rest


class _Counts(HeroPair):
    """`to change` and `next stage` in the hero pair's place."""

    def __init__(self) -> None:
        super().__init__()
        self.dps.label, self.ehp.label = "to change", "next stage"

    def set_compact(self, compact: bool) -> None:
        super().set_compact(compact)
        if compact:
            self._lay.setContentsMargins(10, 8, 11, 8)
        self.setFixedHeight(COUNT_H_COMPACT if compact else COUNT_H)

    def set_stats(self, stats: Any = None, why: str = "") -> None:
        pass  # the base class shows build numbers; this one is filled by set_counts

    def set_counts(
        self, now: int | None, later: int | None, why: str, no_later: str, partly: bool = False
    ) -> None:
        self.dps.set_value(
            DASH if now is None else str(now),
            why
            if now is None
            else "Gems this stage still asks for" + (f". {why}" if partly else ""),
            WARN if now else BONE,
        )
        self.ehp.set_value(
            DASH if later is None else str(later),
            no_later if later is None else "More gems the next stage asks for",
        )


class _Hairline(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(1)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(IRON_DIM))


def _later(change: SkillChange, data: SkillsData, level: int | None) -> bool:
    """A change of this stage that the guide has not unlocked yet: not one "to change" now."""
    if change.kind == "add_skill":  # core has already judged the level for the row
        return not any(r.name == change.skill and r.state == "missing" for r in data.rows)
    return level is not None and (change.from_level or 0) > level


def _unsure(row: SkillRow, level: int | None) -> bool:
    """A skill that could not be compared: "0 to change" would be a guess."""
    if not row.enabled or row.state in ("extra", "later") or not_due(row, level):
        return False
    return row.state is None or any(g.state is None for g in row.supports)


class _AskButton(QPushButton):
    """The question in the block head when no row can carry the tag."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("msgbutton")  # theme.py keeps these 28 px
        set_props(self, compact=True)
        # 23 = 5 gap, the 8 px caret, 10 edge; :focus too, or the theme's takes the room back
        self.setStyleSheet(
            f"QPushButton {{ color: {WARN}; padding: 0 23px 0 10px; }}"
            "QPushButton:focus { padding: 0 22px 0 9px; }"
        )
        apply_font(self, Role.SMALL)
        self.setFixedHeight(28)
        self.hide()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        paint_caret(QPainter(self), self.width() - 18, self.height(), self.underMouse())


class SkillsPage(QWidget):
    data_stale = Signal()  # the page wrote something: re-read the page data
    open_pairs = Signal(object)  # the pair to edit in Settings; None: just open Pairs
    choose_guide = Signal()  # for the chosen pair
    gem_done = Signal(object)  # a SkillChange the player did in the game
    gem_undone = Signal()  # the last one of them, after all not

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self.compact = False
        self.data = PageData()
        self._owner: tuple[int | None, int] | None = None  # pair and pair_gen on screen
        self._pair_id: int | None = None
        self._level: int | None = None
        self._live: tuple[Any, ...] = ()
        self.skill_menu: SkillMenu | None = None
        self._skill: MainSkill | None = None  # what the list opens with
        self._gone: str | None = None  # the name in the head button
        self._next_pick: tuple[tuple, int] | None = None  # picks and pair_gen still to write
        self._writing: tuple[int | None, int] | None = None  # owner of the pick being written
        self._note = ""
        self._signals = JobSignals(self)
        self._signals.finished.connect(self._on_picked)
        self._build()
        self.set_compact(False)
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
        self.plate = NamePlate()
        self.plate.clicked.connect(lambda: self.open_pairs.emit(None))
        self.counts = _Counts()
        left.addWidget(self.plate)
        left.addWidget(self.counts)
        left.addWidget(self._build_next(), 1)
        left.addWidget(self._build_foot())
        page.addWidget(self.side)

        self.main = Stone()
        lay = self.main.body
        self.head = BlockHead("Skills")
        lay.addWidget(self.head)
        # laid over the head, not in it: 28 px would make the 22 px head taller
        self.ask_button = _AskButton(self.main)
        self.ask_button.clicked.connect(lambda: self._open_list(self.ask_button, right=True))
        self.head.installEventFilter(self)
        self.head.aside.installEventFilter(self)
        self.columns = v4_label("Level", Role.SMALL, "text2", height=16)
        self.columns.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.columns.setContentsMargins(0, 0, ROW_PAD_RIGHT, 0)
        self.columns.setMinimumWidth(LEVEL_W)
        lay.addWidget(self.columns)
        self.list = SkillList()
        lay.addWidget(self.list, 1)
        self.list.viewport().installEventFilter(self)
        self.list.tag.clicked.connect(lambda: self._open_list(self.list.tag))
        self.ask_button.raise_()

        self.message = QWidget()
        box = QVBoxLayout(self.message)
        box.addStretch(1)
        self.msg_title = v4_label("", Role.FIGURE)
        self.msg_body = v4_label("", Role.BODY, "text2")
        self.add_button = QPushButton("Choose")
        self.add_button.setObjectName("msgbutton")  # theme.py keeps these 28 px
        set_props(self.add_button, compact=True)
        self.add_button.setFixedHeight(28)
        self.add_button.clicked.connect(lambda: self.open_pairs.emit(None))
        for w in (self.msg_title, self.msg_body, self.add_button):
            box.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch(1)
        lay.addWidget(self.message, 1)
        page.addWidget(self.main, 1)

        steps = [w for b in self.changes for w in (b, b.done_button)]
        chain = [self.plate, *steps, self.undo_button]
        chain += [self.guide_button, self.ask_button, self.add_button]
        for a, b in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(a, b)

    def _build_next(self) -> QWidget:
        stone = Stone()
        self.next_head = BlockHead("Next")
        stone.body.addWidget(self.next_head)
        self.next_note = v4_label("", Role.LABEL, "text2")
        stone.body.addWidget(self.next_note)
        self.group = QWidget()
        self.group.setFixedHeight(22)
        row = QHBoxLayout(self.group)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.group_name = v4_label("", Role.SMALL, "text2", elide=True)
        row.addWidget(self.group_name)
        row.addWidget(_Hairline(), 1)
        stone.body.addWidget(self.group)
        self.changes = [ChangeButton() for _ in range(MAX_CHANGES)]
        for button in self.changes:
            button.clicked.connect(self._open_change)
            button.done.connect(self.gem_done)
            stone.body.addWidget(button)
        self.added = QWidget()
        row = QHBoxLayout(self.added)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(6)
        self.added_name = v4_label("", Role.SMALL, "good", elide=True)
        self.undo_button = QPushButton("Undo")
        set_props(self.undo_button, link=True)
        self.undo_button.clicked.connect(self.gem_undone)
        row.addWidget(self.added_name, 1)
        row.addWidget(self.undo_button)
        stone.body.addWidget(self.added)
        stone.body.addStretch(1)
        self._next_lay = stone.body
        return stone

    def _build_foot(self) -> QWidget:
        foot = Stone()
        foot.setFixedHeight(FOOT_H)
        foot.body.setContentsMargins(11, 0, 11, 0)
        row = QHBoxLayout()
        row.setSpacing(10)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addStretch(1)
        self.stage = v4_label(DASH, Role.VALUE, elide=True, height=20)
        text.addWidget(self.stage)
        text.addWidget(v4_label("Guide stage", Role.SMALL, "text2", height=16))
        text.addStretch(1)
        row.addLayout(text, 1)
        self.guide_button = QPushButton("Change guide")
        self.guide_button.setObjectName("msgbutton")
        set_props(self.guide_button, compact=True)
        self.guide_button.setFixedHeight(28)
        self.guide_button.clicked.connect(lambda: self.choose_guide.emit())
        row.addWidget(self.guide_button)
        foot.body.addLayout(row)
        return foot

    # -- interface the window uses --------------------------------------------------------------

    def refresh(self) -> None:
        """Re-render from the cached page data, the chosen pair and the live character."""
        self.data = self._services.page_data()  # the cached value only
        state = self._services.pair_state()
        paired = state.status not in ("none_active", "none_saved")
        pair = state.pair if paired else None
        owner = (pair.id if pair else None, self.data.pair_gen)
        if owner != self._owner:
            self._owner = owner
            if self.skill_menu is not None:
                self.skill_menu.close()
            self._next_pick, self._note, self._skill = None, "", None
            self.list.reset()
        self._pair_id = owner[0]
        skills = self.data.skills if paired else None
        self._render_plate(state.status, pair)
        self._render_counts(skills)
        self._render_next(skills)
        self._render_foot(skills, paired)
        # while a pick is written services has not resolved it yet: the rows stay as they are
        if self._writing != owner:
            self._render_main(skills, state.status)

    def update_live(self, live: Any) -> None:
        """Level, stage and zone can move without new page data."""
        if (live.character, live.level, live.stage_label, live.zone) != self._live:
            self.refresh()

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        self.side.setFixedWidth(SIDE_W_COMPACT if compact else SIDE_W)
        self.counts.set_compact(compact)
        for button in self.changes:
            button.set_compact(compact)
        self.list.set_compact(compact)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()  # the build's age counts from now

    # -- rendering ------------------------------------------------------------------------------

    def _render_plate(self, status: str, pair: Any) -> None:
        live = self._services.live_state()
        self._live = (live.character, live.level, live.stage_label, live.zone)
        self._level = None
        if pair is None:
            if status == "none_saved":
                self.plate.set_prompt("No character yet", "Choose one on the Character tab")
            else:
                self.plate.set_prompt("Choose a pair", "On the Character tab")
            return
        mine = live.character == pair.character  # else it speaks of another character
        level = live.level if mine and live.level is not None else pair.level
        self._level = level
        who = (mine and live.ascendancy) or pair.class_
        sub = " · ".join(s for s in (who, f"Level {level}" if level is not None else None) if s)
        stage = stage_sign(live.stage_label, self._services.page_data().panel) if mine else ""
        where = " · ".join(s for s in (stage, live.zone if mine else None) if s)
        self.plate.set_character(pair.character, sub or DASH, where)

    def _lists(self, skills: SkillsData | None) -> tuple[list[SkillChange], list[SkillChange]]:
        """(this stage's changes that apply now, the next stage's)."""
        if skills is None or skills.missing:
            return [], []
        now = [c for c in skills.changes if c.stage is None and not _later(c, skills, self._level)]
        return now, [c for c in skills.changes if c.stage is not None]

    def _render_counts(self, skills: SkillsData | None) -> None:
        now, later = self._lists(skills)
        if skills is None or skills.missing:
            why = {"no_build": "No gems read yet", "no_guide": "No guide chosen"}.get(
                skills.missing if skills else "", "Not known yet"
            )
            self.counts.set_counts(None, None, why, why)
            return
        partly = any(_unsure(r, self._level) for r in skills.rows)
        unsure = not now and partly
        self.counts.set_counts(
            None if unsure else len(now),
            None if skills.next_stage is None else len(later),
            "Some gems cannot be compared",
            "No later guide stage",
            partly,
        )

    def _render_next(self, skills: SkillsData | None) -> None:
        now, later = self._lists(skills)
        items = [*now, *later]
        shown = items[:MAX_CHANGES]
        for i, button in enumerate(self.changes):
            if i < len(shown):
                button.set_change(shown[i])
            button.setVisible(i < len(shown))
        over = len(items) > MAX_CHANGES
        self.next_head.set_aside(f"{MAX_CHANGES} of {len(items)}" if over else "")

        note, tip = "", ""
        missing = skills.missing if skills else "unread"
        if missing == "no_guide":
            note = "No guide chosen"
        elif missing == "no_build":
            note, tip = "No gems read yet\nSee the Character tab", NO_GEMS_TIP
        elif missing is None and not now:
            if any(_unsure(r, self._level) for r in skills.rows):
                note, tip = DASH, "Some gems cannot be compared"
            else:
                note = "Matches the guide"
        self.next_note.setText(note)
        self.next_note.setToolTip(tip)
        self.next_note.setVisible(bool(note))

        added = skills.added if skills is not None else ()
        self.added.setVisible(bool(added))
        if added:
            more = f" and {len(added) - 1} more" if len(added) > 1 else ""
            self.added_name.setText(f"\u2713 {added[-1]}{more} added")
            self.added_name.setToolTip("Since your PoB save: " + ", ".join(added))
            self.undo_button.setAccessibleName(f"Undo {added[-1]}")

        first = sum(c.stage is None for c in shown)  # where the next stage's begin
        self.group.setVisible(first < len(shown))
        if first < len(shown):
            self.group_name.setText(stage_name(shown[first].stage))
            self._next_lay.removeWidget(self.group)
            before = self._next_lay.indexOf(self.changes[first])
            self._next_lay.insertWidget(before, self.group)

    def _render_foot(self, skills: SkillsData | None, paired: bool) -> None:
        name = stage_name(skills.stage) if skills else ""
        self.stage.setText(name or DASH)
        set_props(self.stage, tone=None if name else "muted")
        none = (
            skills is not None
            and skills.missing in ("no_guide", "neither")
            and skills.stage is None
            and not self.data.no_stage
        )
        self.guide_button.setText("Choose guide" if none else "Change guide")
        self.guide_button.setVisible(paired)

    def _render_main(self, skills: SkillsData | None, status: str) -> None:
        title, body = "", ""
        if status in ("none_active", "none_saved"):
            title = "No character yet" if status == "none_saved" else "Choose a pair"
            body = (
                "Choose one on the Character tab"
                if status == "none_saved"
                else "On the Character tab"
            )
        elif skills is not None and skills.missing == "neither":
            title, body = "No skills yet", "See the Character tab"
        self.msg_title.setText(title)
        self.msg_body.setText(body)
        self.add_button.setVisible(status == "none_saved")
        self.message.setVisible(bool(title))

        main = self.data.main_skill if skills is not None and not title else None
        self._skill = main

        aside = ""
        if skills is not None and skills.missing == "no_build":
            aside = "Guide"
        elif skills is not None and skills.build_at and (age := _ago(skills.build_at)):
            aside = f"PoB · {age}"
        self.head.set_aside(self._note or aside)

        rows = skills.rows if skills is not None and not title else ()
        rows = sorted(rows, key=lambda r: _ROW_ORDER.get(r.state, 1))
        tagged = main is not None and main.state in ("auto", "chosen")
        if main is not None:  # one row at most: a socket group can hold two active gems
            marked = [r for r in rows if r.main] if tagged else []
            named = [r for r in marked if main.main and r.name == main.main.name]
            keep = (named or marked or [None])[0]
            rows = [r if r is keep or not r.main else replace(r, main=False) for r in rows]
        missing = skills.missing if skills else None
        self.list.set_rows(rows, missing == "no_build", missing is None, self._level, tagged)
        self.columns.setVisible(bool(rows))
        self.list.setVisible(not title)
        self._render_ask(main)

    def _render_ask(self, main: MainSkill | None) -> None:
        button = self.ask_button
        state = main.state if main else None
        button.setVisible(state in ("ask", "missing"))
        if state == "ask":
            self._gone = None
            button.setAccessibleName("Pick main skill. No DPS yet.")
            button.setToolTip("Your PoB save marks none")
        elif state == "missing":
            self._gone = main.missing
            button.setAccessibleName(f"{main.missing} is gone. Pick main skill.")
            button.setToolTip("Not in your newer PoB save. Pick a skill.")
        self._place_ask()

    def _place_ask(self) -> None:
        """Right edge just before the source aside, centred on the heading."""
        button, head = self.ask_button, self.head
        aside = head.aside
        beside = not aside.isHidden() and aside.y() < head.title.height()
        right = head.x() + (aside.x() - 6 if beside else head.width())
        button.setText(PICK_MAIN)
        if self._gone is not None:
            room = right - head.x() - head.title.sizeHint().width() - 6
            fm = button.fontMetrics()
            frame = button.sizeHint().width() - fm.horizontalAdvance(PICK_MAIN)
            fixed = fm.horizontalAdvance("!  is gone")
            name = fm.elidedText(
                self._gone, Qt.TextElideMode.ElideRight, max(0, room - frame - fixed)
            )
            button.setText(f"! {name} is gone".replace("&", "&&"))
        width = button.sizeHint().width()
        y = head.y() + (head.title.height() - button.height()) // 2
        button.setGeometry(right - width, y, width, button.height())

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        moved = (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide)
        if obj is self.list.viewport():
            if event.type() == QEvent.Type.Resize:  # the scroll bar came or went
                right = ROW_PAD_RIGHT + self.list.width() - obj.width()
                self.columns.setContentsMargins(0, 0, right, 0)
        elif event.type() in moved and not self.ask_button.isHidden():
            self._place_ask()
        return False

    # -- the main skill -------------------------------------------------------------------------

    def _open_list(self, opener: QWidget, right: bool = False) -> None:
        if self._skill is None:
            return
        width = SIDE_W_COMPACT if self.compact else SIDE_W
        menu = self.skill_menu = SkillMenu(opener, self._skill, width)
        gen = self.data.pair_gen  # of the list's rows: services refuses them after a switch
        menu.picked.connect(lambda picks: self._pick(picks, gen))
        menu.aboutToHide.connect(self._list_closed)
        x = opener.width() - width if right else 0
        menu.popup(opener.mapToGlobal(QPoint(x, opener.height())))

    def _list_closed(self) -> None:
        self.skill_menu.deleteLater()  # later: the row click is emitted after this
        self.skill_menu = None

    def _pick(self, picks: tuple, pair_gen: int) -> None:
        current = self._skill
        if current is not None and pair_gen == self.data.pair_gen:
            # the list opened again before the write lands must not undo this pick
            by = {(s.group, s.index): s for s in current.options}
            self._skill = (
                replace(
                    current,
                    state="chosen",
                    main=by[picks[0]],
                    extras=tuple(by[p] for p in picks[1:]),
                )
                if picks
                else None
            )
        self._note = ""
        self._next_pick = (picks, pair_gen)
        if self._writing is None:
            self._write_pick()

    def _write_pick(self) -> None:
        """One write at a time, so picks land in the order they were made."""
        (picks, gen), self._next_pick = self._next_pick, None
        services = self._services
        self._writing = self._owner

        def write() -> None:
            services.set_main_skill(picks, pair_gen=gen)
            services.refresh_build_stats()  # the new numbers, and the choice resolved
            services.refresh_page_data()

        QThreadPool.globalInstance().start(Job("main_skill", write, self._signals))

    def _on_picked(self, _tag: str, _result: Any, error: Exception | None) -> None:
        self._writing = None
        if error is not None:
            log.warning("main skill not set: %s", error)
            if isinstance(error, sqlite3.OperationalError):  # another process holds the database
                self._note = NOT_SAVED
        if self._next_pick is not None:
            self._write_pick()
            return
        self.data_stale.emit()
        self.refresh()

    def _open_change(self) -> None:
        change = self.sender().change
        if change.stage is not None:
            return  # the next stage's: its gem is on no row
        named = [i for i, r in enumerate(self.list.rows) if r.data.name == change.skill]
        if not named:
            return
        wanted = [
            i
            for i in named
            if any(
                g.name == change.gem and g.state in ("missing", "upgrade")
                for g in self.list.rows[i].data.supports
            )
        ]
        self.list.show_row((wanted or named)[0])
