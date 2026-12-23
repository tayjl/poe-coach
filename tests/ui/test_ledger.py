"""The painted stats ledger (redesign spec 3.2)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFocusEvent, QFontMetrics

from poecoach.core.services import BuildStats, MainSkill, SkillDps
from poecoach.ui.ledger import AttrRow, DefenceTable, HeroPair, NumberRow, PoolShelf
from poecoach.ui.loot import _DeltaPair
from poecoach.ui.theme import (
    BAD,
    BONE,
    BONE_3,
    EMBER,
    GOOD,
    IRON_DIM,
    PIT,
    WARN,
    Role,
    font,
    load_fonts,
)
from poecoach.ui.widgets import DASH


def stats(**over: Any) -> BuildStats:
    base: dict[str, Any] = {
        "level": 68,
        "class_": "Warrior",
        "ascendancy": "Titan",
        "tree_version": "0_3",
        "legacy_tree": False,
        "life": 2410,
        "es": 0,
        "mana": 310,
        "spirit": 100,
        "ehp": 132_000,
        "dps": 12_110,
        "str_": 210,
        "dex": 33,
        "int_": 529,
        "res": {"fire": 75, "cold": 63, "lightning": 75, "chaos": -10},
        "res_missing": {"cold": 12},
        "res_penalty": -30,
        "engine_version": "x",
        "snapshot": "s",
        "computed_at": "2026-12-22T00:00:00+00:00",
        "max_hit": {
            "physical": 9000,
            "fire": 15556,
            "cold": 12000,
            "lightning": 16000,
            "chaos": 4000,
        },
        "armour": 8000,
        "evasion": 120,
        "block": 26,
        "phys_reduction": 65,
        "hits_per_s": 1.3,
        "hit_chance": 92,
        "req": {"str": 150, "dex": 35},
    }
    return BuildStats(**(base | over))


@pytest.fixture
def make(qtbot):
    load_fonts()

    def _make(cls, *args, width=372):
        widget = cls(*args)
        qtbot.addWidget(widget)
        widget.resize(width, widget.sizeHint().height())
        return widget

    return _make


def _pixel(widget, x: int, y: int) -> str:
    return widget.grab().toImage().pixelColor(x, y).name()


def test_row_heights_and_compact_hero(make):
    table, hero = make(DefenceTable), make(HeroPair)
    assert {r.height() for r in table.rows.values()} == {30}
    assert (hero.dps.face.pixelSize(), hero.height()) == (52, 89)
    table.set_compact(True)
    hero.set_compact(True)
    assert {r.height() for r in table.rows.values()} == {22}
    assert (hero.dps.face.pixelSize(), hero.height()) == (40, 67)


def test_hero_and_pools(make):
    hero, shelf = make(HeroPair), make(PoolShelf)
    hero.set_stats(stats(dps_label="DoT DPS"))
    shelf.set_stats(stats())
    assert (hero.dps.value, hero.dps.label, hero.ehp.value) == ("12,110", "DoT DPS", "132k")
    assert hero.dps.toolTip() == "Damage per second, PoB. 1.30 per second · 92% hit chance"
    assert [c.value for c in shelf.cells.values()] == ["2,410", "0", "310", "100"]
    assert shelf.cells["es"].toolTip() == "Energy shield"


def test_unknown_ehp_is_a_dash_not_a_zero(make):
    hero = make(HeroPair)
    hero.set_stats(stats(ehp=None))
    assert (hero.dps.value, hero.ehp.value) == ("12,110", DASH)


def test_unknown_dps_is_a_dash_and_the_rest_still_shows(make):
    hero = make(HeroPair)
    hero.set_stats(stats(dps=None, dps_label="Per use"))
    assert (hero.dps.value, hero.dps.label, hero.ehp.value) == (DASH, "Per use", "132k")
    assert hero.dps.colour == BONE_3


def test_no_numbers_is_a_dash_with_a_reason_never_zero(make):
    hero, shelf, guard = make(HeroPair), make(PoolShelf), make(NumberRow, "guard")
    table, attrs = make(DefenceTable), make(AttrRow)
    for widget in (hero, shelf, guard, table, attrs):
        widget.set_stats(stats())
        widget.set_stats(None, "Choose a pair first")
    cells = [hero.dps, hero.ehp, *shelf.cells.values(), *guard.cells.values()]
    for cell in [*cells, *attrs.cells.values()]:
        assert cell.value == "–" and cell.colour == BONE_3
        assert "Choose a pair first" in cell.toolTip() and "unknown" not in cell.toolTip()
    for row in table.rows.values():
        assert (row.value, row.hit, row.share, row.gap) == ("–", "–", None, "")
        assert "Choose a pair first" in row.accessibleName()


def test_defence_values_gap_and_names(make):
    table = make(DefenceTable)
    table.set_stats(stats())
    cold, fire = table.rows["cold"], table.rows["fire"]
    assert (cold.value, cold.gap) == ("63%", "−12")
    assert "Cold resistance 63%, 12% under the cap." in cold.toolTip()
    assert fire.gap == "" and fire.accessibleName() == (
        "Fire resistance 75%. Biggest single fire hit you survive: 15,556. "
        "Assumes endgame, act unknown (−30%). PoB, your build's settings."
    )
    assert table.rows["chaos"].value == "−10%"
    assert table.rows["physical"].toolTip().startswith("Physical damage reduction 65%.")


def test_weakest_only_under_half_the_next_lowest(make):
    table = make(DefenceTable)
    table.set_stats(stats())  # chaos 4,000 against physical 9,000
    assert [k for k, r in table.rows.items() if r.weakest] == ["chaos"]
    assert table.rows["chaos"].toolTip().startswith("Weakest: Chaos resistance")
    table.set_stats(stats(max_hit={"physical": 9000, "fire": 15556, "chaos": 4500}))
    assert not any(r.weakest for r in table.rows.values())


def test_unlimited_is_never_weakest_and_missing_is_a_dash(make):
    table = make(DefenceTable)
    table.set_stats(
        stats(
            max_hit={"physical": 9000, "fire": 4000, "chaos": 1},
            max_hit_unlimited=["chaos"],
        )
    )
    chaos, cold = table.rows["chaos"], table.rows["cold"]
    assert (chaos.hit, chaos.share, chaos.weakest) == ("∞", 1.0, False)
    assert "No single chaos hit kills you" in chaos.toolTip()
    assert table.rows["fire"].weakest
    assert (cold.hit, cold.share) == ("–", None)
    assert "PoB gives no cold max hit" in cold.toolTip()


def test_hovered_and_focused_rows_have_the_ember_line(make):
    table = make(DefenceTable)
    table.set_stats(stats())
    row = table.rows["fire"]
    assert _pixel(row, 1, 15) != QColor(EMBER).name()
    row.hovered = True
    assert _pixel(row, 1, 15) == QColor(EMBER).name()
    row.hovered = False
    row.focusInEvent(QFocusEvent(QFocusEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert _pixel(row, 0, 15) == QColor(EMBER).name()


def test_focus_stat(make):
    table, attrs = make(DefenceTable), make(AttrRow)
    assert table.focus_stat("fire") and attrs.focus_stat("dex")
    assert not table.focus_stat("dex") and not attrs.focus_stat("fire")
    assert all(r.focusPolicy() == Qt.FocusPolicy.StrongFocus for r in table.rows.values())


def test_number_rows(make):
    guard, offence = make(NumberRow, "guard"), make(NumberRow, "offence")
    guard.set_stats(stats(evasion=None))
    offence.set_stats(stats())
    assert [c.value for c in guard.cells.values()] == ["8,000", "–", "26%"]
    assert [c.value for c in offence.cells.values()] == ["–", "1.30", "92%"]
    assert "PoB does not report it" in guard.cells["evasion"].toolTip()
    assert "both weapons hit" in offence.cells["avg_hit"].toolTip()
    assert guard.cells["block"].toolTip() == "Chance to block"


def test_short_attribute_and_no_requirement(make):
    attrs = make(AttrRow)
    attrs.set_stats(stats())
    str_, dex, int_ = (attrs.cells[k] for k in ("str", "dex", "int"))
    assert (dex.short, dex.value, dex.colour) == (True, "33", WARN)
    assert dex.toolTip() == ("Dex 33. Highest requirement on your gear and gems: 35. 2 short.")
    assert (str_.short, str_.colour) == (False, BONE)
    assert str_.fill == pytest.approx(1 / 1.12) and dex.tick == pytest.approx(1 / 1.12)
    assert (int_.fill, int_.tick, int_.toolTip()) == (None, None, "Int 529.")
    attrs.show()
    assert len({c.value_height for c in attrs.cells.values()}) == 1
    assert len({c.content().left() for c in (dex, int_)}) == 1
    assert dex.width() - dex.bar().right() == pytest.approx(10)


def test_tight_rows_beside_the_mismatch_line(make):
    table = make(DefenceTable)
    table.set_compact(False, tight=True)
    assert {r.height() for r in table.rows.values()} == {29}
    table.set_compact(True, tight=True)  # compact rows are already the smaller size
    assert {r.height() for r in table.rows.values()} == {22}


def test_attribute_cells_leave_room_for_the_ring(make):
    attrs = make(AttrRow)
    attrs.set_stats(stats())
    str_, dex = attrs.cells["str"], attrs.cells["dex"]
    assert attrs.height() == str_.height() == 49
    assert (str_.bar().top(), str_.bar().height()) == (40, 4)
    # the divider is 43 high from y 3
    assert [_pixel(dex, 0, y) == QColor(IRON_DIM).name() for y in (2, 3, 45, 46)] == [
        False,
        True,
        True,
        False,
    ]


def test_requirement_tick_stays_visible_over_the_fill(make):
    attrs = make(AttrRow)
    attrs.set_stats(stats())
    attrs.show()  # the cells need their laid-out width
    str_ = attrs.cells["str"]  # 168 of 150: the tick is inside the fill
    x = int(str_.bar().left()) + round(str_.bar().width() * str_.tick)
    assert _pixel(str_, x, 38) == QColor(BONE).name()
    assert _pixel(str_, x, 41) == QColor(PIT).name()
    assert _pixel(str_, x, 45) == QColor(BONE).name()


@pytest.mark.parametrize(
    ("act", "penalty", "said"),
    [
        (None, -60, "Assumes endgame, act unknown (−60%)"),
        (3, -20, "Act 3 penalty −20%"),
        (1, 0, "Act 1: no penalty"),
    ],
)
def test_the_resistance_penalty_is_in_the_elemental_tooltips(make, act, penalty, said):
    table = make(DefenceTable)
    table.set_stats(stats(res_penalty=penalty), act=act)
    for key, row in table.rows.items():
        assert (said in row.toolTip()) == (key in ("fire", "cold", "lightning"))


# -- the skill line ------------------------------------------------------------------------

SLAM = SkillDps(1, 1, "SlamPlayer", "Earthshatter", part="Slam", value=3920.0, unit="per_s")
SNIPE = SkillDps(2, 1, "SnipePlayer", "Snipe", value=1_440_000.0, unit="per_s")
SPARK = SkillDps(3, 1, "SparkPlayer", "Spark", value=148_000.0, unit="per_s")
NAMELESS = SkillDps(4, 1, "BerserkPlayer", "Berserk")


def hero_of(qtbot, width: int = 372, compact: bool = False, pair: type = HeroPair) -> HeroPair:
    load_fonts()
    hero = pair()
    qtbot.addWidget(hero)
    hero.set_compact(compact)
    hero.resize(width, hero.height())
    hero.show()
    return hero


def said(hero: HeroPair) -> str:
    return " ".join(text for _, text, _, _ in hero.line.pieces)


@pytest.mark.parametrize(
    ("skill", "number", "words", "button"),
    [
        (MainSkill("auto", SLAM), "3,920", "Earthshatter Slam · DPS auto", True),
        (MainSkill("chosen", SLAM), "3,920", "Earthshatter Slam · DPS", True),
        (MainSkill("chosen", NAMELESS), DASH, "Berserk · no number", True),
        (MainSkill("ask"), DASH, "! Pick main skill", True),
        (MainSkill("missing", missing="Sunder"), DASH, "! Sunder is gone", True),
        (MainSkill("none"), DASH, "No damage skill", False),
    ],
)
def test_the_dps_place_in_every_state(qtbot, skill, number, words, button):
    hero = hero_of(qtbot)
    hero.set_stats(stats(), skill=skill)
    assert (hero.dps.value, said(hero)) == (number, words)
    assert (hero.line.caret is not None) is button
    assert (hero.line.focusPolicy() != Qt.FocusPolicy.NoFocus) is button
    assert (hero.height(), hero.ehp.value) == (89, "132k")


def test_unknown_main_skill_is_the_plain_label_and_no_button(qtbot):
    hero = hero_of(qtbot)
    hero.set_stats(stats(), skill=MainSkill("ask"))
    hero.set_stats(stats(), skill=None)
    assert hero.line.isHidden() and hero.dps.show_label and hero.dps.label == "DPS"


@pytest.mark.parametrize(("width", "compact"), [(372, False), (356, True)])
def test_extras_show_their_numbers_or_collapse_and_stop_before_ehp(qtbot, width, compact):
    hero = hero_of(qtbot, width, compact)
    short = replace(SLAM, name="Ice", part=None)
    hero.set_stats(stats(), skill=MainSkill("chosen", short, (SNIPE,)))
    assert "Snipe  1.44M" in said(hero)
    hero.set_stats(stats(), skill=MainSkill("chosen", SLAM, (SNIPE, SPARK)))
    assert said(hero).endswith("+2 skills")
    assert "Snipe 1.44M" in hero.line.toolTip() and "Spark 148k" in hero.line.toolTip()
    long = replace(SLAM, name="Ancestral Warrior Totem of the Very Long Name")
    hero.set_stats(stats(), skill=MainSkill("chosen", long, (SNIPE,), missing="Spark"))
    assert "…" in said(hero) and "! 1 skill gone" in said(hero) and "· DPS" in said(hero)
    ehp = QFontMetrics(font(Role.LABEL)).horizontalAdvance("EHP")
    assert hero.line.area.right() <= hero.ehp.geometry().right() - ehp - 11


def test_set_skill_names_the_line_without_a_menu(qtbot):
    hero = hero_of(qtbot)
    hero.set_skill("Ice Shot", [("Snipe", "−3%", BONE)])
    assert said(hero) == "Ice Shot · DPS Snipe  −3%" and hero.line.caret is None
    assert hero.line.focusPolicy() == Qt.FocusPolicy.NoFocus
    hero.set_skill(None)
    assert hero.line.isHidden() and hero.dps.show_label


@pytest.mark.parametrize("pair", [HeroPair, _DeltaPair])
@pytest.mark.parametrize(("width", "compact"), [(372, False), (356, True)])
def test_the_centre_hairline_ends_above_the_label_row(qtbot, pair, width, compact):
    hero = hero_of(qtbot, width, compact, pair)
    hero.set_stats(stats(), skill=MainSkill("chosen", SLAM, (SNIPE, SPARK)))
    hero.line.hide()  # its text must not cover what the pair paints
    hero.dps.hide()
    shot = hero.grab().toImage()
    x = hero.dps.geometry().right() + 1
    painted = [y for y in range(1, hero.height()) if shot.pixelColor(x, y) == QColor(IRON_DIM)]
    assert painted and max(painted) < hero.dps.y() + hero.dps.value_height


@pytest.mark.parametrize(("width", "compact"), [(372, False), (356, True)])
def test_an_elided_name_is_whole_in_the_tooltip(qtbot, width, compact):
    long = "Lightning Conduit of the Endlessly Drowned Choir and Its Echoes"
    hero = hero_of(qtbot, width, compact)
    hero.set_skill(long, [("Snipe", "−3%", BONE)])
    assert "…" in said(hero) and long in hero.line.toolTip()
    hero.set_stats(stats(), skill=MainSkill("chosen", replace(SLAM, name=long)))
    assert "…" in said(hero) and long in hero.line.toolTip()
    assert hero.line.toolTip().startswith("Your choice")
    hero.set_stats(stats(), skill=MainSkill("missing", missing=long))
    assert "…" in said(hero) and long in hero.line.toolTip()
    hero.set_stats(stats(), skill=MainSkill("chosen", SLAM))
    assert "Earthshatter" not in hero.line.toolTip()  # whole on the line already


def ehp_gap(hero: HeroPair) -> float:
    label = QFontMetrics(font(Role.LABEL)).horizontalAdvance("EHP")
    return hero.ehp.geometry().x() + hero.ehp.geometry().width() - label - hero.line.area.right()


HAMMER = SkillDps(5, 1, "HammerPlayer", "Hammer of the Gods", value=45024.0, unit="per_s")


@pytest.mark.parametrize(("width", "compact"), [(372, False), (356, True)])
def test_an_extra_too_close_to_ehp_becomes_a_count(qtbot, width, compact):
    hero = hero_of(qtbot, width, compact)
    extra = replace(SLAM, part=None)
    hero.set_stats(stats(), skill=MainSkill("chosen", HAMMER, (extra,)))
    assert said(hero) == "Hammer of the Gods · DPS +1 skill"
    assert ehp_gap(hero) >= 32
    assert hero.line.toolTip().endswith("\nEarthshatter 3,920")
    assert "Also Earthshatter 3,920 DPS." in hero.line.accessibleName()


@pytest.mark.parametrize(("width", "compact"), [(372, False), (356, True)])
def test_loot_extras_stay_whole_and_clear_of_ehp(qtbot, width, compact):
    hero = hero_of(qtbot, width, compact, _DeltaPair)
    hero.set_skill("Ice Shot", [("Snipe", "−3%", BAD), ("Spark", "+1%", GOOD)])
    assert "".join(p[1] for p in hero.line.pieces) == "Ice Shot· DPSSnipe −3% · Spark +1%"
    assert ehp_gap(hero) >= 32
