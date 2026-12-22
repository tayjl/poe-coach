"""Simplicity budgets for the Character page's left column (docs/design/visual-v4/simplicity.md)."""

from __future__ import annotations

import re

import pytest
from PySide6.QtWidgets import QApplication, QLabel
from test_character import CharServices, live, ready, stats
from words import visible_words

from poecoach.ui.ledger import _Cell
from poecoach.ui.main_window import MainWindow
from poecoach.ui.theme import BONE, CHAOS, COLD, ES, FIRE, LIFE, LIGHTNING, QSS, WARN

ALLOWED_CAPS = {"DPS", "EHP", "ES", "PoB"}


def page(qtbot, titan_slots, size=(1180, 760), native=False, **state):
    svc = CharServices()
    svc.slots = {s.slot: s for s in titan_slots}
    svc.stats = stats(**state.pop("stats", {}))
    app = QApplication.instance()
    app.setStyleSheet(QSS)
    window = MainWindow(svc)
    qtbot.addWidget(window)
    window.strip.set_native(native)
    window.resize(*size)
    window.show()
    qtbot.waitExposed(window)
    window.refresh(live(character="Vesperine", class_="Warrior", ascendancy="Titan", level=96,
                        gear=None, **state))  # fmt: skip
    view = window.character
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed >= 1 and not view._computing)
    QApplication.processEvents()
    return view


@pytest.fixture(autouse=True)
def _reset_qss(qapp):
    old = qapp.styleSheet()
    yield
    qapp.setStyleSheet(old)


def test_left_column_has_at_most_30_words_at_rest(qtbot, titan_slots):
    view = page(qtbot, titan_slots)
    assert len(visible_words(view.left_scroll)) <= 30, visible_words(view.left_scroll)


def test_left_column_fits_960x640_without_scrolling(qtbot, titan_slots):
    view = page(qtbot, titan_slots, size=(960, 640), native=True)
    assert view.left_scroll.verticalScrollBar().maximum() == 0


def test_no_long_or_shouting_labels(qtbot, titan_slots):
    view = page(qtbot, titan_slots)
    for lab in view.left_scroll.findChildren(QLabel):
        if not lab.isVisibleTo(view):
            continue
        assert len(lab.text().split()) <= 6, lab.text()
        letters = re.sub(r"[^A-Za-z]", "", lab.text())
        if len(letters) >= 2 and lab.text() not in ALLOWED_CAPS:
            assert lab.text() != lab.text().upper(), lab.text()


def test_headings_and_gap_row(qtbot, titan_slots):
    view = page(qtbot, titan_slots)
    shown = {lab.text() for lab in view.left_scroll.findChildren(QLabel) if lab.isVisibleTo(view)}
    assert "Defences" in shown
    assert not shown & {"Resistances", "Attributes", "Checked by Path of Building"}
    assert "35" in view.stats.ledger.table.rows["cold"].accessibleName()


def test_category_colours_keep_one_meaning_and_sit_only_on_their_numbers(qtbot, titan_slots):
    view = page(qtbot, titan_slots)
    categories = {FIRE, COLD, LIGHTNING, CHAOS, LIFE, ES}
    assert len(categories | {WARN}) == 7  # no two meanings share a colour
    rows = view.stats.ledger.table.rows
    assert {k: r._ink for k, r in rows.items()} == {
        "physical": BONE, "fire": FIRE, "cold": COLD, "lightning": LIGHTNING, "chaos": CHAOS,
    }  # fmt: skip
    cells = view.stats.findChildren(_Cell)
    assert {c.label: c.colour for c in cells if c.colour in categories} == {"Life": LIFE, "ES": ES}


# -- the verdict card (S6-fix) ----------------------------------------------------------------

RING_LINES = (
    "vs your Ring 2: Eagle Loop (Rare)",
    "DPS +4% · EHP +6% · Life +22",
    "Closes your 12% fire gap",
    "Guide: not listed for rings",
)


def ring_card(qtbot, **kw):
    from conftest import ok

    from poecoach.core.models import Method
    from poecoach.ui.card import VerdictCard, view_from_result

    QApplication.instance().setStyleSheet(QSS)
    card = VerdictCard()
    qtbot.addWidget(card)
    verdict = ok(
        "upgrade", slot="Ring 2", method=Method.POB, dps_pct=4.0, ehp_pct=6.0, life=22,
        res_after={"fire": 75.0}, res_deltas={"fire": 12.0}, res_gaps={},
        res_gaps_before={"fire": 12},
        reason="Better, and closes your 12% fire gap.", lines=RING_LINES,
        chips=("Corrupted",), **kw,
    )  # fmt: skip
    card.present(view_from_result(verdict), anchor=card.pos())
    QApplication.processEvents()
    return card


def test_card_at_rest_is_12_words_and_170_px(qtbot):
    card = ring_card(qtbot)
    assert len(visible_words(card)) <= 12, visible_words(card)
    assert card.height() <= 170
    texts = [lab.text() for lab in card.findChildren(QLabel) if lab.isVisibleTo(card)]
    for number in ("+4%", "+6%", "+22", "12"):
        assert sum(number in t for t in texts) == 1, (number, texts)
    assert not [
        t for t in texts if t.isalpha() and len(t) > 2 and t == t.upper() and t not in ALLOWED_CAPS
    ]


def test_pinned_card_unfolds_the_details(qtbot):
    card = ring_card(qtbot)
    card.pin_button.setChecked(True)
    QApplication.processEvents()
    assert len(visible_words(card)) <= 35
    assert "vs your Ring 2: Eagle Loop (Rare)" in card.lines_label.text()
    assert card.lines_label.isVisibleTo(card)


def test_rough_card_without_numbers_shows_one_reason_line(qtbot):
    from conftest import ok

    from poecoach.ui.card import VerdictCard, view_from_result

    card = VerdictCard()
    qtbot.addWidget(card)
    card.present(view_from_result(ok("skip", slot="Ring", reason="Not useful for your stage.")))
    shown = [
        lab
        for lab in card.findChildren(QLabel)
        if lab.isVisibleTo(card) and lab.objectName() == "reason"
    ]
    assert len(shown) == 1 and "\n" not in shown[0].text()


# -- grain follows the system's colour scheme and contrast setting -----------------------------


@pytest.mark.parametrize(
    ("scheme", "contrast", "dark"),
    [
        ("Dark", "NoPreference", True),
        ("Unknown", "NoPreference", True),
        ("Light", "NoPreference", False),
        ("Dark", "HighContrast", False),
    ],
)
def test_dark_follows_scheme_and_contrast(monkeypatch, scheme, contrast, dark):
    from PySide6.QtCore import Qt

    from poecoach.ui import character

    class Access:
        def contrastPreference(self):
            return getattr(Qt.ContrastPreference, contrast)

    class Hints:
        def colorScheme(self):
            return getattr(Qt.ColorScheme, scheme)

        def accessibility(self):
            return Access()

    monkeypatch.setattr(character.QGuiApplication, "styleHints", staticmethod(lambda: Hints()))
    assert character._dark() is dark


# -- S5b/S5c wiring: the doll tray and the capture banner ----------------------------------


def charm_gap(view) -> int:
    c1, c2 = view.doll.cells["Charm 1"].geometry(), view.doll.cells["Charm 2"].geometry()
    return c2.left() - c1.right() - 1


def test_doll_shows_no_words_at_rest_and_no_tile_grid_remains(qtbot, titan_slots):
    view = page(qtbot, titan_slots)
    assert visible_words(view.doll) == []
    assert not hasattr(view, "tiles")


def test_doll_tray_is_tall_enough_at_960x640(qtbot, titan_slots):
    view = page(qtbot, titan_slots, size=(960, 640), native=True)
    assert view.doll.height() >= 505, view.doll.height()
    assert charm_gap(view) >= 14, charm_gap(view)
    assert view.left_scroll.verticalScrollBar().maximum() == 0
    print(f"960x640 no banner: tray {view.doll.height()} px, charm gap {charm_gap(view)} px")


def test_doll_tray_with_the_capture_banner_at_960x640(qtbot, titan_slots):
    view = page(qtbot, titan_slots, size=(960, 640), native=True)
    view.start_capture()
    QApplication.processEvents()
    assert view.banner.isVisibleTo(view)
    assert view.banner.height() <= 53, view.banner.height()
    assert view.left_scroll.verticalScrollBar().maximum() == 0
    print(f"banner {view.banner.height()} px, tray {view.doll.height()}, gap {charm_gap(view)}")
    assert view.doll.height() >= 505 and charm_gap(view) >= 14  # the banner is in the left column


def test_capture_changed_fires_when_a_walk_starts_and_ends(qtbot, titan_slots):
    view = page(qtbot, titan_slots)
    seen: list[bool] = []
    view.capture_changed.connect(seen.append)
    view.start_capture()
    view.end_capture()
    assert seen == [True, False]
