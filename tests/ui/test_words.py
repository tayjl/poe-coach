"""The word-count helper that the simplicity budgets rely on."""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QPushButton, QWidget
from words import visible_words, words


def test_a_word_has_a_letter_and_no_digit():
    assert words("+178 life") == ["life"]
    assert words("▲ +6% EHP") == ["EHP"]
    assert words("◆ PoB save 6 levels behind") == ["PoB", "save", "levels", "behind"]
    assert words("Act 3 · Level 45") == ["Act", "Level"]
    assert words("−35 ! 40%") == []
    assert words("Dire Curtain") == ["Dire", "Curtain"]


def test_visible_words_reads_visible_labels_and_buttons_only(qtbot):
    root = QWidget()
    qtbot.addWidget(root)
    shown, hidden = QLabel("Fire resistance", root), QLabel("never seen", root)
    hidden.hide()
    tipped = QLabel("12", root)
    tipped.setToolTip("hover words")
    tipped.setAccessibleName("accessible words")
    QPushButton("Sync now", root)
    root.show()
    assert shown.isVisible()
    assert visible_words(root) == ["Fire", "resistance", "Sync", "now"]
