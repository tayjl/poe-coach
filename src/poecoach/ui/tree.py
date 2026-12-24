"""The Tree tab, view only (skills-tree spec 3): the map, the next picks, points, ascendancy."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QHideEvent,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPolygonF,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import PageData
from poecoach.ui.art import grain_brush
from poecoach.ui.character import BlockHead, NamePlate, Stone, _ago
from poecoach.ui.ledger import HeroPair
from poecoach.ui.loot import SIDE_W, SIDE_W_COMPACT
from poecoach.ui.ornament import FocusVisible, frame_path, paint_focus_ring, taper_rule
from poecoach.ui.theme import (
    BLOCK_HI,
    BLOCK_TOP,
    BONE,
    BONE_2,
    GROUND,
    IRON,
    IRON_DIM,
    PIT,
    WARN,
    Role,
    apply_font,
    font,
)
from poecoach.ui.treecanvas import TreeCanvas
from poecoach.ui.widgets import DASH, set_props, stage_sign, v4_label

if TYPE_CHECKING:  # types only: at run time the UI imports core.services
    from poecoach.core.treepage import TreePage as TreeData
    from poecoach.core.treepage import TreeRun

READY = True  # the window gives the page a tab only when this is True

ASC_MAX = 8  # ascendancy points (tree/budget.py, which the UI does not import)
TIP_W = 268
ROW_H, ROW_H_COMPACT = 50, 44
MAX_MARKS = 4
PICKS = 3  # the core lists every run it can reach; the page speaks of these only
_SOURCES = {"pob": "PoB", "log": "Game log", "edited": "Edited"}
_WHY = {
    "no_level": "Level not known yet",
    "log_incomplete": "The game log starts after level 2, so spare points cannot be counted",
    "unknown_node": "Your tree has a node the tree map does not know",
    "over": "More points taken than your level gives; how many is not known",
}
# why Next is empty, as the core says (TreePage.next_reason); the page never works it out
_REASONS = {
    "complete": "Nothing left to take",
    "weapon_set": "Weapon set passives only",
    "no_class": "Class not known",
    "asc_full": "Ascendancy points all used",
    "no_route": "Guide does not show the way",
    "unknown_node": "Guide has unknown passives",
    "log_incomplete": "Game log incomplete",
}
IMPORT_BUILD = "Import a PoB build"
UNREACHED_TIP = "No route from your tree to the rest of the guide"
DROPPED_TIP = (
    "PoB does not keep nodes that are no longer connected, "
    "as when an old save is moved to a newer tree."
)


class _Points(HeroPair):
    """`left` and `used` in the hero pair's clothes, under the Points heading."""

    def __init__(self) -> None:
        super().__init__()
        self.dps.label, self.ehp.label = "left", "used"

    def set_compact(self, compact: bool) -> None:
        super().set_compact(compact)
        edge = 1 if compact else 0
        self._lay.setContentsMargins(10, edge, 11, edge)
        self.setFixedHeight(58 if compact else 70)

    def set_stats(self, stats: Any = None, why: str = "") -> None:
        pass  # the base class shows build numbers; this one is filled by set_points

    def set_points(self, data: TreeData | None) -> None:
        left = data.left if data else None
        used = data.used if data else None
        reason = data.left_reason if data else None
        why = _why(data)
        if data is not None and data.source != "none":
            why_left = _WHY.get(reason or "", why)
        else:
            why_left = why  # with no tree at all, the log is not what is missing
        self.dps.set_value(
            DASH if left is None else str(left),
            why_left if left is None else "Passive points left to spend",
            WARN if left else BONE,
        )
        self.ehp.set_value(
            DASH if used is None else str(used), why if used is None else "Passive points used"
        )


def _costs(info: Mapping[str, Any]) -> bool:
    """tree/graph.py costs_point, which the UI does not import."""
    start = info.get("type") == "ClassStart" or info.get("ascStart")
    return not (start or info.get("free"))


def _points(count: int, kind: str = "") -> str:
    return f"{count} {kind}point{'s' if count != 1 else ''}"


def _distances(tree: TreeData | None, layout: Any) -> dict[int, int]:
    """Points to pay to reach each node of the picks, with the earlier picks it hangs from."""
    if tree is None or layout is None or not tree.next:
        return {}
    near: defaultdict[int, set[int]] = defaultdict(set)
    for a, b, _orbit in layout.edges:
        near[a].add(b)
        near[b].add(a)
    info = layout.nodes
    owned = tree.nodes | {tree.home} | {n for n, i in info.items() if i.get("ascStart")}
    runs = [r.nodes for r in tree.next]

    def needed(k: int, j: int) -> set[int]:
        got = set(runs[k][: j + 1])
        asc = info.get(runs[k][0], {}).get("asc")
        joins = {n for n in near[runs[k][0]] if info.get(n, {}).get("asc") == asc}
        if not joins & owned:
            for e in range(k):
                at = [i for i, n in enumerate(runs[e]) if n in joins]
                if at:
                    return got | needed(e, at[0])
        return got

    return {
        node: sum(_costs(info.get(n, {})) for n in needed(k, j))
        for k, run in enumerate(runs)
        for j, node in enumerate(run)
    }


def _why(data: TreeData | None) -> str:
    """Why a count is a dash."""
    if data is None:
        return "Not known yet"
    if data.read_only == "no_layout":
        return "No tree map yet"
    if data.read_only == "old_tree":
        return "This build uses an old tree"
    if data.source == "none":
        return "No build imported yet" if data.read_only == "no_build" else "No tree read yet"
    return _WHY.get(data.left_reason or "", "Not known yet")


class _RunRow(FocusVisible, QAbstractButton):
    """One next pick: its number as on the map, the target's name, the points it costs."""

    def __init__(self, number: int) -> None:
        super().__init__()
        self.number = number
        self.colour = WARN
        self.run: TreeRun | None = None
        self.name = self.cost = ""
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(ROW_H)

    def set_run(
        self, run: TreeRun, colour: str, count: int, ascendancy: bool, missing: int = 0
    ) -> None:
        """`missing`: points short for this pick and the ones before it."""
        self.run, self.colour = run, colour
        self.name = run.target or "Unnamed"
        self.cost = _points(count, "ascendancy " if ascendancy else "")
        self.setText(f"{self.name} {self.cost}")  # painted below; read by tests and readers
        tips = [self.name]
        if run.stage:
            tips.append(run.stage)
        if run.from_level:
            tips.append(f"From level {run.from_level}")
        if missing:
            tips.append(f"{_points(missing)} short")
        self.setToolTip("\n".join(tips))
        self.setAccessibleName(
            ", ".join([f"Next pick {self.number}", self.name, self.cost, *tips[1:]])
        )
        self.update()

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self.update()

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):  # Qt clicks on Space only
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h - 1, QColor(BLOCK_TOP if self.underMouse() else BLOCK_HI))
        side, c = 32, 5
        x, y = 6, (h - 1 - side) // 2
        pts = [(c, 0), (side - c, 0), (side, c), (side, side - c)]
        pts += [(side - c, side), (c, side), (0, side - c), (0, c)]
        p.setPen(QColor(self.colour))
        p.setBrush(QColor(PIT))
        p.drawPolygon(QPolygonF([QPoint(x + dx, y + dy) for dx, dy in pts]))
        p.setFont(font(Role.FIGURE))
        p.drawText(QRectF(x, y, side, side), Qt.AlignmentFlag.AlignCenter, str(self.number))
        left = x + side + 10
        room = w - left - 8
        top = (h - 1 - 36) // 2
        flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        for face, colour, text, row in (
            (Role.VALUE, BONE, self.name, (top, 20)),
            (Role.SMALL, BONE_2, self.cost, (top + 20, 16)),
        ):
            p.setFont(font(face))
            p.setPen(QColor(colour))
            shown = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, room)
            p.drawText(QRectF(left, row[0], room, row[1]), flags, shown)
        if self.focus_visible:
            paint_focus_ring(p, QRectF(0, 0, w, h - 1), 0)


class _Mark(FocusVisible, QAbstractButton):
    """A count and its label; a press jumps to the next such node."""

    def __init__(self) -> None:
        super().__init__()
        self.count, self.label, self.colour = 0, "", BONE
        self.nodes: tuple[int, ...] = ()
        self.at = 0
        self.setFixedHeight(25)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_mark(self, count: int, label: str, nodes: tuple[int, ...], colour: str) -> None:
        if nodes != self.nodes:
            self.at = 0
        self.count, self.label, self.nodes, self.colour = count, label, nodes, colour
        self.setText(f"{count} {label}")
        self.setAccessibleName(f"{count} {label}")
        # "not reached" has no node to show
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if nodes else Qt.FocusPolicy.NoFocus)
        self.setToolTip("Show on the map" if nodes else UNREACHED_TIP)
        self.update()

    def width_needed(self) -> int:
        number, label = (QFontMetrics(font(r)) for r in (Role.VALUE, Role.LABEL))
        return number.horizontalAdvance(str(self.count)) + label.horizontalAdvance(self.label) + 13

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        x = 4
        for role, colour, text in (
            (Role.VALUE, self.colour, str(self.count)),
            (Role.LABEL, BONE_2, self.label),
        ):
            p.setFont(font(role))
            p.setPen(QColor(colour))
            p.drawText(QRectF(x, 0, self.width() - x, self.height()), flags, text)
            x += p.fontMetrics().horizontalAdvance(text) + 5
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 0)


class _Marks(QWidget):
    """The counts in one row, wrapping to a second when they do not fit."""

    def __init__(self) -> None:
        super().__init__()
        self.cells = [_Mark() for _ in range(MAX_MARKS)]
        for cell in self.cells:
            cell.setParent(self)

    def arrange(self, count: int, width: int) -> None:
        rows: list[list[_Mark]] = [[]]
        used = 0
        for cell in self.cells[:count]:
            need = cell.width_needed() + 1
            if rows[-1] and used + need > width:
                rows.append([])
                used = 0
            rows[-1].append(cell)
            used += need
        for y, row in enumerate(rows):
            spare = width - sum(c.width_needed() + 1 for c in row)
            x = 0
            for cell in row:
                w = cell.width_needed() + spare // len(row)
                cell.setGeometry(x, y * 26, w, 25)
                x += w + 1
        self.setFixedHeight(len(rows) * 26 - 1)


class _Key(QWidget):
    """`Taken · Next · Guide`, each with its shape, on a GROUND backing."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 4, 8, 4)
        row.setSpacing(5)
        self.labels: list[QLabel] = []
        self._swatches: list[_Swatch] = []
        for text, fill, line in (
            ("Taken", BONE, BONE),
            ("Next", None, WARN),
            ("Guide", None, IRON),
        ):
            swatch = _Swatch(fill, line)
            label = v4_label(text, Role.SMALL, "text2", height=16)
            row.addWidget(swatch)
            row.addWidget(label)
            row.addSpacing(6)
            self._swatches.append(swatch)
            self.labels.append(label)

    def set_shown(self, taken: bool, guide: bool) -> None:
        shown = (taken, guide, guide)
        for label, swatch, on in zip(self.labels, self._swatches, shown, strict=True):
            label.setVisible(on)
            swatch.setVisible(on)
        if not any(shown):
            self.hide()
        self.layout().activate()
        self.adjustSize()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(GROUND))


class _Swatch(QWidget):
    def __init__(self, fill: str | None, line: str) -> None:
        super().__init__()
        self._fill, self._line = fill, line
        self.setFixedSize(9, 9)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self._line))
        p.fillRect(self.rect().adjusted(1, 1, -1, -1), QColor(self._fill or GROUND))


class _Tip(QFrame):
    """The node's name, where it stands, its own stat lines and the source. It takes no mouse
    and is the same hovered and pinned, so pinning moves nothing."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.colour = IRON
        self.node: int | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedWidth(TIP_W)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)
        self.name, self.status, self.stats, self.foot = (QLabel() for _ in range(4))
        for label, role, tone in (
            (self.name, Role.TIP_NAME, None),
            (self.status, Role.LABEL, "text2"),
            (self.stats, Role.LABEL, None),
            (self.foot, Role.SMALL, "text2"),
        ):
            apply_font(label, role)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            if tone:
                label.setProperty("tone", tone)
        self.rule = QWidget()
        self.rule.setFixedHeight(2)
        self.rule.installEventFilter(self)
        for w in (self.name, self.status, self.rule, self.stats, self.foot):
            lay.addWidget(w)
        self.hide()

    def eventFilter(self, obj: Any, event: QEvent) -> bool:  # noqa: N802
        if obj is self.rule and event.type() == QEvent.Type.Paint:
            taper_rule(QPainter(self.rule), QRectF(self.rule.rect()), self.colour)
            return True
        return False

    def fill(self, node: int, name: str, status: str, stats: str, foot: str, colour: str) -> None:
        self.node = node
        self.colour = colour
        for label, text in (
            (self.name, name),
            (self.status, status),
            (self.stats, stats),
            (self.foot, foot),
        ):
            label.setText(text)
            label.setVisible(bool(text))
        self.rule.setVisible(bool(stats))
        self.setAccessibleName(". ".join(t for t in (name, status, stats) if t))
        lay = self.layout()
        lay.invalidate()
        lay.activate()
        self.setFixedHeight(lay.totalHeightForWidth(TIP_W))
        self.update()
        self.rule.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(GROUND))
        p.fillRect(r.adjusted(3, 3, -3, -3), QColor(PIT))
        p.fillPath(frame_path(QRectF(r).adjusted(3, 3, -3, -3), "Normal", 1), QColor(self.colour))


class _Tray(QWidget):
    """The main column: the map with its zoom buttons and key, or a message on the grain."""

    def __init__(self) -> None:
        super().__init__()
        self.canvas = TreeCanvas(parent=self)
        self.zoom_bar = QWidget(self)
        row = QHBoxLayout(self.zoom_bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.zoom_out, self.zoom_in, self.fit = (QPushButton(t) for t in ("−", "+", "Fit"))
        for button, name in (
            (self.zoom_out, "Zoom out"),
            (self.zoom_in, "Zoom in"),
            (self.fit, "Fit"),
        ):
            button.setObjectName("msgbutton")  # theme.py keeps these 28 px
            set_props(button, compact=True)
            button.setFixedHeight(28)
            button.setMinimumWidth(34)
            button.setAccessibleName(name)
            button.setToolTip(name)
            row.addWidget(button)
        self.zoom_out.clicked.connect(self.canvas.zoom_out)
        self.zoom_in.clicked.connect(self.canvas.zoom_in)
        self.fit.clicked.connect(self.canvas.fit)
        self.key = _Key(self)

        self.message = QWidget(self)
        box = QVBoxLayout(self.message)
        box.addStretch(1)
        self.msg_title = v4_label("", Role.FIGURE)
        self.msg_body = v4_label("", Role.BODY, "text2")
        self.msg_button = QPushButton()
        self.msg_button.setObjectName("msgbutton")
        set_props(self.msg_button, compact=True)
        self.msg_button.setFixedHeight(28)
        for w in (self.msg_title, self.msg_body, self.msg_button):
            box.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch(1)
        self.show_message("", "")

    def show_message(self, title: str, body: str, button: str = "") -> None:
        self.msg_title.setText(title)
        self.msg_body.setText(body)
        self.msg_body.setVisible(bool(body))
        self.msg_button.setText(button)
        self.msg_button.setVisible(bool(button))
        self.message.setVisible(bool(title))
        for w in (self.canvas, self.zoom_bar, self.key):
            w.setVisible(not title)
        self._place()

    def _place(self) -> None:
        w, h = self.width(), self.height()
        self.message.setGeometry(0, 0, w, h)
        self.canvas.setGeometry(1, 1, w - 1, h - 1)
        size = self.zoom_bar.sizeHint()
        self.zoom_bar.setGeometry(w - size.width() - 8, 8, size.width(), size.height())
        self.key.adjustSize()
        self.key.move(8, h - self.key.height() - 8)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(GROUND))
        p.fillRect(self.rect(), grain_brush())
        p.fillRect(0, 0, self.width(), 1, QColor(IRON_DIM))  # lit from the upper left
        p.fillRect(0, 0, 1, self.height(), QColor(IRON_DIM))


class TreePage(QWidget):
    data_stale = Signal()  # unused until the page can edit (ship 2)
    open_pairs = Signal(object)  # the pair to edit in Settings; None: just open Pairs
    choose_guide = Signal()  # for the chosen pair
    open_engine_settings = Signal()

    def __init__(self, services: Any) -> None:
        super().__init__()
        self._services = services
        self.compact = False
        self.data = PageData()
        self._tree: TreeData | None = None  # what is on screen
        self._owner: tuple[int | None, int] | None = None  # pair and pair_gen on screen
        self._pair_id: int | None = None
        self._live: tuple[Any, ...] = ()
        self._asc_open = False  # a full ascendancy starts closed
        self._layout: Any = None  # the layout behind what is on screen
        self._away: dict[int, int] = {}  # node of a pick -> points to reach it
        self._found = 0  # marks to show
        self._build()
        self.set_compact(False)
        self.refresh()

    # -- construction ---------------------------------------------------------------------------

    def _build(self) -> None:
        page = QHBoxLayout(self)
        page.setContentsMargins(8, 8, 8, 8)
        page.setSpacing(4)

        self.side = QWidget()
        left = QVBoxLayout(self.side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(4)
        self.plate = NamePlate()
        self.plate.clicked.connect(lambda: self.open_pairs.emit(None))
        left.addWidget(self.plate)

        self.points_stone = Stone()
        self.points_head = BlockHead("Points")
        self.points = _Points()
        self.dropped = v4_label("", Role.SMALL, "warn", height=18)
        for w in (self.points_head, self.points, self.dropped):
            self.points_stone.body.addWidget(w)
        left.addWidget(self.points_stone)

        self.next_stone = Stone()
        self.next_head = BlockHead("Next")
        self.next_note = v4_label("", Role.LABEL, "text2", height=22)
        self.guide_button = QPushButton("Choose guide")
        self.guide_button.setObjectName("msgbutton")
        set_props(self.guide_button, compact=True)
        self.guide_button.setFixedHeight(28)
        self.guide_button.clicked.connect(self._on_guide_button)
        self.next_stone.body.addWidget(self.next_head)
        self.next_stone.body.addWidget(self.next_note)
        self.next_stone.body.addWidget(self.guide_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.rows = [_RunRow(k) for k in (1, 2, 3)]
        for row in self.rows:
            row.clicked.connect(self._open_run)
            self.next_stone.body.addWidget(row)
        self.next_stone.body.addStretch(1)
        left.addWidget(self.next_stone)

        self.marks_stone = Stone()
        self.marks_stone.body.setContentsMargins(7, 7, 7, 7)
        self.mark_box = _Marks()
        self.marks = self.mark_box.cells
        for mark in self.marks:
            mark.clicked.connect(self._open_mark)
        self.marks_stone.body.addWidget(self.mark_box)
        left.addWidget(self.marks_stone)

        self.asc_stone = Stone()
        self.asc_head = BlockHead("Ascendancy")
        self.asc_row = QPushButton()
        self.asc_row.setObjectName("msgbutton")
        self.asc_row.setCheckable(True)
        set_props(self.asc_row, compact=True)
        self.asc_row.setFixedHeight(28)
        self.asc_row.clicked.connect(self._toggle_asc)
        self.inset = TreeCanvas(inset=True)
        self.inset.setMinimumHeight(60)
        self.asc_stone.body.addWidget(self.asc_head)
        self.asc_stone.body.addWidget(self.asc_row)
        self.asc_stone.body.addWidget(self.inset, 1)
        left.addWidget(self.asc_stone, 1)
        self.filler = QWidget()  # takes the room a closed or absent ascendancy leaves
        self.filler.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        left.addWidget(self.filler)
        page.addWidget(self.side)

        self.tray = _Tray()
        self.canvas = self.tray.canvas
        self.tray.msg_button.clicked.connect(self._message_pressed)
        page.addWidget(self.tray, 1)

        self.tip = _Tip(self)
        for canvas in (self.canvas, self.inset):
            canvas.node_hovered.connect(self._on_hover)
            canvas.node_pinned.connect(self._on_pin)
            canvas.view_changed.connect(self._place_tip)
            canvas.installEventFilter(self)  # Esc must also drop an arrow-key tip
        self._hover: tuple[TreeCanvas, int] | None = None
        self._pin: tuple[TreeCanvas, int] | None = None

        chain = [
            self.plate,
            self.guide_button,
            *self.rows,
            *self.marks,
            self.asc_row,
            self.inset,
            self.canvas,
            self.tray.zoom_out,
            self.tray.zoom_in,
            self.tray.fit,
            self.tray.msg_button,
        ]
        for a, b in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(a, b)

    # -- interface the window uses --------------------------------------------------------------

    def refresh(self) -> None:
        """Render the cached page data. A hidden page draws and loads nothing: showing it
        calls this again."""
        self.data = self._services.page_data()  # the cached value only
        if not self.isVisible():
            return
        state = self._services.pair_state()
        paired = state.status not in ("none_active", "none_saved")
        pair = state.pair if paired else None
        owner = (pair.id if pair else None, self.data.pair_gen)
        if owner != self._owner:
            self._owner = owner
            self._asc_open = False
            self._hover = self._pin = None  # first: clearing the maps emits signals
            self.tip.hide()
            self.canvas.set_layout(None)  # drops the pin and the user's view
            self.inset.set_layout(None)
        self._pair_id = owner[0]
        tree = self.data.tree if paired else None
        if tree is not None and len(tree.next) > PICKS:
            tree = replace(tree, next=tree.next[:PICKS])  # the canvases get the same three
        self._tree = tree
        # the layout is only asked for once the page worker has built a tree from it
        usable = tree is not None and tree.read_only not in ("no_layout", "old_tree")
        self._layout = self._services.tree_layout() if usable else None
        self._away = _distances(tree, self._layout)
        live = self._render_plate(state.status, pair)
        self._render_points(tree)
        guide = self._has_guide(tree)
        self._render_next(tree, guide, paired)
        self._render_marks(tree, guide)
        self._render_maps(tree, guide, state.status, pair, live)

    def update_live(self, live: Any) -> None:
        """Level, stage and zone can move without new page data."""
        if (live.character, live.level, live.stage_label, live.zone) != self._live:
            self.refresh()

    def set_compact(self, compact: bool) -> None:
        self.compact = compact
        self.side.setFixedWidth(SIDE_W_COMPACT if compact else SIDE_W)
        self.points.set_compact(compact)
        for row in self.rows:
            row.setFixedHeight(ROW_H_COMPACT if compact else ROW_H)
        self._arrange_marks()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        super().hideEvent(event)
        self._hover = None
        self.tip.hide()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        # Esc from a side column button, after it jumped to and pinned a node
        if event.key() == Qt.Key.Key_Escape and (self._pin or self._hover):
            self._hover = None
            if self._pin:
                self._pin[0].unpin()
            self._apply_tip()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, obj: Any, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self._hover = None
            self._apply_tip()
        return False  # the canvas still unpins

    # -- rendering ------------------------------------------------------------------------------

    def _render_plate(self, status: str, pair: Any) -> Any:
        """Returns the live state when it speaks of this pair's character, else None."""
        live = self._services.live_state()
        self._live = (live.character, live.level, live.stage_label, live.zone)
        if pair is None:
            if status == "none_saved":
                self.plate.set_prompt("No character yet", "Choose one on the Character tab")
            else:
                self.plate.set_prompt("Choose a pair", "On the Character tab")
            return None
        mine = live if live.character == pair.character else None
        level = mine.level if mine and mine.level is not None else pair.level
        who = (mine and mine.ascendancy) or pair.class_
        sub = " · ".join(s for s in (who, f"Level {level}" if level is not None else None) if s)
        stage = stage_sign(mine and mine.stage_label, self._services.page_data().panel)
        where = " · ".join(s for s in (stage, mine.zone if mine else None) if s)
        self.plate.set_character(pair.character, sub or DASH, where)
        return mine

    def _render_points(self, tree: TreeData | None) -> None:
        self.points.set_points(tree)
        aside, tip = "", ""
        if tree is not None and tree.read_only == "old_tree":
            aside, tip = self._old_title(), _why(tree)
        elif tree is not None and tree.source in _SOURCES:
            age = _ago(tree.build_at) if tree.build_at else ""
            aside = " · ".join(s for s in (_SOURCES[tree.source], age) if s)
        self.points_head.set_aside(aside)
        self.points_head.aside.setToolTip(tip)
        warn = tree is not None and tree.read_only == "old_tree"
        set_props(self.points_head.aside, tone="warn" if warn else "muted")
        # one line under the numbers: overspent, and nodes PoB no longer keeps
        notes = []
        if tree is not None and tree.left_reason == "over":
            notes.append(("Too many points", _WHY["over"]))
        if tree is not None and tree.dropped:
            notes.append((f"{tree.dropped} not connected", DROPPED_TIP))
        self.dropped.setText(" · ".join(text for text, _ in notes))
        self.dropped.setToolTip("\n".join(why for _, why in notes))
        self.dropped.setVisible(bool(notes))

    def _old_title(self) -> str:
        stats = self._services.build_stats()  # cached; the only place the version is told
        version = stats.tree_version if stats else None
        return f"Old {version.replace('_', '.')} tree" if version else "Old tree"

    def _has_guide(self, tree: TreeData | None) -> bool:
        skills = self.data.skills
        if skills is not None and skills.missing in ("no_guide", "neither"):
            return False
        return skills is not None or bool(tree and tree.guide_nodes)

    def _render_next(self, tree: TreeData | None, guide: bool, paired: bool) -> None:
        self.next_stone.setVisible(paired)
        runs = tree.next if tree and guide and tree.read_only != "old_tree" else ()
        nodes = self._layout.nodes if self._layout else {}
        total = 0  # passive points the picks so far ask for
        self._short = set()  # pick numbers the points left don't reach
        for i, row in enumerate(self.rows):
            if i < len(runs):
                infos = [nodes.get(n, {}) for n in runs[i].nodes]
                count = sum(_costs(info) for info in infos)
                ascendancy = any(info.get("asc") for info in infos)
                if not ascendancy:
                    total += count
                short = not ascendancy and tree.left is not None and total > tree.left
                if short:
                    self._short.add(i + 1)
                missing = total - tree.left if short else 0
                colour = BONE_2 if short else WARN
                row.set_run(runs[i], colour, count, ascendancy, missing)
            row.setVisible(i < len(runs))

        note, tip, aside, ask = "", "", "", ""
        skills = self.data.skills
        if tree is None:
            note, tip = DASH, "Not known yet"
        elif not guide:
            if tree.source == "none" or (skills is not None and skills.missing == "neither"):
                ask = IMPORT_BUILD
            else:
                note, ask = "No guide chosen", "Choose guide"
        elif self.data.no_stage:
            note = "No stage for your level"
        else:
            compared = tree.read_only not in ("old_tree", "no_layout") and tree.source != "none"
            to_go = len(tree.guide_nodes - tree.nodes)
            if compared and to_go and tree.unreached is not None:
                aside = f"{to_go} to go"
                if tree.ranked:
                    aside = f"Best first \u00b7 {aside}"
            if not runs:
                reason = getattr(tree, "next_reason", None)
                if reason == "level":
                    level = getattr(tree, "next_level", None)
                    note = f"Next at level {level}" if level else "Next at a higher level"
                elif reason in _REASONS:
                    note = _REASONS[reason]
                elif tree.read_only in ("old_tree", "no_layout"):
                    note, tip = DASH, _why(tree)
                elif tree.source == "none":
                    note = "No tree read yet"
                else:
                    note = f"{DASH} Not known yet"
        self.next_head.set_aside(aside)
        self.next_note.setText(note)
        self.next_note.setToolTip(tip)
        self.next_note.setVisible(bool(note))
        self.guide_button.setText(ask)
        self.guide_button.setVisible(paired and bool(ask))
        # three rows' room, so a note or one pick does not move what is below
        row_h = ROW_H_COMPACT if self.compact else ROW_H
        self.next_stone.setFixedHeight(3 * row_h + 40)

    def _render_marks(self, tree: TreeData | None, guide: bool) -> None:
        found = []
        if tree is not None and tree.read_only != "old_tree":
            found = [
                (len(nodes), label, tuple(nodes), colour)
                for nodes, label, colour in (
                    (tree.off_guide if guide else (), "off guide", BONE),
                    (tree.attributes_unset, "choice unset", WARN),
                    (tree.log_only, "from log", BONE),
                )
                if nodes
            ]
            if guide and tree.unreached:
                found.append((tree.unreached, "not reached", (), WARN))
        for i, mark in enumerate(self.marks):
            if i < len(found):
                mark.set_mark(*found[i])
            mark.setVisible(i < len(found))
        self._found = len(found)
        self._arrange_marks()

    def _arrange_marks(self) -> None:
        self.marks_stone.setVisible(bool(self._found))
        if self._found:
            margins = self.marks_stone.body.contentsMargins()
            width = (SIDE_W_COMPACT if self.compact else SIDE_W) - margins.left() - margins.right()
            self.mark_box.arrange(self._found, width)
            self.marks_stone.setFixedHeight(
                self.mark_box.height() + margins.top() + margins.bottom()
            )

    def _render_maps(
        self, tree: TreeData | None, guide: bool, status: str, pair: Any, live: Any
    ) -> None:
        layout = self._layout
        class_ = pair.class_ if pair else None
        asc = (tree and tree.ascendancy) or (live.ascendancy if live else None)
        home = tree.home if tree else None
        if layout is not None and home in layout.nodes:
            class_ = (layout.nodes[home].get("classStart") or [class_])[0]

        title, body, button = "", "", ""
        if status in ("none_active", "none_saved"):
            title = "No character yet" if status == "none_saved" else "Choose a pair"
            body = (
                "Choose one on the Character tab"
                if status == "none_saved"
                else "On the Character tab"
            )
            button = "Choose" if status == "none_saved" else ""
        elif tree is None:
            title = "Checking…"
        elif tree.read_only == "old_tree":
            title, body = self._old_title(), "Update it in PoB, then save"
        elif layout is None:
            title, body = "No tree map yet", "Download PoB in Settings → Engine"
            button = "Settings"
        elif tree.source == "none" and not tree.guide_nodes and not class_ and not tree.nodes:
            title = "No tree read yet"

        complete = getattr(tree, "next_reason", None) == "complete"
        compared = bool(tree and (tree.guide_nodes or tree.next))
        starts = (
            ()
            if layout is None
            else (n for n, i in layout.nodes.items() if i.get("classStart") or i.get("ascStart"))
        )
        taken = bool(tree and tree.nodes.difference(starts, {tree.home}))
        self.tray.show_message(title, body, button)
        self.tray.key.set_shown(taken, guide and compared and not complete)
        shown = None if title else layout
        for canvas in (self.canvas, self.inset):
            canvas.set_layout(shown)
            canvas.set_page(
                tree if shown else None, class_, asc, distances=self._away, short=self._short
            )
        self._render_asc(tree, shown, asc)
        self._apply_tip()

    def _render_asc(self, tree: TreeData | None, layout: Any, asc: str | None) -> None:
        if not asc and layout is not None and tree is not None:
            asc = next(
                (layout.nodes[n]["asc"] for n in sorted(tree.nodes) if layout.nodes[n].get("asc")),
                None,
            )
        have = bool(asc and layout) and any(n.get("asc") == asc for n in layout.nodes.values())
        self.asc_stone.setVisible(have)
        used = tree.asc_used if tree else None
        full = used is not None and used >= ASC_MAX
        opened = have and (not full or self._asc_open)
        count = f"{DASH if used is None else used} of {ASC_MAX}"
        why = _why(tree) if used is None else "Ascendancy points used"
        self.asc_head.title.setText(asc or "")
        self.asc_head.set_aside(count)
        self.asc_head.aside.setToolTip(why)
        self.asc_head.setVisible(not full)
        self.asc_row.setText(f"{asc} · {count}")
        self.asc_row.setChecked(self._asc_open)
        self.asc_row.setToolTip("Hide the ascendancy map" if opened else "Show the ascendancy map")
        self.asc_row.setVisible(full)
        self.inset.setVisible(opened)
        self.asc_stone.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Preferred if opened else QSizePolicy.Policy.Maximum,
        )
        self.filler.setVisible(not opened)

    def _toggle_asc(self, checked: bool) -> None:
        self._asc_open = checked
        if not checked:
            self.inset.unpin()
        self.refresh()

    # -- actions --------------------------------------------------------------------------------

    def _jump(self, *nodes: int) -> None:
        if self.inset.isHidden() and not self.asc_stone.isHidden() and self._is_asc(nodes[-1]):
            self._toggle_asc(True)
        self._hover = None  # an old arrow-key tip must not hide the new pin
        for canvas in (self.canvas, self.inset):
            canvas.jump_to(*nodes)  # each ignores what it does not draw
        self._apply_tip()

    def _is_asc(self, node: int) -> bool:
        return bool(self._layout and self._layout.nodes.get(node, {}).get("asc"))

    def _open_run(self) -> None:
        self._jump(*self.sender().run.nodes)

    def _open_mark(self) -> None:
        mark = self.sender()
        if mark.nodes:
            node = mark.nodes[mark.at % len(mark.nodes)]
            mark.at += 1
            self._jump(node)

    def _on_guide_button(self) -> None:
        if self.guide_button.text() == IMPORT_BUILD:
            self.open_pairs.emit(self._pair_id)
        else:
            self.choose_guide.emit()

    def _message_pressed(self) -> None:
        if self.tray.msg_button.text() == "Settings":
            self.open_engine_settings.emit()
        else:
            self.open_pairs.emit(None)

    # -- the node tip ---------------------------------------------------------------------------

    def _on_hover(self, node: int | None) -> None:
        canvas = self.sender()
        if node is not None:
            self._hover = (canvas, node)
        elif self._hover and self._hover[0] is canvas:
            self._hover = None
        self._apply_tip()

    def _on_pin(self, node: int | None) -> None:
        canvas = self.sender()
        self._hover = None  # pinning or unpinning replaces what the arrow keys showed
        if node is not None:
            self._pin = (canvas, node)
            (self.inset if canvas is self.canvas else self.canvas).unpin()
        elif self._pin and self._pin[0] is canvas:
            self._pin = None
        self._apply_tip()

    def _apply_tip(self) -> None:
        target = self._hover or self._pin
        layout = self._layout
        if target is None or layout is None or target[1] not in layout.nodes or not self._tree:
            self.tip.hide()
            return
        node = target[1]
        info = layout.nodes[node]
        tree = self._tree
        away = self._away.get(node)
        status = ""
        if node in tree.attributes_unset:
            status = "Choice unset"
        elif away is not None:
            status = f"{_points(away)} away" if away else "No points needed"
        elif node in tree.log_only:
            status = "From game log"
        elif node in tree.nodes:
            status = "Taken"
        elif node in tree.guide_nodes:
            status = "In the guide"
        self.tip.fill(
            node,
            info.get("name") or "Unnamed",
            " · ".join(s for s in (info.get("asc"), status) if s),
            "\n".join(info.get("stats") or ()),
            _SOURCES.get(tree.source, "") if node in tree.nodes else "",
            self._line_colour(node) if away is not None else IRON,
        )
        self._place_tip()

    def _line_colour(self, node: int) -> str:
        """As on the map: grey only when no pick through the node can be paid for."""
        runs = enumerate(self._tree.next, 1)
        paid = any(node in r.nodes for k, r in runs if k not in self._short)
        return WARN if paid else BONE_2

    def _place_tip(self) -> None:
        target = self._hover or self._pin
        if target is None or target[1] != self.tip.node:
            return
        canvas, node = target
        if not canvas.isVisible() or not canvas.rect().contains(canvas.screen_pos(node).toPoint()):
            self.tip.hide()
            return
        if canvas is self.inset:
            # the inset is smaller than the tip: beside the column, level with the node
            at = canvas.mapTo(self, canvas.screen_pos(node).toPoint())
            x = self.tray.x() + 8
            y = max(8, min(at.y() - self.tip.height() // 2, self.height() - self.tip.height() - 8))
            self.tip.move(x, y)
        else:
            self.tip.move(canvas.mapTo(self, canvas.tip_pos(node, self.tip.size())))
        self.tip.show()
        self.tip.raise_()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(PIT))
