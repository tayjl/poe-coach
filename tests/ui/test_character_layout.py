"""S5a: the Character page's left column, name plate, capture hiding and the focus-ring helper."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QFocusEvent, QFontInfo, QImage, QPainter, QPaintEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QToolTip, QWidget
from test_character import CharServices, live, ready, stats

from poecoach.ui.character import CharacterView, Ledger
from poecoach.ui.ornament import FocusVisible, paint_focus_ring
from poecoach.ui.theme import MOLTEN, QSS, left_width

LONG = "Vesperine of the Drowned Choir"


@pytest.fixture(autouse=True)
def _qss(qapp):
    old = qapp.styleSheet()
    qapp.setStyleSheet(QSS)
    yield
    qapp.setStyleSheet(old)


def make(qtbot, w: int, h: int, name: str = "TestChar") -> CharacterView:
    svc = CharServices()
    svc.stats = stats()
    v = CharacterView(svc)
    qtbot.addWidget(v)
    v.resize(w, h)
    v.show()
    v.update_state(live(character=name))
    ready(v)
    qtbot.waitUntil(lambda: not v._computing)
    v.window().resize(w, h)
    QApplication.processEvents()
    return v


def spare(v: CharacterView) -> int:
    """Pixels between the last stone's bottom and the bottom of the left viewport."""
    last = v.stats.foot
    bottom = last.mapTo(v.left_scroll.viewport(), QPoint(0, last.height())).y()
    return v.left_scroll.viewport().height() - bottom


SIZES = [
    pytest.param(1180, 760 - 44, id="custom"),
    pytest.param(1180, 728 - 40, id="native"),
]


@pytest.mark.parametrize(("w", "h"), SIZES)
@pytest.mark.parametrize("state", ["default", "set2", "capture"])
def test_left_column_fits_without_scrolling(qtbot, w, h, state):
    v = make(qtbot, w, h)
    if state == "set2":
        v._pick_set(2)
    elif state == "capture":
        v.start_capture()
    QApplication.processEvents()
    gap = spare(v)
    print(f"spare under the last stone at {w}x{h} {state}: {gap}px")  # noqa: T201
    assert v.left_scroll.verticalScrollBar().maximum() == 0
    assert gap >= 0


def test_short_window_scrolls_and_reaches_every_stone(qtbot):
    v = make(qtbot, 960, 460)
    bar = v.left_scroll.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    last = v.stats.foot
    bottom = last.mapTo(v.left_scroll.viewport(), QPoint(0, last.height())).y()
    assert bottom <= v.left_scroll.viewport().height()


@pytest.mark.parametrize("w", [960, 1180, 1600])
def test_left_column_width_follows_the_window(qtbot, w):
    v = make(qtbot, w, 700)
    assert v.left_scroll.width() == left_width(w)


def test_long_name_is_elided_with_tooltip_and_tab_focus(qtbot):
    v = make(qtbot, 1180, 700, LONG)
    plate = v.plate
    assert plate.name.text().endswith("…")
    assert LONG in plate.toolTip() and LONG in plate.accessibleName()
    assert plate.focusPolicy() & Qt.FocusPolicy.TabFocus
    plate.focusInEvent(QFocusEvent(QFocusEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert QToolTip.isVisible()
    v.update_state(live(character="Vesperine"))
    assert plate.accessibleName() == "Pair: Vesperine, Lich, level 45. Change pair"


def test_capture_drops_the_offence_row_and_restores(qtbot):
    v = make(qtbot, 1180, 700)
    ready(v)
    qtbot.waitUntil(lambda: not v._computing)
    offence = v.stats.ledger.offence
    assert offence.isVisibleTo(v)
    v.start_capture()
    assert not offence.isVisibleTo(v)
    assert v.banner.isVisibleTo(v)
    assert v._left.indexOf(v.banner) == 1  # directly under the plate
    v.end_capture()
    assert offence.isVisibleTo(v)


def test_no_visible_label_is_under_12px(qtbot):
    v = make(qtbot, 1180, 700)
    small = [
        (lab.text(), QFontInfo(lab.font()).pixelSize())
        for lab in v.findChildren(QLabel)
        if lab.isVisibleTo(v) and lab.text() and QFontInfo(lab.font()).pixelSize() < 12
    ]
    assert small == []


# -- the shared focus-visible helper ----------------------------------------------------------


class Box(FocusVisible, QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.focus_visible:
            paint_focus_ring(QPainter(self), QRectF(self.rect()))


def grab_ring(w: QWidget) -> bool:
    img: QImage = w.grab().toImage()
    ring = QRect(0, 0, w.width(), w.height())
    target = MOLTEN.lstrip("#").lower()
    return any(
        f"{img.pixelColor(x, y).rgb() & 0xFFFFFF:06x}" == target
        for x in range(ring.width())
        for y in range(ring.height())
    )


def focus(w: QWidget, reason: Qt.FocusReason) -> None:
    """Deliver focus events directly: offscreen windows are not reliably the active window."""
    QApplication.sendEvent(
        w, QFocusEvent(QFocusEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason)
    )
    QApplication.sendEvent(w, QFocusEvent(QFocusEvent.Type.FocusIn, reason))


def test_mouse_focus_shows_no_ring_and_tab_focus_does(qtbot):
    box = Box()
    qtbot.addWidget(box)
    box.show()
    focus(box, Qt.FocusReason.MouseFocusReason)
    assert not box.focus_visible and not grab_ring(box)
    focus(box, Qt.FocusReason.TabFocusReason)
    assert box.focus_visible and grab_ring(box)
    QApplication.sendEvent(
        box, QFocusEvent(QFocusEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason)
    )
    assert not box.focus_visible


def test_plate_paints_its_ring_only_for_keyboard_focus(qtbot):
    plate = make(qtbot, 1180, 700, LONG).plate
    focus(plate, Qt.FocusReason.MouseFocusReason)
    assert not plate.focus_visible and not grab_ring(plate)
    focus(plate, Qt.FocusReason.TabFocusReason)
    assert plate.focus_visible and grab_ring(plate)


def test_other_focus_follows_the_last_input(qtbot):
    box = Box()
    qtbot.addWidget(box)
    box.show()
    QTest.keyClick(box, Qt.Key.Key_A)
    focus(box, Qt.FocusReason.OtherFocusReason)
    assert box.focus_visible
    QTest.mouseClick(box, Qt.MouseButton.LeftButton)
    focus(box, Qt.FocusReason.OtherFocusReason)
    assert not box.focus_visible


def test_tracker_is_reinstalled_when_its_app_is_gone(qtbot):
    from PySide6.QtCore import QObject

    from poecoach.ui import ornament

    app = QApplication.instance()
    stale_owner = QObject()  # stands in for a previous QApplication
    ornament._tracker = ornament._InputKind(stale_owner)
    del stale_owner  # deletes the tracker too, like a destroyed app would
    box = Box()
    qtbot.addWidget(box)
    box.show()
    assert ornament._tracker is not None and ornament._tracker.parent() is app
    QTest.keyClick(box, Qt.Key.Key_A)
    assert ornament._InputKind.keys


@pytest.mark.parametrize(
    "compact, mismatch, height, gap",
    [(False, False, 413, 16), (True, False, 324, 9), (False, True, 339, 6), (True, True, 250, 5)],
)
def test_ledger_columns_add_up_to_the_spec(qtbot, compact, mismatch, height, gap):
    ledger = Ledger()
    qtbot.addWidget(ledger)
    ledger.fit(compact, mismatch, False, 1000)
    assert ledger.height() == height
    assert {w.height() for w in ledger.gaps} == {gap}
