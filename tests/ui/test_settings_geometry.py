"""Settings and picker geometry: no overlap, no squeeze, no cut text, at both window sizes."""

from __future__ import annotations

import threading
from itertools import combinations
from pathlib import Path

import pytest
from conftest import FakeEngineStatus, make_pair, source
from PySide6.QtCore import QPoint, Qt, QThreadPool
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QWidget,
)
from test_character import live
from words import visible_words

from poecoach.core.pairs import PairState, SourceInfo
from poecoach.core.services import PairError, PobCodeError
from poecoach.ui.main_window import LEGACY_FAILED, MIB, MainWindow
from poecoach.ui.pairs_page import WORKING, PairRow, Segments
from poecoach.ui.widgets import ElidedLabel

SIZES = ((1180, 760), (960, 640))
LONG = "Vesperine_of_the_Drowned_Choir"  # 30 characters, no spaces: the app refuses them
LONG_FILE = "Vesperine_endgame_minion_variant_v12_final"
PAIRS_STATES = (
    "none",
    "one",
    "six",
    "seven",
    "twelve",
    "other",
    "dotbuild",
    "new",
    "working",
    "error",
    "missing",
    "changed",
    "guide_missing",
    "long",
)
APP_STATES = ("copy", "hotkey", "hotkey_error", "download", "downloading", "legacy_busy")


SIX = ("", "Brannoc", "Ysolde", "Korvane", "Maelis", "Odrun", "Tesska")
SIX += ("Hale", "Iri", "Jun", "Kesh", "Lorn")
# spec §2 with the Engine slot: x, y, w, h in the window, custom 44 px strip. The page also holds
# Overlay, Game and AI below, so it scrolls: these are at the top, 10 px less for the scroll bar
BOXES = {
    (1180, 760): {
        "pairs": (8, 52, 480, 290),
        "editor": (492, 52, 670, 290),
        "card": (8, 346, 480, 248),
        "engine": (492, 346, 670, 160),
        "window": (492, 510, 670, 84),
        "overlay": (8, 598, 480, 302),
        "game": (492, 598, 670, 128),
        "ai": (492, 730, 670, 170),
    },
    (960, 640): {
        "pairs": (8, 52, 412, 290),
        "editor": (424, 52, 518, 290),
        "card": (8, 346, 412, 248),
        "engine": (424, 346, 518, 160),
        "window": (424, 510, 518, 84),
        "overlay": (8, 598, 412, 302),
        "game": (424, 598, 518, 128),
        "ai": (424, 730, 518, 170),
    },
}


def settle(qtbot) -> None:
    for _ in range(4):  # layouts settle after posted events, not before
        QApplication.processEvents()
        qtbot.wait(5)


def make_window(qtbot, services, size, native=True) -> MainWindow:
    services.settings["ui.native_title_bar"] = native
    w = MainWindow(services)
    qtbot.addWidget(w)
    w.resize(*size)
    w.show()
    w.refresh(live())
    settle(qtbot)
    return w


def prepare_pairs(services, state: str) -> None:
    name = LONG if state == "long" else "TestChar"
    label = LONG_FILE if state == "long" else "Lich build"
    kind_state = state if state in ("missing", "changed") else "ok"
    build = source(label=label, state=kind_state)
    guide = None
    if state == "dotbuild":
        build = source("planner", label)
    if state == "guide_missing":
        guide = source("planner", "Guide", "missing")
    count = {"none": 0, "six": 6, "seven": 7, "twelve": 12, "other": 2}.get(state, 1)
    services.pairs = [
        make_pair(
            i + 1,
            name if i == 0 else SIX[i],
            active=i == 0,
            build=build if i == 0 else source(label=f"{SIX[i]} build"),
            guide=guide,
        )
        for i in range(count)
    ]
    active = services.pairs[0] if services.pairs else None
    services.state = PairState("ok" if active else "none_saved", active, None, ())
    services.build_sources = [SourceInfo("save", label, Path(f"C:/pob/{label}.xml"), *[None] * 3)]


def open_pairs(qtbot, services, size, state, native=True) -> MainWindow:
    prepare_pairs(services, state)
    w = make_window(qtbot, services, size, native)
    w.show_settings("pairs")
    page = w.settings.pairs
    QThreadPool.globalInstance().waitForDone()
    QApplication.processEvents()  # the loaded pairs arrive as a queued signal
    assert len(page._pairs) == len(services.pairs)
    ed = page.editor
    if state == "none":
        page.new_pair()
    elif state == "other":
        page.list.setCurrentRow(1)
    elif state == "new":
        page.new_pair(LONG)
        ed.build.segments.buttons["code"].click()
    elif state == "working":
        page._busy, page._result = True, ("Working…", "muted", "")
        page._render()
    elif state == "error":
        page.new_pair("TestChar")
        ed.build.segments.buttons["code"].click()
        ed.build.paste.setPlainText("not-a-pob-code")
        page._failed(PairError("bad_source", "Choose a file or paste a code."))
    settle(qtbot)
    return w


def open_app(qtbot, services, size, state, native=True) -> MainWindow:
    if state in ("download", "downloading"):
        services.engine_status = lambda: FakeEngineStatus(download_bytes=402 * 1024 * 1024)
    w = make_window(qtbot, services, size, native)
    w.show_settings("engine")
    s = w.settings
    if state.startswith("hotkey"):
        s.hotkey_radio.setChecked(True)
    if state == "hotkey_error":
        s._show_status("Q", "Add Ctrl, Alt or Shift. F-keys work alone.")
    if state == "downloading":
        s._set_engine_busy(True)
    if state == "legacy_busy":
        s.legacy_progress_row.show()
    settle(qtbot)
    return w


def check(root: QWidget) -> None:
    """No sibling overlap, nothing below its size hint, no cut text."""
    boxes = [root, *root.findChildren(QWidget)]
    for parent in boxes:
        # Qt's own composite widgets lay their internals out themselves
        if isinstance(parent, QAbstractScrollArea | QComboBox | QKeySequenceEdit):
            continue
        kids = [
            c
            for c in parent.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if c.isVisibleTo(root) and not c.isWindow()
        ]
        for a, b in combinations(kids, 2):
            cross = a.geometry().intersected(b.geometry())
            allowed = 1 if isinstance(parent, Segments) else 0
            assert cross.isEmpty() or cross.width() <= allowed, (a, b, cross)
    for w in boxes:
        if not w.isVisibleTo(root):
            continue
        if isinstance(w, QAbstractButton | QLabel | QComboBox | QKeySequenceEdit):
            assert w.height() >= w.minimumSizeHint().height(), (w, w.accessibleName())
        if isinstance(w, ElidedLabel):
            if w.text() != w.full_text():
                assert w.full_text() in w.toolTip() or w.toolTip(), w.full_text()
        elif isinstance(w, QLabel) and not w.wordWrap():
            assert w.width() >= w.sizeHint().width(), w.text()
        elif isinstance(w, QPushButton | QCheckBox | QRadioButton):
            assert w.width() >= w.fontMetrics().horizontalAdvance(w.text()) + 8, w.text()
        if isinstance(w, QPushButton) and w.property("ctl"):
            assert w.height() == 32, w.text()
        elif isinstance(w, QComboBox):
            assert w.height() == 32, w.accessibleName()
        elif isinstance(w, QPlainTextEdit):
            assert w.height() == 68
        elif isinstance(w, QCheckBox | QRadioButton):
            assert w.height() == 28, w.text()
        elif isinstance(w, QKeySequenceEdit):
            assert (w.width(), w.height()) in ((200, 32), (160, 32))
        elif isinstance(w, PairRow):
            assert w.height() == 48
        elif isinstance(w, QProgressBar):
            assert w.height() == 8


def first_screen(window: MainWindow) -> None:
    """Pairs, Card, Engine and Window need no scrolling; nothing ever scrolls sideways."""
    area, stone = window.settings.area, window.settings.stones["window"]
    assert area.horizontalScrollBar().maximum() == 0
    bottom = stone.mapTo(area.widget(), QPoint(0, 0)).y() + stone.height()
    assert bottom <= area.viewport().height()


@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("state", PAIRS_STATES)
def test_pairs_page(qtbot, services, size, state, native):
    w = open_pairs(qtbot, services, size, state, native)
    check(w.settings)
    first_screen(w)
    page = w.settings.pairs
    # the list is the stone's body; it scrolls inside, never the page
    assert page.list.geometry().bottom() >= page.stone.height() - 2
    if state == "twelve":
        assert page.list.verticalScrollBar().maximum() > 0


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("state", APP_STATES)
def test_app_page(qtbot, services, size, state):
    w = open_app(qtbot, services, size, state)
    check(w.settings)
    first_screen(w)
    # every App string is fixed and short: none may be cut
    cut = [x.full_text() for x in w.settings.findChildren(ElidedLabel) if x.text() != x.full_text()]
    assert cut == []


def test_a_short_page_scrolls_instead_of_squeezing(qtbot, services):
    w = open_app(qtbot, services, SIZES[1], "copy")
    area = w.settings.area
    area.setFixedHeight(300)
    settle(qtbot)
    assert area.verticalScrollBar().maximum() > 0
    check(area.widget())


@pytest.mark.parametrize("size", SIZES)
def test_delete_dialog(qtbot, services, size):
    w = open_pairs(qtbot, services, size, "long")
    box = w.settings.pairs.delete_dialog(services.pairs[0])
    box.show()
    settle(qtbot)
    assert box.width() == 400
    check(box)
    assert len(visible_words(box)) <= 23
    box.close()


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("state", ["ok", "mismatch", "missing", "changed", "long", "none_saved"])
def test_character_plate_states(qtbot, services, size, state):
    prepare_pairs(
        services, {"ok": "one", "mismatch": "long", "none_saved": "none"}.get(state, state)
    )
    if state == "mismatch":
        services.state = PairState("other_character", services.pairs[0], LONG, ())
    w = make_window(qtbot, services, size)
    view = w.character
    assert view.plate.height() == 84
    if state == "mismatch":
        line = view.mismatch
        assert line.height() == 44 and line.button.height() == 28  # one row: no number moves
        assert line.change_button.height() == 28
        assert line.button.width() >= line.button.sizeHint().width()  # the label never clips
        if size == SIZES[0]:
            assert line.text.text().split() == ["!", "In", "game:", LONG]
        else:  # decided: the name may be shortened here, never lost
            assert line.text.text().endswith("…")
            assert LONG in line.text.toolTip() and LONG in line.accessibleName()
        check(line)
    if state in ("missing", "changed"):
        check(view.stats.foot)
        assert view.stats.line.text() == view.stats.line.full_text()
    assert view.left_scroll.horizontalScrollBar().maximum() == 0


@pytest.mark.parametrize("size", SIZES)
def test_the_longest_game_name_is_whole_in_the_mismatch_line(qtbot, services, size):
    name = LONG[:23]  # the game's limit
    prepare_pairs(services, "long")
    services.state = PairState("other_character", services.pairs[0], name, ())
    line = make_window(qtbot, services, size).character.mismatch
    assert line.text.text().split() == ["!", "In", "game:", name]
    if size == SIZES[0]:  # at 960 it takes a second line, which check() reads as cut
        check(line)
    else:
        assert line.text.height() >= 2 * line.text.fontMetrics().lineSpacing()


@pytest.mark.parametrize("size", SIZES)
def test_menu_rows(qtbot, services, size):
    prepare_pairs(services, "six")
    w = make_window(qtbot, services, size)
    qtbot.waitUntil(lambda: len(w.character._pair_list) == 6)
    w.character.plate.click()
    menu = w.character.pair_menu
    qtbot.waitUntil(menu.isVisible)
    settle(qtbot)
    rows = [menu.actionGeometry(a) for a in menu.actions() if not a.isSeparator()]
    assert {r.height() for r in rows} == {27}
    assert menu.width() == w.character.plate.width()
    assert all(not a.intersects(b) for a, b in combinations(rows, 2))
    menu.close()


def test_word_budgets(qtbot, services):
    w = open_pairs(qtbot, services, SIZES[0], "one")
    page = w.settings.pairs
    assert len(visible_words(page.editor)) <= 29
    assert len(visible_words(page)) - len(visible_words(page.editor)) <= 29
    services.engine_status = lambda: FakeEngineStatus("ready", "0.9.1")
    services.legacy_tree_status = lambda: "not_installed"  # ready engine
    w.settings.refresh_engine()
    settle(qtbot)
    stones = w.settings.stones
    lower = sum(len(visible_words(stones[k])) for k in ("card", "engine", "window"))
    assert lower <= 19 + 15 + 9
    assert len(visible_words(stones["overlay"])) <= 20
    assert len(visible_words(stones["game"])) <= 8
    assert len(visible_words(stones["ai"])) <= 20
    services.state = PairState("other_character", services.pairs[0], "Stranger", ())
    w.tabs.setCurrentWidget(w.character)
    w.refresh(live())
    settle(qtbot)
    assert len(visible_words(w.character.mismatch)) <= 8
    assert len(visible_words(w.character.plate)) <= 7


# -- one page ------------------------------------------------------------------------------------

READY = FakeEngineStatus("ready", "v0.15.0", message="")


def open_settings(qtbot, services, size, pairs="one", status=READY, native=False) -> MainWindow:
    services.engine_status = lambda: status
    services.legacy_tree_status = lambda: "not_installed"
    w = open_pairs(qtbot, services, size, pairs, native)
    w.show_settings()
    settle(qtbot)
    return w


def box_of(window: MainWindow, widget: QWidget) -> tuple[int, int, int, int]:
    at = widget.mapTo(window, QPoint(0, 0))
    return (at.x(), at.y(), widget.width(), widget.height())


@pytest.mark.parametrize("size", SIZES)
def test_the_boxes(qtbot, services, size):
    w = open_settings(qtbot, services, size)
    s = w.settings
    widgets = {**s.stones, "editor": s.pairs.editor}
    assert {k: box_of(w, v) for k, v in widgets.items()} == BOXES[size]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("case", ["rest", "twelve", "missing", "downloading", "refused"])
def test_the_first_screen_holds_what_a_new_player_needs(qtbot, services, size, case):
    status = FakeEngineStatus() if case in ("missing", "downloading") else READY
    w = open_settings(qtbot, services, size, "twelve" if case == "twelve" else "one", status)
    s = w.settings
    if case == "downloading":
        s._set_engine_busy(True)
        s._on_engine_progress(120 * MIB, 402 * MIB)
    if case == "refused":
        s.hotkey_radio.setChecked(True)
        s._show_status("", "Ctrl+Alt+D is used by Exiled Exchange 2. Choose another key.")
    settle(qtbot)
    check(s)
    first_screen(w)
    assert s.status.text() == s.status.full_text()


def test_a_wide_window_stops_growing(qtbot, services):
    w = open_settings(qtbot, services, (1600, 1000))
    assert w.settings.area.widget().width() == 1180


# -- links ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("pairs", ["one", "none"])
def test_cog_lands_on_top_of_the_pairs(qtbot, services, pairs):
    w = open_settings(qtbot, services, SIZES[1], pairs)
    s = w.settings
    s.area.verticalScrollBar().setValue(50)
    w.tabs.setCurrentWidget(w.character)
    w.strip.cog.click()
    assert s.area.verticalScrollBar().value() == 0
    assert w.focusWidget() is (s.pairs.list if pairs == "one" else s.pairs.add_button)


@pytest.mark.parametrize(
    ("status", "target"),
    [
        (FakeEngineStatus(), "engine_primary"),
        (READY, "legacy_install"),  # "Up to date" is disabled
        (FakeEngineStatus("ready", "v0.15.0", previous_version="v0.14.0"), "engine_rollback"),
    ],
)
def test_engine_link_focuses_the_engine(qtbot, services, status, target):
    services.engine_status = lambda: status
    services.legacy_tree_status = lambda: "not_installed"
    w = make_window(qtbot, services, SIZES[1])
    w.character.open_engine_settings.emit()  # Settings has not been laid out yet
    settle(qtbot)
    assert w.tabs.currentWidget() is w.settings
    assert w.focusWidget() is getattr(w.settings, target)


def test_engine_link_scrolls_the_stone_into_view_in_the_tallest_state(qtbot, services):
    code = SourceInfo("code", "Lich league start", None, 7, None, None)
    services.build_sources, services.guide_sources = [code], [code]
    services.engine_status = lambda: FakeEngineStatus()
    w = make_window(qtbot, services, SIZES[1], native=False)
    s, page = w.settings, w.settings.pairs
    w.show_pairs("TestChar")
    QThreadPool.globalInstance().waitForDone()
    settle(qtbot)
    for side in (page.editor.build, page.editor.guide):  # a saved code list and a paste box
        side.segments.buttons["code"].click()
        side._on_pick(side.combo.count() - 1)
    page._failed(PairError("bad_source", "Choose a file or paste a code."))
    s._set_engine_busy(True)
    w.tabs.setCurrentWidget(w.character)
    settle(qtbot)
    w.show_settings("engine")
    settle(qtbot)
    viewport = s.area.viewport()
    for key in ("engine", "game", "ai"):
        w.show_settings(key)
        settle(qtbot)
        top = s.stones[key].mapTo(viewport, QPoint(0, 0)).y()
        assert 0 <= top and top + s.stones[key].height() <= viewport.height(), key
    assert s.area.verticalScrollBar().value() > 0


def test_pair_links(qtbot, services):
    w = open_settings(qtbot, services, SIZES[0], "six")
    page = w.settings.pairs
    w.show_pairs("")
    assert w.focusWidget() is page.editor.character
    w.show_pairs(3)
    assert page._sel == 3 and page.list.currentRow() == 2
    w.tabs.setCurrentWidget(w.character)
    w.show_pairs(None)
    assert w.focusWidget() is page.list and page.list.currentRow() == 2


# -- keyboard ------------------------------------------------------------------------------------


def tab_stops(window: MainWindow) -> list[QWidget]:
    s = window.settings
    start = s.pairs.add_button
    start.setFocus()
    seen = [start]
    for _ in range(60):
        window.focusNextChild()
        widget = window.focusWidget()
        if widget is start:
            break
        if s.isAncestorOf(widget):  # the title strip has its own stops
            seen.append(widget)
    return seen


@pytest.mark.parametrize("size", SIZES)
def test_tab_order(qtbot, services, size):
    services.build_sources = []
    status = FakeEngineStatus("broken", "v0.15.0", previous_version="v0.14.0")
    w = open_settings(qtbot, services, size, "six", status)
    s, ed = w.settings, w.settings.pairs.editor
    w.activateWindow()
    qtbot.waitUntil(w.isActiveWindow)
    w.show_pairs(2)  # not the active pair: Use this pair and Delete
    s.hotkey_radio.setChecked(True)
    s.key_edit.setKeySequence("F8")
    settle(qtbot)
    expected = [
        s.pairs.add_button,
        s.pairs.list,
        ed.build.segments.buttons["save"],
        ed.build.combo,
        ed.guide.segments.buttons[ed.guide.draft.kind],
        ed.use_button,
        ed.delete_button,
        s.hotkey_radio,  # one stop per radio group: the checked one
        s.key_edit,
        s.clear_button,
        s.esc_check,
        s.engine_primary,
        s.engine_rollback,
        s.legacy_install,
        s.native_check,
        s.start_check,
        s.overlay.key_edit,
        s.overlay.view_edit,
        s.overlay.strip_check,
        s.overlay.opacity.buttons["solid"],
        s.overlay.text_size.buttons["auto"],
        s.overlay.reset_button,
        s.game.log_choose,
        s.game.prices,
        s.game.questions,
        s.ai.backend,
    ]
    stops = tab_stops(w)
    # QKeySequenceEdit hands focus to its inner line edit
    stops = [s.key_edit if x.parentWidget() is s.key_edit else x for x in stops]
    assert stops == expected


# -- nothing moves -------------------------------------------------------------------------------


def anchors(window: MainWindow) -> dict[str, tuple[int, int, int, int]]:
    s = window.settings
    widgets = {
        **s.stones,
        "editor": s.pairs.editor,
        "engine_name": s.engine_name,
        "legacy_state": s.legacy_state,
        "copy": s.copy_radio,
        "esc": s.esc_check,
        "title_bar": s.native_check,
    }
    boxes = {k: box_of(window, v) for k, v in widgets.items()}
    x, y, _w, h = boxes["engine_name"]  # it ends where the buttons start
    boxes["engine_name"] = (x, y, 0, h)
    return boxes


@pytest.mark.parametrize("size", SIZES)
def test_nothing_moves_between_engine_states(qtbot, services, size):
    rest = anchors(open_settings(qtbot, services, size))
    w = open_settings(qtbot, services, size, status=FakeEngineStatus())
    s = w.settings
    assert anchors(w) == rest, "engine missing"

    release = threading.Event()
    failed = FakeEngineStatus(message="Could not download the engine. Check your connection.")

    def install(progress, cancel):
        release.wait(10)
        return failed

    services.install_engine = install
    s.engine_primary.click()
    qtbot.wait(20)  # the job is held: settle() would wait for it
    assert s.engine_progress_row.isVisibleTo(s) and not s.engine_state.isVisibleTo(s)
    assert anchors(w) == rest, "downloading"
    check(s)
    release.set()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))
    settle(qtbot)
    assert anchors(w) == rest, "failed"
    assert s.engine_state.full_text() == f"✕ {failed.message}"
    assert s.engine_state.property("tone") == "bad"


@pytest.mark.parametrize(
    ("status", "text", "tone"),
    [
        (FakeEngineStatus(), "No PoB numbers until installed", "text2"),
        (
            FakeEngineStatus("broken", "v0.15.0", message="Engine files are missing."),
            "✕ Engine files are missing.",
            "bad",
        ),
    ],
)
def test_engine_note_tone(qtbot, services, status, text, tone):
    s = open_settings(qtbot, services, SIZES[0], status=status).settings
    assert s.engine_state.full_text() == text
    assert s.engine_state.property("tone") == tone


@pytest.mark.parametrize(("cancelled", "tone"), [(True, "text2"), (False, "bad")])
def test_a_cancelled_download_is_not_an_error(qtbot, services, cancelled, tone):
    s = open_settings(qtbot, services, SIZES[0], status=FakeEngineStatus()).settings
    if cancelled:
        s._engine_cancel.set()
    s._on_engine_done(FakeEngineStatus(message="Download cancelled."))
    assert s.engine_state.property("tone") == tone


def test_up_to_date_is_plain_text(qtbot, services):
    s = open_settings(qtbot, services, SIZES[0]).settings
    assert not s.engine_primary.isVisibleTo(s)
    assert s.engine_current.isVisibleTo(s) and s.engine_current.text() == "Up to date"


@pytest.mark.parametrize("size", SIZES)
def test_typing_a_name_moves_nothing(qtbot, services, size):
    services.detected = []
    w = open_settings(qtbot, services, size, "none")
    page, ed = w.settings.pairs, w.settings.pairs.editor
    parts = (ed.character, ed.build, ed.guide, ed.save_button)
    before = [box_of(w, x) for x in parts]
    assert not ed.message_box.isVisibleTo(page)
    ed.character.setEditText("B")
    settle(qtbot)
    assert [box_of(w, x) for x in parts] == before


def test_bad_code_marks_its_box(qtbot, services):
    page = open_settings(qtbot, services, SIZES[0]).settings.pairs
    ed = page.editor
    page.new_pair("Brannoc")
    ed.build.segments.buttons["code"].click()
    ed.build.paste.setPlainText("not-a-pob-code")
    page._failed(PobCodeError("That doesn't look like a PoB code."))
    assert ed.build.paste.property("invalid")
    assert not ed.guide.paste.property("invalid")
    ed.build.paste.setPlainText("again")
    assert not ed.build.paste.property("invalid")


# -- the radios ----------------------------------------------------------------------------------


@pytest.mark.parametrize("checked", ["copy_radio", "hotkey_radio"])
@pytest.mark.parametrize(("start", "key"), [("pairs", Qt.Key.Key_Tab), ("key", Qt.Key.Key_Backtab)])
def test_tab_then_space_keeps_the_radio(qtbot, services, checked, start, key):
    w = open_settings(qtbot, services, SIZES[0], "six")
    s = w.settings
    w.activateWindow()
    qtbot.waitUntil(w.isActiveWindow)
    radio = getattr(s, checked)
    radio.setChecked(True)
    if start == "key" and checked == "copy_radio":
        origin = s.esc_check  # the hotkey row is off
    elif start == "key":
        origin = s.key_edit.findChild(QLineEdit)
    else:
        w.show_pairs(2)
        origin = s.pairs.editor.delete_button
    settle(qtbot)
    origin.setFocus()
    if origin is s.esc_check:
        qtbot.keyClick(origin, key)
    else:
        w.focusNextChild() if key == Qt.Key.Key_Tab else w.focusPreviousChild()
    assert w.focusWidget() is radio
    qtbot.keyClick(radio, Qt.Key.Key_Space)
    assert radio.isChecked()


def test_arrows_still_switch_the_radios(qtbot, services):
    w = open_settings(qtbot, services, SIZES[0])
    s = w.settings
    w.activateWindow()
    qtbot.waitUntil(w.isActiveWindow)
    s.copy_radio.setFocus()
    qtbot.keyClick(s.copy_radio, Qt.Key.Key_Down)
    assert s.hotkey_radio.isChecked() and w.focusWidget() is s.hotkey_radio
    qtbot.keyClick(s.hotkey_radio, Qt.Key.Key_Up)
    assert s.copy_radio.isChecked() and w.focusWidget() is s.copy_radio


# -- leftovers -----------------------------------------------------------------------------------


def bad_code_with_saved_codes(qtbot, services) -> MainWindow:
    services.detected = []
    w = open_settings(qtbot, services, SIZES[1])
    page = w.settings.pairs
    page._builds = [SourceInfo("code", "Lich league start", None, 7, None, None)]
    page.new_pair("Brannoc")
    build = page.editor.build
    build.segments.buttons["code"].click()
    build._on_pick(build.combo.findData("new"))
    build.combo.setCurrentIndex(build.combo.findData("new"))
    build.paste.setPlainText("not-a-pob-code")
    settle(qtbot)
    return w


def test_bad_code_beside_saved_codes_adds_no_height(qtbot, services):
    w = bad_code_with_saved_codes(qtbot, services)
    page, ed = w.settings.pairs, w.settings.pairs.editor
    parts = (ed.character, ed.build, ed.build.combo, ed.build.paste, ed.guide, ed.save_button)
    before = [box_of(w, x)[:2] + box_of(w, x)[3:] for x in parts]  # the combo may narrow
    page._failed(PobCodeError("That doesn't look like a PoB code."))
    settle(qtbot)
    assert [box_of(w, x)[:2] + box_of(w, x)[3:] for x in parts] == before
    first_screen(w)
    check(w.settings)
    assert ed.message.isVisibleTo(w)
    assert ed.message.text() == "✕ That doesn't look like a PoB code."  # whole, not elided
    # and it goes back under its section when the field changes
    ed.build.paste.setPlainText("again")
    page._failed(PairError("name_taken", "That name is taken."))
    settle(qtbot)
    assert ed.message_box.parentWidget() is ed
    assert box_of(w, ed.message)[1] > box_of(w, ed.build.paste)[1]
    check(w.settings)


def test_a_new_save_drops_the_red_edge(qtbot, services):
    services.pair_error = PobCodeError("That doesn't look like a PoB code.")
    w = bad_code_with_saved_codes(qtbot, services)
    ed = w.settings.pairs.editor
    ed.save_button.click()
    qtbot.waitUntil(lambda: bool(ed.build.paste.property("invalid")))
    ed.build.paste.setPlainText("a better code")
    services.pair_error = None
    ed.save_button.click()  # the job's answer only arrives with the next events
    assert ed.message.full_text() == WORKING
    assert not ed.build.paste.property("invalid")
    QThreadPool.globalInstance().waitForDone()


def test_old_tree_failure_fits(qtbot, services):
    s = open_settings(qtbot, services, SIZES[1]).settings
    s.refresh_legacy(message=LEGACY_FAILED)
    settle(qtbot)
    assert s.legacy_state.text() == f"✕ {LEGACY_FAILED}"  # not elided
    assert "connection" in s.legacy_state.toolTip()
    assert "connection" in s.legacy_state.accessibleDescription()
    s.refresh_legacy("not_installed")
    assert not s.legacy_state.toolTip() and not s.legacy_state.accessibleDescription()


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_a_second_press_does_not_cancel_the_download(qtbot, services, key):
    w = open_settings(qtbot, services, SIZES[1], status=FakeEngineStatus())
    s = w.settings
    w.activateWindow()
    qtbot.waitUntil(w.isActiveWindow)
    release = threading.Event()

    def install(progress, cancel):
        release.wait(10)
        return FakeEngineStatus()

    services.install_engine = install
    s.engine_primary.setFocus()
    qtbot.keyClick(s.engine_primary, Qt.Key.Key_Space)
    assert s.engine_progress_row.isVisibleTo(s)
    qtbot.keyClick(w.focusWidget(), key)
    assert not s._engine_cancel.is_set()
    assert w.focusWidget() is s.engine_bar
    w.focusNextChild()
    assert w.focusWidget() is s.engine_cancel
    qtbot.keyClick(s.engine_cancel, Qt.Key.Key_Space)
    assert s._engine_cancel.is_set()
    release.set()
    qtbot.waitUntil(lambda: not s.engine_progress_row.isVisibleTo(s))
    assert w.focusWidget() is s.engine_primary
