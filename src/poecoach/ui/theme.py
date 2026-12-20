"""Design tokens and the one QSS string (docs: Phase 1 UI spec §0)."""

from __future__ import annotations

BG = "#16181D"
RAISED = "#20232A"
BORDER = "#6B7280"
TEXT = "#F2F3F5"
TEXT2 = "#B4B9C3"
MUTED = "#959CA8"
ON_VERDICT = "#0E1116"
GOOD = "#4CC47A"
WARN = "#E8AE2E"
BAD = "#F06A62"
NEUTRAL = "#A3AAB6"
CHIP_BG = "#33270F"
CHIP_TEXT = "#F5D48A"
ERROR_TEXT = "#FF8A80"
FOCUS = "#7FB4FF"

SIZE_XL, SIZE_VERDICT, SIZE_LG, SIZE_MD, SIZE_SM = 20, 16, 14, 13, 12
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
QWidget {{ color: {TEXT}; font-size: {SIZE_MD}px; }}
QMainWindow, QStackedWidget, QTabWidget::pane {{ background: {BG}; border: none; }}
QTabBar::tab {{ background: {BG}; color: {TEXT2}; padding: 8px 14px; min-height: 24px;
    border: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {TEXT}; }}
QTabBar::tab:focus {{ border: 2px solid {FOCUS}; }}
QLabel[role="secondary"] {{ color: {TEXT2}; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="xl"] {{ font-size: {SIZE_XL}px; font-weight: bold; }}
QLabel[role="lg"] {{ font-size: {SIZE_LG}px; }}
QLabel[role="help"] {{ font-size: {SIZE_SM}px; color: {TEXT2}; }}
QLabel[role="error"] {{ color: {ERROR_TEXT}; }}
QFrame#engine {{ background: {RAISED}; border-radius: 6px; }}
QGroupBox {{ background: {RAISED}; border-radius: 6px; margin-top: 16px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {TEXT2}; }}
QListWidget {{ background: {RAISED}; border: none; border-radius: 6px; outline: 0; }}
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

QFrame#card {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 6px; }}
QFrame#bar {{ border: none; border-top-left-radius: 5px; border-top-right-radius: 5px; }}
QFrame#bar QLabel {{ color: {ON_VERDICT}; background: transparent; }}
QFrame#bar[tone="upgrade"], QFrame#bar[tone="guide_pick"] {{ background: {GOOD}; }}
QFrame#bar[tone="sidegrade"], QFrame#bar[tone="fix_resists"], QFrame#bar[tone="later"] {{
    background: {WARN}; }}
QFrame#bar[tone="skip"] {{ background: {BAD}; }}
QFrame#bar[tone="neutral"] {{ background: {NEUTRAL}; }}
QLabel#verdict {{ font-size: {SIZE_VERDICT}px; font-weight: bold; }}
QLabel#slot {{ font-weight: 600; }}
QLabel#reason {{ font-size: {SIZE_LG}px; background: transparent; }}
QLabel#info {{ font-size: {SIZE_CHIP}px; color: {TEXT2}; background: transparent; }}
QLabel[role="chip"] {{ font-size: {SIZE_CHIP}px; color: {CHIP_TEXT}; background: {CHIP_BG};
    border: 1px solid {WARN}; border-radius: 3px; padding: 2px 6px; }}
QLabel#method {{ font-size: {SIZE_SM}px; color: {MUTED}; border: 1px solid {MUTED};
    border-radius: 3px; padding: 0 6px; background: transparent; }}
QLabel#stage {{ font-size: {SIZE_SM}px; color: {MUTED}; background: transparent; }}
QFrame#card QToolButton {{ font-size: {SIZE_SM}px; padding: 0 6px; min-height: 0; }}
"""
