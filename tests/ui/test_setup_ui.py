"""Setup on the Character page (docs/design/easier-plan.md, S4), on the real services: only Win32 is
faked, and nothing is downloaded."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FakeHotkeys, FakeWin32  # also sets QT_QPA_PLATFORM=offscreen
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import QApplication, QPushButton

from poecoach.core.models import CaptureSlot
from poecoach.core.services import OwnGems, PairError, PobGem, Services, Setup
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import read_skill_marks
from poecoach.ui.app import NOT_IN_FULLSCREEN, PoeCoachApp
from poecoach.ui.character import FULLSCREEN
from poecoach.ui.overlaywindow import OVERLAY_HOTKEY_ID, Front
from poecoach.ui.setup import ASKS, FROM_GUIDE, YOURS, AskBar, GemsPanel
from poecoach.ui.theme import QSS

FIX = Path(__file__).parents[1] / "fixtures"
GEM = (FIX / "items" / "gem_essence_drain.txt").read_text(encoding="utf-8")
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
STAMP = "2026/01/01 09:00:00 1000 3ef23181 [INFO Client 111] "
GUIDE = {
    "name": "ACT 1 - Test",
    "author": "T",
    "skills": [
        {
            "id": "Metadata/Items/Gems/SkillGemEssenceDrain",
            "support_skills": [{"id": "Metadata/Items/Gems/SupportGemConcentratedEffect"}],
        },
        {"id": "Metadata/Items/Gems/SkillGemContagion"},
    ],
    "inventory_slots": [{"inventory_id": "Ring1", "unique_name": "Blackheart"}],
}


def _item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


class Player:
    """What the player does, and what the page says to it."""

    def __init__(self, qtbot, app, services):
        self.app, self.services = app, services
        self.page = app.window.character
        self.bar = self.page.ask
        self.front = Front(False, True, None, 1)  # the game
        self.fullscreen = False
        self.downloads = 0
        self.hold = False  # the download goes on until it is cancelled
        app.overlay._fullscreen = lambda: self.fullscreen
        services.install_engine = self.install
        app.overlay._front = lambda: self.front
        app.overlay._exists = lambda _hwnd: True
        app.card.show = lambda: None

    def install(self, progress, cancel):
        self.downloads += 1
        progress(1024 * 1024, 5 * 1024 * 1024)
        until = time.monotonic() + 3
        while self.hold and not (cancel.is_set() or time.monotonic() > until):
            time.sleep(0.005)
        return self.services.engine_status()

    def switch_to(self, name: str) -> None:
        with (self.services._buildplanner.parent / "Client.txt").open("a", encoding="utf-8") as f:
            f.write(f"{STAMP}: {name} (Witch) is now level 12\n")
        self.look()
        self.services.create_pair(name, activate=True)
        self.follow_the_guide()

    def engine_is_here(self) -> None:
        status = SimpleNamespace(
            state="ready",
            active_version=None,
            message="",
            download_bytes=1,
            previous_version=None,
            pinned_version="x",
        )
        self.services._engine.status = lambda: status

    def settle(self) -> None:
        for _ in range(4):
            QThreadPool.globalInstance().waitForDone(5000)
            QApplication.processEvents()

    def look(self) -> str:
        self.settle()
        self.app.tick()
        self.app._refresh()
        self.app.window.request_page_refresh()
        self.settle()
        return self.bar.step if self.bar.isVisible() else ""

    def follow_the_guide(self) -> None:
        pair = self.services.pair_state().pair.id
        self.services.set_pair_guide(pair, self.services.known_guides()[0].choice)
        self.page.pairs_changed_here.emit()

    def copy(self, text: str) -> bool:
        return self.app.controller.capture_sink(text)

    def wear_nothing_else(self) -> None:
        while self.page._asks.step == "gear":
            self.bar.nothing.click()


@pytest.fixture
def play(qtbot, tmp_path):
    (tmp_path / "bp").mkdir()
    (tmp_path / "bp" / "ACT 1 - Test.build").write_text(json.dumps(GUIDE), encoding="utf-8")
    log = tmp_path / "Client.txt"
    log.write_text(
        f"{STAMP}: Party (Ranger) is now level 5\n{STAMP}: Jane (Witch) is now level 12\n",
        encoding="utf-8",
    )
    s = Services(
        db_path=tmp_path / "coach.db",
        client_log=log,
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        engine_root=tmp_path / "engine",
        pob_builds=tmp_path / "pob",
    )
    app = PoeCoachApp(s, win32=FakeWin32(), hotkeys=FakeHotkeys())
    for w in (app.card, app.window, app.overlay):
        qtbot.addWidget(w)
    app.overlay.register_hotkey()
    app.window.resize(1180, 760)
    app.window.show()
    p = Player(qtbot, app, s)
    yield p
    app.overlay.shutdown()
    QThreadPool.globalInstance().waitForDone(5000)
    s.close()


def test_two_answers_and_the_guide_says_what_is_next(play):
    """The done mark of S4: the first step shows before the download ends, after at most three
    questions."""
    assert play.look() == "who" and not play.downloads  # nothing is fetched by itself
    jane = next(b for b in play.bar.people if b.property("who") == "Jane")
    assert "Witch 12" in jane.text()
    jane.click()
    assert play.look() == "guide" and play.downloads == 1
    assert play.services.pair_state().pair.character == "Jane"
    play.follow_the_guide()
    play.page.set_download(True, 1024 * 1024, 5 * 1024 * 1024)
    assert play.look() == "gear"
    assert play.bar.next.full_text() == "Next in your guide: Get Blackheart"
    assert play.bar.download.isVisible() and play.bar.size_label.text() == "1.0 of 5.0 MB"
    assert play.page.guide_button.text() and play.page.gems.isVisible()
    assert not play.page.stats.isVisible() and not play.page.rail.isVisible()


def ready_for_gear(play) -> None:
    play.services.create_pair("Jane", activate=True)
    play.follow_the_guide()
    assert play.look() == "gear"


def test_gear_then_gems_then_later_leaves_the_plain_page(play):
    ready_for_gear(play)
    assert play.bar.title.text() == "Copy your main hand weapon"
    assert play.copy(_item("06")) and play.copy(_item("13"))
    assert play.bar.count.text() == "2 of 10" and "Divine Crown" in play.bar.line.full_text()
    assert play.bar.title.text() == "Copy your off hand"
    assert play.page.doll.cells["Weapon 2"].awaiting
    play.wear_nothing_else()
    assert play.look() == "gems"
    assert [r.name for r in play.page.gems.rows] == ["Essence Drain", "Contagion"]
    play.page.gems.rows[1].check.setChecked(False)
    play.bar.gems_button.click()
    assert play.look() == "engine"
    assert play.services.own_gems().mine
    assert [g[0].enabled for g in play.services.own_gems().groups] == [True, False]
    play.bar.later.click()
    assert play.look() == "ready"
    assert "calculator" in play.bar.line.full_text()  # items can't be checked without it
    play.bar.pages["ready"].findChild(QPushButton).click()
    assert play.look() == ""
    assert play.page.stats.isVisible() and play.page.finish_button.text() == "Finish setup"
    # the guide now says what is missing, not just what it lists
    panel = play.services.page_data().panel
    assert [(s.kind, s.name) for s in panel.steps[:2]] == [
        ("get_unique", "Blackheart"),
        ("add_skill", "Contagion"),
    ]
    play.page.finish_button.click()
    assert play.look() == "engine"


def test_a_double_click_answers_one_question(play, qtbot):
    """The second slot would be called empty unseen, and items compared with nothing."""
    left = Qt.MouseButton.LeftButton

    def double_click(button):
        for event in (qtbot.mousePress, qtbot.mouseRelease, qtbot.mouseDClick, qtbot.mouseRelease):
            event(button, left)

    ready_for_gear(play)
    double_click(play.bar.nothing)
    assert play.bar.count.text() == "1 of 10"
    double_click(play.bar.later)
    assert play.look() == "gems"


def test_a_second_ring_of_the_same_kind_is_asked_about(play):
    ready_for_gear(play)
    play.copy(_item("01"))
    assert not play.bar.twin.isVisible()
    play.copy(_item("01"))
    assert play.bar.twin.isVisible() and play.bar.line.full_text().startswith("✕")
    play.bar.twin.click()
    assert play.bar.count.text() == "2 of 10" and not play.bar.twin.isVisible()


def test_the_overlay_shows_what_to_copy_and_goes_with_it(play):
    ready_for_gear(play)
    overlay = play.app.overlay
    assert overlay.isVisible()  # by itself
    assert overlay.panel.head.state[0] == "Your gear: 0 of 10"
    assert not overlay.panel.tab_bar.isVisible()
    play.wear_nothing_else()
    play.look()
    assert "All copied" in overlay.panel.body.view.sections[1].items[0].headline
    play.bar.gems_button.click()
    play.look()
    assert not overlay.isVisible()  # the player hadn't opened it


def test_closed_on_the_overlay_a_copy_no_longer_counts_as_worn(play):
    """Loot copied after that must not become worn gear unseen."""
    ready_for_gear(play)
    play.app.overlay.dismiss()
    assert play.bar.line.full_text() == "Press Ctrl+G in the game to go on."
    assert not play.copy(_item("13"))
    assert play.services.setup_state().got == 0
    play.look()
    assert not play.app.overlay.isVisible()  # it stays closed
    play.app.hotkeys.press(OVERLAY_HOTKEY_ID)
    assert play.app.overlay.isVisible()
    assert play.app.overlay.panel.head.state[0] == "Your gear: 0 of 10"
    assert play.copy(_item("13")) and play.services.setup_state().got == 1


def test_only_gems_are_taken_while_gems_are_asked(play):
    ready_for_gear(play)
    play.wear_nothing_else()
    play.look()
    assert not play.copy(_item("13"))  # an item is checked as always
    assert play.copy(GEM)
    level = play.services.own_gems().groups[0][0].level
    assert play.page.gems.rows[0].level.text() == f"Lv {level}"


def test_a_gem_copied_meanwhile_keeps_the_unsaved_ticks(play):
    ready_for_gear(play)
    play.wear_nothing_else()
    play.look()
    rows = play.page.gems.rows
    rows[1].check.setChecked(False)
    support = rows[0]._supports[0].name
    rows[0]._chips[support].setChecked(False)
    play.copy(GEM)
    drain, contagion = play.page.gems.value()
    assert drain[0].level and not drain[1].enabled and not contagion[0].enabled


def test_nothing_is_taken_after_setup(play):
    ready_for_gear(play)
    for step in ("gear", "gems", "engine"):
        assert play.look() == step
        play.bar.later.click()
    play.look()
    assert not play.copy(_item("13")) and not play.copy(GEM)


def test_once_done_setup_never_comes_back_by_itself(play):
    ready_for_gear(play)
    play.wear_nothing_else()
    play.bar.gems_button.click()
    play.bar.later.click()
    play.bar.pages["ready"].findChild(QPushButton).click()
    play.services.clear_captured("Ring 1")  # a slot is open again
    assert play.look() == "" and play.page.stats.isVisible()
    assert not play.app.overlay.isVisible() and not play.copy(_item("01"))
    play.page.finish_button.click()  # only when the player wants it
    assert play.look() == "gear" and play.copy(_item("01"))


def test_changing_gems_later_can_be_closed_without_saving(play):
    ready_for_gear(play)
    play.wear_nothing_else()
    play.bar.gems_button.click()
    play.engine_is_here()
    play.look()
    assert play.page.gems_button.isVisible() and not play.page.finish_button.isVisible()
    play.page.gems_button.click()
    assert play.bar.isVisible() and play.bar.gems_button.text() == "Save"
    play.page.gems.rows[0].check.setChecked(False)
    play.bar.later.click()
    assert play.page.stats.isVisible()
    assert all(g[0].enabled for g in play.services.own_gems().groups)
    play.page.gems_button.click()
    assert play.page.gems.rows[0].check.isChecked()  # dropped, not kept for later


def test_a_name_can_be_typed(play, qtbot):
    play.look()
    play.bar.name.setText("  Kess ")
    qtbot.keyClick(play.bar.name, Qt.Key.Key_Return)
    assert play.look() == "guide"
    assert play.services.pair_state().pair.character == "Kess"


def test_exclusive_fullscreen_is_said(play):
    play.services.game_display_mode = lambda: "fullscreen"
    play.look()
    assert FULLSCREEN in play.bar.warn.full_text()


def test_a_pob_code_on_the_clipboard_ends_most_of_it(play):
    """Not the calculator: "Ready" without it would be untrue."""

    ready_for_gear(play)
    xml = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
    QApplication.clipboard().setText(encode_pob_code(xml))
    play.page.paste_code.click()
    assert play.look() == "engine"
    play.bar.later.click()
    assert play.look() == "ready" and "calculator" in play.bar.line.full_text()
    assert not play.page.gems_button.isVisible()
    play.bar.pages["ready"].findChild(QPushButton).click()
    assert play.look() == ""
    play.page.finish_button.click()  # with a PoB build, too, it opens again
    assert play.look() == "engine"


def test_a_wrong_clipboard_is_said_on_the_bar(play):
    ready_for_gear(play)
    QApplication.clipboard().setText("hello")
    play.page.paste_code.click()
    play.settle()
    assert play.bar.line.full_text().startswith("✕") and play.bar.step == "gear"


def test_a_failed_download_can_be_tried_again(play):
    ready_for_gear(play)
    play.bar.later.click()
    play.bar.later.click()
    play.page.set_download(True, 0, 0)
    assert play.bar.step == "engine" and not play.bar.engine_button.isVisible()
    play.page.set_download(False)
    play.page.download_failed("No connection.")
    assert play.bar.engine_button.isVisible()
    assert play.bar.line.full_text() == "✕ No connection."


def test_no_log_yet_is_looked_for_beside_the_running_game(play, monkeypatch):
    asked = []
    monkeypatch.setattr(play.app, "_log_found", lambda: False)
    monkeypatch.setattr(play.services, "find_client_log", asked.append)
    play.app.tick()
    play.settle()
    assert asked == []  # another program is in front
    play.app._win32.exe = r"D:\Games\PoE2\PathOfExileSteam.exe"
    play.app.tick()
    play.settle()
    assert asked == [Path(play.app._win32.exe)]


# -- another character in the middle of it ---------------------------------------------------------


def test_unsaved_gems_never_go_to_another_character(play):
    ready_for_gear(play)
    play.page.gems.rows[1].check.setChecked(False)
    play.page.gems._add(SKILLS[0])
    play.switch_to("Kess")
    play.look()
    assert [(g[0].name, g[0].enabled) for g in play.page.gems.value()] == [
        ("Essence Drain", True),
        ("Contagion", True),
    ]


def test_a_second_ring_is_never_saved_for_another_character(play):
    ready_for_gear(play)
    play.copy(_item("01"))
    play.copy(_item("01"))
    play.switch_to("Kess")
    play.look()
    assert play.bar.step == "gear" and not play.bar.twin.isVisible()
    assert not play.bar.line.full_text().startswith("✕") and not play.page._walk.note
    play.bar.twin.click()  # a click that was already on its way
    assert play.services.setup_state().got == 0


def test_typed_numbers_are_dropped_for_another_character(play):
    ready_for_gear(play)
    for field in play.bar.fields.values():
        field.setText("50")
    play.switch_to("Kess")
    play.look()
    assert [f.text() for f in play.bar.fields.values()] == ["", "", ""]


def test_a_remade_character_starts_with_no_ticks_of_the_old_one(play):
    ready_for_gear(play)
    play.page.gems.rows[0].check.setChecked(False)
    state = play.page._pair_state
    play.page._pair_state = SimpleNamespace(status="ok", remade=True, pair=state.pair)
    play.page._sync_setup()
    play.page._pair_state = state
    play.page._sync_setup()
    assert play.page.gems.rows[0].check.isChecked()


def test_a_name_clicked_twice_is_followed_once(play):
    play.look()
    jane = next(b for b in play.bar.people if b.property("who") == "Jane")
    jane.click()
    jane.click()
    play.settle()
    jane.click()  # the page may not know yet
    play.settle()
    assert [p.character for p in play.services.list_pairs()] == ["Jane"]


# -- what the player can't see must not count -----------------------------------------------------


@pytest.mark.parametrize("how", ["another tab", "closed to the tray"])
def test_with_the_page_hidden_the_overlay_keeps_its_word(play, how):
    ready_for_gear(play)
    if how == "another tab":
        play.app.window.tabs.setCurrentIndex(1)
    else:
        play.app.window.hide()
    assert play.look() == "" and play.app.overlay.isVisible()
    assert play.copy(_item("13")) and play.services.setup_state().got == 1
    assert "Divine Crown" in play.app.overlay.panel.body.view.sections[1].items[0].extra


def test_in_exclusive_fullscreen_nothing_counts_as_worn(play):
    ready_for_gear(play)
    play.fullscreen = True  # changed since the last look
    assert not play.copy(_item("13")) and play.services.setup_state().got == 0
    assert play.bar.line.full_text() == NOT_IN_FULLSCREEN
    play.app.tick()
    assert not play.app.overlay.isVisible()
    play.front = Front(True, False)  # the player reads that in poe-coach
    play.look()
    assert play.bar.line.full_text() == NOT_IN_FULLSCREEN
    play.fullscreen, play.front = False, Front(False, True, None, 1)
    play.look()
    assert play.app.overlay.isVisible() and play.copy(_item("13"))


def test_a_closed_list_stays_closed_after_a_gap(play):
    ready_for_gear(play)
    play.app.overlay.dismiss()
    state = play.page._pair_state  # another character shows for a moment
    play.page._pair_state = SimpleNamespace(status="other_character", remade=False, pair=state.pair)
    play.page._sync_setup()
    play.page._pair_state = state
    play.page._sync_setup()
    assert not play.app.overlay.isVisible() and not play.copy(_item("13"))
    play.bar.later.click()
    play.look()
    play.page.finish_setup()  # asked for by the player: it opens again
    play.look()
    assert play.bar.step == "gear" and play.app.overlay.isVisible()


# -- the calculator -------------------------------------------------------------------------------


def test_a_cancelled_download_does_not_start_again(play):
    play.hold = True
    play.look()
    next(b for b in play.bar.people if b.property("who") == "Jane").click()
    QThreadPool.globalInstance().waitForDone(200)
    QApplication.processEvents()
    play.app.window.settings.engine_cancel.click()
    play.follow_the_guide()
    assert play.look() == "gear" and play.downloads == 1
    play.wear_nothing_else()
    play.bar.gems_button.click()
    assert play.look() == "engine" and play.downloads == 1
    assert play.services.get_setting("setup.engine_asked")  # nor after a restart
    play.bar.engine_button.click()  # only when the player wants it
    play.look()
    assert play.downloads == 2


def test_when_the_numbers_fail_it_says_so_and_can_try_again(play, monkeypatch):
    play.engine_is_here()
    own = SimpleNamespace(assumed=SimpleNamespace(attributes=2), spec=SimpleNamespace(nodes=()))
    monkeypatch.setattr(play.services, "_own_build", lambda: own)
    tries = []

    def fail():
        tries.append(1)
        play.services._stats_error = "Path of Building stopped."
        return True

    monkeypatch.setattr(play.services, "refresh_build_stats", fail)
    ready_for_gear(play)
    play.copy(_item("13"))
    play.wear_nothing_else()
    play.look()
    play.bar.gems_button.click()
    assert play.look() == "attributes"
    assert play.bar.line.full_text() == "Path of Building stopped."
    retry = play.bar._retry["attributes"]
    assert retry.isVisible() and not play.bar.done.isVisible()
    before = len(tries)
    retry.click()
    play.settle()
    assert len(tries) == before + 1


class Calculator:
    """Path of Building with one answer for every build."""

    def skills(self):
        marks = read_skill_marks(JANE)
        group = marks.main_group
        row = {"group": group, "saved": group, "index": marks.active[group - 1]}
        return {"skills": [row | {"id": "M", "name": "M", "value": 1.0}], "enemy": None}

    def load(self, _xml):
        side = {"Life": 1240, "EnergyShield": 310, "FireResist": 75, "ChaosResist": -20}
        return side | {"TotalEHP": 1.0, "dps": 1.0, "legacy_tree": 0, "showAverage": 0}

    def close(self):
        pass


def test_setup_ends_with_the_numbers_the_game_should_show(play):
    s = play.services
    play.engine_is_here()
    s._client = Calculator()
    ready_for_gear(play)
    s.paste_pob_code(encode_pob_code(JANE))
    play.page.pairs_changed_here.emit()
    assert play.look() == "check"
    shown = {key: label.text() for key, label in play.bar.figures.items()}
    assert shown["life"] == "1,240" and shown["fire"] == "75%" and shown["chaos"] == "\u221220%"
    play.bar.differ.click()
    dialog = play.page._calibrate
    assert dialog.isVisible() and dialog.edits["life"].text() == "1240"
    assert play.look() == "check"  # nothing was said yet
    dialog.close()
    s.set_quest("questAct 1ClearfellBeira", "done")  # the build moved, and the page wasn't told
    play.bar.same.click()
    assert "changed" in play.bar.line.full_text() and s.last_calibration() is None
    play.settle()  # it worked them out anew
    play.bar.same.click()
    assert play.look() == "ready" and s.last_calibration().ok
    play.bar.pages["ready"].findChild(QPushButton).click()
    assert play.look() == "" and not play.page.finish_button.isVisible()


def test_a_late_result_while_quitting_asks_nothing(play):
    ready_for_gear(play)
    play.app.window.shutdown()
    play.services.close()
    play.page._sync_setup()  # as a finished job does: no error from the closed database


# -- the bar and the gems panel alone -------------------------------------------------------------


@pytest.fixture
def ask(qtbot):
    b = AskBar()
    qtbot.addWidget(b)
    b.resize(944, 88)
    b.answers = []
    b.answered.connect(lambda *a: b.answers.append(a))
    return b


def test_the_three_numbers_need_all_three(ask, qtbot):
    ask.ask("attributes", Setup("attributes"))
    fields = list(ask.fields.values())
    for f, text in zip(fields[:2], ("109", "63"), strict=True):
        qtbot.keyClicks(f, text)
    assert not ask.done.isEnabled()
    qtbot.keyClicks(fields[2], "7x")
    assert ask.done.isEnabled()
    qtbot.keyClick(fields[2], Qt.Key.Key_Return)
    assert ask.answers == [("attributes", {"str": 109.0, "dex": 63.0, "int": 7.0})]
    ask.ask("attributes", Setup("attributes"), busy=True)  # the numbers aren't in
    assert not ask.done.isEnabled()


def test_what_was_said_stays_until_the_next_question(ask):
    ask.ask("gems", Setup("gems"))
    ask.say("Got it.")
    ask.ask("gems", Setup("gems"))  # the once-a-second look
    assert ask.line.full_text() == "Got it."
    ask.ask("engine", Setup("engine"))
    assert ask.line.full_text() == ASKS["engine"][1]


def test_the_keyboard_goes_on_with_the_next_question(ask):
    ask.show()
    ask.ask("gems", Setup("gems"))
    ask.gems_button.setFocus()
    ask.ask("engine", Setup("engine"))
    assert ask.window().focusWidget() is ask.engine_button


def test_a_slot_is_named_in_plain_words(ask):
    slots = (CaptureSlot("Ring 1", "Ring 1", "captured"), CaptureSlot("Ring 2", "Ring 2", "needed"))
    ask.ask("gear", Setup("gear", slots=slots))
    assert ask.title.text() == "Copy your right ring" and ask.count.text() == "1 of 2"


SUPPORTS = [PobGem(n, n, 1, True, 0) for n in ("Rapid Attacks I", "Heft", "Tireless")]
SKILLS = [PobGem(n, n, None, True, 0) for n in ("Parry", "Shroud")]


@pytest.fixture
def gems(qtbot):
    p = GemsPanel(lambda support: SUPPORTS if support else SKILLS)
    p.setStyleSheet(QSS)  # it has a say in the widths
    qtbot.addWidget(p)
    p.resize(340, 500)
    p.show()
    p.load(OwnGems(((SKILLS[0], SUPPORTS[0]),), False, 9))
    return p


def test_a_level_follows_the_character_until_it_is_changed(gems):
    row = gems.rows[0]
    assert row.level.text() == "Lv 9" and gems.value()[0][0].level is None
    row.lower.click()
    assert gems.value()[0][0].level == 8
    row.higher.click()
    assert gems.value()[0][0].level is None  # back to "as high as you can use"
    for _ in range(30):
        row.lower.click()
    assert gems.value()[0][0].level == 1 and not row.lower.isEnabled()


def test_skills_and_supports_are_added_by_name(gems, qtbot):
    assert gems.head.aside.full_text() == FROM_GUIDE
    gems.add_skill.setFocus()
    qtbot.keyClicks(gems.add_skill, "shr")
    qtbot.keyClick(gems.add_skill, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: len(gems.rows) == 2)
    row = gems.rows[1]
    assert row.name == "Shroud"
    row.more.click()
    assert row.find.isVisible() and not row.more.isVisible()
    qtbot.keyClicks(row.find, "heft")
    qtbot.keyClick(row.find, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: [g.name for g in row.value()] == ["Shroud", "Heft"])
    assert row.more.isVisible() and gems.dirty


def test_an_added_gem_that_is_there_is_ticked_not_doubled(gems):
    gems.rows[0].check.setChecked(False)
    gems._add(SKILLS[0])
    gems.rows[0]._chips["Rapid Attacks I"].setChecked(False)
    gems.rows[0]._add(SUPPORTS[0])
    assert gems.value() == ((SKILLS[0], SUPPORTS[0]),)


def test_another_stage_keeps_what_the_player_changed(gems):
    """Other supports for a skill say nothing about whether it is there."""
    parry, shroud = SKILLS
    gems.load(OwnGems(((parry, SUPPORTS[0]), (shroud,)), False, 9))
    gems.rows[0].check.setChecked(False)
    gems.load(OwnGems(((parry, SUPPORTS[1]),), False, 9))
    assert [[(g.name, g.enabled) for g in group] for group in gems.value()] == [
        [("Parry", False), ("Heft", True)]  # Shroud went with the old stage
    ]


def test_the_players_own_gems_say_so(gems):
    gems.load(OwnGems(((SKILLS[0],),), True, 9))
    assert gems.head.aside.full_text() == YOURS
    assert [g.name for g in gems.value()[0]] == ["Parry"]


def test_a_chip_shows_its_whole_name_and_keeps_its_width_when_struck_out(gems):
    chip = gems.rows[0]._chips["Rapid Attacks I"]
    width = chip.width()
    assert width >= chip.fontMetrics().horizontalAdvance(chip.text()) + 14
    chip.setChecked(False)
    gems.rows[0].chips.place()
    assert chip.width() == width and chip.font().strikeOut()


def test_a_refused_answer_is_said(play, monkeypatch):
    ready_for_gear(play)

    def refuse(*_a, **_k):
        raise PairError("stale_card", "Page was for another pair")

    monkeypatch.setattr(play.services, "nothing_worn", refuse)
    play.bar.nothing.click()
    assert play.bar.line.full_text() == "✕ Page was for another pair"
