"""From a copy to its answer: the quick card, PoB's check, the cache, and saving what is worn."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import CardResult, bar, fast, make_pair, ok, source
from PySide6.QtCore import QThreadPool

from poecoach.calc.pairs_search import ItemPair
from poecoach.core.models import Finding, WornConflict
from poecoach.core.pairs import PairState
from poecoach.core.services import PairError
from poecoach.ui.answerview import FIX_LOOKING, FIX_NONE, OTHER_BUILD
from poecoach.ui.app import NO_FIX, CardController


@pytest.fixture
def controller(qtbot, card, services, hotkeys, win32, cursor, clock):
    c = CardController(
        services, card, hotkeys, win32=win32, cursor_pos=cursor, clock=clock, pool=QThreadPool()
    )
    yield c
    c._pool.waitForDone(2000)
    c._cancel_pending()  # an answer still in the event queue must not reach a deleted card


def words(card):
    return bar(card), card.panel.row_a_label.full_text()


def test_the_answer_takes_the_place_of_checking(qtbot, controller, card, services):
    first = fast(slot="Ring 1")
    services.default = first
    services.checked[id(first)] = ok("better", slot="Ring 1", dps_pct=4.0, ehp_pct=0.0)
    services.check_delay_s = 0.3
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(lambda: card.isVisible() and card.view.checking, timeout=5000)
    assert bar(card) == "⋯ Checking"
    qtbot.waitUntil(lambda: bar(card) == "▲ Better", timeout=5000)
    assert card.panel.tag_label.text() == "PoB"
    assert services.checks == ["Rarity: Rare\nRing"]


def test_the_later_checks_are_added_to_the_card(qtbot, controller, card, services):
    first = fast()
    early = ok("worse")
    early = replace(
        early,
        verdict=replace(early.verdict, answer=replace(early.verdict.answer, checks_done=False)),
    )
    late = ok("worse", Finding("condition_better", "note", "LowLife"))
    services.default = first
    services.checked[id(first)], services.finished[id(early)] = early, late
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: words(card) == ("▼ Worse", "Better on low life"), timeout=5000)
    (kept,) = controller._cache.values()
    assert kept.verdict is late.verdict


def test_an_answer_whose_later_checks_were_stopped_is_not_kept(qtbot, controller, card, services):
    first, early = fast(), ok("worse")
    early = replace(
        early,
        verdict=replace(early.verdict, answer=replace(early.verdict.answer, checks_done=False)),
    )
    services.default = first
    services.checked[id(first)] = early  # finish_checks hands it back as it was
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: bar(card) == "▼ Worse", timeout=5000)
    assert not controller._cache


@pytest.fixture
def asked(qtbot, controller, card, services):
    """A pinned card that offers the search; returns what pressing its button ends in."""
    services.default = replace(ok("trade_off"), fixable=True)
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: bar(card) == "◆ Trade-off", timeout=5000)
    assert card.panel.fix_button.isHidden()  # on request, behind Pin
    card.panel.pin_button.setChecked(True)
    card.panel._changed_at = -1e9
    assert card.panel.fix_button.isVisible()

    def press(answer):
        def what_would_work(result):
            if isinstance(answer, Exception):
                raise answer
            return answer

        services.what_would_work = what_would_work
        card.panel.fix_button.click()
        assert card.panel.shown_detail()[-1] == FIX_LOOKING and card.panel.fix_button.isHidden()
        qtbot.waitUntil(lambda: card.panel.shown_detail()[-1] != FIX_LOOKING, timeout=5000)
        return card.panel.shown_detail()[-1]

    return press


def test_a_second_item_that_makes_it_work_is_named(asked, card):
    pair = ItemPair("Doom Knot", "Ring 1", "Ring 2", 5.2, 3.0)
    assert asked(pair) == "▲ Better if you still have Doom Knot: +5% DPS · +3% EHP"
    assert card.size() == card.panel.size()  # the window grew with it


@pytest.mark.parametrize(
    ("answer", "words"),
    [
        (None, FIX_NONE),
        (PairError("outdated_card", "Copy the item again."), "Copy the item again."),
        (RuntimeError("boom"), NO_FIX),
    ],
)
def test_a_search_without_a_result_says_why(asked, answer, words):
    assert asked(answer) == words


def test_a_newer_answer_offers_the_search_again(asked, controller, card, services):
    asked(None)
    controller._deliver(replace(ok("not_yet"), fixable=True))
    assert card.panel.fix_button.isVisible() and FIX_NONE not in card.panel.shown_detail()


def test_a_check_without_an_answer_ends_as_cant_tell(qtbot, controller, card, services):
    services.default = fast()  # check_item hands it back as it was
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(
        lambda: words(card) == ("? Can't tell", "Path of Building gave no numbers"), timeout=5000
    )


def test_check_that_raises_ends_as_cant_tell(qtbot, controller, card, services):
    def boom(_text, _result):
        raise RuntimeError("closed")

    services.check_item = boom
    services.default = fast()
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(
        lambda: words(card) == ("? Can't tell", "Path of Building gave no numbers"), timeout=5000
    )
    assert not controller._cache


def test_an_item_answered_at_once_is_not_checked(qtbot, controller, card, services):
    services.default = ok("cant_tell", Finding("unidentified", "refuse"))
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: words(card) == ("? Can't tell", "Identify it first"), timeout=5000)
    controller._pool.waitForDone(3000)
    assert services.checks == [] and controller._cache


def test_checked_card_is_cached_without_a_second_check(qtbot, controller, card, services, clock):
    first = fast()
    services.default = first
    services.checked[id(first)] = ok("worse")
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: bar(card) == "▼ Worse", timeout=5000)
    clock.now += 1000
    card.close_card()
    controller.on_clipboard_changed("A")
    assert bar(card) == "▼ Worse"
    assert services.checks == ["A"]


def test_checked_card_is_delivered_even_if_last_card_moved_on(qtbot, controller, card, services):
    # two pool jobs race, so services' last_card follows lock order, not copy order
    first = fast()
    services.default = first
    services.checked[id(first)] = ok("worse")
    services.check_delay_s = 0.3
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.view is not None and card.view.checking, timeout=5000)
    services.last = ok(item="an older card")
    qtbot.waitUntil(lambda: bar(card) == "▼ Worse", timeout=5000)


def test_cant_tell_is_not_cached_so_the_next_copy_asks_again(
    qtbot, controller, card, services, clock
):
    first = fast()
    services.default = first
    services.checked[id(first)] = ok("cant_tell", Finding("no_engine", "refuse"))
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: bar(card) == "? Can't tell", timeout=5000)
    clock.now += 1000
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: len(services.checks) == 2, timeout=5000)


def test_check_is_skipped_for_a_superseded_copy(qtbot, controller, card, services, clock):
    services.results["A"] = fast("A")
    services.results["B"] = CardResult("not_gear")
    services.delay_s = 0.3
    controller.on_clipboard_changed("A")
    clock.now += 1000
    controller.on_clipboard_changed("B")
    controller._pool.waitForDone(3000)
    assert services.checks == []


def test_newer_copy_beats_a_slow_check(qtbot, controller, card, services, clock):
    first = fast("A")
    services.results["A"] = first
    services.checked[id(first)] = ok(item="A")
    services.results["B"] = CardResult("not_gear")
    services.check_delay_s = 0.3
    controller.on_clipboard_changed("A")
    qtbot.waitUntil(lambda: card.view is not None and card.view.checking, timeout=5000)
    clock.now += 1000
    controller.on_clipboard_changed("B")
    qtbot.waitUntil(lambda: bar(card) == "? Not gear", timeout=5000)
    qtbot.wait(500)
    assert bar(card) == "? Not gear"


# -- "I'm wearing this" -----------------------------------------------------------------------


def test_ring_button_calls_mark_equipped_with_that_slot(qtbot, controller, card, services):
    services.default = ok(slots=("Ring 1", "Ring 2"))
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(card.isVisible, timeout=1500)
    card.panel.save_buttons[1].click()
    assert services.equipped == [("Ring 2", "Rarity: Rare\nRing")]
    assert tips == ["Ring 2 noted. Your next PoB2 save replaces this."]
    assert not card.isVisible()


def test_replace_button_confirms_with_slot_and_copied_text(qtbot, controller, card, services):
    conflict = WornConflict(slot="Ring 2", worn_name="Doom Loop", text="Replace?")
    services.default = CardResult("worn", item_name="Doom Loop", worn_conflict=conflict)
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(card.isVisible, timeout=1500)
    card.panel.save_buttons[0].click()
    assert services.replaced == [("Ring 2", "Rarity: Rare\nRing")]
    assert services.equipped == []
    assert tips == ["Replaced your worn Ring 2."]
    assert not card.isVisible()


def test_equip_without_a_build_shows_the_reason(qtbot, controller, card, services):
    def refuse(_slot, _text, pair_gen=None):
        raise ValueError("No build loaded: sync or paste a PoB build first.")

    services.mark_equipped = refuse
    tips: list[str] = []
    controller.tip_requested.connect(tips.append)
    controller.equip("Ring 1")
    assert tips == ["No build loaded: sync or paste a PoB build first."]


# -- a card belongs to one pair ---------------------------------------------------------------


def shown_card(qtbot, controller, card, services, pair_gen: int = 3) -> None:
    services.default = replace(ok(slots=("Ring 1",)), pair_gen=pair_gen)
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(card.isVisible, timeout=1500)


def test_equip_passes_the_cards_pair_gen(qtbot, controller, card, services):
    shown_card(qtbot, controller, card, services)
    controller.equip("Ring 1")
    assert services.pair_gens == [3]


@pytest.mark.parametrize("change", ["pair", "build", "guide"])
def test_a_pair_change_closes_the_card_and_writes_nothing(
    qtbot, controller, card, services, change
):
    shown_card(qtbot, controller, card, services)
    pair = services.state.pair
    other = {
        "pair": make_pair(2, "Vesper"),
        "build": replace(pair, build=source(label="Other")),
        "guide": replace(pair, guide=source("planner", "Guide")),
    }[change]
    services.state = PairState("ok", other, None, ())
    controller.sync_pair()
    assert not card.isVisible()
    assert services.equipped == [] and services.replaced == []


def test_the_cache_is_per_pair(qtbot, controller, card, services):
    shown_card(qtbot, controller, card, services)
    calls = len(services.evaluated)
    services.state = PairState("ok", make_pair(2, "Vesper"), None, ())
    controller._last = ("", 0.0)  # not a duplicate clipboard event
    controller.on_clipboard_changed("Rarity: Rare\nRing")
    qtbot.waitUntil(lambda: len(services.evaluated) == calls + 1, timeout=1500)


@pytest.mark.parametrize("call", ["equip", "replace_worn"])
def test_a_refused_stale_card_says_so_on_the_card(qtbot, controller, card, services, call):
    def refuse(_slot, _text, pair_gen=None, basis=None):
        raise PairError("stale_card", "Card was for another pair")

    services.mark_equipped = services.confirm_worn_replacement = refuse
    shown_card(qtbot, controller, card, services)
    getattr(controller, call)("Ring 1")
    assert card.isVisible()
    assert bar(card) == "? Not saved"
    assert card.panel.row_a_label.full_text() == OTHER_BUILD
