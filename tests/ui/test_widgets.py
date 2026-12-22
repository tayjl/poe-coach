"""Shared label helpers."""

from __future__ import annotations

from poecoach.ui.widgets import ElidedLabel

LONG = "Hover off hand (set 1) in game, press Ctrl+C"


def shown(qtbot, width: int, text: str = LONG) -> ElidedLabel:
    lab = ElidedLabel()
    qtbot.addWidget(lab)
    lab.resize(width, 20)
    lab.show()
    lab.setText(text)
    return lab


def test_elided_label_names_and_tips_the_full_text_for_assistive_tech(qtbot):
    lab = shown(qtbot, 80)
    assert lab.text() != LONG and lab.text().endswith("…")
    assert lab.accessibleName() == LONG
    assert lab.toolTip() == LONG


def test_elided_label_that_fits_has_the_name_and_no_tooltip(qtbot):
    lab = shown(qtbot, 600)
    assert lab.text() == LONG and lab.accessibleName() == LONG and lab.toolTip() == ""
    lab.resize(80, 20)
    assert lab.toolTip() == LONG
    lab.resize(600, 20)
    assert lab.toolTip() == ""


def test_elided_label_keeps_what_its_owner_set(qtbot):
    lab = shown(qtbot, 80)
    lab.setAccessibleName("Slot")
    lab.setToolTip("Own tip")
    lab.setText("Another long text that cannot fit in eighty pixels")
    lab.resize(90, 20)
    assert lab.accessibleName() == "Slot" and lab.toolTip() == "Own tip"
