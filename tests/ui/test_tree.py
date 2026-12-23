"""The view-only Tree page: every state, keyboard, unknown data, the tip and no cut-off text."""

from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402
from synthetic_tree import (  # noqa: E402
    ATTRIBUTE,
    CLASS_START,
    LICH_NODES,
    SOCKET,
    TITAN_NODE,
    TITAN_START,
    reg,
)
from test_treecanvas import placed_layout  # noqa: E402
from words import visible_words  # noqa: E402

from poecoach.core.pairs import Pair, PairState  # noqa: E402
from poecoach.core.services import LiveState, PageData  # noqa: E402
from poecoach.core.treepage import TreePage as Data  # noqa: E402
from poecoach.core.treepage import TreeRun, tree_page  # noqa: E402
from poecoach.guide.stages import Stage  # noqa: E402
from poecoach.ingest.buildfile import BuildFile, Passive  # noqa: E402
from poecoach.ingest.pobxml import SpecData  # noqa: E402
from poecoach.tree.graph import costs_point  # noqa: E402
from poecoach.tree.replay import Replay  # noqa: E402
from poecoach.ui import theme, tree  # noqa: E402
from poecoach.ui.widgets import DASH  # noqa: E402

SIZES = [(1180, 716), (960, 596)]  # the window at 1180x760 and 960x640 less the title strip


@dataclass(frozen=True)
class Skills:
    missing: str | None = None


def layout():
    base = placed_layout()
    nodes = dict(base.nodes)
    nodes[TITAN_START] = {**nodes[TITAN_START], "x": 0.0, "y": 12000.0}
    nodes[TITAN_NODE] = {**nodes[TITAN_NODE], "x": 600.0, "y": 12300.0, "name": "Stone Skin"}
    nodes[reg(6)] = {
        **nodes[reg(6)],
        "name": "Heavy Frozen Buckler",
        "type": "Notable",
        "stats": ["20% increased Armour", "+15 to Strength"],
    }
    return dataclasses.replace(base, nodes=nodes)


DATA = Data(
    nodes=frozenset({CLASS_START, reg(1), reg(2), reg(3), ATTRIBUTE, TITAN_NODE}),
    attributes_unset=(ATTRIBUTE,),
    off_guide=(reg(3),),
    log_only=(reg(2),),
    guide_nodes=frozenset({reg(i) for i in range(1, 21)} | {SOCKET}),
    next=(
        TreeRun((reg(4), reg(5), reg(6)), "Heavy Frozen Buckler", from_level=52),
        TreeRun((SOCKET,), "Jewel Socket"),
        TreeRun((reg(7),), "Strength"),
    ),
    used=112,
    left=4,
    asc_used=4,
    source="pob",
    build_at="2026-01-01T00:00:00+00:00",
    ascendancy="Titan",
    home=CLASS_START,
)
PAIR = Pair(
    id=1,
    name="Test pair",
    character="Testwitch",
    class_="Titan",
    level=61,
    active=True,
    build=None,
    guide=None,
)


class Fake:
    def __init__(self, data=DATA, *, missing=None, status="ok", no_layout=False, gen=1):
        self.page = PageData(tree=data, skills=Skills(missing), pair_gen=gen)
        self.status = status
        self.layout = None if no_layout else layout()
        self.layout_asked = 0

    def page_data(self):
        return self.page

    def pair_state(self):
        paired = self.status == "ok"
        return PairState(self.status, PAIR if paired else None, None, ())

    def live_state(self):
        return LiveState()

    def build_stats(self):
        return SimpleNamespace(tree_version="0_5")

    def tree_layout(self):
        self.layout_asked += 1
        return self.layout


@pytest.fixture(autouse=True)
def themed(qapp):
    old = qapp.styleSheet()
    theme.load_fonts()
    qapp.setStyleSheet(theme.QSS)
    yield
    qapp.setStyleSheet(old)


def make(qtbot, services=None, size=SIZES[0]):
    page = tree.TreePage(services or Fake())
    qtbot.addWidget(page)
    page.set_compact(size[0] < 1100)
    page.resize(*size)
    page.show()
    for canvas in (page.canvas, page.inset):
        qtbot.waitUntil(lambda c=canvas: bool(c._web) or not c._ids, timeout=5000)
    QApplication.processEvents()
    return page


def texts(page):
    return [
        w.text()
        for w in page.findChildren(QWidget)
        if isinstance(w, QLabel | QPushButton) and w.isVisibleTo(page) and w.text()
    ]


def values(page):
    return page.points.dps.value, page.points.ehp.value


def assert_nothing_cut(page):
    for w in page.findChildren(QWidget):
        if not w.isVisibleTo(page):
            continue
        origin = w.mapTo(page, QPoint())
        assert page.rect().contains(QRect(origin, w.size())), (w, origin, w.size())
        if isinstance(w, QLabel) and w.text() and not w.wordWrap():
            full = getattr(w, "full_text", w.text)()
            assert w.width() >= w.fontMetrics().horizontalAdvance(full), full
            assert w.height() >= w.fontMetrics().height() - 2, full
        if type(w) is QPushButton:
            assert w.width() >= w.fontMetrics().horizontalAdvance(w.text()) + 8, w.text()
            assert w.height() >= 28, w.text()
    for mark in page.marks:
        if mark.isVisibleTo(page):
            assert mark.width() >= mark.width_needed() - 4, mark.text()
    stones = (page.plate, page.points_stone, page.next_stone, page.marks_stone, page.asc_stone)
    shown = [s for s in stones if s.isVisibleTo(page)]
    for a, b in zip(shown, shown[1:], strict=False):
        assert a.geometry().bottom() < b.geometry().top(), (a, b)
    for s in shown:  # no stone squeezed under what it holds
        assert s.height() >= s.minimumSizeHint().height(), (s, s.height())


def test_has_a_tab():
    assert tree.READY is True


@pytest.mark.parametrize("size", SIZES)
def test_normal(qtbot, size):
    page = make(qtbot, size=size)
    assert values(page) == ("4", "112")
    assert page.points_head.aside.text().startswith("PoB · ")
    assert [r.name for r in page.rows] == ["Heavy Frozen Buckler", "Jewel Socket", "Strength"]
    assert page.rows[0].cost == "3 points" and page.rows[1].cost == "1 point"
    assert "From level 52" in page.rows[0].toolTip()
    assert [r.colour for r in page.rows] == [theme.WARN, theme.WARN, theme.BONE_2]  # 4 points
    assert page.next_head.aside.text() == f"{len(DATA.guide_nodes - DATA.nodes)} to go"
    assert [m.text() for m in page.marks if m.isVisible()] == [
        "1 off guide",
        "1 choice unset",
        "1 from log",
    ]
    assert page.asc_head.title.text() == "Titan" and page.asc_head.aside.text() == "4 of 8"
    assert page.inset.isVisible() and not page.asc_row.isVisible()
    assert page.canvas.isVisible() and page.tray.key.isVisible()
    assert not page.dropped.isVisible()
    assert len(visible_words(page)) <= 40
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_dropped_nodes_get_one_line(qtbot, size):
    page = make(qtbot, Fake(dataclasses.replace(DATA, dropped=87)), size)
    assert page.dropped.isVisible() and page.dropped.text() == "87 not connected"
    assert "connected" in page.dropped.toolTip()
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_full_ascendancy_is_one_row_until_clicked(qtbot, size):
    page = make(qtbot, Fake(dataclasses.replace(DATA, asc_used=8)), size)
    assert page.asc_row.isVisible() and page.asc_row.text() == "Titan · 8 of 8"
    assert not page.inset.isVisible() and not page.asc_head.isVisible()
    assert_nothing_cut(page)
    page.asc_row.click()
    QApplication.processEvents()
    assert page.inset.isVisible() and page.inset.height() >= 60
    assert_nothing_cut(page)
    page.asc_row.click()
    assert not page.inset.isVisible()


def test_one_pick_takes_every_point(qtbot):
    page = make(qtbot, Fake(dataclasses.replace(DATA, left=3)))
    assert [r.colour for r in page.rows] == [theme.WARN, theme.BONE_2, theme.BONE_2]


@pytest.mark.parametrize("size", SIZES)
def test_points_unknown_is_a_dash_never_zero(qtbot, size):
    data = dataclasses.replace(
        DATA, used=None, left=None, asc_used=None, unreached=None, left_reason="no_level"
    )
    page = make(qtbot, Fake(data), size)
    assert values(page) == (DASH, DASH)
    assert page.points.dps.toolTip() == "Level not known yet"
    assert page.asc_head.aside.text() == f"{DASH} of 8" and page.asc_head.aside.toolTip()
    assert not page.next_head.aside.text()
    assert not any(t == "0" or t.startswith("0 ") for t in texts(page))
    assert_nothing_cut(page)


@pytest.mark.parametrize("reason", ["unknown_node", "log_incomplete"])
def test_every_reason_has_its_tooltip(qtbot, reason):
    page = make(qtbot, Fake(dataclasses.replace(DATA, left=None, left_reason=reason)))
    assert page.points.dps.value == DASH and page.points.dps.toolTip() == tree._WHY[reason]


def test_spent_too_many(qtbot):
    page = make(qtbot, Fake(dataclasses.replace(DATA, left=None, left_reason="over")))
    assert page.points.dps.label == "left" and page.points.dps.value == DASH
    assert page.dropped.isVisible() and page.dropped.text() == "Too many points"


@pytest.mark.parametrize("size", SIZES)
def test_incomplete_log(qtbot, size):
    data = Data(
        nodes=frozenset({reg(1)}),
        guide_nodes=DATA.guide_nodes,
        left_reason="log_incomplete",
        unreached=None,
        source="log",
        read_only="no_build",
    )
    page = make(qtbot, Fake(data), size)
    assert values(page) == (DASH, DASH)
    assert page.points_head.aside.text() == "Game log"
    assert page.next_note.text() == f"{DASH} Not known yet"
    assert not any(r.isVisible() for r in page.rows)
    assert page.canvas.isVisible()
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_no_build(qtbot, size):
    data = Data(guide_nodes=DATA.guide_nodes, read_only="no_build", home=CLASS_START)
    page = make(qtbot, Fake(data), size)
    assert values(page) == (DASH, DASH) and not page.points_head.aside.text()
    assert page.next_note.text() == "No tree read yet"
    assert page.canvas.isVisible() and page.canvas.zoom == pytest.approx(0.12)
    assert not page.marks_stone.isVisible()
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_no_guide(qtbot, size):
    data = dataclasses.replace(DATA, guide_nodes=frozenset(), next=(), off_guide=())
    page = make(qtbot, Fake(data, missing="no_guide"), size)
    assert page.next_note.text() == "No guide chosen" and page.guide_button.isVisible()
    assert not any("off guide" in m.text() for m in page.marks if m.isVisible())
    assert [w.text() for w in page.tray.key.labels if w.isVisible()] == ["Taken"]
    asked = []
    page.choose_guide.connect(lambda: asked.append(1))
    page.guide_button.click()
    assert asked == [1]
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_neither_tree_nor_guide(qtbot, size):
    page = make(qtbot, Fake(Data(read_only="no_build"), missing="neither"), size)
    assert values(page) == (DASH, DASH)
    assert page.guide_button.text() == "Import a PoB build" and page.guide_button.isVisible()
    assert not page.next_note.isVisible()
    assert page.canvas.isVisible()  # the class is known: the web at its start
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_no_layout(qtbot, size):
    page = make(qtbot, Fake(Data(read_only="no_layout"), no_layout=True), size)
    assert values(page) == (DASH, DASH)
    assert page.tray.msg_title.text() == "No tree map yet"
    assert page.tray.msg_body.text() == "Download PoB in Settings → Engine"
    assert not page.canvas.isVisible() and not page.asc_stone.isVisible()
    asked = []
    page.open_engine_settings.connect(lambda: asked.append(True))
    page.tray.msg_button.click()
    assert asked
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_old_tree(qtbot, size):
    data = dataclasses.replace(DATA, read_only="old_tree", used=None, left=None, asc_used=None)
    page = make(qtbot, Fake(data), size)
    assert page.points_head.aside.text() == "Old 0.5 tree"
    assert page.points_head.aside.property("tone") == "warn"
    assert page.tray.msg_title.text() == "Old 0.5 tree" and not page.canvas.isVisible()
    assert page.tray.msg_body.text() == "Update it in PoB, then save"
    assert values(page) == (DASH, DASH) and not page.marks_stone.isVisible()
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_tree_complete(qtbot, size):
    data = dataclasses.replace(
        DATA,
        next=(),
        nodes=DATA.nodes | DATA.guide_nodes,
        off_guide=(),
        attributes_unset=(),
        log_only=(),
        left=0,
        asc_used=8,
    )
    page = make(qtbot, Fake(reasoned(data, "complete")), size)
    assert [w.text() for w in page.tray.key.labels if w.isVisible()] == ["Taken"]
    assert page.next_note.text() == "Nothing left to take"
    assert page.points.dps.value == "0" and not page.next_head.aside.text()
    assert not page.marks_stone.isVisible()
    assert_nothing_cut(page)


@pytest.mark.parametrize("size", SIZES)
def test_off_guide_and_unset_marks_jump_to_their_nodes(qtbot, size):
    data = dataclasses.replace(DATA, off_guide=(reg(3), reg(2)), unreached=2)
    page = make(qtbot, Fake(data), size)
    off, unset = page.marks[0], page.marks[1]
    off.click()
    assert page.canvas.pinned == reg(3)
    off.click()
    assert page.canvas.pinned == reg(2)
    off.click()
    assert page.canvas.pinned == reg(3)
    unset.click()
    assert page.canvas.pinned == ATTRIBUTE
    assert page.tip.isVisible() and page.tip.status.text() == "Choice unset"
    assert_nothing_cut(page)


def test_not_reached_has_no_node_to_jump_to(qtbot):
    data = dataclasses.replace(DATA, off_guide=(), attributes_unset=(), log_only=(), unreached=2)
    page = make(qtbot, Fake(data))
    mark = page.marks[0]
    assert mark.text() == "2 not reached" and mark.focusPolicy() == Qt.FocusPolicy.NoFocus
    mark.click()
    assert page.canvas.pinned is None


@pytest.mark.parametrize("status", ["none_saved", "none_active"])
def test_no_pair(qtbot, status):
    page = make(qtbot, Fake(status=status))
    assert values(page) == (DASH, DASH) and not page.canvas.isVisible()
    assert page.tray.msg_button.isVisible() == (status == "none_saved")
    assert not page.asc_stone.isVisible() and not page.next_stone.isVisible()
    assert_nothing_cut(page)


def test_a_pair_switch_never_shows_the_old_tree(qtbot):
    services = Fake()
    page = make(qtbot, services)
    page.rows[0].click()
    assert page.tip.isVisible()
    services.page = PageData(pair_gen=2)
    page.refresh()
    assert values(page) == (DASH, DASH) and not page.tip.isVisible()
    assert page.canvas.pinned is None and not page.canvas.isVisible()
    assert page.tray.msg_title.text() == "Checking…"
    assert not any(r.isVisible() for r in page.rows)


def test_hidden_page_loads_nothing(qtbot):
    services = Fake()
    page = tree.TreePage(services)
    qtbot.addWidget(page)
    page.refresh()
    assert services.layout_asked == 0 and not page.canvas._ids
    page.show()
    assert services.layout_asked and page.canvas._ids


@pytest.mark.parametrize("size", SIZES)
def test_hover_and_pin_tip_is_the_same_box(qtbot, size):
    page = make(qtbot, size=size)
    at = page.canvas.screen_pos(reg(6)).toPoint()
    qtbot.mouseMove(page.canvas, at)
    assert page.tip.isVisible()
    hovered = page.tip.geometry()
    side = page.side.geometry()
    qtbot.mouseClick(page.canvas, Qt.MouseButton.LeftButton, pos=at)
    assert page.canvas.pinned == reg(6)
    assert page.tip.geometry() == hovered and page.side.geometry() == side
    assert page.tip.name.text() == "Heavy Frozen Buckler"
    assert page.tip.status.text() == "3 points away" and page.tip.colour == theme.WARN
    assert "+15 to Strength" in page.tip.stats.text()
    assert page.rect().contains(hovered)
    node = page.canvas.mapTo(page, at)
    assert not hovered.adjusted(-15, -15, 15, 15).contains(node)


def test_inset_tip_leaves_the_inset_clear(qtbot):
    page = make(qtbot)
    at = page.inset.screen_pos(TITAN_NODE).toPoint()
    qtbot.mouseMove(page.inset, at)
    assert page.tip.isVisible() and page.tip.name.text() == "Stone Skin"
    well = QRect(page.inset.mapTo(page, QPoint()), page.inset.size())
    assert not page.tip.geometry().intersects(well)


def test_keyboard(qtbot):
    page = make(qtbot)
    page.activateWindow()
    qtbot.keyClick(page.rows[0], Qt.Key.Key_Return)
    assert page.canvas.pinned == reg(6) and page.tip.isVisible()
    qtbot.keyClick(page.rows[0], Qt.Key.Key_Escape)
    assert page.canvas.pinned is None and not page.tip.isVisible()
    qtbot.keyClick(page.canvas, Qt.Key.Key_2)
    assert page.canvas.pinned == SOCKET
    qtbot.keyClick(page.marks[0], Qt.Key.Key_Return)
    assert page.canvas.pinned == reg(3)
    order, w = [], page.plate
    for _ in range(200):
        w = w.nextInFocusChain()
        if w.isVisibleTo(page) and w.focusPolicy() & Qt.FocusPolicy.TabFocus:
            order.append(w)
        if w is page.plate:
            break
    want = [*page.rows, *(m for m in page.marks if m.isVisible()), page.inset, page.canvas]
    want += [page.tray.zoom_out, page.tray.zoom_in, page.tray.fit]
    assert order[: len(want)] == want


def test_zoom_buttons(qtbot):
    page = make(qtbot)
    was = page.canvas.zoom
    page.tray.zoom_in.click()
    assert page.canvas.zoom > was
    page.tray.fit.click()
    assert page.canvas.zoom == pytest.approx(was)


# -- answers from the real core -------------------------------------------------------------------

landed = pytest.mark.skipif(
    "next_reason" not in {f.name for f in dataclasses.fields(Data)},
    reason="core has no next_reason yet",
)


def reasoned(data, code, level=None):
    """`data` with the reason fields, whether or not the core's dataclass has them yet."""
    data = dataclasses.replace(data)
    object.__setattr__(data, "next_reason", code)
    object.__setattr__(data, "next_level", level)
    return data


def spec(*nodes, version="1_0"):
    return SpecData(1, "Witch3", nodes=nodes, tree_version=version)


def stage(*ids):
    passives = tuple(
        Passive(str(i[0]), (i[1], 100)) if isinstance(i, tuple) else Passive(str(i)) for i in ids
    )
    build = BuildFile(Path("g.build"), "", "", "", "", "Lich", passives=passives)
    return Stage(0, "Act 1", 1, 1, 1, 100, build)


def log(first=2, level=10):
    replay = Replay()
    for lv in (first, level):
        replay.feed("level", {"character": "Me", "level": lv})
    return replay.resolve("Me", layout())


def real(tree_=None, guide=None, level=10, replayed="full", class_="Witch"):
    replayed = log(level=level or 10) if replayed == "full" else replayed
    return tree_page(
        layout(), tree_, "pob", replayed, guide, None, level, class_, "Lich" if class_ else None
    )


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize(
    "code, level, words",
    [
        ("complete", None, "Nothing left to take"),
        ("level", 50, "Next at level 50"),
        ("level", None, "Next at a higher level"),
        ("weapon_set", None, "Weapon set passives only"),
        ("no_class", None, "Class not known"),
        ("asc_full", None, "Ascendancy points all used"),
        ("no_route", None, "Guide does not show the way"),
        ("unknown_node", None, "Guide has unknown passives"),
        ("log_incomplete", None, "Game log incomplete"),
        (None, None, f"{DASH} Not known yet"),
    ],
)
def test_next_note_is_the_reason(qtbot, size, code, level, words):
    data = reasoned(dataclasses.replace(DATA, next=()), code, level)
    page = make(qtbot, Fake(data), size)
    assert page.next_note.isVisible() and page.next_note.text() == words
    assert_nothing_cut(page)


@pytest.mark.parametrize(
    "guide, kw",
    [
        (stage("reg1", "reg2"), {"class_": None}),  # unknown class
        (stage("reg1", ("reg2", 50)), {}),  # only higher levels
        (stage("nope"), {}),  # unknown ids
    ],
)
def test_no_pick_is_never_called_complete_without_the_code(qtbot, guide, kw):
    data = real(spec(reg(1)), guide, **kw)
    assert not data.next
    page = make(qtbot, Fake(data))
    if getattr(data, "next_reason", None) != "complete":
        assert page.next_note.text() != "Nothing left to take"


@landed
def test_real_reasons(qtbot):
    page = make(qtbot, Fake(real(spec(reg(1)), stage("reg1", ("reg2", 50)))))
    assert page.next_note.text() == "Next at level 50"
    page = make(qtbot, Fake(real(spec(reg(1)), stage("reg1"))))
    assert page.next_note.text() == "Nothing left to take"


@pytest.mark.parametrize("size", SIZES)
def test_ascendancy_picks_are_their_own_points(qtbot, size):
    guide = stage("reg2", layout().nodes[LICH_NODES[1]]["sid"])
    data = real(spec(reg(1), LICH_NODES[0]), guide, level=2)
    assert data.left == 0
    page = make(qtbot, Fake(data), size)
    rows = {r.cost: r.colour for r in page.rows if r.isVisible()}
    assert rows == {"1 ascendancy point": theme.WARN, "1 point": theme.BONE_2}
    page.canvas.jump_to(LICH_NODES[1])
    page._jump(LICH_NODES[1])
    assert page.tip.status.text() == "Lich · 1 point away"
    assert_nothing_cut(page)


def test_tip_counts_to_the_node_not_to_the_end_of_the_run(qtbot):
    data = real(spec(reg(1)), stage(*(f"reg{i}" for i in range(2, 7))))
    assert [len(r.nodes) for r in data.next] == [5]
    page = make(qtbot, Fake(data))
    for node, words in ((reg(2), "1 point away"), (reg(6), "5 points away")):
        page._jump(node)
        assert page.tip.status.text() == words


def test_tip_counts_the_earlier_pick_it_needs(qtbot):
    services = Fake()
    nodes = dict(services.layout.nodes)
    nodes[reg(9)] = {**nodes[reg(9)], "type": "Notable", "name": "Far Notable"}
    services.layout = dataclasses.replace(services.layout, nodes=nodes)
    guide = stage(*(f"reg{i}" for i in range(2, 10)))
    data = tree_page(services.layout, spec(reg(1)), "pob", log(), guide, None, 10, "Witch", "Lich")
    assert [len(r.nodes) for r in data.next] == [5, 3]
    services.page = PageData(tree=data, skills=Skills())
    page = make(qtbot, services)
    page._jump(reg(9))
    assert page.tip.status.text() == "8 points away"


def test_a_side_branch_does_not_need_the_pick_before_it(qtbot):
    page = make(qtbot)  # the socket hangs off a taken node, not off pick 1
    page._jump(SOCKET)
    assert page.tip.status.text() == "1 point away"


@pytest.mark.parametrize("size", SIZES)
def test_only_the_first_three_runs_count_anywhere(qtbot, size, monkeypatch):
    given = []
    real_set_page = tree.TreeCanvas.set_page

    def spy(c, *args, **kw):
        given.append((c, kw.get("distances")))
        real_set_page(c, *args, **kw)

    monkeypatch.setattr(tree.TreeCanvas, "set_page", spy)
    far = (TreeRun((reg(8), reg(9)), "Fourth"), TreeRun((reg(10),), "Fifth"))
    page = make(qtbot, Fake(dataclasses.replace(DATA, next=DATA.next + far)), size)
    assert len([r for r in page.rows if r.isVisible()]) == 3
    want = {reg(4): 1, reg(5): 2, reg(6): 3, SOCKET: 1, reg(7): 4}  # reg7 goes through pick 1
    assert {c for c, _ in given[-2:]} == {page.canvas, page.inset}
    assert given[-2][1] == given[-1][1] == want
    page._jump(reg(9))
    assert page.tip.status.text() == "In the guide" and page.tip.colour == theme.IRON
    page.canvas.unpin()
    qtbot.keyClick(page.canvas, Qt.Key.Key_3)
    assert page.canvas.pinned == reg(7)


def test_free_nodes_are_not_counted():
    for info in layout().nodes.values():
        assert tree._costs(info) == costs_point(info)
    assert not tree._costs({"type": "Notable", "free": True})


@pytest.mark.parametrize(
    "left, colours",
    [
        (4, ["WARN", "WARN", "BONE_2"]),  # 3 + 1 use all 4
        (5, ["WARN", "WARN", "WARN"]),
        (2, ["BONE_2", "BONE_2", "BONE_2"]),
        (None, ["WARN", "WARN", "WARN"]),
    ],
)
def test_amber_only_on_affordable_picks(qtbot, left, colours):
    page = make(qtbot, Fake(dataclasses.replace(DATA, left=left)))
    assert [r.colour for r in page.rows] == [getattr(theme, c) for c in colours]


@pytest.mark.parametrize("size", SIZES)
def test_neither_build_nor_guide_asks_for_a_build(qtbot, size):
    data = real(replayed=None)
    page = make(qtbot, Fake(data, missing="neither"), size)
    assert page.guide_button.text() == "Import a PoB build"
    assert "log" not in page.points.dps.toolTip().lower()
    asked = []
    page.open_pairs.connect(asked.append)
    page.guide_button.click()
    assert asked == [PAIR.id]
    assert_nothing_cut(page)


def test_no_build_does_not_blame_the_log(qtbot):
    data = real(guide=stage("reg1"), replayed=None)
    page = make(qtbot, Fake(data))
    assert page.points.dps.toolTip() == "No build imported yet"


def test_old_tree_without_a_known_version(qtbot):
    services = Fake(real(spec(reg(1), version="0_5"), stage("reg2")))
    services.build_stats = lambda: None
    page = make(qtbot, services)
    assert page.tray.msg_title.text() == "Old tree"


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("big", [(23, 12, 34, 0), (23, 12, 34, 2), (123, 112, 134, 105)])
def test_marks_never_overflow(qtbot, size, big):
    off, unset, logged, unreached = (tuple(range(2, 2 + n)) for n in big)
    data = dataclasses.replace(
        DATA,
        off_guide=off,
        attributes_unset=unset,
        log_only=logged,
        unreached=len(unreached),
        dropped=187,
        left=None,
        left_reason="over",
    )
    page = make(qtbot, Fake(data), size)
    shown = [m for m in page.marks if m.isVisible()]
    assert len(shown) == 3 + bool(big[3])
    for mark in shown:
        assert mark.width() >= mark.width_needed()
        assert mark.parentWidget().rect().contains(mark.geometry())
    assert not any(a.geometry().intersects(b.geometry()) for a in shown for b in shown if a != b)
    assert_nothing_cut(page)


def test_free_nodes_read_only_is_a_normal_tree(qtbot):
    page = make(qtbot, Fake(dataclasses.replace(DATA, read_only="free_nodes")))
    assert page.canvas.isVisible() and values(page) == ("4", "112") and page.rows[0].isVisible()


def test_esc_clears_the_arrow_key_tip(qtbot):
    page = make(qtbot)
    qtbot.keyClick(page.canvas, Qt.Key.Key_Right)
    assert page.tip.isVisible()
    qtbot.keyClick(page.canvas, Qt.Key.Key_Escape)
    assert not page.tip.isVisible()


def test_a_new_pin_beats_an_old_arrow_key_tip(qtbot):
    page = make(qtbot)
    qtbot.keyClick(page.canvas, Qt.Key.Key_Right)
    page.rows[1].click()
    assert page.tip.isVisible() and page.tip.node == SOCKET


@pytest.mark.parametrize("left", [*range(9), None])
def test_map_and_list_agree_on_what_can_be_paid(qtbot, left):
    picks = (DATA.next[0], TreeRun((TITAN_NODE,), "Stone Skin"), DATA.next[1])
    data = dataclasses.replace(DATA, left=left, next=picks, nodes=DATA.nodes - {TITAN_NODE})
    page = make(qtbot, Fake(data))
    grey = {k for k, row in enumerate(page.rows, 1) if row.colour == theme.BONE_2}
    assert grey == {k for k, cost in ((1, 3), (3, 4)) if left is not None and cost > left}
    for canvas in (page.canvas, page.inset):
        for k, row in enumerate(page.rows, 1):
            assert canvas._pick_colour(k) == row.colour
    amber = {n for k, run in enumerate(picks, 1) if k not in grey for n in run.nodes}
    assert page.canvas._next_nodes - page.canvas._short_nodes == amber & page.canvas._ids
    assert page.inset._next_nodes - page.inset._short_nodes == amber & page.inset._ids


def test_the_key_says_taken_only_when_something_is(qtbot):
    page = make(qtbot)
    assert not page.tray.key.labels[0].isHidden()
    bare = dataclasses.replace(DATA, nodes=frozenset({CLASS_START}), next=(), off_guide=())
    page = make(qtbot, Fake(bare))
    key = page.tray.key
    assert key.labels[0].isHidden() and not key.labels[2].isHidden()
    page = make(qtbot, Fake(dataclasses.replace(bare, guide_nodes=frozenset())))
    assert page.tray.key.isHidden()


@pytest.mark.parametrize("left, colour", [(4, theme.BONE_2), (5, theme.WARN), (None, theme.WARN)])
def test_tip_line_is_the_colour_of_the_pick(qtbot, left, colour):
    page = make(qtbot, Fake(dataclasses.replace(DATA, left=left)))
    for node, want in ((reg(7), colour), (reg(6), theme.WARN), (reg(3), theme.IRON)):
        page.canvas.jump_to(node)
        assert page.tip.node == node and page.tip.colour == want


@pytest.mark.parametrize(
    "left, words", [(4, "1 point short"), (3, "2 points short"), (5, None), (None, None)]
)
def test_a_grey_row_says_how_many_points_are_missing(qtbot, left, words):
    page = make(qtbot, Fake(dataclasses.replace(DATA, left=left)))
    row = page.rows[2]  # picks 1 to 3 cost 3, 1 and 1
    said = (row.toolTip(), row.accessibleName())
    if words:
        assert all(words in text for text in said)
    else:
        assert not any("short" in text for text in said)
    assert "short" not in page.rows[0].toolTip()
