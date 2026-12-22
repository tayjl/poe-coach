from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from poecoach.core.skillspage import GemRow, SkillChange, SkillRow
from poecoach.ui import skilllist
from poecoach.ui.skilllist import ChangeButton, SkillList, gem_pip
from poecoach.ui.theme import BONE_2, BONE_3, IRON, WARN


@pytest.mark.parametrize(
    ("gem", "guide_only", "kind", "colour", "name"),
    [
        (GemRow("Heft", "match"), False, "full", BONE_2, "Heft, in use"),
        (GemRow("Heft", "missing"), False, "hollow", WARN, "Heft, to add"),
        (GemRow("Heft II", "upgrade", replaces="Heft I"), False, "half", WARN, "Heft II, lower"),
        (GemRow("Heft", "extra"), False, "extra", BONE_3, "Heft, not in the guide"),
        (GemRow("Heft", None), False, "full", BONE_2, "Heft, in use"),
        (GemRow("Heft", None), True, "hollow", IRON, "Heft, in the guide"),
    ],
)
def test_every_pip_state_renders(qtbot, gem, guide_only, kind, colour, name):
    pip = gem_pip(gem, guide_only)
    qtbot.addWidget(pip)
    assert (pip.kind, pip.colour) == (kind, colour)
    assert pip.accessibleName().startswith(name)
    assert pip.toolTip().startswith(gem.name)
    if gem.replaces:
        assert "Replaces Heft I" in pip.toolTip()
    image = pip.grab().toImage()
    ground = image.pixelColor(0, 0)
    assert any(
        image.pixelColor(x, y) != ground
        for x in range(image.width())
        for y in range(image.height())
    )


def test_mark_sizes(qtbot):
    assert skilllist._KINDS == {"full": 10, "extra": 10, "hollow": 12, "half": 12}


@pytest.mark.parametrize(("compact", "height"), [(False, 36), (True, 30)])
def test_row_heights(qtbot, compact, height):
    rows = SkillList()
    qtbot.addWidget(rows)
    rows.set_compact(compact)
    rows.set_rows([SkillRow("A", "match", main=True), SkillRow("B", "match")], False, True)
    rows.resize(560, 500)
    rows.show()
    QApplication.processEvents()
    assert [r.height() for r in rows.rows] == [height, height]


def test_an_eighth_support_becomes_a_count(qtbot):
    rows = SkillList()
    qtbot.addWidget(rows)
    gems = tuple(GemRow(f"Gem{i}", "match") for i in range(9))
    rows.set_rows([SkillRow("A", "match", gems)], False, True)
    row = rows.rows[0]
    assert len(row.pips) == 7 and row.more.text() == "+2"
    assert row.more.toolTip() == "Gem7\nGem8"
    assert len(row.chips) == 9  # the open row names them all


def test_quality_sits_outside_the_grid(qtbot):
    rows = SkillList()
    qtbot.addWidget(rows)
    rows.set_rows([SkillRow("A", "match", (GemRow("Heft", "match"),), quality=20)], False, True)
    row = rows.rows[0]
    assert row.quality.text() == "20% quality"
    assert row.grid.indexOf(row.quality) == -1


def test_change_button(qtbot):
    button = ChangeButton()
    qtbot.addWidget(button)
    button.set_change(SkillChange("upgrade_support", "Slam", "Heft II", replaces="Heft I"))
    assert button.pip.kind == "half" and "Replaces Heft I" in button.toolTip()
    button.set_change(SkillChange("add_skill", "Herald", "Herald"))
    assert button.pip.kind == "hollow"
    assert button.accessibleName() == "Herald, to add, New skill"
    assert button.height() == 48
    button.set_compact(True)
    assert button.height() == 42


@pytest.mark.parametrize(
    ("hidden", "extra", "tone", "tip"),
    [
        (GemRow("Heft", "match"), {}, "text2", "Heft"),
        (GemRow("Heft", "missing"), {}, "warn", "Heft, to add"),
        (GemRow("Heft II", "upgrade", replaces="Heft I"), {}, "warn", "Heft II, lower rank in use"),
        (GemRow("Heft", "missing"), {"enabled": False}, "text2", "Heft"),
        (GemRow("Heft", "missing"), {"from_level": 40}, "text2", "Heft"),
    ],
)
def test_the_count_is_amber_only_when_it_hides_a_change(qtbot, hidden, extra, tone, tip):
    rows = SkillList()
    qtbot.addWidget(rows)
    shown = tuple(GemRow(f"Gem{i}", "match") for i in range(7))
    state = "partial" if tone == "warn" else "match"
    rows.set_rows([SkillRow("A", state, (*shown, hidden), **extra)], False, True, level=20)
    more = rows.rows[0].more
    assert (more.property("tone"), more.toolTip()) == (tone, tip)
