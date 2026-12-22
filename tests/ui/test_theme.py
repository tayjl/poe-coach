from __future__ import annotations

import typing
from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetricsF
from PySide6.QtWidgets import QApplication, QLabel

from poecoach.ui import theme
from poecoach.ui.theme import FONT_FILES, QSS, Role, apply_font, font, left_width, load_fonts
from poecoach.ui.widgets import DASH, fmt_big, make_label, or_dash

TASKBAR = {"dark taskbar": "#1C1C1C", "light taskbar": "#EEEEEE", "accent taskbar": "#2D4A6B"}


def lum(h: str) -> float:
    h = h.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))

    def f(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted([lum(a), lum(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def colour(name: str) -> str:
    return TASKBAR.get(name) or getattr(theme, name)


_STONE = ("PIT", "GROUND", "BLOCK", "BLOCK_HI", "BLOCK_TOP")
# (fg token, bg token, minimum): 4.5 text, 3.0 UI parts, 1.0 decor or info only.
# Ported from docs/design/visual-v4/contrast_v4.py (v4c split: the empty frame is IRON on PIT
# >= 3.0; the empty symbol is IRON_DIM on PIT, decor with no minimum).
PAIRS: list[tuple[str, str, float]] = []
PAIRS += [(fg, bg, 4.5) for fg in ("BONE", "BONE_2") for bg in _STONE]
PAIRS += [("BONE_3", bg, 4.5) for bg in ("PIT", "GROUND", "BLOCK", "BLOCK_HI")]
PAIRS += [("BONE", "OXBLOOD", 4.5), ("BONE_2", "OXBLOOD", 4.5)]
PAIRS += [(fg, bg, 4.5) for fg in ("GOOD", "WARN", "BAD") for bg in ("PIT", "BLOCK", "BLOCK_HI")]
for _r in ("R_NORMAL", "R_MAGIC", "R_RARE", "R_UNIQUE"):
    PAIRS += [(_r, "PIT", 4.5), (_r, "BLOCK", 3.0), (_r, "PIT", 3.0), (_r, "GROUND", 3.0)]
PAIRS += [(i, "PIT", 3.0) for i in ("I_NORMAL", "I_MAGIC", "I_RARE", "I_UNIQUE")]
PAIRS += [("IRON", bg, 3.0) for bg in _STONE]
PAIRS += [
    ("EMBER", "GROUND", 3.0),
    ("EMBER", "BLOCK_HI", 3.0),
    ("EMBER", "BLOCK", 3.0),
    ("EMBER", "PIT", 3.0),
    ("CRIMSON", "BLOCK", 3.0),
]
PAIRS += [("MOLTEN", bg, 3.0) for bg in ("PIT", "GROUND", "BLOCK", "BLOCK_HI", "OXBLOOD")]
for _e in ("FIRE", "COLD", "LIGHTNING", "CHAOS", "LIFE", "ES"):
    PAIRS += [(_e, "PIT", 3.0), (_e, "BLOCK", 3.0)]
PAIRS += [
    ("BONE", "BLOCK", 3.0),
    ("BONE_3", "PIT", 3.0),
    ("BONE_2", "PIT", 3.0),
    ("EMBER", "dark taskbar", 3.0),
    ("PIT", "light taskbar", 3.0),
    ("EMBER", "PIT", 3.0),
    ("IRON", "dark taskbar", 3.0),
    ("PIT", "accent taskbar", 1.0),
    ("EMBER", "OXBLOOD", 1.0),
    ("CRIMSON", "OXBLOOD", 1.0),
    ("IRON", "IRON_DIM", 1.0),
    ("EDGE_LIGHT", "BLOCK", 1.0),
    ("IRON_DIM", "BLOCK", 1.0),
    ("IRON_DIM", "PIT", 1.0),
    ("COOLED", "GROUND", 1.0),
    ("EMBER", "COOLED", 1.0),
    ("IRON", "COOLED", 1.0),
    ("PIT", "BLOCK", 1.0),
    ("OXBLOOD", "BLOCK", 1.0),
    ("CRIMSON", "OXBLOOD", 1.0),
    ("MOLTEN", "EMBER", 1.0),
    ("I_RARE", "R_RARE", 1.0),
]


def test_pair_table_matches_the_design_script():
    assert len(PAIRS) == 94


@pytest.mark.parametrize(("fg", "bg", "need"), PAIRS)
def test_contrast_pairs(fg, bg, need):
    assert contrast(colour(fg), colour(bg)) >= need, (fg, bg)


def test_bundled_fonts_load_and_resolve_at_three_weights(qtbot):
    assert load_fonts() == []
    assert "Vollkorn" in QFontDatabase.families()
    for weight in (400, 500, 600):
        f = QFont("Vollkorn")
        f.setWeight(QFont.Weight(weight))
        assert QFontInfo(f).family() == "Vollkorn"


def test_font_files_and_licence_are_bundled():
    folder = Path(theme.__file__).parent / "fonts"
    assert all((folder / name).is_file() for name in FONT_FILES)
    assert (folder / "OFL-vollkorn.txt").is_file()
    assert sorted(p.name for p in folder.iterdir() if p.suffix == ".ttf") == sorted(FONT_FILES)


def _width(f: QFont, text: str) -> float:
    return QFontMetricsF(f).horizontalAdvance(text)


def test_numbers_are_tabular(qtbot):
    load_fonts()
    f = font(Role.VALUE)
    assert abs(_width(f, "1111") - _width(f, "0000")) < 0.01


def test_heading_small_caps_are_wider_than_plain_text(qtbot):
    load_fonts()
    plain = QFont(font(Role.HEADING))
    plain.setFeature(QFont.Tag("smcp"), 0)
    assert _width(font(Role.HEADING), "Grim Halo") > _width(plain, "Grim Halo")


def test_feature_survives_the_app_stylesheet(qtbot):
    load_fonts()
    app = typing.cast(QApplication, QApplication.instance())
    old = app.styleSheet()
    app.setStyleSheet(QSS)
    try:
        label = QLabel("Grim Halo")
        qtbot.addWidget(label)
        apply_font(label, Role.HEADING)
        want = _width(font(Role.HEADING), "Grim Halo")
        label.ensurePolished()
        assert _width(label.font(), "Grim Halo") == pytest.approx(want)
        assert label.property("role") == "heading"
    finally:
        app.setStyleSheet(old)


def test_qss_has_no_font_or_radius_declarations():
    assert "font" not in QSS.lower()
    assert "border-radius" not in QSS


def test_small_caps_below_16px_is_refused(monkeypatch):
    monkeypatch.setitem(theme.ROLES, Role.TAB, (15, 500, True, 106))
    theme._font.cache_clear()
    try:
        with pytest.raises(ValueError):
            font(Role.TAB)
    finally:
        monkeypatch.undo()
        theme._font.cache_clear()


def test_font_returns_a_copy(qtbot):
    load_fonts()
    font(Role.BODY).setPixelSize(40)
    assert font(Role.BODY).pixelSize() == 14


def test_missing_font_file_is_reported_and_forces_synth_smcp(qtbot, monkeypatch):
    monkeypatch.setattr(theme, "FONT_FILES", (*FONT_FILES, "Nope.ttf"))
    assert load_fonts() == ["Nope.ttf"]
    assert theme._synth_smcp is True
    assert font(Role.HEADING).capitalization() == QFont.Capitalization.SmallCaps
    monkeypatch.undo()
    assert load_fonts() == []
    assert font(Role.HEADING).capitalization() != QFont.Capitalization.SmallCaps


@pytest.mark.parametrize("role", ["xl", "h3", "num", "bignum", "xs", "chip"])
def test_make_label_roles_get_a_v4_font(qtbot, role):
    load_fonts()
    lab = make_label("Grim Halo", role)
    qtbot.addWidget(lab)
    assert lab.font() != font(Role.BODY)
    assert lab.property("role") == role  # QSS keeps colouring by it


@pytest.mark.parametrize(("role", "px"), [(Role.HERO, 52), (Role.FIGURE, 20), (Role.STAGE, 26)])
def test_number_roles_are_tabular_and_lining(qtbot, role, px):
    load_fonts()
    f = font(role)
    assert (f.pixelSize(), f.weight()) == (px, 600)
    assert f.featureValue(QFont.Tag("lnum")) == 1
    assert abs(_width(f, "1111") - _width(f, "0000")) < 0.01


@pytest.mark.parametrize(
    ("n", "text"),
    [
        (0, "0"),
        (12_110, "12,110"),
        (99_999, "99,999"),
        (99_999.6, "100k"),
        (132_000, "132k"),
        (999_499, "999k"),
        (999_500, "1.00M"),
        (999_999.9, "1.00M"),
        (1_230_000, "1.23M"),
        (-4_981, "−4,981"),
        (-0.2, "0"),
    ],
)
def test_fmt_big(n, text):
    assert fmt_big(n) == text


def test_unknown_is_an_en_dash_never_zero():
    assert or_dash(None) == DASH == "–"
    assert or_dash(0) == "0"


def test_every_role_resolves():
    for role in Role:
        assert font(role).family() == "Vollkorn"


def test_left_column_width_follows_the_window():
    assert left_width(1180) == 372
    assert left_width(960) == 356
    assert left_width(1600) == 440


def test_qss_uses_the_v4_tokens():
    assert theme.EMBER in QSS and theme.MOLTEN in QSS and theme.OXBLOOD in QSS


def test_focused_selected_tab_keeps_the_ember_underline():
    rule = next(r for r in QSS.splitlines() if r.startswith("QTabBar::tab:selected:focus"))
    assert f"border: 2px solid {theme.MOLTEN}" in rule
    assert f"border-bottom: 2px solid {theme.EMBER}" in rule


def test_tooltip_has_the_3px_dark_border():
    rule = next(r for r in QSS.splitlines() if r.startswith("QToolTip"))
    assert "border: 3px solid" in rule


@pytest.mark.parametrize("kind", ["push", "tool", "checked segment"])
def test_disabled_buttons_look_dead_and_hover_does_not_light_them(qtbot, kind):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton, QToolButton

    from poecoach.ui import theme

    b = QPushButton("Set 1") if kind == "push" else QToolButton()
    b.setText("Set 1")
    if kind == "checked segment":
        b.setCheckable(True)
        b.setChecked(True)
        b.setProperty("seg", True)
    qtbot.addWidget(b)
    b.setStyleSheet(theme.QSS)
    b.resize(100, 28)
    live = b.grab().toImage()
    b.setEnabled(False)
    dead = b.grab().toImage()
    assert dead != live
    b.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    edge = b.grab().toImage().pixelColor(0, 14).name().upper()
    assert edge == theme.IRON_DIM.upper()


def test_the_selected_menu_row_stands_out_from_the_menu():
    from poecoach.ui import theme

    assert f"QMenu::item:selected {{ background: {theme.BLOCK_TOP};" in theme.QSS
