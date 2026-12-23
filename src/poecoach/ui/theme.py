"""Design tokens ("visual v4": stone, iron, bone, ember), font roles and the one QSS string.

The QSS carries colours, borders and spacing only. Fonts come from `QApplication.setFont`
and `apply_font`, because QSS has no OpenType-feature syntax and a QSS `font*` rule would
override `setFont`.
"""

from __future__ import annotations

import logging
from enum import StrEnum
from functools import cache
from importlib.resources import files

from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF
from PySide6.QtWidgets import QWidget

log = logging.getLogger(__name__)

# stone = surfaces
PIT = "#060708"
GROUND = "#0D0E10"
BLOCK = "#15161A"
BLOCK_HI = "#1D1F24"
BLOCK_TOP = "#282A30"
# iron = edges
EDGE_LIGHT = "#2E3036"
IRON_DIM = "#3A3836"  # decor only, never the sole cue
IRON = "#7F766D"
# text
BONE = "#E4DBCB"
BONE_2 = "#B9AE9E"
BONE_3 = "#978D80"  # never on BLOCK_TOP
# blood and heat = signal
OXBLOOD = "#4E1018"
CRIMSON = "#C9353F"
COOLED = "#5A2414"
EMBER = "#E8742C"
MOLTEN = "#FFB866"  # focus ring
# verdicts
GOOD = "#6CC489"
WARN = "#EBBE4E"
BAD = "#FF7B6E"
# rarity: lit (item names and frames only) and resting ink
R_NORMAL = "#D8D3CC"
R_MAGIC = "#8E9CFF"
R_RARE = "#F2E274"
R_UNIQUE = "#D38E58"
I_NORMAL = "#8F8A82"
I_MAGIC = "#5F69B8"
I_RARE = "#A39847"
I_UNIQUE = "#A0683C"
# elements
FIRE = "#F08A5D"
COLD = "#7CC2EA"
LIGHTNING = "#ECD866"
CHAOS = "#C990E6"
LIFE = "#E06C6C"
ES = "#8FB8F0"

# --- v3 aliases: S8 deletes this block once no caller uses them ------------------------------
BG = GROUND
RAISED = BLOCK
SUNK = PIT
RULE = IRON_DIM
BORDER = IRON
GILT = EMBER
GILT_DIM = IRON_DIM
FOCUS = MOLTEN
TEXT = BONE
TEXT2 = BONE_2
MUTED = BONE_3
ERROR_TEXT = BAD
ON_VERDICT = PIT
CHIP_BG = BLOCK_TOP
CHIP_TEXT = BONE
GEM = BONE_2
SIZE_XL, SIZE_VERDICT, SIZE_TAB, SIZE_LG, SIZE_MD, SIZE_SM, SIZE_XS = 26, 17, 16, 14, 14, 13, 12
SIZE_CHIP = 13
DISPLAY_FAMILY = "Vollkorn"
# --- end v3 aliases --------------------------------------------------------------------------

BODY_FAMILY = HEADING_FAMILY = "Vollkorn"
FONT_FILES = ("Vollkorn-Regular.ttf", "Vollkorn-Medium.ttf", "Vollkorn-SemiBold.ttf")


class Role(StrEnum):
    NAME = "name"
    TAB = "tab"
    WORDMARK = "wordmark"
    HEADING = "heading"
    TIP_NAME = "tip_name"
    BIG = "big"
    HERO = "hero"
    FIGURE = "figure"
    STAGE = "stage"
    VALUE = "value"
    LABEL = "label"
    BODY = "body"
    SMALL = "small"
    STATUS = "status"
    BUTTON = "button"


# px size, weight, smcp, letter-spacing %. Non-smcp roles get lnum+tnum (every number tabular).
ROLES: dict[Role, tuple[float, int, bool, float]] = {
    Role.NAME: (28, 600, False, 100),
    Role.TAB: (18, 500, True, 106),
    Role.WORDMARK: (16, 500, True, 100),
    Role.HEADING: (16, 600, True, 105),
    Role.TIP_NAME: (18, 600, True, 105),
    Role.BIG: (30, 600, False, 100),
    Role.HERO: (52, 600, False, 100),
    Role.FIGURE: (20, 600, False, 100),
    Role.STAGE: (26, 600, False, 100),
    Role.VALUE: (16, 600, False, 100),
    Role.LABEL: (14, 400, False, 100),
    Role.BODY: (14, 400, False, 100),
    Role.SMALL: (12.5, 400, False, 100),
    Role.STATUS: (13, 400, False, 100),
    Role.BUTTON: (14, 400, False, 100),
}

HERO_COMPACT_PX = 40  # the one role that shrinks in the compact window: setPixelSize on a copy

_synth_smcp = False  # set by load_fonts() if OpenType features do not apply


def _make(px: float, weight: int, smcp: bool, spacing: float) -> QFont:
    f = QFont(BODY_FAMILY)
    if px == int(px):
        f.setPixelSize(int(px))
    else:  # setPixelSize takes an int; at 96 dpi 1 px = 0.75 pt
        f.setPointSizeF(px * 0.75)
    f.setWeight(QFont.Weight(weight))
    f.setLetterSpacing(QFont.SpacingType.PercentageSpacing, spacing)
    if smcp:
        if _synth_smcp:
            f.setCapitalization(QFont.Capitalization.SmallCaps)
        else:
            f.setFeature(QFont.Tag("smcp"), 1)
    else:
        f.setFeature(QFont.Tag("lnum"), 1)
        f.setFeature(QFont.Tag("tnum"), 1)
    return f


def _features_ok() -> bool:
    """True if smcp and tnum change the measured widths (they do with Qt 6.12 and Vollkorn)."""
    base = _make(19, 600, False, 100)
    base.setFeature(QFont.Tag("tnum"), 0)
    base.setFeature(QFont.Tag("lnum"), 0)
    sc, tn = QFont(base), QFont(base)
    sc.setFeature(QFont.Tag("smcp"), 1)
    tn.setFeature(QFont.Tag("tnum"), 1)
    tn.setFeature(QFont.Tag("lnum"), 1)

    def width(f: QFont, s: str) -> float:
        return QFontMetricsF(f).horizontalAdvance(s)

    return (
        width(sc, "Grim Halo") != width(base, "Grim Halo")
        and abs(width(tn, "1111") - width(tn, "0000")) < 0.01
    )


def load_fonts() -> list[str]:
    """Register the bundled fonts with Qt. Returns the files that failed (empty = all loaded)."""
    global _synth_smcp
    folder = files("poecoach.ui") / "fonts"
    failed = []
    for n in FONT_FILES:
        try:
            data = (folder / n).read_bytes()
        except OSError:
            failed.append(n)
            continue
        if QFontDatabase.addApplicationFontFromData(data) < 0:
            failed.append(n)
    # A fallback font has no smcp feature, so any failure means synthesised small caps.
    _synth_smcp = bool(failed) or not _features_ok()
    if _synth_smcp:  # numbers stay right-aligned in cells
        log.warning("OpenType features unavailable; using synthesised small caps")
    _font.cache_clear()
    return failed


def font(role: Role) -> QFont:
    """A copy, so callers may setBold/setPixelSize without touching the shared one."""
    return QFont(_font(role))


@cache
def _font(role: Role) -> QFont:
    px, weight, smcp, spacing = ROLES[Role(role)]
    if smcp and px < 16:
        raise ValueError(f"smcp under 16 px is unreadable: {role}")
    return _make(px, weight, smcp, spacing)


def apply_font(w: QWidget, role: Role) -> None:
    w.setFont(font(role))
    w.setProperty("role", str(role))


# Legacy QSS role / objectName -> v4 font role, until S5-S7 move each widget to apply_font.
# The QSS role property stays (it still drives colour), so these only set the font.
LEGACY_FONT_ROLES: dict[str, Role] = {
    "xl": Role.NAME,
    "bignum": Role.BIG,
    "h3": Role.HEADING,
    "num": Role.VALUE,
    "tilename": Role.VALUE,
    "verdict": Role.VALUE,
    "lg": Role.BODY,
    "reason": Role.BODY,
    "chip": Role.STATUS,
    "cue": Role.STATUS,
    "well": Role.STATUS,
    "xs": Role.SMALL,
    "slot": Role.SMALL,
    "method": Role.SMALL,
    "stage": Role.SMALL,
    "card_button": Role.SMALL,
}


def apply_legacy_font(w: QWidget, key: str | None) -> None:
    """Give `w` the font of a legacy role/objectName; unknown keys keep the default font."""
    if key in LEGACY_FONT_ROLES:
        w.setFont(font(LEGACY_FONT_ROLES[key]))


def left_width(w: int) -> int:
    """Width of the left column in a window `w` px wide."""
    return max(356, min(440, round(0.375 * w - 70.5)))


# Square corners everywhere. The painted focus ring replaces QSS outlines, but the legacy 2 px
# MOLTEN borders stay until S5-S7 retire the widgets that use them.
QSS = f"""
QMainWindow, QTabWidget > QWidget, QStackedWidget, QDialog {{ background: {GROUND}; }}
QWidget {{ color: {BONE}; }}
QMainWindow, QStackedWidget, QTabWidget::pane {{ background: {GROUND}; border: none; }}
QTabBar::tab {{ background: {GROUND}; color: {BONE_2}; padding: 8px 16px; min-height: 28px;
    border: 2px solid transparent; }}
QTabBar::tab:hover {{ color: {BONE}; border-bottom: 2px solid {IRON}; }}
QTabBar::tab:selected {{ color: {BONE}; border-bottom: 2px solid {EMBER}; }}
QTabBar::tab:focus {{ border: 2px solid {MOLTEN}; }}
QTabBar::tab:selected:focus {{ border: 2px solid {MOLTEN}; border-bottom: 2px solid {EMBER}; }}
QLabel[role="secondary"] {{ color: {BONE_2}; }}
QLabel[role="muted"] {{ color: {BONE_3}; }}
QLabel[role="help"] {{ color: {BONE_2}; }}
QLabel[role="error"] {{ color: {BAD}; }}

QFrame#engine {{ background: {BLOCK}; border: 1px solid {IRON_DIM}; }}
QGroupBox {{ background: {BLOCK}; border: 1px solid {IRON_DIM}; margin-top: 16px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {BONE}; }}
QListWidget {{ background: {BLOCK}; border: none; outline: 0; }}
QListWidget::item {{ padding: 6px 8px; min-height: 24px; border: 2px solid transparent; }}
QListWidget::item:selected {{ background: {GROUND}; color: {BONE}; }}
QListWidget:focus {{ border: 2px solid {MOLTEN}; }}
QPushButton, QToolButton {{ background: {BLOCK_HI}; border: 1px solid {IRON};
    padding: 4px 10px; min-height: 24px; min-width: 24px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {EMBER}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {PIT}; }}
QPushButton[primary="true"] {{ background: {OXBLOOD}; border: 1px solid {CRIMSON}; }}
QPushButton[primary="true"]:hover {{ border-color: {EMBER}; }}
QPushButton[compact="true"] {{ min-height: 0; padding: 0 10px; }}
QFrame#itemtip QPushButton {{ min-height: 26px; }} /* + 1 px border each side: 28 px */
/* a style sheet min-height replaces the fixed height, and an aligned button then shrinks */
QPushButton#msgbutton {{ min-height: 26px; }}
QPushButton:focus, QToolButton:focus, QRadioButton:focus, QCheckBox:focus {{
    outline: none; border: 2px solid {MOLTEN}; }}
QToolButton[seg="true"]:checked, QPushButton[seg="true"]:checked {{ background: {BLOCK_TOP};
    border: 1px solid {IRON}; border-bottom: 2px solid {CRIMSON}; color: {BONE}; }}
QToolButton[seg="true"] {{ min-height: 0; padding: 0 10px; }}
/* setup: a support that switches on and off, a quiet button, and - / + */
QPushButton[chip="true"] {{ background: transparent; border: 1px solid {IRON_DIM}; color: {BONE_3};
    min-height: 20px; max-height: 20px; padding: 0 7px; }}
QPushButton[chip="true"]:checked {{ background: {BLOCK_TOP}; border-color: {IRON};
    color: {BONE}; }}
QPushButton[chip="true"]:disabled {{ background: transparent; border-color: {IRON_DIM};
    color: {BONE_3}; }}
QPushButton[chip="true"]:hover {{ border-color: {EMBER}; }}
QPushButton[chip="true"]:focus {{ border: 2px solid {MOLTEN}; min-height: 18px;
    max-height: 18px; padding: 0 6px; }}
QPushButton[link="true"] {{ background: transparent; border: 1px solid transparent;
    color: {BONE_2}; text-decoration: underline; padding: 0 6px; }}
QPushButton[link="true"]:hover {{ color: {BONE}; border-color: {EMBER}; }}
QPushButton[link="true"]:focus {{ border: 2px solid {MOLTEN}; padding: 0 5px; }}
QToolButton[step="true"] {{ min-width: 24px; max-width: 24px; min-height: 24px;
    max-height: 24px; padding: 0; }}
/* after :hover and :checked, so a dead button neither lights up nor looks live */
QPushButton:disabled, QToolButton:disabled, QToolButton[seg="true"]:checked:disabled {{
    color: {BONE_3}; border-color: {IRON_DIM}; }}
QRadioButton, QCheckBox {{ spacing: 8px; min-height: 24px; border: 2px solid transparent; }}
QRadioButton::indicator, QCheckBox::indicator {{ width: 12px; height: 12px; background: {PIT};
    border: 1px solid {IRON}; }}
QRadioButton::indicator:checked, QCheckBox::indicator:checked {{ background: {CRIMSON};
    border-color: {CRIMSON}; }}
QRadioButton::indicator:disabled, QCheckBox::indicator:disabled {{ border-color: {IRON_DIM}; }}
QRadioButton::indicator, QRadioButton::indicator:checked, QRadioButton::indicator:disabled {{
    background: transparent; border-color: transparent; }} /* widgets.Radio paints a circle */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {{ background: {PIT};
    border: 1px solid {IRON}; padding: 2px 6px; selection-background-color: {OXBLOOD};
    selection-color: {BONE}; }}
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QSpinBox:hover, QComboBox:hover {{
    border-color: {EMBER}; }}
QKeySequenceEdit {{ background: {PIT}; border: 1px solid {IRON}; }}
QKeySequenceEdit:hover {{ border-color: {EMBER}; }}
QKeySequenceEdit QLineEdit {{ background: transparent; border: none; padding: 0 6px; }}
QKeySequenceEdit[focused="true"] {{ border: 2px solid {MOLTEN}; }}
QKeySequenceEdit[invalid="true"] {{ border: 2px solid {BAD}; }}
QKeySequenceEdit[invalid="true"][focused="true"] {{ border: 3px solid {BAD}; }}
QScrollBar:vertical {{ background: {PIT}; width: 10px; margin: 0; border: none; }}
QScrollBar:horizontal {{ background: {PIT}; height: 10px; margin: 0; border: none; }}
QScrollBar::handle {{ background: {IRON}; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {BONE_3}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; background: none;
    border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QMenu {{ background: {BLOCK}; border: 1px solid {IRON}; padding: 2px; }}
QMenu::item {{ padding: 4px 24px; background: transparent; }}
QMenu::item:selected {{ background: {BLOCK_TOP}; color: {BONE}; }}
QMenu::separator {{ height: 1px; background: {IRON_DIM}; margin: 2px 0; }}
QToolTip {{ background: {PIT}; color: {BONE}; border: 3px solid {GROUND}; padding: 2px; }}

QFrame#tip {{ background: {PIT}; border: 3px solid {PIT}; color: {BONE}; }}
QFrame#tip QLabel {{ background: transparent; }}
QFrame#tip QToolButton {{ background: {BLOCK_HI}; border: 1px solid {IRON}; min-width: 0;
    min-height: 0; padding: 2px; }}
QFrame#tip QToolButton:hover {{ border-color: {EMBER}; color: {BONE}; }}

QFrame#card {{ background: transparent; border: none; }}
QLabel#method {{ color: {BONE_3}; border: 1px solid {IRON}; padding: 0 6px;
    background: transparent; }}
QFrame#card QToolButton {{ padding: 0 4px; min-width: 0; min-height: 0; }}

QFrame#panel {{ background: {BLOCK}; border: 1px solid {IRON_DIM}; }}
QFrame#banner {{ background: {BLOCK_TOP}; border: 2px solid {EMBER}; }}
QPlainTextEdit#well {{ background: {PIT}; border: 1px solid {IRON_DIM}; color: {BONE_2}; }}
QLabel[role="h3"] {{ color: {BONE}; }}
QLabel[role="xs"], QLabel[role="slot"] {{ color: {BONE_2}; }}
QLabel[role="cue"] {{ color: {EMBER}; }}
QLabel[tone="good"] {{ color: {GOOD}; }}
QLabel[tone="warn"] {{ color: {WARN}; }}
QLabel[tone="bad"] {{ color: {BAD}; }}
QLabel[tone="text2"] {{ color: {BONE_2}; }}
QLabel[tone="muted"] {{ color: {BONE_3}; }}
QLabel[rarity="normal"] {{ color: {R_NORMAL}; }}
QLabel[rarity="magic"] {{ color: {R_MAGIC}; }}
QLabel[rarity="rare"] {{ color: {R_RARE}; }}
QLabel[rarity="unique"] {{ color: {R_UNIQUE}; }}
QToolButton#tile {{ background: {PIT}; border: 1px solid {IRON}; text-align: left;
    min-width: 132px; min-height: 100px; padding: 0; }}
QToolButton#tile[small="true"] {{ min-width: 100px; min-height: 84px; }}
QToolButton#tile[dimmed="true"] {{ background: {GROUND}; border: 1px solid {IRON_DIM}; }}
QToolButton#tile[empty="true"] {{ border: 1px dashed {IRON}; }}
QToolButton#tile:checked {{ border: 2px solid {EMBER}; }}
QToolButton#tile[capturing="true"] {{ border: 3px solid {EMBER}; }}
QToolButton#tile:focus {{ border: 2px solid {MOLTEN}; }}

/* Settings and picker controls: heights pinned both ways so no layout can squeeze them. The
   :focus rules give the extra 1 px of border back from padding and height. */
QPushButton[ctl="true"] {{ min-height: 30px; max-height: 30px; padding: 0 12px; }}
QPushButton[ctl="true"][seg="true"] {{ padding: 0 6px; min-width: 0; }}
QPushButton[ctl="true"]:focus {{ min-height: 28px; max-height: 28px; padding: 0 11px; }}
QPushButton[ctl="true"][seg="true"]:checked {{ min-height: 29px; max-height: 29px; }}
QPushButton[ctl="true"][seg="true"]:focus {{ padding: 0 5px; border: 2px solid {MOLTEN};
    min-height: 28px; max-height: 28px; }}
QComboBox[ctl="true"] {{ min-height: 30px; max-height: 30px; padding: 0 8px; }}
QComboBox[ctl="true"]:focus {{ border: 2px solid {MOLTEN}; padding: 0 7px;
    min-height: 28px; max-height: 28px; }}
QComboBox[ctl="true"] QAbstractItemView::item {{ min-height: 27px; }}
/* the arrow is painted by the combo: the native one is tiny */
QComboBox[ctl="true"]::drop-down {{ width: 28px; border: none; }}
QComboBox[ctl="true"]::down-arrow {{ image: none; width: 0; height: 0; }}
QPlainTextEdit[ctl="true"] {{ min-height: 62px; max-height: 62px; }}
QPlainTextEdit[ctl="true"]:focus {{ border: 2px solid {MOLTEN}; padding: 1px 5px; }}
QPlainTextEdit[ctl="true"][invalid="true"] {{ border: 2px solid {BAD}; padding: 1px 5px; }}
QPlainTextEdit[ctl="true"][invalid="true"]:focus {{ border: 3px solid {BAD}; padding: 0 4px; }}
QPushButton[ctl="true"]:disabled, QComboBox[ctl="true"]:disabled, QKeySequenceEdit:disabled {{
    color: {IRON}; border-color: {IRON_DIM}; }}
QPushButton[primary="true"]:disabled, QPushButton[ctl="true"][primary="true"]:disabled {{
    background: {BLOCK}; border: 1px solid {IRON_DIM}; color: {BONE_3}; }}
QProgressBar {{ background: {PIT}; border: 1px solid {IRON}; }} /* the empty track shows */
QProgressBar::chunk {{ background: {EMBER}; }}
QProgressBar:focus {{ border: 2px solid {MOLTEN}; }}
QScrollArea#pagescroll, QScrollArea#pagescroll > QWidget > QWidget {{ background: {GROUND}; }}
QListWidget#pairlist, QListWidget#pairlist:focus {{ border: none; }}
QListWidget#pairlist::item {{ padding: 0; min-height: 0; border: none;
    border-left: 2px solid transparent; }}
/* No pairs yet: starts under the heading */
QListWidget#pairlist::item:disabled {{ color: {BONE_3}; padding-left: 10px; }}
QListWidget#pairlist::item:selected {{ background: {GROUND}; border-left: 2px solid {EMBER}; }}
"""
