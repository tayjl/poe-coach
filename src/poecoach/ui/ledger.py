"""The Character page's painted numbers (redesign spec 3.2): hero, pools, defences, attributes.

Every widget takes `set_stats(stats, why)`; `why` is what the tooltips say while `stats` is None.
`HeroPair` and `PoolShelf` paint their own ground and stack with no gap, outside any `Stone`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QPolygonF,
    QRegion,
    QResizeEvent,
)
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QVBoxLayout, QWidget

from poecoach.core.services import BuildStats, MainSkill, SkillDps
from poecoach.ui.art import symbol_image
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.picker import UNITS
from poecoach.ui.theme import (
    BLOCK,
    BLOCK_HI,
    BONE,
    BONE_2,
    BONE_3,
    CHAOS,
    COLD,
    EMBER,
    ES,
    FIRE,
    HERO_COMPACT_PX,
    IRON_DIM,
    LIFE,
    LIGHTNING,
    PIT,
    WARN,
    Role,
    font,
)
from poecoach.ui.widgets import DASH, fmt_big, or_dash

NO_NUMBERS = "No PoB numbers yet"
NO_EHP = "Effective hit pool: PoB has no number for this build's settings."
_SOURCE = "PoB, your build's settings."
_NO_AVG_HIT = "Average hit: not known. PoB gives no single average hit when both weapons hit."
_PAD = 4  # side inset of the ledger's rows, so a hover ground and a focus ring clear the content
_LEFT = Qt.AlignmentFlag.AlignLeft
_RIGHT = Qt.AlignmentFlag.AlignRight
_UNIT_LABELS = {"per_s": "DPS", "dot": "DoT DPS", "per_use": "Per use", "per_minion": "Per minion"}
# key, row label, colour of the square and bar, colour of the number
_DEFENCES = (
    ("physical", "Physical", BONE_2, BONE),
    ("fire", "Fire", FIRE, FIRE),
    ("cold", "Cold", COLD, COLD),
    ("lightning", "Lightning", LIGHTNING, LIGHTNING),
    ("chaos", "Chaos", CHAOS, CHAOS),
)


def _text(
    p: QPainter,
    rect: QRectF,
    text: str,
    face: QFont,
    colour: str,
    align: Qt.AlignmentFlag = _LEFT,
) -> None:
    p.setFont(face)
    p.setPen(QColor(colour))
    flags = align.value | Qt.AlignmentFlag.AlignVCenter.value | Qt.TextFlag.TextDontClip.value
    p.drawText(rect, flags, text)


def _bang(p: QPainter, widget: QWidget, x: float, mid: float) -> None:
    """The "needs attention" mark, about 4 x 14 px, centred on (x, mid)."""
    img = symbol_image("mark-warn", 15, 15, WARN, widget.devicePixelRatioF())
    p.drawImage(QPointF(x - 7.75, mid - 7.5), img)


def _pct(value: float) -> str:
    return f"{round(value)}%".replace("-", "−")


def _penalty(stats: BuildStats, act: int | None) -> str:
    p = abs(stats.res_penalty)
    if act is None:
        return f"Assumes endgame, act unknown (−{p}%)"
    return f"Act {act} penalty −{p}%" if p else f"Act {act}: no penalty"


class _Cell(QWidget):
    """A number over its short label."""

    def __init__(
        self,
        label: str,
        role: Role,
        value_height: int,
        *,
        label_role: Role = Role.SMALL,
        label_height: int = 16,
        align: Qt.AlignmentFlag = _LEFT,
        divided: bool = False,
        lead: int = 0,
    ) -> None:
        super().__init__()
        self.label = label
        self.face = font(role)
        self.value_height = value_height
        self._label_role = label_role
        self._label_height = label_height
        self._align = align
        self.divided = divided  # a hairline at the left, then 10 px of air
        self.lead = lead  # inset of a cell without one
        self.top = 0  # air above the number; the hairline keeps the same air below
        self.value = DASH
        self.colour = BONE_3
        self.show_label = True
        self.setFixedHeight(value_height + label_height)

    def resize_type(self, face: QFont, value_height: int, label_height: int) -> None:
        self.face, self.value_height, self._label_height = face, value_height, label_height
        self.setFixedHeight(value_height + label_height)
        self.update()

    def set_value(self, value: str, tip: str, colour: str = BONE) -> None:
        self.value = value
        self.colour = BONE_3 if value == DASH else colour
        self.setToolTip(tip)
        # a screen reader says nothing useful for a dash
        spoken = "unknown" if value == DASH else value
        self.setAccessibleName(f"{self.label} {spoken}. {tip}".strip())
        self.update()

    def content(self) -> QRectF:
        left = 10 if self.divided else self.lead
        return QRectF(left, 0, self.width() - left, self.height())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        if self.divided:
            p.fillRect(0, self.top, 1, self.height() - 2 * self.top, QColor(IRON_DIM))
        box = self.content()
        row = QRectF(box.left(), self.top, box.width(), self.value_height)
        _text(p, row, self.value, self.face, self.colour, self._align)
        if not self.show_label:  # the pair paints a skill line there
            return
        row = QRectF(box.left(), self.top + self.value_height, box.width(), self._label_height)
        _text(p, row, self.label, font(self._label_role), BONE_2, self._align)


@dataclass(frozen=True)
class _Line:
    """What the label row says while it names a skill."""

    name: str
    lead: str = ""  # lead and tail are never elided ("! … is gone")
    tail: str = ""
    colour: str = BONE
    part: str | None = None
    unit: str | None = None
    extras: tuple[tuple[str, str, str], ...] = ()  # name, number, colour of the number
    note: str = ""  # the trail instead of the extras; a WARN one is never dropped
    note_colour: str = BONE_2
    button: bool = False
    tip: str = ""
    spoken: str = ""


class _SkillLine(FocusVisible, QAbstractButton):
    """The label row as a skill line. It covers the whole pair but is masked to the line and,
    when it is a button, the whole left cell; so a click on EHP goes to EHP."""

    def __init__(self, pair: HeroPair) -> None:
        super().__init__(pair)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # before any setTabOrder
        self.line: _Line | None = None
        self.pieces: list[tuple[QRectF, str, QFont, str]] = []
        self.caret: QRectF | None = None
        self.area = QRectF()  # the line itself, without the focus ring's air
        self.hide()

    def set_line(self, line: _Line | None) -> None:
        self.line = line
        if line is None:
            self.setToolTip("")
            self.setAccessibleName("")
            self.hide()
            return
        policy = Qt.FocusPolicy.StrongFocus if line.button else Qt.FocusPolicy.NoFocus
        self.setFocusPolicy(policy)
        self.setAccessibleName(line.spoken)
        self.fit()
        self.show()
        self.raise_()

    def fit(self) -> None:
        """Too long: the trail goes first (a warning stays), then the part, then the name."""
        line = self.line
        if line is None:
            return
        pair: HeroPair = self.parentWidget()
        pair.layout().activate()
        self.setGeometry(pair.rect())
        left, ehp = pair.dps.geometry(), pair.ehp.geometry()
        top = left.y() + pair.dps.value_height
        height = pair.dps.height() - pair.dps.value_height
        label, small, strong = font(Role.LABEL), font(Role.SMALL), font(Role.SMALL)
        strong.setWeight(QFont.Weight.DemiBold)

        def width(text: str, face: QFont) -> int:
            return QFontMetrics(face).horizontalAdvance(text)

        # 32 before "EHP": any closer and the last number on the line reads as its pair
        room = ehp.x() + ehp.width() - width(pair.ehp.label, label) - 32 - left.x()

        def row(name: str, part: str | None, trail: list) -> list:
            out = [(0, line.lead + name + line.tail, label, line.colour)]
            out += [(5, part, label, BONE_2)] if part else []
            out += [(5, f"· {line.unit}", label, BONE_2)] if line.unit else []
            out += [(5, "", label, "")] if line.button else []  # the caret
            return out + trail

        def used(items: list) -> int:
            return sum(gap + (width(t, f) if c else 8) for gap, t, f, c in items)

        full: list = []
        for i, (name, number, colour) in enumerate(line.extras):
            full.append((0 if i else 10, f"· {name} " if i else f"{name} ", small, BONE_2))
            full.append((0, f"{number} " if i < len(line.extras) - 1 else number, strong, colour))
        note = [(10, line.note, small, line.note_colour)] if line.note else []
        if line.note_colour == WARN:
            trails = [note]
        elif line.extras:
            n = len(line.extras)
            trails = [full, [(10, f"+{n} skill{'s' if n > 1 else ''}", small, BONE_2)], []]
        else:
            trails = [note, []]
        name, part = line.name, line.part
        trail = next((t for t in trails if used(row(name, part, t)) <= room), None)
        if trail is None:
            trail, part = trails[-1], None
            spare = room - used(row("", None, trail))
            if width(name, label) > spare:
                name = QFontMetrics(label).elidedText(name, Qt.TextElideMode.ElideRight, spare)

        x = float(left.x())
        self.pieces, self.caret = [], None
        for gap, text, face, colour in row(name, part, trail):
            x += gap
            if not colour:
                self.caret = QRectF(x, top + (height - 5) // 2, 8, 5)
                x += 8
                continue
            w = width(text, face)
            self.pieces.append((QRectF(x, top, w, height), text, face, colour))
            x += w
        self.area = QRectF(left.x(), top, x - left.x(), height)
        mask = QRegion(self.area.adjusted(-4, -2, 4, 2).toAlignedRect())
        if line.button:
            mask += QRegion(0, 0, left.x() + left.width(), pair.height())
        self.setMask(mask)
        tip = [line.tip] if line.tip else []
        if name != line.name:  # elided
            tip.append(line.name)
        if line.extras and trail is not full:
            tip += [f"{n} {v}" for n, v, _ in line.extras]
        self.setToolTip("\n".join(tip))
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
            self.click()
            return
        super().keyPressEvent(event)  # Space

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        self.update()

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        for rect, text, face, colour in self.pieces:
            _text(p, rect, text, face, colour)
        if self.caret is not None:
            c = self.caret
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(EMBER if self.underMouse() else BONE_2))
            tip = QPointF(c.center().x(), c.bottom())
            p.drawPolygon(QPolygonF([c.topLeft(), c.topRight(), tip]))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.focus_visible:
            paint_focus_ring(p, self.area.adjusted(-4, -2, 4, 2), 0)


def _skill_line(skill: MainSkill, stats: BuildStats | None) -> tuple[str, _Line]:
    """The DPS number and the label row for a resolved main skill."""
    if skill.state == "ask":
        said = "Pick main skill. No DPS yet."
        return DASH, _Line(
            "Pick main skill", lead="! ", colour=WARN, button=True,
            tip="Your PoB save marks none", spoken=said,
        )  # fmt: skip
    if skill.state == "missing":
        gone = skill.missing or "Main skill"
        return DASH, _Line(
            gone, lead="! ", tail=" is gone", colour=WARN, button=True,
            tip="Not in your newer PoB save. Pick a skill.",
            spoken=f"{gone} is gone. Pick main skill.",
        )  # fmt: skip
    main = skill.main
    if skill.state == "none" or main is None:
        return DASH, _Line(
            "No damage skill", colour=BONE_2,
            tip="PoB has a damage number for none of your skills", spoken="No damage skill",
        )  # fmt: skip

    def said(s: SkillDps, unit: str | None = None) -> str:
        if s.value is None:
            return "no number"
        return f"{fmt_big(s.value)} {UNITS.get(unit or s.unit or '', 'DPS')}"

    name = main.name or main.id
    number = DASH if main.value is None else fmt_big(main.value)
    unit = _UNIT_LABELS.get(main.unit or "", "DPS")
    source = "From your PoB save" if skill.state == "auto" else "Your choice"
    if main.value is None:
        source = "PoB gives no number for this skill"
    elif skill.missing:
        source = f"{skill.missing} is not in your newer PoB save"
    tip = [source]
    if main.value is not None and stats is not None:
        parts = []
        if stats.avg_hit is not None:
            parts.append(f"Avg hit {fmt_big(stats.avg_hit)}")
        if stats.hits_per_s is not None:
            parts.append(f"{stats.hits_per_s:.2f} per second")
        if stats.hit_chance is not None:
            parts.append(f"{_pct(stats.hit_chance)} hit chance")
        tip += [" · ".join(parts)] if parts else []
    extras, spoken = [], []
    for s in skill.extras:
        # an extra in the main skill's unit goes without it: one unit word per line
        shown = DASH if s.value is None else fmt_big(s.value)
        if s.value is not None and s.unit != main.unit:
            shown = said(s)
        extras.append((s.name or s.id, shown, BONE))
        spoken.append(f"{s.name or s.id} {said(s)}")
    spoken_number = "No number" if main.value is None else f"{number} {unit}"
    words = f"Main skill: {', '.join(t for t in (name, main.part) if t)}. {spoken_number}."
    words = f"{words} {source}." + (f" Also {', '.join(spoken)}." if spoken else "")
    note = "! 1 skill gone" if skill.missing else "auto" if skill.state == "auto" else ""
    return number, _Line(
        name, part=main.part, unit="no number" if main.value is None else unit,
        extras=tuple(extras), note=note, note_colour=WARN if skill.missing else BONE_2,
        button=True, tip="\n".join(tip), spoken=words,
    )  # fmt: skip


class HeroPair(QWidget):
    """DPS at the left edge, EHP at the right, a hairline between, on the raised ground."""

    def __init__(self) -> None:
        super().__init__()
        self.dps = _Cell("DPS", Role.HERO, 52, label_role=Role.LABEL, label_height=18)
        self.ehp = _Cell("EHP", Role.HERO, 52, label_role=Role.LABEL, label_height=18, align=_RIGHT)
        self._lay = QHBoxLayout(self)
        self._lay.setSpacing(1)
        self._lay.addWidget(self.dps, 1)
        self._lay.addWidget(self.ehp, 1)
        self.line = _SkillLine(self)
        self.set_compact(False)
        self.set_stats(None)

    def set_compact(self, compact: bool) -> None:
        face = font(Role.HERO)
        if compact:
            face.setPixelSize(HERO_COMPACT_PX)
        for cell in (self.dps, self.ehp):
            cell.resize_type(face, 40 if compact else 52, 16 if compact else 18)
        self._lay.setContentsMargins(10, 7 if compact else 11, 11, 4 if compact else 8)
        self.setFixedHeight(67 if compact else 89)
        self.line.fit()

    def set_skill(
        self,
        name: str | None,
        extras: Sequence[tuple[str, str, str]] = (),
        unit: str = "DPS",
    ) -> None:
        """Name the skill in the label row, not clickable: `name · unit`, then `extras` as
        (name, number text, number colour); "+n skills" and the tooltip when they don't fit.
        None puts the plain label back. Call it after the DPS number is set."""
        if name is None:
            self._show_line(None)
            return
        said = [f"{name} {unit} {self.dps.value}", *(f"{n} {v}" for n, v, _ in extras)]
        line = _Line(name, unit=unit, extras=tuple(extras), spoken=". ".join(said) + ".")
        self._show_line(line)

    def _show_line(self, line: _Line | None) -> None:
        self.dps.show_label = line is None
        self.dps.update()
        self.line.set_line(line)

    def set_stats(
        self,
        stats: BuildStats | None,
        why: str = NO_NUMBERS,
        skill: MainSkill | None = None,
        working: tuple[SkillDps | None] | None = None,
    ) -> None:
        """`skill`: the resolved main skill, None before it is known. `working`: what was just
        picked, (None,) for automatic; its number is not there yet."""
        if stats is None:
            self.dps.label = "DPS"
            self.dps.set_value(DASH, f"Damage per second: {why}.")
            self.ehp.set_value(DASH, f"Effective hit pool: {why}.")
        else:
            self._show_stats(stats)
        line = None
        if working is not None:
            picked = working[0]
            name = "DPS" if picked is None else picked.name or picked.id
            line = _Line(
                name,
                part=picked.part if picked else None,
                unit=_UNIT_LABELS.get(picked.unit or "", "DPS") if picked else None,
                button=True,
                tip="PoB is working",
                spoken=f"Main skill: {name}. PoB is working.",
            )
            self.dps.set_value(DASH, line.tip)
        elif skill is not None:
            number, line = _skill_line(skill, stats)
            self.dps.set_value(number, line.tip)
        self._show_line(line)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.line.fit()

    def _show_stats(self, stats: BuildStats) -> None:
        parts = []
        if stats.avg_hit is not None:
            parts.append(f"Avg hit {fmt_big(stats.avg_hit)}")
        if stats.hits_per_s is not None:
            parts.append(f"{stats.hits_per_s:.2f} per second")
        if stats.hit_chance is not None:
            parts.append(f"{_pct(stats.hit_chance)} hit chance")
        tip = "Damage per second, PoB."
        self.dps.label = stats.dps_label
        dps = DASH if stats.dps is None else fmt_big(stats.dps)
        self.dps.set_value(dps, f"{tip} {' · '.join(parts)}" if parts else tip)
        if stats.ehp is None:
            self.ehp.set_value(DASH, NO_EHP)
        else:
            self.ehp.set_value(fmt_big(stats.ehp), "Effective hit pool, PoB")

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(BLOCK_HI))
        p.fillRect(0, 0, w, 1, QColor(IRON_DIM))
        p.fillRect(0, 0, 1, h, QColor(IRON_DIM))
        top = self._lay.contentsMargins().top()
        # it parts the two numbers only: lower down it would cut the skill line
        length = self.dps.value_height - 10
        p.fillRect(self.dps.geometry().right() + 1, top + 6, 1, length, QColor(IRON_DIM))


class PoolShelf(QWidget):
    """Life, ES, Mana and Spirit on the flat shelf under the hero."""

    def __init__(self) -> None:
        super().__init__()
        self._lay = QHBoxLayout(self)
        self._lay.setSpacing(0)
        self.cells: dict[str, _Cell] = {}
        for key, label in (("life", "Life"), ("es", "ES"), ("mana", "Mana"), ("spirit", "Spirit")):
            cell = _Cell(label, Role.FIGURE, 24, divided=bool(self.cells))
            self.cells[key] = cell
            self._lay.addWidget(cell, 1)
        self.set_compact(False)
        self.set_stats(None)

    def set_compact(self, compact: bool) -> None:
        edge = 5 if compact else 8
        self._lay.setContentsMargins(10, edge, 11, edge if compact else 8)
        self.setFixedHeight(40 + 2 * edge)

    def set_stats(self, stats: BuildStats | None, why: str = NO_NUMBERS) -> None:
        for key, cell in self.cells.items():
            full = "Energy shield" if key == "es" else cell.label
            if stats is None:
                cell.set_value(DASH, f"{full}: {why}.")
            else:
                colour = {"life": LIFE, "es": ES}.get(key, BONE)
                cell.set_value(fmt_big(getattr(stats, key)), full, colour)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        p.fillRect(0, 0, self.width(), 1, QColor(IRON_DIM))
        p.fillRect(0, 0, 1, self.height(), QColor(IRON_DIM))


class DefenceRow(FocusVisible, QWidget):
    """Square, name, value, gap under cap, biggest hit survived and its bar."""

    def __init__(self, key: str, label: str, mark: str, ink: str) -> None:
        super().__init__()
        self.key, self.label, self._mark, self._ink = key, label, mark, ink
        self.value = self.hit = DASH
        self.gap = ""
        self.share: float | None = None  # bar length, 0 to 1; None draws no bar
        self.weakest = False
        self.hovered = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(2 * _PAD + 244 + 30)

    def set_data(
        self, stats: BuildStats | None, why: str, top: float, weakest: str, act: int | None = None
    ) -> None:
        key, low = self.key, self.label.lower()
        phys = key == "physical"
        what = "Physical damage reduction" if phys else f"{self.label} resistance"
        self.value = self.hit = DASH
        self.gap, self.share, self.weakest = "", None, False
        if stats is None:
            tip = f"{what}: {why}."
        else:
            value = stats.phys_reduction if phys else stats.res.get(key)
            missing = 0 if phys else stats.res_missing.get(key, 0)
            if value is not None:
                self.value = _pct(value)
                what = f"{what} {self.value}"
            else:
                what = f"{what}: not reported by PoB"
            if missing > 0:
                self.gap = f"−{missing:g}"
                what = f"{what}, {missing:g}% under the cap"
            if key in stats.max_hit_unlimited:
                self.hit, self.share = "∞", 1.0
                hit_tip = f"No single {low} hit kills you"
            elif key in stats.max_hit:
                hit = stats.max_hit[key]
                self.hit, self.share = fmt_big(hit), hit / top if top > 0 else 0.0
                hit_tip = f"Biggest single {low} hit you survive: {hit:,.0f}"
            else:
                hit_tip = f"PoB gives no {low} max hit"
            self.weakest = key == weakest
            if key in ("fire", "cold", "lightning"):  # the penalty is elemental only
                hit_tip = f"{hit_tip}. {_penalty(stats, act)}"
            tip = f"{'Weakest: ' if self.weakest else ''}{what}. {hit_tip}. {_SOURCE}"
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.update()

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        self.hovered = True
        self.update()

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self.hovered = False
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        lit = self.hovered or self.focus_visible
        if lit:
            p.fillRect(self.rect(), QColor(BLOCK_HI))
        x, mid = _PAD, h / 2
        p.fillRect(QRectF(x, mid - 3, 6, 6), QColor(self._mark))
        _text(p, QRectF(x + 12, 0, 68, h), self.label, font(Role.LABEL), BONE if lit else BONE_2)
        number = font(Role.VALUE)
        ink = BONE_3 if self.value == DASH else self._ink
        _text(p, QRectF(x + 80, 0, 44, h), self.value, number, ink, _RIGHT)
        _text(p, QRectF(x + 130, 0, 46, h), self.gap, font(Role.SMALL), WARN)
        ink = BONE_3 if self.hit == DASH else WARN if self.weakest else BONE
        _text(p, QRectF(x + 182, 0, 56, h), self.hit, number, ink, _RIGHT)
        if self.weakest:
            p.setFont(number)
            _bang(p, self, x + 238 - p.fontMetrics().horizontalAdvance(self.hit) - 8, mid)
        if self.share is not None:
            left, top = x + 244, round(mid - 4)
            full = w - _PAD - left
            p.fillRect(left, top, full, 8, QColor(PIT))
            end = left + full * min(max(self.share, 0.0), 1.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._mark))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            # the same knife cut as the item silhouettes
            cut = [(left, top), (end, top), (max(left, end - 4), top + 8), (left, top + 8)]
            p.drawPolygon(QPolygonF([QPointF(*point) for point in cut]))
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()), 0)
        if lit:
            p.fillRect(0, 0, 2, h, QColor(EMBER))


class DefenceTable(QWidget):
    """The five defence rows; the heading above them is the page's."""

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.rows: dict[str, DefenceRow] = {}
        for key, label, mark, ink in _DEFENCES:
            row = self.rows[key] = DefenceRow(key, label, mark, ink)
            lay.addWidget(row)
        self.set_compact(False)
        self.set_stats(None)

    def set_compact(self, compact: bool, tight: bool = False) -> None:
        """`tight`: the full-size rows give up 1 px each to the page's mismatch line."""
        for row in self.rows.values():
            row.setFixedHeight(22 if compact else 29 if tight else 30)

    def set_stats(
        self, stats: BuildStats | None, why: str = NO_NUMBERS, act: int | None = None
    ) -> None:
        hits: dict[str, float] = {}
        if stats is not None:
            hits = {
                k: v
                for k, v in stats.max_hit.items()
                if k in self.rows and k not in stats.max_hit_unlimited
            }
        ranked = sorted(hits, key=hits.__getitem__)
        # flagged only when it is under half the next lowest; an unlimited type never counts
        weakest = ranked[0] if len(ranked) > 1 and hits[ranked[0]] * 2 < hits[ranked[1]] else ""
        top = max(hits.values(), default=0.0)
        for row in self.rows.values():
            row.set_data(stats, why, top, weakest, act)

    def focus_stat(self, key: str) -> bool:
        """Focus the row of `key` (physical, fire, cold, lightning, chaos); False if not here."""
        if key not in self.rows:
            return False
        self.rows[key].setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True


class NumberRow(QWidget):
    """Three numbers split by hairlines: `NumberRow("guard")` or `NumberRow("offence")`."""

    _CELLS = {
        # BuildStats field, label, tooltip
        "guard": (
            ("armour", "Armour", "Armour"),
            ("evasion", "Evasion", "Evasion"),
            ("block", "Block", "Chance to block"),
        ),
        "offence": (
            ("avg_hit", "Avg hit", "Average hit"),
            ("hits_per_s", "Per second", "Hits per second"),
            ("hit_chance", "Hit chance", "Hit chance"),
        ),
    }

    def __init__(self, kind: str) -> None:
        super().__init__()
        self._kind = kind
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, _PAD, 0)
        lay.setSpacing(0)
        self.cells: dict[str, _Cell] = {}
        for key, label, _tip in self._CELLS[kind]:
            cell = self.cells[key] = _Cell(
                label, Role.VALUE, 20, divided=bool(self.cells), lead=_PAD
            )
            lay.addWidget(cell, 1)
        self.setFixedHeight(36)
        self.set_stats(None)

    def set_stats(self, stats: BuildStats | None, why: str = NO_NUMBERS) -> None:
        for key, _label, tip in self._CELLS[self._kind]:
            value = None if stats is None else getattr(stats, key)
            if value is None:
                if stats is None:
                    said = f"{tip}: {why}."
                elif key == "avg_hit":
                    said = _NO_AVG_HIT
                else:
                    said = f"{tip}: PoB does not report it."
                self.cells[key].set_value(DASH, said)
                continue
            if key == "hits_per_s":
                shown = f"{value:.2f}"
            elif key in ("block", "hit_chance"):
                shown = _pct(value)
            else:
                shown = or_dash(value)
            self.cells[key].set_value(shown, tip)


class _AttrCell(FocusVisible, _Cell):
    def __init__(self, key: str, label: str, divided: bool) -> None:
        super().__init__(label, Role.VALUE, 20, divided=divided, lead=_PAD)
        self.key = key
        self.short = False
        self.fill: float | None = None  # bar and tick, 0 to 1 of the bar; None without a need
        self.tick: float | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.top = 3  # room for the focus ring above the number and under the tick
        self.setFixedHeight(49)  # value 20, label 16, then the bar and its tick

    def set_data(self, stats: BuildStats | None, why: str) -> None:
        self.short, self.fill, self.tick = False, None, None
        if stats is None:
            self.set_value(DASH, f"{self.label}: {why}.")
        else:
            have = {"str": stats.str_, "dex": stats.dex, "int": stats.int_}[self.key]
            need = stats.req.get(self.key)
            tip = f"{self.label} {have}."
            if need is not None:
                top = max(have, need) * 1.12
                self.fill, self.tick = (have / top, need / top) if top > 0 else (0.0, 0.0)
                tip += f" Highest requirement on your gear and gems: {need}."
                self.short = have < need
                if self.short:
                    tip += f" {need - have} short."
            self.set_value(fmt_big(have), tip, WARN if self.short else BONE)
        self.setAccessibleName(self.toolTip())

    def bar(self) -> QRectF:
        box = self.content()
        return QRectF(box.left(), 40, box.width() - 10, 4)  # 10 px short of the next divider

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        if self.short:
            p.setFont(self.face)
            end = self.content().left() + p.fontMetrics().horizontalAdvance(self.value)
            _bang(p, self, end + 8, self.top + self.value_height / 2)
        if self.fill is not None and self.tick is not None:
            bar = self.bar()
            p.fillRect(bar, QColor(PIT))
            fill = QRectF(bar.left(), bar.top(), round(bar.width() * self.fill), bar.height())
            p.fillRect(fill, QColor(WARN if self.short else BONE_2))
            x = bar.left() + round(bar.width() * self.tick)
            p.fillRect(QRectF(x, bar.top() - 2, 1, 8), QColor(BONE))
            if x < fill.right():  # bone fades into the fill: cut the tick out of it instead
                p.fillRect(QRectF(x, bar.top(), 1, bar.height()), QColor(PIT))
        if self.focus_visible:
            paint_focus_ring(p, QRectF(self.rect()).adjusted(1 if self.divided else 0, 0, 0, 0), 0)


class AttrRow(QWidget):
    """Str, Dex and Int, each over a bar with a tick at the highest requirement."""

    def __init__(self) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, _PAD, 0)
        lay.setSpacing(0)
        self.cells: dict[str, _AttrCell] = {}
        for key, label in (("str", "Str"), ("dex", "Dex"), ("int", "Int")):
            cell = self.cells[key] = _AttrCell(key, label, bool(self.cells))
            lay.addWidget(cell, 1)
        self.setFixedHeight(49)
        self.set_stats(None)

    def set_stats(self, stats: BuildStats | None, why: str = NO_NUMBERS) -> None:
        for cell in self.cells.values():
            cell.set_data(stats, why)

    def focus_stat(self, key: str) -> bool:
        """Focus the cell of `key` (str, dex, int); False if not here."""
        if key not in self.cells:
            return False
        self.cells[key].setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True
