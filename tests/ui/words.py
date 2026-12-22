"""Word counting for the simplicity budgets (docs/design/visual-v4/simplicity.md §0)."""

from __future__ import annotations

import re

from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget


def words(text: str) -> list[str]:
    """A word is a whitespace token with at least one letter and no digit. Glyphs count 0."""
    return [t for t in text.split() if re.search(r"[^\W\d_]", t) and not re.search(r"\d", t)]


def visible_words(widget: QWidget) -> list[str]:
    """The words a user sees in `widget`: visible QLabel and QAbstractButton text only.

    Tooltips and accessible names are not read. Hidden or collapsed widgets are skipped."""
    found: list[str] = []
    for w in (widget, *widget.findChildren(QWidget)):
        if isinstance(w, QLabel | QAbstractButton) and w.isVisibleTo(widget):
            found += words(w.text())
    return found
