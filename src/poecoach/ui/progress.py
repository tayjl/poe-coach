"""Progress page (redesign spec 5): act tiles, quest rewards, guide match and the level band."""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QThreadPool, Signal
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QHelpEvent,
    QHideEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygon,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import NO_STAGE, PairError, QuestRow, SlotView, item_class
from poecoach.ui.art import symbol_for, symbol_image
from poecoach.ui.character import BlockHead, NamePlate, Stone
from poecoach.ui.itemtip import place_under
from poecoach.ui.levelplot import LevelPlot
from poecoach.ui.ornament import FocusVisible, paint_focus_ring, stone_edges
from poecoach.ui.quests import ACTS
from poecoach.ui.theme import (
    BLOCK_HI,
    BONE_2,
    EMBER,
    HERO_COMPACT_PX,
    I_MAGIC,
    I_NORMAL,
    I_RARE,
    I_UNIQUE,
    IRON,
    IRON_DIM,
    PIT,
    WARN,
    Role,
    font,
    left_width,
)
from poecoach.ui.uniques import StageUniques
from poecoach.ui.widgets import (
    DASH,
    Job,
    JobSignals,
    by_hand_text,
    mod_words,
    set_props,
    stage_name,
    stage_sign,
    v4_label,
)

READY = True  # the window gives the page a tab only when this is True

log = logging.getLogger(__name__)

MAX_ROWS, MAX_CELLS, MAX_SLOTS = 3, 12, 4
NOT_READ = "Quest rewards not read yet"
STALE = "! Pair changed, try again"
NOT_SAVED = "! Not saved, try again"
NO_ACT = "Current act not read yet"
_OPEN = ("not_done", "None")  # a stat quest not taken, a choice not made
_INK = {"Normal": I_NORMAL, "Magic": I_MAGIC, "Rare": I_RARE, "Unique": I_UNIQUE}

# applied to the reward's first line, in order
_SHORTER = (
    ("Weapon Set Passive Skill Points", "weapon points"),
    ("Passive Skill Points", "points"),
    ("Elemental Ailment Threshold", "ailment threshold"),
    # the two that would otherwise not fit four words
    ("also applies to Elemental Damage", "vs elements"),
    ("Global Armour, Evasion and Energy Shield", "armour, evasion, ES"),
)


def short_reward(text: str) -> str:
    """ "5% increased maximum Life" -> "+5% max life": the first line, at most four words."""
    line = text.split("\n")[0].strip()
    increased = " increased " in line
    for long, short in _SHORTER:
        line = line.replace(long, short)
    out: list[str] = []
    for word in line.split():
        if word in ("to", "increased", "of"):
            continue
        if word != "ES":
            word = word.lower()
        word = "max" if word == "maximum" else re.sub(r"^resistances?$", "res", word)
        out.append(word)
    numbers = 1 if out and any(c.isdigit() for c in out[0]) else 0
    shown = " ".join(out[: numbers + 4])
    # a "%" without its "increased" would otherwise lose its sign
    return f"+{shown}" if increased and shown[:1].isdigit() else shown


def _taken(q: QuestRow) -> bool:
    # an "auto" value for a quest not reached yet is only PoB's default, not something taken
    return q.value not in _OPEN and (q.source != "auto" or q.reached)


def _act_known(quests: tuple[QuestRow, ...]) -> bool:
    # an unknown act outside the endgame reaches nothing
    return any(q.reached for q in quests)


def _known(quests: list[QuestRow] | tuple[QuestRow, ...], act_known: bool) -> bool:
    """Can a count be shown: the act is known, or the user or their PoB save answered them all.
    A count over some answers would claim to know the rest."""
    return bool(quests) and (act_known or all(q.source != "auto" for q in quests))


def _open_rows(quests: tuple[QuestRow, ...]) -> list[QuestRow]:
    """The same rows the Next rail counts (core/next_steps.py)."""
    return [q for q in quests if q.reached and q.kind in ("stat", "choice") and not _taken(q)]


def _pip_tip(q: QuestRow) -> str:
    if q.kind == "choice" and not _taken(q):
        return f"Pick 1 of {len(q.options)} · {q.info}"
    return f"{short_reward(q.reward)} · {q.info}"


def _totals(quests: tuple[QuestRow, ...]) -> list[tuple[str, str]]:
    """Taken rewards as (number, label), equal unit and label added up, largest first."""
    sums: dict[tuple[str, str], int] = {}
    for q in quests:
        if not _taken(q):
            continue
        short = short_reward(q.reward)
        m = re.match(r"\+(\d+)(%?) (.+)", short)
        number, unit, label = (int(m[1]), m[2], m[3]) if m else (0, "", short)
        sums[unit, label] = sums.get((unit, label), 0) + number
    ranked = sorted(sums.items(), key=lambda kv: -kv[1])
    return [(f"+{n}{unit}" if n else DASH, label) for (unit, label), n in ranked]


def _share_baseline(word: QLabel, number: QLabel) -> None:
    """Put `word` on `number`'s baseline, from the two fonts, so other display scales hold.
    Both must start at the same y; the number is centred in its fixed height."""
    big, small = number.fontMetrics(), word.fontMetrics()
    base = (number.height() - big.height()) // 2 + big.ascent()
    word.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    word.setContentsMargins(0, base - small.ascent(), 0, 0)
    word.setFixedHeight(number.height())


def _set(label: QLabel, text: str, tone: str | None = None, tip: str = "") -> None:
    label.setText(text)
    label.setToolTip(tip)
    set_props(label, tone="muted" if text == DASH else tone)


class _Raised(Stone):
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK_HI))
        stone_edges(p, self.rect())


class _ActTile(FocusVisible, Stone):
    def __init__(self, act: int) -> None:
        super().__init__()
        self.act = act
        self.here = False
        self._quests: list[QuestRow] = []
        self._tip = ""
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(84)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.head = v4_label(ACTS[act], Role.HEADING, "text2", height=20)
        self.count = v4_label("", Role.STAGE, height=30)
        for label in (self.head, self.count):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.body.addWidget(label)
        self.body.addStretch(1)

    def set_quests(self, quests: list[QuestRow], here: bool, act_known: bool) -> None:
        self._quests, self.here = quests, here
        taken = sum(_taken(q) for q in quests)
        if _known(quests, act_known):
            done = taken == len(quests)
            _set(self.count, f"{taken}/{len(quests)}", "text2" if done else None)
            self.setAccessibleName(f"{ACTS[self.act]}: {taken} of {len(quests)} rewards taken")
        else:
            why = NO_ACT if quests else NOT_READ
            _set(self.count, DASH, tip=why)
            self.setAccessibleName(f"{ACTS[self.act]}: {why.lower()}")
        lines = [
            _pip_tip(q) + (", not taken" if not _taken(q) and _known([q], act_known) else "")
            for q in quests
        ]
        self.setAccessibleDescription(". ".join(lines))
        self._tip = "\n".join(lines) or NOT_READ
        set_props(self.head, tone=None if here else "text2")
        self.update()

    def pips(self) -> list[tuple[QRect, QuestRow]]:
        n = len(self._quests)
        x = (self.width() - (13 * n - 3)) // 2
        return [
            (QRect(x + 13 * i, self.height() - 20, 10, 10), q) for i, q in enumerate(self._quests)
        ]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if not self.here:
            super().paintEvent(event)  # before our painter: a widget takes one at a time
        p = QPainter(self)
        if self.here:
            p.fillRect(self.rect(), QColor(BLOCK_HI))
            stone_edges(p, self.rect())
            p.fillRect(0, 0, self.width(), 2, QColor(EMBER))
            mid = self.width() // 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(EMBER))
            p.drawPolygon(QPolygon([QPoint(mid - 5, 2), QPoint(mid + 5, 2), QPoint(mid, 7)]))
        # amber only for what can be taken now: as many as "rewards left" says
        open_ = _open_rows(tuple(self._quests))
        for rect, q in self.pips():
            if _taken(q):
                p.fillRect(rect, QColor(BONE_2))
            else:
                p.setPen(QPen(QColor(WARN if q in open_ else IRON), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(rect.adjusted(1, 1, -1, -1))
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()))

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusInEvent(event)
        if self.focus_visible and event.reason() != Qt.FocusReason.ActiveWindowFocusReason:
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), self._tip, self)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusOutEvent(event)
        QToolTip.hideText()

    def tip_at(self, pos: QPoint) -> str:
        return next((_pip_tip(q) for rect, q in self.pips() if rect.contains(pos)), "")

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            text = self.tip_at(event.pos()) or ("" if self._quests else NOT_READ)
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


class _RewardRow(QWidget):
    """One open reward. The rows stay put and change their content, so keyboard focus survives."""

    def __init__(self) -> None:
        super().__init__()
        self.quest: QuestRow | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 1, 0, 0)
        row.setSpacing(8)
        self.reward = v4_label("", Role.VALUE, elide=True)
        self.reward.setFixedWidth(150)
        self.where = v4_label("", Role.BODY, "text2", elide=True)
        self.button = QPushButton()
        set_props(self.button, compact=True)
        self.button.setFixedSize(96, 28)
        row.addWidget(self.reward)
        row.addWidget(self.where, 1)
        row.addWidget(self.button)

    def set_quest(self, q: QuestRow) -> None:
        self.quest = q
        choice = q.kind == "choice"
        reward = f"Pick 1 of {len(q.options)}" if choice else short_reward(q.reward)
        self.reward.setText(reward)
        where = f"{q.info} · {ACTS[q.act]}"
        self.where.setText(where)
        self.where.setToolTip(q.reward.replace("\n\t", "\n"))
        self.button.setText("Choose" if choice else "Mark taken")
        self.button.setAccessibleName(
            f"Choose reward: {where}" if choice else f"Mark taken: {reward}, {where}"
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(0, 0, self.width(), 1, QColor(IRON_DIM))


class _Cell(QWidget):
    def __init__(self, rule: bool) -> None:
        super().__init__()
        self._rule = rule
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8 if rule else 0, 0, 8, 0)
        lay.setSpacing(0)
        self.number = v4_label("", Role.FIGURE)
        self.label = v4_label("", Role.SMALL, "text2", elide=True, height=16)
        lay.addWidget(self.number)
        lay.addWidget(self.label)

    def set_compact(self, compact: bool) -> None:
        self.number.setFont(font(Role.VALUE if compact else Role.FIGURE))
        self.number.setFixedHeight(20 if compact else 24)
        self.setFixedHeight(36 if compact else 40)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if self._rule:
            QPainter(self).fillRect(0, 0, 1, self.height(), QColor(IRON_DIM))


class _Well(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._symbol, self._ink = "unknown", I_NORMAL

    def set_item(self, view: SlotView) -> None:
        self._symbol = symbol_for(view.slot, item_class(view))
        self._ink = _INK.get((view.rarity or "").title(), I_NORMAL)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(PIT))
        side = self.width() - 6
        p.drawImage(
            QPoint(3, 3),
            symbol_image(self._symbol, side, side, self._ink, self.devicePixelRatioF()),
        )


class _Pips(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.hit = self.total = 0
        self.setFixedHeight(8)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        for i in range(self.total):
            rect = QRectF(11 * i, 0, 8, 8)
            if i < self.hit:
                p.fillRect(rect, QColor(BONE_2))
            else:
                p.setPen(QPen(QColor(WARN), 1))
                p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))


class _SlotRow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.well = _Well()
        self.label = v4_label("", Role.BODY, "text2", elide=True, height=20)
        self.value = v4_label("", Role.VALUE, height=20)
        self.pips = _Pips()
        text = QVBoxLayout()
        text.setSpacing(3)
        top = QHBoxLayout()
        top.addWidget(self.label, 1)
        top.addWidget(self.value)
        text.addStretch(1)
        text.addLayout(top)
        text.addWidget(self.pips)
        text.addStretch(1)
        row.addWidget(self.well)
        row.addLayout(text, 1)

    def set_view(self, view: SlotView) -> None:
        hit, n = len(view.mods_hit), len(view.mods_hit) + len(view.mods_missing)
        self.well.set_item(view)
        self.label.setText(view.label)
        self.value.setText(f"{hit}/{n}")
        self.pips.hit, self.pips.total = hit, n
        self.pips.update()
        missing = ", ".join(map(mod_words, view.mods_missing))
        tip = f"Missing: {missing}" if missing else "All matched"
        self.setToolTip(tip)
        self.setAccessibleName(f"{view.label} {hit} of {n} guide stats. {tip}")


class ProgressPage(QWidget):
    data_stale = Signal()  # the page wrote something (set_quest): re-read the page data
    trade_requested = Signal(str)  # a unique to look for on the trade site
    quest_set = Signal()  # PoB's numbers count it
    stage_set = Signal()  # another guide stage: a card worked out before this is now wrong
    open_pairs = Signal(object)  # the pair to edit in Settings; None: just open Pairs
    choose_guide = Signal()  # for the chosen pair

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self.compact = False
        self._pair_id: int | None = None
        self._written = float("-inf")  # time of the last saved answer
        self._live: tuple[int | None, str | None] = (None, None)
        self._message = ""
        self._slots_run = 0  # only the newest slots read is shown
        self._signals = JobSignals()
        self._signals.finished.connect(self._on_job)
        self.menu: QMenu | None = None
        self._build()
        self.set_compact(False)
        self.refresh()

    # -- building -------------------------------------------------------------------------------

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(0)

        self.plate = NamePlate()
        self.plate.clicked.connect(lambda: self.open_pairs.emit(None))
        outer.addWidget(self.plate, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        self.content = QWidget()
        page = QVBoxLayout(self.content)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(4)
        outer.addWidget(self.content, 1)

        tiles = QHBoxLayout()
        tiles.setSpacing(4)
        self.tiles = [_ActTile(act) for act in ACTS]
        for tile in self.tiles:
            tiles.addWidget(tile, 1)
        page.addLayout(tiles)

        middle = QHBoxLayout()
        middle.setSpacing(4)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(self._build_rewards())
        left.addWidget(self._build_taken(), 1)
        middle.addLayout(left, 1)
        middle.addWidget(self._build_guide())
        page.addLayout(middle, 1)

        self.level = LevelPlot()
        page.addWidget(self.level)

        order = [
            *self.tiles,
            *(r.button for r in self.rows),
            self.guide_button,
            self.stage_button,
            self.uniques_button,
        ]
        for a, b in zip(order, order[1:], strict=False):
            QWidget.setTabOrder(a, b)

    def _build_rewards(self) -> QWidget:
        self.rewards = _Raised()
        head = QHBoxLayout()
        head.setSpacing(10)
        self.left_count = v4_label("", Role.HERO)
        self.message = v4_label("", Role.SMALL, "warn")
        self.more = v4_label("", Role.SMALL, "text2")
        self.left_word = v4_label("rewards left", Role.BODY, "text2")
        top = Qt.AlignmentFlag.AlignTop  # their baselines are set by _share_baseline
        head.addWidget(self.left_count, 0, top)
        head.addWidget(self.left_word, 0, top)
        head.addStretch(1)
        head.addWidget(self.message, 0, top)
        head.addWidget(self.more, 0, top)
        self.rewards.body.addLayout(head)
        self.rows = [_RewardRow() for _ in range(MAX_ROWS)]
        for row in self.rows:
            row.button.clicked.connect(lambda _=False, row=row: self._answer(row))
            self.rewards.body.addWidget(row)
        self.rewards.body.addStretch(1)
        return self.rewards

    def _build_taken(self) -> QWidget:
        self.taken = Stone()
        self.taken_head = BlockHead("Taken")
        self.taken.body.addWidget(self.taken_head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(8)
        self.cells = [_Cell(i % 4 > 0) for i in range(MAX_CELLS)]
        for i, cell in enumerate(self.cells):
            grid.addWidget(cell, i // 4, i % 4)
        for column in range(4):
            grid.setColumnStretch(column, 1)
        self.taken.body.addLayout(grid)
        self.taken.body.addStretch(1)
        return self.taken

    def _build_guide(self) -> QWidget:
        self.side = QWidget()
        column = QVBoxLayout(self.side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        stone = self.guide = Stone()
        self.guide_head = BlockHead("Guide")
        self.guide_head.aside.setToolTip("Your guide's stage for this level")
        stone.body.addWidget(self.guide_head)
        self.fits = v4_label("", Role.BODY, "warn", elide=True)
        stone.body.addWidget(self.fits)
        total = QHBoxLayout()
        total.setSpacing(8)
        self.guide_total = v4_label("", Role.BIG, height=36)
        self.guide_word = v4_label("guide stats", Role.BODY, "text2")
        total.addWidget(self.guide_total, 0, Qt.AlignmentFlag.AlignTop)
        total.addWidget(self.guide_word, 0, Qt.AlignmentFlag.AlignTop)
        _share_baseline(self.guide_word, self.guide_total)
        total.addStretch(1)
        stone.body.addLayout(total)
        self.no_guide = v4_label("No guide chosen", Role.BODY, "text2")
        stone.body.addWidget(self.no_guide)
        self.slot_rows = [_SlotRow() for _ in range(MAX_SLOTS)]
        for row in self.slot_rows:
            row.hide()
            stone.body.addWidget(row)
        stone.body.addStretch(1)
        column.addWidget(stone, 1)

        self.foot = Stone()
        self.guide_button = QPushButton("Change guide")
        set_props(self.guide_button, compact=True)
        self.guide_button.setFixedHeight(28)
        self.guide_button.clicked.connect(lambda: self.choose_guide.emit())
        self.stage_button = QPushButton("Change stage")
        set_props(self.stage_button, compact=True)
        self.stage_button.setFixedHeight(28)
        self.stage_button.clicked.connect(self._choose_stage)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        buttons.addWidget(self.guide_button)
        buttons.addWidget(self.stage_button)
        self.uniques_button = QPushButton("Uniques")
        set_props(self.uniques_button, compact=True)
        self.uniques_button.setFixedHeight(28)
        self.uniques_button.setToolTip("Every unique the guide wants, by stage")
        self.uniques_button.clicked.connect(self._show_uniques)
        buttons.addWidget(self.uniques_button)
        buttons.addStretch(1)
        self.foot.body.addLayout(buttons)
        column.addWidget(self.foot)
        return self.side

    # -- state in -------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Re-render from the cached page data, the chosen pair and the live act."""
        self.data = self._services.page_data()
        state = self._services.pair_state()
        chosen = state.status in ("ok", "other_character")
        self._pair_id = state.pair.id if chosen else None
        self.plate.setVisible(not chosen)
        self.content.setVisible(chosen)
        self._slots_run += 1
        if not chosen:
            self._prompt(state.status)
            return
        live = self._services.live_state()
        self._live = (live.act, live.stage_label)
        self._show_tiles(live.act)
        self._show_rewards()
        self._show_taken()
        self._show_guide(live.stage_label or "")
        self.level.set_history(self.data.levels)

    def update_live(self, live: Any) -> None:
        """The act and the stage can move without new page data."""
        if self.content.isVisibleTo(self) and (live.act, live.stage_label) != self._live:
            self.refresh()

    def _prompt(self, status: str) -> None:
        for row in self.slot_rows:
            row.hide()
        if status == "none_saved":
            self.plate.set_prompt("No character yet", "Choose one on the Character tab")
            return
        self.plate.set_prompt("Choose a pair", "")
        # listing stats the save files: off the GUI thread
        self._start("pairs", self._services.list_pairs)

    def _start(self, kind: str, fn: Any) -> None:
        QThreadPool.globalInstance().start(Job(f"{kind}:{self._slots_run}", fn, self._signals))

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        kind, run = tag.split(":")
        if int(run) != self._slots_run:
            return
        if error is not None:
            log.error("%s read failed", kind, exc_info=error)
            result = []
        if kind == "pairs":
            if result:
                self.plate.set_prompt("Choose a pair", f"{len(result)} saved")
            return
        listed = [v for v in result if v.mods_hit or v.mods_missing]
        listed.sort(key=lambda v: -len(v.mods_missing))
        for i, row in enumerate(self.slot_rows):
            if i < len(listed):
                row.set_view(listed[i])
            row.setVisible(i < len(listed))

    def _show_tiles(self, act: int | None) -> None:
        act_known = _act_known(self.data.quests)
        for tile in self.tiles:
            quests = [q for q in self.data.quests if q.act == tile.act]
            tile.set_quests(quests, tile.act == act, act_known)

    def _show_rewards(self) -> None:
        quests = self.data.quests
        open_ = _open_rows(quests)
        # no act and not in the endgame: nothing is reached, so how many are left is unknown
        if _act_known(quests):
            _set(self.left_count, str(len(open_)))
            self.rewards.setAccessibleName(f"{len(open_)} rewards left")
        else:
            why = NO_ACT if quests else NOT_READ
            _set(self.left_count, DASH, tip=why)
            self.rewards.setAccessibleName(why)
        for i, row in enumerate(self.rows):
            if i < len(open_):
                row.set_quest(open_[i])
            row.setVisible(i < len(open_))
        extra = len(open_) - MAX_ROWS
        self.more.setText(f"+{extra} more" if extra > 0 else "")
        self.message.setText(self._message)
        # with nothing to answer, Taken gets the room
        if open_:
            self.rewards.setFixedHeight(176 if self.compact else 203)
        else:
            self.rewards.setMinimumHeight(0)
            self.rewards.setMaximumHeight(self.rewards.sizeHint().height())

    def _show_taken(self) -> None:
        quests = self.data.quests
        totals = _totals(quests)
        known = _known(quests, _act_known(quests))
        self.taken_head.set_aside(
            f"{sum(_taken(q) for q in quests)}/{len(quests)}" if known else DASH
        )
        rest = ", ".join(f"{n} {label}" for n, label in totals[MAX_CELLS:])
        why = "" if known else NO_ACT if quests else NOT_READ
        self.taken_head.aside.setToolTip(why or (f"Not shown: {rest}" if rest else ""))
        for i, cell in enumerate(self.cells):
            if i < len(totals):
                number, label = totals[i]
                cell.number.setText(number)
                cell.label.setText(label)
                cell.label.setToolTip(label)
                cell.setAccessibleName(f"{number} {label}")
            cell.setVisible(i < len(totals))

    def _show_guide(self, stage: str) -> None:
        panel = self.data.panel
        self.guide_head.set_aside(stage_sign(stage, panel))
        auto = panel.stage.auto if panel and panel.stage else None
        said = f"Your level fits {stage_name(auto)}" if auto else by_hand_text(panel)
        _set(self.fits, said, "warn" if auto else "text2")
        self.fits.setVisible(bool(said))
        self.stage_button.setVisible(bool(panel and panel.stages))
        self.uniques_button.setVisible(bool(panel and panel.uniques))
        total, known = self.data.guide_total, bool(self.data.quests)
        no_stage, skills = self.data.no_stage, self.data.skills
        # A stage with nothing to count is still a guide: only no stage at all means none.
        unread = not no_stage and skills is not None and skills.stage is None
        chosen = self._services.pair_state().pair.guide
        gone = unread and chosen is not None and chosen.state == "missing"
        none = no_stage or unread
        self.no_guide.setText(
            NO_STAGE if no_stage else "Guide file is missing" if gone else "No guide chosen"
        )
        self.no_guide.setVisible(none)
        self.guide_total.setVisible(not none)
        self.guide_word.setVisible(not none)
        if total:
            _set(self.guide_total, f"{self.data.guide_hit}/{total}")
            self._start("slots", self._services.character_slots)  # reads guide files
        else:
            tip = "Nothing to count" if known else "Guide match not read yet"
            _set(self.guide_total, DASH, tip=tip)
            for row in self.slot_rows:
                row.hide()
        self.guide_button.setText("Choose guide" if unread and not gone else "Change guide")

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        hero = font(Role.HERO)
        if compact:
            hero.setPixelSize(HERO_COMPACT_PX)
        self.left_count.setFont(hero)
        self.left_count.setFixedHeight(40 if compact else 52)
        for word in (self.left_word, self.message, self.more):
            _share_baseline(word, self.left_count)
        for row in self.rows:
            row.setFixedHeight(37 if compact else 40)
        for cell in self.cells:
            cell.set_compact(compact)
        for row in self.slot_rows:
            side = 30 if compact else 40
            row.well.setFixedSize(side, side)
            row.setFixedHeight(40 if compact else 48)
        width = left_width(960 if compact else 1180)
        self.side.setFixedWidth(width)
        self.plate.setFixedWidth(width)
        self.foot.setFixedHeight(43 if compact else 46)
        self.level.setFixedHeight(143 if compact else 213)
        if hasattr(self, "data") and self.content.isVisibleTo(self):
            self._show_rewards()

    # -- answers --------------------------------------------------------------------------------

    def _answer(self, row: _RewardRow) -> None:
        # the generation the shown rows were made for, not the current one
        q, gen = row.quest, self.data.pair_gen
        # the next quest moves under the pointer: a double click must not answer it too
        since = (time.monotonic() - self._written) * 1000
        if q is None or since < QApplication.doubleClickInterval():
            return
        if q.kind != "choice":
            self._write(q.key, "done", gen)
            return
        menu = self.menu = QMenu(self)
        menu.setToolTipsVisible(True)
        for option in q.options:
            line = option.replace("\n\t", ", ")
            action = menu.addAction(line if len(line) <= 80 else f"{line[:79]}…")
            action.setData(option)
            action.setToolTip(option.replace("\n\t", "\n"))
        menu.triggered.connect(lambda action: self._write(q.key, action.data(), gen))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(row.button.mapToGlobal(QPoint(0, row.button.height() + 2)))
        menu.setActiveAction(menu.actions()[0])

    def _choose_stage(self) -> None:
        """The one place that changes which guide stage item checks use."""
        panel, gen = self.data.panel, self.data.pair_gen
        now = panel.stage
        menu = self.menu = QMenu(self)
        menu.addAction("Use this stage").setEnabled(False)
        # each label once: the choice is stored by label
        stages = {s.label.lower(): s for s in reversed(panel.stages)}
        labels = [None, *(s.label for s in panel.stages if stages[s.label.lower()] is s)]
        for label in labels:
            text = "Automatic"
            if label is not None:
                s = stages[label.lower()]
                text = f"{stage_name(label)} · Lv {s.lvl_min}–{s.lvl_max}"
            action = menu.addAction(text)
            action.setData(label)
            action.setCheckable(True)
            chosen = now.label if now is not None and now.by_hand else None
            action.setChecked(label == chosen)
        menu.triggered.connect(lambda a: self._save_stage(a.data(), gen))
        menu.aboutToHide.connect(menu.deleteLater)
        button = self.stage_button
        menu.popup(button.mapToGlobal(QPoint(0, button.height() + 2)))

    def _show_uniques(self) -> None:
        popup = StageUniques(self.data.panel.uniques, self.uniques_button)
        popup.trade_requested.connect(self.trade_requested)
        x = self.foot.mapToGlobal(QPoint(0, 0)).x()
        place_under(popup, self.uniques_button, x, self.foot.width(), popup.area)
        popup.show()

    def _save_stage(self, label: str | None, gen: int | None) -> None:
        if self._save(lambda: self._services.set_stage_pin(label, pair_gen=gen)):
            self.stage_set.emit()

    def _write(self, key: str, value: str, gen: int | None) -> None:
        if self._save(lambda: self._services.set_quest(key, value, pair_gen=gen)):
            self.quest_set.emit()

    def _save(self, write: Any) -> bool:
        saved = False
        try:
            write()
        except ValueError as e:  # PairError and QuestError
            stale = isinstance(e, PairError) and e.code == "stale_card"
            self._message = STALE if stale else f"! {e}"
            self.refresh()
        except sqlite3.OperationalError:  # locked by another process: nothing was written
            log.warning("answer not saved", exc_info=True)
            self._message = NOT_SAVED
            self.message.setText(NOT_SAVED)
            return False
        else:
            saved = True
            self._written = time.monotonic()
            self._message = ""
            self.message.setText("")
        self.data_stale.emit()
        return saved

    # -- events ---------------------------------------------------------------------------------

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()  # the act, the stage and the pair can move without new page data

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._message = ""
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(PIT))
