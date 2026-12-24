from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import FakeEngineStatus, FakeServices, make_pair
from PySide6.QtCore import QPoint, Qt, QThreadPool
from PySide6.QtGui import QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea
from shiboken6 import isValid
from words import visible_words

from poecoach.core.models import (
    BuildStats,
    CalCause,
    CalibrationResult,
    CalRow,
    CaptureResult,
    GuideTarget,
    GuideView,
    LiveState,
    QuestRow,
    SlotView,
    SnapshotRef,
    StageView,
)
from poecoach.core.services import (
    MainSkill,
    NextStep,
    PageData,
    PairError,
    PairState,
    SkillDps,
)
from poecoach.ui.calibrate import CalibrateDialog
from poecoach.ui.capture import banner_text
from poecoach.ui.character import (
    ENGINE_OFF,
    ENGINE_OFF_TIP,
    MAIN_SLOTS,
    NO_GEAR,
    NO_LOG,
    NUDGE,
    WAITING,
    CharacterView,
    marker_for,
)
from poecoach.ui.quests import QuestsDialog
from poecoach.ui.theme import ERROR_TEXT, QSS, TEXT, load_fonts
from poecoach.ui.widgets import DASH

LABELS = {
    "Weapon 1": "Weapon set 1: main hand",
    "Weapon 2": "Weapon set 1: off hand",
    "Body Armour": "Body Armour",
}


class CharServices(FakeServices):
    def __init__(self) -> None:
        super().__init__()
        self.slots: dict[str, SlotView] = {s: SlotView(s, LABELS.get(s, s)) for s in MAIN_SLOTS}
        self.stats: BuildStats | None = None
        self.stats_error: str | None = None
        self.refreshed = 0
        self.captured: list[tuple[str, str | None]] = []
        self.skipped: list[str] = []
        self.due = False
        self.nudged = 0
        self.quests: tuple[QuestRow, ...] = ()
        self.quest_calls: list[tuple[str, str]] = []
        self.calibration: CalibrationResult | None = None
        self.refuse = ""
        self.pair_gen = 1
        self.picks: list[tuple] = []

    def set_main_skill(self, picks: tuple, *, pair_gen: int) -> None:
        if pair_gen != self.pair_gen:
            raise PairError("stale_card", "Skill was for another pair")
        self.picks.append((picks, pair_gen))
        self.stats = None  # as services does: the old numbers are dropped

    def character_slots(self) -> list[SlotView]:
        return list(self.slots.values())

    def build_stats(self) -> BuildStats | None:
        return self.stats

    def build_stats_error(self) -> str | None:
        return self.stats_error

    def refresh_build_stats(self) -> bool:
        self.refreshed += 1
        return True

    def calibration_due(self) -> bool:
        return self.due

    def mark_calibration_nudged(self) -> None:
        self.nudged += 1

    def capture_skip(self, slot: str) -> None:
        self.skipped.append(slot)

    def nothing_worn(self, slot: str, pair_gen: int | None = None) -> None:
        self.empty = [*getattr(self, "empty", ()), slot]

    def capture_item(
        self,
        text: str,
        slot: str | None = None,
        pair_id: int | None = None,
        pair_gen: int | None = None,
    ) -> CaptureResult:
        active = self.state.pair.id if self.state.pair else None
        if (pair_id is not None and pair_id != active) or (
            pair_gen is not None and pair_gen != self.pair_gen
        ):
            raise PairError("stale_card", "Gear was for another pair")
        self.captured.append((text, slot))
        if self.refuse:
            return CaptureResult(ok=False, slot=slot, reason_code="wrong_slot", message=self.refuse)
        old = self.slots[slot or "Helmet"]
        self.slots[old.slot] = SlotView(
            old.slot, old.label, name=text, rarity="Rare", item_text=text, source="captured"
        )
        return CaptureResult(ok=True, slot=slot, reason_code="captured", message="Captured.")

    def clear_captured(self, slot: str, pair_gen: int | None = None) -> None:
        if pair_gen is not None and pair_gen != self.pair_gen:
            raise PairError("stale_card", "Page was for another pair")
        old = self.slots[slot]
        self.slots[slot] = SlotView(slot, old.label)

    def quest_rewards(self) -> tuple[QuestRow, ...]:
        return self.quests

    def set_quest(self, key: str, value: str, pair_gen: int | None = None) -> None:
        if pair_gen is not None and pair_gen != self.pair_gen:
            raise PairError("stale_card", "Answer was for another pair")
        self.quest_calls.append((key, value))

    def calibration_fields(self) -> tuple[str, ...]:
        return ("life", "es", "fire")

    def panel_numbers(self) -> dict[str, float]:
        return {"life": 1212, "es": 40, "fire": -10} if self.stats else {}

    def calibrate(self, readings: dict[str, float]) -> CalibrationResult:
        assert self.calibration is not None
        return self.calibration


def live(**kw: Any) -> LiveState:
    base: dict[str, Any] = {
        "character": "TestChar",
        "class_": "Lich",
        "level": 45,
        "act": 3,
        "zone": "Aggorat",
        "gear": SnapshotRef(source="save", name="Lich build", level_at=45),
    }
    base.update(kw)
    return LiveState(**base)


def stats(**kw: Any) -> BuildStats:
    base: dict[str, Any] = {
        "life": 1200,
        "es": 300,
        "mana": 400,
        "spirit": 100,
        "ehp": 5100.0,
        "dps": 82000.0,
        "dps_label": "Hit DPS",
        "str_": 90,
        "dex": 60,
        "int_": 120,
        "res": {"fire": 75.0, "cold": 40.0, "lightning": 75.0, "chaos": -10.0},
        "res_missing": {"cold": 35.0},
        "res_penalty": -20,
        "engine_version": "0.9",
        "tree_version": "0.4",
    }
    base.update(kw)
    return BuildStats(**base)


@pytest.fixture
def svc() -> CharServices:
    return CharServices()


@pytest.fixture
def view(qtbot, svc) -> CharacterView:
    v = CharacterView(svc)
    qtbot.addWidget(v)
    v.resize(1180, 700)
    v.show()
    return v


def ready(view: CharacterView) -> None:
    view.set_engine(FakeEngineStatus(state="ready", active_version="0.9"))


def test_empty_states_use_the_spec_strings(view):
    view.update_state(None, log_found=False)
    assert (view.empty_title.text(), view.empty_body.text()) == NO_LOG
    assert view.stack.currentIndex() == 1
    view.update_state(LiveState(), log_found=True)
    assert (view.empty_title.text(), view.empty_body.text()) == WAITING
    assert WAITING[0] == "Waiting for Path of Exile 2"


def test_no_gear_card_has_its_actions(view):
    view.update_state(live(gear=None))
    assert view.no_gear.isVisibleTo(view)
    assert (view.no_gear_title.text(), view.no_gear_body.text()) == NO_GEAR
    opened = []
    view.open_pairs.connect(lambda _id: opened.append(1))
    view.open_build_button.click()
    view.paste_button.click()
    assert opened == [1, 1]


def test_cells_carry_a_screen_reader_name_and_no_words(view, svc):
    svc.slots["Helmet"] = SlotView(
        "Helmet", "Helmet", name="Grim Visor", rarity="Rare", source="captured"
    )
    view.update_state(live())
    cell = view.doll.cells["Helmet"]
    assert "Grim Visor" in cell.accessibleName() and "rare" in cell.accessibleName().lower()
    assert view.doll.cells["Belt"].accessibleName() == "Belt: empty"  # a build is loaded
    assert not [w for w in cell.findChildren(QLabel)]  # no item name on the doll at rest


def test_a_slot_known_to_be_empty_does_not_read_as_unknown(view, svc):
    view.update_state(live())  # a build is loaded: PoB has no item for Belt
    belt = view.doll.cells["Belt"]
    assert belt.view.source == "pob" and belt.view.name is None
    assert not belt.unknown
    view.update_state(live(gear=None))
    assert view.doll.cells["Belt"].unknown


def test_selecting_a_slot_shows_its_item_text(view, svc):
    svc.slots["Helmet"] = SlotView(
        "Helmet", "Helmet", name="Grim Visor", item_text="Rarity: Rare\nGrim Visor", source="pob"
    )
    view.update_state(live())
    view.doll.cells["Helmet"].click()
    assert view.tip.pinned is view.doll.cells["Helmet"]
    assert view.tip.name.full_text() == "Grim Visor"
    view.tip.game_button.click()
    assert "Grim Visor" in view.tip.well.toPlainText()
    assert view.tip.meta.toolTip() == "From PoB"


def test_an_updated_engine_gives_new_numbers(qtbot, view, svc, monkeypatch):
    asked = []
    monkeypatch.setattr(svc, "refresh_build_stats", lambda: asked.append(1), raising=False)
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: len(asked) == 1 and not view._computing)
    ready(view)  # the same engine, as on every refresh
    assert not view._computing
    view.set_engine(FakeEngineStatus(state="ready", active_version="1.0"))
    qtbot.waitUntil(lambda: len(asked) == 2)


def test_engine_off_is_one_line_with_settings_and_keeps_the_gear(view):
    view.update_state(live())
    view.set_engine(FakeEngineStatus(state="not_installed"))
    assert view.stats.msg_title.text() == ENGINE_OFF
    assert not view.stats.ledger.nums.isVisibleTo(view)
    assert view.doll.isVisibleTo(view)
    asked = []
    view.open_engine_settings.connect(lambda: asked.append(1))
    view.engine_button.click()
    assert asked == [1]


def test_numbers_come_from_a_worker_and_show_gaps_only_under_cap(view, svc, qtbot):
    svc.stats = stats()
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed == 1 and not view._computing)
    s = view.stats
    assert s.ledger.nums.isVisibleTo(view)
    assert s.hero.dps.value == "82,000" and s.hero.dps.label == "Hit DPS"
    assert s.pools.cells["life"].value == "1,200"
    cold = s.ledger.table.rows["cold"]
    assert cold.value == "40%" and "35" in cold.accessibleName()
    assert s.line.text().startswith("PoB")
    assert "Path of Building 0.9" in s.line.toolTip()


def test_an_old_tree_is_said_in_the_foot(view, svc, qtbot):
    svc.stats = stats(legacy_tree=True)
    view.update_state(live(act=None))
    ready(view)
    qtbot.waitUntil(lambda: not view._computing and svc.refreshed == 1)
    assert view.stats.line.text() == "! Old 0.5 tree"


def test_numbers_are_only_recomputed_when_inputs_change(view, svc, qtbot):
    svc.stats = stats()
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed == 1 and not view._computing)
    for _ in range(3):
        view.update_state(live())  # the 1 s tick: nothing changed
    assert svc.refreshed == 1
    view.update_state(live(level=46))
    qtbot.waitUntil(lambda: svc.refreshed == 2)


def test_engine_error_reads_in_words_with_try_again(view, svc, qtbot):
    svc.stats_error = "The engine stopped."
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: not view._computing and svc.refreshed == 1)
    assert view.stats.msg_body.text() == "The engine stopped."
    assert view.stats.retry_button.isVisibleTo(view.stats)
    view.stats.retry_button.click()
    qtbot.waitUntil(lambda: svc.refreshed == 2)


def test_levels_behind_appears_in_the_foot_at_three(view):
    view.update_state(live(level=48))
    assert view.stats.line.text() == "! 3 levels behind"
    assert view.stats.foot_sync.isVisibleTo(view)
    view.update_state(live(level=47))
    assert "behind" not in view.stats.line.text()
    assert not view.stats.foot_sync.isVisibleTo(view)


def test_sync_now_runs_off_thread_and_reports(view, svc, qtbot):
    svc.sync_result = "updated"
    view.update_state(live(level=48))
    view.stats.foot_sync.click()
    qtbot.waitUntil(lambda: view.stats.foot_sync.isEnabled())
    assert view.stats.line.text() == "✓ Synced"


def test_calibration_offer_is_marked_once_when_shown(view, svc, qtbot):
    svc.stats, svc.due = stats(), True
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed == 1 and not view._computing)
    assert view.stats.compare_button.toolTip() == NUDGE
    view.render_stats()
    view.render_stats()
    assert svc.nudged == 1


# -- capture mode ---------------------------------------------------------------------------


def test_capture_walks_ten_slots(view, svc, qtbot):
    view.update_state(live())
    view.start_capture()
    assert svc.settings["capture.active"] is True
    assert view.banner.isVisibleTo(view)
    assert view.banner.hasFocus()
    order = list(MAIN_SLOTS)
    for i, slot in enumerate(order):
        label = svc.slots[slot].label
        assert view.banner.text.full_text() == banner_text(label)
        assert view.banner.progress.text() == f"{i + 1} of 10"
        cell = next(c for c in view.doll.cells.values() if c.slot == slot)
        assert cell.awaiting
        assert view.on_clipboard_text(f"Item {slot}") is True
    assert svc.captured == [(f"Item {s}", s) for s in order]
    assert not view.banner.isVisibleTo(view)
    assert view.announce.text() == "10 of 10 slots captured. Numbers updated."
    assert svc.settings["capture.active"] is False
    assert not view.capturing


def test_banner_names_the_slot_exactly(view, svc):
    assert banner_text("Helmet") == "Hover Helmet in game, press Ctrl+C"
    assert banner_text("Ring 1") == "Hover Ring 1 (left) in game, press Ctrl+C"
    assert banner_text("Ring 2") == "Hover Ring 2 (right) in game, press Ctrl+C"
    assert banner_text("Weapon set 1: off hand") == "Hover off hand (set 1) in game, press Ctrl+C"


def test_each_copy_is_announced_and_moves_on(view, svc):
    view.update_state(live())
    view.start_capture("Helmet")
    assert view.banner.progress.text() == ""  # one slot: no "1 of 1"
    view.on_clipboard_text("Grim Visor")
    assert view.announce.text() == "Helmet captured: Grim Visor"
    assert not view.capturing


def test_capture_current_cell_waits_with_a_word_and_the_others_do_not(view, svc):
    view.update_state(live())
    view.start_capture("Helmet")
    helmet, belt = view.doll.cells["Helmet"], view.doll.cells["Belt"]
    assert helmet.awaiting and not belt.awaiting  # painted as a dashed ember frame + "Copy now"
    view.end_capture()
    assert not helmet.awaiting


def test_wrong_item_stays_on_the_slot_and_says_why(view, svc):
    view.update_state(live())
    view.start_capture("Helmet")
    svc.refuse = "That's a ring. Copy your Helmet."
    view.on_clipboard_text("Ring text")
    assert view.banner.note.text() == "✕ That's a ring. Copy your Helmet."
    assert view.capturing


def test_skip_slot_moves_on_and_done_ends(view, svc):
    view.update_state(live())
    view.start_capture()
    view.banner.skip.click()
    assert svc.skipped == ["Weapon 1"]
    assert view.banner.text.full_text() == banner_text("Weapon set 1: off hand")
    view.banner.done.click()
    assert not view.capturing
    assert svc.settings["capture.active"] is False


def test_nothing_there_is_offered_without_a_pob_build(view, svc):
    from conftest import source

    svc.state = PairState("ok", make_pair(1, build=source(label="Lich build")), None, ())
    view.update_state(live())
    view.reload_pairs()
    view.start_capture()
    assert view.banner.empty.isHidden()  # the PoB build says what is empty
    view.end_capture()
    for build in (source("planner"), None):  # a .build file says nothing about gear
        svc.state = PairState("ok", make_pair(1, build=build), None, ())
        view.reload_pairs()
        view.start_capture()
        assert not view.banner.empty.isHidden()
    view.banner.empty.click()
    assert svc.empty == ["Weapon 1"]
    assert view.banner.text.full_text() == banner_text("Weapon set 1: off hand")


def test_escape_ends_capture_from_the_banner(view, svc, qtbot):
    view.update_state(live())
    view.start_capture()
    qtbot.keyClick(view.banner, Qt.Key.Key_Escape)
    assert not view.capturing
    assert not view.banner.isVisibleTo(view)


def test_clipboard_is_ignored_outside_capture_mode(view):
    view.update_state(live())
    assert view.on_clipboard_text("anything") is False


def test_gear_buttons_start_capture(view, svc):
    view.update_state(live())
    view.copy_gear.click()
    assert view.capturing
    view.end_capture()
    view.doll.cells["Helmet"].click()
    view.tip.copy_button.click()
    assert view.banner.text.full_text() == banner_text("Helmet")


def test_clear_captured_from_the_pinned_tip(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view.update_state(live())
    view.doll.cells["Helmet"].click()
    view.tip.clear_button.click()
    assert svc.slots["Helmet"].name is None
    assert not view.doll.cells["Helmet"].known


# -- Compare with game ----------------------------------------------------------------------


def make_result(ok: bool = False) -> CalibrationResult:
    rows = (
        CalRow("life", "Life", 1200.0, 1212.0, 12.0, False),
        CalRow("fire", "Fire resistance (as shown)", 75.0, 75.0, 0.0, True),
    )
    causes = tuple(
        CalCause(c, f"Cause {c}", a)
        for c, a in (("q", "open_quests"), ("g", "capture:Gloves"), ("t", "open_tree"), ("x", None))
    )
    return CalibrationResult(rows=rows, causes=causes, attributes_fixed=0, ok=ok)


def test_calibration_shows_glyph_and_word_per_row(qtbot, svc):
    svc.calibration = make_result()
    dlg = CalibrateDialog(svc)
    qtbot.addWidget(dlg)
    dlg.show()
    assert set(dlg.edits) == {"life", "es", "fire"}
    dlg.edits["life"].setText("1200")
    dlg.compare.click()
    qtbot.waitUntil(lambda: dlg.table.rowCount() == 2)
    assert dlg.table.item(0, 3).text() == "✗ App is 12 higher"
    assert dlg.table.item(1, 3).text() == "✓ Matches"
    assert dlg.table.item(0, 0).text() == "Life"
    assert dlg.status.text() == "✗ Some numbers differ from the game."


def test_calibration_needs_a_reading_and_ignores_blanks(qtbot, svc):
    dlg = CalibrateDialog(svc)
    qtbot.addWidget(dlg)
    dlg.compare.click()
    assert dlg.status.text() == "✗ Type at least one number from your character panel."
    dlg.edits["es"].setText("-5")
    dlg.edits["fire"].setText("-")
    assert dlg.readings() == {"es": -5.0}


def test_only_the_numbers_that_differ_need_typing(view, svc, qtbot):
    svc.calibration = make_result()
    svc.stats = stats()
    ready(view)
    view.open_calibration()
    dlg = view._calibrate
    assert dlg.readings() == {"life": 1212.0, "es": 40.0, "fire": -10.0}
    dlg.edits["life"].setText("1200")
    with qtbot.waitSignal(dlg.compared):
        dlg.compare.click()
    assert dlg.table.isVisible() and dlg.causes.count()
    view.open_calibration()  # still open: what was typed stays
    assert dlg.edits["life"].text() == "1200" and dlg.table.isVisible()
    dlg.close()
    view.open_calibration()
    assert dlg.edits["life"].text() == "1212"
    assert dlg.table.isHidden() and not dlg.causes.count() and not dlg.status.text()


def test_calibration_causes_cap_at_three_and_emit_actions(qtbot, svc):
    dlg = CalibrateDialog(svc)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.show_result(make_result())
    buttons = [
        b.text()
        for b in dlg.findChildren(type(dlg.compare))
        if b.text().startswith(("Open", "Copy"))
    ]
    assert buttons == ["Open quests", "Copy Gloves", "Open tree"]
    got = []
    dlg.action.connect(got.append)
    for b in dlg.findChildren(type(dlg.compare)):
        if b.text() == "Copy Gloves":
            b.click()
    assert got == ["capture:Gloves"]


def test_compare_with_game_opens_the_dialog_and_routes_causes(view, svc):
    svc.calibration = make_result()
    svc.stats = stats()  # nothing to compare until there are numbers
    view.update_state(live())
    assert not view.stats.compare_button.isEnabled()
    ready(view)
    view.stats.compare_button.click()
    assert view._calibrate is not None and view._calibrate.isVisible()
    view._cause_action("capture:Gloves")
    assert view.capturing
    assert view.banner.text.full_text() == banner_text("Gloves")


# -- Quests ---------------------------------------------------------------------------------


def quest(key: str, act: int, kind: str = "stat", **kw: Any) -> QuestRow:
    base: dict[str, Any] = {
        "key": key,
        "act": act,
        "area": "Area",
        "label": f"Reward {key}",
        "kind": kind,
        "value": "done",
    }
    base.update(kw)
    return QuestRow(**base)


def test_quests_label_auto_rows_assumed_done_and_write_user_choices(qtbot, svc):
    svc.quests = (
        quest("a", 1, source="auto", reached=True),
        quest("b", 1, source="user", value="not_done"),
        quest("c", 2, "choice", value="None", options=("Spirit", "Life"), reached=True),
        quest("p", 2, "points", value="done", points=2),
    )
    dlg = QuestsDialog(svc)
    qtbot.addWidget(dlg)
    dlg.show()
    assert dlg.sources["a"].text() == "Assumed done"
    assert dlg.sources["b"].text() == "Set by you"
    assert not dlg.bodies[1].isVisibleTo(dlg)  # all answered: collapsed
    assert dlg.bodies[2].isVisibleTo(dlg)  # an open choice in a reached act: expanded
    dlg.controls["b"].setChecked(True)
    assert svc.quest_calls[-1] == ("b", "done")
    dlg.controls["c"]["Spirit"].setChecked(True)
    assert svc.quest_calls[-1] == ("c", "Spirit")
    assert "p" not in dlg.controls  # point quests are counted for you, not set


def test_quest_error_is_shown_in_words(qtbot, svc):
    svc.quests = (quest("a", 1, value="not_done", source="user"),)

    def refuse(key: str, value: str, pair_gen: int | None = None) -> None:
        raise ValueError("That quest can't be set.")

    svc.set_quest = refuse  # type: ignore[method-assign]
    dlg = QuestsDialog(svc)
    qtbot.addWidget(dlg)
    dlg.controls["a"].setChecked(True)
    assert dlg.status.text() == "✗ That quest can't be set."
    assert not dlg.controls["a"].isChecked()  # nothing written: must not look saved


def test_quest_window_on_a_locked_database_keeps_the_saved_answers(qtbot, svc):
    svc.quests = (
        quest("a", 5, value="not_done", source="user"),
        quest("c", 6, "choice", value="Life", options=("Spirit", "Life"), source="user"),
    )

    def locked(key: str, value: str, pair_gen: int | None = None) -> None:
        raise sqlite3.OperationalError("database is locked")

    svc.set_quest = locked  # type: ignore[method-assign]
    dlg = QuestsDialog(svc)
    qtbot.addWidget(dlg)
    # the same act names as the Progress page
    assert dlg.headers[5].accessibleName() == "Interlude · 0 of 1"
    assert dlg.headers[6].accessibleName() == "Epilogue · 1 of 1"
    dlg.controls["a"].setChecked(True)
    assert dlg.status.text() == "✗ Not saved, try again"
    assert not dlg.controls["a"].isChecked()
    dlg.controls["c"]["Spirit"].setChecked(True)
    assert dlg.controls["c"]["Life"].isChecked() and not dlg.controls["c"]["Spirit"].isChecked()


# -- window wiring ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", [(960, 640), (1180, 760)])
def test_window_builds_at_both_sizes(qtbot, size):
    from poecoach.ui.main_window import MainWindow

    w = MainWindow(CharServices())
    qtbot.addWidget(w)
    w.resize(*size)
    w.show()
    w.refresh(live())
    qtbot.wait(50)
    assert w.character.isVisible()
    w.character.stack.setCurrentIndex(0)
    assert w.character.doll.isVisibleTo(w.character)


# -- UX review fixes: geometry, keyboard, contrast ------------------------------------------


@pytest.fixture
def styled(view, svc, qtbot):
    view.setStyleSheet(QSS)
    for slot, name in (
        ("Helmet", "Grim Visor of the Extremely Long Name Indeed"),
        ("Flask 1", "Life Flask"),
    ):
        svc.slots[slot] = SlotView(slot, slot, name=name, rarity="Rare", source="captured")
    svc.slots["Flask 2"] = SlotView("Flask 2", "Flask 2", name="Mana Flask", source="pob")
    view.update_state(live())
    return view


@pytest.mark.parametrize("size", [(960, 640), (1180, 760), (1920, 1080)])
def test_doll_cells_keep_a_usable_size_and_stay_inside_the_tray(styled, qtbot, size):
    styled.resize(*size)
    qtbot.wait(50)
    styled.start_capture("Flask 1")  # the awaiting cell repaints; geometry must not move
    qtbot.wait(50)
    shown = [c for c in styled.doll.cells.values() if c.isVisible()]
    assert len(shown) == 14
    for c in shown:
        assert c.width() >= 36 and c.height() >= 36, c.position
        assert styled.doll.rect().contains(c.geometry()), c.position


def test_long_names_stay_off_the_doll_and_whole_in_the_tip(styled):
    cell = styled.doll.cells["Helmet"]
    assert "Extremely Long Name Indeed" in cell.accessibleName()
    cell.click()
    assert styled.tip.name.full_text().startswith("Grim Visor of the Extremely Long")
    assert "Extremely Long Name Indeed" in styled.tip.name.toolTip()


def focus_chain(view, n: int = 40) -> list:
    seen = []
    for _ in range(n):
        view.focusNextPrevChild(True)
        w = view.window().focusWidget()
        if w in seen:
            break
        seen.append(w)
    return seen


def test_tab_reaches_a_cell_and_arrows_move_between_cells(styled, qtbot):
    win = styled.window()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow)
    styled.copy_gear.setFocus()
    qtbot.waitUntil(styled.copy_gear.hasFocus)
    styled.focusNextPrevChild(True)
    chain = [win.focusWidget(), *focus_chain(styled)]
    assert any(c in chain for c in styled.doll.cells.values())
    cell = styled.doll.cells["Helmet"]
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(cell, Qt.Key.Key_Right)
    moved = win.focusWidget()
    assert moved in styled.doll.cells.values() and moved is not cell


def test_clicking_a_cell_keeps_the_weapon_set_checked(styled):
    assert styled.set_buttons[1].isChecked()
    styled.doll.cells["Belt"].click()
    assert styled.doll.cells["Belt"].isChecked()
    assert styled.set_buttons[1].isChecked()
    styled.set_buttons[2].click()
    assert styled.doll.cells["Belt"].isChecked()
    assert styled.set_buttons[2].isChecked() and not styled.set_buttons[1].isChecked()


def test_the_x_key_swaps_the_weapon_set_buttons_and_keeps_the_pinned_tip(styled, qtbot):
    cell = styled.doll.cells["Weapon 1"]
    cell.click()
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(cell, Qt.Key.Key_X)
    assert styled._set == 2 and styled.set_buttons[2].isChecked()
    assert styled.tip.pinned is cell and styled.tip.cell is cell


def test_the_x_key_renders_the_doll_once(styled, qtbot, monkeypatch):
    cell = styled.doll.cells["Helmet"]
    cell.setFocus(Qt.FocusReason.TabFocusReason)
    renders = []
    original = styled.doll._render
    monkeypatch.setattr(styled.doll, "_render", lambda: (renders.append(1), original())[1])
    qtbot.keyClick(cell, Qt.Key.Key_X)
    assert styled._set == 2 and len(renders) == 1


def test_the_scroll_area_is_not_a_tab_stop(view):
    assert view.findChild(QScrollArea).focusPolicy() == Qt.FocusPolicy.NoFocus


def test_capture_awaiting_cell_follows_the_weapon_set(styled):
    styled.start_capture("Weapon 1 Swap")
    assert styled._set == 2
    assert styled.doll.cells["Weapon 1"].slot == "Weapon 1 Swap"
    assert styled.doll.cells["Weapon 1"].awaiting
    styled.set_buttons[1].click()
    assert not styled.doll.cells["Weapon 1"].awaiting


def test_calibration_difference_cells_have_an_explicit_foreground(qtbot, svc):
    svc.calibration = make_result()
    dlg = CalibrateDialog(svc)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.show_result(svc.calibration)
    bad, good = dlg.table.item(0, 3), dlg.table.item(1, 3)
    assert bad.foreground().color().name().upper() == ERROR_TEXT
    assert good.foreground().color().name().upper() == TEXT
    assert bad.foreground().style() == Qt.BrushStyle.SolidPattern


def tab_stops(view: CharacterView) -> list[str]:
    return [
        p
        for p, c in view.doll.cells.items()
        if not c.isHidden() and bool(c.focusPolicy() & Qt.FocusPolicy.TabFocus)
    ]


def test_doll_has_one_tab_stop_from_first_render(view):
    view.update_state(live())
    assert len(tab_stops(view)) == 1
    view.doll.cells["Belt"].setFocus(Qt.FocusReason.TabFocusReason)
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Left):
        QTest.keyClick(view.focusWidget(), key)
        assert len(tab_stops(view)) == 1
        assert tab_stops(view) == [view.focusWidget().position]


def test_tab_lands_on_the_last_cell_and_leaves_the_doll_in_one_press(view):
    view.update_state(live())
    view.doll.cells["Belt"].setFocus(Qt.FocusReason.TabFocusReason)
    view.copy_gear.setFocus()
    for _ in range(10):  # other buttons (weapon sets, empty-state actions) come first
        view.focusNextPrevChild(True)
        if view.focusWidget() in view.doll.cells.values():
            break
    assert view.focusWidget() is view.doll.cells["Belt"]
    view.focusNextPrevChild(True)
    assert view.focusWidget() not in view.doll.cells.values()
    view.focusWidget().focusPreviousChild()
    assert view.focusWidget() is view.doll.cells["Belt"]


def test_capture_changed_signal_drives_the_app_edge(view):
    seen: list[bool] = []
    view.capture_changed.connect(seen.append)
    view.update_state(live())
    view.start_capture("Helmet")
    view.on_clipboard_text("Grim Visor")  # a one-slot walk ends itself
    assert seen == [True, False]


# -- the Next rail, pair guards, blank page --------------------------------------------------


def steps(*targets: str) -> PageData:
    return PageData(
        next_steps=tuple(
            NextStep(kind="attribute", count="1", label="Fix", tooltip="t", target=t)
            for t in targets
        )
    )


def test_rail_shows_cached_steps_and_each_target_lands(view, svc, qtbot):
    svc.stats = stats()
    svc.page = steps("stat:dex", "stat:cold", "slot:Belt")
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed == 1 and not view._computing)
    assert view.rail.isVisibleTo(view) and len(view.rail.buttons) >= 3
    view.window().activateWindow()
    view.rail.go.emit("stat:dex")
    assert view.window().focusWidget() is view.stats.ledger.attrs.cells["dex"]
    view.rail.go.emit("stat:cold")
    assert view.window().focusWidget() is view.stats.ledger.table.rows["cold"]
    view.rail.go.emit("slot:Belt")
    assert view.doll.cells["Belt"].isChecked()
    view.rail.go.emit("tab:progress")  # no such tab here: nothing happens
    assert svc.page_refreshes == 0
    svc.page = PageData()
    view.refresh()
    assert not view.rail.isVisibleTo(view)


def test_clearing_a_captured_item_and_quest_changes_mark_the_data_stale(view, svc):
    seen = []
    view.data_stale.connect(lambda: seen.append(1))
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view.update_state(live())
    view._clear("Helmet")
    assert seen == [1]
    view.open_quests()
    view._quests.changed.emit()
    assert seen == [1, 1]


def test_a_build_change_mid_walk_keeps_the_walk_and_asks_again(view, svc):
    view.update_state(live())
    view.start_capture()
    svc.pair_gen += 1
    assert view.on_clipboard_text("Item") is True
    assert view.capturing and svc.captured == []
    assert view.banner.note.text().endswith("Build changed, nothing saved. Copy it again.")
    view.on_clipboard_text("Item")
    assert svc.captured == [("Item", "Weapon 1")]


def test_quest_answers_after_a_pair_change_write_nothing(qtbot, svc):
    svc.quests = (quest("a", 1, value="not_done", source="user"),)
    dlg = QuestsDialog(svc)
    qtbot.addWidget(dlg)
    svc.pair_gen += 1
    dlg.controls["a"].setChecked(True)
    assert svc.quest_calls == []
    assert "nothing saved" in dlg.status.text() and not dlg.scroll.isEnabled()


def test_plate_names_the_build_only_when_the_character_has_two_pairs(view, svc):
    from conftest import make_pair, source

    pair = make_pair(1, build=source(label="Lich build"))
    svc.state = PairState("ok", pair, None, ())
    view.update_state(live())
    view._pair_list = [pair]
    view._render_plate()
    assert view.sub.full_text() == "Lich · Level 45"
    view._pair_list = [pair, make_pair(2, active=False)]
    view._render_plate()
    assert view.sub.full_text() == "Lich · Level 45 · Lich build"


# -- review fixes ---------------------------------------------------------------------------


def test_clear_captured_after_a_switch_deletes_nothing(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view.update_state(live())
    wrote: list[int] = []
    view.pairs_changed_here.connect(lambda: wrote.append(1))
    svc.pair_gen = 2  # switched, and the page has not heard yet
    view.doll.cells["Helmet"].click()
    view.tip.clear_button.click()
    assert svc.slots["Helmet"].name == "Grim Visor"
    assert view.stats.line.text() == "✕ Page was for another pair"
    assert wrote == [1]  # the window is asked to catch up


def offered(view, svc, qtbot) -> None:
    svc.stats, svc.due = stats(), True
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed == 1 and not view._computing)


def test_the_calibration_offer_is_a_visible_cue_of_three_words_at_most(view, svc, qtbot):
    view.show()
    offered(view, svc, qtbot)
    cue = view.stats.cue
    assert cue.isVisible() and len(cue.text().split()) <= 3 and svc.nudged == 1
    view.stats.compare_button.click()
    assert cue.isHidden()


def test_a_warning_in_the_foot_wins_over_the_cue(view, svc, qtbot):
    view.show()
    offered(view, svc, qtbot)
    view.stats.set_build_state("changed")
    assert view.stats.cue.isHidden() and not view.stats.line.isHidden()
    view.stats.set_build_state("ok")
    assert view.stats.cue.isVisible() and view.stats.line.isHidden()


def test_a_hidden_page_does_not_use_up_the_calibration_offer(view, svc, qtbot):
    view.hide()
    offered(view, svc, qtbot)
    assert not view.isVisible() and svc.nudged == 0


def test_only_one_quest_window_is_kept(view, qtbot):
    view.open_quests()
    first = view._quests
    view.open_quests()
    qtbot.waitUntil(lambda: not isValid(first))
    view._quests.close()
    qtbot.waitUntil(lambda: not isValid(view._quests))
    view.open_quests()  # a closed (deleted) one is not touched again
    assert view._quests.isVisible()


def test_open_tree_is_only_offered_when_something_answers(view, svc):
    svc.calibration = make_result()

    def buttons() -> set[str]:
        view.open_calibration()
        view._calibrate.show_result(svc.calibration)
        return {b.text() for b in view._calibrate.findChildren(QPushButton)}

    assert "Open tree" not in buttons() and "Open quests" in buttons()
    view.open_tree.connect(lambda: None)
    assert "Open tree" in buttons()


def test_gear_without_numbers_offers_try_again_not_add_your_gear(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view._engine_ready = True
    view.update_state(live())
    view._computing = False
    view.render_stats()
    assert view.stats.msg_title.text() == "No PoB numbers"
    assert view.stats.msg_body.isHidden() and not view.stats.retry_button.isHidden()


def test_a_missing_belt_is_known_on_the_doll_and_not_unread_in_the_rail(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Visor", source="pob")
    unread = NextStep("unread", "9", "slots not read", "slot:Belt", "Not read yet")
    svc.page_data = lambda: PageData(next_steps=(unread,))
    view.update_state(live(gear=None))
    assert not view.rail.isHidden() and view.doll.cells["Belt"].unknown
    view.update_state(live(gear=SnapshotRef("save", "Lich")))
    assert not view.doll.cells["Belt"].unknown
    assert view.tally.text() == "14/14 known" and view.rail.isHidden()


def test_weapon_set_buttons_are_as_tall_as_copy_your_gear(styled):
    assert {b.height() for b in styled.set_buttons.values() if b.isVisible()} == {28}
    assert styled.copy_gear.height() == 28


# -- second reviews: M1, New 1, I1, I2, P2 ----------------------------------------------------


@pytest.mark.parametrize("size", [(960, 640), (1180, 760)])
def test_copy_your_gear_is_not_cut_and_the_toolbar_fits(styled, qtbot, size):
    styled.resize(*size)
    qtbot.wait(50)
    button = styled.copy_gear
    assert button.width() >= button.sizeHint().width() and button.height() == 28
    assert styled.toolbar.minimumSizeHint().width() <= styled.toolbar.width()
    assert button.geometry().right() < styled.toolbar.width()


def locked(*_args: Any, **_kw: Any) -> None:
    raise sqlite3.OperationalError("database is locked")


def test_clear_on_a_locked_database_says_not_saved_and_keeps_the_item(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view.update_state(live())
    stale: list[int] = []
    view.data_stale.connect(lambda: stale.append(1))
    write, svc.clear_captured = svc.clear_captured, locked
    view._clear("Helmet")
    assert view.stats.line.toolTip() == "✕ Not saved, try again"
    assert view.announce.text() == "Not saved, try again" and stale == []
    assert view.doll.cells["Helmet"].view.name == "Grim Visor"
    svc.clear_captured = write
    view._clear("Helmet")  # a retry that works takes the message away
    assert "Not saved" not in view.stats.line.toolTip() + view.announce.text()
    assert stale == [1]


def test_starting_a_capture_on_a_locked_database_says_not_saved(view, svc):
    view.update_state(live())
    write, svc.capture_begin = svc.capture_begin, locked
    view.copy_gear.click()
    assert not view.capturing and view.banner.isHidden()
    assert view.stats.line.toolTip() == "✕ Not saved, try again"
    assert view.announce.text() == "Not saved, try again"
    svc.capture_begin = write
    view.copy_gear.click()
    assert view.capturing
    assert "Not saved" not in view.stats.line.toolTip() + view.announce.text()


def test_a_copy_on_a_locked_database_stays_on_the_slot(view, svc):
    view.update_state(live())
    view.start_capture()
    svc.capture_item = locked
    assert view.on_clipboard_text("Item") is True
    assert view._cap["i"] == 0 and view._cap["got"] == 0
    assert view.banner.note.text() == "✕ Not saved, try again"
    assert view.doll.cells["Weapon 1"].view.name is None


def test_ending_a_capture_on_a_locked_database_still_resets_the_page(view, svc):
    view.update_state(live())
    view.start_capture()
    edges: list[bool] = []
    view.capture_changed.connect(edges.append)
    svc.capture_end = locked
    view.end_capture()
    assert not view.capturing and view.banner.isHidden() and edges == [False]
    assert not any(c.awaiting for c in view.doll.cells.values())


def test_the_message_buttons_are_shown_28_px_high(styled, svc, qtbot):
    stats_ = styled.stats

    def heights(*buttons):
        qtbot.wait(20)
        assert all(b.isVisible() for b in buttons)
        return [b.height() for b in buttons]

    stats_.show_message("title", "body", engine=True, retry=True)
    assert heights(stats_.engine_button, stats_.retry_button) == [28, 28]
    stats_.engine_button.setFocus(Qt.FocusReason.TabFocusReason)  # a thicker border
    assert heights(stats_.engine_button) == [28]
    assert heights(styled.copy_gear) == [28]


def test_compare_with_game_keeps_its_width_beside_the_cue(styled, qtbot):
    styled.stats.show_numbers(stats(), False)
    qtbot.wait(20)
    width = styled.stats.compare_button.width()
    styled.stats.offer(True)
    qtbot.wait(20)
    assert styled.stats.cue.isVisible() and styled.stats.compare_button.width() == width


def test_engine_off_says_it_once(view):
    view.update_state(live())
    view.set_engine(FakeEngineStatus(state="not_installed"))
    assert view.stats.msg_title.text() == "◆ No PoB numbers"
    assert view.stats.msg_title.toolTip() == ENGINE_OFF_TIP


# -- the chosen character was made again --------------------------------------------------------


def remade(svc) -> None:
    svc.state = replace(svc.state, remade=True)


def test_the_remade_question_shows_only_when_asked(view, svc):
    view.update_state(live())
    assert view.mismatch_box.isHidden()
    remade(svc)
    view.update_state(live())
    line = view.remade
    assert line.isVisibleTo(view) and not view.mismatch.isVisibleTo(view)
    assert line.height() == 44  # one row, inside the doll's toolbar
    assert line.text.full_text() == "! New TestChar?"
    assert [b.text() for b in line.buttons] == ["Hide old gear", "Keep"]
    for button in line.buttons:
        said = button.toolTip()
        assert "not " in said and "deleted" in said and "Newer gear stays" in said
        assert button.accessibleName() == f"{button.text()}: {said}"
        assert not button.autoDefault()
    said = [w for w in visible_words(line) if w not in ("TestChar", "TestChar?")]
    assert len(said) <= 8
    assert view.copy_gear.isEnabled()  # the question blocks nothing
    view.start_capture()
    assert view.capturing and view.mismatch_box.isHidden()
    view.end_capture()
    assert line.isVisibleTo(view)


def test_another_character_playing_comes_before_the_question(view, svc):
    svc.state = replace(svc.state, status="other_character", playing="Stranger", remade=True)
    view.update_state(live())
    assert view.mismatch.isVisibleTo(view) and not view.remade.isVisibleTo(view)
    svc.state = replace(svc.state, status="ok", playing="TestChar")
    view.update_state(live())
    assert view.remade.isVisibleTo(view) and not view.mismatch.isVisibleTo(view)


@pytest.mark.parametrize("clear", [True, False])
def test_an_answer_ends_the_question_and_keeps_focus(view, svc, qtbot, clear):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    answer = svc.answer_remade

    def answered(value: bool, pair_gen: int | None = None) -> None:
        answer(value, pair_gen)
        if value:
            svc.slots["Helmet"] = SlotView("Helmet", "Helmet")

    svc.answer_remade = answered
    remade(svc)
    view.pairs_changed_here.connect(lambda: view.update_state(live()))  # as the window does
    view.update_state(live())
    button = view.remade.clear_button if clear else view.remade.keep_button
    button.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(button, Qt.Key.Key_Space)
    qtbot.waitUntil(view.mismatch_box.isHidden)
    assert svc.calls == [("answer_remade", clear, 1)]
    assert view.window().focusWidget() is view.plate
    assert view.doll.cells["Helmet"].view.name == (None if clear else "Grim Visor")


def test_a_stale_answer_is_refused_and_the_question_stays(view, svc, qtbot):
    remade(svc)
    view.update_state(live())
    svc.pair_gen = 2  # switched since the last tick
    view.remade.clear_button.click()
    qtbot.waitUntil(lambda: view._answering is None)
    assert view.announce.text() == "Page was for another pair"
    assert svc.state.remade and view.remade.isVisibleTo(view)


def test_an_answer_on_a_locked_database_says_not_saved_and_stays(view, svc, qtbot):
    remade(svc)
    view.update_state(live())
    write, svc.answer_remade = svc.answer_remade, locked
    button = view.remade.clear_button
    button.setFocus(Qt.FocusReason.TabFocusReason)
    button.click()
    qtbot.waitUntil(lambda: view._answering is None)
    assert view.announce.text() == "Not saved, try again"
    assert view.stats.line.toolTip() == "✕ Not saved, try again"
    assert view.remade.isVisibleTo(view) and view.window().focusWidget() is button
    svc.answer_remade = write
    button.click()  # a retry that works takes the message away
    qtbot.waitUntil(lambda: view._answering is None)
    assert "Not saved" not in view.announce.text()
    assert svc.calls == [("answer_remade", True, 1)]


def test_tab_goes_plate_clear_keep_and_enter_answers_nothing(view, svc):
    remade(svc)
    view.update_state(live())
    view.activateWindow()
    view.plate.setFocus(Qt.FocusReason.TabFocusReason)
    for button in view.remade.buttons:
        QTest.keyClick(view.window().focusWidget(), Qt.Key.Key_Tab)
        assert view.window().focusWidget() is button
        QTest.keyClick(button, Qt.Key.Key_Return)
        QTest.keyClick(button, Qt.Key.Key_Enter)
    assert view._answering is None and svc.calls == []


def test_a_long_remade_name_elides_and_the_buttons_do_not(styled, svc, qtbot):
    name = "Vesperine_of_the_Endlessly_Drowned_Choir_of_Aggorat_the_Second"
    svc.state = replace(svc.state, pair=make_pair(1, name), remade=True)
    styled.resize(960, 640)
    styled.update_state(live(character=name))
    qtbot.wait(20)
    line = styled.remade
    assert line.text.text() != line.text.full_text() and "…" in line.text.text()
    assert line.text.text().endswith("?") and line.text.accessibleName() == f"! New {name}?"
    assert line.width() <= styled.right_scroll.width()
    for button in line.buttons:
        assert button.width() >= button.sizeHint().width()
        assert button.geometry().right() < line.width()


# -- a warning never moves the numbers ------------------------------------------------------------

LONG_NAME = "Vesperine_Drowned_Choir"  # 23 characters, the game's longest
WARNINGS = {
    "in_game": {"status": "other_character", "playing": LONG_NAME},
    "remade": {"remade": True},
}


def places(v: CharacterView) -> dict:
    ledger = v.stats.ledger
    rows = (v.plate, v.stats.hero, v.stats.pools, ledger.head, ledger.table, ledger.guard,
            ledger.offence, ledger.attrs, v.stats.foot, v.toolbar, v.doll)  # fmt: skip
    return {
        i: (w.isVisibleTo(v), w.mapTo(v, QPoint(0, 0)).y(), w.height()) for i, w in enumerate(rows)
    }


@pytest.mark.parametrize(("w", "h"), [(1180, 716), (960, 596)])
@pytest.mark.parametrize("kind", WARNINGS)
def test_a_warning_moves_and_hides_no_number(styled, svc, qtbot, kind, w, h):
    svc.stats = stats()
    svc.state = replace(svc.state, pair=make_pair(1, LONG_NAME))
    calm = svc.state
    styled.resize(w, h)
    styled.set_compact(w < 1100)
    styled.update_state(live(character=LONG_NAME))
    ready(styled)
    qtbot.waitUntil(lambda: not styled._computing)
    qtbot.wait(20)
    before = places(styled)
    assert styled.stats.ledger.offence.isVisibleTo(styled)

    svc.state = replace(calm, **WARNINGS[kind])
    styled.update_state(live(character=LONG_NAME))
    qtbot.wait(20)
    line = styled.mismatch if kind == "in_game" else styled.remade
    assert line.isVisibleTo(styled) and places(styled) == before
    # the line and both buttons are whole and inside the window
    assert line.mapTo(styled, QPoint(line.width(), 0)).x() <= w
    for button in line.buttons:
        assert button.width() >= button.sizeHint().width()
        assert button.geometry().right() < line.width()
        assert button.geometry().bottom() < line.height()
    shown = line.text.text()
    assert LONG_NAME in shown and "…" not in shown  # the longest real name is whole
    assert line.text.height() <= line.contentsRect().height()

    svc.state = calm
    styled.update_state(live(character=LONG_NAME))
    qtbot.wait(20)
    assert styled.mismatch_box.isHidden() and places(styled) == before
    assert styled.tally.isVisibleTo(styled) and styled.copy_gear.isVisibleTo(styled)


def test_the_in_game_buttons_work_by_keyboard(view, svc, qtbot):
    confirmed = []
    svc.confirm_playing = lambda: confirmed.append(True)
    svc.state = replace(svc.state, status="other_character", playing="Stranger")
    view.update_state(live())
    view.activateWindow()
    view.plate.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(view.plate, Qt.Key.Key_Tab)
    assert view.window().focusWidget() is view.mismatch.button
    QTest.keyClick(view.mismatch.button, Qt.Key.Key_Tab)
    assert view.window().focusWidget() is view.mismatch.change_button
    opened = []
    view.mismatch.change_button.clicked.connect(lambda: opened.append(view.pair_menu))
    QTest.keyClick(view.mismatch.change_button, Qt.Key.Key_Space)
    assert opened
    opened[0].close()
    QTest.keyClick(view.mismatch.button, Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: confirmed == [True])


# -- a guide with no stage for this level ---------------------------------------------------------


@pytest.mark.parametrize("no_stage", [True, False])
def test_the_tip_says_why_there_is_no_guide_line(view, svc, no_stage):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    svc.page = PageData(no_stage=no_stage)
    view.update_state(live())
    cell = view.doll.cells["Helmet"]
    view.tip.show_cell(cell, False)
    said = [lab.text() for lab in view.tip.findChildren(QLabel)]
    assert ("No stage for your level" in said) is no_stage
    assert cell.accessibleName().endswith("no stage for your level" if no_stage else "no guide")


def test_the_tile_follows_a_page_refresh_that_finds_no_stage(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view.update_state(live())
    svc.page = PageData(no_stage=True)
    view.refresh()  # as the window does when the page data changes
    assert view.doll.cells["Helmet"].accessibleName().endswith("no stage for your level")


def test_a_name_too_long_to_show_is_kept_in_the_tooltip_and_spoken(styled, svc, qtbot):
    name = "W" * 30  # over the game's limit, so the line has to shorten it
    svc.state = replace(svc.state, status="other_character", playing=name)
    styled.resize(960, 596)
    styled.set_compact(True)
    styled.update_state(live())
    qtbot.wait(20)
    line = styled.mismatch
    assert "…" in line.text.text()
    assert line.text.toolTip() == line.text.accessibleName() == f"! In game: {name}"
    assert name in line.accessibleName()


# -- the main skill at the DPS number -------------------------------------------------------

EARTH = SkillDps(1, 1, "EarthPlayer", "Earthshatter", part="Slam", value=3920.0, unit="per_s")
HAMMER = SkillDps(2, 1, "HammerPlayer", "Hammer of the Gods", value=45024.0, unit="per_s")
BERSERK = SkillDps(3, 1, "BerserkPlayer", "Berserk")
AUTO = MainSkill("auto", EARTH, options=(EARTH, HAMMER))


def mained(view, svc, skill: MainSkill = AUTO, size=(1180, 760)) -> CharacterView:
    view.setStyleSheet(QSS)
    view.resize(*size)
    svc.stats = stats()
    svc.page = PageData(main_skill=skill, pair_gen=svc.pair_gen)
    ready(view)
    view.update_state(live())
    QThreadPool.globalInstance().waitForDone()
    QApplication.processEvents()
    return view


def skill_list(view, qtbot):
    view.stats.hero.line.click()
    qtbot.waitUntil(view.skill_menu.isVisible)
    return view.skill_menu


def close(menu, qtbot) -> None:
    menu.close()
    qtbot.waitUntil(lambda: not isValid(menu))  # the write is queued ahead of the delete
    QThreadPool.globalInstance().waitForDone()


@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
def test_number_name_caret_and_trail_open_the_list_and_ehp_does_not(view, svc, qtbot, size):
    hero = mained(view, svc, size=size).stats.hero
    line = hero.line
    number = hero.dps.geometry().topLeft() + QPoint(8, 8)
    name, caret, trail = (
        r.center().toPoint() for r in (line.pieces[0][0], line.caret, line.pieces[-1][0])
    )
    for at in (number, name, caret, trail):
        assert hero.childAt(at) is line, at
    assert hero.childAt(hero.ehp.geometry().center()) is hero.ehp
    ehp_label = QPoint(hero.ehp.geometry().right() - 3, int(line.area.center().y()))
    assert hero.childAt(ehp_label) is hero.ehp
    QTest.mouseClick(line, Qt.MouseButton.LeftButton, pos=caret)
    assert view.skill_menu.isVisible()
    assert view.skill_menu.width() == view.plate.width()
    view.skill_menu.close()


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Space, Qt.Key.Key_Down])
def test_the_dps_place_is_one_tab_stop_after_the_plate_and_opens_by_key(view, svc, qtbot, key):
    line = mained(view, svc).stats.hero.line
    view.window().activateWindow()
    view.plate.setFocus()
    view.focusNextPrevChild(True)
    assert view.window().focusWidget() is line
    qtbot.keyClick(line, key)
    qtbot.waitUntil(view.skill_menu.isVisible)
    menu = view.skill_menu
    qtbot.keyClick(menu, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert svc.picks == []


def test_a_pick_writes_once_and_the_old_number_goes_at_once(view, svc, qtbot, monkeypatch):
    hero = mained(view, svc).stats.hero
    pob = threading.Event()

    def recomputed() -> bool:
        pob.wait(5)
        svc.stats = stats()
        return True

    monkeypatch.setattr(svc, "refresh_build_stats", recomputed)
    stale = []
    view.data_stale.connect(lambda: stale.append(1))
    menu = skill_list(view, qtbot)
    menu.picked.emit(((2, 1),))
    menu.close()
    qtbot.waitUntil(lambda: view._computing)  # written, PoB still working
    assert svc.picks == [(((2, 1),), 1)]
    assert hero.line.isVisibleTo(view)
    assert (hero.dps.value, hero.line.line.name) == (DASH, "Hammer of the Gods")
    pob.set()
    qtbot.waitUntil(lambda: not view._computing)
    assert hero.dps.value == DASH and stale  # the page still names the old skill
    svc.page = PageData(main_skill=MainSkill("chosen", HAMMER), pair_gen=1)
    view.refresh()  # as the window does when the page data changes
    assert (hero.dps.value, hero.line.line.name) == ("45,024", "Hammer of the Gods")


def test_a_pair_switch_with_the_list_open_cannot_apply_the_pick(view, svc, qtbot):
    mained(view, svc)
    menu = skill_list(view, qtbot)
    svc.pair_gen = 2
    menu.picked.emit(((2, 1),))
    close(menu, qtbot)
    qtbot.waitUntil(lambda: bool(view.stats._note))
    assert svc.picks == [] and view.stats._note == "✕ Skill was for another pair"


def test_an_extra_without_a_number_is_left_out_of_the_write(view, svc, qtbot):
    mained(view, svc, MainSkill("chosen", EARTH, (BERSERK,), (EARTH, HAMMER)))
    menu = skill_list(view, qtbot)
    menu.picked.emit(((1, 1), (3, 1), (2, 1)))
    close(menu, qtbot)
    assert svc.picks == [(((1, 1), (2, 1)), 1)]


def test_a_main_without_a_number_cannot_take_an_extra(view, svc, qtbot):
    mained(view, svc, MainSkill("chosen", BERSERK, options=(EARTH,)))
    menu = skill_list(view, qtbot)
    menu.picked.emit(((3, 1), (1, 1)))
    close(menu, qtbot)
    assert svc.picks == [] and view.stats._note == "✕ PoB has no number for Berserk"


@pytest.mark.skipif(not os.environ.get("POECOACH_SHOTS"), reason="set POECOACH_SHOTS=DIR")
@pytest.mark.parametrize("size", [(1180, 760), (960, 640)])
@pytest.mark.parametrize("name", ["auto", "chosen-extras", "ask", "missing", "open"])
def test_main_skill_shots(svc, qtbot, name, size):
    from poecoach.ui.main_window import MainWindow

    load_fonts()
    options = (EARTH, HAMMER)
    skill = {
        "chosen-extras": MainSkill("chosen", HAMMER, (EARTH,), options),
        "ask": MainSkill("ask", options=options),
        "missing": MainSkill("missing", options=options, missing="Earthshatter"),
    }.get(name, AUTO)
    svc.stats = stats()
    svc.page = PageData(main_skill=skill, pair_gen=svc.pair_gen)
    window = MainWindow(svc)
    qtbot.addWidget(window)
    window.setStyleSheet(QSS)
    window.resize(*size)
    window.show()
    window.refresh(live())
    view = window.character
    ready(view)
    qtbot.wait(100)
    assert view.stats.hero.height() == (89 if size[0] == 1180 else 67)
    shot = window.grab()
    if name == "open":
        menu = skill_list(view, qtbot)
        painter = QPainter(shot)
        painter.drawPixmap(window.mapFromGlobal(menu.pos()), menu.grab())
        painter.end()
        menu.close()
    out = Path(os.environ["POECOACH_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)
    shot.save(str(out / f"mainskill-character-{name}-{size[0]}x{size[1]}.png"))


def test_a_base_without_stats_is_not_missing_from_the_guide():
    target = GuideTarget("Gloves", "Gloves", item_name="Stocky Mitts")
    guide = GuideView(
        "Guide", "", None, 0, None, (StageView(0, "ACT 1", 1, 20, targets=(target,)),)
    )
    worn = SlotView("Gloves", "Gloves", name="Grip", rarity="RARE")
    assert marker_for(worn, guide, 10).text == "\u2014 No guide stats"
    assert marker_for(replace(worn, slot="Boots"), guide, 10).text == "\u2014 Not in your guide"
