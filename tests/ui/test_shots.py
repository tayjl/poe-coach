"""Evidence harness for the visual v4 build: screenshots plus widget geometry.

Skipped unless POECOACH_SHOTS names an output folder:

    POECOACH_SHOTS=DIR QT_QPA_PLATFORM=offscreen uv run pytest -q tests/ui/test_shots.py

Writes `{state}-{w}x{h}-{mode}.png` and `geometry.json`. States or modes that the current step
has not built yet are listed under "skipped" with the reason, not faked.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from poecoach.ui.main_window import MainWindow
from poecoach.ui.theme import QSS

OUT = os.environ.get("POECOACH_SHOTS")
pytestmark = pytest.mark.skipif(not OUT, reason="set POECOACH_SHOTS to an output folder")

SIZES = ((1180, 760), (1000, 700), (960, 640))
MODES = ("custom", "native")
STATES = ("default", "set2", "hover", "hover_weapon", "pinned", "capture")
NOT_BUILT: dict[str, str] = {}  # state -> reason it cannot be captured yet


def _populate(window: MainWindow, state: str, titan_slots: list) -> None:
    """The Character page with a sample build, Set 2, a running capture or an item tip."""
    from test_character import live, ready, stats

    view = window.character
    view._services.build_stats = stats  # type: ignore[method-assign]
    view._services.character_slots = lambda: list(titan_slots)  # type: ignore[method-assign]
    window.refresh(live(character="Vesperine of the Drowned Choir", stage_label="ACT 3"))
    ready(view)
    if state == "set2":
        view._pick_set(2)
    elif state == "capture":
        view.start_capture()
    elif state == "hover":
        view.tip.show_cell(view.doll.cells["Ring 2"], pinned=False)
    elif state == "hover_weapon":
        view.tip.show_cell(view.doll.cells["Weapon 1"], pinned=False)
    elif state == "pinned":
        view.doll.cells["Body Armour"].click()
        view.tip.game_button.click()
    QApplication.processEvents()


def _rect(r: QRect) -> list[int]:
    return [r.x(), r.y(), r.width(), r.height()]


def _geometry(window: MainWindow) -> dict:
    def rel(w: QWidget) -> list[int]:
        return _rect(QRect(w.mapTo(window, w.rect().topLeft()), w.size()))

    tab_bar = window.strip.tabs
    named = {w.objectName(): rel(w) for w in window.findChildren(QWidget) if w.objectName()}
    cells = {p: rel(c) for p, c in window.character.doll.cells.items()}
    tip = window.character.tip
    return {
        "window": [window.width(), window.height()],
        "tabs": [_rect(tab_bar.tabRect(i)) for i in range(tab_bar.count())],
        "strip": {
            "tab_row": rel(tab_bar),
            "status": rel(window.strip.status),
            "status_text": window.strip.status.text_visible,
            "wordmark": None if window.strip.wordmark.isHidden() else rel(window.strip.wordmark),
            "buttons": []
            if window.strip.buttons[0].isHidden()
            else [rel(b) for b in window.strip.buttons],
        },
        "slots": cells,
        "doll": rel(window.character.doll),
        "named": named,
        "left_scroll_max": window.character.left_scroll.verticalScrollBar().maximum(),
        "tip": rel(tip) if tip.isVisible() else None,
        "focus_rings": [],
    }


def test_capture_evidence(qtbot, services, titan_slots):
    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()
    assert app is not None
    old = app.styleSheet()
    app.setStyleSheet(QSS)
    report: dict = {"shots": {}, "skipped": {}}
    try:
        for w, h in SIZES:
            for mode in MODES:
                for state in STATES:
                    key = f"{state}-{w}x{h}-{mode}"
                    reason = NOT_BUILT.get(f"state:{state}")
                    if reason:
                        report["skipped"][key] = reason
                        continue
                    window = MainWindow(services)
                    qtbot.addWidget(window)
                    window.strip.set_native(mode == "native")
                    window.resize(w, h)
                    window.show()
                    qtbot.waitExposed(window)
                    _populate(window, state, titan_slots)
                    assert window.grab().save(str(out / f"{key}.png"))
                    report["shots"][key] = _geometry(window)
                    window.close()
    finally:
        app.setStyleSheet(old)
    (out / "geometry.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert report["shots"]


def test_symbol_sheet(qapp):
    """All 27 symbols at 48 and 66 px in rest (I_*) and lit (R_*) colours, plus the stars."""
    from PySide6.QtGui import QColor, QImage, QPainter

    from poecoach.ui import art, theme

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    rest = (theme.I_NORMAL, theme.I_MAGIC, theme.I_RARE, theme.I_UNIQUE)
    lit = (theme.R_NORMAL, theme.R_MAGIC, theme.R_RARE, theme.R_UNIQUE)
    names = sorted(art.SYMBOLS)
    sheet = QImage(1500, 12 + 90 * len(names) // 6 * 2 + 140, QImage.Format.Format_ARGB32)
    sheet.fill(QColor(theme.BLOCK))
    p = QPainter(sheet)
    for i, name in enumerate(names):
        x, y = 12 + (i % 6) * 245, 12 + (i // 6) * 180
        for j, size in enumerate((48, 66)):
            for k, colours in enumerate((rest, lit)):
                img = art.symbol_image(name, size, size, colours[i % 4], 1.0)
                p.drawImage(x + j * 110, y + k * 80, img)
    y = 12 + ((len(names) + 5) // 6) * 180
    for n, (state, dpr) in enumerate((s, d) for s in ("live", "paused") for d in (1, 2)):
        for m, px in enumerate((16, 24)):
            pm = art.star_pixmap(px, state, dpr)
            p.drawPixmap(12 + n * 120 + m * 50, y, pm)
    p.end()
    assert sheet.save(str(out / "symbols.png"))


def test_tray_icons(qapp):
    """Tray icon PNGs 16/20/24/32 (live, paused, problem) on a dark and a light background."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from poecoach.ui import theme
    from poecoach.ui.tray import make_icon

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    sizes = (16, 20, 24, 32)
    variants = ((False, False, "live"), (True, False, "paused"), (False, True, "problem"))
    zoom = 4  # nearest-neighbour, so single pixels show in the grab
    for name, bg in (("dark", theme.GROUND), ("light", "#F3F3F3")):
        sheet = QImage(
            len(sizes) * 40 * zoom, len(variants) * 40 * zoom, QImage.Format.Format_ARGB32
        )
        sheet.fill(QColor(bg))
        p = QPainter(sheet)
        for row, (paused, problem, label) in enumerate(variants):
            for col, px in enumerate(sizes):
                img = make_icon(paused, problem).pixmap(px).toImage()
                big = img.scaled(px * zoom, px * zoom, Qt.AspectRatioMode.IgnoreAspectRatio)
                p.drawImage((col * 40 + 4) * zoom, (row * 40 + 4) * zoom, big)
                flat = QImage(px, px, QImage.Format.Format_ARGB32)
                flat.fill(QColor(bg))
                q = QPainter(flat)
                q.drawImage(0, 0, img)
                q.end()
                assert flat.save(str(out / f"tray-{name}-{label}-{px}.png"))
        p.end()
        assert sheet.save(str(out / f"tray-{name}.png"))


def test_card_edges(qtbot, services):
    """The overlay card: normal, waiting (dashed EMBER) and paused, with a chip and long reason."""
    from conftest import ok

    from poecoach.ui.card import VerdictCard, view_from_result

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()
    assert app is not None
    old = app.styleSheet()
    app.setStyleSheet(QSS)
    try:
        card = VerdictCard()
        qtbot.addWidget(card)
        reason = (
            "Matches your guide's priority for this stage, with more life and both resistances. "
        )
        card.present(
            view_from_result(
                ok("upgrade", slot="Body Armour", reason=reason * 2, warnings=("Low fire res",))
            ),
            anchor=card.pos(),
        )
        card.pin_button.setChecked(True)  # no timeout while shooting
        for edge in ("normal", "waiting", "paused"):
            card.set_edge(edge)
            assert card.grab().save(str(out / f"card-{edge}.png"))
    finally:
        app.setStyleSheet(old)


def test_ring_card(qtbot):
    """The Ring 2 example from the simplicity pass: at rest and pinned (details unfolded)."""
    from test_simplicity import ring_card

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()
    assert app is not None
    old = app.styleSheet()
    try:
        card = ring_card(qtbot)
        assert card.grab().save(str(out / "card-ring2-normal.png"))
        card.pin_button.setChecked(True)
        QApplication.processEvents()
        assert card.grab().save(str(out / "card-ring2-pinned.png"))
    finally:
        app.setStyleSheet(old)


def test_worst_case_card(qtbot):
    """DPS, EHP, two gaps, life, ES, two badges and a warning, unpinned and pinned."""
    from conftest import ok
    from test_card import WORST

    from poecoach.core.models import Method
    from poecoach.ui.card import VerdictCard, view_from_result

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()
    assert app is not None
    old = app.styleSheet()
    try:
        app.setStyleSheet(QSS)
        card = VerdictCard()
        qtbot.addWidget(card)
        result = ok("upgrade", slot="Ring 2", method=Method.POB, **WORST)
        card.present(view_from_result(result), anchor=card.pos())
        QApplication.processEvents()
        assert card.grab().save(str(out / "card-worst-normal.png"))
        print("worst unpinned", card.width(), card.height())
        card.pin_button.setChecked(True)
        QApplication.processEvents()
        assert card.grab().save(str(out / "card-worst-pinned.png"))
        print("worst pinned", card.width(), card.height())
    finally:
        app.setStyleSheet(old)


def _with_menu(window, menu):
    """The whole page with the open menu painted where it pops up (offscreen has no desktop)."""
    shot = window.grab()
    p = QPainter(shot)
    p.drawPixmap(window.mapFromGlobal(menu.pos()), menu.grab())
    p.end()
    return shot


def test_settings_shots(qtbot, services):
    """Settings (every Pairs and App state) and the picker states, at both sizes."""
    from conftest import make_pair, source
    from test_character import live
    from test_settings_geometry import (
        APP_STATES,
        LONG,
        PAIRS_STATES,
        make_window,
        open_app,
        open_pairs,
        prepare_pairs,
        settle,
    )

    from poecoach.core.pairs import PairState

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)

    def save(widget, name: str) -> None:
        shot = widget if isinstance(widget, QPixmap) else widget.grab()
        assert shot.save(str(out / f"{name}.png"))

    for size in ((1180, 760), (960, 640)):
        tag = f"{size[0]}x{size[1]}"
        for state in PAIRS_STATES:
            w = open_pairs(qtbot, services, size, state)
            save(w, f"pairs-{state}-{tag}")
            if state == "long":
                box = w.settings.pairs.delete_dialog(services.pairs[0])
                box.show()
                settle(qtbot)
                save(box, f"pairs-delete-{tag}")
                box.close()
            w.close()
        engine = services.engine_status
        for state in APP_STATES:
            services.engine_status = engine
            w = open_app(qtbot, services, size, state)
            save(w, f"app-{state}-{tag}")
            w.close()
        services.engine_status = engine
        for state in ("ok", "mismatch", "missing", "changed", "none_saved", "none_active"):
            prepare_pairs(
                services,
                {"none_saved": "none", "missing": state, "changed": state}.get(state, "six"),
            )
            if state == "mismatch":
                services.state = PairState("other_character", services.pairs[0], LONG, ())
            elif state == "none_active":
                services.state = PairState("none_active", None, None, ())
            w = make_window(qtbot, services, size)
            save(w, f"character-{state}-{tag}")
            if state == "ok":
                w.character.plate.click()
                menu = w.character.pair_menu
                qtbot.waitUntil(menu.isVisible)
                settle(qtbot)
                save(menu, f"character-menu-{tag}")
                save(_with_menu(w, menu), f"character-menu-open-{tag}")
                menu.close()
                # one character saved with two builds: the menu tells them apart by build
                services.pairs[1] = make_pair(
                    2,
                    services.pairs[0].character,
                    active=False,
                    build=source(label="Lightning Arrow endgame v2.xml"),
                )
                w.refresh(live())
                w.character.reload_pairs()
                settle(qtbot)
                w.character.plate.click()
                menu = w.character.pair_menu
                qtbot.waitUntil(menu.isVisible)
                settle(qtbot)
                save(menu, f"character-menu-same-character-{tag}")
                save(_with_menu(w, menu), f"character-menu-same-character-open-{tag}")
                menu.close()
            w.close()


CHAR_STATES = (
    "rest",
    "hover",
    "mismatch",
    "nopair",
    "nonum",
    "checking",
    "unread",
    "two",
    "engineoff",
    "focus",
    "remade",
    "remade-long",
)


def test_character_pages(qtbot, services, titan_slots, monkeypatch):
    """`page-char-{width}-{state}.png` with full numbers, mixed rarities and the real next steps.

    The mouse is parked off the window so nothing shows a hover fill by accident."""
    from dataclasses import replace

    from conftest import make_pair, source
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QCursor
    from test_character import live, ready
    from test_ledger import stats
    from words import visible_words

    from poecoach.core.models import QuestRow, SlotView
    from poecoach.core.next_steps import next_steps
    from poecoach.core.pairs import PairState
    from poecoach.core.services import PageData

    out = Path(OUT or "")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance()
    assert app is not None
    old = app.styleSheet()
    app.setStyleSheet(QSS)
    rarities = {"Helmet": "Magic", "Boots": "Normal", "Amulet": "Unique", "Ring 2": "Magic"}
    gear = [replace(s, rarity=rarities.get(s.slot, s.rarity)) for s in titan_slots]
    some = [replace(s, source="captured") for s in gear if s.slot in ("Helmet", "Gloves", "Ring 1")]
    seen = {s.slot for s in some}
    some += [SlotView(s.slot, s.label) for s in gear if s.slot not in seen]
    quests = tuple(
        QuestRow(
            key=f"q{n}",
            act=1,
            area="Clearfell",
            label=f"Reward {n}",
            kind="stat",
            value="not done",
            options=("done", "not done"),
            source="user",
            reached=True,
            points=0,
        )
        for n in (1, 2)
    )
    full = stats(avg_hit=8650)
    pairs, state0 = list(services.pairs), services.state
    try:
        for size in ((1180, 760), (960, 640)):
            for name in CHAR_STATES:
                slots = some if name == "unread" else gear
                numbers = None if name in ("nonum", "checking", "engineoff", "unread") else full
                if name == "nopair":
                    numbers = None
                services.pairs, services.state = list(pairs), state0
                if name == "mismatch":
                    services.state = PairState("other_character", pairs[0], "Otherling", ())
                elif name.startswith("remade"):
                    who = "Vesperine of the Drowned Choir"
                    if name == "remade-long":
                        who = "Vesperine_of_the_Endlessly_Drowned_Choir_of_Aggorat"
                    pair = replace(pairs[0], character=who)
                    services.pairs = [pair]
                    services.state = PairState("ok", pair, None, (), remade=True)
                elif name == "nopair":
                    services.state = PairState("none_saved", None, None, ())
                elif name == "two":
                    services.pairs = [
                        pairs[0],
                        make_pair(
                            2,
                            pairs[0].character,
                            active=False,
                            build=source(label="Lightning Arrow endgame v2.xml"),
                        ),
                    ]
                services.character_slots = lambda slots=slots: list(slots)
                services.build_stats = lambda numbers=numbers: numbers
                services.calibration_due = lambda name=name: name == "focus"
                services.page = PageData(next_steps=next_steps(numbers, slots, quests))
                window = MainWindow(services)
                qtbot.addWidget(window)
                window.move(40, 40)
                QCursor.setPos(QPoint(0, 0))
                window.resize(*size)
                window.show()
                window.activateWindow()
                qtbot.waitExposed(window)
                view = window.character
                kw = {"character": "Vesperine of the Drowned Choir", "stage_label": "ACT 3"}
                if name == "unread":
                    kw["gear"] = None
                window.refresh(live(**kw))
                if name != "engineoff":
                    ready(view)
                qtbot.waitUntil(lambda view=view: not view._computing)
                view.reload_pairs()
                qtbot.wait(100)
                view._render_plate()
                if name == "checking":
                    view.stats.show_checking()
                elif name == "hover":
                    cell = view.doll.cells["Helmet"]
                    cell._hover = True
                    cell._sync_glance()
                    view.tip.show_cell(cell, pinned=False)
                elif name == "focus":
                    row = view.stats.ledger.table.rows["fire"]
                    row.setFocus(Qt.FocusReason.TabFocusReason)
                QApplication.processEvents()
                assert window.grab().save(str(out / f"page-char-{size[0]}-{name}.png"))
                if name == "rest":
                    said = visible_words(window)
                    print(size[0], "words at rest", len(said), said)
                    px = window.grab().toImage()
                    print(
                        "behind the star", px.pixelColor(4, 4).name(), px.pixelColor(90, 4).name()
                    )
                window.close()
    finally:
        app.setStyleSheet(old)
