"""The Next rail (redesign spec 3.4)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor

from poecoach.core.services import NextStep
from poecoach.ui.rail import NextRail, pip_rects
from poecoach.ui.theme import EMBER, load_fonts

STEPS = [
    NextStep(kind="attribute", count="2", label="dex short", target="stat:dex", tooltip="Dex"),
    NextStep(kind="quests", count="3", label="rewards left", target="tab:progress", tooltip="Q"),
    NextStep(kind="unread", count="2", label="slots unread", target="slot:Gloves", tooltip="U"),
]


@pytest.fixture
def rail(qtbot):
    load_fonts()
    widget = NextRail()
    qtbot.addWidget(widget)
    return widget


def _shown(rail, width):
    rail.resize(width, rail.height())
    rail.show()
    return [b for b in rail.buttons if not b.isHidden()]


def test_no_steps_hides_the_rail(rail):
    rail.set_steps(STEPS)
    rail.set_steps([])
    assert rail.isHidden()


@pytest.mark.parametrize(
    ("compact", "width", "w", "h"), [(False, 788, 237, 64), (True, 584, 169, 56)]
)
def test_buttons_are_equal_thirds_whatever_the_count(rail, compact, width, w, h):
    rail.set_compact(compact)
    for count in (3, 1):
        rail.set_steps(STEPS[:count])
        shown = _shown(rail, width)
        assert len(shown) == count
        for button in shown:
            assert abs(button.width() - w) <= 1 and button.height() == h
    assert rail.buttons[0].well().width() == (34 if compact else 40)


def test_names_tooltips_and_keyboard_go(rail, qtbot):
    rail.set_steps(STEPS)
    _shown(rail, 788)
    got: list[str] = []
    rail.go.connect(got.append)
    for button, step in zip(rail.buttons, STEPS, strict=True):
        assert button.accessibleName() == f"{step.count} {step.label}"
        assert button.toolTip() == step.tooltip
        assert button.focusPolicy() == Qt.FocusPolicy.StrongFocus
    qtbot.keyClick(rail.buttons[0], Qt.Key.Key_Return)
    qtbot.keyClick(rail.buttons[1], Qt.Key.Key_Space)
    qtbot.mouseClick(rail.buttons[2], Qt.MouseButton.LeftButton)
    assert got == ["stat:dex", "tab:progress", "slot:Gloves"]


def test_arrow_turns_ember_on_hover(rail):
    rail.set_steps(STEPS)
    button = _shown(rail, 788)[0]

    def arrow() -> str:
        image = button.grab().toImage()
        return image.pixelColor(button.width() - 16, button.height() // 2).name()

    assert arrow() != QColor(EMBER).name()
    button.hovered = True
    assert arrow() == QColor(EMBER).name()


@pytest.mark.parametrize(("count", "rows"), [(1, [1]), (3, [3]), (4, [3, 1]), (12, [3, 3, 3])])
def test_pips_are_three_per_row_and_centred(count, rows):
    well = QRectF(0, 0, 34, 34)
    rects = pip_rects(count, well)
    ys = sorted({r.y() for r in rects})
    assert [sum(r.y() == y for r in rects) for y in ys] == rows
    for y in ys:
        row = [r for r in rects if r.y() == y]
        assert abs((row[0].left() + row[-1].right()) / 2 - well.center().x()) <= 0.5
    assert all(r.width() == 8 and well.contains(r) for r in rects)
