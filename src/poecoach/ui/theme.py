"""Design tokens ("Gilt & Soot") and the one QSS string (surfaces spec §3)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QFontDatabase

BG = "#15120F"
RAISED = "#1F1B17"
SUNK = "#0F0D0B"
RULE = "#3B332A"  # decorative only; a stronger cue always sits next to it
BORDER = "#857762"
GILT = "#D2AE62"
GILT_DIM = "#8A7240"  # ornament lines, never text
FOCUS = "#FFD780"
TEXT = "#EEE6D3"
TEXT2 = "#C4B9A4"
MUTED = "#A39883"
ERROR_TEXT = "#FF8F82"
ON_VERDICT = "#14100C"
GOOD = "#6CC489"
WARN = "#E5A645"
BAD = "#F27D72"
NEUTRAL = "#A69D8E"
CHIP_BG = "#3A2B12"
CHIP_TEXT = "#F5D795"
# Item names only (GEM: skill names); never decoration, headings or status.
R_NORMAL = "#DCD6C8"
R_MAGIC = "#94A6FF"
R_RARE = "#EDD66E"
R_UNIQUE = "#E0965A"
GEM = "#4FC2B5"
FIRE = "#F08A5D"
COLD = "#7CC2EA"
LIGHTNING = "#ECD866"
CHAOS = "#C990E6"
LIFE = "#E06C6C"
ES = "#8FB8F0"

DISPLAY_FAMILY = "Alegreya SC"
BODY_FAMILY = "Source Sans 3"
_DISPLAY_STACK = f'"{DISPLAY_FAMILY}", Georgia, serif'
_BODY_STACK = f'"{BODY_FAMILY}", "Segoe UI", sans-serif'
FONT_FILES = (
    "AlegreyaSC-Medium.ttf",
    "AlegreyaSC-Bold.ttf",
    "SourceSans3-Regular.ttf",
    "SourceSans3-Semibold.ttf",
    "SourceSans3-Bold.ttf",
)


def load_fonts() -> list[str]:
    """Register the bundled fonts with Qt. Returns the files that failed (empty = all loaded);
    the QSS font stacks fall back to Georgia and Segoe UI for those."""
    folder = Path(__file__).parent / "fonts"
    return [n for n in FONT_FILES if QFontDatabase.addApplicationFont(str(folder / n)) < 0]


SIZE_XL, SIZE_VERDICT, SIZE_TAB, SIZE_LG, SIZE_MD, SIZE_SM, SIZE_XS = 26, 17, 16, 14, 14, 13, 12
SIZE_CHIP = 13

# verdict state -> (bar colour, glyph + word)
BAR_COLOURS = {
    "guide_pick": GOOD,
    "later": WARN,
    "upgrade": GOOD,
    "sidegrade": WARN,
    "fix_resists": WARN,
    "skip": BAD,
    "neutral": NEUTRAL,
}

QSS = f"""
QMainWindow, QTabWidget > QWidget, QStackedWidget, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-family: {_BODY_STACK}; font-size: {SIZE_MD}px; }}
QMainWindow, QStackedWidget, QTabWidget::pane {{ background: {BG}; border: none; }}
QTabBar::tab {{ background: {BG}; color: {TEXT2}; padding: 8px 16px; min-height: 28px;
    border: 2px solid transparent; font-family: {_DISPLAY_STACK}; font-size: {SIZE_TAB}px;
    font-weight: bold; }}
QTabBar::tab:selected {{ color: {GILT}; border-bottom: 2px solid {GILT}; }}
QTabBar::tab:focus {{ border: 2px solid {FOCUS}; }}
QTabBar::tab:selected:focus {{ border: 2px solid {FOCUS}; border-bottom: 2px solid {GILT}; }}
QLabel[role="secondary"] {{ color: {TEXT2}; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="xl"] {{ font-family: {_DISPLAY_STACK}; font-size: {SIZE_XL}px; font-weight: bold; }}
QLabel[role="lg"] {{ font-size: {SIZE_LG}px; }}
QLabel[role="help"] {{ font-size: {SIZE_XS}px; color: {TEXT2}; }}
QLabel[role="error"] {{ color: {ERROR_TEXT}; }}
QFrame#engine {{ background: {RAISED}; border: 1px solid {RULE}; border-radius: 3px; }}
QGroupBox {{ background: {RAISED}; border: 1px solid {RULE}; border-radius: 3px;
    margin-top: 16px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {GILT};
    font-family: {_DISPLAY_STACK}; font-size: {SIZE_LG}px; font-weight: bold; }}
QListWidget {{ background: {RAISED}; border: none; border-radius: 3px; outline: 0; }}
QListWidget::item {{ padding: 6px 8px; min-height: 24px; border: 2px solid transparent; }}
QListWidget::item:selected {{ background: {BG}; color: {TEXT}; }}
QListWidget:focus {{ border: 2px solid {FOCUS}; }}
QPushButton, QToolButton {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 3px;
    padding: 4px 10px; min-height: 24px; min-width: 24px; }}
QPushButton[compact="true"] {{ min-height: 0; padding: 0 10px; }}
QPushButton:focus, QToolButton:focus, QRadioButton:focus, QCheckBox:focus {{
    outline: none; border: 2px solid {FOCUS}; }}
QRadioButton, QCheckBox {{ spacing: 8px; min-height: 24px; border: 2px solid transparent;
    border-radius: 3px; }}
QKeySequenceEdit {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 3px; }}
QKeySequenceEdit QLineEdit {{ background: transparent; border: none; padding: 0 6px; }}
QKeySequenceEdit[focused="true"] {{ border: 2px solid {FOCUS}; }}
QKeySequenceEdit[invalid="true"] {{ border: 2px solid {ERROR_TEXT}; }}
QKeySequenceEdit[invalid="true"][focused="true"] {{ border: 3px solid {ERROR_TEXT}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; }}

QFrame#card {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 3px; }}
QFrame#bar {{ border: none; border-top-left-radius: 2px; border-top-right-radius: 2px; }}
QFrame#bar QLabel {{ color: {ON_VERDICT}; background: transparent; }}
QFrame#bar[tone="upgrade"], QFrame#bar[tone="guide_pick"] {{ background: {GOOD}; }}
QFrame#bar[tone="sidegrade"], QFrame#bar[tone="fix_resists"], QFrame#bar[tone="later"] {{
    background: {WARN}; }}
QFrame#bar[tone="skip"] {{ background: {BAD}; }}
QFrame#bar[tone="neutral"] {{ background: {NEUTRAL}; }}
QLabel#verdict {{ font-family: {_DISPLAY_STACK}; font-size: {SIZE_VERDICT}px;
    font-weight: bold; }}
QLabel#slot {{ font-weight: 600; }}
QLabel#reason {{ font-size: {SIZE_LG}px; background: transparent; }}
QLabel#info {{ font-size: {SIZE_CHIP}px; color: {TEXT2}; background: transparent; }}
QLabel[role="chip"] {{ font-size: {SIZE_CHIP}px; color: {CHIP_TEXT}; background: {CHIP_BG};
    border: 1px solid {WARN}; border-radius: 3px; padding: 2px 6px; }}
QLabel#method {{ font-size: {SIZE_XS}px; color: {MUTED}; border: 1px solid {MUTED};
    border-radius: 3px; padding: 0 6px; background: transparent; }}
QLabel#stage {{ font-size: {SIZE_XS}px; color: {MUTED}; background: transparent; }}
QFrame#card QToolButton {{ font-size: {SIZE_XS}px; padding: 0 6px; min-height: 0; }}

QFrame#panel {{ background: {RAISED}; border: 1px solid {RULE}; }}
QFrame#banner {{ background: {CHIP_BG}; border: 2px solid {GILT}; border-radius: 3px; }}
QPlainTextEdit#well {{ background: {SUNK}; border: 1px solid {RULE}; color: {TEXT2};
    font-size: {SIZE_SM}px; }}
QLabel[role="h3"] {{ font-family: {_DISPLAY_STACK}; font-size: {SIZE_LG}px; font-weight: bold;
    color: {GILT}; }}
QLabel[role="xs"], QLabel[role="slot"] {{ font-size: {SIZE_XS}px; color: {TEXT2}; }}
QLabel[role="num"] {{ font-size: {SIZE_LG}px; font-weight: 600; }}
QLabel[role="bignum"] {{ font-family: {_DISPLAY_STACK}; font-size: {SIZE_XL}px;
    font-weight: bold; }}
QLabel[role="tilename"] {{ font-size: {SIZE_MD}px; font-weight: 600; }}
QLabel[role="cue"] {{ font-size: {SIZE_SM}px; font-weight: bold; color: {GILT}; }}
QLabel[tone="good"] {{ color: {GOOD}; }}
QLabel[tone="warn"] {{ color: {WARN}; }}
QLabel[tone="text2"] {{ color: {TEXT2}; }}
QLabel[tone="muted"] {{ color: {MUTED}; }}
QLabel[rarity="normal"] {{ color: {R_NORMAL}; }}
QLabel[rarity="magic"] {{ color: {R_MAGIC}; }}
QLabel[rarity="rare"] {{ color: {R_RARE}; }}
QLabel[rarity="unique"] {{ color: {R_UNIQUE}; }}
QToolButton#tile {{ background: {SUNK}; border: 1px solid {BORDER}; text-align: left;
    min-width: 132px; min-height: 100px; padding: 0; }}
QToolButton#tile[small="true"] {{ min-width: 100px; min-height: 84px; }}
QToolButton#tile[dimmed="true"] {{ background: {BG}; border: 1px solid {RULE}; }}
QToolButton#tile[empty="true"] {{ border: 1px dashed {BORDER}; }}
QToolButton#tile:checked {{ border: 2px solid {GILT}; }}
QToolButton#tile[capturing="true"] {{ border: 3px solid {GILT}; }}
QToolButton#tile:focus {{ border: 2px solid {FOCUS}; }}
QToolButton[seg="true"]:checked {{ background: {CHIP_BG}; border: 1px solid {GILT};
    color: {GILT}; }}
"""
