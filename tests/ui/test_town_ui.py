"""The short questions in town, gems called done, rewards and hints (easier-plan.md, S6), on the
real services: what the player presses in the overlay and on the pages."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FakeHotkeys, FakeWin32  # also sets QT_QPA_PLATFORM=offscreen
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QPushButton

from poecoach.core.guidepanel import PanelUnique, UniqueHint, WeakSlot
from poecoach.core.models import Confidence, PriceBand
from poecoach.core.questions import Question
from poecoach.core.services import PairError, Services
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ui.app import PoeCoachApp
from poecoach.ui.overlay_views import Button, RowItem, StateItem
from poecoach.ui.overlaywindow import Front
from poecoach.ui.uniques import StageUniques

FIX = Path(__file__).parents[1] / "fixtures"
RING = next((FIX / "items").glob("01_*.txt")).read_text(encoding="utf-8")
STAMP = "2026/01/01 09:00:00 1000 3ef23181"
GEMS = "Metadata/Items/Gems/"
GUIDE = {
    "name": "ACT 1 - Test",
    "author": "T",
    "skills": [
        {
            "id": f"{GEMS}SkillGemEssenceDrain",
            "support_skills": [{"id": f"{GEMS}SupportGemConcentratedEffect"}],
        },
        {"id": f"{GEMS}SkillGemFrostBomb"},
    ],
    "inventory_slots": [{"inventory_id": "Boots1", "unique_name": "Beetlebite"}],
}


class Town:
    def __init__(self, app, services, log):
        self.app, self.services, self.log = app, services, log
        self.page = app.window.character
        self.panel = app.overlay.panel
        self.skills = next(p for p in app.window._pages if type(p).__name__ == "SkillsPage")
        self.question = None
        ask = services._question
        services._question = lambda *a: (
            replace(self.question, gen=services.pair_gen) if self.question else ask(*a)
        )

    def settle(self):
        for _ in range(5):
            QThreadPool.globalInstance().waitForDone(5000)
            QApplication.processEvents()

    def go(self, area, name):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(f'{STAMP} [DEBUG Client 111] Generating level 1 area "{area}" with seed 1\n')
            f.write(f"{STAMP} [INFO Client 111] [SCENE] Set Source [{name}]\n")
        self.app.tick()
        self.app._refresh()
        self.app.window.request_page_refresh()
        self.settle()

    def rows(self, kind=RowItem):
        return [i for i in self.panel.body.items() if isinstance(i, kind)]

    def press(self, text):
        """A button of the overlay, by its text."""
        found = [b for i in self.panel.body.items() for b in i.findChildren(Button)]
        next(b for b in found if b.text() == text and not b.isHidden()).click()


@pytest.fixture
def town(qtbot, tmp_path):
    (tmp_path / "bp").mkdir()
    (tmp_path / "bp" / "ACT 1 - Test.build").write_text(json.dumps(GUIDE), encoding="utf-8")
    log = tmp_path / "Client.txt"
    log.write_text(f"{STAMP} [INFO Client 111] : Jane (Lich) is now level 50\n", encoding="utf-8")
    s = Services(
        db_path=tmp_path / "coach.db",
        client_log=log,
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        engine_root=tmp_path / "engine",
        pob_builds=tmp_path / "pob",
    )
    s.create_pair("Jane", activate=True)
    s.paste_pob_code(encode_pob_code((FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")))
    s.set_pair_guide(s.pair_state().pair.id, s.known_guides()[0].choice)
    app = PoeCoachApp(s, win32=FakeWin32(), hotkeys=FakeHotkeys())
    for w in (app.card, app.window, app.overlay):
        qtbot.addWidget(w)
    app.window.resize(1180, 760)
    app.window.show()
    app.overlay._fullscreen = lambda: False
    app.overlay._front = lambda: Front(False, True, None, 1)  # the game
    app.overlay._exists = lambda _hwnd: True
    app.card.show = lambda: None
    app.overlay.open()
    t = Town(app, s, log)
    t.told = []
    app.tray.tell = t.told.append
    app.told.refused.disconnect()
    app.told.refused.connect(t.told.append)
    t.go("G1_town", "Clearfell Encampment")
    yield t
    app.overlay.shutdown()
    QThreadPool.globalInstance().waitForDone(5000)
    s.close()


def _worn(old="Doom Coil"):
    return Question("worn", "Kraken Loop", "Ring 2", 1, old, RING)


def test_the_question_is_asked_on_the_page_and_the_overlay(town):
    assert not town.page.ask.isVisible() and not town.rows(StateItem)[0].spec.other
    town.question = _worn()
    town.go("G1_town", "Clearfell Encampment")
    bar = town.page.ask
    assert bar.isVisible() and bar.title.text() == "Did you put on Kraken Loop?"
    assert bar.line.full_text() == "Right ring, in place of Doom Coil."
    assert (bar.yes.text(), bar.no.text()) == ("Yes", "No") and not bar.later.isVisible()
    assert town.rows(StateItem)[0].spec.headline == bar.title.text()
    for view in ("gear", "skills", "tree"):  # on every tab
        town.panel.show_view(view)
        assert town.rows(StateItem)[0].spec.other == "No"


@pytest.mark.parametrize("where", ["overlay", "page"])
def test_yes_puts_the_item_on(town, where):
    town.question = _worn()
    town.go("G1_town", "Clearfell Encampment")
    assert town.services.worn_match(RING).kind == "new"
    if where == "overlay":
        town.press("Yes")
        assert not any(b.isEnabled() for i in town.rows(StateItem) for b in i.findChildren(Button))
    else:
        town.page.ask.yes.click()
    town.question = None
    town.settle()
    assert town.services.worn_match(RING).slot == "Ring 2" and not town.told
    town.app.tick()
    town.settle()
    assert town.page._views["Ring 2"].name in RING
    assert not town.page.ask.isVisible()
    assert all(b.isEnabled() for i in town.rows() for b in i.findChildren(Button))


def test_no_changes_nothing_and_a_refusal_is_said(town, monkeypatch):
    town.question = _worn(None)
    town.go("G1_town", "Clearfell Encampment")
    assert town.page.ask.line.full_text() == "Right ring."
    town.page.ask.no.click()
    town.settle()
    assert town.services.worn_match(RING).kind == "new"
    assert town.services.get_setting("questions.asked")

    def refuse(*_a, **_k):
        raise PairError("stale_card", "Question was for another pair")

    monkeypatch.setattr(town.services, "answer_question", refuse)
    town.press("Yes")
    town.settle()
    assert town.told == ["Question was for another pair"]
    town.press("Yes")  # the buttons work again
    town.settle()
    assert len(town.told) == 2


def test_a_stage_is_offered_by_name(town):
    town.question = Question("stage", "EARLY ENDGAME", "EARLY ENDGAME", 4, total=6)
    town.go("G1_town", "Clearfell Encampment")
    bar = town.page.ask
    assert bar.title.text() == "Switch to Early endgame?"
    assert bar.line.full_text() == "You have found 4 of its 6 uniques."
    assert (bar.yes.text(), bar.no.text()) == ("Switch", "Not yet")


def test_done_and_undo_in_the_overlay(town):
    assert "Add Concentrated Area" in [r.spec.title for r in town.rows()]
    town.press("Done")
    town.press("Done")  # one press, one gem
    town.settle()
    titles = [r.spec.title for r in town.rows()]
    assert "Concentrated Area added" in titles and "Add Concentrated Area" not in titles
    assert town.services.page_data().skills.added == ("Concentrated Area",)
    town.press("Undo")
    town.settle()
    assert "Add Concentrated Area" in [r.spec.title for r in town.rows()] and not town.told


def test_done_and_undo_on_the_skills_page(town):
    page = town.skills
    town.app.window.tabs.setCurrentWidget(page)
    first, second, *_ = page.changes
    assert first.gem.text() == "Concentrated Area" and first.done_button.isVisible()
    assert not page.added.isVisible()
    first.done_button.click()
    town.settle()
    assert first.gem.text() == "Frost Bomb" and not second.isVisible()
    assert page.added_name.full_text() == "\u2713 Concentrated Area added"
    first.done_button.click()
    town.settle()
    assert page.added_name.full_text() == "\u2713 Frost Bomb and 1 more added"
    page.undo_button.click()
    town.settle()
    assert page.added_name.full_text() == "\u2713 Concentrated Area added"


def test_a_reward_is_shown_in_its_zone(town):
    assert "Beira" not in [r.spec.title for r in town.rows()]
    town.go("G1_2", "Clearfell")
    assert town.rows()[0].spec.title == "Beira"
    town.press("Got it")
    town.settle()
    assert "Beira" not in [r.spec.title for r in town.rows()] and not town.told


def test_a_unique_step_says_what_it_needs_and_opens_the_trade_site(town, monkeypatch):
    opened = []
    monkeypatch.setattr(
        "poecoach.ui.told.QDesktopServices.openUrl", lambda url: opened.append(url.toString())
    )
    town.services.set_price_league("Test League")
    step = town.rows()[0].spec
    assert (step.title, step.sub) == ("Get Beetlebite", "Boots \u00b7 Lv 54")
    town.press("Trade")
    assert len(opened) == 1 and opened[0].startswith("https://www.pathofexile.com/trade2/")
    assert "Beetlebite" in opened[0]


def test_the_questions_can_be_switched_off(town):
    box = town.app.window.settings.game.questions
    assert box.isChecked()
    box.click()
    assert town.services.get_setting("questions.enabled") is False
    assert not town.app.window.settings.game.questions.isChecked()


def test_the_weakest_slot_is_one_line_of_advice(town):
    from poecoach.ui.overlay import _next_advice

    weak = WeakSlot("Boots", "Boots", 12.4, 3.0, ("+150 to maximum Life", "a", "b"))
    base = replace(town.services.page_data().panel, numbers="ready", advice=(), weakest=weak)
    _head, row = _next_advice(base)
    assert (row.title, row.figure) == ("Weakest slot: Boots", "+12% DPS")
    assert "maximum Life" in row.full
    assert _next_advice(replace(base, weakest=None)) == []


def test_the_weakest_slot_is_worked_out_once_a_tick_at_most(town, monkeypatch):
    calls = []
    monkeypatch.setattr(town.services, "weakest_due", lambda: len(calls) < 2)
    monkeypatch.setattr(town.services, "weakest_slot", lambda: calls.append(1))
    town.app.tick()
    town.app.tick()  # the first is still at it
    town.settle()
    assert len(calls) == 1
    town.app.tick()
    town.settle()
    town.app.tick()
    town.settle()
    assert len(calls) == 2


def test_every_unique_says_how_to_get_it(qtbot):
    price = PriceBand(3, 3, "ex", Confidence.HIGH, "poe2scout", "2026-01-01T00:00:00+00:00")
    boss = UniqueHint(54, price, ("The King in the Mists",))
    popup = StageUniques(
        (
            PanelUnique("Beetlebite", "Boots", "ACT 1", 1, False, boss),
            PanelUnique("Thunderstep", "Gloves", "ACT 1", 1, False, UniqueHint(54, gone=True)),
            PanelUnique("Blackheart", "Ring 1", "ACT 1", 1, True, UniqueHint(1)),
        ),
        parent := QPushButton(),
    )
    qtbot.addWidget(parent)
    asked = []
    popup.trade_requested.connect(asked.append)
    said = [w.text() for w in popup.area.widget().children() if hasattr(w, "full_text")]
    assert "Lv 54 \u00b7 ~3 ex" in said and "From The King in the Mists" in said
    assert "Can't be found any more" in said
    (trade,) = popup.findChildren(QPushButton)  # not for one that is worn or gone
    trade.click()
    assert asked == ["Beetlebite"]


def test_the_numbers_are_worked_out_again_after_what_changes_them(town, monkeypatch):
    calls = []
    monkeypatch.setattr(town.page, "recompute", lambda force=False: calls.append(force))
    town.go("G1_2", "Clearfell")
    calls.clear()
    town.press("Got it")
    town.settle()
    assert True in calls
    calls.clear()
    progress = next(p for p in town.app.window._pages if type(p).__name__ == "ProgressPage")
    quest = next(q for q in town.services.quest_rewards() if q.kind == "stat")
    progress._write(quest.key, "not_done", town.services.pair_gen)
    assert True in calls


def test_a_failed_refresh_after_the_write_is_not_called_unsaved(town, monkeypatch):
    def broken():
        raise RuntimeError("no")

    real = town.services.refresh_page_data
    monkeypatch.setattr(town.services, "refresh_page_data", broken)
    town.press("Done")
    town.settle()
    monkeypatch.setattr(town.services, "refresh_page_data", real)
    assert not town.told and town.services._gems_added() == ("Concentrated Area",)


def test_a_double_click_is_one_press(town, qtbot):
    from PySide6.QtCore import Qt

    page = town.skills
    town.app.window.tabs.setCurrentWidget(page)
    qtbot.mouseDClick(page.changes[0].done_button, Qt.MouseButton.LeftButton)
    town.settle()
    done = next(b for i in town.rows() for b in i.findChildren(Button) if b.text() == "Done")
    pressed = []
    done.clicked.connect(lambda: pressed.append(1))
    qtbot.mouseDClick(done, Qt.MouseButton.LeftButton)
    assert not pressed
