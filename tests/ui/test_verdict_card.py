"""Verdict-engine card content (§3) and the fast card → PoB-checked card hand-off."""

from __future__ import annotations

import pytest
from conftest import CardResult, ok
from PySide6.QtCore import QThreadPool

from poecoach.core.models import LiveState, Method, SnapshotRef, WornConflict
from poecoach.ui.app import CardController
from poecoach.ui.card import CHECKING, view_from_result

BARS = {
    "guide_pick": "★ GUIDE PICK",
    "later": "⏳ KEEP FOR LATER",
    "upgrade": "▲ UPGRADE",
    "sidegrade": "◆ SIDEGRADE",
    "fix_resists": "◆ FIX RESISTS",
    "skip": "▼ SKIP",
    "unknown": "? NO VERDICT",
}
LINES = ("Your guide uses Fake Crown.", "vs your Helmet: Grim Visor (rare)", "Resists unchanged")


def show(card, result, **kw):
    card.present(view_from_result(result))


@pytest.mark.parametrize("kind", BARS)
def test_each_kind_renders_bar_word_lines_in_order_and_chips(card, kind):
    show(card, ok(kind, slot="Helmet", lines=LINES, chips=("Build-enabler", "Rough")))
    assert card.verdict_label.text() == BARS[kind]
    assert card.slot_label.toolTip() == "Helmet"
    assert card.lines_label.isVisibleTo(card)
    assert card.lines_label.text().split("\n") == list(LINES)
    assert not card.reason_label.isVisibleTo(card)
    assert [c.text() for c in card.chips()] == ["Build-enabler", "Rough"]


def test_chips_are_capped_at_three(card):
    show(card, ok(lines=LINES, chips=("a", "b", "c", "d")))
    assert len(card.chips()) == 3


def test_warnings_follow_the_lines_as_text(card):
    unavailable = "PoB check unavailable: no gear synced yet."
    show(card, ok(lines=LINES, warnings=(unavailable,)))
    assert card.warnings_label.isVisibleTo(card)
    assert card.warnings_label.text() == f"⚠ {unavailable}"
    assert card.chips() == []


def test_no_warnings_hides_the_warning_line(card):
    show(card, ok(lines=LINES))
    assert not card.warnings_label.isVisibleTo(card)


def test_footer_names_method_stage_gear_and_guide_pick(card):
    card.present(view_from_result(ok("guide_pick", lines=LINES), gear="gear 2h"))
    assert card.method_label.text() == "Rough"
    assert (card.stage_label.toolTip() or card.stage_label.text()) == (
        "· ACT 3 · gear 2h · Guide pick"
    )


def test_pob_checked_card_says_pob_checked(card):
    show(card, ok(lines=LINES, method=Method.POB))
    assert card.method_label.text() == "PoB-checked"


def test_worn_card_shows_word_slot_and_lines(card):
    result = CardResult(
        "worn",
        worn_slot="Ring 2",
        lines=("You're wearing this in Ring 2.",),
    )
    show(card, result)
    assert card.verdict_label.text() == "✓ You're wearing this"
    assert card.slot_label.toolTip() == "Ring 2"
    assert card.lines_label.text().split("\n") == ["You're wearing this in Ring 2."]
    assert card.replace_button() is None
    assert not card.method_label.isVisibleTo(card)


QUESTION = "This looks like a changed version of your worn Ring 2. Replace?"


def conflict_result():
    return CardResult(
        "worn",
        worn_conflict=WornConflict(slot="Ring 2", worn_name="Doom Loop", text="Rarity: Rare"),
        lines=(QUESTION,),
        candidate_slots=("Ring 1", "Ring 2"),
    )


def test_changed_worn_item_asks_instead_of_saying_wearing_this(card):
    show(card, conflict_result())
    assert "wearing this" not in card.verdict_label.text()
    assert card.lines_label.text() == QUESTION
    assert card.slot_label.toolTip() == "Ring 2"
    assert [b.text() for b in card.equip_buttons()] == ["Replace"]


def test_replace_button_emits_the_conflict_slot(card, qtbot):
    show(card, conflict_result())
    with qtbot.waitSignal(card.replace_requested) as got:
        card.replace_button().click()
    assert got.args == ["Ring 2"]


def test_ring_buttons_put_the_compared_slot_first_and_emit_the_slot(card, qtbot):
    show(card, ok(lines=LINES))  # no buttons without candidates
    assert card.equip_buttons() == []
    result = CardResult("verdict", ok(lines=LINES).verdict, candidate_slots=("Ring 2", "Ring 1"))
    show(card, result)
    buttons = card.equip_buttons()
    assert [b.text() for b in buttons] == ["Wearing it in Ring 2", "Wearing it in Ring 1"]
    with qtbot.waitSignal(card.equip_requested) as got:
        buttons[1].click()
    assert got.args == ["Ring 1"]


def test_single_candidate_says_im_wearing_this(card):
    show(card, CardResult("verdict", ok(lines=LINES).verdict, candidate_slots=("Gloves",)))
    assert [b.text() for b in card.equip_buttons()] == ["I'm wearing this"]


def test_rough_card_shows_chips_then_warnings_as_chips(card):
    show(card, ok(lines=(), chips=("Build-enabler",), warnings=("Cold res 0",)))
    assert [c.text() for c in card.chips()] == ["Build-enabler", "⚠ Cold res 0"]


def test_rough_card_chips_are_capped_at_three(card):
    show(card, ok(lines=(), chips=("a", "b"), warnings=("c", "d")))
    assert len(card.chips()) == 3


# -- fast card, then the PoB-checked card -----------------------------------------------------


@pytest.fixture
def controller(qtbot, card, services, hotkeys, win32, cursor, clock):
    c = CardController(
        services, card, hotkeys, win32=win32, cursor_pos=cursor, clock=clock, pool=QThreadPool()
    )
    yield c
    c._pool.waitForDone(2000)


def test_fast_card_is_replaced_in_place_by_the_checked_card(qtbot, controller, card, services):
    fast = ok("sidegrade", slot="Ring 1", lines=("fast line",), chips=("Rough",))
    checked = ok("upgrade", slot="Ring 1", lines=("checked line",), method=Method.POB)
    services.default = fast
    services.checked[id(fast)] = checked
    services.check_delay_s = 0.3
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(
        lambda: card.isVisible() and card.lines_label.text() == "fast line", timeout=1500
    )
    assert card.method_label.text() == CHECKING
    qtbot.waitUntil(lambda: card.lines_label.text() == "checked line", timeout=2000)
    assert card.verdict_label.text() == "▲ UPGRADE"
    assert card.method_label.text() == "PoB-checked"
    assert services.checks == ["Rarity: Rare\nRing"]


def test_unchanged_check_result_clears_the_checking_state(qtbot, controller, card, services):
    services.default = ok(lines=("only line",))
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(lambda: services.checks != [], timeout=1500)
    qtbot.waitUntil(lambda: card.method_label.text() == "Rough", timeout=1500)


def test_checked_card_is_cached_without_a_second_check(qtbot, controller, card, services, clock):
    fast = ok(lines=("fast",))
    services.default = fast
    services.checked[id(fast)] = ok(lines=("checked",), method=Method.POB)
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.lines_label.text() == "checked", timeout=1500)
    clock.now += 1000
    card.close_card()
    controller.on_clipboard_changed("A")
    assert card.lines_label.text() == "checked"
    assert services.checks == ["A"]


def test_checked_card_is_delivered_even_if_last_card_moved_on(qtbot, controller, card, services):
    # two pool jobs race, so services' last_card follows lock order, not copy order
    fast = ok(lines=("fast",))
    services.default = fast
    services.checked[id(fast)] = ok(lines=("checked",), method=Method.POB)
    services.check_delay_s = 0.3
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.method_label.text() == CHECKING, timeout=1500)
    services.last = ok(lines=("an older card",))
    qtbot.waitUntil(lambda: card.lines_label.text() == "checked", timeout=2000)
    assert card.method_label.text() == "PoB-checked"


def test_rough_fallback_is_not_cached_so_the_next_copy_re_checks(
    qtbot, controller, card, services, clock
):
    services.default = ok(lines=("fast",))  # check_item returns it unchanged: PoB unavailable
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.method_label.text() == "Rough", timeout=1500)
    clock.now += 1000
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: len(services.checks) == 2, timeout=1500)


def test_check_is_skipped_for_a_superseded_copy(qtbot, controller, card, services, clock):
    services.results["A"] = ok(lines=("A",))
    services.results["B"] = CardResult("not_gear")
    services.delay_s = 0.3
    controller.on_clipboard_changed("A")
    clock.now += 1000
    controller.on_clipboard_changed("B")
    controller._pool.waitForDone(3000)
    assert services.checks == []


def test_newer_copy_beats_a_slow_check(qtbot, controller, card, services, clock):
    fast_a = ok(lines=("A fast",))
    services.results["A"] = fast_a
    services.checked[id(fast_a)] = ok(lines=("A checked",), method=Method.POB)
    services.results["B"] = CardResult("not_gear")
    services.check_delay_s = 0.3
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.method_label.text() == CHECKING, timeout=1500)
    clock.now += 1000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: card.verdict_label.text() == "? NO VERDICT", timeout=1500)
    qtbot.wait(500)
    assert card.verdict_label.text() == "? NO VERDICT"


def test_check_that_raises_keeps_the_fast_card(qtbot, controller, card, services):
    def boom(_text, _result):
        raise RuntimeError("closed")

    services.check_item = boom
    services.default = ok(lines=("fast",))
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.method_label.text() == "Rough" and card.isVisible(), timeout=1500)
    assert card.lines_label.text() == "fast"


def test_footer_shows_gear_age_or_no_gear(qtbot, controller, card, services):
    services.default = ok(lines=("x",))
    services.live = LiveState(gear=SnapshotRef(source="save", name="B", taken_at="t1"))
    services.live = LiveState(
        gear=SnapshotRef(source="save", name="B", taken_at="t1"), snapshot_age_s=7200
    )
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.isVisible(), timeout=1500)
    qtbot.waitUntil(lambda: "gear 2h" in (card.stage_label.toolTip() or card.stage_label.text()))
    services.live = LiveState()
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: "no gear" in (card.stage_label.toolTip() or card.stage_label.text()))


# -- "I'm wearing this" -----------------------------------------------------------------------


def test_ring_button_calls_mark_equipped_with_that_slot(qtbot, controller, card, services):
    services.default = CardResult(
        "worn",
        worn_slot="Ring 1",
        lines=("You're wearing this.",),
        candidate_slots=("Ring 1", "Ring 2"),
    )
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(card.isVisible, timeout=1500)
    ring2 = [b for b in card.equip_buttons() if "Ring 2" in b.text()][0]
    ring2.click()
    assert services.equipped == [("Ring 2", "Rarity: Rare\nRing")]
    assert tips == ["Ring 2 noted. Your next PoB2 save replaces this."]
    assert not card.isVisible()


def test_replace_button_confirms_with_slot_and_copied_text(qtbot, controller, card, services):
    services.default = conflict_result()
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(card.isVisible, timeout=1500)
    card.replace_button().click()
    assert services.replaced == [("Ring 2", "Rarity: Rare\nRing")]
    assert services.equipped == []
    assert tips == ["Replaced your worn Ring 2."]
    assert not card.isVisible()


def test_equip_without_a_build_shows_the_reason(qtbot, controller, card, services):
    def refuse(_slot, _text):
        raise ValueError("No build loaded: sync or paste a PoB build first.")

    services.mark_equipped = refuse
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.equip("Ring 1")
    assert tips == ["No build loaded: sync or paste a PoB build first."]
