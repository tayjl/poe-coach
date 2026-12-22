"""The main skill list: one row, two click zones, driven by real mouse and key events."""

from __future__ import annotations

import os
from pathlib import Path

import conftest  # noqa: F401  sets QT_QPA_PLATFORM=offscreen
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAccessible, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from poecoach.core.mainskill import MainSkill, SkillDps
from poecoach.ui.picker import SkillMenu
from poecoach.ui.theme import BLOCK, BLOCK_HI, BONE, CRIMSON, IRON, IRON_DIM, load_fonts

NAMES = [
    "Earthshatter", "Hammer of the Gods", "Boneshatter", "Leap Slam", "Sunder",
    "Rolling Slam", "Perfect Strike", "Shield Charge", "Resonating Shield",
]  # fmt: skip


def skill(n: int, name: str | None = None, **kw) -> SkillDps:
    kw.setdefault("value", 1000.0 * n)
    kw.setdefault("unit", "per_s")
    return SkillDps(n, 1, f"Skill{n}Player", NAMES[n - 1] if name is None else name, **kw)


SKILLS = tuple(skill(n + 1) for n in range(9))


def make(state: str = "auto", main: int | None = 0, extras=(), options=SKILLS, **kw) -> MainSkill:
    kw.setdefault("enemy", "Pinnacle")
    kw.setdefault("conditions", 4)
    return MainSkill(
        state,
        None if main is None else options[main],
        tuple(options[i] for i in extras),
        options,
        **kw,
    )


@pytest.fixture
def opener(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    button = QPushButton("open", window)
    window.resize(400, 120)
    window.show()
    window.activateWindow()
    button.setFocus()
    yield button  # the window must outlive the test


def open_menu(opener: QWidget, data: MainSkill, width: int = 372, at: QPoint | None = None):
    menu = SkillMenu(opener, data, width)
    got: list[tuple] = []
    menu.picked.connect(got.append)
    menu.popup(QPoint(10, 10) if at is None else at)
    QApplication.processEvents()
    return menu, got


def row(menu: SkillMenu, i: int):
    return menu.actions()[i]


def click_row(menu: SkillMenu, i: int) -> None:
    pos = menu._row(row(menu, i)).center()
    QTest.mouseMove(menu, pos)
    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=pos)


def click_box(menu: SkillMenu, i: int) -> None:
    """Through the window, as the platform does: Qt picks the widget under the pointer."""
    at = menu.box(row(menu, i)).geometry().center()
    QTest.mouseMove(menu.windowHandle(), at)
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=at)


def current(menu: SkillMenu) -> int:
    return menu.actions().index(menu.activeAction())


def key(menu: SkillMenu, k: Qt.Key) -> None:
    QTest.keyClick(menu, k)


# --- the two click zones -------------------------------------------------------------------


def test_row_click_picks_and_closes(opener):
    menu, got = open_menu(opener, make("chosen", extras=(1, 2)))
    click_row(menu, 3)
    assert got == [((4, 1), (2, 1), (3, 1))]
    assert not menu.isVisible()


def test_row_click_on_an_extra_drops_it_from_the_extras(opener):
    menu, got = open_menu(opener, make("chosen", extras=(1, 2)))
    click_row(menu, 1)
    assert got == [((2, 1), (3, 1))]


def test_box_click_ticks_and_the_list_stays_put(opener):
    menu, got = open_menu(opener, make())
    place, rows = menu.geometry(), menu.actions()
    click_box(menu, 4)
    assert got == [((1, 1), (5, 1))]
    assert menu.isVisible() and menu.geometry() == place and menu.actions() == rows
    assert menu.box(row(menu, 4)).isChecked()
    click_box(menu, 4)
    assert got[-1] == ((1, 1),)
    assert menu.isVisible() and not menu.box(row(menu, 4)).isChecked()


def test_the_whole_box_area_ticks(opener):
    menu, got = open_menu(opener, make())
    box = menu.box(row(menu, 2))
    assert (box.width(), box.height()) == (28, 28)
    at = box.geometry().topLeft() + QPoint(2, 2)
    QTest.mouseClick(menu.windowHandle(), Qt.MouseButton.LeftButton, pos=at)
    assert got == [((1, 1), (3, 1))] and menu.isVisible()


def test_tick_then_row_click_keeps_the_new_extra(opener):
    menu, got = open_menu(opener, make())
    click_box(menu, 4)
    click_row(menu, 2)
    assert got[-1] == ((3, 1), (5, 1))


def test_a_third_extra_is_refused(opener):
    menu, got = open_menu(opener, make("chosen", extras=(1, 2)))
    box = menu.box(row(menu, 3))
    assert not box.isEnabled() and box.toolTip() == "Two at most"
    click_box(menu, 3)
    menu.setActiveAction(row(menu, 3))
    key(menu, Qt.Key.Key_Space)
    assert got == [] and menu.isVisible() and not box.isChecked()
    click_box(menu, 1)  # untick one: the rest come back
    assert got == [((1, 1), (3, 1))] and box.isEnabled()
    assert box.toolTip() == "Also show its number"


@pytest.mark.parametrize("state", ["ask", "missing"])
def test_no_main_skill_disables_every_box(opener, state):
    menu, got = open_menu(opener, make(state, main=None))
    for i in range(9):
        box = menu.box(row(menu, i))
        assert not box.isEnabled() and box.toolTip() == "Pick a main skill first"
    click_box(menu, 2)
    key(menu, Qt.Key.Key_Space)
    assert got == [] and menu.isVisible()
    assert menu.automatic.isEnabled() is (state == "missing")
    click_row(menu, 2)
    assert got == [((3, 1),)]


def test_automatic_emits_nothing_picked(opener):
    menu, got = open_menu(opener, make("chosen", extras=(1,)))
    click_row(menu, 10)
    assert got == [()] and not menu.isVisible()


def test_automatic_is_dead_in_ask(opener):
    menu, got = open_menu(opener, make("ask", main=None))
    click_row(menu, 10)
    assert got == []


# --- keys ----------------------------------------------------------------------------------


def test_opens_on_the_main_row_else_the_first(opener):
    menu, _ = open_menu(opener, make(main=3))
    assert current(menu) == 3
    menu.close()
    menu, _ = open_menu(opener, make("ask", main=None))
    assert current(menu) == 0


def test_up_down_home_end(opener):
    menu, _ = open_menu(opener, make(main=3))
    key(menu, Qt.Key.Key_Down)
    assert current(menu) == 4
    key(menu, Qt.Key.Key_Up)
    key(menu, Qt.Key.Key_Up)
    assert current(menu) == 2
    key(menu, Qt.Key.Key_End)
    assert current(menu) == 10
    key(menu, Qt.Key.Key_Down)
    assert current(menu) == 0
    key(menu, Qt.Key.Key_Up)
    assert current(menu) == 10
    key(menu, Qt.Key.Key_Home)
    assert current(menu) == 0


def test_disabled_automatic_is_skipped(opener):
    menu, _ = open_menu(opener, make("ask", main=None))
    key(menu, Qt.Key.Key_End)
    assert current(menu) == 8
    key(menu, Qt.Key.Key_Down)
    assert current(menu) == 0


def test_enter_picks_and_space_ticks(opener):
    menu, got = open_menu(opener, make())
    key(menu, Qt.Key.Key_Down)
    key(menu, Qt.Key.Key_Space)
    assert got == [((1, 1), (2, 1))] and menu.isVisible() and current(menu) == 1
    key(menu, Qt.Key.Key_Space)
    assert got[-1] == ((1, 1),)
    key(menu, Qt.Key.Key_Return)
    assert got[-1] == ((2, 1),) and not menu.isVisible()


def test_space_does_nothing_on_the_main_row_and_automatic(opener):
    menu, got = open_menu(opener, make())
    key(menu, Qt.Key.Key_Space)
    key(menu, Qt.Key.Key_End)
    key(menu, Qt.Key.Key_Space)
    assert got == [] and menu.isVisible()


@pytest.mark.parametrize("k", [Qt.Key.Key_Escape, Qt.Key.Key_Return])
def test_focus_returns_to_the_opener(opener, qtbot, k):
    opener.clearFocus()
    menu, got = open_menu(opener, make())
    key(menu, k)
    assert not menu.isVisible()
    assert len(got) == (k == Qt.Key.Key_Return)
    qtbot.waitUntil(opener.hasFocus)


# --- look, names and strings ---------------------------------------------------------------


@pytest.mark.parametrize("n, height", [(9, 344), (17, 568)])
@pytest.mark.parametrize("width", [372, 356])
def test_size_and_rows(opener, n, height, width):
    options = tuple(SkillDps(i, 1, f"s{i}", f"Skill {i}", value=1.0) for i in range(1, n + 1))
    menu, _ = open_menu(opener, make(options=options), width)
    assert (menu.width(), menu.height()) == (width, height)
    rows = [menu.actionGeometry(a) for a in menu.actions() if not a.isSeparator()]
    assert {r.height() for r in rows} == {28} and len(rows) == n + 1
    for i in range(1, n):
        assert menu.box(row(menu, i)).geometry().top() == rows[i].top()


def test_the_main_row_has_no_box_and_order_is_as_given(opener):
    menu, _ = open_menu(opener, make(main=2))
    assert menu.box(row(menu, 2)) is None
    assert all(menu.box(row(menu, i)) for i in range(9) if i != 2)
    assert [a.property("name") for a in menu.actions()[:9]] == NAMES


def test_names_and_checked_states(opener):
    options = (
        skill(1, part="Slam", value=45024.0),
        skill(2, granted=True, unit="per_use", value=5996.0),
        skill(3, triggered=True, unit="per_minion", value=1027.0),
        skill(4, "", unit="dot", value=1846.0),
        skill(5, "Bow & Arrow", value=None),
    )
    menu, _ = open_menu(opener, make("chosen", extras=(1,), options=options))
    assert menu.accessibleName() == "Main skill"
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == [
        "Earthshatter, 45,024 DPS, Slam, main skill",
        "Hammer of the Gods, 5,996 per use, not a gem",
        "Boneshatter, 1,027 per minion, triggered",
        "Skill4Player, 1,846 DoT DPS",
        "Bow && Arrow, no number",
        "Automatic, from your PoB save",
    ]
    assert row(menu, 4).property("number") == "–"
    face = QAccessible.queryAccessibleInterface(menu.box(row(menu, 1)))
    assert face.text(QAccessible.Text.Name) == "Also show Hammer of the Gods"
    assert face.role() == QAccessible.Role.CheckBox and face.state().checked
    other = QAccessible.queryAccessibleInterface(menu.box(row(menu, 2)))
    assert not other.state().checked
    assert row(menu, 0).isChecked() and not menu.automatic.isChecked()


@pytest.mark.parametrize(
    "state, note",
    [
        ("auto", "on · from your PoB save"),
        ("chosen", "from your PoB save"),
        ("missing", "from your PoB save"),
        ("ask", "PoB save marks none"),
    ],
)
def test_automatic_note(opener, state, note):
    data = make(state, main=0 if state in ("auto", "chosen") else None)
    menu, _ = open_menu(opener, data)
    assert menu.automatic.property("note") == note


@pytest.mark.parametrize(
    "enemy, conditions, line",
    [
        ("Pinnacle", 4, "Pinnacle boss · 4 PoB conditions"),
        ("Pinnacle", 1, "Pinnacle boss · 1 PoB condition"),
        ("Pinnacle", 0, "Pinnacle boss"),
        ("Boss", 0, "Boss"),
        (None, 0, "No boss"),
        (None, 2, "No boss · 2 PoB conditions"),
    ],
)
def test_boss_line(opener, enemy, conditions, line):
    menu, _ = open_menu(opener, make(enemy=enemy, conditions=conditions))
    assert menu.boss_line == line


def colours(image, rect) -> set[str]:
    return {
        image.pixelColor(x, y).name()
        for x in range(rect.left(), rect.right() + 1)
        for y in range(rect.top(), rect.bottom() + 1)
    }


def hexes(*values: str) -> set[str]:
    return {QColor(v).name() for v in values}


def marker_area(menu, action):
    r = menu._row(action)
    return r.adjusted(4, 4, -(r.width() - 22), -4)


@pytest.mark.parametrize("state", ["auto", "ask"])
def test_only_the_main_row_has_a_marker(opener, state):
    menu, _ = open_menu(opener, make(state, main=2 if state == "auto" else None))
    menu.setActiveAction(None)
    shot = menu.grab().toImage()
    for i, action in enumerate(menu.actions()):
        if action.isSeparator():
            continue
        want = hexes(BLOCK, CRIMSON) if state == "auto" and i == 2 else hexes(BLOCK)
        assert colours(shot, marker_area(menu, action)) == want, i


def test_current_row_ground_is_block_hi(opener):
    menu, _ = open_menu(opener, make(main=2))
    r = menu._row(row(menu, 2))
    shot = menu.grab().toImage()
    assert shot.pixelColor(r.x() + 5, r.y() + 5).name() == QColor(BLOCK_HI).name()


@pytest.mark.parametrize("state", ["ask", "missing"])
def test_dead_boxes_are_drawn_dead(opener, state):
    menu, _ = open_menu(opener, make(state, main=None))
    menu.setActiveAction(None)
    shot = menu.grab().toImage()
    square = menu.box(row(menu, 3)).geometry().adjusted(8, 8, -8, -8)
    assert colours(shot, square) == hexes(IRON_DIM, BLOCK)


def test_live_boxes_are_drawn_live(opener):
    menu, _ = open_menu(opener, make("chosen", extras=(1,)))
    menu.setActiveAction(None)
    shot = menu.grab().toImage()
    ticked, open_ = (menu.box(row(menu, i)).geometry().adjusted(8, 8, -8, -8) for i in (1, 3))
    assert hexes(BONE) <= colours(shot, ticked)
    assert hexes(IRON) <= colours(shot, open_)


@pytest.mark.parametrize("width", [372, 356])
def test_long_name_is_shortened_and_the_number_is_whole(opener, monkeypatch, width):
    from PySide6.QtGui import QPainter

    drawn: list[tuple] = []
    real = QPainter.drawText

    def record(self, rect, flags, text):
        drawn.append((rect, text))
        real(self, rect, flags, text)

    long = "Herald of the Extraordinarily Long Skill Name That Never Ends At All"
    options = (skill(1, long, part="Explosion of Falling Ash and Embers", value=99999.0,
                     unit="per_minion"), *SKILLS[1:])  # fmt: skip
    menu, _ = open_menu(opener, make(options=options), width)
    monkeypatch.setattr(QPainter, "drawText", record)
    menu.grab()
    r = menu.actionGeometry(row(menu, 0))
    first = sorted((b for b in drawn if b[0].y() == r.y()), key=lambda b: b[0].x())
    texts = [t for _, t in first]
    assert "99,999" in texts and "per minion" in texts
    name = next(t for t in texts if t.startswith("Herald"))
    assert name.endswith("…") and len(name) > 8
    number = next(box for box, t in first if t == "99,999")
    assert number.width() >= menu.fontMetrics().horizontalAdvance("99,999")
    name_box = next(box for box, t in first if t == name)
    assert name_box.x() + menu.fontMetrics().horizontalAdvance(name) < number.x()
    # one right edge for every number, one left edge for every unit
    assert len({box.right() for box, t in drawn if t[:1].isdigit() and "," in t}) == 1
    assert len({box.x() for box, t in drawn if t in ("DPS", "per minion")}) == 1
    assert long in row(menu, 0).toolTip()


def test_the_flag_goes_before_the_name_is_shortened(opener, monkeypatch):
    from PySide6.QtGui import QPainter

    load_fonts()
    drawn: list[str] = []
    real = QPainter.drawText

    def record(self, rect, flags, text):
        drawn.append(text)
        real(self, rect, flags, text)

    name = "Resonating Shield"
    options = (
        skill(1, name, value=1_440_000.0, unit="per_minion", triggered=True),
        skill(2, "Spark", triggered=True),
    )
    menu, _ = open_menu(opener, make(options=options), 356)
    monkeypatch.setattr(QPainter, "drawText", record)
    menu.grab()
    assert name in drawn and "1.44M" in drawn
    assert drawn.count("triggered") == 1  # kept where both fit
    first = row(menu, 0)
    assert "triggered" in first.toolTip() and "triggered" in first.text()


@pytest.mark.parametrize("corner", ["bottom-right", "top-left"])
def test_stays_on_screen(opener, corner):
    screen = QApplication.primaryScreen().availableGeometry()
    at = screen.bottomRight() if corner == "bottom-right" else screen.topLeft() - QPoint(50, 50)
    long = skill(2, "A very long skill name " * 8)
    menu, _ = open_menu(opener, make(options=(SKILLS[0], long)), at=at)
    assert screen.contains(menu.geometry()) and menu.width() == 372
    assert menu.geometry().right() == screen.right() or corner == "top-left"
    menu.close()
    menu, _ = open_menu(opener, make(), at=at)
    assert screen.contains(menu.geometry())


def test_taller_than_the_screen_scrolls_with_its_boxes(opener):
    options = tuple(SkillDps(i, 1, f"s{i}", f"Skill {i}", value=1.0) for i in range(1, 41))
    menu, got = open_menu(opener, make(options=options))
    assert menu.height() <= QApplication.primaryScreen().geometry().height()
    assert menu.width() == 372  # one column
    key(menu, Qt.Key.Key_End)
    key(menu, Qt.Key.Key_Up)
    QApplication.processEvents()
    menu.grab()
    last = row(menu, 39)
    assert menu.box(last).isVisible()
    assert menu.box(last).geometry().top() == menu.actionGeometry(last).top()
    key(menu, Qt.Key.Key_Space)
    assert got == [((1, 1), (40, 1))]


def test_a_chosen_skill_without_a_number_keeps_a_row_and_can_be_unticked(opener):
    bare = SkillDps(20, 1, "BerserkPlayer", "Berserk")
    menu, got = open_menu(opener, MainSkill("chosen", SKILLS[0], (bare,), SKILLS[:3]))
    assert row(menu, 3).text() == "Berserk, no number"
    assert menu.box(row(menu, 3)).isChecked()
    menu.grab()
    click_box(menu, 3)
    menu.close()
    assert got[-1] == ((1, 1),)


def test_a_main_skill_without_a_number_keeps_its_row_and_can_be_replaced(opener):
    bare = SkillDps(20, 1, "BerserkPlayer", "Berserk")
    menu, got = open_menu(opener, MainSkill("chosen", bare, options=SKILLS[:2]))
    assert row(menu, 2).text() == "Berserk, no number, main skill"
    assert current(menu) == 2
    click_row(menu, 0)
    assert got == [((1, 1),)]


@pytest.mark.skipif(not os.environ.get("POECOACH_SHOTS"), reason="set POECOACH_SHOTS=DIR")
def test_shots(opener):
    out = Path(os.environ["POECOACH_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)
    parts = {0: "Slam", 4: "Explosion"}
    nine = tuple(
        skill(n + 1, part=parts.get(n), value=v, unit=u, granted=n == 7, triggered=n == 8)
        for n, (v, u) in enumerate(
            [(3920, "per_s"), (45024, "per_s"), (16242, "per_s"), (5996, "per_use"),
             (1846, "dot"), (1027, "per_minion"), (199000, "per_s"), (412, "per_use"),
             (1440000, "per_s")]
        )
    )  # fmt: skip
    many = nine + tuple(
        SkillDps(n, 1, f"s{n}", f"Ancestral Warrior Totem {n}", value=900.0 - n, unit="per_s")
        for n in range(10, 18)
    )
    bare = SkillDps(20, 1, "BerserkPlayer", "Berserk")
    cases = {
        "nonumber": MainSkill("chosen", nine[0], (bare,), nine[:6]),
        "auto": make(options=nine),
        "chosen-extras": make("chosen", main=1, extras=(0, 2), options=nine),
        "ask": make("ask", main=None, options=nine),
        "missing": make("missing", main=None, options=nine),
        "17": make("chosen", extras=(1, 2), options=many),
    }
    for name, data in cases.items():
        for width in (372, 356):
            menu, _ = open_menu(opener, data, width)
            assert menu.grab().save(str(out / f"skillmenu-{name}-{width}.png"))
            menu.close()
