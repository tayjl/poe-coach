from __future__ import annotations

from typing import Any

import pytest
from conftest import FakeEngineStatus, FakeServices
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QScrollArea

from poecoach.core.models import (
    BuildStats,
    CalCause,
    CalibrationResult,
    CalRow,
    CaptureResult,
    LiveState,
    QuestRow,
    SlotView,
    SnapshotRef,
)
from poecoach.ui.calibrate import CalibrateDialog
from poecoach.ui.capture import banner_text
from poecoach.ui.character import (
    MAIN_SLOTS,
    NEED_POB,
    NO_GEAR,
    NO_LOG,
    SMALL_SLOTS,
    WAITING,
    CharacterView,
)
from poecoach.ui.quests import QuestsDialog
from poecoach.ui.theme import ERROR_TEXT, MUTED, QSS, TEXT, TEXT2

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

    def capture_item(self, text: str, slot: str | None = None) -> CaptureResult:
        self.captured.append((text, slot))
        if self.refuse:
            return CaptureResult(ok=False, slot=slot, reason_code="wrong_slot", message=self.refuse)
        old = self.slots[slot or "Helmet"]
        self.slots[old.slot] = SlotView(
            old.slot, old.label, name=text, rarity="Rare", item_text=text, source="captured"
        )
        return CaptureResult(ok=True, slot=slot, reason_code="captured", message="Captured.")

    def clear_captured(self, slot: str) -> None:
        old = self.slots[slot]
        self.slots[slot] = SlotView(slot, old.label)

    def quest_rewards(self) -> tuple[QuestRow, ...]:
        return self.quests

    def set_quest(self, key: str, value: str) -> None:
        self.quest_calls.append((key, value))

    def calibration_fields(self) -> tuple[str, ...]:
        return ("life", "es", "fire")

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
    view.open_my_build.connect(lambda: opened.append(1))
    view.open_build_button.click()
    view.paste_button.click()
    assert opened == [1, 1]


def test_tiles_carry_a_word_and_a_screen_reader_name(view, svc):
    svc.slots["Helmet"] = SlotView(
        "Helmet", "Helmet", name="Grim Visor", rarity="Rare", source="captured"
    )
    view.update_state(live())
    tile = view.tiles["Helmet"]
    assert tile.source_label.text() == "Captured"
    assert tile.marker.full_text() == "— No guide"  # glyph plus word, never colour alone
    assert tile.accessibleName() == "Helmet, Grim Visor, rare, no guide"
    assert view.tiles["Belt"].name.full_text() == "Not known yet"
    assert view.tiles["Belt"].source_label.text() == "Unknown"
    assert "empty" in view.tiles["Belt"].accessibleName()


def test_selecting_a_slot_shows_its_item_text(view, svc):
    svc.slots["Helmet"] = SlotView(
        "Helmet", "Helmet", name="Grim Visor", item_text="Rarity: Rare\nGrim Visor", source="pob"
    )
    view.update_state(live())
    view.tiles["Helmet"].click()
    assert view.detail.name.text() == "Grim Visor"
    assert "Grim Visor" in view.detail.well.toPlainText()
    assert "From PoB" in view.detail.sub.text()


def test_engine_off_asks_for_pob_and_offers_settings(view):
    view.update_state(live())
    view.set_engine(FakeEngineStatus(state="not_installed"))
    assert view.stats.msg_title.text() == NEED_POB[0]
    assert view.stats.msg_body.text() == NEED_POB[1]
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
    assert s.stack.currentIndex() == 1
    assert s.dps.text() == "82,000" and s.dps_label.text() == "Hit DPS"
    assert s.values["life"].text() == "1,200"
    assert s.res_rows["cold"][3].text() == "◆ 35% under cap"
    assert not s.res_rows["fire"][3].isVisibleTo(s)
    assert s.res_rows["fire"][1].text() == "Fire 75%"
    assert s.penalty.text() == "Act 3 penalty −20%"
    assert "0 captured · 0 from pob · 10 unknown".lower() in s.gear_mix.text().lower()
    assert not s.old_tree.isVisibleTo(s)


def test_unknown_act_says_it_assumes_endgame(view, svc, qtbot):
    svc.stats = stats(res_penalty=-60, legacy_tree=True)
    view.update_state(live(act=None))
    ready(view)
    qtbot.waitUntil(lambda: not view._computing and svc.refreshed == 1)
    assert view.stats.penalty.text() == "Assumes endgame, act unknown (−60%)"
    assert view.stats.old_tree.text() == "Old 0.5 tree"
    assert view.stats.old_tree.isVisibleTo(view.stats)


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


def test_levels_behind_line_appears_at_three(view):
    view.update_state(live(level=48))
    assert view.behind.isVisibleTo(view)
    assert view.behind.text().startswith("◆ 3 levels behind")
    view.update_state(live(level=47))
    assert not view.behind.isVisibleTo(view)


def test_sync_now_runs_off_thread_and_reports(view, svc, qtbot):
    svc.sync_result = "updated"
    view.update_state(live())
    view.sync_button.click()
    qtbot.waitUntil(lambda: view.sync_button.isEnabled())
    assert view.sync_note.text() == "✓ Updated from your latest save."


def test_calibration_offer_is_marked_once_when_shown(view, svc, qtbot):
    svc.stats, svc.due = stats(), True
    view.update_state(live())
    ready(view)
    qtbot.waitUntil(lambda: svc.refreshed == 1 and not view._computing)
    view.stats.nudge.isVisibleTo(view.stats)
    assert view.stats.nudge.text() == "Numbers look off? Compare with your character panel (1 min)"
    assert view.stats.nudge.isVisibleTo(view.stats)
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
        assert view.banner.text.text() == banner_text(label)
        assert view.banner.progress.text() == f"{i + 1} of 10"
        assert view.tiles[next(p for p, t in view.tiles.items() if t.slot == slot)].cue.text()
        assert view.on_clipboard_text(f"Item {slot}") is True
    assert svc.captured == [(f"Item {s}", s) for s in order]
    assert not view.banner.isVisibleTo(view)
    assert view.announce.text() == "10 of 10 slots captured. Numbers updated."
    assert svc.settings["capture.active"] is False
    assert not view.capturing


def test_banner_names_the_slot_exactly(view, svc):
    assert banner_text("Helmet") == "Hover your Helmet in game and press Ctrl+C."
    assert banner_text("Ring 1") == "Hover your Ring 1 (left) in game and press Ctrl+C."
    assert banner_text("Ring 2") == "Hover your Ring 2 (right) in game and press Ctrl+C."


def test_each_copy_is_announced_and_moves_on(view, svc):
    view.update_state(live())
    view.start_capture("Helmet")
    assert view.banner.progress.text() == ""  # one slot: no "1 of 1"
    view.on_clipboard_text("Grim Visor")
    assert view.announce.text() == "Helmet captured: Grim Visor"
    assert not view.capturing


def test_capture_current_tile_is_outlined_with_a_word_and_the_rest_dim(view, svc):
    view.update_state(live())
    view.start_capture("Helmet")
    helmet, belt = view.tiles["Helmet"], view.tiles["Belt"]
    assert helmet.property("capturing") is True
    assert helmet.cue.text() == "◆ Copy now"
    assert helmet.graphicsEffect() is None
    assert belt.property("dimmed") is True
    view.end_capture()
    assert belt.property("dimmed") is False
    assert helmet.cue.isHidden()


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
    assert view.banner.text.text() == banner_text("Weapon set 1: off hand")
    view.banner.done.click()
    assert not view.capturing
    assert svc.settings["capture.active"] is False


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
    view.tiles["Helmet"].click()
    view.detail.copy_button.click()
    assert view.banner.text.text() == banner_text("Helmet")


def test_clear_captured_from_the_detail_pane(view, svc):
    svc.slots["Helmet"] = SlotView("Helmet", "Helmet", name="Grim Visor", source="captured")
    view.update_state(live())
    view.tiles["Helmet"].click()
    view.detail.clear_button.click()
    assert svc.slots["Helmet"].name is None
    assert view.tiles["Helmet"].name.full_text() == "Not known yet"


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
    view.update_state(live())
    view.stats.compare_button.click()
    assert view._calibrate is not None and view._calibrate.isVisible()
    view._cause_action("capture:Gloves")
    assert view.capturing
    assert view.banner.text.text() == banner_text("Gloves")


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

    def refuse(key: str, value: str) -> None:
        raise ValueError("That quest can't be set.")

    svc.set_quest = refuse  # type: ignore[method-assign]
    dlg = QuestsDialog(svc)
    qtbot.addWidget(dlg)
    dlg.controls["a"].setChecked(True)
    assert dlg.status.text() == "✗ That quest can't be set."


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


def lum(c: QColor) -> float:
    def f(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(c.redF()) + 0.7152 * f(c.greenF()) + 0.0722 * f(c.blueF())


def contrast(a: QColor, b: QColor) -> float:
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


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
def test_tiles_keep_their_minimum_size_and_no_label_clips(styled, qtbot, size):
    styled.resize(*size)
    qtbot.wait(50)
    shown = [t for t in styled.tiles.values() if t.isVisible()]
    assert len(shown) >= 11
    styled.start_capture("Flask 1")  # the 'Copy now' cue adds a row to the current tile
    qtbot.wait(50)
    for t in shown:
        small = t.slot in SMALL_SLOTS or t.position in SMALL_SLOTS
        floor = (100, 84) if small else (132, 100)
        assert (t.width(), t.height()) >= floor, t.position
        assert t.minimumSizeHint().height() >= floor[1] or t.minimumSize().height() >= floor[1]
        for lab in t.findChildren(QLabel):
            if lab.isVisibleTo(t) and lab.text():
                assert lab.height() >= lab.sizeHint().height(), (t.position, lab.text())
                assert lab.width() >= lab.minimumSizeHint().width()


def test_long_names_elide_and_the_tile_keeps_the_full_name(styled):
    tile = styled.tiles["Helmet"]
    assert tile.name.text().endswith("…")
    assert tile.name.full_text().startswith("Grim Visor of the Extremely Long")
    assert "Extremely Long Name Indeed" in tile.toolTip()
    assert "Extremely Long Name Indeed" in tile.accessibleName()


def focus_chain(view, n: int = 40) -> list:
    seen = []
    for _ in range(n):
        view.focusNextPrevChild(True)
        w = view.window().focusWidget()
        if w in seen:
            break
        seen.append(w)
    return seen


def test_tab_reaches_a_tile_and_arrows_move_between_tiles(styled, qtbot):
    win = styled.window()
    win.activateWindow()
    qtbot.waitUntil(win.isActiveWindow)
    styled.tiles["Helmet"].click()
    styled.copy_gear.setFocus()
    qtbot.waitUntil(styled.copy_gear.hasFocus)
    styled.focusNextPrevChild(True)
    first = win.focusWidget()
    chain = [first, *focus_chain(styled)]
    assert any(t in chain for t in styled.tiles.values())
    tile = styled.tiles["Helmet"]
    tile.setFocus()
    qtbot.keyClick(tile, Qt.Key.Key_Right)
    moved = win.focusWidget()
    assert moved in styled.tiles.values() and moved is not tile
    assert moved.isChecked()


def test_clicking_a_tile_keeps_the_weapon_set_checked(styled):
    assert styled.set_buttons[1].isChecked()
    styled.tiles["Belt"].click()
    assert styled.tiles["Belt"].isChecked()
    assert styled.set_buttons[1].isChecked()
    styled.set_buttons[2].click()
    assert styled.tiles["Belt"].isChecked()
    assert styled.set_buttons[2].isChecked() and not styled.set_buttons[1].isChecked()


def test_the_scroll_area_is_not_a_tab_stop(view):
    assert view.findChild(QScrollArea).focusPolicy() == Qt.FocusPolicy.NoFocus


def test_dimmed_tiles_keep_readable_text_and_say_they_are_not_current(styled, qtbot):
    styled.start_capture("Helmet")
    belt = styled.tiles["Belt"]
    assert belt.property("dimmed") is True
    assert "not the current slot" in belt.accessibleDescription()
    assert styled.tiles["Helmet"].accessibleDescription() == ""
    img = belt.grab().toImage()
    bg = img.pixelColor(img.width() // 2, img.height() - 4)
    for fg in (TEXT, TEXT2, MUTED):
        assert contrast(QColor(fg), bg) >= 4.5
    styled.end_capture()
    assert belt.accessibleDescription() == ""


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
        for p, t in view.tiles.items()
        if not t.isHidden() and bool(t.focusPolicy() & Qt.FocusPolicy.TabFocus)
    ]


def test_doll_has_one_roving_tab_stop_from_first_render(view):
    view.update_state(live())
    assert len(tab_stops(view)) == 1
    view.tiles["Belt"].click()
    assert tab_stops(view) == ["Belt"]
    view.tiles["Belt"].setFocus()
    qtbot_keys = [Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Left]
    for key in qtbot_keys:
        QTest.keyClick(view.focusWidget(), key)
        assert len(tab_stops(view)) == 1
        checked = [p for p, t in view.tiles.items() if t.isChecked()]
        assert tab_stops(view) == checked


def test_tab_lands_on_the_selected_tile_and_leaves_the_doll_in_one_press(view):
    view.update_state(live())
    view.tiles["Belt"].click()
    view.copy_gear.setFocus()
    for _ in range(10):  # other buttons (weapon sets, empty-state actions) come first
        view.focusNextPrevChild(True)
        if view.focusWidget() in view.tiles.values():
            break
    assert view.focusWidget() is view.tiles["Belt"]
    view.focusNextPrevChild(True)
    assert view.focusWidget() not in view.tiles.values()
    view.focusWidget().focusPreviousChild()
    assert view.focusWidget() is view.tiles["Belt"]


def test_hidden_tiles_never_hold_the_tab_stop(view, svc):
    view.update_state(live())
    for t in view.tiles.values():
        t.setChecked(False)
    view.tiles["Weapon 1"].hide()
    view.render_doll()
    stops = tab_stops(view)
    assert len(stops) == 1
    assert stops != ["Weapon 1"]
