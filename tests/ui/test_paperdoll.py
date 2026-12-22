"""S5b: the paper doll as a standalone widget (nothing in CharacterView uses it yet)."""

from __future__ import annotations

import itertools
import os
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QEnterEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from words import visible_words

from poecoach.core.models import SlotView
from poecoach.ui.paperdoll import (
    PAPERDOLL,
    PaperDoll,
    doll_scale,
    doll_size,
    slot_rect,
)
from poecoach.ui.theme import (
    BLOCK_TOP,
    BONE,
    GOOD,
    I_MAGIC,
    I_NORMAL,
    I_RARE,
    I_UNIQUE,
    IRON,
    IRON_DIM,
    MOLTEN,
    PIT,
)

TRAY_1180 = QSize(760, 640)  # the tray beside the stats column at a 1180x760 window (about)
TRAY_960 = QSize(560, 450)


def gear(titan_slots, set_two: bool = False) -> dict[str, SlotView]:
    views = {v.slot: v for v in titan_slots}
    if set_two:  # a two-handed staff on the swap set; its off hand stays empty
        views["Weapon 1 Swap"] = replace(views["Weapon 1"], slot="Weapon 1 Swap", weapon_set=2)
    return views


MARKERS = {  # one good, one warn, one partial (no pip)
    "Helmet": ("good", "matches your guide"),
    "Boots": ("warn", "guide wants Wanderlust now"),
    "Gloves": ("text2", "1 of 3 guide mods"),
}


def make(qtbot, titan_slots, size: QSize = TRAY_1180, **kw) -> PaperDoll:
    doll = PaperDoll()
    qtbot.addWidget(doll)
    doll.resize(size)
    doll.set_gear(gear(titan_slots, **kw), 2 if kw.get("set_two") else 1, MARKERS)
    doll.show()
    QApplication.processEvents()
    return doll


def px(doll: PaperDoll, cell, x: int, y: int) -> QColor:
    return doll.grab().toImage().pixelColor(cell.x() + x, cell.y() + y)


def close(a: QColor, b: str, tol: int = 2) -> bool:
    c = QColor(b)
    return all(abs(x - y) <= tol for x, y in zip(a.getRgb()[:3], c.getRgb()[:3], strict=True))


# -- geometry ------------------------------------------------------------------------------


@pytest.mark.parametrize("tray", [TRAY_1180, TRAY_960])
def test_cells_never_touch_and_stay_inside_the_tray(qtbot, titan_slots, tray):
    doll = make(qtbot, titan_slots, tray)
    rects = {p: c.geometry() for p, c in doll.cells.items()}
    assert all(doll.rect().contains(r) for r in rects.values())
    gaps = []
    for (_, a), (_, b) in itertools.combinations(rects.items(), 2):
        dx = max(b.left() - a.right() - 1, a.left() - b.right() - 1)
        dy = max(b.top() - a.bottom() - 1, a.top() - b.bottom() - 1)
        assert not a.intersects(b)
        gaps.append(max(dx, dy))
    assert min(gaps) >= 8
    for p, r in rects.items():  # a focus ring (rect grown by 4) never reaches a neighbour
        assert not any(r.adjusted(-4, -4, 4, 4).intersects(o) for q, o in rects.items() if q != p)


def test_cell_is_66_px_at_the_big_tray_and_charms_clear_each_other(qtbot, titan_slots):
    doll = make(qtbot, titan_slots, TRAY_1180)
    assert doll_scale(TRAY_1180) * 78 == pytest.approx(66, abs=0.5)
    assert doll.cells["Ring 1"].width() == 66
    c1, c2 = doll.cells["Charm 1"].geometry(), doll.cells["Charm 2"].geometry()
    assert c2.left() - c1.right() - 1 >= 14


def test_slot_rect_rounds_edges_so_neighbours_share_no_pixel():
    s = 0.7
    for a, b in itertools.combinations(PAPERDOLL, 2):
        assert not slot_rect(a, s).intersects(slot_rect(b, s))
    assert doll_size(1.0) == QSize(768, 676)
    assert slot_rect("Helmet", 1.0, QPoint(10, 20)) == QRect(316, 20, 156, 156)


def test_the_doll_is_centred_in_its_tray(qtbot, titan_slots):
    doll = make(qtbot, titan_slots, QSize(900, 700))
    left = min(c.x() for c in doll.cells.values())
    right = 900 - max(c.geometry().right() + 1 for c in doll.cells.values())
    assert abs(left - right) <= 1


# -- words, pips, names --------------------------------------------------------------------


def test_no_words_at_rest_and_none_while_awaiting(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    assert visible_words(doll) == []
    doll.set_awaiting({"Boots"})  # "Copy now" is painted, never a label
    assert visible_words(doll) == []


def test_pips_are_exactly_the_good_and_warn_markers(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    pips = {p: c.pip for p, c in doll.cells.items() if c.pip}
    assert pips == {"Helmet": "good", "Boots": "warn"}  # Gloves is partial: no pip
    assert doll.pips() == 2
    helmet = doll.cells["Helmet"]
    box = QRect(4, helmet.height() - 4 - 17, 17, 17)
    assert close(px(doll, helmet, box.left() + 1, box.top() + 1), BLOCK_TOP)  # the pip square
    img = doll.grab().toImage()
    tick = sum(
        close(img.pixelColor(helmet.x() + x, helmet.y() + y), GOOD, 40)
        for x in range(box.left(), box.right() + 1)
        for y in range(box.top(), box.bottom() + 1)
    )
    assert tick > 20  # the tick is drawn in GOOD
    gloves = doll.cells["Gloves"]  # partial: no pip square
    assert not close(px(doll, gloves, 6, gloves.height() - 6), BLOCK_TOP, 1)


def test_accessible_names(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    names = {p: c.accessibleName() for p, c in doll.cells.items()}
    assert names["Body Armour"].startswith("Body Armour: ")
    assert "Rare " in names["Body Armour"] and "From PoB" in names["Body Armour"]
    assert names["Helmet"].endswith("matches your guide")
    assert names["Boots"].endswith("guide wants Wanderlust now")
    assert names["Flask 1"] == "Flask 1: not known yet, Unknown, copy it now"
    doll.set_gear({**gear(titan_slots), "Belt": SlotView("Belt", "Belt", source="pob")})
    assert doll.cells["Belt"].accessibleName() == "Belt: empty"


def test_two_handed_main_hand_makes_a_ghost_off_hand(qtbot, titan_slots):
    doll = make(qtbot, titan_slots, set_two=True)
    off = doll.cells["Weapon 2"]
    main = doll.cells["Weapon 1"]
    assert main.slot == "Weapon 1 Swap" and off.slot == "Weapon 2 Swap" and off.ghost
    name = main.view.name
    assert off.accessibleName() == f"Weapon 2 (Set 2): taken by {name} (two-handed)"
    assert main.accessibleName().startswith(f"Weapon 1 (Set 2): {name}")
    assert off.pip is None


def test_unknown_and_empty_slots_are_told_apart(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    flask = doll.cells["Flask 1"]
    assert flask.unknown and not flask.known
    # the unknown "?" sits bottom-right: BONE_3 pixels exist there, none in the middle-left
    img = doll.grab().toImage()
    q = round(min(flask.width(), flask.height()) * 0.4)
    region = [
        img.pixelColor(flask.x() + x, flask.y() + y)
        for x in range(flask.width() - q - 4, flask.width() - 4)
        for y in range(flask.height() - q - 4, flask.height() - 4)
    ]
    assert any(close(c, "#978D80", 6) for c in region)


# -- pixels --------------------------------------------------------------------------------


def test_empty_frame_pixel_is_iron(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    belt = SlotView("Belt", "Belt", source="pob")  # known empty: the whole cell steps back
    doll.set_gear({**gear(titan_slots), "Belt": belt})
    QApplication.processEvents()
    cell = doll.cells["Belt"]
    assert close(px(doll, cell, 0, cell.height() // 2), IRON_DIM)
    assert close(px(doll, cell, cell.width() // 2, 0), IRON_DIM)


def inked(img, cell, inset: int) -> int:
    """Pixels between the frame (4 px with its second line) and `inset` that are not the well."""
    return sum(
        not close(img.pixelColor(cell.x() + x, cell.y() + y), PIT, 4)
        for x in range(4, cell.width() - 4)
        for y in range(4, cell.height() - 4)
        if min(x, y, cell.width() - 1 - x, cell.height() - 1 - y) < inset
    )


def test_frames_are_dim_at_rest_and_gear_keeps_off_them(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    cell = doll.cells["Belt"]
    ink = {"Normal": I_NORMAL, "Magic": I_MAGIC, "Rare": I_RARE, "Unique": I_UNIQUE}
    assert close(px(doll, cell, cell.width() // 2, 0), ink[cell.rarity])
    assert inked(doll.grab().toImage(), cell, 6) == 0


def test_without_a_pair_the_gear_shape_shows(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    doll.set_gear({})
    doll.setEnabled(False)
    cell = doll.cells["Body Armour"]
    img = doll.grab().toImage()
    drawn = sum(
        close(img.pixelColor(cell.x() + x, cell.y() + y), IRON_DIM, 3)
        for x in range(8, cell.width() - 8)
        for y in range(8, cell.height() - 8)
    )
    assert drawn > cell.width() * cell.height() // 10


def test_unknown_frame_has_dash_runs_of_four(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    cell = doll.cells["Flask 1"]
    img = doll.grab().toImage()
    row = [close(img.pixelColor(cell.x() + x, cell.y()), IRON) for x in range(cell.width())]
    runs = [len(list(g)) for on, g in itertools.groupby(row) if on]
    assert runs[:3] == [4, 4, 4]


def test_pinned_cell_wears_a_bone_nail(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    cell = doll.cells["Ring 1"]
    assert not close(px(doll, cell, cell.width() - 8, 8), BONE)
    QTest.mouseClick(cell, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    r = cell.width()
    for x, y in (
        (r - 11, 5),
        (r - 6, 5),
        (r - 11, 10),
        (r - 6, 10),
    ):  # right-11..right-5, top+5..+11
        assert close(px(doll, cell, x, y), BONE), (x, y)
    assert not close(px(doll, cell, r - 13, 3), BONE)


# -- focus ring ----------------------------------------------------------------------------


def test_mouse_focus_draws_no_ring_but_tab_focus_does(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    cell = doll.cells["Helmet"]
    cell.setFocus(Qt.FocusReason.MouseFocusReason)
    QApplication.processEvents()
    assert not cell.focus_visible
    assert not close(px(doll, cell, 2, cell.height() // 2), MOLTEN)
    cell.clearFocus()
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    QApplication.processEvents()
    assert cell.focus_visible
    # ring: 2 px at 2 px in (x = 2..3)
    assert close(px(doll, cell, 2, cell.height() // 2), MOLTEN)
    assert close(px(doll, cell, 3, cell.height() // 2), MOLTEN)


# -- keyboard ------------------------------------------------------------------------------


def test_one_tab_stop_that_follows_focus(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    strong = [p for p, c in doll.cells.items() if c.focusPolicy() == Qt.FocusPolicy.StrongFocus]
    assert strong == ["Weapon 1"]
    doll.cells["Belt"].setFocus(Qt.FocusReason.TabFocusReason)
    strong = [p for p, c in doll.cells.items() if c.focusPolicy() == Qt.FocusPolicy.StrongFocus]
    assert strong == ["Belt"]


def test_arrows_home_end(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    belt = doll.cells["Belt"]
    belt.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(belt, Qt.Key.Key_Right)
    assert doll.cells["Boots"].hasFocus()
    QTest.keyClick(doll.cells["Boots"], Qt.Key.Key_Left)
    assert belt.hasFocus()
    QTest.keyClick(belt, Qt.Key.Key_Home)
    assert doll.cells["Weapon 1"].hasFocus()
    QTest.keyClick(doll.cells["Weapon 1"], Qt.Key.Key_End)
    assert doll.cells["Charm 2"].hasFocus()
    assert doll.cells["Charm 2"].focus_visible


def test_x_swaps_the_weapon_set(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    doll.weapon_set_changed.connect(lambda n: doll.set_gear(gear(titan_slots), n))  # the page's job
    doll.cells["Helmet"].setFocus(Qt.FocusReason.TabFocusReason)
    with qtbot.waitSignal(doll.weapon_set_changed) as sig:
        QTest.keyClick(doll.cells["Helmet"], Qt.Key.Key_X)
    assert sig.args == [2] and doll.weapon_set == 2
    assert doll.cells["Weapon 1"].slot == "Weapon 1 Swap"


def test_enter_pins_and_a_second_press_unpins(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    cell = doll.cells["Amulet"]
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    with qtbot.waitSignal(doll.selected) as sig:
        QTest.keyClick(cell, Qt.Key.Key_Return)
    assert sig.args == [cell] and doll.pinned() is cell
    doll.cells["Ring 2"].click()
    assert doll.pinned() is doll.cells["Ring 2"] and not cell.isChecked()
    with qtbot.waitSignal(doll.selected) as sig:
        doll.cells["Ring 2"].click()
    assert sig.args == [None] and doll.pinned() is None


# -- hover signal (S5c's ItemTip listens to PaperDoll.hovered) ------------------------------


def test_hovered_fires_on_enter_and_leave_and_on_keyboard_focus(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    cell = doll.cells["Helmet"]
    seen: list = []
    doll.hovered.connect(seen.append)
    pos = QPointF(5, 5)
    QApplication.sendEvent(cell, QEnterEvent(pos, pos, pos))
    assert seen == [cell] and cell.lit
    QApplication.sendEvent(cell, QEvent(QEvent.Type.Leave))
    assert seen == [cell, None] and not cell.lit
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    assert seen[-1] is cell
    cell.clearFocus()
    assert seen[-1] is None


def test_leaving_a_hovered_cell_returns_the_glance_to_the_focused_one(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    focused, other = doll.cells["Helmet"], doll.cells["Belt"]
    focused.setFocus(Qt.FocusReason.TabFocusReason)
    seen: list = []
    doll.hovered.connect(seen.append)
    pos = QPointF(5, 5)
    QApplication.sendEvent(other, QEnterEvent(pos, pos, pos))
    assert seen[-1] is other
    QApplication.sendEvent(other, QEvent(QEvent.Type.Leave))
    assert seen[-1] is focused  # the tip does not stay on the cell the mouse left


def test_awaiting_follows_the_pob_slot_when_the_set_swaps(qtbot, titan_slots):
    doll = make(qtbot, titan_slots)
    doll.set_awaiting({"Weapon 1 Swap"})
    doll.weapon_set_changed.connect(lambda n: doll.set_gear(gear(titan_slots), n))
    assert not doll.cells["Weapon 1"].awaiting
    doll.cells["Helmet"].setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(doll.cells["Helmet"], Qt.Key.Key_X)
    assert doll.cells["Weapon 1"].slot == "Weapon 1 Swap" and doll.cells["Weapon 1"].awaiting


# -- shots (evidence harness) ---------------------------------------------------------------

SHOTS = os.environ.get("POECOACH_SHOTS")


@pytest.mark.skipif(not SHOTS, reason="set POECOACH_SHOTS to an output folder")
@pytest.mark.parametrize("set_two", [False, True])
def test_shot(qtbot, titan_slots, set_two):
    doll = make(qtbot, titan_slots, set_two=set_two)
    out = Path(SHOTS)
    out.mkdir(parents=True, exist_ok=True)
    assert doll.grab().save(str(out / f"doll-set{2 if set_two else 1}-1180x760.png"))
    if not set_two:
        doll.cells["Body Armour"].click()
        doll.cells["Boots"].setFocus(Qt.FocusReason.TabFocusReason)
        doll.set_awaiting({"Flask 1"})
        QApplication.processEvents()
        assert doll.grab().save(str(out / "doll-pinned-focus-capture-1180x760.png"))


def test_the_amulet_stone_stays_clear_of_its_bottom_frame(qtbot, titan_slots):
    doll = make(qtbot, titan_slots, TRAY_1180)
    cell = doll.cells["Amulet"]
    img = cell.grab().toImage()
    w, h = img.width(), img.height()
    for y in range(h - 7, h - 4):  # just above the inner frame line
        assert {img.pixelColor(x, y).name() for x in range(w // 4, 3 * w // 4)} == {
            QColor(PIT).name()
        }
