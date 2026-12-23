"""Simplicity budgets for the Character page's left column (docs/design/visual-v4/simplicity.md)."""

from __future__ import annotations

import re

import pytest
from PySide6.QtWidgets import QApplication, QLabel
from test_character import CharServices, live, ready, stats
from words import visible_words, words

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


# -- the item card -------------------------------------------------------------------------------


def ring_card(qtbot, *findings):
    from conftest import ok

    from poecoach.core.models import WornRef
    from poecoach.ui.card import VerdictCard, view_from_result

    QApplication.instance().setStyleSheet(QSS)
    card = VerdictCard()
    qtbot.addWidget(card)
    result = ok(
        "better", *findings, slot="Ring 2", slots=("Ring 1", "Ring 2"),
        dps_pct=4.0, ehp_pct=6.0, life=22, main_skill="Earthshatter",
        compared_to=WornRef("Ring 2", "Doom Knot", "rare"),
    )  # fmt: skip
    card.present(view_from_result(result), anchor=card.pos())
    QApplication.processEvents()
    return card


def test_a_plain_card_at_rest_is_16_words_besides_the_name_and_180_px(qtbot):
    card = ring_card(qtbot)  # .handoff/card-spec.md, "Words at rest"
    panel = card.panel
    painted = " ".join(c.text() for c in (panel.dps_cell, panel.ehp_cell, panel.slot_cell))
    said = visible_words(card) + words(painted)
    assert len(said) - len(words("Eagle Loop")) <= 16, said
    assert card.height() == 180
    texts = [painted, *(n.text() for n in card.findChildren(QLabel) if n.isVisibleTo(card))]
    for number in ("+4%", "+6%"):
        assert sum(number in t for t in texts) == 1, (number, texts)


def test_pinned_card_unfolds_the_details(qtbot):
    from poecoach.core.models import Finding

    fixes = Finding("resist_fixed", "note", "fire", 63, 75, 75)
    card = ring_card(qtbot, fixes, Finding("corrupted", "note"))
    card.panel.pin_button.setChecked(True)
    QApplication.processEvents()
    assert card.panel.shown_detail() == [
        "vs your Ring 2: Doom Knot (Rare)",
        "+22 life",
        "Can't be improved",
    ]
    assert len(visible_words(card)) <= 35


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
