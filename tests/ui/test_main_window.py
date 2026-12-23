from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FakeEngineStatus, engine
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import QApplication
from test_character import EARTH, HAMMER, CharServices, live, stats
from test_loot import LootServices, card, item, slot
from test_skills import assert_agrees, fixture_page, paired

from poecoach.core.models import LiveState
from poecoach.core.services import MainSkill, PageData, SkillDps, SkillsPage
from poecoach.core.skillspage import SkillRow
from poecoach.ui import ask, loot, progress, skills, tree
from poecoach.ui.app import PoeCoachApp
from poecoach.ui.character import ENGINE_OFF, NOT_SEEN
from poecoach.ui.main_window import MainWindow
from poecoach.ui.theme import load_fonts
from poecoach.ui.tray import STILL_RUNNING


@pytest.fixture
def window(qtbot, services):
    w = MainWindow(services)
    qtbot.addWidget(w)
    return w


def full_state(**kw):
    base = {
        "character": "TestChar",
        "class_": "Lich",
        "level": 45,
        "act": 3,
        "zone": "Aggorat",
        "deaths_session": 2,
        "engine": engine("unknown", None),
    }
    base.update(kw)
    return LiveState(**base)


def test_window_basics(window):
    assert window.windowTitle() == "poe-coach"
    assert (window.width(), window.height()) == (1180, 760)
    assert (window.minimumWidth(), window.minimumHeight()) == (960, 640)
    names = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    pages = ["Character", "Skills", "Tree", "Progress", "Loot", "Ask"]
    assert names == [*pages, "Settings"]
    assert [window.strip.tabs.tabText(i) for i in range(window.strip.tabs.count())] == pages


def test_character_header_renders_live_state(window):
    window.refresh(full_state(stage_label="ACT 3"))
    view = window.character
    assert view.name.text() == "TestChar"
    assert view.sub.text() == "Lich · Level 45"
    assert view.stage.toolTip() == "Act 3 · Aggorat"  # the chip elides; the tooltip is whole
    window.refresh(
        full_state(stage_label="EARLY ENDGAME", class_="Warrior", ascendancy="Titan", level=96)
    )
    assert view.stage.toolTip() == "Early endgame · Aggorat"
    assert view.sub.text() == "Titan · Level 96" and view.sub.toolTip() == "Warrior"


def test_missing_values_are_dropped_or_say_not_seen_yet(window):
    window.refresh(full_state(act=None, zone=None, class_=None, level=None))
    view = window.character
    assert view.stage.isHidden()  # neither stage nor zone
    assert view.sub.text() == NOT_SEEN
    window.refresh(full_state(stage_label="ACT 3", zone=None))
    assert not view.stage.isHidden() and view.stage.toolTip() == "Act 3"  # no dangling dot
    window.refresh(full_state())
    assert view.stage.toolTip() == "Aggorat"


def test_engine_off_message_and_button(window):
    window.refresh(full_state())
    view = window.character
    assert view.stats.msg_title.text() == ENGINE_OFF == "◆ No PoB numbers"
    assert view.stats.msg_title.isVisibleTo(view)
    assert view.stats.engine_button.isVisibleTo(view)
    assert view.stats.engine_button.text() == "Open Engine settings"


def test_engine_off_line_explains_itself_in_a_tooltip(window):
    """simplicity.md row 9: the long sentence moved to the short line's tooltip."""
    window.refresh(full_state())
    assert window.character.stats.msg_title.toolTip().startswith("Exact numbers are off")


def test_engine_on_message(window, services):
    services.engine_status = lambda: FakeEngineStatus("ready", "0.9.1")
    window.refresh(full_state())
    view = window.character
    assert view.stats.msg_title.text() != ENGINE_OFF
    assert not view.stats.engine_button.isVisibleTo(view)


def test_engine_button_jumps_to_engine_settings(window, qtbot):
    window.show()
    window.refresh(full_state())
    window.character.engine_button.click()
    assert window.tabs.currentWidget() is window.settings
    assert window.focusWidget() is window.settings.engine_primary


def test_waiting_empty_state(window):
    window.refresh(LiveState())
    assert window.character.stack.currentIndex() == 1
    assert window.character.empty_title.text() == "Waiting for Path of Exile 2"
    assert window.character.empty_body.text() == (
        "Play a character and poe-coach picks it up from the game log. Nothing to set up."
    )


def test_log_not_found_empty_state(window):
    window.refresh(full_state(), log_found=False)
    assert window.character.empty_title.text() == "Can't find the game log"
    assert window.character.empty_body.text() == (
        "poe-coach looks for Client.txt in your Steam or standalone Path of Exile 2 folder. "
        "Start the game once, or choose the file in Settings."
    )
    window.character.log_button.click()
    assert window.tabs.currentWidget() is window.settings
    assert window.focusWidget() is window.settings.game.log_choose


def test_a_live_event_updates_the_page_and_focus_stays(window, qtbot):
    window.show()
    window.settings.pairs.add_button.setFocus()
    window.refresh(full_state())
    focus = window.focusWidget()
    window.refresh(full_state(zone="Clearfell", deaths_session=3))
    assert window.character.stage.toolTip() == "Clearfell"
    assert window.focusWidget() is focus


def test_close_hides_to_tray_and_hints_once(window, services, qtbot):
    window.show()
    hints = []
    window.first_hidden_to_tray.connect(lambda: hints.append(STILL_RUNNING))
    window.close()
    assert not window.isVisible()
    window.show()
    window.close()
    assert hints == ["poe-coach is still running. Right-click the tray icon to quit."]


@pytest.fixture
def all_ready(monkeypatch):
    monkeypatch.setattr(progress, "READY", True)
    monkeypatch.setattr(loot, "READY", True)


@pytest.fixture
def full(all_ready, window):
    window.show()
    return window


def tab_names(window):
    bar = window.strip.tabs
    return [bar.tabText(i) for i in range(bar.count())]


def test_ready_pages_get_tabs_in_order(full):
    assert tab_names(full) == ["Character", "Skills", "Tree", "Progress", "Loot", "Ask"]
    names = [full.strip.tabs.accessibleTabName(i) for i in range(full.strip.tabs.count())]
    assert names == tab_names(full)


def test_skills_is_on_and_the_next_rail_opens_it(all_ready, qtbot, services):
    window = MainWindow(services)
    qtbot.addWidget(window)
    assert skills.READY and tree.READY
    assert window.tabs.count() == 7  # six pages and Settings
    window.character._go("tab:skills")  # the Next rail opens tabs by name
    assert isinstance(window.tabs.currentWidget(), skills.SkillsPage)


def test_skills_and_tree_come_before_progress(all_ready, qtbot, services):
    window = MainWindow(services)
    qtbot.addWidget(window)
    assert tab_names(window) == ["Character", "Skills", "Tree", "Progress", "Loot", "Ask"]
    services.page = PageData(guide_total=3)
    window.request_page_refresh()
    assert [window.tabs.widget(i).data.guide_total for i in (1, 2)] == [3, 3]
    idle(qtbot, window)


def test_arrow_keys_move_between_tabs(full, qtbot):
    bar = full.strip.tabs
    bar.setFocus()
    qtbot.keyClick(bar, Qt.Key.Key_Right)
    assert full.tabs.currentIndex() == 1
    qtbot.keyClick(bar, Qt.Key.Key_Left)
    assert full.tabs.currentIndex() == 0
    qtbot.keyClick(bar, Qt.Key.Key_Left)
    assert full.tabs.currentIndex() == 5  # wraps over the pages, never into Settings


def test_ctrl_tab_changes_page(full, qtbot):
    full.activateWindow()
    qtbot.waitUntil(full.isActiveWindow)
    ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    seen = []
    for key, mods in (
        (Qt.Key.Key_Tab, ctrl),
        (Qt.Key.Key_Tab, ctrl),
        (Qt.Key.Key_Tab, ctrl),
        (Qt.Key.Key_Backtab, ctrl | shift),  # what Windows sends for Ctrl+Shift+Tab
    ):
        qtbot.keyClick(full.focusWidget() or full, key, mods)
        seen.append(full.tabs.currentIndex())
    assert seen == [1, 2, 3, 2]
    full.show_settings()
    qtbot.keyClick(full.focusWidget() or full, Qt.Key.Key_Tab, ctrl)
    assert full.tabs.currentWidget() is full.character


@pytest.mark.parametrize("native", [True, False])
def test_cog_and_ctrl_comma_open_settings(window, qtbot, native):
    window.strip.set_native(native)
    window.show()
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    cog = window.strip.cog
    assert cog.isVisible() and (cog.width(), cog.height()) == (28, 28)
    assert (cog.accessibleName(), cog.toolTip()) == ("Settings", "Settings (Ctrl+,)")
    if not native:
        assert cog.geometry().right() < window.strip.buttons[0].geometry().left()
    cog.click()
    assert window.tabs.currentWidget() is window.settings
    assert cog.current and window.strip.tabs.off_page
    window.tabs.setCurrentWidget(window.character)
    assert not cog.current and not window.strip.tabs.off_page
    qtbot.keyClick(window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    assert window.tabs.currentWidget() is window.settings


@pytest.fixture
def alone(monkeypatch):
    monkeypatch.setattr(skills, "READY", False)
    monkeypatch.setattr(progress, "READY", False)
    monkeypatch.setattr(loot, "READY", False)
    monkeypatch.setattr(tree, "READY", False)
    monkeypatch.setattr(ask, "READY", False)


@pytest.mark.parametrize("how", ["click", "key"])
def test_the_only_tab_leads_back_from_settings(alone, window, qtbot, how):
    window.show()
    window.show_settings()
    bar = window.strip.tabs
    if how == "click":
        qtbot.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(0).center())
    else:
        qtbot.keyClick(bar, Qt.Key.Key_Right)
    assert window.tabs.currentWidget() is window.character


def test_tab_key_leaves_the_title_strip(window, qtbot):
    window.show()
    window.refresh(full_state())
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    window.strip.tabs.setFocus()
    seen = []
    for _ in range(12):
        window.focusNextPrevChild(True)
        seen.append(window.focusWidget())
    assert window.strip.cog in seen and window.tabs not in seen
    assert any(window.character.isAncestorOf(w) for w in seen)


def test_compact_reaches_the_pages(full):
    assert [full.tabs.widget(i).compact for i in (1, 2)] == [False, False]
    full.resize(960, 640)
    assert [full.tabs.widget(i).compact for i in (1, 2)] == [True, True]
    full.resize(1180, 760)
    assert [full.tabs.widget(i).compact for i in (1, 2)] == [False, False]


# -- the shared page-data job ---------------------------------------------------------------------


def idle(qtbot, window):
    qtbot.waitUntil(lambda: not window._page_running)


def test_refresh_runs_off_the_gui_thread_and_updates_the_pages(full, services, qtbot):
    threads = []
    real = services.refresh_page_data

    def spy():
        threads.append(threading.current_thread())
        return real()

    services.refresh_page_data = spy
    services.fresh = PageData(guide_total=3)
    full.request_page_refresh()
    idle(qtbot, full)
    assert threads and threads[0] is not threading.main_thread()
    assert [full.tabs.widget(i).data.guide_total for i in (1, 2)] == [3, 3]


def test_requests_during_a_run_give_exactly_one_more(window, services, qtbot):
    gate, calls = threading.Event(), []

    def slow():
        calls.append(1)
        gate.wait(5)
        return False

    services.refresh_page_data = slow
    for _ in range(4):
        window.request_page_refresh()
    qtbot.waitUntil(lambda: len(calls) == 1)
    gate.set()
    idle(qtbot, window)
    assert len(calls) == 2


def test_a_pair_switch_drops_the_old_data_at_once(full, services, qtbot):
    services.page = PageData(guide_total=7)
    full.request_page_refresh()
    idle(qtbot, full)
    services.page = PageData()  # the service empties its cache on a switch
    full.request_page_refresh()
    assert full.tabs.widget(1).data == PageData()
    idle(qtbot, full)


def test_a_result_after_shutdown_does_nothing(window, services, qtbot):
    gate, seen = threading.Event(), []

    def slow():
        gate.wait(5)
        services.page = PageData(guide_total=1)
        return True

    services.refresh_page_data = slow
    window.page_data_changed.connect(lambda: seen.append(1))
    window.request_page_refresh()
    seen.clear()
    window.request_page_refresh()  # queued behind the running one
    window.shutdown()
    gate.set()
    assert QThreadPool.globalInstance().waitForDone(5000)
    qtbot.wait(20)
    assert seen == []
    window.request_page_refresh()
    assert QThreadPool.globalInstance().activeThreadCount() == 0


def test_a_page_that_wrote_something_asks_for_a_refresh(full, services, qtbot):
    full.tabs.widget(1).data_stale.emit()
    idle(qtbot, full)
    assert services.page_refreshes == 1


def test_app_refreshes_page_data_on_each_trigger(qtbot, services, win32, hotkeys):
    shell = PoeCoachApp(services, win32=win32, hotkeys=hotkeys, tick_ms=60_000)
    qtbot.addWidget(shell.window)
    qtbot.addWidget(shell.card)

    def runs(action):
        before = services.page_refreshes
        action()
        qtbot.waitUntil(lambda: services.page_refreshes > before)
        idle(qtbot, shell.window)

    runs(shell.start)
    services.changed = True
    runs(shell.tick)
    runs(shell.window.settings.pairs.changed.emit)
    runs(shell.window.character.pairs_changed_here.emit)
    shell.controller._text = "Rarity: Rare"  # the item on the card, for the two buttons
    runs(lambda: shell.controller.equip("Ring 1"))
    runs(lambda: shell.controller.replace_worn("Ring 1"))
    runs(lambda: shell.controller.has_last_card.emit(True))
    shell.window.character.on_clipboard_text = lambda text: True
    runs(lambda: shell.controller.capture_sink("Rarity: Rare"))
    before = services.page_refreshes
    shell.tick()  # nothing changed
    assert services.page_refreshes == before and not shell.window._page_running
    shell.timer.stop()
    shell.tray.hide()


def test_now_tab_shows_the_current_build_and_follows_changes(window):
    from poecoach.core.models import SnapshotRef

    window.refresh(full_state())  # a build is not required
    foot = window.character.stats.foot  # the build source rides in the foot's tooltip
    assert foot.toolTip() == "No build yet. Sync a PoB2 save or paste a PoB code."
    ref = SnapshotRef(source="code", name="Pasted code", level_at=45)
    window.refresh(full_state(gear=ref))
    assert foot.toolTip() == "Pasted code · Level 45 · from a pasted PoB code"
    window.refresh(LiveState(gear=ref))  # also while no character is seen yet
    assert foot.toolTip() == "Pasted code · Level 45 · from a pasted PoB code"
    window.refresh(full_state(gear=SnapshotRef(source="save", name="Witch", level_at=46)))
    assert foot.toolTip() == "Witch · Level 46 · from a PoB2 save"


def test_geometry_is_saved_on_close_and_restored(qtbot, services):
    first = MainWindow(services)
    qtbot.addWidget(first)
    first.show()
    first.resize(1000, 700)
    first.close()
    saved = services.settings["ui.main_geometry"]
    assert isinstance(saved, str) and saved
    second = MainWindow(services)
    qtbot.addWidget(second)
    assert second.height() == 700  # restored, not the 760 default


def test_bad_saved_geometry_keeps_the_default_size(qtbot, services):
    services.settings["ui.main_geometry"] = "not base64 geometry"
    w = MainWindow(services)
    qtbot.addWidget(w)
    assert (w.width(), w.height()) == (1180, 760)


def test_strip_replaces_the_tab_bar_and_syncs_with_the_pages(window):
    assert window.tabs.tabBar().isHidden()
    assert window.menuWidget() is window.strip
    window.show_settings()
    assert window.strip.tabs.off_page
    window.tabs.setCurrentIndex(0)
    assert window.strip.tabs.currentIndex() == 0 and not window.strip.tabs.off_page


def test_native_title_bar_setting_switches_the_strip(window, services):
    assert window.strip.height() == 40  # native frame until S7b
    window.settings.native_check.setChecked(False)
    assert window.strip.height() == 44
    assert services.get_setting("ui.native_title_bar", True) is False
    window.settings.native_check.setChecked(True)
    assert window.strip.height() == 40


@pytest.mark.parametrize("how", ["card", "capture"])
def test_a_gear_write_elsewhere_redraws_loot_though_the_page_data_is_equal(
    qtbot, win32, hotkeys, all_ready, how
):
    services = LootServices(card(candidate_slots=(), slot="Ring 2"))
    shell = PoeCoachApp(services, win32=win32, hotkeys=hotkeys, tick_ms=60_000)
    qtbot.addWidget(shell.window)
    qtbot.addWidget(shell.card)
    shell.window.request_page_refresh()
    idle(qtbot, shell.window)
    page = shell.window.tabs.widget(tab_names(shell.window).index("Loot"))
    assert page.wear.text() == "I'm wearing this"
    services.slots[1] = slot("Ring 2", item("Gale Loop", "Ruby Ring", life=40), "Gale Loop")
    if how == "card":
        shell.controller._text = "Rarity: Rare"  # the item on the card
        shell.controller.equip("Ring 2")
    else:
        shell.window.character.on_clipboard_text = lambda text: True
        shell.controller.capture_sink("Rarity: Rare")
    assert page.wear.text() == "Update Ring 2"
    idle(qtbot, shell.window)
    shell.tray.hide()


@pytest.mark.parametrize("call", ["equip", "replace_worn"])
def test_a_locked_database_is_not_reported_as_saved(qtbot, services, win32, hotkeys, call):
    def locked(*_a, **_kw):
        raise sqlite3.OperationalError("database is locked")

    services.mark_equipped = services.confirm_worn_replacement = locked
    shell = PoeCoachApp(services, win32=win32, hotkeys=hotkeys, tick_ms=60_000)
    qtbot.addWidget(shell.window)
    qtbot.addWidget(shell.card)
    said, wrote = [], []
    shell.controller.tip_requested.connect(said.append)
    shell.controller.worn_changed.connect(lambda: wrote.append(1))
    getattr(shell.controller, call)("Ring 1")
    assert said == ["Not saved, try again"] and wrote == []
    shell.tray.hide()


def _locked(*_a, **_kw):
    raise sqlite3.OperationalError("database is locked")


def test_a_locked_database_still_lets_the_window_close(qtbot, services, caplog):
    window = MainWindow(services)
    qtbot.addWidget(window)
    window.show()
    services.set_setting = _locked
    hints = []
    window.first_hidden_to_tray.connect(lambda: hints.append(1))
    with qtbot.capture_exceptions() as raised:
        window.close()
    assert not raised and not window.isVisible() and hints == [1]
    assert "not saved" in caplog.text


@pytest.mark.parametrize("capturing", [False, True])
def test_a_locked_database_still_lets_the_app_quit(
    qtbot, services, win32, hotkeys, monkeypatch, capturing
):
    quits = []
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: quits.append(1)))
    app = PoeCoachApp(services, win32=win32, hotkeys=hotkeys)
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.window.show()
    if capturing:
        app.window.refresh(LiveState(character="TestChar", level=40, deaths_session=0))
        app.window.character.start_capture()
    services.set_setting = services.capture_end = _locked
    with qtbot.capture_exceptions():
        app.quit()
    assert quits == [1] and services.closed


# -- the Tree tab -----------------------------------------------------------------------------


def the_tree(window):
    return window.tabs.widget(tab_names(window).index("Tree"))


def test_tree_links_to_engine_settings_and_character_links_to_tree(full):
    page = the_tree(full)
    page.open_engine_settings.emit()
    assert full.tabs.currentWidget() is full.settings
    full.character.open_tree.emit()
    assert full.tabs.currentWidget() is page
    assert full.character._can_act("open_tree")


def test_tree_gets_its_data_on_show_and_after_a_pair_switch_off_the_gui_thread(
    full, services, qtbot
):
    engine_calls = []
    for name in ("refresh_page_data", "refresh_build_stats", "check_item", "install_engine"):
        real = getattr(services, name, None)

        def spy(*a, real=real, name=name, **kw):
            engine_calls.append((name, threading.current_thread() is threading.main_thread()))
            return real(*a, **kw) if real else None

        setattr(services, name, spy)
    page = the_tree(full)
    services.page = PageData(skills=None, pair_gen=1)
    assert page.data != services.page  # hidden: nothing drawn or loaded yet
    full.tabs.setCurrentWidget(page)
    assert page.data == services.page
    services.page = PageData(pair_gen=2)
    services.fresh = PageData(pair_gen=2, guide_total=4)
    full.request_page_refresh()
    assert page.data.pair_gen == 2  # the old pair is dropped at once
    idle(qtbot, full)
    assert page.data == services.fresh
    assert engine_calls and not any(on_gui for _name, on_gui in engine_calls)


@pytest.mark.parametrize("native", [True, False])
def test_no_tab_label_is_cut_at_960(full, native):
    full.strip.set_native(native)
    full.resize(960, 640)
    QApplication.processEvents()
    bar = full.strip.tabs
    assert {"Skills", "Tree"} <= set(tab_names(full))
    for i, text in enumerate(tab_names(full)):
        rect = bar.tabRect(i)
        assert rect.width() >= bar.fontMetrics().horizontalAdvance(text), text
        assert bar.rect().contains(rect), text
        origin = bar.mapTo(full, rect.topLeft())
        assert 0 <= origin.x() and origin.x() + rect.width() <= full.width(), text


# -- the Skills tab ---------------------------------------------------------------------------


def the_skills(window):
    return window.tabs.widget(tab_names(window).index("Skills"))


def test_skills_links_to_pairs_in_settings(full, monkeypatch):
    edited = []
    monkeypatch.setattr(full.settings.pairs, "edit", edited.append)
    page = the_skills(full)
    page.open_pairs.emit(None)
    assert full.tabs.currentWidget() is full.settings and not edited
    full.tabs.setCurrentWidget(page)
    page.open_pairs.emit(1)
    assert full.tabs.currentWidget() is full.settings and edited == [1]


def test_skills_asks_for_a_refresh_after_a_write(full, services, qtbot):
    the_skills(full).data_stale.emit()
    idle(qtbot, full)
    assert services.page_refreshes == 1


def test_skills_gets_its_data_on_show_and_after_a_pair_switch(full, services, qtbot):
    page = the_skills(full)
    services.page = PageData(pair_gen=1)
    assert page.data != services.page  # nothing told it yet
    full.tabs.setCurrentWidget(page)
    assert page.data == services.page
    services.page = PageData(pair_gen=2)
    services.fresh = PageData(pair_gen=2, guide_total=4)
    full.request_page_refresh()
    assert page.data.pair_gen == 2  # the old pair is dropped at once
    idle(qtbot, full)
    assert page.data == services.fresh


class MainServices(CharServices):
    """A pick shows in the page data only after refresh_page_data(), as with the real one."""

    def __init__(self) -> None:
        super().__init__()
        self.stats = stats()
        self.page = self._page_for(EARTH)
        self.on_gui: list[tuple[str, bool]] = []

    def _page_for(self, main: SkillDps) -> PageData:
        rows = tuple(SkillRow(s.name, "match", main=s.name == main.name) for s in (EARTH, HAMMER))
        return PageData(
            skills=SkillsPage(rows=rows),
            main_skill=MainSkill("chosen", main, options=(EARTH, HAMMER)),
            pair_gen=self.pair_gen,
        )

    def _seen(self, name: str) -> None:
        self.on_gui.append((name, threading.current_thread() is threading.main_thread()))

    def engine_status(self) -> FakeEngineStatus:
        return FakeEngineStatus("ready", "0.9")

    def set_main_skill(self, picks: tuple, *, pair_gen: int) -> None:
        self._seen("set_main_skill")
        super().set_main_skill(picks, pair_gen=pair_gen)
        self.fresh = self._page_for({(1, 1): EARTH, (2, 1): HAMMER}[picks[0]])

    def refresh_build_stats(self) -> bool:
        self._seen("refresh_build_stats")
        self.stats = stats()
        return True

    def refresh_page_data(self) -> bool:
        self._seen("refresh_page_data")
        return super().refresh_page_data()


@pytest.fixture
def mains(qtbot, all_ready):
    services = MainServices()
    window = MainWindow(services)
    qtbot.addWidget(window)
    window.show()
    window.refresh(live())
    yield window, services
    settle(qtbot, window)


def settle(qtbot, window):
    qtbot.waitUntil(
        lambda: (
            not (window._page_running or window.character._computing or window.character._writing)
        )
    )


def tagged(page) -> str:
    return next(r.data.name for r in page.list.rows if r.isAncestorOf(page.list.tag))


def test_a_main_skill_picked_on_skills_shows_on_character(mains, qtbot):
    window, services = mains
    hero, page = window.character.stats.hero, the_skills(window)
    window.tabs.setCurrentWidget(page)
    assert (hero.line.line.name, tagged(page)) == ("Earthshatter", "Earthshatter")
    page.list.tag.click()
    menu = page.skill_menu
    next(a for a in menu.actions() if a.property("name") == HAMMER.name).trigger()
    menu.close()
    qtbot.waitUntil(lambda: hero.line.line.name == HAMMER.name)
    settle(qtbot, window)
    assert (hero.dps.value, tagged(page)) == ("45,024", HAMMER.name)


def test_a_main_skill_picked_on_character_shows_on_skills(mains, qtbot):
    window, services = mains
    hero, page = window.character.stats.hero, the_skills(window)
    hero.line.click()
    menu = window.character.skill_menu
    menu.picked.emit(((2, 1),))
    menu.close()
    qtbot.waitUntil(lambda: page.data.main_skill.main == HAMMER)
    settle(qtbot, window)
    window.tabs.setCurrentWidget(page)
    assert (hero.line.line.name, tagged(page)) == (HAMMER.name, HAMMER.name)


def test_the_skills_tab_runs_no_engine_call_on_the_gui_thread(mains, qtbot):
    window, services = mains
    page = the_skills(window)
    window.tabs.setCurrentWidget(page)  # first show
    page.list.tag.click()
    menu = page.skill_menu
    next(a for a in menu.actions() if a.property("name") == HAMMER.name).trigger()
    menu.close()
    qtbot.waitUntil(lambda: page.data.main_skill.main == HAMMER)
    settle(qtbot, window)
    services.pair_gen = 2  # a pair switch
    services.page = PageData(pair_gen=2)
    services.fresh = services._page_for(EARTH)
    window.request_page_refresh()
    qtbot.waitUntil(lambda: page.data == services.fresh)
    settle(qtbot, window)
    names = {name for name, _ in services.on_gui}
    assert names == {"set_main_skill", "refresh_build_stats", "refresh_page_data"}
    assert not [name for name, on_gui in services.on_gui if on_gui]


def pictured(qtbot, size):
    """The window on the Skills tab, as the screenshots show it."""
    load_fonts()
    services = MainServices()
    paired(services, fixture_page())
    services.page = replace(
        services.page, main_skill=MainSkill("chosen", EARTH, options=(EARTH, HAMMER))
    )
    window = MainWindow(services)
    qtbot.addWidget(window)
    window.show()
    window.refresh(services.live)
    window.resize(*size)
    page = the_skills(window)
    window.tabs.setCurrentWidget(page)
    settle(qtbot, window)
    QApplication.processEvents()
    assert tagged(page) == "Earthshatter" and not any(r.open for r in page.list.rows)
    return window, page


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_the_pictured_page_agrees_with_itself(qtbot, all_ready, size):
    assert_agrees(pictured(qtbot, size)[1])


@pytest.mark.skipif(not os.environ.get("POECOACH_SHOTS"), reason="set POECOACH_SHOTS=DIR")
@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_skills_window_shots(qtbot, all_ready, size):
    window, page = pictured(qtbot, size)
    out = Path(os.environ["POECOACH_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)

    def shoot(name: str):
        image = window.grab().toImage()
        colours = {
            image.pixel(x, y)
            for x in range(0, image.width(), 4)
            for y in range(0, image.height(), 4)
        }
        assert len(colours) > 20, "blank"
        assert image.save(str(out / name))
        return image

    top = shoot(f"skills-window-{size[0]}x{size[1]}.png")
    bar = page.list.verticalScrollBar()
    assert bar.maximum() > 0 or size != (960, 640), "nothing to scroll"
    if bar.maximum() > 0:
        bar.setValue(bar.maximum())
        QApplication.processEvents()
        assert shoot(f"skills-window-{size[0]}x{size[1]}-scrolled.png") != top
