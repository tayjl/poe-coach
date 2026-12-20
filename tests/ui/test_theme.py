from __future__ import annotations

from PySide6.QtGui import QFontDatabase, QImage, QPainter

from poecoach.ui import theme
from poecoach.ui.ornament import Lozenge, paint_corners
from poecoach.ui.theme import FONT_FILES, load_fonts


def test_bundled_fonts_load_and_register_both_families(qtbot):
    assert load_fonts() == []
    families = QFontDatabase.families()
    assert theme.DISPLAY_FAMILY in families
    assert theme.BODY_FAMILY in families


def test_font_files_and_licences_are_bundled():
    from pathlib import Path

    folder = Path(theme.__file__).parent / "fonts"
    assert all((folder / name).is_file() for name in FONT_FILES)
    assert (folder / "OFL-AlegreyaSC.txt").is_file()
    assert (folder / "OFL-SourceSans3.txt").is_file()


def test_qss_uses_the_gilt_tokens_and_font_fallbacks():
    assert theme.GILT in theme.QSS and theme.FOCUS in theme.QSS
    assert "Georgia" in theme.QSS and "Segoe UI" in theme.QSS


def test_paint_corners_draws_four_gilt_brackets(qtbot):
    img = QImage(60, 40, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    paint_corners(painter, img.rect())
    painter.end()
    assert img.pixelColor(5, 0).alpha() > 0 and img.pixelColor(0, 5).alpha() > 0
    assert img.pixelColor(54, 39).alpha() > 0 and img.pixelColor(59, 34).alpha() > 0
    assert img.pixelColor(30, 20).alpha() == 0  # nothing inside the frame


def test_lozenge_is_small_and_ignores_the_mouse(qtbot):
    from PySide6.QtCore import Qt

    lz = Lozenge()
    qtbot.addWidget(lz)
    assert lz.width() <= 12
    assert lz.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert lz.grab().toImage().pixelColor(lz.width() // 2, lz.height() // 2).alpha() > 0


def test_focused_selected_tab_keeps_gilt_underline():
    rule = next(r for r in theme.QSS.splitlines() if r.startswith("QTabBar::tab:selected:focus"))
    assert f"border: 2px solid {theme.FOCUS}" in rule
    assert f"border-bottom: 2px solid {theme.GILT}" in rule
