"""The Progress page's level band (redesign spec 5.4): logged level-ups and deaths over time."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QHelpEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QHBoxLayout, QToolTip, QWidget

from poecoach.core.services import LevelHistory
from poecoach.ui.character import BlockHead, Stone
from poecoach.ui.theme import BLOCK_TOP, BONE, BONE_2, EMBER, IRON, Role, font
from poecoach.ui.widgets import v4_label

_AXIS = 16
_END = 48  # room at the right for the current level, so it never covers a step or a death
_EARLY_TICK = 12  # a death before the first level-up has no line to reach


class _Plot(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(40 + 1 + _AXIS)
        self._points: list[tuple[datetime, int]] = []
        self._deaths: list[datetime] = []

    def set_history(self, history: LevelHistory) -> None:
        self._points = [(datetime.fromisoformat(p.at), p.level) for p in history.points]
        self._deaths = [datetime.fromisoformat(d) for d in history.deaths]
        if len(self._points) < 2:
            self._points, self._deaths = [], []
            self.setAccessibleName("")
        else:
            (a, first), (z, last) = self._points[0], self._points[-1]
            n = len(self._deaths)
            self.setAccessibleName(
                f"Level {first} on {_date(a, a.year != z.year)} to level {last} on "
                f"{_date(z, a.year != z.year)}, {n} death{'' if n == 1 else 's'}"
            )
        self.update()

    def _span(self) -> tuple[datetime, datetime]:
        times = [t for t, _ in self._points] + self._deaths
        return min(times), max(times)

    def _base(self) -> int:
        return self.height() - _AXIS - 1  # the baseline's row

    def _x(self, t: datetime) -> float:
        start, end = self._span()
        total = (end - start).total_seconds()
        return (self.width() - _END) * ((t - start).total_seconds() / total if total else 0)

    def _y(self, level: int) -> float:
        # 1 px inside at both ends, so the 2 px line is never cut
        return 1 + (self._base() - 2) * (1 - min(max(level, 0), 100) / 100)

    def steps(self) -> list[tuple[float, float]]:
        """Where each level-up lands: (x, y)."""
        return [(self._x(t), self._y(level)) for t, level in self._points]

    def ticks(self) -> list[tuple[float, float, str]]:
        """Each death: (x, top of the tick, tooltip)."""
        out = []
        for d in self._deaths:
            level = next((lv for t, lv in reversed(self._points) if t <= d), None)
            x = min(max(self._x(d), 1.0), self.width() - 1.0)
            if level is None:
                tip = f"Died before level {self._points[0][1]}"
                out.append((x, float(self._base() - _EARLY_TICK), tip))
            else:
                out.append((x, self._y(level), f"Died at level {level}"))
        return out

    def level_at(self) -> QPointF:
        """Where the current level's baseline starts: 6 px above the line, else below it."""
        fm = QFontMetrics(font(Role.BIG))
        end_y = self.steps()[-1][1]
        baseline = end_y - 6
        if baseline < fm.capHeight():
            baseline = end_y + 6 + fm.capHeight()
        return QPointF(self.width() - fm.horizontalAdvance(str(self._points[-1][1])), baseline)

    def axis(self) -> tuple[str, str]:
        start, end = self._span()
        year = start.year != end.year
        return _date(start, year), _date(end, year)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        if not self._points:
            return
        p = QPainter(self)
        base, w = self._base(), self.width()
        steps = self.steps()
        line = [QPointF(*steps[0])]
        for x, y in steps[1:]:
            line += [QPointF(x, line[-1].y()), QPointF(x, y)]
        line.append(QPointF(w, line[-1].y()))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(BLOCK_TOP))
        p.drawPolygon(QPolygonF([*line, QPointF(w, base), QPointF(line[0].x(), base)]))
        pen = QPen(QColor(BONE_2), 2)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        p.drawPolyline(line)
        p.fillRect(0, base, w, 1, QColor(IRON))
        for x, top, _ in self.ticks():
            p.fillRect(QRectF(x - 1, top, 2, base - top), QColor(BONE))

        # ember: where you are
        p.fillRect(QRectF(w - 7, round(line[-1].y()) - 3, 7, 7), QColor(EMBER))
        p.setFont(font(Role.BIG))
        p.setPen(QColor(BONE))
        p.drawText(self.level_at(), str(self._points[-1][1]))

        first, last = self.axis()
        p.setFont(font(Role.SMALL))
        p.setPen(QColor(BONE_2))
        row = QRectF(0, base + 1, w, _AXIS)
        p.drawText(row, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, first)
        p.drawText(row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, last)

    def tip_at(self, x: float) -> str:
        near = [(abs(tx - x), tip) for tx, _, tip in self.ticks() if abs(tx - x) <= 3]
        return min(near)[1] if near else ""

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            text = self.tip_at(event.pos().x()) if self._points else ""
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


def _date(t: datetime, year: bool) -> str:
    return f"{t.day} {t:%b %Y}" if year else f"{t.day} {t:%b}"


class _Tick(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(2, 12)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        QPainter(self).fillRect(self.rect(), QColor(BONE))


class _DeathKey(QWidget):
    """What the plot's ticks mean: a tick, how many, "deaths"."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(22)  # the heading's row
        self.setToolTip("Deaths in the game log poe-coach has read for this character.")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self.label = v4_label("", Role.SMALL, "text2")
        lay.addWidget(_Tick())
        lay.addWidget(self.label)

    def set_count(self, n: int) -> None:
        text = f"{n} death{'' if n == 1 else 's'}"
        self.label.setText(text)
        self.setAccessibleName(text)
        self.setVisible(n > 0)


class LevelPlot(Stone):
    """The whole "Level" stone. Fewer than two level-ups: one line, never a stand-in curve."""

    def __init__(self) -> None:
        super().__init__()
        self.head = BlockHead("Level")
        self.plot = _Plot()
        self.key = _DeathKey()
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.head, 1)
        row.addWidget(self.key, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(row)
        self.body.addSpacing(2)
        self.body.addWidget(self.plot, 1)
        self.empty = v4_label("No level-ups read yet", Role.BODY, "text2")
        self.body.addWidget(self.empty, 1, Qt.AlignmentFlag.AlignTop)
        self.plot.hide()

    def set_history(self, history: LevelHistory) -> None:
        self.plot.set_history(history)
        shown = len(history.points) >= 2
        partial = shown and not history.from_start
        first = history.points[0].level if partial else 0
        deaths = len(history.deaths) if shown else 0
        self.key.set_count(deaths)
        dot = " ·" if deaths else ""
        self.head.set_aside(f"from level {first}{dot}" if partial else "")
        self.head.aside.setToolTip(
            f"The game log poe-coach has read starts at level {first}. "
            "Earlier levels are not shown."
            if partial
            else ""
        )
        self.plot.setVisible(shown)
        self.empty.setVisible(not shown)
