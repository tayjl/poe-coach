from __future__ import annotations

from PySide6.QtGui import QColor, QFontMetrics

from poecoach.core.services import LevelHistory, LevelPoint
from poecoach.ui.levelplot import LevelPlot
from poecoach.ui.theme import EMBER, Role, font


def history(levels, deaths=(), from_start=True, year=2026) -> LevelHistory:
    points = tuple(LevelPoint(f"{year}-12-{day:02d}T12:00:00", lv) for day, lv in levels)
    return LevelHistory(points, tuple(deaths), from_start)


def show(qtbot, h: LevelHistory) -> LevelPlot:
    w = LevelPlot()
    qtbot.addWidget(w)
    w.resize(1164, 213)
    w.set_history(h)
    return w


def test_fewer_than_two_points_keeps_the_stone_with_one_line(qtbot):
    for levels in ((), ((3, 2),)):
        w = show(qtbot, history(levels, ["2026-12-04T10:00:00"]))
        w.show()
        assert w.empty.isVisible() and w.empty.text() == "No level-ups read yet"
        assert not w.plot.isVisible() and not w.key.isVisible()
        w.set_history(history([(3, 2), (21, 96)]))
        assert w.plot.isVisible() and not w.empty.isVisible()


def test_the_end_of_the_line_is_ember_under_a_large_level(qtbot):
    w = show(qtbot, history([(3, 41), (21, 57)]))
    w.show()
    end_y = w.plot.steps()[-1][1]
    image = w.plot.grab().toImage()
    assert image.pixelColor(w.plot.width() - 4, round(end_y)) == QColor(EMBER)
    at = w.plot.level_at()
    fm = QFontMetrics(font(Role.BIG))
    assert at.y() == end_y - 6
    assert at.x() + fm.horizontalAdvance("57") == w.plot.width()


def test_the_level_goes_under_the_line_when_there_is_no_room_above(qtbot):
    w = show(qtbot, history([(3, 41), (21, 100)]))
    w.show()
    end_y = w.plot.steps()[-1][1]
    fm = QFontMetrics(font(Role.BIG))
    assert w.plot.level_at().y() - fm.capHeight() == end_y + 6
    assert w.plot.level_at().x() + fm.horizontalAdvance("100") == w.plot.width()


def test_one_step_per_point_and_one_tick_per_death(qtbot):
    deaths = ["2026-12-01T12:00:00", "2026-12-07T12:00:00", "2026-12-21T12:00:00"]
    w = show(qtbot, history([(3, 41), (5, 50), (19, 96)], deaths))
    w.show()
    steps, ticks = w.plot.steps(), w.plot.ticks()
    assert len(steps) == 3 and len(ticks) == 3
    assert [t[2] for t in ticks] == [
        "Died before level 41",
        "Died at level 50",
        "Died at level 96",
    ]
    base = w.plot.height() - 17
    assert ticks[0][1] == base - 12
    assert ticks[1][1] == steps[1][1]  # up to the line
    assert steps[0][1] > steps[1][1] > steps[2][1]
    # the axis runs over deaths too, not only level-ups
    assert ticks[0][0] < steps[0][0] < ticks[2][0]
    assert steps[2][0] < ticks[2][0] <= w.plot.width()
    assert w.plot.axis() == ("1 Dec", "21 Dec")
    assert w.plot.tip_at(ticks[1][0]) == "Died at level 50"
    assert w.plot.tip_at(ticks[1][0] + 10) == ""


def test_accessible_name_and_partial_aside(qtbot):
    w = show(qtbot, history([(3, 41), (21, 96)], ["2026-12-04T12:00:00"], from_start=False))
    assert w.plot.accessibleName() == "Level 41 on 3 Dec to level 96 on 21 Dec, 1 death"
    assert w.head.aside.full_text() == "from level 41 ·"
    assert "starts at level 41" in w.head.aside.toolTip()
    w.set_history(history([(3, 2), (21, 96)]))
    assert w.head.aside.full_text() == "" and w.head.aside.toolTip() == ""
    w.set_history(history([(3, 2)]))
    assert not w.plot.isVisibleTo(w)


def test_death_key_in_the_heading_counts_the_ticks(qtbot):
    levels = [(3, 41), (21, 96)]
    deaths = ["2026-12-04T12:00:00", "2026-12-05T12:00:00"]
    w = show(qtbot, history(levels, deaths))
    w.show()
    assert w.key.isVisible() and w.key.label.text() == f"{len(w.plot.ticks())} deaths"
    assert w.head.aside.full_text() == ""
    assert w.key.toolTip() == "Deaths in the game log poe-coach has read for this character."
    w.set_history(history(levels, deaths[:1]))
    assert w.key.label.text() == "1 death"
    w.set_history(history(levels, from_start=False))
    assert not w.key.isVisible() and w.head.aside.full_text() == "from level 41"


def test_axis_adds_the_year_when_it_changes(qtbot):
    points = (LevelPoint("2025-12-30T12:00:00", 2), LevelPoint("2026-01-02T12:00:00", 9))
    w = show(qtbot, LevelHistory(points, (), True))
    assert w.plot.axis() == ("30 Dec 2025", "2 Jan 2026")


def test_same_time_level_ups_and_paint(qtbot):
    w = show(qtbot, history([(3, 2), (3, 3)]))
    assert [x for x, _ in w.plot.steps()] == [0, 0]
    assert not w.grab().isNull()
