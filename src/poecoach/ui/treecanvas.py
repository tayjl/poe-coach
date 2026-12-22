"""The passive tree drawing: one raster widget with pan, zoom, hit test and keyboard.

It draws a `TreeLayout` (the web) and a `TreePage` (what is taken, next, in the guide). Unknown
page fields draw nothing. The web paths are built once per layout on a pool thread, everything
else when the page changes. The tip, the key and the zoom buttons belong to the page.

The PC is busy beside the game, so the tree itself (background, web, links, nodes) is drawn
once into a kept picture: a drag scrolls it and draws the uncovered edges, a wheel zoom
stretches it, and at rest it is exact. The one timer only notices that the wheel stopped.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Any

from PySide6 import QtGui
from PySide6.QtCore import (
    QLineF,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    QSizeF,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAccessible,
    QAccessibleEvent,
    QColor,
    QFontMetrics,
    QHideEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QWidget

from poecoach.core.treepage import TreePage
from poecoach.tree.layout import TreeLayout
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.theme import (
    BONE,
    BONE_2,
    BONE_3,
    EMBER,
    GROUND,
    IRON,
    IRON_DIM,
    MOLTEN,
    PIT,
    WARN,
    Role,
    font,
)
from poecoach.ui.widgets import Job, JobSignals

# -- Sizes (screen px unless said), all in one place -----------------------------------------------

ZOOM_MIN, ZOOM_MAX = 0.014, 0.6  # px per world unit
ZOOM_STEP = 1.25  # per wheel notch or key press
OPEN_MIN, OPEN_MAX = 0.04, 0.35  # the opening view and Fit
OPEN_MARGIN = 0.06  # of the widget, each side
NO_TREE_ZOOM = 0.12
NAMES_ZOOM = 0.2
NAMES_MAX = 12
WEB_SMALL_ZOOM = 0.15  # below this the small web nodes are not drawn (nor hit)
DETAIL_ZOOM = 0.04  # below this: guide links only, no '?' tags
HIT_PX = 14
PAN_PX = 80
WHEEL_REST_MS = 150  # no notch for this long: the wheel zoom is over
STRETCH_MAX = 2.0  # a kept picture scaled further than this is drawn afresh
CELL = 2400  # world units
FACET_RAD = math.radians(7.5)
INSET_PAD = 14

# node type -> (k, min, max): half-size = clamp(k * zoom, min, max)
NODE_SIZE = {
    "Normal": (20, 1.25, 5.0),
    "Notable": (40, 2.5, 9.0),
    "Socket": (40, 2.5, 9.0),
    "Keystone": (58, 3.6, 12.0),
    "ClassStart": (80, 8.0, 12.0),
    "AscendClassStart": (40, 2.5, 9.0),
}
WEB_SCALE = 0.75
TAKEN_NOTABLE_MIN = 3.5
TAKEN_SMALL_MIN = 2.5
GUIDE_MIN = 3.5
NEXT_TARGET_MIN = 5.0

WEB_LINE = 1.0
TAKEN_LINE = 2.0
NEXT_LINE = 2.0
NEXT_DASH = (4.0, 3.0)
GUIDE_LINE = 2.0
NODE_LINE = 1.2
SOCKET_LINE = 1.5
BRACKET_LINE = 1.0
BRACKET_GAP = 3.0  # outside the node
FRAME_LINE = 2.0  # hover, pin, keyboard
FRAME_GAP = 4.0
FOCUS_GAP = 2.0  # outside the hover frame

TAG_SIZE = 16.0
TAG_CUT = 3.0
TAG_GAP = 6.0  # next-pick number: from its target
TAG_CLOSE = 1.0  # the gap when no spot further out is clear
TAG_CLEAR = 6.0  # and this much nearer to it than to any other pick's target
PICKS = 3  # the page lists three runs; the core sends every reachable one
UNSET_CLEAR = 12.0  # the '?' tag: from any other node's off-guide bracket
UNSET_REACH = 6.0  # the '?' tag: never further than this from its node
TIP_GAP = 16

_KINDS = {
    "Normal": "small passive",
    "Notable": "notable",
    "Keystone": "keystone",
    "Socket": "jewel socket",
    "ClassStart": "class start",
    "AscendClassStart": "ascendancy start",
}
_NAMED = ("Notable", "Keystone")
_ARROWS = {
    Qt.Key.Key_Left: (-1, 0),
    Qt.Key.Key_Right: (1, 0),
    Qt.Key.Key_Up: (0, -1),
    Qt.Key.Key_Down: (0, 1),
}
_AROUND = ((1, -1), (-1, -1), (1, 1), (-1, 1), (1, 0), (-1, 0), (0, -1), (0, 1))
_BETWEEN = ((-2, -1), (-2, 1), (2, -1), (2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2))


# -- Geometry (pure; safe off the GUI thread) ------------------------------------------------------


def _cell(x: float, y: float) -> tuple[int, int]:
    return (math.floor(x / CELL), math.floor(y / CELL))


def _points(layout: TreeLayout, a: int, b: int) -> list[QPointF]:
    """The edge a-b as a polyline: straight, or the shorter arc cut into facets."""
    na, nb = layout.nodes[a], layout.nodes[b]
    start, end = QPointF(na["x"], na["y"]), QPointF(nb["x"], nb["y"])
    centre = layout.arcs.get((min(a, b), max(a, b)))
    if centre is None:
        return [start, end]
    cx, cy = centre
    radius = math.hypot(na["x"] - cx, na["y"] - cy)
    t0 = math.atan2(na["y"] - cy, na["x"] - cx)
    sweep = math.remainder(math.atan2(nb["y"] - cy, nb["x"] - cx) - t0, math.tau)
    n = max(1, math.ceil(abs(sweep) / FACET_RAD - 1e-9))
    mid = [
        QPointF(
            cx + radius * math.cos(t0 + sweep * i / n), cy + radius * math.sin(t0 + sweep * i / n)
        )
        for i in range(1, n)
    ]
    return [start, *mid, end]


def _drawn(layout: TreeLayout, a: int, b: int) -> bool:
    """False for the links PoB never draws (they still count for pathing)."""
    na, nb = layout.nodes[a], layout.nodes[b]
    return (
        a != b
        and na.get("asc") == nb.get("asc")
        and not na.get("classStart")
        and not nb.get("classStart")
    )


def _add_line(path: QPainterPath, points: list[QPointF]) -> None:
    path.moveTo(points[0])
    for p in points[1:]:
        path.lineTo(p)


@dataclass
class _Cell:
    links: QPainterPath
    small: list[QPointF]  # small web nodes
    big: dict[str, QPolygonF]  # the other web nodes, by type
    rect: QRectF


@dataclass
class _Kept:
    """The tree as last drawn, and the view it shows."""

    picture: QPixmap
    size: QSize
    dpr: float
    zoom: float
    origin: QPointF  # where world (0, 0) is in it, widget px
    exact: bool  # False once scrolled: redrawn when the drag ends


def _build_web(layout: TreeLayout, ids: frozenset[int]) -> list[_Cell]:
    links: dict[tuple[int, int], QPainterPath] = defaultdict(QPainterPath)
    small: dict[tuple[int, int], list[QPointF]] = defaultdict(list)
    big: dict[tuple[int, int], dict[str, list[QPointF]]] = defaultdict(lambda: defaultdict(list))
    boxes: dict[tuple[int, int], list[float]] = {}

    def grow(key: tuple[int, int], x: float, y: float) -> None:
        box = boxes.setdefault(key, [x, y, x, y])
        box[0], box[1] = min(box[0], x), min(box[1], y)
        box[2], box[3] = max(box[2], x), max(box[3], y)

    for a, b, _orbit in layout.edges:
        if a in ids and b in ids and _drawn(layout, a, b):
            points = _points(layout, a, b)
            key = _cell(points[0].x(), points[0].y())
            _add_line(links[key], points)
            for p in points:
                grow(key, p.x(), p.y())
    for i in ids:
        n = layout.nodes[i]
        x, y = n["x"], n["y"]
        key = _cell(x, y)
        grow(key, x, y)
        if n["type"] == "Normal":
            small[key].append(QPointF(x, y))
        else:
            big[key][n["type"]].append(QPointF(x, y))
    return [
        _Cell(
            links.get(key, QPainterPath()),
            small.get(key, []),
            {kind: QPolygonF(pts) for kind, pts in big.get(key, {}).items()},
            # a flat cell must still intersect the view
            QRectF(x0, y0, x1 - x0, y1 - y0).adjusted(-1, -1, 1, 1),
        )
        for key, (x0, y0, x1, y1) in boxes.items()
    ]


def _shape(kind: str, x: float, y: float, h: float) -> QPolygonF:
    if kind == "Normal":
        pts = [(-h, -h), (h, -h), (h, h), (-h, h)]
    elif kind == "Keystone":
        c = h * 0.45
        pts = [(-c, -h), (c, -h), (h, -c), (h, c), (c, h), (-c, h), (-h, c), (-h, -c)]
    elif kind == "Socket":
        pts = [(-h / 2, -h), (h / 2, -h), (h, 0), (h / 2, h), (-h / 2, h), (-h, 0)]
    elif kind == "ClassStart":
        pts = [
            (
                (h if i % 2 == 0 else h * 0.55) * math.sin(i * math.pi / 8),
                -(h if i % 2 == 0 else h * 0.55) * math.cos(i * math.pi / 8),
            )
            for i in range(16)
        ]
    else:
        pts = [(0, -h), (h, 0), (0, h), (-h, 0)]
    return QPolygonF([QPointF(x + dx, y + dy) for dx, dy in pts])


def _crosses(line: QLineF, r: QRectF) -> bool:
    """Does the segment enter the rectangle?"""
    a, b = line.p1(), line.p2()
    if (
        max(a.x(), b.x()) < r.left()
        or min(a.x(), b.x()) > r.right()
        or max(a.y(), b.y()) < r.top()
        or min(a.y(), b.y()) > r.bottom()
    ):
        return False
    # the boxes overlap: it enters unless all four corners are on one side of the line
    d = b - a
    sides = [
        d.x() * (q.y() - a.y()) - d.y() * (q.x() - a.x())
        for q in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight())
    ]
    return min(sides) <= 0 <= max(sides)


def _square(c: QPointF, half: float) -> QRectF:
    return QRectF(c.x() - half, c.y() - half, 2 * half, 2 * half)


def _pen(colour: str, width: float, dash: tuple[float, float] | None = None) -> QPen:
    pen = QPen(QColor(colour), width)
    pen.setCosmetic(True)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin if dash is None else Qt.PenJoinStyle.MiterJoin)
    if dash:
        pen.setDashPattern([d / width for d in dash])
    return pen


class TreeCanvas(FocusVisible, QWidget):
    node_hovered = Signal(object)  # node id or None; also the keyboard cursor
    node_pinned = Signal(object)  # node id or None
    view_changed = Signal()  # pan, zoom or size: re-place the tip
    web_ready = Signal()  # the background paths have arrived

    def __init__(self, inset: bool = False, parent: QWidget | None = None) -> None:
        """`inset`: the ascendancy drawing, fitted to the widget, with no pan or zoom."""
        super().__init__(parent)
        self._inset = inset
        self._bg = PIT if inset else GROUND
        self._layout: TreeLayout | None = None
        self._page = TreePage()
        self._distances: Mapping[int, int] = {}
        self._short: frozenset[int] = frozenset()
        self._class: str | None = None
        self._asc: str | None = None
        self._ids: frozenset[int] = frozenset()  # the nodes this widget draws
        self._grid: dict[tuple[int, int], list[int]] = {}
        self._web: list[_Cell] = []
        self._all = QRectF()  # of the drawn nodes
        self._seq = 0
        self._signals = JobSignals()  # no parent: it must outlive the widget while a job runs
        self._signals.finished.connect(self._web_built)
        self._sprites: dict[tuple[str, int, int], QImage] = {}
        self._zoom = ZOOM_MIN
        self._centre = QPointF()
        self._needs_fit = True
        self._touched = False  # the user moved the view: a page refresh must not move it back
        self._hover: int | None = None
        self._pinned: int | None = None
        self._cursor: int | None = None
        self._press: QPointF | None = None
        self._last = QPointF()
        self._dragging = False
        self._rest = QTimer(self, singleShot=True, interval=WHEEL_REST_MS)
        self._rest.timeout.connect(self._end_move)
        self._index()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(self._name())

    # -- public -----------------------------------------------------------------------------------

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def pinned(self) -> int | None:
        return self._pinned

    @property
    def hovered(self) -> int | None:
        return self._hover

    def set_layout(self, layout: TreeLayout | None) -> None:
        if layout is self._layout:
            return
        self._layout = layout
        self._distances = {}
        self._touched = False
        self._hover = self._pinned = self._cursor = None
        self._rebuild()
        self.node_hovered.emit(None)
        self.node_pinned.emit(None)

    def set_page(
        self,
        page: TreePage | None,
        class_: str | None = None,
        ascendancy: str | None = None,
        *,
        distances: Mapping[int, int] | None = None,
        short: Collection[int] = (),
    ) -> None:
        """`class_` and `ascendancy` are the character's; the page does not carry them.
        `distances` is node id -> points needed to get it, for `describe`. `short` is the
        numbers (from 1) of the picks that can't be paid for: they are drawn grey."""
        page = page or TreePage()
        page = replace(page, next=page.next[:PICKS])
        self._distances: Mapping[int, int] = distances or {}
        self._short = frozenset(short)
        changed_class = class_ != self._class
        changed_asc = ascendancy != self._asc
        before = self._ascendancy() if self._inset else None
        self._page, self._class, self._asc = page, class_, ascendancy
        if changed_class or changed_asc:
            self._touched = False
            self._cursor = None
            self._pin(None)
        if self._inset and self._ascendancy() != before:
            self._rebuild()
        else:
            self._index()
        if self._inset or not self._touched:
            self._needs_fit = True
        self.setAccessibleName(self._name())
        if self._cursor is not None:
            self.setAccessibleDescription(self.describe(self._cursor))
        self.update()

    def fit(self) -> None:
        """The taken and next nodes; with no tree, the class start. The inset: all of itself."""
        self._needs_fit = False
        self._touched = False
        if self._layout is None:
            return
        if self._inset:
            self._frame_nodes(self._ids, pad=INSET_PAD)
        else:
            want = {n for n in self._page.nodes if n in self._ids}
            want |= {n for run in self._page.next for n in run.nodes if n in self._ids}
            if want:
                start = self._start()
                if start is not None:
                    want.add(start)
                self._frame_nodes(want, pad=None)
            elif self._start() is not None:
                self._set_view(self._pos(self._start()), NO_TREE_ZOOM)
            else:
                self._set_view(self._all.center(), self._floor())
        self._moved()

    def whole_tree(self) -> None:
        if self._inset or not self._ids:
            return
        self._user_view(self._all.center(), self._floor())

    def zoom_in(self) -> None:
        self._zoom_at(QPointF(self.rect().center()), ZOOM_STEP)

    def zoom_out(self) -> None:
        self._zoom_at(QPointF(self.rect().center()), 1 / ZOOM_STEP)

    def jump_to(self, *nodes: int, pin: bool = True) -> None:
        """Centre these nodes (a run, target last), zooming out only if they do not fit,
        and pin the last one. Nodes this widget does not draw are ignored."""
        found = [n for n in nodes if n in self._ids]
        if not found:
            return
        self._settle()
        if not self._inset:
            box = self._extent(found)
            zoom = min(self._zoom, self._zoom_for(box, None))
            self._user_view(box.center(), max(zoom, self._floor()))
        self._cursor = found[-1]
        if pin:
            self._pin(found[-1])
        self._announce()
        self.update()

    def unpin(self) -> None:
        self._pin(None)

    def screen_pos(self, node: int) -> QPointF:
        self._settle()
        return self._to_screen(self._pos(node))

    def node_at(self, pos: QPointF) -> int | None:
        """The nearest drawn node within HIT_PX."""
        if self._layout is None:
            return None
        self._settle()
        at = self._to_world(pos)
        reach = HIT_PX / self._zoom
        best, best_d = None, reach
        x0, y0 = _cell(at.x() - reach, at.y() - reach)
        x1, y1 = _cell(at.x() + reach, at.y() + reach)
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                for i in self._grid.get((cx, cy), ()):
                    n = self._layout.nodes[i]
                    d = math.hypot(n["x"] - at.x(), n["y"] - at.y())
                    if d <= best_d and self._shown(i):
                        best, best_d = i, d
        return best

    def tip_pos(self, node: int, size: QSize) -> QPoint:
        """Where a tip of `size` goes, in this widget's coordinates: TIP_GAP from the node and
        its number tag, inside the widget, on the side covering the fewest taken nodes."""
        self._settle()
        c = self._to_screen(self._pos(node))
        keep = _square(c, self._half(node) + FRAME_GAP + FOCUS_GAP)
        for target, rect in self._next_tags().values():
            if target == node:
                keep = keep.united(rect)
        w, h = size.width(), size.height()
        sides = (
            (keep.right() + TIP_GAP, c.y() - h / 2),
            (keep.left() - TIP_GAP - w, c.y() - h / 2),
            (c.x() - w / 2, keep.bottom() + TIP_GAP),
            (c.x() - w / 2, keep.top() - TIP_GAP - h),
        )
        taken = [self._to_screen(self._pos(n)) for n in self._page.nodes if n in self._ids]
        clear = keep.adjusted(1 - TIP_GAP, 1 - TIP_GAP, TIP_GAP - 1, TIP_GAP - 1)

        def cost(side: tuple[float, float]) -> tuple[bool, int, QPoint]:
            x = min(max(side[0], 0), max(0, self.width() - w))
            y = min(max(side[1], 0), max(0, self.height() - h))
            r = QRectF(x, y, w, h)
            return (
                r.intersects(clear),
                sum(r.contains(p) for p in taken),
                QPoint(round(x), round(y)),
            )

        return min((cost(s) for s in sides), key=lambda t: t[:2])[2]

    def describe(self, node: int) -> str:
        """ "Name, notable, next pick 1, 4 points away": only what the page knows."""
        if self._layout is None or node not in self._layout.nodes:
            return ""
        n = self._layout.nodes[node]
        parts = [n.get("name") or "Unnamed", _KINDS.get(n["type"], n["type"].lower())]
        p = self._page
        pick = next((k for k, r in enumerate(p.next, 1) if node in r.nodes), None)
        if pick:
            parts.append(f"next pick {pick}")
        elif node in p.nodes:
            parts.append("from game log" if node in p.log_only else "taken")
            if node in p.off_guide:
                parts.append("off guide")
            if node in p.attributes_unset:
                parts.append("choice unset")
        elif node in p.guide_nodes:
            parts.append("in the guide")
        count = self._distances.get(node)
        if count is not None:
            parts.append(f"{count} point{'s' if count != 1 else ''} away")
        return ", ".join(parts)

    # -- state ------------------------------------------------------------------------------------

    def _ascendancy(self) -> str | None:
        if self._asc or self._layout is None:
            return self._asc
        nodes = self._layout.nodes
        return next(
            (nodes[i]["asc"] for i in sorted(self._page.nodes) if nodes.get(i, {}).get("asc")), None
        )

    def _rebuild(self) -> None:
        layout = self._layout
        ids: frozenset[int] = frozenset()
        if layout is not None:
            if self._inset:
                asc = self._ascendancy()
                if asc:
                    ids = frozenset(i for i, n in layout.nodes.items() if n.get("asc") == asc)
            else:
                ids = frozenset(i for i, n in layout.nodes.items() if not n.get("asc"))
        self._ids = ids
        self._grid = defaultdict(list)
        for i in ids:
            n = layout.nodes[i]
            self._grid[_cell(n["x"], n["y"])].append(i)
        self._all = self._extent(ids) if ids else QRectF()
        self._web = []
        self._seq += 1
        self._needs_fit = True
        self._index()
        if ids:
            # the closure must not hold the widget: it may be dropped while the job runs
            QThreadPool.globalInstance().start(
                Job(str(self._seq), lambda: _build_web(layout, ids), self._signals)
            )
        self.update()

    def _web_built(self, tag: str, web: Any, error: Exception | None) -> None:
        if tag != str(self._seq):
            return  # the layout changed meanwhile
        if error is not None:
            raise error
        self._web = web
        self._kept = None
        self.update()
        self.web_ready.emit()

    def _world_rect(self, r: QRectF) -> QRectF:
        return QRectF(self._to_world(r.topLeft()), self._to_world(r.bottomRight()))

    def _index(self) -> None:
        """Everything that follows from the page, so a frame only draws it."""
        self._tags: tuple[tuple, dict, dict[int, QPointF]] | None = None  # view, tags, offsets
        self._kept: _Kept | None = None
        p, layout, ids = self._page, self._layout, self._ids
        self._taken_links, self._guide_links = QPainterPath(), QPainterPath()
        self._next_links, self._short_links = QPainterPath(), QPainterPath()
        self._taken_segments: list[QLineF] = []  # the taken links, for placing the tags
        self._taken = p.nodes & ids
        self._next_nodes = {n for r in p.next for n in r.nodes if n in ids}
        paid = {n for k, r in enumerate(p.next, 1) if k not in self._short for n in r.nodes}
        self._short_nodes = self._next_nodes - paid
        self._guide = (p.guide_nodes & ids) - self._taken - self._next_nodes
        self._targets = {r.nodes[-1] for r in p.next}
        self._own_start = self._start()
        if layout is None:
            return
        adj: dict[int, list[int]] = defaultdict(list)
        start = {self._own_start} - {None}
        have = self._taken | start if self._taken else set()
        planned = self._guide | self._next_nodes | self._taken | start
        for a, b, _orbit in layout.edges:
            if a not in ids or b not in ids:
                continue
            adj[a].append(b)
            adj[b].append(a)
            if not _drawn(layout, a, b):
                continue
            if a in have and b in have:
                points = _points(layout, a, b)
                _add_line(self._taken_links, points)
                self._taken_segments += map(QLineF, points, points[1:])
            elif a in planned and b in planned and (a in self._guide or b in self._guide):
                _add_line(self._guide_links, _points(layout, a, b))
        self._came_from: dict[int, int] = {}  # run target -> the node its path arrives from
        owned = set(self._taken) | start
        for k, run in enumerate(p.next, 1):
            links = self._short_links if k in self._short else self._next_links
            prev = next((m for m in sorted(adj[run.nodes[0]]) if m in owned), None)
            for n in run.nodes:
                if prev is not None and n in adj[prev]:
                    if _drawn(layout, prev, n):
                        _add_line(links, _points(layout, prev, n))
                    if n == run.nodes[-1]:
                        self._came_from[n] = prev
                prev = n
            owned.update(run.nodes)

    def _start(self) -> int | None:
        """The character's start node here: the class start, or the inset's ascendancy start."""
        if self._layout is None:
            return None
        for i in sorted(self._ids):
            n = self._layout.nodes[i]
            if self._inset:
                if n.get("ascStart"):
                    return i
            elif self._class in (n.get("classStart") or ()) or (
                self._class is None and n.get("classStart") and i in self._page.nodes
            ):
                return i
        return None

    def _name(self) -> str:
        parts = ["Ascendancy tree" if self._inset else "Passive tree"]
        p = self._page
        if self._inset:
            if p.asc_used is not None:
                parts.append(f"{p.asc_used} taken")
        else:
            if p.used is not None:
                parts.append(f"{p.used} taken")
            if p.left is not None:
                parts.append(f"{p.left} left")
        return ", ".join(parts)

    def _announce(self) -> None:
        if self._cursor is None:
            return
        text = self.describe(self._cursor)
        self.setAccessibleDescription(text)
        if not QAccessible.isActive():
            return
        announce = getattr(QtGui, "QAccessibleAnnouncementEvent", None)
        event = (
            announce(self, text)
            if announce
            else QAccessibleEvent(self, QAccessible.Event.DescriptionChanged)
        )
        QAccessible.updateAccessibility(event)

    # -- view -------------------------------------------------------------------------------------

    def _pos(self, node: int) -> QPointF:
        n = self._layout.nodes[node]
        return QPointF(n["x"], n["y"])

    def _extent(self, nodes) -> QRectF:
        xs = [self._layout.nodes[i]["x"] for i in nodes]
        ys = [self._layout.nodes[i]["y"] for i in nodes]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def _zoom_for(self, box: QRectF, pad: int | None) -> float:
        w = self.width() - 2 * (pad if pad is not None else self.width() * OPEN_MARGIN)
        h = self.height() - 2 * (pad if pad is not None else self.height() * OPEN_MARGIN)
        return min(
            max(w, 1) / box.width() if box.width() else ZOOM_MAX,
            max(h, 1) / box.height() if box.height() else ZOOM_MAX,
        )

    def _frame_nodes(self, nodes, pad: int | None) -> None:
        if not nodes:
            return
        box = self._extent(nodes)
        zoom = self._zoom_for(box, pad)
        if pad is None:
            zoom = min(max(zoom, min(OPEN_MIN, self._floor())), OPEN_MAX)
        self._set_view(box.center(), zoom)

    def _floor(self) -> float:
        """The zoom at which the whole tree just fits the widget."""
        if not self._ids:
            return ZOOM_MIN
        return min(ZOOM_MAX, self._zoom_for(self._all, 8))

    def _set_view(self, centre: QPointF, zoom: float) -> None:
        self._centre, self._zoom = QPointF(centre), zoom

    def _user_view(self, centre: QPointF, zoom: float) -> None:
        if self._ids:
            box = self._all  # never lose the tree off screen
            centre = QPointF(
                min(max(centre.x(), box.left()), box.right()),
                min(max(centre.y(), box.top()), box.bottom()),
            )
        self._set_view(centre, zoom)
        self._needs_fit = False
        self._touched = True
        self._moved()

    def _moved(self) -> None:
        self.update()
        self.view_changed.emit()

    def _settle(self) -> None:
        if self._needs_fit and self._layout is not None:
            self.fit()

    def _to_screen(self, p: QPointF) -> QPointF:
        return (p - self._centre) * self._zoom + QPointF(self.width() / 2, self.height() / 2)

    def _to_world(self, p: QPointF) -> QPointF:
        return (p - QPointF(self.width() / 2, self.height() / 2)) / self._zoom + self._centre

    def _zoom_at(self, pos: QPointF, factor: float) -> None:
        if self._inset or not self._ids:
            return
        self._settle()
        zoom = min(max(self._zoom * factor, self._floor()), ZOOM_MAX)
        if zoom == self._zoom:
            return
        anchor = self._to_world(pos)
        offset = pos - QPointF(self.width() / 2, self.height() / 2)
        self._user_view(anchor - offset / zoom, zoom)

    def _pan(self, dx: float, dy: float) -> None:
        """Move the view by screen px."""
        if not self._inset and self._ids:
            self._user_view(self._centre + QPointF(dx, dy) / self._zoom, self._zoom)

    # -- sizes ------------------------------------------------------------------------------------

    def _shown(self, node: int) -> bool:
        return (
            self._inset
            or self._zoom >= WEB_SMALL_ZOOM
            or self._layout.nodes[node]["type"] != "Normal"
            or node in self._taken
            or node in self._guide
            or node in self._next_nodes
        )

    def _base_half(self, kind: str) -> float:
        k, lo, hi = NODE_SIZE.get(kind, NODE_SIZE["Normal"])
        return min(max(k * self._zoom, lo), hi)

    def _half(self, node: int) -> float:
        kind = self._layout.nodes[node]["type"]
        h = self._base_half(kind)
        if node in self._next_nodes:
            return max(h, NEXT_TARGET_MIN if node in self._targets else GUIDE_MIN)
        if node in self._taken:
            least = {"Notable": TAKEN_NOTABLE_MIN, "Normal": TAKEN_SMALL_MIN}.get(kind, 0)
            return max(h, least)
        if node in self._guide:
            return max(h, GUIDE_MIN)
        if node == self._own_start or kind == "ClassStart":
            return h
        return h * WEB_SCALE

    def _tag_beside(
        self, c: QPointF, half: float, direction: tuple[float, float], gap: float
    ) -> QRectF:
        """A tag `gap` off the node's box along the direction's main axis, kept in the widget."""
        dx, dy = direction
        reach = (half + gap + TAG_SIZE / 2) / max(abs(dx), abs(dy))
        return self._kept_inside(_square(c + QPointF(dx, dy) * reach, TAG_SIZE / 2))

    def _pick_colour(self, k: int) -> str:
        return BONE_2 if k in self._short else WARN

    def _next_tags(self) -> dict[int, tuple[int, QRectF]]:
        """The number tags, placed again only when something they depend on has moved: a hover
        frame reuses them, and while the view is being moved each keeps its place beside its
        target. A new page or layout clears them (`_index`)."""
        if self._moving() and self._tags is not None:
            return self._carried_tags()
        cursor = self._cursor if self.focus_visible and self._cursor in self._ids else None
        view = (self.size(), self._to_screen(QPointF()), self._to_screen(QPointF(1000, 0)), cursor)
        if self._tags is None or self._tags[0] != view:
            tags = self._place_tags()
            offsets = {
                k: rect.center() - self._to_screen(self._pos(node))
                for k, (node, rect) in tags.items()
            }
            self._tags = view, tags, offsets
        return self._tags[1]

    def _carried_tags(self) -> dict[int, tuple[int, QRectF]]:
        """The placed tags moved with their targets; one left out stays out until the rest."""
        _view, tags, offsets = self._tags
        view = QRectF(self.rect())
        out = {}
        for k, run in enumerate(self._page.next, 1):
            node = run.nodes[-1]
            # pick 1 is always tagged, also when it has just come into view
            if node not in self._ids or (k not in tags and k != 1):
                continue
            c = self._to_screen(self._pos(node))
            if not view.contains(c):
                continue
            if k in offsets:
                out[k] = (node, self._kept_inside(_square(c + offsets[k], TAG_SIZE / 2)))
            else:
                out[k] = (node, self._tag_beside(c, self._half(node), _AROUND[0], TAG_GAP))
        return out

    def _kept_inside(self, r: QRectF) -> QRectF:
        r.moveLeft(min(max(r.left(), 1), self.width() - 1 - TAG_SIZE))
        r.moveTop(min(max(r.top(), 1), self.height() - 1 - TAG_SIZE))
        return r

    def _place_tags(self) -> dict[int, tuple[int, QRectF]]:
        """Run number -> (target, its tag). A tag must be clearly nearer its own target than
        any other pick's, and cover no tag or target. A 2 or 3 must also be clearly nearer
        its target than any taken node and cover no taken node or link, or it is left out
        (the list beside the map names it). Pick 1 is always tagged."""
        view = QRectF(self.rect())
        at = {
            k: (run.nodes[-1], self._to_screen(self._pos(run.nodes[-1])))
            for k, run in enumerate(self._page.next, 1)
            if run.nodes[-1] in self._ids
        }
        targets = [_square(c, self._half(t) + 1) for t, c in at.values()]
        frame = []
        if self.focus_visible and self._cursor in self._ids:
            half = self._half(self._cursor) + FRAME_GAP + FRAME_LINE + FOCUS_GAP + FRAME_LINE / 2
            frame = [_square(self._to_screen(self._pos(self._cursor)), half)]
        out: dict[int, tuple[int, QRectF]] = {}
        placed: list[QRectF] = []
        owned = self._taken | ({self._own_start} - {None} if self._taken else set())
        taken = [(n, self._to_screen(self._pos(n))) for n in owned]
        taken = [(n, c) for n, c in taken if view.contains(c)]
        blocks = [_square(c, self._half(n)) for n, c in taken]
        for k, (target, c) in at.items():
            if not view.contains(c):
                continue
            directions = list(_AROUND)
            prev = self._came_from.get(target)
            if prev is not None:
                away = self._pos(target) - self._pos(prev)
                if away.x() or away.y():
                    directions.insert(0, (away.x(), away.y()))
            half = self._half(target)
            rects = [
                self._tag_beside(c, half, d, TAG_GAP + extra)
                for extra in (0, 4, 8, 16, 24)
                for d in directions
            ]
            # last resort: close in, and between the eight ways too
            rects += [self._tag_beside(c, half, d, TAG_CLOSE) for d in (*directions, *_BETWEEN)]
            others = [o for t, o in at.values() if t != target]

            def lead(r: QRectF, c: QPointF = c, others: list[QPointF] = others) -> float:
                """How much nearer the tag is to its own target than to the next one."""
                mid = r.center()
                own = math.hypot(mid.x() - c.x(), mid.y() - c.y())
                near = (math.hypot(mid.x() - o.x(), mid.y() - o.y()) for o in others)
                return min(near, default=math.inf) - own

            held = [o for n, o in taken if n != target]

            def alone(r: QRectF, c: QPointF = c, held: list[QPointF] = held) -> bool:
                """Nearer its own target than any taken node, so it can't read as that one's."""
                mid = r.center()
                own = math.hypot(mid.x() - c.x(), mid.y() - c.y()) + TAG_CLEAR
                return all(math.hypot(mid.x() - o.x(), mid.y() - o.y()) >= own for o in held)

            # only what a tag of this pick could cover: the whole tree is far too much to ask
            reach = QRectF(rects[0])
            for r in rects:
                reach = reach.united(r)
            covers = [b for b in blocks if b.intersects(reach)]
            area = self._world_rect(reach)
            lines = [line for line in self._taken_segments if _crosses(line, area)]

            def bare(r: QRectF, covers: list[QRectF] = covers, lines: list[QLineF] = lines) -> bool:
                """Covers no taken node and no taken link."""
                if any(r.intersects(b) for b in covers):
                    return False
                world = self._world_rect(r)
                return not any(_crosses(x, world) for x in lines)

            # in order of preference, the focus frame giving way first; stops at a good one
            tiers = (placed + targets + frame, placed + targets)
            spots = (
                r
                for tier in tiers
                for r in rects
                if not any(r.intersects(x) for x in tier) and lead(r) >= TAG_CLEAR
            )
            seen: list[QRectF] = []
            rect = None
            for r in spots:
                if alone(r) and bare(r):
                    rect = r
                    break
                seen.append(r)
            if rect is None:
                if k != 1:
                    continue
                seen.sort(key=lambda r: not alone(r))  # stable: equals keep their order
                free = [r for r in rects if not any(r.intersects(x) for x in tiers[1])]
                rect = next((r for r in seen if bare(r)), None) or (
                    seen[0] if seen else max(free or rects, key=lead)
                )
            out[k] = (target, rect)
            placed.append(rect.adjusted(-1, -1, 1, 1))
        return out

    def _unset_tags(self, next_tags: list[QRectF]) -> dict[int, QRectF]:
        """Unset node -> its '?' tag, at most UNSET_REACH from it."""
        unset = [n for n in self._page.attributes_unset if n in self._ids]
        if not unset or (not self._inset and self._zoom < DETAIL_ZOOM):
            return {}
        brackets = {
            n: _square(self._to_screen(self._pos(n)), self._half(n) + BRACKET_GAP)
            for n in self._page.off_guide
            if n in self._ids
        }
        keep_off = list(next_tags)
        keep_off += [
            _square(self._to_screen(self._pos(n)), self._half(n) + 1)
            for n in self._targets
            if n in self._ids
        ]
        out = {}
        view = QRectF(self.rect())
        for n in unset:
            c = self._to_screen(self._pos(n))
            if not view.contains(c):
                continue
            own = [brackets[n]] if n in brackets else []
            gaps = (BRACKET_GAP + 1, UNSET_REACH) if own else (2, 4, UNSET_REACH)
            rects = [self._tag_beside(c, self._half(n), d, g) for g in gaps for d in _AROUND]
            wide = UNSET_CLEAR
            others = [b.adjusted(-wide, -wide, wide, wide) for m, b in brackets.items() if m != n]
            out[n] = next(
                (
                    r
                    for avoid in (keep_off + own + others, keep_off + own, keep_off)
                    for r in rects
                    if not any(r.intersects(a) for a in avoid)
                ),
                rects[0],
            )
            keep_off.append(out[n])
        return out

    # -- painting ---------------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        self._settle()
        p = QPainter(self)
        if self._layout is None or not self._ids:
            p.fillRect(event.rect(), QColor(self._bg))
        else:
            self._paint_tree(p)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            self._paint_marks(p)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 0)
        p.end()

    def _paint_tree(self, p: QPainter) -> None:
        """Everything under the marks, by way of the kept picture."""
        dpr = self.devicePixelRatioF()
        origin = self._to_screen(QPointF())
        kept = self._kept
        if kept is not None and (kept.size, kept.dpr) == (self.size(), dpr):
            if kept.zoom == self._zoom:
                if kept.origin == origin and (kept.exact or self._moving()):
                    p.drawPixmap(0, 0, kept.picture)
                    return
                if self._dragging:
                    self._scroll(kept, origin)
                    p.drawPixmap(0, 0, kept.picture)
                    return
            elif self._rest.isActive():
                ratio = self._zoom / kept.zoom
                if 1 / STRETCH_MAX <= ratio <= STRETCH_MAX:
                    p.fillRect(self.rect(), QColor(self._bg))
                    at = origin - kept.origin * ratio
                    size = QSizeF(kept.picture.size()) / dpr * ratio
                    p.drawPixmap(QRectF(at, size), kept.picture, QRectF(kept.picture.rect()))
                    return
        picture = QPixmap(math.ceil(self.width() * dpr), math.ceil(self.height() * dpr))
        picture.setDevicePixelRatio(dpr)
        # rounded up in size: at 1.25 or 1.75 the drawing may not reach the last row or column
        picture.fill(QColor(self._bg))
        self._draw_tree(picture, QRectF(self.rect()))
        self._kept = _Kept(picture, self.size(), dpr, self._zoom, origin, True)
        p.drawPixmap(0, 0, picture)

    def _scroll(self, kept: _Kept, origin: QPointF) -> None:
        """Move the kept picture by whole device px and draw the strips that uncovers."""
        dx = round((origin.x() - kept.origin.x()) * kept.dpr)
        dy = round((origin.y() - kept.origin.y()) * kept.dpr)
        if not dx and not dy:
            return
        # what rounding leaves over is carried to the next move, so it never adds up
        kept.origin += QPointF(dx, dy) / kept.dpr
        kept.exact = False
        w, h = self.width(), self.height()
        x, y = dx / kept.dpr, dy / kept.dpr
        if abs(x) >= w or abs(y) >= h:
            self._draw_tree(kept.picture, QRectF(0, 0, w, h))
            return
        kept.picture.scroll(dx, dy, kept.picture.rect())
        if dx:  # a px over, so no seam is left at a fractional display scale
            self._draw_tree(kept.picture, QRectF(0 if dx > 0 else w + x - 1, 0, abs(x) + 1, h))
        if dy:
            self._draw_tree(kept.picture, QRectF(0, 0 if dy > 0 else h + y - 1, w, abs(y) + 1))

    def _draw_tree(self, picture: QPixmap, clip: QRectF) -> None:
        p = QPainter(picture)
        p.setClipRect(clip)
        p.fillRect(clip, QColor(self._bg))
        self._paint_web(p, clip)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._paint_links(p)
        self._paint_state(p, clip.adjusted(-30, -30, 30, 30))
        p.end()

    def _world(self) -> QTransform:
        o = self._to_screen(QPointF())
        return QTransform(self._zoom, 0, 0, self._zoom, o.x(), o.y())

    def _sprite(self, kind: str, half: float) -> QImage:
        dpr = self.devicePixelRatioF()
        key = (kind, round(half * 4), round(dpr * 100))
        img = self._sprites.get(key)
        if img is None:
            if len(self._sprites) > 64:
                self._sprites.clear()
            side = math.ceil(2 * half) + 3
            img = QImage(
                round(side * dpr), round(side * dpr), QImage.Format.Format_ARGB32_Premultiplied
            )
            img.setDevicePixelRatio(dpr)
            img.fill(Qt.GlobalColor.transparent)
            q = QPainter(img)
            q.setPen(_pen(IRON_DIM, 1))
            q.setBrush(QColor(self._bg))
            q.drawPolygon(_shape(kind, side / 2, side / 2, half))
            q.end()
            self._sprites[key] = img
        return img

    def _paint_web(self, p: QPainter, clip: QRectF) -> None:
        view = self._world_rect(clip).adjusted(*(s * 16 / self._zoom for s in (-1, -1, 1, 1)))
        cells = [c for c in self._web if c.rect.intersects(view)]
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        world = self._world()
        p.setTransform(world)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(IRON_DIM, WEB_LINE))
        for c in cells:
            p.drawPath(c.links)
        if self._inset or self._zoom >= WEB_SMALL_ZOOM:
            dots = _pen(IRON_DIM, 2 * self._base_half("Normal") * WEB_SCALE)
            dots.setCapStyle(Qt.PenCapStyle.SquareCap)
            p.setPen(dots)
            for c in cells:
                if c.small:
                    p.drawPoints(c.small)
        p.resetTransform()
        # mapped in one call per cell: per-node Python work is what a frame can't afford
        sprites: dict[str, tuple[QImage, QPointF]] = {}
        for c in cells:
            for kind, points in c.big.items():
                if kind not in sprites:
                    half = self._base_half(kind) * (1 if kind == "ClassStart" else WEB_SCALE)
                    img = self._sprite(kind, half)
                    side = img.width() / img.devicePixelRatio()
                    sprites[kind] = (img, QPointF(side / 2, side / 2))
                img, off = sprites[kind]
                for at in world.map(points).translated(-off):
                    p.drawImage(at, img)

    def _paint_links(self, p: QPainter) -> None:
        p.setTransform(self._world())
        p.setBrush(Qt.BrushStyle.NoBrush)
        for path, pen in (
            (self._guide_links, _pen(IRON, GUIDE_LINE)),
            (self._taken_links, _pen(BONE_2, TAKEN_LINE)),
            (self._short_links, _pen(BONE_2, NEXT_LINE, NEXT_DASH)),
            (self._next_links, _pen(WARN, NEXT_LINE, NEXT_DASH)),
        ):
            p.setPen(pen)
            p.drawPath(path)
        p.resetTransform()

    def _nodes(
        self,
        p: QPainter,
        view: QRectF,
        nodes,
        fill: str,
        line: str | None,
        width: float = NODE_LINE,
    ) -> None:
        p.setPen(Qt.PenStyle.NoPen if line is None else _pen(line, width))
        p.setBrush(QColor(fill))
        world = self._world()
        for n in nodes:
            node = self._layout.nodes[n]
            c = world.map(QPointF(node["x"], node["y"]))
            if view.contains(c):
                p.drawPolygon(_shape(node["type"], c.x(), c.y(), self._half(n)))

    def _paint_state(self, p: QPainter, view: QRectF) -> None:
        if self._inset or self._zoom >= DETAIL_ZOOM:
            self._nodes(p, view, self._guide, self._bg, IRON)
        log_only = self._taken.intersection(self._page.log_only)
        have = set(self._taken)
        if self._own_start is not None:
            have.add(self._own_start)
        have -= log_only
        sockets = {n for n in have if self._layout.nodes[n]["type"] == "Socket"}
        self._nodes(p, view, have - sockets, BONE, None)
        self._nodes(p, view, sockets, self._bg, BONE, SOCKET_LINE)
        self._nodes(p, view, log_only, self._bg, BONE)
        for nodes, colour in (
            (self._short_nodes, BONE_2),
            (self._next_nodes - self._short_nodes, WARN),
        ):
            self._nodes(p, view, nodes - self._taken, self._bg, colour, SOCKET_LINE)

    def _paint_marks(self, p: QPainter) -> None:
        view = QRectF(self.rect()).adjusted(-30, -30, 30, 30)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(_pen(BONE_3, BRACKET_LINE))
        for n in self._page.off_guide:
            if n in self._ids:
                half = self._half(n) + BRACKET_GAP
                p.drawRect(_square(self._to_screen(self._pos(n)), half))

        number = font(Role.SMALL)
        number.setWeight(number.Weight.DemiBold)
        next_tags = self._next_tags()
        numbered = [r for _t, r in next_tags.values()]
        tags = [("?", r, WARN) for r in self._unset_tags(numbered).values()]
        tags += [
            (str(k), rect, self._pick_colour(k))
            for k, (_target, rect) in reversed(next_tags.items())
        ]
        p.setFont(number)
        for text, r, colour in tags:
            x0, y0, x1, y1, c = r.left(), r.top(), r.right(), r.bottom(), TAG_CUT
            corners = ((x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c))
            corners += ((x1 - c, y1), (x0 + c, y1), (x0, y1 - c), (x0, y0 + c))
            p.setPen(_pen(colour, 1))
            p.setBrush(QColor(PIT))
            p.drawPolygon(QPolygonF([QPointF(*xy) for xy in corners]))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

        if not self._inset and self._zoom >= NAMES_ZOOM:
            p.setFont(font(Role.SMALL))
            p.setPen(QColor(BONE_2))
            for box, name in self._name_boxes(view, p.fontMetrics(), [r for _text, r, _c in tags]):
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)

        p.setBrush(Qt.BrushStyle.NoBrush)
        framed = {n for n in (self._hover, self._pinned) if n is not None}
        p.setPen(_pen(EMBER, FRAME_LINE))
        for n in framed:
            p.drawRect(_square(self._to_screen(self._pos(n)), self._half(n) + FRAME_GAP))
        if self.focus_visible and self._cursor is not None:
            p.setPen(_pen(MOLTEN, FRAME_LINE))
            half = self._half(self._cursor) + FRAME_GAP + FRAME_LINE + FOCUS_GAP
            p.drawRect(_square(self._to_screen(self._pos(self._cursor)), half))

    def _name_boxes(
        self, view: QRectF, metrics: QFontMetrics, taken: list[QRectF]
    ) -> list[tuple[QRectF, str]]:
        """The names that fit without hitting `taken` or each other: next picks first, then
        what is taken, then the rest of the guide."""
        order = [r.nodes[-1] for r in self._page.next if r.nodes[-1] in self._ids]
        order += [*sorted(self._next_nodes), *sorted(self._taken), *sorted(self._guide)]
        used, out = list(taken), []
        for n in self._taken | self._next_nodes:
            c = self._to_screen(self._pos(n))
            if view.contains(c):
                used.append(_square(c, self._half(n)))
        height = metrics.height()
        for n in dict.fromkeys(order):
            node = self._layout.nodes[n]
            c = self._to_screen(self._pos(n))
            if node["type"] not in _NAMED or not view.contains(c) or not node.get("name"):
                continue
            width = metrics.horizontalAdvance(node["name"]) + 4
            off = self._half(n) + FRAME_GAP
            spots = [(c.x() - width / 2, c.y() + off)]
            if n in self._targets:  # above, then either side
                spots.append((c.x() - width / 2, c.y() - off - height))
                spots += [
                    (c.x() + off, c.y() - height / 2),
                    (c.x() - off - width, c.y() - height / 2),
                ]
            for left, top in spots:
                box = QRectF(left, top, width, height)
                if not any(box.intersects(u) for u in used):
                    used.append(box)
                    out.append((box, node["name"]))
                    break
            if len(out) == NAMES_MAX:
                break
        return out

    # -- input ------------------------------------------------------------------------------------

    def _damage(self, node: int | None) -> None:
        if node is not None and node in self._ids:
            half = self._half(node) + FRAME_GAP + FOCUS_GAP + 2 * FRAME_LINE
            self.update(_square(self._to_screen(self._pos(node)), half).toAlignedRect())

    def _set_hover(self, node: int | None) -> None:
        if node == self._hover:
            return
        self._damage(self._hover)
        self._hover = node
        self._damage(node)
        self.node_hovered.emit(node)

    def _pin(self, node: int | None) -> None:
        if node == self._pinned:
            return
        self._damage(self._pinned)
        self._pinned = node
        self._damage(node)
        self.node_pinned.emit(node)

    def _moving(self) -> bool:
        return self._dragging or self._rest.isActive()

    def _end_move(self) -> None:
        """The drag or wheel zoom is over: draw the tree exactly and place the tags afresh."""
        self._rest.stop()
        if self._kept is not None and not self._kept.exact:
            self._kept = None
        self._tags = None
        self.view_changed.emit()
        self.update()

    def _let_go(self) -> bool:
        """Forget the held button; True if it was dragging. Not the wheel timer's job: the button
        may still be down, and the release must not then read as a click."""
        dragged = self._dragging
        self._press, self._dragging = None, False
        self.unsetCursor()
        return dragged

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        super().hideEvent(event)
        self._let_go()  # no release reaches a hidden widget
        self._end_move()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._inset or not self._touched:
            self._needs_fit = True
        self.view_changed.emit()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        notches = event.angleDelta().y() / 120
        if self._inset or not notches:
            event.ignore()
            return
        running, before = self._rest.isActive(), self._zoom
        self._rest.start()  # first: the page places its tip while the view changes
        self._zoom_at(event.position(), ZOOM_STEP**notches)
        if self._zoom == before and not running:
            self._rest.stop()  # at the limit: nothing moved, nothing to redraw
        self._set_hover(self.node_at(event.position()))
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self._press = self._last = event.position()
        self._dragging = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pos = event.position()
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if not self._dragging:
                if (pos - self._press).manhattanLength() < QApplication.startDragDistance():
                    return
                self._dragging = True
                self._set_hover(None)
                if not self._inset:
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
            delta = self._last - pos
            self._last = pos
            self._pan(delta.x(), delta.y())
            return
        if self._dragging:  # the release was lost
            self._let_go()
            self._end_move()
        self._set_hover(self.node_at(pos))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        clicked = self._press is not None and not self._dragging
        if self._let_go():
            self._end_move()
        if clicked:
            node = self.node_at(event.position())
            if node is not None:
                self._cursor = node
                self._announce()
            self._pin(None if node == self._pinned else node)
            self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.node_at(event.position()) is None:
            self.fit()
        else:
            self.mousePressEvent(event)  # a fast second click still unpins

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._set_hover(None)
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        others = event.modifiers() & ~(
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier
        )
        if others or self._layout is None:
            super().keyPressEvent(event)
            return
        self._settle()
        if key in _ARROWS:
            dx, dy = _ARROWS[key]
            if shift:
                self._pan(dx * PAN_PX, dy * PAN_PX)
            else:
                self._step(dx, dy)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self._cursor is not None:
                self._pin(None if self._cursor == self._pinned else self._cursor)
                self.update()
        elif key == Qt.Key.Key_Escape and self._pinned is not None:
            self._pin(None)
        elif Qt.Key.Key_1 <= key <= Qt.Key.Key_3:
            k = key - Qt.Key.Key_1
            if k < len(self._page.next):
                self.jump_to(*self._page.next[k].nodes)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_in()
        elif key in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore):
            self.zoom_out()
        elif key == Qt.Key.Key_F:
            self.fit()
        elif key == Qt.Key.Key_0:
            self.whole_tree()
        elif key == Qt.Key.Key_Home and self._own_start is not None:
            if not self._inset:
                self._user_view(self._pos(self._own_start), self._zoom)
            self._move_cursor(self._own_start)
        else:
            super().keyPressEvent(event)

    def _step(self, dx: int, dy: int) -> None:
        """Move the keyboard cursor to the nearest node within 45 degrees of an arrow."""
        if self._cursor is None:
            picks = [r.nodes[-1] for r in self._page.next if r.nodes[-1] in self._ids]
            first = picks[0] if picks else self._own_start
            if first is None and self._ids:
                first = min(
                    self._ids,
                    key=lambda i: math.dist(self._pos(i).toTuple(), self._centre.toTuple()),
                )
            if first is not None:
                self._move_cursor(first)
            return
        here = self._pos(self._cursor)
        best, best_d = None, math.inf
        for i in self._ids:
            n = self._layout.nodes[i]
            x, y = n["x"] - here.x(), n["y"] - here.y()
            along, across = x * dx + y * dy, abs(x * dy - y * dx)
            if along > 0 and across <= along:
                d = math.hypot(x, y)
                if d < best_d and self._shown(i):
                    best, best_d = i, d
        if best is not None:
            self._move_cursor(best)

    def _move_cursor(self, node: int) -> None:
        self._cursor = node
        at = self._to_screen(self._pos(node))
        if not self._inset and not QRectF(self.rect()).adjusted(24, 24, -24, -24).contains(at):
            self._user_view(self._pos(node), self._zoom)
        self._announce()
        self.update()
        self._set_hover(node)
