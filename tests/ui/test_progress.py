from __future__ import annotations

import sqlite3
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FakeServices
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel, QToolTip, QWidget
from words import visible_words

from poecoach.core.guidepanel import GuidePanel, PanelStage, PanelUnique
from poecoach.core.models import LiveState, QuestRow, SlotView, StageView
from poecoach.core.next_steps import next_steps
from poecoach.core.pairs import PairError, PairSource, PairState
from poecoach.core.services import LevelHistory, LevelPoint, PageData
from poecoach.core.skillspage import SkillsPage
from poecoach.guide.quests import quests
from poecoach.ui.guidepicker import GuidePicker
from poecoach.ui.levelplot import LevelPlot
from poecoach.ui.main_window import MainWindow
from poecoach.ui.progress import (
    DASH,
    NO_ACT,
    NOT_SAVED,
    STALE,
    ProgressPage,
    short_reward,
)
from poecoach.ui.theme import IRON, WARN
from poecoach.ui.uniques import StageUniques


def rows(act: int | None = 3, taken: tuple[str, ...] = (), open_: int = 2) -> tuple[QuestRow, ...]:
    """All 29 quests in `act`: everything reached is taken except the first `open_` of them
    (and any quest named in `taken` stays taken)."""
    out, left = [], open_
    for q in quests():
        reached = act is not None and q.act <= act
        reward = q.stat or " or ".join(q.options)
        if q.kind == "points":
            value = "done" if act is not None and q.act < act else "not_done"
        elif reached and left and q.info not in taken:
            value, left = ("not_done" if q.kind == "stat" else "None"), left - 1
        elif reached:
            value = "done" if q.kind == "stat" else q.options[0]
            reward = q.stat or q.options[0]
        else:
            value = "not_done" if q.kind == "stat" else "None"
        out.append(
            QuestRow(
                key=q.key,
                act=q.act,
                area=q.area,
                label=q.label,
                kind=q.kind,
                value=value,
                options=q.options,
                source="auto",
                reached=reached,
                points=q.points,
                info=q.info,
                reward=reward,
            )
        )
    return tuple(out)


def history(n: int = 6, *, from_start: bool = True) -> LevelHistory:
    start = datetime(2026, 12, 3, 18, tzinfo=UTC)
    points = tuple(
        LevelPoint((start + timedelta(days=3 * i)).isoformat(), 2 + 11 * i) for i in range(n)
    )
    deaths = tuple((start + timedelta(days=d)).isoformat() for d in (4, 8, 11))
    return LevelHistory(points, deaths, from_start)


def slot(label: str, hit: int, missing: tuple[str, ...]) -> SlotView:
    return SlotView(
        slot=label,
        label=label,
        name=None,
        mods_hit=tuple(f"m{i}" for i in range(hit)),
        mods_missing=missing,
    )


SLOTS = [
    slot("Helmet", 3, ()),
    slot("Body Armour", 1, ("Spirit", "Life", "Fire Resistance")),
    slot("Gloves", 1, ("Attack Speed", "Accuracy Rating")),
    slot("Boots", 2, ("Movement Speed",)),
    slot("Belt", 0, ()),  # no guide list: not shown
    slot("Amulet", 4, ()),
]


class Fake(FakeServices):
    pair_gen = 5

    def __init__(self, **page) -> None:
        super().__init__()
        self.live = LiveState(act=3, stage_label="ACT 3")
        base = {
            "quests": rows(),
            "levels": history(),
            "guide_hit": 7,
            "guide_total": 13,
            "pair_gen": 5,
        }
        self.page = PageData(**(base | page))
        self.answers: list[tuple[str, str, int | None]] = []
        self.pins: list[tuple[str | None, int | None]] = []
        self.stale = False
        self.locked = False
        self.slots = SLOTS

    def character_slots(self):
        return list(self.slots)

    def set_stage_pin(self, label, *, pair_gen=None):
        if self.locked:
            raise sqlite3.OperationalError("database is locked")
        if self.stale:
            raise PairError("stale_card", "Stage was for another pair")
        self.pins.append((label, pair_gen))

    def set_quest(self, key, value, pair_gen=None):
        if self.locked:
            raise sqlite3.OperationalError("database is locked")
        if self.stale:
            raise PairError("stale_card", "Answer was for another pair")
        self.answers.append((key, value, pair_gen))
        self.page = PageData(
            **{
                **self.page.__dict__,
                "quests": tuple(
                    QuestRow(**{**q.__dict__, "value": value}) if q.key == key else q
                    for q in self.page.quests
                ),
            }
        )


def make(qtbot, services, size=(1180, 760)) -> ProgressPage:
    page = ProgressPage(services)
    qtbot.addWidget(page)
    page.set_compact(size[0] < 1100)
    page.show()
    qtbot.wait(10)  # the layout drops its full-size minimum before the page can shrink
    page.resize(size[0], size[1] - 44)
    if services.page.guide_total and services.state.status == "ok":
        qtbot.waitUntil(lambda: page.slot_rows[0].isVisible())
    return page


def shown(page):
    return [r for r in page.rows if r.isVisible()]


def box(page: QWidget, widget: QWidget) -> tuple[int, int, int, int]:
    """x, y, w, h in the spec's window coordinates (the strip is 44 high)."""
    at = widget.mapTo(page, QPoint(0, 0))
    return at.x(), at.y() + 44, widget.width(), widget.height()


def test_short_reward_every_quest_and_option():
    for q in quests():
        for text in (*q.options, *([q.stat] if q.stat else [])):
            short = short_reward(text)
            assert short and not short[0].isdigit(), text
            assert len([w for w in short.split() if not w[1:2].isdigit()]) <= 4, text
    assert short_reward("5% increased maximum Life") == "+5% max life"
    assert short_reward("+10% to Cold Resistance") == "+10% cold res"
    assert short_reward("+2 Weapon Set Passive Skill Points") == "+2 weapon points"
    assert short_reward("30% increased Elemental Ailment Threshold") == "+30% ailment threshold"


def test_count_matches_the_next_rail_and_only_three_rows(qtbot):
    services = Fake(quests=rows(open_=5))
    page = make(qtbot, services)
    step = next(s for s in next_steps(None, [], services.page.quests) if s.kind == "quests")
    assert page.left_count.text() == str(step.count) == "5"
    assert len(shown(page)) == 3 and page.more.text() == "+2 more"


def test_mark_taken_writes_with_the_pair_gen_and_the_count_drops(qtbot):
    services = Fake()
    page = make(qtbot, services)
    stale = []
    page.data_stale.connect(lambda: (stale.append(1), page.refresh()))
    first = page.rows[0]
    key = first.quest.key
    services.pair_gen = 9  # moved after the rows were shown: the old number goes back
    assert first.button.text() == "Mark taken"
    assert first.button.accessibleName().startswith("Mark taken: ")
    first.button.setFocus()
    qtbot.keyClick(first.button, Qt.Key.Key_Space)
    assert services.answers == [(key, "done", 5)] and stale == [1]
    assert page.left_count.text() == "1" and len(shown(page)) == 1


def test_choose_opens_the_options(qtbot):
    services = Fake(quests=rows(taken=("Beira", "King In The Mists", "Candlemass"), open_=2))
    page = make(qtbot, services)
    row = next(r for r in shown(page) if r.quest.kind == "choice")
    assert row.reward.text() == f"Pick 1 of {len(row.quest.options)}"
    row.button.click()
    actions = page.menu.actions()
    assert [a.data() for a in actions] == list(row.quest.options)
    assert not any("\n" in a.text() or "\t" in a.text() for a in actions)
    key, option = row.quest.key, row.quest.options[1]
    actions[1].trigger()
    page.menu.close()
    assert services.answers == [(key, option, 5)]


def test_a_stale_answer_writes_nothing_and_says_so(qtbot):
    services = Fake()
    page = make(qtbot, services)
    stale = []
    page.data_stale.connect(lambda: stale.append(1))
    services.stale = True
    page.rows[0].button.click()
    assert services.answers == [] and page.message.text() == STALE
    assert page.left_count.text() == "2" and stale == [1]


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
@pytest.mark.parametrize("band", [True, False])
def test_boxes_match_the_spec(qtbot, size, band):
    page = make(qtbot, Fake(levels=history(6 if band else 1)), size)
    compact = size[0] < 1100
    side, main = (356, 584) if compact else (372, 788)
    right = 8 + main + 4
    bottom = size[1] - 8
    rewards_h = 176 if compact else 203
    middle_end = 485 if compact else 535  # the level stone stays without a history
    foot_h = 43 if compact else 46
    near = lambda a, b: all(abs(x - y) <= 2 for x, y in zip(a, b, strict=True))  # noqa: E731
    tiles = [box(page, t) for t in page.tiles]
    assert len(tiles) == 6
    assert all(y == 52 and h == 84 for _, y, _, h in tiles)
    assert tiles[0][0] == 8 and abs(tiles[-1][0] + tiles[-1][2] - (size[0] - 8)) <= 1
    assert near(box(page, page.rewards), (8, 140, main, rewards_h))
    taken_y = 140 + rewards_h + 4
    assert near(box(page, page.taken), (8, taken_y, main, middle_end - taken_y))
    assert near(box(page, page.guide), (right, 140, side, middle_end - foot_h - 4 - 140))
    assert near(box(page, page.foot), (right, middle_end - foot_h, side, foot_h))
    level_h = 143 if compact else 213
    assert near(box(page, page.level), (8, bottom - level_h, size[0] - 16, level_h))
    assert page.level.plot.isVisible() == band
    assert page.level.empty.isVisible() != band
    for cell in page.cells:
        if cell.isVisible():
            assert cell.geometry().bottom() < page.taken.height()


def test_nothing_left_gives_taken_the_room(qtbot):
    page = make(qtbot, Fake(quests=rows(open_=0)))
    assert page.left_count.text() == "0" and not shown(page)
    assert page.rewards.height() < 120 and page.taken.height() > 188


def test_tiles_guide_and_taken(qtbot):
    page = make(qtbot, Fake())
    here = [t.act for t in page.tiles if t.here]
    assert here == [3]
    assert page.tiles[0].count.text() == "3/5"  # two of act 1 are still open
    assert page.tiles[5].count.text() == "0/1"
    assert page.tiles[0].accessibleName() == "Act 1: 3 of 5 rewards taken"
    rect, q = page.tiles[0].pips()[0]
    assert page.tiles[0].tip_at(rect.center()) == f"{short_reward(q.reward)} · {q.info}"
    assert page.guide_head.aside.text() == "Act 3"
    assert page.guide_total.text() == "7/13"
    listed = [r for r in page.slot_rows if r.isVisible()]
    assert [r.label.text() for r in listed] == ["Body Armour", "Gloves", "Boots", "Helmet"]
    assert listed[1].toolTip() == "Missing: Attack Speed, Accuracy Rating"
    labels = [c.label.text() for c in page.cells if c.isVisible()]
    assert len(labels) == len(set(labels)) and "weapon points" in labels


def test_no_guide(qtbot):
    services = Fake(guide_hit=0, guide_total=0, skills=SkillsPage(missing="no_guide"))
    page = make(qtbot, services)
    assert page.no_guide.isVisible() and not page.guide_total.isVisible()
    assert page.no_guide.text() == "No guide chosen"
    assert page.guide_button.text() == "Choose guide"
    targets = []
    page.choose_guide.connect(lambda: targets.append(1))
    page.guide_button.click()
    assert targets == [1]


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_a_chosen_guide_with_no_stage_says_so(qtbot, size):
    services = Fake(guide_hit=0, guide_total=0, no_stage=True)
    services.live = LiveState(act=3)
    page = make(qtbot, services, size)
    label = page.no_guide
    assert label.isVisible() and label.text() == "No stage for your level"
    assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    assert not page.guide_total.isVisible() and page.guide_button.text() == "Change guide"
    assert page.guide_head.aside.text() == ""
    assert len(visible_words(page)) <= 70


@pytest.mark.parametrize("missing", ["no_guide", None])  # no_guide: a stage without skills
def test_a_stage_with_nothing_to_count_is_a_dash(qtbot, missing):
    skills = SkillsPage(stage="ACT 3", missing=missing)
    page = make(qtbot, Fake(guide_hit=0, guide_total=0, skills=skills))
    assert page.guide_total.isVisible() and page.guide_total.text() == DASH
    assert page.guide_total.toolTip() == "Nothing to count"
    assert not page.no_guide.isVisible() and page.guide_button.text() == "Change guide"


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_a_missing_guide_file_says_so(qtbot, size):
    services = Fake(guide_hit=0, guide_total=0, skills=SkillsPage(missing="no_guide"))
    guide = PairSource("planner", "Gone", Path("Gone.build"), None, None, None, "missing")
    services.state = replace(services.state, pair=replace(services.state.pair, guide=guide))
    page = make(qtbot, services, size)
    label = page.no_guide
    assert label.isVisible() and label.text() == "Guide file is missing"
    assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    assert not page.guide_total.isVisible() and page.guide_button.text() == "Change guide"


STAGES = (
    StageView(0, "ACT 3", 33, 51),
    StageView(1, "ACT 3", 33, 51, variant="Boss"),  # stored by label: listed once
    StageView(2, "ACT 4", 52, 64),
)


def staged(by_hand: bool = False, auto: str | None = None) -> GuidePanel:
    stage = PanelStage(0, 1, 3, "ACT 3", 33, 51, by_hand, auto)
    return GuidePanel("ok", stage=stage, stages=STAGES)


def open_menu(page):
    page.stage_button.click()
    actions = page.menu.actions()
    page.menu.hide()
    return actions


@pytest.mark.parametrize("by_hand", [False, True])
def test_change_stage_lists_each_stage_once_and_ticks_the_present_one(qtbot, by_hand):
    page = make(qtbot, Fake(panel=staged(by_hand)))
    head, *rest = open_menu(page)
    assert head.text() == "Use this stage" and not head.isEnabled()
    assert [a.text() for a in rest] == ["Automatic", "Act 3 · Lv 33–51", "Act 4 · Lv 52–64"]
    assert [a.isChecked() for a in rest] == [not by_hand, by_hand, False]


def test_a_chosen_stage_is_saved_once_and_said(qtbot):
    services = Fake(panel=staged())
    page = make(qtbot, services)
    said = []
    page.stage_set.connect(lambda: said.append("stage"))
    page.data_stale.connect(lambda: said.append("data"))
    open_menu(page)[3].trigger()
    assert services.pins == [("ACT 4", 5)] and sorted(said) == ["data", "stage"]
    open_menu(page)[1].trigger()
    assert services.pins[-1] == (None, 5)


@pytest.mark.parametrize(("why", "words"), [("stale", STALE), ("locked", NOT_SAVED)])
def test_a_stage_that_was_not_saved_says_so(qtbot, why, words):
    services = Fake(panel=staged())
    page = make(qtbot, services)
    setattr(services, why, True)
    said = []
    page.stage_set.connect(lambda: said.append("stage"))
    open_menu(page)[3].trigger()
    assert services.pins == [] and said == [] and page.message.text() == words


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_a_stage_set_by_hand_is_signed_and_the_fitting_one_named(qtbot, size):
    page = make(qtbot, Fake(panel=staged(True, "ACT 4")), size)
    assert page.guide_head.aside.full_text() == "Set by you · Act 3"
    assert page.fits.isVisible() and page.fits.text() == "Your level fits Act 4"
    for label in (page.fits, page.guide_head.aside):
        assert label.width() >= label.fontMetrics().horizontalAdvance(label.text())
    for button in (page.guide_button, page.stage_button):
        assert button.width() >= button.sizeHint().width()
    assert len(visible_words(page)) <= 75


def test_no_guide_has_no_stage_to_change(qtbot):
    page = make(qtbot, Fake(panel=GuidePanel("no_guide")))
    assert not page.stage_button.isVisible() and not page.fits.isVisible()


def test_a_guide_still_read_is_not_called_missing(qtbot):
    services = Fake(skills=SkillsPage(stage="ACT 3"))
    guide = PairSource("planner", "Moved", Path("Moved.build"), None, None, None, "missing")
    services.state = replace(services.state, pair=replace(services.state.pair, guide=guide))
    page = make(qtbot, services)
    assert page.guide_total.text() == "7/13" and not page.no_guide.isVisible()


def test_unknown_is_a_dash_never_zero(qtbot):
    page = make(qtbot, Fake(quests=(), guide_hit=0, guide_total=0))
    assert page.left_count.text() == DASH and page.left_count.toolTip()
    assert {t.count.text() for t in page.tiles} == {DASH}
    assert page.taken_head.aside.text() == DASH
    assert page.guide_total.text() == DASH and not page.no_guide.isVisible()


def test_no_pair_shows_only_the_plate(qtbot):
    services = Fake()
    services.state = PairState("none_saved", None, None, ())
    page = make(qtbot, services)
    assert page.plate.isVisible() and not page.content.isVisible()


def test_the_here_tile_follows_the_act(qtbot):
    services = Fake()
    page = make(qtbot, services)
    services.live = LiveState(act=4)
    page.update_live(services.live)
    assert [t.act for t in page.tiles if t.here] == [4]


@pytest.mark.parametrize("band", [True, False])
def test_words_at_rest_and_deaths_only_in_the_level_band(qtbot, band):
    page = make(qtbot, Fake(levels=history(6 if band else 0)))
    assert len(visible_words(page)) <= 70
    outside = [w for w in visible_words(page) if "death" in w.lower()]
    inside = visible_words(page.level)
    assert len(outside) == len([w for w in inside if "death" in w.lower()])
    assert isinstance(page.level, LevelPlot)


def test_the_window_opens_the_picker_from_the_guide_button(qtbot):
    services = Fake()
    window = MainWindow(services)
    qtbot.addWidget(window)
    (page,) = window.findChildren(ProgressPage)
    page.guide_button.click()
    (picker,) = window.findChildren(GuidePicker)
    assert picker.isVisible() and picker.pair_id == services.state.pair.id
    picker.close_button.click()


def test_the_rows_answer_for_the_pair_they_were_made_for_after_a_resize(qtbot):
    services = Fake()
    page = make(qtbot, services)
    services.pair_gen = 9  # a switch landed, the page has not been refreshed
    page.set_compact(True)
    page.set_compact(False)
    page.rows[0].button.click()
    assert [a[2] for a in services.answers] == [5]


@pytest.mark.parametrize("act", [None, 1])
def test_rewards_not_reached_are_not_taken(qtbot, act):
    # core's rows for a quest not reached: PoB's "done" default, source auto
    quests_ = tuple(
        QuestRow(**{**q.__dict__, "value": "done"}) if q.kind == "stat" and not q.reached else q
        for q in rows(act=act, open_=2)
    )
    page = make(qtbot, Fake(quests=quests_))
    assert page.tiles[2].count.text() == ("0/5" if act else DASH)
    aside = page.taken_head.aside.full_text()
    taken = 0 if aside == DASH else int(aside.split("/")[0])
    assert taken == sum(q.reached and q.value not in ("not_done", "None") for q in quests_)
    rail = next((s.count for s in next_steps(None, [], quests_) if s.kind == "quests"), 0)
    if act is None:
        assert taken == 0 and rail == 0
        assert page.left_count.text() == DASH and page.left_count.toolTip() == NO_ACT
        assert page.rewards.accessibleName() == NO_ACT and not shown(page)
    else:
        assert page.left_count.text() == str(rail) == "2"


def test_a_double_click_answers_one_quest(qtbot):
    services = Fake(quests=rows(open_=4))
    page = make(qtbot, services)
    page.data_stale.connect(page.refresh)
    button = page.rows[0].button
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    qtbot.wait(60)
    qtbot.mouseDClick(button, Qt.MouseButton.LeftButton)
    qtbot.mouseRelease(button, Qt.MouseButton.LeftButton)
    assert len(services.answers) == 1
    page._written = time.monotonic() - QApplication.doubleClickInterval() / 1000 - 0.01
    button.click()
    assert len(services.answers) == 2


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Return])
def test_a_held_key_answers_at_most_one_quest(qtbot, key):
    services = Fake(quests=rows(open_=4))
    page = make(qtbot, services)
    page.data_stale.connect(page.refresh)
    button = page.rows[0].button
    button.setFocus()
    qtbot.keyPress(button, key)
    for _ in range(4):
        for kind in (QEvent.Type.KeyRelease, QEvent.Type.KeyPress):
            event = QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier, "", True)
            QApplication.sendEvent(button, event)
    qtbot.keyRelease(button, key)
    assert len(services.answers) <= 1


def test_a_locked_database_is_said_and_nothing_looks_saved(qtbot):
    services = Fake()
    page = make(qtbot, services)
    stale = []
    page.data_stale.connect(lambda: stale.append(1))
    services.locked = True
    page.rows[0].button.click()
    assert page.message.text() == NOT_SAVED and stale == []
    assert page.left_count.text() == "2" and len(shown(page)) == 2
    services.locked = False
    page.rows[0].button.click()  # a failed write does not start the double-click pause
    assert len(services.answers) == 1 and page.message.text() == ""


def test_act_tiles_take_keyboard_focus_and_say_their_rewards(qtbot):
    page = make(qtbot, Fake())
    page.activateWindow()
    first, second = page.tiles[0], page.tiles[1]
    assert first.focusPolicy() == Qt.FocusPolicy.StrongFocus
    first.clearFocus()  # showing the page may have focused it already
    first.setFocus(Qt.FocusReason.TabFocusReason)
    assert first.hasFocus() and first.focus_visible
    assert QToolTip.text() == first.accessibleDescription().replace(". ", "\n")
    ringed = first.grab().toImage().pixelColor(2, 40)
    qtbot.keyClick(first, Qt.Key.Key_Tab)
    assert second.hasFocus() and first.grab().toImage().pixelColor(2, 40) != ringed
    QToolTip.hideText()


def test_only_the_rewards_open_now_are_amber(qtbot):
    page = make(qtbot, Fake())
    amber = iron = 0
    for tile in page.tiles:
        image = tile.grab().toImage()
        for rect, _ in tile.pips():
            edge = image.pixelColor(rect.left() + 1, rect.center().y())
            amber += edge == QColor(WARN)
            iron += edge == QColor(IRON)
    assert amber == int(page.left_count.text()) == 2 and iron > 0


def baseline(page: QWidget, label: QLabel) -> int:
    """The row most of the label's glyph columns end on, in page coordinates."""
    image = page.grab().toImage()
    at = label.mapTo(page, QPoint(0, 0))
    ground = image.pixelColor(at.x() + label.width() - 1, at.y())
    ends: Counter[int] = Counter()
    for x in range(at.x(), at.x() + label.sizeHint().width()):
        ink = [
            y
            for y in range(at.y(), at.y() + label.height())
            if abs(image.pixelColor(x, y).lightness() - ground.lightness()) > 15
        ]
        if ink:
            ends[ink[-1]] += 1
    return ends.most_common(1)[0][0]


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_words_sit_on_their_numbers_baseline(qtbot, size):
    page = make(qtbot, Fake(), size)
    assert abs(baseline(page, page.left_count) - baseline(page, page.left_word)) <= 1
    assert abs(baseline(page, page.guide_total) - baseline(page, page.guide_word)) <= 1


def test_an_unknown_act_shows_dashes_with_the_rewards_left_reason(qtbot):
    page = make(qtbot, Fake(quests=rows(act=None)))
    assert {t.count.text() for t in page.tiles} == {DASH}
    assert {t.count.toolTip() for t in page.tiles} == {NO_ACT}
    assert page.taken_head.aside.full_text() == DASH
    assert page.taken_head.aside.toolTip() == NO_ACT == page.left_count.toolTip()
    assert page.tiles[0].accessibleName() == f"Act 1: {NO_ACT.lower()}"
    assert "not taken" not in page.tiles[0].accessibleDescription()


@pytest.mark.parametrize("value", ["done", "not_done"])
def test_an_unknown_act_counts_nothing_from_one_answer(qtbot, value):
    quests_ = list(rows(act=None))
    first = next(i for i, q in enumerate(quests_) if q.act == 1 and q.kind == "stat")
    quests_[first] = QuestRow(**{**quests_[first].__dict__, "value": value, "source": "user"})
    page = make(qtbot, Fake(quests=tuple(quests_)))
    assert {t.count.text() for t in page.tiles} == {DASH}
    assert page.taken_head.aside.full_text() == DASH
    assert page.left_count.text() == DASH
    # the answer itself stays: in the Taken list, or as "not taken" on its tile
    assert any(c.isVisible() for c in page.cells) == (value == "done")
    said = page.tiles[0].accessibleDescription()
    assert said.count("not taken") == (value == "not_done")


def test_an_unknown_act_counts_an_act_once_all_its_rewards_are_answered(qtbot):
    def answered(q: QuestRow) -> QuestRow:
        return QuestRow(**{**q.__dict__, "value": "not_done", "source": "user"})

    act_one = tuple(answered(q) if q.act == 1 else q for q in rows(act=None))
    page = make(qtbot, Fake(quests=act_one))
    assert page.tiles[0].count.text() == "0/5" and page.tiles[1].count.text() == DASH
    assert page.taken_head.aside.full_text() == DASH
    every = tuple(answered(q) for q in act_one)
    page = make(qtbot, Fake(quests=every))
    assert page.taken_head.aside.full_text() == f"0/{len(every)}"


def uniques() -> tuple[PanelUnique, ...]:
    return (
        PanelUnique("Fake Charm", "Charm 1", "Lvl 23-46", 23, True),
        PanelUnique("Fake Boots", "Boots", "Lvl 46-65", 46, False),
        PanelUnique("Fake Chalice", "Flask 2", "ENDGAME", 58, False),
        PanelUnique("Fake Belt", "Belt", "ENDGAME", 58, False),
    )


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_a_stage_only_the_player_can_leave_is_said(qtbot, size):
    stage = replace(staged().stage, next_by_hand="Late Endgame (Full screen)")
    page = make(qtbot, Fake(panel=GuidePanel("ok", stage=stage, stages=STAGES)), size)
    said = "Ready for Late Endgame (Full screen)? Change stage."
    assert page.fits.isVisible() and page.fits.full_text() == said
    assert page.fits.property("tone") == "text2"  # a tip, not a warning


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_uniques_open_by_stage_inside_the_window(qtbot, size):
    panel = replace(staged(), uniques=uniques())
    page = make(qtbot, Fake(panel=panel), size)
    buttons = (page.guide_button, page.stage_button, page.uniques_button)
    for button in buttons:
        assert button.isVisible() and button.width() >= button.sizeHint().width()
    page.uniques_button.click()
    popup = page.uniques_button.findChild(StageUniques)
    words = [w.text() for w in popup.area.widget().findChildren(QLabel)]
    assert words == [
        *("Lvl 23-46", "Lv 23+", "Fake Charm", "\u2713 Worn"),
        *("Lvl 46-65", "Lv 46+", "Fake Boots", "Boots"),
        *("Endgame", "Lv 58+", "Fake Chalice", "Flask 2", "Fake Belt", "Belt"),
    ]
    window = page.window()
    top, bottom = popup.y(), popup.y() + popup.height()
    assert window.mapToGlobal(QPoint(0, 0)).y() <= top
    assert popup.height() > popup.area.height() == popup.area.widget().sizeHint().height()
    assert bottom <= window.mapToGlobal(window.rect().bottomLeft()).y() + 1
    popup.close()


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_a_long_list_of_uniques_scrolls_inside_the_window(qtbot, size):
    many = tuple(
        PanelUnique(f"Fake {n}", "Belt", f"ACT {n // 4 + 1}", n // 4 * 10 + 1, False)
        for n in range(40)
    )
    page = make(qtbot, Fake(panel=replace(staged(), uniques=many)), size)
    page.uniques_button.click()
    popup, window = page.uniques_button.findChild(StageUniques), page.window()
    assert window.mapToGlobal(QPoint(0, 0)).y() <= popup.y()
    bottom = window.mapToGlobal(window.rect().bottomLeft()).y()
    assert popup.y() + popup.height() <= bottom + 1
    assert 120 < popup.area.height() < popup.area.widget().sizeHint().height()
    area = popup.area
    assert area.mapTo(popup, area.rect().bottomLeft()).y() < popup.height()  # not cut either
    popup.close()


def test_no_uniques_no_button(qtbot):
    assert not make(qtbot, Fake(panel=staged())).uniques_button.isVisible()
