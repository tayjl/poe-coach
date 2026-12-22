"""TreeCanvas: view, mouse, keyboard, unknown data, the background job and the timing limits."""

from __future__ import annotations

import ctypes
import dataclasses
import math
import os
import random
import sys
from itertools import combinations

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import (  # noqa: E402
    QElapsedTimer,
    QEvent,
    QLineF,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QThreadPool,
)
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFocusEvent,
    QImage,
    QMouseEvent,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402
from synthetic_tree import (  # noqa: E402
    ATTRIBUTE,
    CLASS_START,
    LICH_NODES,
    LICH_START,
    SOCKET,
    make_layout,
    reg,
)

from poecoach.core.treepage import TreePage, TreeRun  # noqa: E402
from poecoach.ui import theme  # noqa: E402
from poecoach.ui import treecanvas as tc  # noqa: E402

FRAME_MAX_MS, WHEEL_MAX_MS, MEM_MAX_MB = 8, 16, 20  # spec 3.3, on the dev PC
SLOW = 4  # room for a slow or busy machine


def placed_layout():
    """The synthetic tree with positions: the chain runs right along y = 0, 400 apart."""
    base = make_layout()
    at = {CLASS_START: (0, 0), SOCKET: (400, -600), ATTRIBUTE: (800, 600)}
    at |= {reg(i): (400 * i, 0) for i in range(1, 71)}
    at |= {LICH_START: (0, 9000)} | {n: (500 * k, 9000) for k, n in enumerate(LICH_NODES, 1)}
    nodes = {
        i: {**n, "x": float(at.get(i, (-4000, -4000))[0]), "y": float(at.get(i, (-4000, -4000))[1])}
        for i, n in base.nodes.items()
    }
    return dataclasses.replace(base, nodes=nodes, bounds=(-4000.0, -4000.0, 28000.0, 9000.0))


PAGE = TreePage(
    nodes=frozenset({CLASS_START, reg(1), reg(2), reg(3), ATTRIBUTE}),
    attributes_unset=(ATTRIBUTE,),
    off_guide=(reg(3),),
    guide_nodes=frozenset({reg(i) for i in range(1, 11)}),
    next=(TreeRun((reg(4), reg(5), reg(6)), "reg6"), TreeRun((SOCKET,), "jewel1")),
    used=4,
    left=2,
    source="pob",
)


def wait(canvas, qtbot):
    qtbot.waitUntil(lambda: bool(canvas._web) or not canvas._ids, timeout=5000)


def make(qtbot, page=PAGE, layout=None, size=(788, 700), **kw):
    c = tc.TreeCanvas(**kw)
    qtbot.addWidget(c)
    c.resize(*size)
    c.set_layout(layout or placed_layout())
    c.set_page(page, "Witch", "Lich")
    c.show()
    wait(c, qtbot)
    c.grab()
    return c


def at(canvas, node) -> QPoint:
    return canvas.screen_pos(node).toPoint()


def wheel(canvas, pos: QPointF, notches: int):
    e = QWheelEvent(
        pos,
        pos,
        QPoint(),
        QPoint(0, 120 * notches),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(canvas, e)


def drag(qtbot, canvas, start: QPoint, delta: QPoint):
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
    for k in (1, 2):
        pos = QPointF(start + delta * k / 2)
        QApplication.sendEvent(
            canvas,
            QMouseEvent(
                QMouseEvent.Type.MouseMove,
                pos,
                pos,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=start + delta)


def test_opens_on_the_taken_and_next_area(qtbot):
    c = make(qtbot)
    assert tc.OPEN_MIN <= c.zoom <= tc.OPEN_MAX
    inside = QRectF(c.rect())
    for n in (CLASS_START, reg(1), reg(6), SOCKET, ATTRIBUTE):
        assert inside.contains(c.screen_pos(n)), n
    assert not inside.contains(c.screen_pos(reg(70)))


def test_no_tree_centres_on_the_class_start(qtbot):
    c = make(qtbot, TreePage())
    assert c.zoom == tc.NO_TREE_ZOOM
    assert at(c, CLASS_START) == QPoint(394, 350)


def test_ascendancy_nodes_are_not_on_the_main_canvas(qtbot):
    c = make(qtbot, TreePage(nodes=frozenset({LICH_NODES[0]})))
    assert not c._ids & {LICH_START, *LICH_NODES}
    c.jump_to(LICH_NODES[0])
    assert c.pinned is None


def test_zoom_range_and_wheel_about_the_cursor(qtbot):
    c = make(qtbot)
    spot = QPointF(200, 300)
    before = c._to_world(spot)
    z = c.zoom
    wheel(c, spot, 1)
    assert c.zoom == pytest.approx(z * tc.ZOOM_STEP)
    after = c._to_world(spot)
    assert (after - before).manhattanLength() < 1e-6
    for _ in range(30):
        wheel(c, spot, 1)
        c.grab()
    assert c.zoom == tc.ZOOM_MAX
    for _ in range(40):
        wheel(c, spot, -1)
    c.grab()
    assert c.zoom == pytest.approx(c._floor())
    qtbot.keyClick(c, Qt.Key.Key_0)
    assert c.zoom == pytest.approx(c._floor())
    assert all(c.rect().contains(at(c, n)) for n in c._ids)


def test_drag_pans_and_never_pins(qtbot):
    c = make(qtbot)
    start = at(c, reg(2))
    was = c.screen_pos(reg(6))
    drag(qtbot, c, start, QPoint(60, 40))
    assert c.screen_pos(reg(6)) - was == QPointF(60, 40)
    assert c.pinned is None
    c.set_page(PAGE, "Witch", "Lich")  # a refresh keeps the user's view
    assert c.screen_pos(reg(6)) - was == QPointF(60, 40)


def test_hit_is_the_nearest_node_within_14_px(qtbot):
    c = make(qtbot)
    p = c.screen_pos(SOCKET)
    assert c.node_at(p + QPointF(0, -13)) == SOCKET
    assert c.node_at(p + QPointF(0, -15)) is None
    assert c.node_at((c.screen_pos(reg(1)) + p) / 2 + QPointF(0, -3)) in (SOCKET, None)


def test_hover_click_pin_and_ground(qtbot):
    c = make(qtbot)
    hovered, pinned = [], []
    c.node_hovered.connect(hovered.append)
    c.node_pinned.connect(pinned.append)
    qtbot.mouseMove(c, at(c, SOCKET))
    qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=at(c, SOCKET))
    qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=at(c, SOCKET))
    qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=at(c, reg(2)))
    qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert hovered[0] == SOCKET
    assert pinned == [SOCKET, None, reg(2), None]


def test_double_click_on_ground_fits(qtbot):
    c = make(qtbot)
    opened = c.zoom
    c.zoom_in()
    qtbot.mouseDClick(c, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    assert c.zoom == opened


def test_keys(qtbot):
    c = make(qtbot)
    c.setFocus(Qt.FocusReason.TabFocusReason)
    press = lambda key, mod=Qt.KeyboardModifier.NoModifier: qtbot.keyClick(c, key, mod)  # noqa: E731
    press(Qt.Key.Key_Right)  # the first press lands on next pick 1's target
    assert c._cursor == reg(6)
    press(Qt.Key.Key_Left)
    assert c._cursor == reg(5)
    press(Qt.Key.Key_Return)
    assert c.pinned == reg(5)
    press(Qt.Key.Key_Space)
    assert c.pinned is None
    press(Qt.Key.Key_Enter)
    press(Qt.Key.Key_Escape)
    assert c.pinned is None
    press(Qt.Key.Key_2)
    assert c.pinned == SOCKET and at(c, SOCKET) == QPoint(394, 350)
    press(Qt.Key.Key_3)  # there is no third pick
    assert c.pinned == SOCKET
    z = c.zoom
    press(Qt.Key.Key_Plus)
    assert c.zoom > z
    press(Qt.Key.Key_Minus)
    assert c.zoom == pytest.approx(z)
    press(Qt.Key.Key_0)
    assert c.zoom == pytest.approx(c._floor())
    press(Qt.Key.Key_F)
    assert tc.OPEN_MIN <= c.zoom <= tc.OPEN_MAX
    press(Qt.Key.Key_Home)
    assert c._cursor == CLASS_START and at(c, CLASS_START) == QPoint(394, 350)
    was = c.screen_pos(CLASS_START)
    press(Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    assert c.screen_pos(CLASS_START) - was == QPointF(-tc.PAN_PX, 0)
    press(Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert c.screen_pos(CLASS_START) - was == QPointF(-tc.PAN_PX, -tc.PAN_PX)


@pytest.mark.parametrize(
    "page",
    [
        None,
        TreePage(),
        TreePage(source="none", unreached=None, read_only="no_build"),
        TreePage(
            nodes=frozenset({999999}), next=(TreeRun((999999,), "gone"),), off_guide=(999999,)
        ),
    ],
)
def test_unknown_data_draws_nothing_as_taken(qtbot, page):
    c = make(qtbot, page)
    assert not c._taken and c._taken_links.isEmpty() and c._next_links.isEmpty()
    assert c.accessibleName() == "Passive tree"
    c.fit()
    c.grab()


def test_no_class_and_no_layout(qtbot):
    c = tc.TreeCanvas()
    qtbot.addWidget(c)
    c.resize(584, 580)
    c.show()
    c.grab()
    qtbot.keyClick(c, Qt.Key.Key_Right)
    assert c.node_at(QPointF(10, 10)) is None
    c.set_layout(placed_layout())
    c.set_page(TreePage())
    wait(c, qtbot)
    c.grab()


def test_accessible_name_and_announcement(qtbot):
    c = make(qtbot)
    assert c.accessibleName() == "Passive tree, 4 taken, 2 left"
    c.jump_to(*PAGE.next[0].nodes)
    assert c.accessibleDescription() == "reg6, small passive, next pick 1"
    assert c.describe(ATTRIBUTE) == "attr1, small passive, taken, choice unset"
    assert c.describe(reg(3)) == "reg3, small passive, taken, off guide"
    assert c.describe(reg(9)) == "reg9, small passive, in the guide"
    assert c.describe(reg(20)) == "reg20, small passive"


def test_inset_fits_its_ascendancy_and_does_not_move(qtbot):
    page = TreePage(nodes=frozenset({LICH_START, LICH_NODES[0]}), asc_used=1)
    c = make(qtbot, page, size=(330, 200), inset=True)
    assert c._ids == {LICH_START, *LICH_NODES}
    assert all(c.rect().contains(at(c, n)) for n in c._ids)
    z, was = c.zoom, c.screen_pos(LICH_START)
    wheel(c, QPointF(100, 100), 2)
    drag(qtbot, c, QPoint(20, 20), QPoint(50, 0))
    for key in (Qt.Key.Key_Plus, Qt.Key.Key_0):
        qtbot.keyClick(c, key)
    c.grab()
    assert c.zoom == z and c.screen_pos(LICH_START) == was
    assert c.accessibleName() == "Ascendancy tree, 1 taken"


def test_arc_is_the_shorter_one_in_small_facets(qtbot):
    base = placed_layout()
    nodes = dict(base.nodes)
    nodes[reg(1)] = {**nodes[reg(1)], "x": 1000.0, "y": 0.0}
    nodes[reg(2)] = {**nodes[reg(2)], "x": 0.0, "y": 1000.0}
    layout = dataclasses.replace(base, nodes=nodes)
    object.__setattr__(layout, "arcs", {(reg(1), reg(2)): (0.0, 0.0)})
    for a, b in ((reg(1), reg(2)), (reg(2), reg(1))):
        points = tc._points(layout, a, b)
        assert len(points) == 13  # 90 degrees in 12 facets
        assert all(math.hypot(p.x(), p.y()) == pytest.approx(1000) for p in points)
        assert all(p.x() >= -1e-6 and p.y() >= -1e-6 for p in points)
    assert len(tc._points(layout, reg(2), reg(3))) == 2


def test_tip_stays_clear_of_the_node_and_inside(qtbot):
    c = make(qtbot)
    size = QSize(268, 160)
    for node in (reg(6), CLASS_START, SOCKET):
        r = QRectF(QPointF(c.tip_pos(node, size)), size.toSizeF())
        assert QRectF(c.rect()).adjusted(-1, -1, 1, 1).contains(r)
        half = tc.TIP_GAP - 1
        assert not r.intersects(tc._square(c.screen_pos(node), half))
        for target, tag in c._next_tags().values():
            if target == node:
                assert not r.intersects(tag.adjusted(-half, -half, half, half))


def test_review_sizes_and_tag_places(qtbot):
    c = make(qtbot)
    assert c._half(SOCKET) >= tc.NEXT_TARGET_MIN
    assert c._half(reg(9)) >= tc.GUIDE_MIN
    (_, first), _second = c._next_tags().values()
    node = c.screen_pos(reg(6))
    assert first.left() - (node.x() + c._half(reg(6))) == pytest.approx(tc.TAG_GAP)
    (unset,) = c._unset_tags([]).values()
    bracket = tc._square(c.screen_pos(reg(3)), c._half(reg(3)) + tc.BRACKET_GAP)
    gap = tc.UNSET_CLEAR
    assert not unset.intersects(bracket.adjusted(-gap, -gap, gap, gap))
    assert unset.width() == 16
    c._user_view(c._pos(reg(5)), 0.09)
    assert c._half(CLASS_START) == 8
    assert not c._shown(reg(30)) and c._shown(reg(9)) and c._shown(reg(2))


def test_focus_ring_for_the_keyboard_only(qtbot):
    c = make(qtbot)
    qtbot.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    c.setFocus(Qt.FocusReason.MouseFocusReason)
    assert c.grab().toImage().pixelColor(0, 0) != QColor(tc.MOLTEN)
    c.clearFocus()
    c.setFocus(Qt.FocusReason.TabFocusReason)
    assert c.grab().toImage().pixelColor(0, 0) == QColor(tc.MOLTEN)


def test_layout_swapped_or_widget_dropped_while_a_job_runs(qtbot):
    c = tc.TreeCanvas()
    qtbot.addWidget(c)
    first, second = placed_layout(), placed_layout()
    c.set_layout(first)
    c.set_layout(second)
    wait(c, qtbot)
    QThreadPool.globalInstance().waitForDone()
    qtbot.wait(20)
    assert sum(len(x.small) for x in c._web) == sum(
        1 for i in c._ids if second.nodes[i]["type"] == "Normal"
    )
    c.set_layout(None)
    qtbot.wait(20)
    assert not c._web

    dropped = tc.TreeCanvas()
    dropped.set_layout(first)
    dropped.deleteLater()
    del dropped
    QThreadPool.globalInstance().waitForDone()
    qtbot.wait(50)  # pytest-qt fails the test on any exception raised in a slot


def test_number_tags_never_overlap_and_stay_inside(qtbot):
    targets = (reg(6), reg(8), SOCKET)
    page = TreePage(
        next=tuple(TreeRun((reg(i), t), "x") for i, t in zip((5, 7, 1), targets, strict=True))
    )
    c = make(qtbot, page)
    rng = random.Random(7)
    w, h = c.width(), c.height()
    edges = [(1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2), (w / 2, 1), (w - 2, h / 2)]
    spread_out = 0
    for trial in range(400):
        if trial % 2:  # three neighbouring targets, anywhere, often at an edge
            x, y = rng.choice([*edges, (rng.uniform(1, w - 2), rng.uniform(1, h - 2))])
            spread = rng.choice((0, 4, 12, 24))
            spots = [
                (x + rng.uniform(-spread, spread), y + rng.uniform(-spread, spread))
                for _ in targets
            ]
        else:
            spots = [rng.choice([*edges, (rng.uniform(1, w), rng.uniform(1, h))]) for _ in targets]
        c._needs_fit = False
        for node, (x, y) in zip(targets, spots, strict=True):
            at_ = c._to_world(QPointF(min(max(x, 1), w - 2), min(max(y, 1), h - 2)))
            c._layout.nodes[node].update(x=at_.x(), y=at_.y())
        c._tags = None  # the nodes moved behind the canvas's back
        drawn = c._next_tags()
        assert 1 in drawn, (trial, spots)
        at_ = [c.screen_pos(node) for node in targets]
        apart = min(math.dist(at_[0].toTuple(), other.toTuple()) for other in at_[1:])
        for k, (node, rect) in drawn.items():
            own = math.dist(rect.center().toTuple(), c.screen_pos(node).toTuple())
            for other in targets:
                if other != node and (k > 1 or apart >= 64):
                    far = math.dist(rect.center().toTuple(), c.screen_pos(other).toTuple())
                    assert far >= own + tc.TAG_CLEAR - 1e-6, (trial, k, spots)
        if all(math.dist(a.toTuple(), b.toTuple()) >= 64 for a, b in combinations(at_, 2)):
            spread_out += 1
            assert len(drawn) == 3, (trial, spots)  # room for all: none may be left out
        tags = [rect for _t, rect in drawn.values()]
        for k, tag in enumerate(tags):
            assert QRectF(c.rect()).contains(tag), (trial, spots)
            assert not any(tag.intersects(other) for other in tags[k + 1 :]), (trial, spots)
            for node in targets:
                box = tc._square(c.screen_pos(node), c._half(node))
                assert not tag.intersects(box), (trial, spots)
    assert spread_out > 100


@pytest.mark.parametrize("apart", [0, 3, 8, 14, 22, 30])
def test_close_targets_keep_tag_1_and_drop_unclear_ones(qtbot, apart):
    c = make(qtbot)
    c._user_view(c._pos(reg(6)), 0.04)
    here = c._to_world(c.screen_pos(reg(6)) + QPointF(apart, 0))
    c._layout.nodes[SOCKET].update(x=here.x(), y=here.y())
    drawn = c._next_tags()
    assert 1 in drawn
    for k, (node, rect) in drawn.items():
        other = SOCKET if node == reg(6) else reg(6)
        own = math.dist(rect.center().toTuple(), c.screen_pos(node).toTuple())
        far = math.dist(rect.center().toTuple(), c.screen_pos(other).toTuple())
        assert far > own if apart else k == 1


def test_only_three_picks_count(qtbot):
    layout = placed_layout()
    targets = [reg(i) for i in range(1, 61)]
    for i, t in enumerate(targets):
        layout.nodes[t].update(x=float(i % 8) * 150, y=float(i // 8) * 150)
    page = TreePage(next=tuple(TreeRun((t,), "x") for t in targets))
    c = make(qtbot, page, layout=layout, size=(584, 580))
    c._user_view(c._pos(targets[0]), 0.04)
    c.grab()
    assert c._next_nodes == set(targets[:3])
    assert set(c._next_tags()) <= {1, 2, 3}
    assert "next pick" not in c.describe(targets[3])


@pytest.mark.parametrize("size", [(584, 580), (788, 700)])
@pytest.mark.parametrize("span", [16000, 20000])
def test_a_wide_tree_opens_with_pick_1_on_screen(qtbot, size, span):
    layout = placed_layout()
    layout.nodes[reg(1)].update(x=float(span), y=0.0)
    layout.nodes[reg(2)].update(x=0.0, y=0.0)
    page = TreePage(nodes=frozenset({reg(2)}), next=(TreeRun((reg(1),), "x"),))
    c = make(qtbot, page, layout=layout, size=size)
    for n in (reg(1), reg(2)):
        assert QRectF(c.rect()).contains(c.screen_pos(n))
    assert 1 in c._next_tags()


def test_distances_are_only_what_the_page_supplies(qtbot):
    c = make(qtbot)
    assert c.describe(reg(4)) == "reg4, small passive, next pick 1"
    assert c.describe(reg(20)) == "reg20, small passive"
    c.jump_to(reg(4))
    c.set_page(PAGE, "Witch", "Lich", distances={reg(4): 1, reg(20): 17})
    assert c.describe(reg(4)) == "reg4, small passive, next pick 1, 1 point away"
    assert c.accessibleDescription() == c.describe(reg(4))
    assert c.describe(reg(20)) == "reg20, small passive, 17 points away"
    assert c.describe(reg(6)) == "reg6, small passive, next pick 1"
    c.set_page(PAGE, "Witch", "Lich")  # a new page: the old numbers no longer hold
    assert c.describe(reg(20)) == "reg20, small passive"


def test_names_keep_off_taken_nodes_and_picks(qtbot):
    layout = placed_layout()
    layout.nodes[reg(6)].update(type="Notable", name="Pick name")
    layout.nodes[reg(2)].update(x=2400.0, y=80.0)  # a taken node right under the pick
    c = make(qtbot, layout=layout)
    pin_font(c)
    c._user_view(c._pos(reg(6)), 0.25)
    ((box, _name),) = c._name_boxes(QRectF(c.rect()), c.fontMetrics(), [])
    assert box.bottom() < c.screen_pos(reg(6)).y()


def test_focus_frame_is_clear_of_tag_1(qtbot):
    c = make(qtbot)
    QApplication.sendEvent(c, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert c.focus_visible
    c.jump_to(*PAGE.next[0].nodes)
    tag = c._next_tags()[1][1]
    edge = c._half(reg(6)) + tc.FRAME_GAP + tc.FRAME_LINE + tc.FOCUS_GAP + tc.FRAME_LINE / 2
    assert not tag.intersects(tc._square(c.screen_pos(reg(6)), edge))


def gap_to(rect: QRectF, node: QPointF, half: float) -> float:
    dx = max(rect.left() - node.x(), node.x() - rect.right(), 0)
    dy = max(rect.top() - node.y(), node.y() - rect.bottom(), 0)
    return max(dx, dy) - half


def test_unset_tag_stays_beside_its_node(qtbot):
    crowd = (reg(1), reg(2), reg(3))
    page = TreePage(
        nodes=frozenset({*crowd, ATTRIBUTE}),
        off_guide=(*crowd, ATTRIBUTE),
        attributes_unset=(ATTRIBUTE, reg(2)),
    )
    c = make(qtbot, page)
    for zoom in (0.04, 0.06, 0.1, 0.3):
        c._user_view(c._pos(reg(2)), zoom)
        tags = c._unset_tags([])
        assert set(tags) == {ATTRIBUTE, reg(2)}
        for node, tag in tags.items():
            half = c._half(node)
            assert gap_to(tag, c.screen_pos(node), half) <= tc.UNSET_REACH + 1e-6
            assert not tag.intersects(tc._square(c.screen_pos(node), half + tc.BRACKET_GAP))
    c._user_view(c._pos(reg(2)), 0.039)
    assert not c._unset_tags([])


def test_whole_tree_fills_the_widget(qtbot):
    layout = placed_layout()
    for i, n in enumerate(layout.nodes.values()):
        n.update(x=(i % 9) * 3000.0, y=(i // 9) * 2000.0)  # about 24,000 x 18,000
    c = make(qtbot, layout=layout)
    c.whole_tree()
    xs = [c.screen_pos(n).x() for n in c._ids]
    assert max(xs) - min(xs) == pytest.approx(c.width() - 16, abs=1)


def test_far_out_the_guide_is_links_only(qtbot, monkeypatch):
    c = make(qtbot)
    drawn = []
    monkeypatch.setattr(
        c,
        "_nodes",
        lambda p, view, nodes, fill, line, width=0: drawn.extend(nodes if line == tc.IRON else ()),
    )
    c._user_view(c._pos(reg(5)), 0.041)
    c.grab()
    assert reg(9) in drawn
    drawn.clear()
    c._user_view(c._pos(reg(5)), 0.039)
    c.grab()
    assert not drawn and not c._guide_links.isEmpty()


def pin_font(widget) -> None:
    """Name boxes are as wide as their text: don't leave that to the machine's font."""
    font = widget.font()
    font.setPixelSize(12)
    widget.setFont(font)


def test_names_never_collide_and_next_picks_come_first(qtbot):
    layout = placed_layout()
    for k, i in enumerate((reg(2), reg(6), reg(9))):
        layout.nodes[i].update(type="Notable", name=f"A long notable name {i}", x=2400.0 + 40 * k)
    c = make(qtbot, layout=layout)
    pin_font(c)
    c._user_view(c._pos(reg(6)), 0.25)
    view = QRectF(c.rect())
    names = c._name_boxes(view, c.fontMetrics(), [])
    assert [text for _r, text in names] == [f"A long notable name {reg(6)}"]
    ((above, _name),) = c._name_boxes(view, c.fontMetrics(), [names[0][0]])
    assert above.bottom() < c.screen_pos(reg(6)).y()  # a pick's name may go above it
    ((side, _name),) = c._name_boxes(view, c.fontMetrics(), [names[0][0], above])
    assert side.left() > c.screen_pos(reg(6)).x()
    assert not c._name_boxes(view, c.fontMetrics(), [view])


def test_small_nodes(qtbot):
    c = make(qtbot)
    c._user_view(c._pos(reg(5)), 0.149)
    assert not c._shown(reg(30))
    c._user_view(c._pos(reg(5)), 0.15)
    assert c._shown(reg(30))
    c._user_view(c._pos(reg(5)), 0.02)
    assert c._half(reg(2)) == 2.5


def test_links_pob_never_draws_are_skipped(qtbot):
    layout = placed_layout()
    ends = lambda a, b: tc._drawn(layout, a, b)  # noqa: E731
    assert ends(reg(1), reg(2)) and ends(LICH_NODES[0], LICH_NODES[1])
    assert not ends(reg(1), reg(1))  # a loop
    assert not ends(reg(3), LICH_NODES[1])  # into an ascendancy
    assert not ends(CLASS_START, reg(1))  # out of a class start
    c = make(qtbot, TreePage(nodes=frozenset({CLASS_START, reg(1)})), layout=layout)
    assert c._taken_links.isEmpty()


def test_unpin(qtbot):
    c = make(qtbot)
    pinned = []
    c.jump_to(SOCKET)
    c.node_pinned.connect(pinned.append)
    c.unpin()
    c.unpin()
    assert c.pinned is None and pinned == [None]


# -- the limits of spec 3.3 --------------------------------------------------------------------


def big_layout():
    """About the real tree's size: 5,041 nodes and 10,000 links over 48,000 units."""
    base = make_layout()
    side = 71
    kinds = ["Normal", "Normal", "Notable", "Normal"]
    nodes = {
        y * side + x + 1: {
            "name": f"n{x}.{y}",
            "type": kinds[(x + y) % 4],
            "x": x * 690.0,
            "y": y * 690.0,
        }
        for y in range(side)
        for x in range(side)
    }
    edges = [(i, i + 1, 0) for i in nodes if i % side] + [
        (i, i + side, 0) for i in nodes if i + side in nodes
    ]
    return dataclasses.replace(base, nodes=nodes, edges=tuple(edges), bounds=(0, 0, 48300, 48300))


def working_set_mb() -> float:
    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (n, ctypes.c_size_t)
            for n in ("peak", "working", "a", "b", "c", "d", "pagefile", "peak_pagefile")
        ]

    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    info = Counters(cb=ctypes.sizeof(Counters))
    assert psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(info), info.cb)
    return info.working / 1e6


def median_ms(action, n=15) -> float:
    times = []
    timer = QElapsedTimer()
    for k in range(n):
        timer.start()
        action(k)
        times.append(timer.nsecsElapsed() / 1e6)
    return sorted(times)[n // 2]


def test_frame_wheel_and_memory_limits(qtbot):
    layout = big_layout()
    image = QImage(788, 700, QImage.Format.Format_ARGB32_Premultiplied)
    before = working_set_mb() if sys.platform == "win32" else 0.0
    c = tc.TreeCanvas()
    qtbot.addWidget(c)
    c.resize(788, 700)
    c.set_layout(layout)
    ids = frozenset(range(1, 71))
    c.set_page(TreePage(nodes=ids, guide_nodes=frozenset(range(1, 150))))
    c.show()
    wait(c, qtbot)
    c.whole_tree()

    def pan(k):
        c._pan(8 if k % 2 else -8, 0)
        c.render(image)

    def step(k):
        wheel(c, QPointF(394, 350), 1 if k % 2 == 0 else -1)
        c.render(image)

    frame, turn = median_ms(pan), median_ms(step)
    grown = working_set_mb() - before if before else 0.0
    print(f"\nframe {frame:.1f} ms, wheel {turn:.1f} ms, memory +{grown:.0f} MB")
    assert frame < FRAME_MAX_MS * SLOW
    assert turn < WHEEL_MAX_MS * SLOW
    assert grown < MEM_MAX_MB * 1.5


def has_colour(image: QImage, colour: str) -> bool:
    want = QColor(colour).rgb()
    return any(
        image.pixel(x, y) == want for y in range(image.height()) for x in range(image.width())
    )


def test_picks_that_cant_be_afforded_are_not_amber(qtbot):
    c = make(qtbot, dataclasses.replace(PAGE, attributes_unset=()))
    assert has_colour(c.grab().toImage(), theme.WARN)
    c.set_page(c._page, "Witch", "Lich", short={1, 2})
    image = c.grab().toImage()
    assert not has_colour(image, theme.WARN) and has_colour(image, theme.BONE_2)
    assert c._next_links.isEmpty() and not c._short_links.isEmpty()
    c.set_page(c._page, "Witch", "Lich")  # a new page: every pick is amber again
    assert has_colour(c.grab().toImage(), theme.WARN) and c._short_links.isEmpty()


@pytest.mark.parametrize("crowded", [False, True])
def test_tag_1_is_not_read_as_a_taken_node(qtbot, crowded):
    page = TreePage(nodes=frozenset({reg(20), reg(21), reg(22), reg(23)}), next=(PAGE.next[0],))
    c = make(qtbot, page)
    c._user_view(c._pos(reg(6)), 0.1)
    own = c.screen_pos(reg(6))
    first = c._next_tags()[1][1].center()
    spots = [first + (first - own) * 0.45]  # just past the tag
    if crowded:  # taken nodes all round: nowhere is better, and tag 1 still shows
        spots = [own + QPointF(dx, dy) * 34 for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    for node, spot in zip((reg(20), reg(21), reg(22), reg(23)), spots, strict=False):
        w = c._to_world(spot)
        c._layout.nodes[node].update(x=w.x(), y=w.y())
    c.set_page(page, "Witch", "Lich")
    mid = c._next_tags()[1][1].center()
    if not crowded:
        assert mid != first
        assert math.dist(mid.toTuple(), own.toTuple()) < math.dist(
            mid.toTuple(), c.screen_pos(reg(20)).toTuple()
        )


def test_a_tag_moves_off_the_taken_path(qtbot):
    page = TreePage(nodes=frozenset({reg(20), reg(21)}), next=(PAGE.next[0],))
    c = make(qtbot, page)
    c._user_view(c._pos(reg(6)), 0.1)
    first = c._next_tags()[1][1]
    out = first.center() - c.screen_pos(reg(6))
    across = QPointF(-out.y(), out.x()) / math.hypot(out.x(), out.y()) * 80
    for node, spot in ((reg(20), first.center() + across), (reg(21), first.center() - across)):
        w = c._to_world(spot)
        c._layout.nodes[node].update(x=w.x(), y=w.y())
    c.set_page(page, "Witch", "Lich")  # links are built from the positions
    moved = c._next_tags()[1][1]
    assert moved != first
    a, b = (c.screen_pos(n) for n in (reg(20), reg(21)))
    line = [a + (b - a) * (i / 200) for i in range(201)]
    assert not any(moved.contains(q) for q in line)


@pytest.mark.parametrize("hemmed_by", ["taken nodes", "taken path"])
def test_a_later_tag_with_no_clear_spot_is_left_out(qtbot, hemmed_by):
    ring = [reg(i) for i in range(20, 28)] if hemmed_by == "taken nodes" else []
    page = TreePage(nodes=frozenset(ring), next=PAGE.next)
    c = make(qtbot, page)
    target = c._pos(SOCKET)
    for i, node in enumerate(ring):  # world units are px / 0.1 at the zoom below
        turn = math.tau * i / len(ring)
        c._layout.nodes[node].update(
            x=target.x() + 240 * math.cos(turn), y=target.y() + 240 * math.sin(turn)
        )
    c.set_page(page, "Witch", "Lich")
    if hemmed_by == "taken path":  # a mesh of taken links round pick 2's target only
        for d in range(-800, 801, 60):
            for a, b in ((QPointF(d, -800), QPointF(d, 800)), (QPointF(-800, d), QPointF(800, d))):
                c._taken_segments.append(QLineF(target + a, target + b))
    c._user_view(target, 0.1)
    assert QRectF(c.rect()).contains(c.screen_pos(reg(6)))
    assert sorted(c._next_tags()) == [1]


def test_a_hover_frame_does_not_place_the_tags_again(qtbot):
    c = make(qtbot)
    placed = c._next_tags()
    c._set_hover(reg(8))
    assert c._next_tags() is placed
    c.zoom_in()
    assert c._next_tags() is not placed


def test_a_later_tag_moves_in_close_when_that_is_the_only_clear_spot(qtbot):
    ring = [reg(i) for i in range(20, 28)]
    page = TreePage(nodes=frozenset(ring), next=PAGE.next)
    c = make(qtbot, page)
    target = c._pos(SOCKET)
    c._user_view(target, 0.1)
    o, half = c.screen_pos(SOCKET), c._half(SOCKET)
    close = math.dist(o.toTuple(), c._tag_beside(o, half, (1, 0), tc.TAG_CLOSE).center().toTuple())
    # far enough from the close spots and no further: every spot at the usual gap is crowded
    half_turn = math.pi / len(ring)
    radius = close * math.cos(half_turn) + math.sqrt(
        (close + tc.TAG_CLEAR + 1) ** 2 - (close * math.sin(half_turn)) ** 2
    )
    for i, node in enumerate(ring):
        turn = half_turn * (2 * i + 1)
        spot = c._to_world(o + QPointF(math.cos(turn), math.sin(turn)) * radius)
        c._layout.nodes[node].update(x=spot.x(), y=spot.y())
    c.set_page(page, "Witch", "Lich")
    mid = c._next_tags()[2][1].center()
    assert math.dist(mid.toTuple(), o.toTuple()) == pytest.approx(close)


# -- movement: the kept picture and the tags ----------------------------------------------------


def mouse(canvas, kind, pos: QPointF, button, buttons):
    QApplication.sendEvent(
        canvas, QMouseEvent(kind, pos, pos, button, buttons, Qt.KeyboardModifier.NoModifier)
    )


def press(canvas, pos: QPointF):
    left = Qt.MouseButton.LeftButton
    mouse(canvas, QMouseEvent.Type.MouseButtonPress, pos, left, left)


def move(canvas, pos: QPointF, held: bool = True):
    buttons = Qt.MouseButton.LeftButton if held else Qt.MouseButton.NoButton
    mouse(canvas, QMouseEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton, buttons)


def release(canvas, pos: QPointF):
    left = Qt.MouseButton.LeftButton
    mouse(canvas, QMouseEvent.Type.MouseButtonRelease, pos, left, Qt.MouseButton.NoButton)


def counted(monkeypatch, canvas, name) -> list:
    """The arguments of every call of `canvas.name` from here on."""
    calls, real = [], getattr(canvas, name)

    def spy(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(canvas, name, spy)
    return calls


def tag_offsets(canvas) -> dict:
    return {
        k: (rect.center() - canvas.screen_pos(node)).toTuple()
        for k, (node, rect) in canvas._next_tags().items()
    }


def test_no_tag_is_placed_during_a_drag(qtbot, monkeypatch):
    c = make(qtbot)
    offsets = tag_offsets(c)
    placed = counted(monkeypatch, c, "_place_tags")
    press(c, QPointF(300, 300))
    for i in range(1, 6):
        move(c, QPointF(300 - 14 * i, 300 + 9 * i))
        c.repaint()
        assert tag_offsets(c) == {k: pytest.approx(v) for k, v in offsets.items()}
    assert not placed
    release(c, QPointF(230, 345))
    c.repaint()
    assert len(placed) == 1


def test_no_tag_is_placed_until_the_wheel_stops(qtbot, monkeypatch):
    c = make(qtbot)
    placed = counted(monkeypatch, c, "_place_tags")
    for _ in range(3):
        wheel(c, QPointF(300, 300), 1)
        c.repaint()
    assert not placed
    qtbot.waitUntil(lambda: not c._rest.isActive(), timeout=2000)
    c.repaint()
    assert len(placed) == 1


def test_a_drag_redraws_only_the_uncovered_edges(qtbot, monkeypatch):
    c = make(qtbot)
    drawn = counted(monkeypatch, c, "_paint_web")
    press(c, QPointF(300, 300))
    for i in range(1, 4):
        move(c, QPointF(300 + 20 * i, 300 - 12 * i))
        c.repaint()
    assert len(drawn) == 6  # a strip down one side and one along the other, each move
    assert all(clip.width() <= 24 or clip.height() <= 24 for _p, clip in drawn)


def test_wheel_and_hover_frames_do_not_draw_the_tree(qtbot, monkeypatch):
    c = make(qtbot)
    drawn = counted(monkeypatch, c, "_paint_web")
    c._set_hover(reg(4))
    c.repaint()
    assert not drawn
    wheel(c, QPointF(300, 300), 1)
    c.repaint()
    assert not drawn  # the picture is stretched until the wheel stops
    qtbot.waitUntil(lambda: not c._rest.isActive(), timeout=2000)
    c.repaint()
    assert len(drawn) == 1
    for _ in range(4):  # much further than a stretched picture can stand in for
        wheel(c, QPointF(300, 300), -1)
        c.repaint()
    assert len(drawn) == 2


@pytest.mark.parametrize("change", ["page", "size", "zoom", "scale"])
def test_the_kept_picture_is_renewed(qtbot, monkeypatch, change):
    c = make(qtbot)
    drawn = counted(monkeypatch, c, "_paint_web")
    c.repaint()
    assert not drawn
    if change == "page":
        c.set_page(TreePage(nodes=frozenset({CLASS_START, reg(1)})), "Witch", "Lich")
    elif change == "size":
        c.resize(600, 500)
    elif change == "zoom":
        c.zoom_in()
    else:
        monkeypatch.setattr(c, "devicePixelRatioF", lambda: 2.0)
    c.repaint()
    assert len(drawn) == 1


@pytest.mark.parametrize("how", ["drag", "wheel"])
def test_the_picture_at_rest_is_exact(qtbot, how):
    c = make(qtbot)
    if how == "drag":
        press(c, QPointF(300, 300))
        for i in range(1, 5):
            move(c, QPointF(300 + 17 * i, 300 + 23 * i))
            c.repaint()
        release(c, QPointF(368, 392))
    else:
        for notches in (1, 1, -1):
            wheel(c, QPointF(210, 180), notches)
            c.repaint()
        qtbot.waitUntil(lambda: not c._rest.isActive(), timeout=2000)
    c.repaint()
    shown = c.grab().toImage()
    c._kept = c._tags = None
    assert c.grab().toImage() == shown


def test_nothing_is_painted_hidden_or_idle_and_moves_make_one_repaint(qtbot, monkeypatch):
    c = make(qtbot)
    QApplication.processEvents()
    painted = counted(monkeypatch, c, "_settle")  # the first thing every paint does
    qtbot.wait(60)
    assert not painted
    press(c, QPointF(300, 300))
    for i in range(1, 8):
        move(c, QPointF(300 + 20 * i, 300))
    painted.clear()  # a move settles the view too: only count the paint from here
    QApplication.processEvents()
    assert len(painted) == 1
    release(c, QPointF(440, 300))
    QApplication.processEvents()
    c.hide()
    painted.clear()
    c.update()
    qtbot.wait(60)
    assert not painted


def held_cursor(canvas) -> bool:
    return canvas.cursor().shape() == Qt.CursorShape.ClosedHandCursor


@pytest.mark.parametrize("pinned", [None, SOCKET])
def test_a_wheel_pause_during_a_drag_does_not_make_the_release_a_click(qtbot, monkeypatch, pinned):
    c = make(qtbot)
    c._pin(pinned)
    press(c, QPointF(300, 300))
    move(c, QPointF(360, 340))
    wheel(c, QPointF(360, 340), 1)
    qtbot.waitUntil(lambda: not c._rest.isActive(), timeout=2000)
    c.repaint()
    placed = counted(monkeypatch, c, "_place_tags")
    # over a node when there is no pin to lose, over empty ground when there is one
    release(c, c.screen_pos(reg(4)) if pinned is None else QPointF(5, 5))
    c.repaint()
    assert c.pinned == pinned
    assert not c._moving() and not held_cursor(c)
    assert c._kept.exact and len(placed) == 1


@pytest.mark.parametrize("how", ["drag", "wheel"])
def test_hiding_ends_a_movement(qtbot, how):
    c = make(qtbot)
    if how == "drag":
        press(c, QPointF(300, 300))
        move(c, QPointF(360, 340))
        assert held_cursor(c)
    else:
        wheel(c, QPointF(300, 300), 1)
    c.repaint()
    c.hide()
    c.show()
    assert not c._moving() and c._press is None and not held_cursor(c)
    c.jump_to(SOCKET)  # pick 2
    c.grab()
    assert 2 in c._next_tags() and c._kept.exact


def test_a_lost_release_gives_the_cursor_back(qtbot):
    c = make(qtbot)
    press(c, QPointF(300, 300))
    move(c, QPointF(360, 340))
    move(c, QPointF(370, 345), held=False)
    assert not c._moving() and c._press is None and not held_cursor(c)


class Unfilled(QPixmap):
    """A new picture shows magenta wherever nothing paints it."""

    def __init__(self, *args):
        super().__init__(*args)
        self.fill(QColor("magenta"))


# sizes whose last device column and row are less than half covered at that scale
@pytest.mark.parametrize("scale, size", [(1.25, (785, 701)), (1.75, (787, 703))])
def test_the_kept_picture_has_no_unpainted_pixel(qtbot, monkeypatch, scale, size):
    monkeypatch.setattr(tc, "QPixmap", Unfilled)
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(size[0] + 2, size[1] + 2)
    c = tc.TreeCanvas(parent=host)
    monkeypatch.setattr(c, "devicePixelRatioF", lambda: scale)
    c.setGeometry(1, 1, *size)
    c.set_layout(placed_layout())
    c.set_page(PAGE, "Witch", "Lich")
    host.show()
    wait(c, qtbot)

    def unpainted() -> int:
        c.repaint()
        image = c._kept.picture.toImage()
        magenta = QColor("magenta").rgb()
        w, h = image.width(), image.height()
        edge = [(w - 1, y) for y in range(h)] + [(x, h - 1) for x in range(w)]
        return sum(image.pixel(x, y) == magenta for x, y in edge)

    assert unpainted() == 0
    pos = QPointF(300, 300)
    press(c, pos)
    for dx, dy in ((-40, -30), (25, 20), (-2000, 0)):  # both edges, and a whole redraw
        pos += QPointF(dx, dy)
        move(c, pos)
        assert unpainted() == 0
    release(c, pos)
    assert unpainted() == 0
    wheel(c, QPointF(300, 300), -1)  # stretched: the same picture, scaled
    assert unpainted() == 0
