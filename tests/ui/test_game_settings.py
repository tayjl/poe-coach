"""Settings: the Game stone (game log, prices) and Start with Windows."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QFileDialog

from poecoach.core.models import Confidence, PriceBand, RareTier, Tier
from poecoach.ui.app import Upkeep
from poecoach.ui.game_settings import LOG_FAILED, NOT_FOUND, GameSettings
from poecoach.ui.main_window import SettingsPanel
from poecoach.ui.prices import worth_saying, worth_text


@pytest.fixture
def game(qtbot, services):
    def make(**fields):
        for name, value in fields.items():
            setattr(services, name, value)
        stone = GameSettings(services)
        qtbot.addWidget(stone)
        stone.show()
        return stone

    return make


def finish() -> None:
    QThreadPool.globalInstance().waitForDone()
    QApplication.processEvents()


def test_a_found_log_is_named_and_needs_nothing(game):
    stone = game()
    assert stone.log_state.full_text() == str(Path("C:/game/logs/Client.txt"))
    assert not stone.log_auto.isVisible() and stone.log_choose.isEnabled()


def test_a_missing_log_says_so_and_can_be_chosen(game, services, monkeypatch):
    stone = game(log_found=False, log_path=None)
    assert stone.log_state.text() == f"? {NOT_FOUND}" and stone.log_auto.isVisible()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: ("D:/x/Client.txt", ""))
    stone.log_choose.click()
    assert not stone.log_choose.isEnabled()  # reading
    finish()
    assert services.logs == [Path("D:/x/Client.txt")]
    assert stone.log_state.full_text() == str(Path("D:/x/Client.txt"))
    stone.log_auto.click()  # one chosen by hand can be let go
    finish()
    assert services.logs[-1] is None and not stone.log_auto.isVisible()


def test_cancelling_the_dialog_changes_nothing(game, services, monkeypatch):
    stone = game()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: ("", ""))
    stone.log_choose.click()
    finish()
    assert services.logs == []


def test_a_log_that_cannot_be_read_says_so(game, services):
    stone = game(log_error=ValueError("Can't read that file: denied"))
    stone._set_log(Path("D:/x/Client.txt"))
    finish()
    assert stone.log_state.text() == f"? {LOG_FAILED}" and stone.log_choose.isEnabled()


def test_the_league_is_chosen_or_prices_are_off(game, services):
    stone = game(leagues=(("Standard", "Hardcore"), "Standard"))
    box = stone.prices
    rows = [box.itemText(i) for i in range(box.count())]
    assert rows == ["Current league (Standard)", "Standard", "Hardcore", "Off"]
    assert box.currentIndex() == 0
    for index, league, on in ((2, "Hardcore", True), (3, "Hardcore", False), (0, None, True)):
        box.setCurrentIndex(index)
        box.activated.emit(index)
        assert services.settings["prices.league"] == league
        assert services.settings["prices.enabled"] is on
        assert box.currentIndex() == index


def test_a_league_that_has_ended_stays_listed(game, services):
    services.settings["prices.league"] = "Old League"
    stone = game(leagues=(("Standard",), "Old League"))
    assert stone.prices.currentText() == "Old League"


def test_leagues_that_arrive_later_are_shown_on_the_next_look(game, services):
    stone = game()
    assert stone.prices.count() == 2
    stone.hide()
    services.leagues = (("Standard",), "Standard")
    stone.show()
    assert stone.prices.count() == 3


def test_start_with_windows(qtbot, services, startup):
    panel = SettingsPanel(services, lambda: None, lambda t: None)
    qtbot.addWidget(panel)
    panel.start_check.click()
    assert startup.on and panel.start_check.isChecked() and panel.start_error.text() == ""
    startup.error = "Windows has this turned off."
    panel.start_check.click()
    panel.start_check.click()
    assert not panel.start_check.isChecked()  # what Windows says, not what was clicked
    assert panel.start_error.full_text() == "? Windows has this turned off."


def test_upkeep_refreshes_due_prices_and_survives_a_failure(services, monkeypatch):
    monkeypatch.setattr("poecoach.ui.app.UPKEEP_FIRST_S", 0)
    monkeypatch.setattr("poecoach.ui.app.UPKEEP_EVERY_S", 0)
    upkeep, seen = Upkeep(services), []

    def find() -> bool:
        seen.append("log")
        raise OSError("drive is gone")

    def refresh() -> None:
        seen.append("prices")
        if seen.count("prices") == 2:
            upkeep.stop()

    services.find_client_log, services.prices_due = find, lambda: True
    services.refresh_prices = refresh
    upkeep.start()
    upkeep.join(5)
    assert not upkeep.is_alive() and seen == ["log", "prices"] * 2


# -- the words -----------------------------------------------------------------------------------


def band(low: float, sure: Confidence = Confidence.HIGH) -> PriceBand:
    return PriceBand(low, low, 14, sure, "poe2scout", "2026-12-22T10:00:00+00:00")


@pytest.mark.parametrize(
    ("ex", "text"),
    [(0.0123, "~0.012 ex"), (1.0, "~1 ex"), (2.26, "~2.3 ex"), (38.4, "~38 ex")],
)
def test_a_price_is_rounded(ex, text):
    assert worth_text(band(ex))[0] == text


def test_a_price_says_when_it_may_be_off():
    text, tip = worth_text(band(38, Confidence.LOW))
    assert text == "~38 ex · Unsure" and "may be off" in tip


def test_a_rare_gets_a_guess_never_a_number():
    tier = RareTier(Tier.VALUABLE, Confidence.LOW, ("Good life",))
    text, tip = worth_text(tier)
    assert text == "Likely worth selling" and "Good life" in tip and "not a price" in tip
    assert worth_text(RareTier(Tier.CHECK, Confidence.NONE, ()))[0] == ""


def test_only_what_is_worth_picking_up_is_said_unasked():
    assert worth_saying(band(1)) and not worth_saying(band(0.5)) and not worth_saying(None)
    assert worth_saying(RareTier(Tier.VALUABLE, Confidence.LOW, ()))
    assert not worth_saying(RareTier(Tier.CHECK, Confidence.LOW, ()))
