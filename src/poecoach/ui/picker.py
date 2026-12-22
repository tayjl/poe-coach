"""The Character page's pair picker (the menu under the name plate and the mismatch line) and
the main skill list."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QHideEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QShowEvent,
)
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QMenu, QPushButton, QWidget

from poecoach.ui.ornament import paint_focus_ring
from poecoach.ui.theme import (
    BLOCK,
    BLOCK_HI,
    BONE,
    BONE_2,
    BONE_3,
    CRIMSON,
    IRON,
    IRON_DIM,
    PIT,
    WARN,
    Role,
    apply_font,
    font,
)
from poecoach.ui.widgets import DASH, ElidedLabel, MarkLabel, fmt_big

if TYPE_CHECKING:
    from poecoach.core.services import MainSkill

# Provisional wording (tracked-pairs decision 3).
MIS_ACTION = "I've switched back"
MIS_ACTION_NAME = "I'm on the chosen character, {chosen}"
MIS_ACTION_TIP = (
    "The game log names a character only on a level-up, a death or your own chat, so it can be "
    "behind. Click if you are playing the chosen character."
)
CLEAR_OLD = "Hide old gear"
KEEP_OLD = "Keep"
CLEAR_TIP = "Old gear and item checks are hidden, not deleted. Newer gear stays."
KEEP_TIP = "Old gear and item checks stay shown, not hidden or deleted. Newer gear stays."
IN_GAME = "! in game"
SAVE_GONE = "! save missing"
EDIT_PAIRS = "Edit pairs…"
BUILD_W = 180
CHANGE_PAIR = "Change pair"
ADD = "Add {name}…"
UNITS = {"per_s": "DPS", "dot": "DoT DPS", "per_use": "per use", "per_minion": "per minion"}
MAX_EXTRAS = 2
ROW_H = 28
HEAD_PAD = 23  # above the rows, inside the 1 px border: 3 and the 20 px head
FOOT_PAD = 32  # below them: rule 7, boss line 22, 3


class PairMenu(QMenu):
    """27 px rows: marker, name and a right-hand note. Painted here so the note can be amber;
    the action text stays "name<tab>note" for keyboard type-ahead and screen readers."""

    def __init__(self, parent: QWidget, width: int) -> None:
        super().__init__(parent)
        self.setObjectName("pairmenu")
        self.setTitle("Pairs")
        self.setAccessibleName("Pairs")
        self.setToolTipsVisible(True)
        apply_font(self, Role.BODY)
        self.setFixedWidth(width)

    def add_row(
        self, name: str, note: str, data: Any, active: bool | None = None, build: str = ""
    ) -> None:
        """`note` is amber when it starts with "!"; `build` tells same-named pairs apart."""
        said = " · ".join(t for t in (note, build) if t)
        action = self.addAction(f"{name.replace('&', '&&')}\t{said}" if said else name)
        action.setData(data)
        action.setToolTip(f"{name}\n{build}" if build else name)
        action.setProperty("active", active)
        action.setProperty("name", name)
        action.setProperty("note", note)
        action.setProperty("build", build)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        p.setPen(QColor(IRON))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        fm = self.fontMetrics()
        for action in self.actions():
            r = self.actionGeometry(action)
            if action.isSeparator():
                p.fillRect(r.x(), r.center().y(), r.width(), 1, QColor(IRON_DIM))
                continue
            current = action is self.activeAction()
            if current:
                p.fillRect(r, QColor(BLOCK_HI))
            active = action.property("active")
            square = QRect(r.x() + 8, r.center().y() - 3, 8, 8)
            if active is True:
                p.fillRect(square, QColor(CRIMSON))
            elif active is False:
                p.setPen(QColor(IRON))
                p.drawRect(square.adjusted(0, 0, -1, -1))
            note = action.property("note") or ""
            note_w = fm.horizontalAdvance(note)
            # the build may use what the full name and the gaps leave, never less than BUILD_W
            name_w = fm.horizontalAdvance(action.property("name"))
            left = r.right() - 8 - (r.x() + 24) - name_w - 8 - (note_w + 8 if note else 0)
            build = fm.elidedText(
                action.property("build") or "",
                Qt.TextElideMode.ElideMiddle,
                max(BUILD_W, left),
            )
            build_w = fm.horizontalAdvance(build)
            right_w = note_w + build_w + (8 if note and build else 0)
            text_x = r.x() + 24
            room = r.right() - 8 - right_w - (8 if right_w else 0) - text_x
            name = fm.elidedText(action.property("name"), Qt.TextElideMode.ElideRight, room)
            line = Qt.AlignmentFlag.AlignVCenter
            p.setPen(QColor(BONE))
            p.drawText(QRect(text_x, r.y(), room, r.height()), line, name)
            if note:
                p.setPen(QColor(WARN if note.startswith("!") else BONE_2))
                x = r.right() - 8 - right_w
                p.drawText(QRect(x, r.y(), note_w + 1, r.height()), line, note)
            if build:
                p.setPen(QColor(BONE_2))
                x = r.right() - 8 - build_w
                p.drawText(QRect(x, r.y(), build_w + 1, r.height()), line, build)
            if current:
                paint_focus_ring(p, QRectF(r), 0)


class _AlsoBox(QCheckBox):
    """A skill row's second click zone. A child widget, so its clicks never reach the menu's
    row, and a screen reader finds a real check box."""

    def __init__(self, menu: QMenu, action: QAction, name: str) -> None:
        super().__init__(menu)
        self._action = action
        self.setAccessibleName(f"Also show {name}")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keys stay on the menu
        self.setStyleSheet("QCheckBox { border: none; min-height: 0; spacing: 0; }")
        self.setFixedSize(ROW_H, ROW_H)

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802
        return self.rect().contains(pos)  # a checkbox otherwise takes only its indicator

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802
        self.parentWidget().setActiveAction(self._action)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        square = QRect(8, 8, 12, 12)
        if not self.isEnabled():
            p.setPen(QColor(IRON_DIM))
            p.drawRect(square.adjusted(0, 0, -1, -1))
        elif self.isChecked():
            p.fillRect(square, QColor(BONE_2))
            p.fillRect(square.adjusted(1, 1, -1, -1), QColor(PIT))
            p.fillRect(square.adjusted(3, 3, -3, -3), QColor(BONE))
        else:
            p.fillRect(square, QColor(PIT))
            p.setPen(QColor(IRON))
            p.drawRect(square.adjusted(0, 0, -1, -1))


class SkillMenu(QMenu):
    """The main skill and up to two extras. A row picks the main skill and closes; its check
    box ticks an extra and the list stays. `picked` carries (group, index) pairs, main first;
    empty means back to automatic. The head and the boss line are painted into the padding,
    so keys only ever land on rows."""

    picked = Signal(tuple)

    def __init__(self, opener: QWidget, skill: MainSkill, width: int) -> None:
        super().__init__(opener)
        self._opener = opener
        self.setObjectName("skillmenu")
        self.setTitle("Main skill")
        self.setAccessibleName("Main skill")
        self.setToolTipsVisible(True)
        apply_font(self, Role.BODY)
        # 4 + 20 above the rows, 7 + 22 + 3 + 1 below: 92 + 28 per skill, Automatic included
        self.setStyleSheet(
            "QMenu#skillmenu { menu-scrollable: 1; border: 1px solid transparent;"
            f" padding: {HEAD_PAD}px 0; }}"
            f"QMenu#skillmenu::item {{ height: {ROW_H}px; padding: 0; }}"
            "QMenu#skillmenu::separator { height: 7px; margin: 0; }"
        )
        # a style sheet has one vertical padding for a menu, so the taller foot is a margin
        self.setContentsMargins(0, 0, 0, FOOT_PAD - HEAD_PAD)
        self.setFixedWidth(width)

        main = skill.main
        self._main = (main.group, main.index) if main else None
        self._extras = [(s.group, s.index) for s in skill.extras]
        self._ask = skill.state == "ask"
        boss = "No boss"
        if skill.enemy:
            boss = skill.enemy if skill.enemy == "Boss" else f"{skill.enemy} boss"
        if skill.conditions:
            plural = "" if skill.conditions == 1 else "s"
            boss += f" · {skill.conditions} PoB condition{plural}"
        self.boss_line = boss

        self._boxes: dict[QAction, _AlsoBox] = {}
        current = None
        # a chosen skill PoB has no number for is not an option, yet it has to be replaceable
        rows = list(skill.options)
        listed = {(s.group, s.index) for s in rows}
        rows += [s for s in (main, *skill.extras) if s and (s.group, s.index) not in listed]
        for s in rows:
            key = (s.group, s.index)
            name = s.name or s.id
            is_main = key == self._main
            flags = [s.part] if s.part else []
            flags += ["not a gem"] if s.granted else []
            flags += ["triggered"] if s.triggered else []
            number = DASH if s.value is None else fmt_big(s.value)
            unit = "no number" if s.value is None else UNITS.get(s.unit or "", "")
            said = "no number" if s.value is None else f"{number} {unit}".strip()
            words = [name, said, *flags, *(["main skill"] if is_main else [])]
            action = self.addAction(", ".join(words).replace("&", "&&"))
            action.setToolTip("\n".join(t for t in (name, " · ".join(flags)) if t))
            action.setCheckable(True)
            action.setChecked(is_main)
            for prop, value in (
                ("name", name),
                ("flag", " · ".join(flags)),
                ("number", number),
                ("unit", unit),
                ("main", is_main),
            ):
                action.setProperty(prop, value)
            action.triggered.connect(partial(self._pick, key))
            if is_main:
                current = action
                continue
            box = self._boxes[action] = _AlsoBox(self, action, name)
            box.setProperty("key", key)
            box.setChecked(key in self._extras)
            box.toggled.connect(partial(self._tick, key))  # `clicked` would drop the state
        self.addSeparator()
        if self._ask:
            note = "PoB save marks none"
        else:
            note = "on · from your PoB save" if skill.state == "auto" else "from your PoB save"
        said = "PoB save marks none" if self._ask else "from your PoB save"
        self.automatic = self.addAction(f"Automatic, {said}")
        self.automatic.setProperty("name", "Automatic")
        self.automatic.setProperty("note", note)
        self.automatic.setEnabled(not self._ask)
        self.automatic.setCheckable(True)
        self.automatic.setChecked(skill.state == "auto")
        self.automatic.triggered.connect(lambda: self.picked.emit(()))
        self._first = current or self.actions()[0]
        self._refresh_boxes()

    def box(self, action: QAction) -> QCheckBox | None:
        return self._boxes.get(action)

    def sizeHint(self) -> QSize:  # noqa: N802
        # Qt sizes columns by the whole accessible name; popup() places the menu by this
        return QSize(self.maximumWidth(), super().sizeHint().height())

    def _row(self, action: QAction) -> QRect:
        """The action's place, cut to the menu: a long name makes Qt's row far wider."""
        g = self.actionGeometry(action)
        return QRect(g.x(), g.y(), self.width() - 2, g.height())

    def _pick(self, key: tuple[int, int]) -> None:
        self.picked.emit((key, *(e for e in self._extras if e != key)))

    def _tick(self, key: tuple[int, int], on: bool) -> None:
        if on:
            self._extras.append(key)
        else:
            self._extras.remove(key)
        self._refresh_boxes()
        self.picked.emit((self._main, *self._extras))

    def _refresh_boxes(self) -> None:
        for box in self._boxes.values():
            free = box.isChecked() or len(self._extras) < MAX_EXTRAS
            box.setEnabled(self._main is not None and free)
            if self._main is None:
                box.setToolTip("Pick a main skill first")
            else:
                box.setToolTip("Also show its number" if free else "Two at most")

    def _rows_rect(self) -> QRect:
        return self.rect().adjusted(1, HEAD_PAD + 1, -1, -(FOOT_PAD + 1))

    def _place_boxes(self) -> None:
        shown = self._rows_rect()
        for action, box in self._boxes.items():
            r = self._row(action)
            box.move(r.right() + 1 - 4 - ROW_H, r.y())
            box.setVisible(shown.contains(r))  # a list taller than the screen scrolls

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._place_boxes()
        self.setActiveAction(self._first)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        super().hideEvent(event)
        self._opener.setFocus(Qt.FocusReason.PopupFocusReason)

    def _over_box(self, event: QMouseEvent) -> bool:
        """A disabled box hands its clicks to the menu; they must not pick the row."""
        pos = event.position().toPoint()
        return any(not b.isHidden() and b.geometry().contains(pos) for b in self._boxes.values())

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._over_box(event):
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._over_box(event):
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key == Qt.Key.Key_Space:
            box = self._boxes.get(self.activeAction())
            if box:
                box.click()  # does nothing on a disabled box
            return
        rows = [a for a in self.actions() if a.isEnabled() and not a.isSeparator()]
        now = self.activeAction()
        at = rows.index(now) if now in rows else None
        step = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(key)
        if key == Qt.Key.Key_Home:
            self.setActiveAction(rows[0])
        elif key == Qt.Key.Key_End:
            self.setActiveAction(rows[-1])
        elif step:
            start = at if at is not None else (-1 if step > 0 else 0)
            self.setActiveAction(rows[(start + step) % len(rows)])
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        self._place_boxes()  # scrolling moves the rows without a signal
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        p.setPen(QColor(IRON))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        fm = self.fontMetrics()
        small = font(Role.SMALL)
        small_fm = QFontMetrics(small)
        number_font = font(Role.BODY)
        number_font.setWeight(QFont.Weight.DemiBold)
        number_fm = QFontMetrics(number_font)
        unit_w = max(small_fm.horizontalAdvance(u) for u in UNITS.values())
        left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        width = self.width()

        def text(x: int, r: QRect, w: int, said: str, colour: str, face: QFont, side=left):
            p.setFont(face)
            p.setPen(QColor(colour))
            p.drawText(QRect(x, r.y(), w, r.height()), side, said)

        head = QRect(0, 4, width, 20)
        text(11, head, width, "Main skill", BONE_2, small)
        text(0, head, width - 7, "Also show", BONE_2, small, right)
        foot = QRect(0, self.height() - FOOT_PAD - 1, width, FOOT_PAD)
        p.fillRect(1, foot.y() + 3, width - 2, 1, QColor(IRON_DIM))
        text(11, QRect(0, foot.y() + 7, width, 22), width - 22, self.boss_line, BONE_2, small)

        p.setClipRect(self._rows_rect())
        for action in self.actions():
            r = self._row(action)
            if action.isSeparator():
                p.fillRect(r.x(), r.center().y(), r.width(), 1, QColor(IRON_DIM))
                continue
            current = action is self.activeAction()
            if current:
                p.fillRect(r, QColor(BLOCK_HI))
            text_x = r.x() + 26
            name = action.property("name")
            if action is self.automatic:
                colour = BONE_2 if action.isEnabled() else BONE_3
                name_colour = BONE if action.isEnabled() else BONE_3
                text(text_x, r, r.width(), name, name_colour, self.font())
                note = action.property("note")
                text(r.x(), r, r.width() - 6, note, colour, small, right)
            else:
                if action.property("main"):
                    p.fillRect(QRect(r.x() + 10, r.center().y() - 3, 8, 8), QColor(CRIMSON))
                unit_x = r.right() + 1 - 4 - ROW_H - 8 - unit_w
                number = action.property("number")
                number_w = number_fm.horizontalAdvance(number)
                number_x = unit_x - 4 - number_w
                # BONE_3 is for unknown values, but never on the current row's lighter ground
                tone = (BONE_2 if current else BONE_3) if number == DASH else BONE
                text(number_x, r, number_w + 1, number, tone, number_font)
                text(unit_x, r, unit_w + 1, action.property("unit"), BONE_2, small)
                room = number_x - 8 - text_x
                flag = action.property("flag")
                # the flag goes before the name is cut; tooltip and accessible name keep both
                if fm.horizontalAdvance(name) + 7 + small_fm.horizontalAdvance(flag) > room:
                    flag = ""
                name = fm.elidedText(name, Qt.TextElideMode.ElideRight, room)
                text(text_x, r, room, name, BONE, self.font())
                if flag:
                    x = text_x + fm.horizontalAdvance(name) + 7
                    text(x, r, small_fm.horizontalAdvance(flag) + 1, flag, BONE_2, small)
            if current:
                paint_focus_ring(p, QRectF(r), 0)


class _WarnText(ElidedLabel):
    """One line; when "In game: <name>" is too wide, the name takes a second line whole."""

    def _elide(self) -> None:
        lead, colon, name = self._full.partition(": ")
        fm = self.fontMetrics()
        two = bool(colon) and fm.horizontalAdvance(self._full) > self.width() > 1
        # top-aligned on two lines: the painted "!" belongs to the first one
        v = Qt.AlignmentFlag.AlignTop if two else Qt.AlignmentFlag.AlignVCenter
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | v)
        self.setFixedHeight(2 * fm.lineSpacing() if two else 22)
        if not two:
            super()._elide()
            return
        shown = fm.elidedText(name, self.elide_mode, self.width())
        MarkLabel.setText(self, f"{lead}:\n{shown}")
        self._auto_tip = "" if shown == name else self._full  # ElidedLabel takes its own down
        self.setToolTip(self._auto_tip)


class _WarnLine(QFrame):
    """One row, so it fits the doll's toolbar: an amber line, then two buttons."""

    def __init__(self, first: str, second: str) -> None:
        super().__init__()
        self.setObjectName("panel")
        self.setFixedHeight(44)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 1, 9, 1)  # plus the 1 px border: 10 and 2
        lay.setSpacing(8)
        self.text = _WarnText()
        apply_font(self.text, Role.STATUS)
        self.text.setProperty("tone", "warn")
        self.buttons = (QPushButton(first), QPushButton(second))
        lay.addWidget(self.text, 1)
        for b in self.buttons:
            b.setProperty("compact", True)
            b.setFixedHeight(28)
            lay.addWidget(b)


class MismatchLine(_WarnLine):
    """The game shows another character. poe-coach stays on the chosen one."""

    def __init__(self) -> None:
        super().__init__(MIS_ACTION, CHANGE_PAIR)
        self.button, self.change_button = self.buttons
        self.button.setToolTip(MIS_ACTION_TIP)

    def set_names(self, playing: str, chosen: str) -> None:
        self.text.setText(f"! In game: {playing}")
        self.setAccessibleName(
            f"The game shows {playing}. poe-coach keeps tracking {chosen} and records no gear "
            "until you change pair."
        )
        self.button.setAccessibleName(MIS_ACTION_NAME.format(chosen=chosen))


class RemadeLine(_WarnLine):
    """The chosen character was made again under the same name: ask before hiding its old data."""

    def __init__(self) -> None:
        super().__init__(CLEAR_OLD, KEEP_OLD)
        self.clear_button, self.keep_button = self.buttons
        self.text.elide_mode = Qt.TextElideMode.ElideMiddle  # a long name keeps the "?"
        for b, said in ((self.clear_button, CLEAR_TIP), (self.keep_button, KEEP_TIP)):
            b.setToolTip(said)
            b.setAccessibleName(f"{b.text()}: {said}")

    def set_name(self, name: str) -> None:
        self.text.setText(f"! New {name}?")
        self.setAccessibleName(
            f"{name} was made again. Hide the old gear and item checks? Nothing is deleted "
            "and newer gear stays."
        )
