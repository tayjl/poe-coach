from __future__ import annotations

import dataclasses
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import KINDS, FakeServices, answer
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel
from words import visible_words, words

from poecoach.core.models import (
    Confidence,
    Finding,
    Method,
    PriceBand,
    SlotView,
    Verdict,
    VerdictKind,
    WornRef,
)
from poecoach.core.pairs import PairError, PairState
from poecoach.core.services import CardHistoryRow, PageData, item_glance_text
from poecoach.ui import loot
from poecoach.ui.loot import LootPage
from poecoach.ui.lootlist import OLD_TIP
from poecoach.ui.theme import BAD, BONE, GOOD, QSS
from poecoach.verdict.worn import WornMatch, match_worn

SIZES = {False: (1180, 716), True: (960, 596)}  # the window minus its 44 px title strip
NOW = datetime.now(UTC)


def item(name: str, base: str, klass: str = "Rings", life: int = 60, res: int = 30) -> str:
    return (
        f"Item Class: {klass}\nRarity: Rare\n{name}\n{base}\n--------\nItem Level: 70\n"
        f"--------\n+{life} to maximum Life\n+{res}% to Fire Resistance\n"
    )


NEW = item("Gale Loop", "Ruby Ring", life=80)
WORN = item("Doom Knot", "Ruby Ring", life=55, res=20)
RINGS = ("Ring 1", "Ring 2")


def verdict(outcome: str = "better", *findings: Finding, lead: str = "build", **kw) -> Verdict:
    kw.setdefault("method", Method.POB)
    kw.setdefault("compared_to", WornRef("Ring 2", "Doom Knot", "rare"))
    kw.setdefault("reason", "More life for your stage.")
    kind = VerdictKind(KINDS.get(outcome, "sidegrade"))
    return Verdict(kind=kind, answer=answer(outcome, *findings, lead=lead), **kw)


def old_verdict(kind: str = "upgrade", **kw) -> Verdict:
    """From before there were answers."""
    return Verdict(kind=VerdictKind(kind), method=kw.pop("method", Method.ROUGH), **kw)


def card(i: int = 1, outcome: str = "better", text: str = NEW, **kw) -> CardHistoryRow:
    kw.setdefault("verdict", verdict(outcome))
    kw.setdefault("item_name", "Gale Loop")
    kw.setdefault("method", Method.POB)
    kw.setdefault("slot", "Ring 2")
    kw.setdefault("candidate_slots", RINGS)
    kw.setdefault("rarity", "RARE")
    kw.setdefault("dps_pct", 4.0)
    kw.setdefault("ehp_pct", -11.0)
    at = (NOW - timedelta(minutes=5 * i)).isoformat()
    kind = kw["verdict"].kind if kw["verdict"] else VerdictKind.UNKNOWN
    return CardHistoryRow(id=1000 - i, at=at, kind=kind, item_text=text, **kw)


def slot(name: str, text: str = WORN, worn: str = "Doom Knot", base: str = "Ruby Ring"):
    return SlotView(name, name, name=worn, base=base, rarity="Rare", item_text=text)


class LootServices(FakeServices):
    pair_gen = 7

    def __init__(self, *cards: CardHistoryRow) -> None:
        super().__init__()
        self.page = PageData(cards=cards, pair_gen=7)
        self.slots = [SlotView("Ring 1", "Ring 1"), slot("Ring 2")]
        self.refusal: tuple[str, str] | None = None  # PairError code, message

    def character_slots(self):
        return list(self.slots)

    def worn_match(self, item_text):  # the core's rule, over the fake's gear
        return match_worn(item_text, {v.slot: v.item_text for v in self.slots if v.item_text})

    def mark_equipped(self, slot, item_text, pair_gen=None):
        if self.refusal:
            raise PairError(*self.refusal)  # fresh: a stored one would hold the page
        super().mark_equipped(slot, item_text, pair_gen)


def make(qtbot, services, compact: bool = False) -> LootPage:
    page = LootPage(services)
    qtbot.addWidget(page)
    page.setStyleSheet(QSS)  # the main window's sheet: sizes depend on it
    page.set_compact(compact)
    page.resize(*SIZES[compact])
    page.show()
    return page


def choose(page: LootPage, label: str) -> None:
    menu = page.slot_menu
    next(a for a in menu.actions() if a.text().startswith(label)).trigger()
    menu.close()


@pytest.mark.parametrize("compact", [False, True])
def test_stones_match_the_spec(qtbot, compact):
    page = make(qtbot, LootServices(card()), compact)
    box = lambda w: (w.mapTo(page, w.rect().topLeft()).y(), w.height())  # noqa: E731
    want = [(8, 309), (321, 220), (545, 43)] if compact else [(8, 384), (396, 262), (662, 46)]
    assert [box(w) for w in (page.card, page.worn, page.foot)] == want
    assert page.side.width() == (356 if compact else 372)
    assert page.list.height() == (532 if compact else 652)
    tile, side = page.tile.geometry(), 88 if compact else 128
    assert (tile.x(), tile.y(), tile.width()) == (11, 51 if compact else 54, side)
    assert page.tag_row.y() == 0 or not page.tag_row.isVisible()
    assert page.hero.geometry().bottom() < page.chips.y()
    assert page.more.geometry().bottom() < page.card.height()
    assert page.worn_chips.geometry().bottom() < page.worn.height()


def test_card_shows_the_current_row(qtbot):
    before = card(2, method=Method.ROUGH, verdict=old_verdict("skip"))
    page = make(qtbot, LootServices(card(), before))
    assert page.card.accessibleName() == "Verdict: Better · Likely" and not page.mark.old
    assert (page.name.full_text(), page.sub.full_text()) == ("Gale Loop", "Ring 2 · Rare")
    assert (page.hero.dps.value, page.hero.ehp.value) == ("+4%", "−11%")
    assert page.method.text() == "PoB" and page.word.toolTip() == "More life for your stage."
    qtbot.keyClick(page.list.view, Qt.Key.Key_Down)
    assert page.card.accessibleName() == "Verdict: Worse" and page.method.text() == "Rough"
    assert page.mark.old and OLD_TIP in page.word.toolTip()
    # rough: the "~" is painted apart from the number, and still spoken
    assert page.hero.ehp.value == "−11%" and "~−11%" in page.hero.ehp.accessibleName()
    assert page.hero.dps.lead > 0 and page.hero.ehp.lead == 0
    qtbot.keyClick(page.list.view, Qt.Key.Key_Up)
    assert page.hero.dps.lead == 0


def test_no_stored_verdict(qtbot):
    page = make(qtbot, LootServices(card(verdict=None, candidate_slots=(), slot=None)))
    assert page.card.accessibleName() == "Verdict: Can't tell"
    assert (page.hero.dps.value, page.hero.ehp.value) == ("–", "–")
    assert page.worn_none.full_text() == "–" and not page.worn_chips.isVisible()
    assert not page.wear.isVisible() and not page.tags


def test_nothing_worn(qtbot):
    page = make(qtbot, LootServices(card(verdict=verdict(compared_to=None))))
    assert page.worn_none.full_text() == "Nothing worn in this slot"
    assert not page.worn_tile.isVisible()


def test_tags_that_do_not_fit_become_a_count(qtbot):
    chips = ("Corrupted", "Needs level 71", "Old 0.5 tree")
    page = make(qtbot, LootServices(card(verdict=old_verdict(chips=chips))))
    shown = [t.text() for t in page.tags]
    hidden = int(shown[-1].removeprefix("+"))
    assert shown[:-1] == list(chips[: 3 - hidden])
    assert page.tags[-1].toolTip() == "\n".join(chips[3 - hidden :])
    assert all(t.geometry().right() < page.tag_row.width() for t in page.tags)
    assert all(t.fontMetrics().horizontalAdvance(t.text()) <= t.width() for t in page.tags)
    assert page.tag_row.accessibleName() == ", ".join(chips)
    assert page.name.y() == 54 + 64 - 21  # tags never move the name


def test_the_findings_are_all_to_hand(qtbot):
    """The card on the overlay ends in "+3 more in Loot": here they are."""
    found = (
        Finding("skill_stops", "gate", "Earthshatter"),
        Finding("mana", "note", "mana", 5, 3),
        Finding("unread", "note", "Gain Arcane Surge when you use a Mana Flask"),
        Finding("unchecked", "note", "sockets"),
    )
    page = make(qtbot, LootServices(card(verdict=verdict("worse", *found, lead="guide_pick"))))
    assert page.card.accessibleName() == "Verdict: Guide pick"
    assert page.tag_row.accessibleName() == (
        "Build: ▼ Worse · Likely, Stops Earthshatter, Less mana, PoB doesn't count: Gain Arcane "
        "Surge when you use a Mana Flask, Not checked: sockets"
    )
    assert "Less mana" in page.tags[-1].toolTip()


def test_cant_tell_can_still_be_worn_and_claims_no_check(qtbot):
    refuse = Finding("unknown_base", "refuse")
    made = verdict("cant_tell", refuse, method=Method.ROUGH, compared_to=None)
    row = card(verdict=made, method=Method.ROUGH, dps_pct=None, ehp_pct=None)
    page = make(qtbot, LootServices(row))
    assert page.card.accessibleName() == "Verdict: Can't tell"
    assert page.wear.isVisible() and page.method.text() == ""


@pytest.mark.parametrize("compact", [False, True])
def test_cant_tell_says_why_and_can_be_checked_again(qtbot, compact):
    def stuck(code, **kw):
        made = verdict("cant_tell", Finding(code, "refuse"), compared_to=None, **kw)
        return card(verdict=made, dps_pct=None, ehp_pct=None)

    page = make(qtbot, LootServices(stuck("timeout")), compact)
    assert page.tags[0].text() == "PoB too slow, copy it again"
    assert page.again.isVisible()
    assert page.word.geometry().right() < page.again.x()
    assert page.again.geometry().right() < page.wrong.x()
    fm = page.word.fontMetrics()
    assert fm.horizontalAdvance("Can't tell") <= page.word.width()
    asked = []
    page.check_requested.connect(asked.append)
    page.again.click()
    assert asked == [NEW]
    for row in (stuck("unknown_base"), card(), card(verdict=old_verdict())):  # nothing to redo
        assert not make(qtbot, LootServices(row), compact).again.isVisible()
    assert make(qtbot, LootServices(card(verdict=None)), compact).again.isVisible()


def test_worn_chips_only_while_the_worn_item_is_unchanged(qtbot):
    services = LootServices(card())
    page = make(qtbot, services)
    assert page.worn_chips.shown
    # stats both have lead both grids, in the same cells
    assert [c[1] for c in page.chips.shown[:2]] == [c[1] for c in page.worn_chips.shown[:2]]
    services.slots[1] = slot("Ring 2", worn="Other Band")
    page.refresh()
    assert not page.worn_chips.shown and page.worn_name.full_text() == "Doom Knot"
    assert item_glance_text(NEW) is not None


def test_two_slots_open_a_menu_with_the_rows_slot_first(qtbot):
    services = LootServices(card())
    page = make(qtbot, services)
    stale = []
    page.data_stale.connect(lambda: stale.append(1))
    assert page.wear.toolTip() == "Record this as worn. Choose the slot"
    qtbot.keyClick(page.wear, Qt.Key.Key_Return)
    assert [a.text() for a in page.slot_menu.actions()] == [
        "Ring 2 · Doom Knot",
        "Ring 1 · Not known",
    ]
    assert services.equipped == []
    choose(page, "Ring 1")
    assert services.equipped == [("Ring 1", NEW)] and services.pair_gens == [7]
    assert stale == [1] and page.note.full_text() == "Saved"


def test_one_slot_writes_at_once_with_the_gen_of_the_shown_row(qtbot):
    services = LootServices(card(candidate_slots=(), slot="Ring 1"))
    page = make(qtbot, services)
    assert page.wear.toolTip() == "Record this as your worn Ring 1"
    services.pair_gen = 9  # the pair switched after the row became current
    qtbot.mouseClick(page.wear, Qt.MouseButton.LeftButton)
    assert services.pair_gens == [7]


def test_a_menu_for_a_replaced_card_writes_nothing(qtbot):
    services = LootServices(card())
    page = make(qtbot, services)
    page.wear.click()
    menu = page.slot_menu
    services.page = PageData(cards=(card(0, text=item("Late Band", "Ruby Ring")),))
    page.refresh()  # a newer copy took the card
    assert not menu.isVisible()
    menu.actions()[0].trigger()
    assert services.equipped == []


def test_changed_worn_item_asks_before_replacing(qtbot):
    services = LootServices(card())
    services.slots[1] = slot("Ring 2", item("Gale Loop", "Ruby Ring", life=40), "Gale Loop")
    page = make(qtbot, services)
    assert page.wear.text() == "Update Ring 2"
    assert page.note.full_text() == "Same item, new stats"
    assert "Ring 2. Replace?" in page.note.toolTip()
    page.wear.click()
    assert services.replaced == [("Ring 2", NEW)] and services.equipped == []
    assert services.pair_gens == [7]


def test_an_item_that_changed_after_the_button_was_drawn_is_not_overwritten(qtbot):
    services = LootServices(card(candidate_slots=(), slot="Ring 2"))
    page = make(qtbot, services)
    services.slots[1] = slot("Ring 2", item("Gale Loop", "Ruby Ring", life=40), "Gale Loop")
    page.wear.click()
    assert services.equipped == [] and services.replaced == []
    assert page.wear.text() == "Update Ring 2"


def test_the_same_item_already_worn_is_not_a_change(qtbot):
    services = LootServices(card())
    services.slots[1] = slot("Ring 2", NEW.replace("Item Class: Rings\n", ""), "Gale Loop")
    page = make(qtbot, services)
    assert page.wear.isHidden() and page.note.full_text() == "Worn: Ring 2"
    assert "Character" in page.note.toolTip() and "PoB" in page.note.toolTip()


def test_the_worn_note_names_the_slot_it_is_really_in(qtbot):
    services = LootServices(card())  # the check's own slot is Ring 2
    services.slots[0] = slot("Ring 1", NEW, "Gale Loop")
    page = make(qtbot, services)
    assert page.wear.isHidden() and page.note.full_text() == "Worn: Ring 1"


def test_stale_card_writes_nothing_and_says_so(qtbot):
    services = LootServices(card(candidate_slots=(), slot="Ring 1"))
    services.refusal = ("stale_card", "Card was for another pair")
    page = make(qtbot, services)
    stale = []
    page.data_stale.connect(lambda: stale.append(1))
    page.wear.click()
    assert services.equipped == [] and stale == []
    assert page.note.full_text() == "This was for another build"
    services.page = PageData()  # the new pair has nothing yet
    page.refresh()
    assert page.row is None and page.card.isHidden()


def test_filter_narrows_the_list_and_the_card_follows(qtbot):
    page = make(qtbot, LootServices(card(), card(2, "worse")))
    page.filter.buttons["worse"].click()
    assert page.card.accessibleName() == "Verdict: Worse · Likely" and page.row.id == 998


def test_empty_state(qtbot):
    page = make(qtbot, LootServices())
    assert page.empty.isVisible() and page.blank.isVisible() and page.card.isHidden()
    assert page.filter.buttons["all"].text() == "All 0"
    assert [k for k, b in page.filter.buttons.items() if b.isEnabled()] == ["all"]
    assert page.list.header.isHidden() and page.list.view.isHidden()
    assert visible_words(page.list) == words("Ctrl+C on an item in game")
    assert page.empty_hint.isHidden()


@pytest.mark.parametrize(
    ("status", "title"), [("none_active", "Choose a pair"), ("none_saved", "No character yet")]
)
def test_no_pair_shows_only_the_plate(qtbot, status, title):
    services = LootServices(card())
    services.state = PairState(status, None, None, ())
    page = make(qtbot, services)
    assert page.plate.isVisible() and page.plate.name.full_text() == title
    assert page.plate.mapTo(page, page.plate.rect().topLeft()).x() == 8
    assert not page.main.isVisible()
    assert not any(w.isVisible() for w in (page.card, page.worn, page.foot, page.empty))


def test_tab_order_and_budget(qtbot):
    cards = [card(i, "worse" if i % 2 else "better") for i in range(14)]
    page = make(qtbot, LootServices(*cards))
    page.wear.setFocus()
    qtbot.keyClick(page.wear, Qt.Key.Key_Tab)
    assert page.focusWidget() is page.wrong
    qtbot.keyClick(page.wrong, Qt.Key.Key_Tab)
    assert page.focusWidget() is page.trade
    qtbot.keyClick(page.trade, Qt.Key.Key_Tab)
    assert page.focusWidget() is page.filter.buttons["all"]
    qtbot.keyClick(page.focusWidget(), Qt.Key.Key_Tab)
    assert page.focusWidget() is page.list.view
    # the probe cannot see painted text: add the rows' names and the hero labels
    painted = words(" ".join(r.item_name for r in page.list.view.rows)) + ["DPS", "EHP"]
    assert len(visible_words(page) + painted) <= 72


@pytest.mark.parametrize("compact", [False, True])
def test_the_filter_words_are_whole(qtbot, compact):
    outcomes = ["better", "trade_off", "worse", "not_yet"] * 12
    page = make(qtbot, LootServices(*(card(i, o) for i, o in enumerate(outcomes))), compact)
    assert page.filter.width() <= page.main.width() - 14  # the bar's own padding
    trade_off = page.filter.buttons["trade_off"]  # the count goes to the tooltip when compact
    assert "12" in (trade_off.toolTip() if compact else trade_off.text())
    for b in page.filter.buttons.values():
        need = b.fontMetrics().horizontalAdvance(b.text()) + b.iconSize().width() * (
            not b.icon().isNull()
        )
        print(b.text(), b.width(), b.sizeHint().width(), need)
        assert b.width() >= need + 4, b.text()


# -- what it is worth ------------------------------------------------------------------------------


@pytest.mark.parametrize("compact", [False, True])
def test_the_price_stands_beside_the_trade_search(qtbot, monkeypatch, compact):
    priced = card(0, "worse")
    band = PriceBand(38.0, 38.0, 14, Confidence.LOW, "poe2scout", "2026-12-22T10:00:00+00:00")
    verdict = dataclasses.replace(priced.verdict, worth=band)
    page = make(qtbot, LootServices(dataclasses.replace(priced, verdict=verdict)), compact)
    assert page.worth.text() == "~38 ex · Unsure" and "poe2scout" in page.worth.toolTip()
    assert page.worth.width() >= page.worth.sizeHint().width()
    assert not page.worth.geometry().intersects(page.trade.geometry())
    opened = []
    monkeypatch.setattr(loot.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    page.trade.click()
    assert opened == ["https://example.invalid/trade"]


def test_an_item_without_a_known_price_says_nothing(qtbot):
    page = make(qtbot, LootServices(card(0, "worse")))
    assert page.worth.text() == "" and page.trade.isVisible()


# -- reviewed bugs ---------------------------------------------------------------------------------


def test_a_row_of_the_previous_pair_is_never_writable(qtbot):
    services = LootServices(card(), card(2, slot="Ring 1", candidate_slots=()))
    page = make(qtbot, services)
    services.pair_gen = 9  # switched; the list still shows the old pair's rows
    qtbot.keyClick(page.list.view, Qt.Key.Key_Down)
    page.wear.click()
    assert services.pair_gens == [7]


def test_resistances_that_only_add_up_the_same_ask_first(qtbot):
    def ring(*fire: int) -> str:
        return item("Gale Loop", "Ruby Ring", res=fire[0]) + f"+{fire[1]}% to Fire Resistance\n"

    services = LootServices(card(text=ring(27, 13)))
    services.slots[1] = slot("Ring 2", ring(25, 15), "Gale Loop")
    page = make(qtbot, services)
    assert page.wear.text() == "Update Ring 2"
    page.wear.click()
    assert services.replaced == [("Ring 2", ring(27, 13))] and services.equipped == []


def test_an_item_worn_in_one_ring_slot_cannot_be_recorded_in_the_other(qtbot):
    services = LootServices(card())
    page = make(qtbot, services)
    page.wear.click()
    services.slots[0] = slot("Ring 1", NEW, "Gale Loop")  # captured while the menu was open
    choose(page, "Ring 2")
    assert services.equipped == [] and services.replaced == []
    assert page.wear.isHidden()


@pytest.mark.parametrize("replace", [False, True])
def test_a_locked_database_saves_nothing_and_says_so(qtbot, replace):
    services = LootServices(card(candidate_slots=(), slot="Ring 2"))
    if replace:
        services.slots[1] = slot("Ring 2", item("Gale Loop", "Ruby Ring", life=40), "Gale Loop")

    def locked(*_a, **_kw):
        raise sqlite3.OperationalError("database is locked")

    services.mark_equipped = services.confirm_worn_replacement = locked
    page = make(qtbot, services)
    stale = []
    page.data_stale.connect(lambda: stale.append(1))
    page.wear.click()
    assert page.note.full_text() == "Not saved, try again" and stale == []
    assert page.wear.isVisible()


# -- reviewed looks --------------------------------------------------------------------------------


def test_the_heading_says_replaces_only_while_that_item_is_worn(qtbot):
    services = LootServices(card())
    page = make(qtbot, services)
    assert page.worn_head.title.text() == "Replaces"
    services.slots[1] = slot("Ring 2", NEW, "Gale Loop")
    page.refresh()
    assert page.worn_head.title.text() == "Compared with"
    assert page.worn.accessibleName() == "The item it was compared with"


def test_one_slot_needs_no_ellipsis(qtbot):
    page = make(qtbot, LootServices(card(candidate_slots=(), slot="Ring 1")))
    assert page.wear.text() == "I'm wearing this"
    two = make(qtbot, LootServices(card()))
    assert two.wear.text() == "I'm wearing this…"


def test_a_life_gain_is_not_painted_red(qtbot):
    page = make(qtbot, LootServices(card()))
    life = next(v for v, label in page.chips.cells if "ife" in label.text())
    assert BONE in life.styleSheet()


def test_the_numbers_span_the_card_without_moving(qtbot):
    page = make(qtbot, LootServices(card()))
    assert (page.hero.x(), page.hero.width()) == (0, page.card.width())
    assert page.hero.dps.x() == 11
    assert page.hero.ehp.geometry().right() + 1 == page.card.width() - 12


def test_the_button_rings_for_the_keyboard_only(qtbot):
    services = LootServices(card(candidate_slots=(), slot="Ring 1"))
    services.refusal = ("x", "no")  # the button stays, so its focus can be looked at
    page = make(qtbot, services)
    page.activateWindow()
    qtbot.waitUntil(page.isActiveWindow)
    assert not page.wear.focus_visible
    qtbot.mouseClick(page.wear, Qt.MouseButton.LeftButton)
    assert not page.wear.focus_visible
    page.list.view.setFocus()
    qtbot.keyClick(page.list.view, Qt.Key.Key_Backtab)
    page.wear.setFocus(Qt.FocusReason.TabFocusReason)
    assert page.wear.focus_visible


def test_a_button_that_goes_away_leaves_no_ring_behind(qtbot):
    services = LootServices(card(candidate_slots=(), slot="Ring 1"))
    page = make(qtbot, services)
    page.activateWindow()
    qtbot.waitUntil(page.isActiveWindow)

    def wear(slot, text, pair_gen=None):
        services.slots[0] = globals()["slot"](slot, text, "Gale Loop")

    services.mark_equipped = wear
    qtbot.mouseClick(page.wear, Qt.MouseButton.LeftButton)
    assert page.wear.isHidden() and QApplication.focusWidget() is page.list.view
    assert not page.list.view.focus_visible


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("note", ["Same item, new stats", "Not saved, try again", "Worn"])
def test_the_foot_notes_are_whole_beside_the_longest_button(qtbot, compact, note):
    # conftest loads the bundled fonts, so these are the widths the app draws
    held = "Weapon 1 Swap"
    label = "Weapon set 2: main hand"
    services = LootServices(card(candidate_slots=(), slot=held))
    worn = NEW if note == "Worn" else item("Gale Loop", "Ruby Ring", life=40)
    services.slots = [SlotView(held, label, name="Gale Loop", rarity="Rare", item_text=worn)]

    def locked(*_a, **_kw):
        raise sqlite3.OperationalError("database is locked")

    services.confirm_worn_replacement = locked
    if note != "Worn":  # a ring never matches a weapon slot: only the width is under test
        services.worn_match = lambda _text: WornMatch("changed", held, (held,))
    page = make(qtbot, services, compact)
    button_at = page.wear.mapTo(page, page.wear.rect().topLeft())
    if note == "Not saved, try again":
        page.wear.click()
        # a second try is under the same pointer
        assert page.wear.mapTo(page, page.wear.rect().topLeft()) == button_at
    text = f"Worn: {label}" if note == "Worn" else note
    QApplication.processEvents()
    assert page.note.full_text() == text == page.note.text()
    assert page.note.fontMetrics().horizontalAdvance(text) <= page.note.width()
    assert page.foot.rect().contains(page.note.geometry())
    assert page.foot.rect().contains(page.method.geometry())
    assert not page.note.geometry().intersects(page.method.geometry())
    if note != "Worn":
        assert page.wear.text() == f"Update {label}"
        assert page.foot.rect().contains(page.wear.geometry())
        assert not page.note.geometry().intersects(page.wear.geometry())
    assert page.foot.geometry().bottom() < SIZES[compact][1] - 8
    assert page.worn_chips.geometry().bottom() < page.worn.height()


def test_a_compared_item_no_longer_worn_says_where_it_was(qtbot):
    services = LootServices(card())
    page = make(qtbot, services)
    assert page.worn_sub.full_text() == "Ring 2 · Rare"
    services.slots[1] = slot("Ring 2", NEW, "Gale Loop")
    page.refresh()
    assert page.worn_sub.full_text() == "Was in Ring 2 · Rare"


@pytest.mark.parametrize("compact", [False, True])
def test_the_empty_count_keeps_its_words_close(qtbot, compact):
    page = make(qtbot, LootServices(), compact)
    count = page.empty_count
    word = next(w for w in page.empty.findChildren(QLabel) if w.text() == "items checked")
    assert count.height() >= count.sizeHint().height()  # the "0" is not cut to get there
    assert word.y() - (count.y() + count.height()) <= -6


# -- main skill -----------------------------------------------------------------------------------


def line_text(page: LootPage) -> str:
    return "".join(piece[1] for piece in page.hero.line.pieces)


@pytest.mark.parametrize("compact", [False, True])
def test_a_named_row_shows_its_skill_and_extras(qtbot, compact):
    named = card(dps_pct=-2.0, main_skill="Ice Shot", extra_dps=(("Snipe", -3.0), ("Spark", 1.0)))
    page = make(qtbot, LootServices(card(2), named), compact)
    plain, height = page.grab().toImage(), page.hero.height()
    assert not page.hero.line.isVisible() and page.hero.dps.show_label
    qtbot.keyClick(page.list.view, Qt.Key.Key_Down)
    assert line_text(page) == "Ice Shot· DPSSnipe −3% · Spark +1%"
    assert [c for _, t, _, c in page.hero.line.pieces if t.strip() in ("−3%", "+1%")] == [BAD, GOOD]
    assert page.hero.line.accessibleName() == "Ice Shot DPS −2%. Snipe −3%. Spark +1%."
    assert page.hero.line.focusPolicy() == Qt.FocusPolicy.NoFocus and page.hero.line.caret is None
    assert page.hero.height() == height and not page.hero.dps.show_label
    assert page.hero.line.area.right() < page.hero.ehp.geometry().right()
    qtbot.keyClick(page.list.view, Qt.Key.Key_Up)  # a row without a name: exactly as before
    assert not page.hero.line.isVisible() and page.hero.dps.show_label
    assert page.grab().toImage() == plain


def test_an_extra_with_an_unknown_percent_is_a_dash(qtbot):
    page = make(qtbot, LootServices(card(main_skill="Ice Shot", extra_dps=(("Snipe", None),))))
    assert line_text(page) == "Ice Shot· DPSSnipe –"


@pytest.mark.parametrize("compact", [False, True])
def test_a_very_long_skill_name_is_elided_before_the_unit(qtbot, compact):
    long = "Lightning Conduit of the Endlessly Drowned Choir and Its Echoes"
    extras = (("Snipe", -3.0), ("Spark", 1.0))
    page = make(qtbot, LootServices(card(main_skill=long, extra_dps=extras)), compact)
    name, *rest = [piece[1] for piece in page.hero.line.pieces]
    assert name.endswith("…") and "· DPS" in rest
    assert page.hero.line.area.right() < page.hero.ehp.geometry().right()
    assert page.hero.height() == (67 if compact else 89)
    assert page.hero.line.toolTip() == f"{long}\nSnipe −3%\nSpark +1%"
