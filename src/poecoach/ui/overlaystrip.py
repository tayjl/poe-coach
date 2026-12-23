"""The strip: the guide's next two steps, always on screen and always click-through (spec §4).

The one-time hint has the same shape. Whatever holds it decides when and where it shows.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QWidget

from poecoach.ui.overlay_views import (
    Metrics,
    draw_text,
    face,
    metrics_for,
    paint_mark,
    plural,
    slot_name,
    text_width,
)
from poecoach.ui.theme import BLOCK, BONE, BONE_2, GOOD, IRON, PIT, Role
from poecoach.ui.widgets import stage_name

if TYPE_CHECKING:  # model types only: at run time the UI reads core through services
    from poecoach.core.guidepanel import GuidePanel, PanelStep

FLAGS = (  # as the panel's: it never takes focus
    Qt.WindowType.Tool
    | Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.WindowDoesNotAcceptFocus
)
_EDGE = 3  # 1 px PIT outside 2 px IRON, as the panel


class StripText(NamedTuple):
    mark: str  # guide | ok | unknown
    lines: tuple[str, ...]  # one or two
    numbered: bool = False


def _step_line(s: PanelStep, verbs: bool) -> str:
    if s.view == "tree":
        return f"{plural(s.points or 0, 'point')} to spend · {s.name}"
    if s.view == "gear":
        where = slot_name(s.target, s.where) or s.name
        if s.kind == "improve":
            return f"Improve {where}" if verbs else where
        if s.name == where:
            return f"Get rare {where.lower()}" if verbs else f"Rare {where.lower()}"
        return f"Get {s.name} · {where}" if verbs else f"{s.name} · {where}"
    if s.kind == "add_skill":
        return f"Add {s.name}" if verbs else s.name
    return f"{'Swap in' if s.kind == 'swap_support' else 'Add'} {s.name} · {s.where}"


def strip_text(panel: GuidePanel | None) -> StripText | None:
    """What the strip says; None hides it."""
    if panel is None:
        return None
    if panel.status in ("level_unknown", "no_log"):
        return StripText("unknown", ("Level unknown",))
    if panel.status == "no_stage":
        start = panel.first_level
        more = () if start is None else (f"Guide starts at Lv {start}",)
        return StripText("unknown", ("No stage for your level", *more))
    if panel.status != "ok" or panel.stage is None:
        return None
    if panel.steps:
        verbs = panel.numbers != "no_build"
        return StripText("guide", tuple(_step_line(s, verbs) for s in panel.steps[:2]), True)
    if panel.finished:
        return StripText("ok", ("Guide complete",))
    counts, stage = panel.counts, panel.stage
    unknown = [
        said
        for said, count in (
            ("Some gear not checked", counts.gear),
            ("Skills not checked", counts.skills),
            ("Tree not checked", counts.tree),
        )
        if count is None
    ]
    if unknown:
        return StripText("unknown", tuple(unknown[:2]))
    done = f"Done for Lv {stage.lvl_min}–{stage.lvl_max}"
    if stage.position == stage.total:
        return StripText("ok", (done, "Last stage of this guide"))
    if stage.next_by_hand:
        return StripText("ok", (done, f"Next: {stage_name(stage.next_by_hand)}"))
    if stage.lvl_max >= 100:
        return StripText("ok", (done,))
    return StripText("ok", (done, f"Next stage at Lv {stage.lvl_max + 1}"))


def hint_text(hotkey: str) -> StripText:
    return StripText("guide", ("Guide overlay", f"Press {hotkey} to open or close"))


class GuideStrip(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(FLAGS | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.said: StripText | None = None
        self.hotkey = ""
        self.set_metrics(metrics_for(1920, 1080))

    def set_metrics(self, m: Metrics) -> None:
        self.m = m
        self.setFixedSize(m.width, round(54 * m.k))
        self.update()

    def say(self, said: StripText, hotkey: str) -> None:
        if (said, hotkey) != (self.said, self.hotkey):
            self.said, self.hotkey = said, hotkey
            self.setAccessibleName("Next steps: " + ", ".join(said.lines))
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p, k, w, h = QPainter(self), self.m.k, self.width(), self.height()
        p.fillRect(self.rect(), QColor(PIT))
        p.fillRect(self.rect().adjusted(1, 1, -1, -1), QColor(IRON))
        p.fillRect(self.rect().adjusted(_EDGE, _EDGE, -_EDGE, -_EDGE), QColor(BLOCK))
        if self.said is None:
            return
        side = 16 * k
        colour = {"ok": GOOD, "unknown": BONE_2}.get(self.said.mark, BONE)
        paint_mark(p, self.said.mark, 12, (h - side) / 2, side, colour)
        x, end = 12 + round(side) + 9, w - 10
        if self.hotkey:
            end = self._key(p, end) - 8
        line_h = (h - 2 * _EDGE - 2) / 2
        top = _EDGE + 1 if len(self.said.lines) > 1 else (h - line_h) / 2
        for n, text in enumerate(self.said.lines):
            f = face(Role.BODY if n else Role.VALUE, k)
            ink = BONE_2 if n else BONE
            rect = QRectF(x, top + n * line_h, end - x, line_h)
            if self.said.numbered:
                draw_text(p, rect, str(n + 1), f, BONE_2)
                rect.setLeft(x + round(16 * k))
            draw_text(p, rect, text, f, ink)

    def _key(self, p: QPainter, end: int) -> int:
        """The hotkey as a key cap, as in the panel's foot. Returns its left edge."""
        small, high = face(Role.SMALL, self.m.k), round(20 * self.m.k)
        width = text_width(small, self.hotkey) + 12
        cap = QRect(end - width, (self.height() - high) // 2, width, high)
        p.fillRect(cap, QColor(IRON))
        p.fillRect(cap.adjusted(1, 1, -1, -2), QColor(PIT))
        draw_text(p, QRectF(cap), self.hotkey, small, BONE, Qt.AlignmentFlag.AlignHCenter)
        return cap.x()
