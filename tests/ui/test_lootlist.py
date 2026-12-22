from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible, QColor, QIcon

from poecoach.core.services import CardHistoryRow, Method, VerdictKind
from poecoach.ui.lootlist import LootFilter, LootList, fmt_age, fmt_delta
from poecoach.ui.theme import BAD, BONE, BONE_2, BONE_3, GOOD, IRON, IRON_DIM, QSS

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def row(i: int, kind: str = "upgrade", **kw) -> CardHistoryRow:
    kw.setdefault("at", (NOW - timedelta(minutes=5 * i)).isoformat())
    kw.setdefault("item_name", f"Item {i}")
    kw.setdefault("method", Method.POB)
    return CardHistoryRow(id=1000 - i, kind=VerdictKind(kind), **kw)


def rows(n: int) -> list[CardHistoryRow]:
    return [row(i) for i in range(n)]


def make(qtbot, data, size=(788, 652), compact=False) -> LootList:
    w = LootList()
    qtbot.addWidget(w)
    w.set_compact(compact)
    w.resize(*size)
    w.show()
    w.set_rows(data, NOW)
    return w


@pytest.mark.parametrize(
    ("pct", "rough", "want"),
    [
        (4.2, False, ("+4%", GOOD)),
        (-11.0, False, ("−11%", BAD)),
        (-0.2, False, ("0%", BONE_2)),
        (1.0, True, ("~+1%", GOOD)),
        (None, True, ("–", BONE_2)),
    ],
)
def test_delta(pct, rough, want):
    assert fmt_delta(pct, rough) == want


@pytest.mark.parametrize(
    ("back", "want"),
    [
        (timedelta(seconds=59), "now"),
        (timedelta(minutes=59), "59m"),
        (timedelta(hours=23), "23h"),
        (timedelta(days=9), "9d"),
    ],
)
def test_age(back, want):
    assert fmt_age((NOW - back).isoformat(), NOW)[0] == want


def test_fourteen_rows_fit_and_compact_shows_the_handle(qtbot):
    wide = make(qtbot, rows(14))
    assert not wide.view.verticalScrollBar().isVisible()
    narrow = make(qtbot, rows(14), (584, 532), compact=True)
    bar = narrow.view.verticalScrollBar()
    assert bar.isVisible() and bar.width() == 6


def test_age_column_moves_left_of_the_handle(qtbot):
    def age_end(w: LootList) -> int:  # pixels from the stone's right edge
        cell = w.view.age_rect(42)
        return w.width() - w.view.viewport().mapTo(w, cell.topLeft()).x() - cell.width()

    assert age_end(make(qtbot, rows(3))) == 11
    assert age_end(make(qtbot, rows(20))) == 19


def test_at_most_fifty(qtbot):
    assert make(qtbot, rows(60)).view.model().rowCount() == 50


def test_keys_move_the_current_row(qtbot):
    w = make(qtbot, rows(20))
    seen = []
    w.current_changed.connect(seen.append)
    assert w.current().id == 1000
    for key, want in (
        (Qt.Key.Key_Down, 999),
        (Qt.Key.Key_End, 981),
        (Qt.Key.Key_Up, 982),
        (Qt.Key.Key_Home, 1000),
    ):
        qtbot.keyClick(w.view, key)
        assert w.current().id == want
    assert [r.id for r in seen] == [999, 981, 982, 1000]


def test_click_makes_a_row_current(qtbot):
    w = make(qtbot, rows(5))
    point = w.view.visualRect(w.view.model().index(2, 0)).center()
    qtbot.mouseClick(w.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert w.current().id == 998


def test_refresh_keeps_an_older_row_and_follows_the_newest(qtbot):
    w = make(qtbot, rows(5))
    w.set_rows([row(-1), *rows(5)], NOW)
    assert w.current().id == 1001
    qtbot.keyClick(w.view, Qt.Key.Key_Down)
    w.set_rows([row(-2), row(-1), *rows(5)], NOW)
    assert w.current().id == 1000


def test_filter_narrows_and_selects_the_newest(qtbot):
    w = make(qtbot, [row(0), row(1, "skip"), row(2, "fix_resists"), row(3, "sidegrade")])
    qtbot.keyClick(w.view, Qt.Key.Key_End)
    w.set_filter("sidegrade")
    assert [r.id for r in w.view.rows] == [998, 997]
    assert w.current().id == 998


def test_empty(qtbot):
    w = make(qtbot, [])
    assert w.current() is None and not w.header.isVisible()


def test_row_accessible_name(qtbot):
    data = [row(1, "guide_pick", method=Method.ROUGH, dps_pct=12, item_name="Dire Knot")]
    w = make(qtbot, data)
    child = QAccessible.queryAccessibleInterface(w.view).child(0)
    assert child.text(QAccessible.Text.Name) == "Guide pick: Dire Knot, DPS ~+12%, EHP –, 5m"


def test_tooltips(qtbot):
    w = make(qtbot, [row(1, item_name="A very long name " * 3)])
    assert w.view.tip_at(100, 20) == "A very long name " * 3
    assert w.view.tip_at(350, 20) == "No DPS change was worked out for this item"
    assert "Dec 2026" in w.view.tip_at(w.view.viewport().width() - 20, 20)


def test_filter_counts_and_disabled(qtbot):
    f = LootFilter()
    qtbot.addWidget(f)
    assert f.buttons["all"].text() == "All 0" and f.buttons["all"].isChecked()
    assert not any(b.isEnabled() for k, b in f.buttons.items() if k != "all")
    f.set_rows([row(0), row(1, "fix_resists"), row(2, "sidegrade"), row(3, "unknown")])
    assert [b.accessibleName() for b in f.buttons.values()] == [
        "All: 4",
        "Upgrade: 1",
        "Guide pick: 0",
        "Sidegrade: 2",
        "Later: 0",
        "Skip: 0",
    ]
    assert not f.buttons["skip"].isEnabled()
    assert f.accessibleName() == "Show"


def test_a_disabled_filter_looks_disabled(qtbot):
    f = LootFilter()
    qtbot.addWidget(f)
    f.setStyleSheet(QSS)
    f.show()
    image = f.buttons["skip"].grab().toImage()
    colours = {
        image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
    }
    assert BONE.lower() not in colours and IRON.lower() not in colours
    assert IRON_DIM.lower() in colours


def test_filter_arrows_choose_and_skip_disabled(qtbot):
    f = LootFilter()
    qtbot.addWidget(f)
    f.set_rows([row(0), row(1, "skip")])
    f.show()
    seen = []
    f.changed.connect(seen.append)
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Right, Qt.Key.Key_Right, Qt.Key.Key_Left):
        qtbot.keyClick(f.buttons[f.current()], key)
    assert seen == ["upgrade", "skip", "all", "skip"]
    stops = [k for k, b in f.buttons.items() if b.focusPolicy() & Qt.FocusPolicy.TabFocus]
    assert stops == ["skip"]
    role = QAccessible.queryAccessibleInterface(f.buttons["skip"]).role()
    assert role == QAccessible.Role.RadioButton
    f.set_rows([row(0)])  # the chosen filter emptied
    assert f.current() == "all" and seen[-1] == "all"


def test_filter_icons_leave_air_and_all_is_narrow(qtbot):
    w = LootFilter()
    qtbot.addWidget(w)
    for key, button in w.buttons.items():
        if key == "all":
            assert button.minimumWidth() == button.maximumWidth() == 60
        else:
            assert (button.iconSize().width(), button.iconSize().height()) == (19, 16)


def test_a_rough_tilde_is_painted_3px_left_of_the_number(qtbot):
    from PySide6.QtGui import QImage, QPainter

    from poecoach.ui.lootlist import paint_tilde

    image = QImage(80, 30, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    paint_tilde(painter, 60, 0, 30)
    painter.end()
    inked = [x for x in range(80) if any(image.pixelColor(x, y).alpha() for y in range(30))]
    assert inked and max(inked) < 58
    assert fmt_delta(-3.0, True)[0] == "~−3%"  # still spoken with the value


def test_disabled_filter_marks_are_dim(qtbot):
    widget = LootFilter()
    qtbot.addWidget(widget)
    marked = [b for b in widget.buttons.values() if not b.icon().isNull()]
    assert len(marked) == 5
    for button in marked:
        image = button.icon().pixmap(button.iconSize(), 2.0, QIcon.Mode.Disabled).toImage()
        solid = {
            image.pixelColor(x, y).name()
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() == 255
        }
        assert solid == {QColor(BONE_3).name()}


def test_a_named_row_says_its_skills_on_the_dps_cell(qtbot):
    data = [
        row(1, dps_pct=-2.0, ehp_pct=4.0, main_skill="Ice Shot",
            extra_dps=(("Snipe", -3.0), ("Spark", 1.0), ("Berserk", None))),
        row(2, dps_pct=4.0),
    ]  # fmt: skip
    w = make(qtbot, data)
    assert w.view.tip_at(350, 20) == "Ice Shot −2% · Snipe −3% · Spark +1% · Berserk –"
    assert w.view.tip_at(350, 62) == ""  # a row stored without a name: as before
    names = [
        QAccessible.queryAccessibleInterface(w.view).child(i).text(QAccessible.Text.Name)
        for i in range(2)
    ]
    assert names == [
        "Upgrade: Item 1, DPS −2% for Ice Shot, EHP +4%, 5m",
        "Upgrade: Item 2, DPS +4%, EHP –, 10m",
    ]
