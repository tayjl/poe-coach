"""Pinning the item tip moves nothing already shown, and no missing guide mod is cut off."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QThreadPool
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QPushButton, QWidget
from test_simplicity import _reset_qss, page  # noqa: F401

from poecoach.core.services import SlotView, item_glance
from poecoach.ui.itemtip import _Pips, _Rule

MISSING = (
    "11% increased Attack Speed",
    "Adds 12 to 24 Lightning Damage to Attacks",
    "+35% to Cold Resistance",
)  # real data gives at most three (guide/lines.py)
FIVE = (*MISSING, "+120 to maximum Life", "+2 to Level of all Melee Skills")
ODD = "3.1 Life Regeneration per second"  # no short form


def guided(titan_slots, **change):
    return [replace(s, mods_hit=(), mods_missing=MISSING, **change) for s in titan_slots]


def sized(qtbot, slots, size):
    view = page(qtbot, slots, size=size)
    QApplication.processEvents()
    return view


def parts(tip) -> list[tuple]:
    """(kind, text, global rect) of every part of the tip on screen."""
    out = []
    for kind in (QLabel, QAbstractButton, _Rule, _Pips):
        for w in tip.findChildren(kind):
            if w.isVisible():
                text = w.text() if isinstance(w, QLabel | QAbstractButton) else ""
                out.append((kind.__name__, text, QRect(w.mapToGlobal(QPoint(0, 0)), w.size())))
    return out


def hover_then_pin(view, cell):
    view.doll.unpin()
    view.tip.game_button.setChecked(False)
    view.tip.show_cell(cell, pinned=False)
    QApplication.processEvents()
    before = parts(view.tip), view.tip.mapToGlobal(QPoint(0, 0)), view.tip.width()
    cell.click()
    QApplication.processEvents()
    return before


def assert_kept(before, tip, where):
    shown, corner, width = before
    after = parts(tip)
    assert tip.mapToGlobal(QPoint(0, 0)) == corner and tip.width() == width, where
    for part in shown:
        # "+N more" is the one thing that goes: pinning unfolds it in place
        if part[1].startswith("+") and part[1].endswith(" more"):
            continue
        assert part in after, (where, part, after)


def assert_whole(tip, where):
    """No visible label is cut: not shortened, not squeezed below its text."""
    for lab in tip.findChildren(QLabel):
        if not lab.isVisible():
            continue
        assert "…" not in lab.text(), (where, lab.text())
        if lab.wordWrap():
            assert lab.height() >= lab.heightForWidth(lab.width()), (where, lab.text())
            longest = max(lab.text().split(), key=len, default="")
            need = lab.fontMetrics().horizontalAdvance(longest)
        else:
            need = lab.sizeHint().width()
        assert lab.width() >= need, (where, lab.text(), lab.width(), need)


def variants(titan_slots):
    """Rare, unique (with and without a guide marker), magic, normal, flask; the rest empty."""
    gear = guided(titan_slots)
    rarity = {"Helmet": "Magic", "Boots": "Normal", "Amulet": "Unique"}
    gear = [replace(s, rarity=rarity.get(s.slot, s.rarity)) for s in gear]
    flask = SlotView(
        "Flask 1",
        "Flask 1",
        name="Ultimate Life Flask",
        rarity="Magic",
        source="captured",
        item_text="Item Class: Life Flasks\nRarity: Magic\nUltimate Life Flask\n--------\n"
        "25% increased Life Recovery from Flasks used when on low life\n40% more Charges",
    )
    return [*gear, flask, SlotView("Flask 2", "Flask 2", source="pob")]


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_pinning_moves_nothing_and_cuts_nothing(qtbot, titan_slots, size):
    view = sized(qtbot, variants(titan_slots), size)
    tip = view.tip
    for pos, cell in view.doll.cells.items():
        before = hover_then_pin(view, cell)
        assert_kept(before, tip, (pos, size))
        assert_whole(tip, (pos, size))
        assert tip.close_button.size() == QSize(28, 28), pos
        assert view.doll.rect().contains(tip.geometry()), (pos, size)
        centre = tip.name.mapTo(tip, tip.name.rect().center()).x()
        assert abs(centre - tip.rect().center().x()) <= 1, (pos, size)
        assert not tip.name.geometry().intersects(tip.close_button.geometry()), (pos, size)
        assert not tip.geometry().intersects(cell.geometry()), (pos, size)
        pinned = parts(tip), tip.mapToGlobal(QPoint(0, 0)), tip.width()
        if tip.game_button.isVisible():
            tip.game_button.click()
            QApplication.processEvents()
            assert_kept(pinned, tip, (pos, size, "text open"))
            assert not tip.geometry().intersects(cell.geometry()), (pos, size)
            assert view.doll.rect().contains(tip.geometry()), (pos, size)
            tip.game_button.click()
            QApplication.processEvents()
            assert_kept(pinned, tip, (pos, size, "text shut"))


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_unique_with_a_guide_marker_keeps_its_place(qtbot, titan_slots, size):
    view = sized(qtbot, variants(titan_slots), size)
    real = view.tip._context
    view.tip._context = lambda sv: replace(
        real(sv), short="✓ Guide item", sentence="✓ Guide target: Greentusk", tone="good"
    )
    for pos, cell in view.doll.cells.items():
        if not cell.known:
            continue
        assert_kept(hover_then_pin(view, cell), view.tip, (pos, size))
        assert_whole(view.tip, (pos, size))


def shown_labels(tip) -> list[QLabel]:
    """Visible labels, top to bottom."""
    labels = [lab for lab in tip.findChildren(QLabel) if lab.isVisible()]
    return sorted(labels, key=lambda w: w.mapTo(tip, QPoint(0, 0)).toTuple()[::-1])


def test_missing_mods_are_a_count_and_short_chips_with_the_full_text_kept(qtbot, titan_slots):
    view = sized(qtbot, [replace(s, mods_missing=FIVE) for s in titan_slots], (1180, 760))
    hover_then_pin(view, view.doll.cells["Gloves"])
    texts = [lab.text() for lab in shown_labels(view.tip)]
    assert "Missing 5" in texts and "Missing" not in texts and "+2 more" not in texts
    after = texts[texts.index("Missing 5") + 1 :]
    assert after[:6] == ["+11%", "atk speed", "+12\u201324", "lightning dmg", "+35%", "cold"]
    assert not any(m in texts for m in MISSING)
    block = next(w for w in view.tip.findChildren(QWidget) if w.accessibleName() == "Missing 5")
    assert block.toolTip() == block.accessibleDescription() == "\n".join(FIVE)
    # nothing inside the block hides that tooltip with its own
    assert not any(w.toolTip() for w in block.findChildren(QWidget))
    assert more_button(view.tip).text() == "All 5"


def test_a_missing_mod_without_a_short_form_keeps_its_words(qtbot, titan_slots):
    odd = ("3.1 Life Regeneration per second", "+120 to maximum Life")
    view = sized(qtbot, [replace(s, mods_missing=odd) for s in titan_slots], (1180, 760))
    hover_then_pin(view, view.doll.cells["Gloves"])
    texts = [lab.text() for lab in shown_labels(view.tip)]
    assert "Missing 2" in texts and odd[0] in texts and "+120" in texts


def test_item_lines_come_before_missing_and_bonded_is_in_the_game_text(qtbot, titan_slots):
    view = sized(qtbot, guided(titan_slots), (960, 640))
    cell = view.doll.cells["Body Armour"]
    g = item_glance(cell.view)
    assert g.other
    hover_then_pin(view, cell)
    texts = [lab.text() for lab in shown_labels(view.tip)]
    at = texts.index("Missing 3")
    assert all(texts.index(line) < at for line in g.other)
    cell = view.doll.cells["Helmet"]
    bonded = item_glance(cell.view).bonded
    hover_then_pin(view, cell)
    assert bonded and not any(lab.text() in bonded for lab in shown_labels(view.tip))
    view.tip.game_button.click()
    assert all(line in view.tip.well.toPlainText() for line in bonded)


def test_from_pob_is_in_the_tooltip_not_on_the_meta_line(qtbot, titan_slots):
    view = sized(qtbot, titan_slots, (1180, 760))
    cell = view.doll.cells["Body Armour"]
    hover_then_pin(view, cell)
    assert "From PoB" not in view.tip.meta.text()
    assert view.tip.meta.toolTip() == "From PoB"
    assert view.tip.name.toolTip() == f"{cell.view.name}\nFrom PoB"
    assert view.tip.name.accessibleDescription() == "From PoB"


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_pinned_body_armour_neither_scrolls_nor_cuts(qtbot, titan_slots, size):
    view = sized(qtbot, variants(titan_slots), size)
    before = hover_then_pin(view, view.doll.cells["Body Armour"])
    assert_kept(before, view.tip, size)
    assert_whole(view.tip, size)
    assert view.tip.extra.verticalScrollBar().maximum() == 0
    texts = [lab.text() for lab in shown_labels(view.tip)]
    assert "Missing 3" in texts and "atk speed" in texts
    block = next(w for w in view.tip.findChildren(QWidget) if w.accessibleName() == "Missing 3")
    assert block.toolTip() == "\n".join(MISSING)


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_very_tall_details_scroll_instead_of_moving_the_glance(qtbot, titan_slots, size):
    long = tuple(f"{n}% increased damage with a very long qualifying clause" * 3 for n in (1, 2, 3))
    slots = [replace(s, mods_missing=long) for s in titan_slots]
    view = sized(qtbot, slots, size)
    for pos, cell in view.doll.cells.items():
        if not cell.known:
            continue
        assert_kept(hover_then_pin(view, cell), view.tip, (pos, size))
        assert view.doll.rect().contains(view.tip.geometry()), (pos, size)
        assert not view.tip.geometry().intersects(cell.geometry()), (pos, size)
        if view.tip.extra.verticalScrollBar().maximum():
            assert view.tip.extra.focusPolicy() == Qt.FocusPolicy.StrongFocus


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_two_handed_ghost_and_unknown_slots_keep_their_place(qtbot, titan_slots, size):
    view = sized(qtbot, [s for s in titan_slots if s.slot != "Weapon 2"], size)
    ghosts = [c for c in view.doll.cells.values() if c.ghost]
    unknown = [c for c in view.doll.cells.values() if c.unknown]
    assert ghosts and unknown
    for cell in (*ghosts, *unknown):
        assert_kept(hover_then_pin(view, cell), view.tip, (cell.position, size))
        assert_whole(view.tip, (cell.position, size))


def more_button(tip) -> QPushButton:
    return next(b for b in tip.findChildren(QPushButton) if b.objectName() == "moremissing")


def missing_rows(tip) -> list[QWidget]:
    """The missing mods on screen, one widget each, top to bottom."""
    return [
        w for w in tip.findChildren(QWidget) if w.objectName() == "missingmod" and w.isVisible()
    ]


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
@pytest.mark.parametrize(
    "missing",
    [MISSING, (ODD, *MISSING[:2]), (MISSING[0], ODD, MISSING[2]), FIVE],
    ids=["short", "odd-first", "odd-second", "five"],
)
def test_missing_mods_drop_by_rank_and_the_rest_are_counted(qtbot, titan_slots, size, missing):
    view = sized(qtbot, [replace(s, mods_hit=(), mods_missing=missing) for s in titan_slots], size)
    tip = view.tip
    for pos in ("Body Armour", "Helmet", "Belt"):
        where = (pos, size)
        assert_kept(hover_then_pin(view, view.doll.cells[pos]), tip, where)
        rows = missing_rows(tip)
        names = [w.accessibleName() for w in rows]
        assert names and names[0] == (missing[0] if missing[0] == ODD else "+11% attack speed"), (
            where,
            names,
        )
        ys = [w.mapTo(tip, QPoint(0, 0)).y() for w in rows]
        assert ys == sorted(ys), where
        if missing[1] == ODD and len(names) > 1:
            assert names[1] == ODD, (where, names)
        button = more_button(tip)
        hidden = len(missing) - len(rows)
        assert button.isVisible() == bool(hidden), where
        if hidden:
            assert button.text() == f"All {len(missing)}", where
            assert button.accessibleName() == f"Show all {len(missing)} missing mods", where
        assert tip.extra.verticalScrollBar().maximum() == 0, where
        assert_whole(tip, where)


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_the_more_button_takes_no_room(qtbot, titan_slots, size):
    view = sized(qtbot, [replace(s, mods_missing=FIVE) for s in titan_slots], size)
    hover_then_pin(view, view.doll.cells["Body Armour"])
    tip, button = view.tip, more_button(view.tip)
    title = next(lab for lab in shown_labels(tip) if lab.text() == "Missing 5")
    before = parts(tip), tip.size(), tip.extra.height()
    assert button.height() == title.height()
    assert button.geometry().right() == button.parentWidget().width() - 1
    button.hide()
    QApplication.processEvents()
    assert (tip.size(), tip.extra.height()) == before[1:]
    assert all(p in before[0] for p in parts(tip))


@pytest.mark.parametrize(
    "how", [Qt.Key.Key_Return, Qt.Key.Key_Space, None], ids=["enter", "space", "click"]
)
def test_more_opens_the_full_list_and_escape_closes_it_before_the_box(qtbot, titan_slots, how):
    view = sized(qtbot, [replace(s, mods_missing=FIVE) for s in titan_slots], (960, 640))
    win = view.window()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow)
    cell = view.doll.cells["Body Armour"]
    hover_then_pin(view, cell)
    tip, button = view.tip, more_button(view.tip)
    assert button.accessibleName() == "Show all 5 missing mods"
    tip.close_button.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(tip.close_button, Qt.Key.Key_Tab)
    assert win.focusWidget() is button
    qtbot.keyClick(button, Qt.Key.Key_Tab)
    assert win.focusWidget() is tip.copy_button
    button.setFocus(Qt.FocusReason.TabFocusReason)
    before = parts(tip), tip.geometry()
    if how is None:
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    else:
        qtbot.keyClick(button, how)
    qtbot.waitUntil(lambda: QApplication.activePopupWidget() is not None)
    popup = QApplication.activePopupWidget()
    assert [lab.text() for lab in popup.findChildren(QLabel)] == list(FIVE)
    assert_whole(popup, "popup")
    assert all(p in parts(tip) for p in before[0]) and tip.geometry() == before[1]
    qtbot.keyClick(popup, Qt.Key.Key_Escape)
    qtbot.waitUntil(lambda: QApplication.activePopupWidget() is None)
    assert tip.pinned is cell and tip.isVisible()
    qtbot.keyClick(button, Qt.Key.Key_Escape)
    assert tip.pinned is None


def test_a_top_mod_too_long_for_the_space_is_elided_and_kept_in_full(qtbot, titan_slots):
    long = " ".join(["increased damage with a very long qualifying clause"] * 8)
    view = sized(
        qtbot, [replace(s, mods_missing=(long, *MISSING[:2])) for s in titan_slots], (960, 640)
    )
    tip = view.tip
    hover_then_pin(view, view.doll.cells["Body Armour"])
    (row,) = missing_rows(tip)
    assert row.text().endswith("\u2026") and len(row.text()) < len(long)
    assert row.toolTip() == row.accessibleName() == long
    assert row.height() >= row.heightForWidth(row.width())
    assert tip.extra.verticalScrollBar().maximum() == 0
    assert more_button(tip).text() == "All 3"


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_the_opened_list_stays_between_the_box_edges(qtbot, titan_slots, size):
    view = sized(qtbot, [replace(s, mods_missing=FIVE) for s in titan_slots], size)
    tip = view.tip
    for pos in ("Body Armour", "Helmet", "Belt"):
        hover_then_pin(view, view.doll.cells[pos])
        more_button(tip).click()
        popup = QApplication.activePopupWidget()
        left = tip.mapToGlobal(QPoint(0, 0)).x()
        assert left <= popup.x() and popup.x() + popup.width() <= left + tip.width(), (pos, size)
        window = view.window()
        inside = window.rect().translated(window.mapToGlobal(QPoint(0, 0)))
        assert inside.contains(popup.geometry()), (pos, size)
        assert_whole(popup, pos)
        popup.close()


EIGHT = "".join(
    f"\n{n}% increased effect of a made-up property while you are moving" for n in range(11, 19)
)


def long_unique(slots):
    """The amulet as a unique with eight extra lines: too much for the small window."""
    return [replace(s, item_text=s.item_text + EIGHT) if s.slot == "Amulet" else s for s in slots]


def test_a_long_unique_scrolls_with_a_visible_bar_and_a_whole_last_line(qtbot, titan_slots):
    view = sized(qtbot, long_unique(variants(titan_slots)), (960, 640))
    cell = view.doll.cells["Amulet"]
    assert cell.view.rarity.upper() == "UNIQUE"
    hover_then_pin(view, cell)
    area = view.tip.extra
    assert area.verticalScrollBar().maximum() and area.verticalScrollBar().isVisible()
    edge = area.viewport().height()
    for lab in area.widget().findChildren(QLabel):
        top = lab.mapTo(area.viewport(), QPoint(0, 0)).y()
        if lab.isVisible() and top < edge < top + lab.height():
            assert (edge - top) % lab.fontMetrics().lineSpacing() == 0, lab.text()


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_a_scroll_never_slices_a_line_at_the_bottom_edge(qtbot, titan_slots, size):
    view = sized(qtbot, guided(titan_slots), size)
    tip = view.tip
    from poecoach.ui import itemtip

    real = itemtip.item_glance

    def all_lines(sv):
        g = real(sv)
        lines = tuple(
            f"{n} unique line that wraps onto a second and a third line " * 2 for n in range(14)
        )
        return replace(g, other=lines)

    itemtip.item_glance = all_lines
    try:
        hover_then_pin(view, view.doll.cells["Body Armour"])
    finally:
        itemtip.item_glance = real
    area = tip.extra
    bar = area.verticalScrollBar()
    assert bar.maximum() and bar.isVisible()
    edge = area.viewport().height()
    for lab in area.widget().findChildren(QLabel):
        if not lab.isVisible():
            continue
        top = lab.mapTo(area.viewport(), QPoint(0, 0)).y()
        step = lab.fontMetrics().lineSpacing()
        if top < edge < top + lab.height():
            assert (edge - top) % step == 0, (lab.text(), top, edge, step)


# -- the item's own stats ---------------------------------------------------------------------

POB = {
    "level": 70,
    "weapon": {"TotalDPS": 610.2, "PhysicalMin": 288, "PhysicalMax": 534, "FireMin": 47,
               "FireMax": 92, "CritChance": 8.45, "AttackRate": 1.27},
    "armour": {"Armour": 1925, "EnergyShield": 410},
}  # fmt: skip


def with_values(view, values):
    def of(sv):
        if values is None:
            return None
        kind = "weapon" if sv.slot.startswith("Weapon") else "armour"
        return {"level": values["level"], kind: values[kind]}

    view._services.pob_item_values = of


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_stats_stay_put_on_pin_and_inside_the_doll(qtbot, titan_slots, size):
    view = sized(qtbot, variants(titan_slots), size)
    with_values(view, POB)
    tip = view.tip
    for pos, cell in view.doll.cells.items():
        assert_kept(hover_then_pin(view, cell), tip, (pos, size))
        assert_whole(tip, (pos, size))
        assert view.doll.rect().contains(tip.geometry()), (pos, size, tip.geometry())
        assert not tip.geometry().intersects(cell.geometry()), (pos, size)
        if tip.game_button.isVisible():
            tip.game_button.click()
            QApplication.processEvents()
            assert view.doll.rect().contains(tip.geometry()), (pos, size, "text open")


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
@pytest.mark.parametrize("pinned", [False, True], ids=["hover", "pinned"])
def test_late_pob_values_do_not_move_the_name(qtbot, titan_slots, size, pinned):
    view = sized(qtbot, variants(titan_slots), size)
    tip = view.tip
    for pos in ("Body Armour", "Weapon 1", "Helmet", "Boots"):
        cell = view.doll.cells[pos]
        with_values(view, None)
        view._computing = True  # a load is under way
        view.doll.unpin()
        tip.show_cell(cell, pinned=False)
        if pinned:
            cell.click()
        QApplication.processEvents()
        assert "Stats load with PoB" in [lab.text() for lab in shown_labels(tip)]
        corner, name = tip.mapToGlobal(QPoint(0, 0)), tip.name.mapToGlobal(QPoint(0, 0))
        with_values(view, POB)
        tip.values_landed()
        QApplication.processEvents()
        assert "Stats load with PoB" not in [lab.text() for lab in shown_labels(tip)]
        assert tip.mapToGlobal(QPoint(0, 0)) == corner, (pos, size)
        assert tip.name.mapToGlobal(QPoint(0, 0)) == name, (pos, size)
        assert view.doll.rect().contains(tip.geometry()), (pos, size, tip.geometry())
        assert not tip.geometry().intersects(cell.geometry()), (pos, size)
        if not pinned:
            assert_kept(hover_then_pin_again(view, cell), tip, (pos, size))


# 1040x700: narrowed tips that still fit two chips across
@pytest.mark.parametrize("size", [(1180, 760), (960, 640), (1040, 700)])
@pytest.mark.parametrize("pinned", [False, True], ids=["hover", "pinned"])
def test_late_pob_values_move_no_row(qtbot, titan_slots, size, pinned):
    """The room the numbers will take is held while PoB works them out, and the quality chip,
    known from the start, already sits where it will end up."""
    view = sized(qtbot, guided(titan_slots), size)
    tip = view.tip
    weapon = {"TotalDPS": 437, "PhysicalMin": 290, "PhysicalMax": 535, "CritChance": 5,
              "AttackRate": 1.06}  # fmt: skip
    for pos, values in (
        ("Weapon 1", {"weapon": weapon}),
        ("Weapon 2", {"armour": {"Armour": 950, "BlockChance": 26}}),  # a shield
        ("Helmet", {"armour": {"Armour": 268}}),
        ("Body Armour", {"armour": {"Armour": 1925}}),
        ("Gloves", {"armour": {"Armour": 107, "EnergyShield": 30}}),
        ("Boots", {"armour": {"Armour": 436}}),
    ):
        cell = view.doll.cells[pos]
        with_values(view, None)
        view._computing = True
        view.doll.unpin()
        tip.show_cell(cell, pinned=False)
        if pinned:
            cell.click()
        QApplication.processEvents()
        stats = {"Stats load with PoB", "Level 77"}
        under = _mod_words(tip)
        below = [p for p in parts(tip) if p[0] == "QLabel" and p[1].strip() and p[1] in under]
        assert below, pos
        quality = _quality_corner(tip)
        view._services.pob_item_values = lambda sv, v=values: {"level": 77, **v}
        tip.values_landed()
        QApplication.processEvents()
        after = parts(tip)
        assert _quality_corner(tip) == quality, (pos, size)
        assert not stats & {p[1] for p in below}
        for part in below:
            assert part in after, (pos, size, part, after)


def _quality_corner(tip) -> QPoint:
    """Where the quality chip's number starts, inside the tip."""
    labels = shown_labels(tip)
    label = next(lab for lab in labels if lab.text() == "quality")
    return label.parentWidget().mapTo(tip, QPoint(0, 0))


def _mod_words(tip):
    """The labels of the guide and missing rows: what sits under the item's numbers."""
    words = [lab.text() for lab in shown_labels(tip)]
    start = next(i for i, t in enumerate(words) if t == "Guide")
    return words[start:]


@pytest.mark.parametrize("state", ["no engine", "load over"])
def test_the_loading_line_ends_when_no_load_is_under_way(qtbot, titan_slots, state):
    view = sized(qtbot, titan_slots, (1180, 760))
    with_values(view, None)
    if state == "no engine":
        view._engine_ready, view._computing = False, False
    tip = view.tip
    tip.show_cell(view.doll.cells["Weapon 1"], pinned=False)
    QApplication.processEvents()
    texts = [lab.text() for lab in shown_labels(tip)]
    assert "No PoB stats" in texts and "Stats load with PoB" not in texts


def test_an_open_tip_waits_again_when_a_new_load_starts(qtbot, titan_slots):
    view = sized(qtbot, titan_slots, (1180, 760))
    with_values(view, None)
    view._engine_ready, view._computing = True, False
    view.tip.show_cell(view.doll.cells["Weapon 1"], pinned=True)
    view.recompute(force=True)
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    texts = [lab.text() for lab in shown_labels(view.tip)]
    assert "Stats load with PoB" in texts and "No PoB stats" not in texts
    QThreadPool.globalInstance().waitForDone()


def hover_then_pin_again(view, cell):
    before = parts(view.tip), view.tip.mapToGlobal(QPoint(0, 0)), view.tip.width()
    cell.click()
    QApplication.processEvents()
    return before
