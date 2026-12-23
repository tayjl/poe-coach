"""The guide panel's frame, Next, states, arrows and repainting. All data is made up."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import verdict
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QWidget

from poecoach.core.guidepanel import (
    GearRow,
    GuidePanel,
    LastItem,
    ModMark,
    OpenSlot,
    PanelAdvice,
    PanelCounts,
    PanelStage,
    PanelStep,
)
from poecoach.core.models import GuideSkill, GuideTarget, StageView
from poecoach.core.skillspage import GemRow, SkillChange, SkillRow, SkillsPage
from poecoach.core.treepage import TreePage, TreeRun
from poecoach.ui.overlay import AWAY_MS, VIEWS, OverlayPanel
from poecoach.ui.overlay_views import HeadItem, RowItem
from poecoach.ui.theme import BONE, BONE_2, GOOD, IRON, IRON_DIM, WARN

SCREENS = {"compact": (1280, 720), "normal": (1920, 1080), "large": (2560, 1440)}


def _gear(slot, state, unique=None, **kw) -> GearRow:
    mods = kw.pop(
        "mods",
        (ModMark("+# to maximum Life", "hit"), ModMark("#% to Fire Resistance", "missing")),
    )
    values = dict(
        base=None if unique else "Sample Base",
        from_level=None,
        mods=() if unique else mods,
        hit=0 if unique else 1,
        total=0 if unique else 2,
        worn_name="Sample Worn Item",
        worn_source="captured",
        worn_at="2020-01-01T00:00:00+00:00",
    )
    values.update(kw)
    return GearRow(slot, slot, state, unique, **values)


GEAR = (
    _gear("Weapon 1", "get", "Widowhail", base="Crude Bow"),
    _gear("Weapon 2", "partial"),
    _gear("Helmet", "worn", hit=3, total=3),
    _gear("Body Armour", "worn", hit=2, total=2),
    _gear("Gloves", "partial", hit=1, total=3),
    _gear("Boots", "unknown", hit=0, total=0, worn_name=None, mods=(ModMark("Speed", "unknown"),)),
    _gear("Belt", "later", from_level=52, hit=0, total=0, mods=()),
    _gear("Amulet", "get", worn_name=None),
    _gear("Ring 1", "worn", "Sample Loop With A Very Long Unique Name Indeed"),
    _gear("Ring 2", "get"),
)
SKILLS = SkillsPage(
    rows=(
        SkillRow(
            "Lightning Arrow",
            "partial",
            (GemRow("Martial Tempo", "missing"), GemRow("Sample Support", "match")),
        ),
        SkillRow(
            "Lightning Rod",
            "partial",
            (GemRow("Scattershot II", "upgrade", replaces="Scattershot I"),),
        ),
        SkillRow("Sniper's Mark", "later", (GemRow("Sample Gem", None),), from_level=52),
        SkillRow("Herald of Thunder", "match", (GemRow("Extra Gem", "extra"),)),
    ),
    changes=(
        SkillChange("add_support", "Lightning Arrow", "Martial Tempo"),
        SkillChange("upgrade_support", "Lightning Rod", "Scattershot II", "Scattershot I"),
    ),
    build_at="2020-01-01T00:00:00+00:00",
)
TREE = TreePage(
    nodes=frozenset({1}),
    guide_nodes=frozenset({1, 2, 3, 4}),
    used=46,
    left=2,
    next=(
        TreeRun((2,), "Heavy Ammunition", points=2, now=True, ref="Deadly Draw", direction="ne"),
        TreeRun((3,), "Feathered Fletching", 40, points=1, ref="Heavy Ammunition", direction="e"),
        TreeRun((4,), "Sample Notable", 44, points=3, ref="Feathered Fletching", direction="s"),
    ),
)
STAGES = tuple(
    StageView(
        i,
        label,
        lo,
        hi,
        targets=(
            GuideTarget("Weapon 1", "Bow", unique_name="Widowhail", from_level=None),
            GuideTarget("Gloves", "Gloves", priorities=("Life", "Attack speed", "Fire res")),
            GuideTarget("Belt", "Belt", priorities=("Life",), from_level=52),
        ),
        skills=(GuideSkill("Lightning Arrow", ("A", "B", "C")), GuideSkill("Rod", (), 52)),
        passives=58,
    )
    for i, (label, lo, hi) in enumerate(
        (("Act 1", 1, 15), ("Act 2", 16, 32), ("Act 3", 33, 51), ("Act 4", 52, 64))
    )
)


def sample(**over) -> GuidePanel:
    values = dict(
        status="ok",
        title="Deadeye guide",
        author="Sample Author",
        stage=PanelStage(2, 3, 4, "Act 3", 33, 51, False, None),
        stages=STAGES,
        level=38,
        numbers="ready",
        gear=GEAR,
        skills=SKILLS,
        tree=TREE,
        counts=PanelCounts(5, 2, 2),
        steps=(
            PanelStep("gear", "get_unique", "Widowhail", "Bow", None, "Weapon 1"),
            PanelStep(
                "skills", "add_support", "Martial Tempo", "Lightning Arrow", None, "Lightning Arrow"
            ),
            PanelStep("tree", "spend", "Heavy Ammunition", None, 2, "2"),
        ),
        advice=(PanelAdvice("resist", "Ring 2", "Ring 2", "fire", 63, 75),),
        open_slots=(OpenSlot("Ring 2", "Ring 2", "fire", 63, 75),),
        last=LastItem("Sample Grip", True),
    )
    values.update(over)
    return GuidePanel(**values)


def show(qtbot, panel: GuidePanel | None = None, screen=(1920, 1080)) -> OverlayPanel:
    widget = OverlayPanel()
    qtbot.addWidget(widget)
    widget.set_screen(*screen)
    widget.set_panel(panel or sample())
    widget.show()
    return widget


def texts(widget: OverlayPanel) -> str:
    return " | ".join(i.text() for i in widget.body.items())


def rows(widget: OverlayPanel) -> list[RowItem]:
    return [i for i in widget.body.items() if isinstance(i, RowItem)]


def heads(widget: OverlayPanel) -> list[str]:
    return [i.text() for i in widget.body.items() if isinstance(i, HeadItem)]


def click(widget) -> None:
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def tabs(widget: OverlayPanel) -> list[str]:
    return [t.text() for t in widget.tab_bar.tabs.values()]


@pytest.mark.parametrize(
    ("screen", "size"),
    [
        ((1280, 720), (300, 446)),  # 1080p at 150%
        ((1536, 864), (300, 536)),  # 1080p at 125%
        ((1920, 1080), (360, 640)),
        ((2560, 1440), (420, 740)),
        ((2048, 1152), (360, 640)),  # 1440p at 125%
        ((1707, 960), (360, 595)),  # 1440p at 150%
    ],
)
def test_sizes(qtbot, screen, size):
    w = show(qtbot, screen=screen)
    assert (w.width(), w.height()) == size
    for view in VIEWS:
        w.show_view(view)
        assert (w.width(), w.height()) == size


def test_next_rows_tabs_and_foot(qtbot):
    w = show(qtbot)
    assert heads(w) == ["Guide do now", "Advice from your numbers, not the guide"]
    assert [r.spec.title for r in rows(w)] == [
        "Get Widowhail",
        "Add Martial Tempo",
        "2 points to spend",
        "Ring 2: add fire resistance",
    ]
    assert [r.height() for r in rows(w)] == [64, 44, 44, 44]
    assert rows(w)[3].spec.figure == "63 / 75%"
    assert "5 more: Gear 4 Skills 1" in texts(w)
    assert tabs(w) == ["Next", "Gear 5", "Skills 2", "Tree 2"]
    assert w.foot.last.text() == "Last item Sample Grip"


def test_unknown_counts_hide_the_number(qtbot):
    w = show(qtbot, sample(counts=PanelCounts(None, 0, None), steps=()))
    assert tabs(w) == ["Next", "Gear", "Skills 0", "Tree"]
    assert "Tree not checked" in texts(w) and "more:" not in texts(w)


def test_rows_open_their_view_and_advice_opens_the_slot(qtbot):
    w = show(qtbot)
    click(rows(w)[1])
    assert w.view == "skills"
    w.show_view("next")
    click(rows(w)[3])
    assert w.view == "gear" and w.body.pop_key == ("open", "Ring 2")


def test_nothing_left(qtbot):
    w = show(qtbot, sample(steps=(), counts=PanelCounts(0, 0, 0), finished=True))
    assert heads(w)[0] == "Guide finished" and "Guide complete" in texts(w)
    w.set_panel(sample(steps=(), counts=PanelCounts(0, 0, 0)))
    assert "Done for Lv 33–51" in texts(w) and "Next stage at Lv 52" in texts(w)


@pytest.mark.parametrize(
    ("numbers", "headline", "button", "signal", "lead"),
    [
        ("loading", "Checking your numbers", None, None, "Earlier:"),
        ("failed", "Can't tell", "Try again", "retry_requested", "Earlier:"),
        ("no_build", "Can't tell", "Add my build", "add_build_requested", "Last item"),
    ],
)
def test_numbers_states(qtbot, numbers, headline, button, signal, lead):
    steps = (PanelStep("gear", "get_unique", "Widowhail", "Bow", None, "Weapon 1"),)
    over = {"numbers": numbers, "advice": ()}
    if numbers == "no_build":
        over.update(steps=steps, counts=PanelCounts())
    w = show(qtbot, sample(**over))
    assert headline in texts(w)
    assert w.foot.last.text() == f"{lead} Sample Grip"
    buttons = {b.text(): b for b in w.body.findChildren(QAbstractButton) if b.text()}
    if button:
        with qtbot.waitSignal(getattr(w, signal), timeout=100):
            click(buttons[button])
    if numbers == "no_build":
        assert rows(w)[0].spec.title == "Widowhail"
        assert "Get " not in texts(w) and "more:" not in texts(w)
        assert heads(w)[0] == "Guide for this stage"
        assert tabs(w) == ["Next", "Gear", "Skills", "Tree"]
    else:
        assert rows(w)[0].spec.title == "Get Widowhail"


@pytest.mark.parametrize(
    ("over", "headline", "stage_label", "button", "signal"),
    [
        (
            dict(status="no_guide", stages=()),
            "No guide yet",
            "No guide",
            "Add a guide",
            "add_guide",
        ),
        (
            dict(status="guide_missing", stages=(), guide_file="sample.build"),
            "sample.build is no longer",
            "No stage",
            "Choose again",
            "choose_guide",
        ),
        (dict(status="no_log", level=None), "Game log not found", "Level unknown", "Find it",
         "find_log"),
        (dict(status="level_unknown", level=None), "Level unknown", "Level unknown", None, None),
        (dict(status="no_stage", level=4, first_level=12), "This guide starts at Lv 12. You are",
         "No stage", "Show the first stage", None),
    ],
)  # fmt: skip
def test_blocked_states(qtbot, over, headline, stage_label, button, signal):
    values = dict(status="ok", stages=STAGES, stage=None, gear=(), steps=(), advice=(), level=38)
    w = show(qtbot, sample(**{**values, **over}))
    assert headline in texts(w)
    assert w.stage_bar.state[0] == stage_label
    assert not any(t.isEnabled() for t in w.tab_bar.tabs.values())
    assert w.stage_bar.next.isEnabled() == bool(over.get("stages", STAGES))
    buttons = {b.text(): b for b in w.body.findChildren(QAbstractButton) if b.text()}
    if signal:
        with qtbot.waitSignal(getattr(w, f"{signal}_requested"), timeout=100):
            click(buttons[button])
    elif button:  # "Show the first stage" only looks
        click(buttons[button])
        assert w.looking and w.stage_bar.state == ("Act 1", "Just looking · Stage 1 of 4")
        click(w.stage_bar.level)
        assert not w.looking and headline in texts(w)


def test_nothing_checked_yet(qtbot):
    w = show(qtbot, sample(last=None))
    assert w.foot.last.text() == "No item checked yet" and not w.foot.last.isEnabled()
    w.set_panel(sample(last=LastItem("Old Thing", False)))
    with qtbot.waitSignal(w.show_last_requested, timeout=100):
        click(w.foot.last)
    assert w.foot.last.text() == "Earlier: Old Thing"


def test_not_running(qtbot):
    w = show(qtbot)
    assert w.stage_bar.level.note == "your level"
    w.set_running(False)
    assert (w.stage_bar.level.level, w.stage_bar.level.note) == ("38", "last known")


def test_looking_only_looks(qtbot):
    w = show(qtbot)
    box = w.stage_bar.level.geometry()
    click(w.stage_bar.next)
    assert w.stage_bar.state == ("Act 4", "Just looking · Stage 4 of 4")
    assert not w.stage_bar.next.isEnabled()
    assert w.stage_bar.level.geometry() == box and w.stage_bar.level.note == "go back"
    assert tabs(w) == ["Next", "Gear", "Skills", "Tree"]
    for view in VIEWS:
        w.show_view(view)
        assert w.looking and heads(w) == ["Guide not for now"]
        said = texts(w)
        for word in ("Get ", "Add ", "Advice", "do now", "to add", "Worn", " of "):
            assert word not in said
        assert all(not r.spec.mark and r.spec.pips is None and not r.spec.step for r in rows(w))
    assert w.foot.last.text() == "Last item Sample Grip"
    click(w.stage_bar.level)
    assert not w.looking and w.stage_bar.state == ("Act 3", "Stage 3 of 4 · Lv 33–51")


def test_the_look_ends(qtbot):
    w = show(qtbot)
    click(w.stage_bar.prev)
    w.set_panel(sample(level=39))  # levelling does not move the view
    assert w.looking
    click(w.stage_bar.next)  # an arrow back to the current stage
    assert not w.looking
    click(w.stage_bar.prev)
    w.hide()
    w.show()
    assert w.looking  # an automatic hide keeps it
    with qtbot.waitSignal(w.close_requested, timeout=100):
        click(w.head.close_)
    assert not w.looking
    click(w.stage_bar.prev)
    w.set_panel(sample(stages=STAGES[1:]))  # another guide
    assert not w.looking


def test_close_names_the_hotkey_only_when_there_is_one(qtbot):
    w = show(qtbot)
    w.set_hotkey("F6")
    assert w.head.close_.toolTip() == w.head.close_.accessibleName() == "Close (F6)"
    w.set_hotkey("")
    assert w.head.close_.toolTip() == w.head.close_.accessibleName() == "Close"


def test_compact_drops_words(qtbot):
    w = show(qtbot, screen=SCREENS["compact"])
    assert w.stage_bar.state[1] == "3 of 4 · Lv 33–51"


class _Paints(QObject):
    def __init__(self, root):
        super().__init__()
        self.seen: list = []
        for widget in (root, *root.findChildren(QWidget)):
            widget.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.Paint:
            self.seen.append(obj)
        return False


def test_equal_data_paints_nothing(qtbot, qapp):
    w = show(qtbot)
    qapp.processEvents()
    paints = _Paints(w)
    for _ in range(5):
        w.set_panel(sample())
        w.set_running(True)
        qapp.processEvents()
    assert paints.seen == []
    w.set_panel(sample(level=39))
    qapp.processEvents()
    assert w.stage_bar.level in paints.seen
    assert not {i for i in w.body.items() if i in paints.seen}
    assert w.head not in paints.seen and w.foot not in paints.seen


def test_nothing_is_done_while_hidden(qtbot, qapp):
    w = OverlayPanel()
    qtbot.addWidget(w)
    paints = _Paints(w)
    w.set_panel(sample())
    qapp.processEvents()
    assert w.body.items() == [] and paints.seen == []
    w.show()
    assert rows(w)
    assert not w.pointer_timer.isActive()


def test_pointer_timer_only_with_a_pop_up(qtbot, monkeypatch):
    w = show(qtbot)
    assert not w.pointer_timer.isActive()
    click(w.head.help)
    assert w.body.pop_key == "key" and w.pointer_timer.isActive()
    monkeypatch.setattr(w, "_pointer_inside", lambda: False)
    for _ in range(AWAY_MS // w.pointer_timer.interval() - 1):
        w._check_pointer()
    assert w.body.box is not None
    w._check_pointer()
    assert w.body.box is None and not w.pointer_timer.isActive()
    click(w.head.help)
    w.hide()
    assert not w.pointer_timer.isActive() and w.body.box is None


def test_replace_keeps_the_panel_equal(qtbot):
    w = show(qtbot)
    w.set_panel(replace(sample(), counts=PanelCounts(4, 2, 2)))
    assert tabs(w)[1] == "Gear 4"


def test_just_looking_ends_when_the_character_changes(qtbot):
    w = show(qtbot, sample(character="One"))
    w.step_stage(1)
    assert w.looking
    w.set_panel(sample(character="Two"))
    assert not w.looking


def test_another_character_is_said_plainly_with_a_way_to_switch(qtbot):
    w = show(qtbot, GuidePanel("other_character", character="One", playing="Two", switch_to=7))
    said = texts(w)
    assert "Playing another character" in said and "Two" in said and "One" in said
    assert not any(t.isEnabled() for t in w.tab_bar.tabs.values())
    assert not w.stage_bar.prev.isEnabled() and not w.stage_bar.next.isEnabled()
    (button,) = [b for i in w.body.items() if (b := getattr(i, "button", None))]
    with qtbot.waitSignal(w.switch_requested) as got:
        button.click()
    assert got.args == [7]
    w.set_panel(GuidePanel("other_character", character="One", playing="Two"))
    (button,) = [b for i in w.body.items() if (b := getattr(i, "button", None))]
    with qtbot.waitSignal(w.choose_character_requested):
        button.click()


def test_step_words(qtbot):
    steps = (PanelStep("gear", "improve", "Sample Base", "Gloves", None, "Gloves"),)
    said = texts(show(qtbot, sample(steps=steps)))
    assert "Improve Gloves 1 of 3 guide mods" in said
    said = texts(show(qtbot, sample(steps=steps, numbers="no_build")))
    assert "Gloves 1 of 3 guide mods" in said and "Improve" not in said


@pytest.mark.parametrize(
    ("counts", "said"),
    [
        ((None, 0, 0), ["Some gear not checked: hover it in game, Ctrl+C"]),
        ((0, None, 0), ["Skills not checked"]),
        ((0, 0, None), ["Tree not checked"]),
        ((0, None, None), ["Skills not checked", "Tree not checked"]),
    ],
)
def test_what_is_not_checked_is_named(qtbot, counts, said):
    w = show(qtbot, sample(steps=(), counts=PanelCounts(*counts), advice=()))
    assert [i.text() for i in w.body.items()][1:] == said


@pytest.mark.parametrize(
    ("position", "hi", "sub"),
    [(3, 51, "Next stage at Lv 52"), (4, 51, "Last stage of this guide"), (3, 100, "")],
)
def test_done_names_the_last_stage_only_when_it_is(qtbot, position, hi, sub):
    stage = PanelStage(2, position, 4, "Act 3", 33, hi, False, None)
    w = show(qtbot, sample(stage=stage, steps=(), counts=PanelCounts(0, 0, 0), advice=()))
    done = w.body.items()[1].spec
    assert (done.title, done.sub) == (f"Done for Lv 33–{hi}", sub)


@pytest.mark.parametrize(("size", "of"), [("normal", "Stage 3 of 4"), ("compact", "3 of 4")])
def test_a_stage_set_by_hand_says_so(qtbot, size, of):
    stage = PanelStage(2, 3, 4, "Act 3", 33, 51, True, "Act 4")
    w = show(qtbot, sample(stage=stage), screen=SCREENS[size])
    assert w.stage_bar.state == ("Act 3", f"Set by you · {of}")
    click(w.stage_bar.prev)  # only looking: the sign is about the character's own stage
    assert w.stage_bar.state[1].startswith("Just looking")


def test_disabled_arrows_can_be_seen(qtbot):
    w = show(qtbot, GuidePanel("no_guide"))
    image = w.stage_bar.prev.grab().toImage()
    seen = {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }
    assert IRON.lower() in seen and IRON_DIM.lower() not in seen


# -- the last checked item's answer --------------------------------------------------------------


def last(outcome="better", *findings, current=True, name="Dire Grip", **kw) -> LastItem:
    values = {"slot": "Gloves", "dps_pct": 6.2, "ehp_pct": 1.8, **kw}
    return LastItem(name, current, verdict(outcome, *findings, **values))


ITEM = PanelAdvice("item", "Gloves", "Gloves", None, None, None)


@pytest.mark.parametrize(
    ("item", "said", "colour"),
    [
        (last(), "Last item Dire Grip Better · Likely", GOOD),
        (last("not_yet"), "Last item Dire Grip Not yet · Likely", WARN),
        (last("cant_tell"), "Last item Dire Grip Can't tell", BONE_2),
        (last("worse", lead="guide_pick"), "Last item Dire Grip Guide pick", BONE),
        (last("same", lead="guide_keep"), "Last item Dire Grip Keep your guide pick", BONE),
        (last(None), "Last item Dire Grip", BONE_2),  # PoB is still checking
        (last(current=False), "Earlier: Dire Grip Better · Likely", BONE_2),
    ],
)
def test_the_foot_says_the_cards_answer(qtbot, item, said, colour):
    foot = show(qtbot, sample(last=item)).foot.last
    assert foot.text() == said and foot.answer[2] == colour
    assert bool(foot.answer[0]) == bool(foot.answer[1])  # a shape beside every word
    assert foot.answer[1] in foot.toolTip()


@pytest.mark.parametrize("numbers", ["loading", "failed", "no_build"])
def test_without_numbers_no_answer_is_current(qtbot, numbers):
    w = show(qtbot, sample(last=last(), numbers=numbers, advice=(ITEM,)))
    assert w.foot.last.text() == "Earlier: Dire Grip Better · Likely"
    assert w.foot.last.answer[2] == BONE_2
    assert "Dire Grip" not in texts(w)
    w.show_view("gear")
    assert w.body.view.pops[("gear", "Gloves")].title == "Gloves · the guide wants"


def test_no_build_says_cant_tell(qtbot):
    w = show(qtbot, sample(last=last("cant_tell"), numbers="no_build"))
    assert w.foot.last.text() == "Last item Dire Grip Can't tell"


def test_an_answer_without_a_pob_build_is_shown(qtbot):
    w = show(qtbot, sample(last=last(), numbers="no_build", own_numbers=True))
    assert w.foot.last.text() == "Last item Dire Grip Better · Likely"
    assert "Add your build to compare your gear." not in texts(w)
    w = show(qtbot, sample(last=last(), numbers="no_build"))
    assert w.foot.last.text().startswith("Earlier:")
    assert "Add your build" in texts(w)
    w = show(qtbot, sample(last=last(), numbers="no_build", own_numbers=False))
    assert "did not start" in texts(w) and "Add your build" not in texts(w)


def test_item_advice_row_opens_the_comparison(qtbot):
    w = show(qtbot, sample(last=last(), advice=(ITEM, *sample().advice)))
    row = rows(w)[3]
    assert (row.spec.figure, row.spec.title, row.spec.sub) == (
        "+6% DPS",
        "Wear Dire Grip",
        "Gloves · Better · Likely",
    )
    assert rows(w)[4].spec.title == "Ring 2: add fire resistance"
    click(row)
    assert w.view == "gear" and w.body.pop_key == ("gear", "Gloves")
    w.set_panel(sample(last=last(dps_pct=-4, ehp_pct=12), advice=(ITEM,)))
    w.show_view("next")
    assert rows(w)[3].spec.figure == "+12% EHP"
    w.set_panel(sample(last=last(dps_pct=0, ehp_pct=None), advice=(ITEM,)))
    assert (rows(w)[3].spec.figure, rows(w)[3].spec.mark) == ("", "▲")


def test_advice_for_a_slot_without_a_row_opens_at_the_top(qtbot):
    advice = (replace(ITEM, slot="Charm 1", label="Charm 1"),)
    w = show(qtbot, sample(last=last(slot="Charm 1"), advice=advice))
    click(rows(w)[3])
    assert w.body.pop_key == ("last", "Charm 1") and w.body.box is not None


def test_no_answer_outside_the_foot_while_looking(qtbot):
    w = show(qtbot, sample(last=last(), advice=(ITEM,)))
    w.step_stage(1)
    for view in VIEWS:
        w.show_view(view)
        pops = [p.title + str(p.lines) for p in w.body.view.pops.values()]
        assert not any("Better" in t or "Dire Grip" in t for t in (texts(w), *pops))
    assert w.foot.last.text() == "Last item Dire Grip Better · Likely"


@pytest.mark.parametrize(
    ("screen", "text", "size", "k"),
    [
        ((1920, 1080), "large", (420, 670), 1.15),
        ((1280, 720), "large", (342, 446), 1.15),
        ((2560, 1440), "normal", (360, 640), 1.0),
        ((1280, 720), "normal", (300, 446), 1.0),
    ],
)
def test_text_size(qtbot, screen, text, size, k):
    w = show(qtbot, screen=screen)
    w.set_text(text)
    assert (w.width(), w.height(), w.body.m.k) == (*size, k)
    w.set_text("auto")
    w.set_screen(1920, 1080)
    assert w.width() == 360


def test_next_view_goes_round(qtbot):
    w = show(qtbot)
    seen = []
    for _ in range(5):
        w.next_view()
        seen.append(w.view)
    assert seen == ["gear", "skills", "tree", "next", "gear"]


@pytest.mark.parametrize("steps", [sample().steps, ()])
def test_a_stage_only_the_player_can_leave_is_said_once(qtbot, steps):
    stage = PanelStage(1, 2, 4, "Early Endgame", 58, 100, False, None, "ENDGAME")
    w = show(qtbot, sample(stage=stage, steps=steps, counts=PanelCounts(0, 0, 0)))
    assert texts(w).count("Ready for Endgame? Change stage in the app.") == 1
    assert "Ready for" not in texts(show(qtbot))
