"""The "Best stats" popup of the pinned item."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from poecoach.calc.statrank import Ranking, StatGain
from poecoach.core.models import SlotView
from poecoach.ui.beststats import CANT_TELL, FAILED, HOW, NOTHING, BestStats
from poecoach.ui.itemtip import _can_rank

LIFE = StatGain(("+62 to maximum Life",), 0.0, 11.2, None, 0.2)
HYBRID = StatGain(("+18% increased Armour", "+30 to maximum Life"), 0.0, 7.6, 5.0, 0.1)


def show(qtbot, services, answer):
    asked = []

    def best_stats(slot, keep_going):
        asked.append((slot, keep_going))
        if isinstance(answer, Exception):
            raise answer
        return answer

    services.best_stats = best_stats
    host = QWidget()
    qtbot.addWidget(host)
    popup = BestStats(services, "Ring 1", host)
    popup.host = host  # Python would delete it, and the popup with it
    QThreadPool.globalInstance().waitForDone()
    QApplication.processEvents()
    return popup, asked


def said(popup) -> list[str]:
    return [n.text() for n in popup.findChildren(QLabel)][1:]


def test_the_gains_are_listed_best_first(qtbot, services):
    popup, asked = show(qtbot, services, Ranking((LIFE, HYBRID)))
    assert asked[0][0] == "Ring 1"
    assert said(popup) == [
        HOW,
        "+62 to maximum Life",
        "+11% EHP",
        "+18% increased Armour\n+30 to maximum Life",
        "+8% EHP · +5% speed",
    ]


@pytest.mark.parametrize(
    ("answer", "words"),
    [(None, CANT_TELL), (Ranking(()), NOTHING), (RuntimeError("boom"), FAILED)],
)
def test_without_gains_it_says_why(qtbot, services, answer, words):
    popup, _ = show(qtbot, services, answer)
    assert said(popup) == [words]


def test_closing_it_stops_the_asking(qtbot, services):
    popup, asked = show(qtbot, services, None)
    keep_going = asked[0][1]
    assert keep_going()
    popup.close()
    assert not keep_going()


@pytest.mark.parametrize(
    ("slot", "rarity", "weapon_set", "can"),
    [
        ("Ring 1", "RARE", None, True),
        ("Ring 1", "UNIQUE", None, False),
        ("Flask 1", "MAGIC", None, False),
        ("Weapon 1", "RARE", 1, True),
        ("Weapon 1 Swap", "RARE", 2, False),
    ],
)
def test_only_for_items_that_can_roll_stats_in_the_set_in_use(slot, rarity, weapon_set, can):
    assert _can_rank(SlotView(slot, slot, weapon_set, "X", rarity=rarity)) is can
