"""Gear, Skills, Tree and the pop-ups of the guide panel. All data is made up."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QWheelEvent
from test_overlay import (
    SCREENS,
    SKILLS,
    TREE,
    _gear,
    click,
    heads,
    last,
    rows,
    sample,
    show,
    tabs,
    texts,
)

from poecoach.core.guidepanel import ModCompare, ModMark, OpenSlot, PanelCounts
from poecoach.core.models import Finding
from poecoach.core.skillspage import SkillsPage
from poecoach.core.treepage import TreePage, TreeRun
from poecoach.ui.overlay import VIEWS
from poecoach.ui.overlay_views import Row, face
from poecoach.ui.theme import BONE_2, PIT, QSS, Role
from poecoach.ui.widgets import DASH, mod_words

SHOTS = os.environ.get("POECOACH_OVERLAY_SHOTS")


def geometry(w):
    return [(i.parentWidget().pos().toTuple(), i.geometry().getRect()) for i in w.body.items()]


def wheel(w, steps: int) -> None:
    for _ in range(abs(steps)):
        delta = QPoint(0, -120 if steps > 0 else 120)
        event = QWheelEvent(
            QPointF(10, 10),
            QPointF(10, 10),
            QPoint(),
            delta,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        w.body.wheelEvent(event)


def shown_top(w, item) -> int:
    return item.mapTo(w.body, QPoint()).y()


def test_gear_rows(qtbot):
    w = show(qtbot)
    w.show_view("gear")
    assert heads(w) == [
        "Guide gear for this stage · what you wear",
        "Advice slots the guide leaves open",
    ]
    by_slot = {r.spec.slot: r.spec for r in rows(w)[:10]}
    assert [by_slot[s].right for s in ("Weapon", "Gloves", "Boots", "Helmet")] == [
        "Get",
        "1 of 3 mods",
        "Copy item to check",
        "3 of 3 mods",
    ]
    assert by_slot["Belt"].chip == "Lv 52" and by_slot["Off hand"].title == "Rare"
    assert all(r.spec.mark for r in rows(w))  # a shape beside every word
    assert rows(w)[-1].spec.right == "63 / 75%"


def test_ten_slots_need_no_scrolling_at_1080p(qtbot):
    w = show(qtbot, sample(open_slots=()))
    w.show_view("gear")
    assert len(rows(w)) == 10 and not w.body.can_scroll_down()
    assert all(r.height() == 36 and shown_top(w, r) + 36 <= w.body.height() for r in rows(w))


def test_small_panel_scrolls_by_whole_rows(qtbot):
    w = show(qtbot, screen=(1280, 720))
    w.show_view("gear")
    assert w.body.can_scroll_down()
    for _ in range(20):
        cover = w.body._cover.y() if w.body.can_scroll_down() else w.body.height()
        for item in w.body.items():
            top = shown_top(w, item)
            assert not top < 0 < top + item.height(), "a row is cut at the top"
            assert not top < cover < top + item.height(), "a row is cut at the foot"
        wheel(w, 1)
    assert not w.body.can_scroll_down()
    last = w.body.items()[-1]
    assert 0 <= shown_top(w, last) <= w.body.height() - last.height()
    wheel(w, -20)
    assert shown_top(w, w.body.items()[0]) == 1


def test_pop_ups_move_no_row_and_close(qtbot):
    w = show(qtbot)
    w.show_view("gear")
    before = geometry(w)
    gloves, boots = rows(w)[4], rows(w)[5]
    click(gloves)
    assert w.body.pop_key == ("gear", "Gloves") and gloves.open
    assert geometry(w) == before
    pop = w.body.box.pop
    assert pop.title == "Gloves · the guide wants"
    assert pop.lines[-1].text.startswith("You wear Sample Worn Item · Captured ")
    click(gloves)  # its own row again
    assert w.body.box is None and not gloves.open
    click(boots)
    assert "Copy item to check: hover it in game, Ctrl+C" in [
        line.text for line in w.body.box.pop.lines
    ]
    click(w.body.layer)  # beside the box
    assert w.body.box is None
    for close in (
        lambda: click(w.foot.last),
        lambda: click(w.head),
        lambda: click(w.tab_bar.tabs["skills"]),
        lambda: click(w.stage_bar.next),
        lambda: wheel(w, 1),
    ):
        w.back_to_stage()
        w.show_view("gear")
        click(rows(w)[4])
        assert w.body.box is not None
        close()
        assert w.body.box is None


def test_only_one_pop_up(qtbot):
    w = show(qtbot)
    w.show_view("gear")
    click(rows(w)[0])
    click(w.head.help)
    assert w.body.pop_key == "key" and not rows(w)[0].open
    assert len([c for c in w.body.children() if c.isWidgetType() and c is w.body.layer]) == 1
    assert w.body.box.mapTo(w.body, QPoint()).y() == 2  # the key opens at the top


def test_a_new_value_keeps_the_pop_up_open(qtbot):
    w = show(qtbot)
    w.show_view("gear")
    click(rows(w)[4])
    w.set_panel(sample(level=39))
    assert w.body.pop_key == ("gear", "Gloves")
    w.set_panel(sample(gear=(replace(sample().gear[4], hit=2),)))
    assert w.body.pop_key == ("gear", "Gloves") and rows(w)[0].spec.right == "2 of 3 mods"


@pytest.mark.parametrize("zoom", [1.0, 1.25, 1.5])
@pytest.mark.parametrize("mode", list(SCREENS))
def test_pop_up_edges(qtbot, mode, zoom):
    """Every pop-up: inside the body, and outside its box only PIT and whole rows."""
    w = show(qtbot, screen=SCREENS[mode])
    body = w.body
    seen = 0
    for view in VIEWS[1:3]:
        w.show_view(view)
        for key in list(body.view.pops):
            wheel(w, -20)
            anchor = body._anchor(key)
            while anchor is not None and body.can_scroll_down():
                if shown_top(w, anchor) + anchor.height() <= body._cover.y():
                    break
                wheel(w, 1)
            body.open_pop(key)
            layer, box = body.layer.geometry(), body.box.geometry()
            assert body.rect().contains(layer)
            assert (box.x(), box.width()) == (8, body.width() - 16)
            assert box.height() >= body.box.height_for(box.width()), f"{key} cut off"
            for item in body.items():
                top = shown_top(w, item)
                part = min(top + item.height(), layer.bottom() + 1) - max(top, layer.y())
                assert part <= 0 or part >= min(item.height(), body.height()), f"{key} sliver"
            image = QImage(w.size() * zoom, QImage.Format.Format_RGB32)
            image.setDevicePixelRatio(zoom)
            w.render(image)
            origin = body.layer.mapTo(w, QPoint())
            for y in range(2, layer.height() - 2, 3):
                for x in (1, 6, layer.width() - 7, layer.width() - 2):
                    at = (origin + QPoint(x, y)) * zoom
                    assert image.pixelColor(at) == QColor(PIT)
            body.close_pop()
            seen += 1
    assert seen >= 14


def test_skills(qtbot):
    w = show(qtbot)
    w.show_view("skills")
    assert heads(w) == ["Guide change now", "Guide skills and supports"]
    change, swap, arrow, rod, mark, herald = rows(w)
    assert (change.spec.title, change.spec.sub) == ("Add Martial Tempo", "to Lightning Arrow")
    assert swap.spec.sub == "replaces Scattershot I on Lightning Rod"
    assert (arrow.spec.right, arrow.spec.pips) == ("1 to add", ("hollow", "full"))
    assert (rod.spec.right, rod.spec.pips) == ("1 to swap", ("half",))
    assert (mark.spec.chip, mark.spec.pips, mark.spec.right) == ("Lv 52", ("later",), "")
    assert herald.spec.right == "1 not in guide"
    assert "In use Add Swap Later Not in guide" in texts(w)
    click(rod)
    lines = w.body.box.pop.lines
    assert lines[0].right == "replaces Scattershot I"
    assert lines[-1].text.startswith("Your gems · From PoB, ")


def test_skills_without_a_build_name_only(qtbot):
    page = SkillsPage(rows=SKILLS.rows[:2], missing="no_build")
    w = show(qtbot, sample(skills=page, numbers="no_build", counts=PanelCounts()))
    w.show_view("skills")
    assert [r.spec.right for r in rows(w)] == ["2 supports", "1 support"]
    assert not any(r.spec.pips for r in rows(w))
    w.set_panel(sample(skills=None))
    assert "Not known yet" in texts(w)


def test_tree(qtbot):
    w = show(qtbot)
    w.show_view("tree")
    assert "46 points used 2 to spend" in texts(w)
    first, second, third = rows(w)
    assert (first.spec.title, first.spec.sub) == ("Heavy Ammunition", "up and right of Deadly Draw")
    assert first.spec.points == ("2 points", "now") and first.spec.octagon == ("1", True)
    assert second.spec.points == ("1 point", "Lv 40") and second.spec.octagon == ("2", False)
    assert third.spec.sub == "below Feathered Fletching"
    assert all(r.spec.action is None for r in rows(w))
    assert "Search a name in the game's passive tree." in texts(w)


@pytest.mark.parametrize(
    ("page", "said"),
    [
        (TreePage(source="build", left_reason="no_level", used=3), "Level not known yet"),
        (TreePage(left_reason="log_incomplete", next_reason="log_incomplete"), "Tree unknown"),
        (TreePage(used=3, left=0, next_reason="level", next_level=36), "Next point at Lv 36"),
        (TreePage(used=3, left=0, next_reason="complete"), "Tree matches the guide"),
        (TreePage(used=3, left=1, next_reason="no_route"), "No route from your tree"),
        (TreePage(used=3, left=1, next_reason="asc_full"), "Ascendancy is full"),
        (TreePage(used=3, left=1, next_reason="weapon_set"), "Can't work out the next point"),
        (None, "Tree unknown"),
    ],
)
def test_tree_states(qtbot, page, said):
    w = show(qtbot, sample(tree=page))
    w.show_view("tree")
    assert said in texts(w)
    if page is not None and page.used is None:
        assert "? points used ? to spend" in texts(w)


def test_long_names_stay_inside(qtbot):
    long = "An Extremely Long Sample Name That Cannot Possibly Fit On One Line Of The Panel"
    gear = tuple(replace(g, unique=long) for g in sample().gear)
    tree = replace(TREE, next=tuple(replace(r, target=long, ref=long) for r in TREE.next))
    w = show(
        qtbot,
        sample(title=long, author=long, gear=gear, tree=tree, open_slots=()),
        screen=(1280, 720),
    )
    for view in VIEWS:
        w.show_view(view)
        for item in w.body.items():
            assert item.geometry().right() < w.body.width()
    w.show_view("gear")
    w.grab()
    assert long in rows(w)[0].toolTip()
    click(rows(w)[0])
    assert w.body.box.height() >= w.body.box.height_for(w.body.box.width())


def test_look_pop_ups_are_plain_lists(qtbot):
    w = show(qtbot)
    w.step_stage(1)
    w.show_view("gear")
    assert [r.spec.right or r.spec.chip for r in rows(w)] == ["unique", "3 mods", "Lv 52"]
    click(rows(w)[1])
    pop = w.body.box.pop
    assert pop.title == "Gloves · guide for Act 4"
    assert [(line.text, line.mark) for line in pop.lines] == [
        ("Life", ""),
        ("Attack speed", ""),
        ("Fire res", ""),
    ]
    w.show_view("tree")
    assert "58 passives in this stage" in texts(w) and not rows(w)
    assert tabs(w) == ["Next", "Gear", "Skills", "Tree"]


def test_open_slot_advice_pop_up(qtbot):
    w = show(qtbot, sample(open_slots=(OpenSlot("Ring 2", "Ring 2", "cold", 10, 75),)))
    w.show_view("gear")
    click(rows(w)[-1])
    assert w.body.box.pop.title == "Ring 2 · the guide leaves it open"


@pytest.mark.skipif(not SHOTS, reason="set POECOACH_OVERLAY_SHOTS to a folder")
def test_shots(qtbot, qapp):
    qapp.setStyleSheet(QSS)
    out = Path(SHOTS)
    out.mkdir(parents=True, exist_ok=True)

    def sheet(name, shots):
        images = [w.grab() for w in shots]
        width = sum(i.width() for i in images) + 8 * (len(images) - 1)
        image = QImage(width, max(i.height() for i in images), QImage.Format.Format_RGB32)
        image.fill(QColor("#555555"))
        from PySide6.QtGui import QPainter

        p, x = QPainter(image), 0
        for shot in images:
            p.drawPixmap(x, 0, shot)
            x += shot.width() + 8
        p.end()
        assert image.save(str(out / f"{name}.png"))

    def one(view="next", screen=(1920, 1080), pop=None, look=0, **over):
        w = show(qtbot, sample(**over), screen)
        w.show_view(view)
        if look:
            w.step_stage(look)
        if pop:
            w.body.open_pop(pop)
        return w

    sheet("next-gear-skills-tree", [one(v) for v in VIEWS])
    small = (1280, 720)
    sheet("compact-300x446", [one(v, small) for v in VIEWS])
    sheet("large", [one(v, (2560, 1440)) for v in VIEWS])
    sheet(
        "popups",
        [
            one("gear", pop=("gear", "Gloves")),
            one("skills", pop=("skill", "Lightning Rod")),
            one("tree", pop="key"),
            one("gear", small, pop=("gear", "Ring 2")),
        ],
    )
    sheet("looking", [one(v, look=1) for v in VIEWS])
    blank = dict(stage=None, gear=(), steps=(), advice=())
    sheet(
        "blocked-states",
        [
            one(status="no_guide", stages=(), title=None, author=None, **blank),
            one(status="level_unknown", level=None, **blank),
            one(status="no_stage", level=4, first_level=12, screen=small, **blank),
            one(status="no_log", level=None, **blank),
        ],
    )
    sheet(
        "numbers-states",
        [
            one(numbers="loading", advice=()),
            one(numbers="failed", advice=()),
            one(numbers="no_build", advice=(), counts=PanelCounts()),
            one(steps=(), counts=PanelCounts(0, 0, 0), finished=True, advice=()),
        ],
    )


def test_the_pop_up_for_a_row_out_of_sight_scrolls_to_it(qtbot):
    w = show(qtbot, sample(), screen=(1280, 720))
    w.show_view("gear")
    w.body.open_pop(("open", "Ring 2"))
    row = w.body._anchor(("open", "Ring 2"))
    top = row.mapTo(w.body, QPoint()).y()
    assert 0 <= top and top + row.height() <= w.body.height()
    at = w.body.box.mapTo(w.body, QPoint()).y()
    assert 0 <= at and at + w.body.box.height() <= w.body.height()


def test_a_heading_is_not_left_without_its_rows(qtbot):
    w = show(qtbot, sample(), screen=(853, 480))  # 720p at 150%
    w.show_view("skills")
    cover = w.body._cover
    assert cover.text == "4 more below" and cover.text_fits()


def test_the_strip_counts_the_rows_below(qtbot):
    w = show(qtbot, sample(), screen=(1280, 720))
    w.show_view("gear")
    body = w.body
    hidden = [
        i
        for i in body.items()
        if isinstance(i.spec, Row) and i.mapTo(body, QPoint(0, i.height())).y() > body._cover.y()
    ]
    assert hidden and body._cover.text == f"{len(hidden)} more below"
    assert body._cover.text_fits()
    for _ in range(20):
        body._scroll_to(body._step + 1)
    assert not body.can_scroll_down()


def test_mods_lose_their_number_placeholder(qtbot):
    w = show(qtbot, sample())
    w.show_view("gear")
    w.body.open_pop(("gear", "Gloves"))
    assert [ln.text for ln in w.body.box.pop.lines][:2] == ["Maximum Life", "Fire Resistance"]


def test_weapon_set_two_and_unnamed_and_no_points_yet(qtbot):
    gear = tuple(
        replace(_gear(f"Weapon {n} Swap", "get"), label=f"Weapon set 2: {hand} hand")
        for n, hand in ((1, "main"), (2, "off"))
    )
    tree = TreePage(used=10, left=0, next=(TreeRun((1,), None, 30, points=2),))
    w = show(qtbot, sample(gear=gear, tree=tree))
    w.show_view("gear")
    found = [i for i in w.body.items() if isinstance(i.spec, Row)]
    assert [r.spec.slot for r in found[:2]] == ["Weapon II", "Off II"]
    w.grab()
    assert found[0].toolTip() == "Weapon set 2: main hand"  # and nothing on the row is cut
    w.show_view("tree")
    spec = next(i.spec for i in w.body.items() if isinstance(i.spec, Row))
    assert (spec.title, spec.points[1]) == ("Unnamed passive", "no points yet")


def test_tree_tab_without_a_build_shows_no_points_to_spend(qtbot):
    w = show(qtbot, sample(numbers="no_build"))
    w.show_view("tree")
    assert "2 to spend" not in texts(w) and "? to spend" in texts(w)


def test_your_level_is_not_cut_in_compact(qtbot):
    w = show(qtbot, sample(), screen=(1280, 720))
    box = w.stage_bar.level
    (top, _), (low, low_h) = box.lines()
    assert top >= 0 and low + low_h <= box.height()
    assert low_h >= QFontMetrics(face(Role.SMALL, box.m.k)).height()


LIFE, SPEED, FIRE = (
    ModCompare("+# to maximum Life", "+24", "+62", True, True),
    ModCompare("#% increased Attack Speed", "none", "+9%", False, True),
    ModCompare("#% to Fire Resistance", None, "none", None, False),
)


def _compared(qtbot, item, *mods, screen=(1920, 1080)):
    gear = tuple(replace(g, compare=mods) if g.slot == "Gloves" else g for g in sample().gear)
    w = show(qtbot, sample(gear=gear, last=item), screen=screen)
    w.show_view("gear")
    w.body.open_pop(("gear", "Gloves"))
    return w


def _pop_texts(w):
    return [ln.text for ln in w.body.box.pop.lines]


@pytest.mark.parametrize("screen", SCREENS.values())
def test_the_comparison_has_the_answer_first(qtbot, screen):
    w = _compared(qtbot, last(), LIFE, SPEED, screen=screen)
    pop = w.body.box.pop
    first = pop.lines[0]
    assert pop.title == "Gloves · Dire Grip"
    assert (first.mark, first.text, first.right) == ("▲", "Better · Likely", "+6% DPS · +2% EHP")
    columns = [(ln.text, *(c[2] for c in ln.cells)) for ln in pop.lines if hasattr(ln, "cells")]
    assert columns == [
        ("", "You wear", "New"),
        ("Maximum Life", "+24", "+62"),
        ("Increased Attack Speed", "none", "+9%"),
        ("Guide mods", "1 of 2", "2 of 2"),
    ]
    assert pop.lines[-1].text.startswith("You wear Sample Worn Item")
    assert w.body.box.height() >= w.body.box.height_for(w.body.box.width())


def test_an_unread_value_is_not_a_miss(qtbot):
    w = _compared(qtbot, last(), LIFE, FIRE)
    fire, total = (
        ln for ln in w.body.box.pop.lines if ln.text in ("Fire Resistance", "Guide mods")
    )
    assert fire.cells[0][0] == "unknown" and fire.cells[0][2] == DASH
    assert total.cells[0][2] == DASH and total.cells[1][2] == "1 of 2"


def test_comparison_words_are_the_cards(qtbot):
    fire = Finding("resist_below_need", "weighed", "fire", 75, 60, 75)
    w = _compared(qtbot, last("worse", fire, lead="guide_pick"))
    assert _pop_texts(w)[:3] == ["Guide pick", "Build: Worse · Likely", "Fire 60 / 75%"]
    level = Finding("level", "gate", need=60)
    w = _compared(qtbot, last("not_yet", level, then="better"))
    assert _pop_texts(w)[:3] == ["Not yet · Likely", "Needs level 60", "Then Better"]
    w = _compared(qtbot, last("cant_tell", Finding("no_skill", "refuse")))
    assert _pop_texts(w)[:2] == ["Can't tell", "No damage skill found"]
    assert w.body.box.pop.lines[0].right == ""


def test_an_earlier_answer_is_not_compared(qtbot):
    w = _compared(qtbot, last(current=False), LIFE)
    assert w.body.box.pop.title == "Gloves · the guide wants"


def _gear_with(qtbot, *gear, screen=(1920, 1080)):
    w = show(qtbot, sample(gear=gear, open_slots=(), last=None), screen=screen)
    w.show_view("gear")
    return w


@pytest.mark.parametrize("screen", [(1920, 1080), (1280, 720)])
def test_stats_after_the_third_are_set_apart(qtbot, screen):
    more = tuple(ModMark(f"# to Extra {n}", "missing") for n in range(5))
    w = _gear_with(qtbot, _gear("Amulet", "partial", more=more), screen=screen)
    w.body.open_pop(("gear", "Amulet"))
    lines = [line.text for line in w.body.box.pop.lines]
    assert lines[:3] == ["Maximum Life", "Fire Resistance", "Also in the guide"]
    assert lines[3:8] == [f"Extra {n}" for n in range(5)]
    box, body = w.body.box, w.body
    assert box.mapTo(body, box.rect().bottomLeft()).y() <= body.height()  # nothing is cut


def test_a_slot_without_stats_goes_by_its_base_in_line_with_the_rest(qtbot):
    gear = (
        _gear("Gloves", "partial"),
        _gear("Boots", "open", hit=0, total=0, mods=(), base="Padded Leggings"),
        _gear("Flask 1", "worn", hit=1, total=1, mods=(ModMark("x", "hit"),), base="Life Flask"),
    )
    w = _gear_with(qtbot, *gear)
    specs = [r.spec for r in rows(w)]
    assert [s.title for s in specs] == ["Rare", "Padded Leggings", "Life Flask"]
    assert (specs[1].right, specs[1].right_colour) == ("No set stats", BONE_2)
    assert all(s.mark for s in specs)  # a row without a mark would start further left
    w.body.open_pop(("gear", "Boots"))
    lines = [line.text for line in w.body.box.pop.lines]
    assert lines[:2] == ["Padded Leggings", "The guide lists no stats here"]


@pytest.mark.parametrize(
    ("raw", "read"),
    [
        ("# to maximum Life", "Maximum Life"),
        ("+#% total Resistance", "Total Resistance"),
        ("#% increased Armour", "Increased Armour"),
        ("1 to Level of all Minion Skills", "+1 to Level of all Minion Skills"),
        ("+160 to maximum Life", "+160 to maximum Life"),
        ("Adds 1 to 4 Physical Damage", "Adds 1 to 4 Physical Damage"),
    ],
)
def test_mod_words(raw, read):
    assert mod_words(raw) == read
