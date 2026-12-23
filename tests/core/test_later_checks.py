"""After the first answer, on the real engine: certainty checks, best stats, a second item."""

import threading
import time
from dataclasses import replace

import pytest
from calc.test_second_pass import JANE, ring
from core.test_services import _item, env  # noqa: F401

from poecoach.calc.pairs_search import Partner
from poecoach.core.models import Certainty, Outcome
from poecoach.core.services import PairError, Services
from poecoach.ingest.pobcode import encode_pob_code

pytestmark = pytest.mark.pob

LOW = ring("+37 to maximum Life", "60% increased Damage while on Low Life")
RINGS = ("Ring 1", "Ring 2")


@pytest.fixture
def s(env):  # noqa: F811
    s = Services(**{**env, "engine_root": None})
    s.create_pair("TestLich", activate=True)
    s.tick()
    s.paste_pob_code(encode_pob_code(JANE))
    yield s
    s.close()


def count(s, fn):
    seen, real = [], s._client.eval_item
    s._client.eval_item = lambda *a, **k: (seen.append(k), real(*a, **k))[1]
    try:
        return fn(), len(seen)
    finally:
        del s._client.eval_item


def test_second_pass(s):
    card = s.check_item(LOW, s.evaluate_item_text(LOW))
    a = card.verdict.answer
    assert not a.checks_done and a.certainty is not Certainty.SURE
    final, calls = count(s, lambda: s.finish_checks(card))
    b = final.verdict.answer
    assert (b.outcome, b.slot, b.checks_done, calls) == (a.outcome, a.slot, True, 1)
    assert s.last_card() is final and s.finish_checks(final) is final
    assert s.recent_cards()[0].verdict == final.verdict


def test_a_new_copy_ends_it(s):
    card = s.check_item(LOW, s.evaluate_item_text(LOW))
    newer = s.evaluate_item_text(_item("01"))
    got, calls = count(s, lambda: s.finish_checks(card))
    assert got is card and calls == 0 and s.last_card() is newer


def test_best_stats_cache_and_cancel(s):
    s.check_item(LOW, s.evaluate_item_text(LOW))
    none, few = count(s, lambda: s.best_stats("Ring 1", iter([True] * 5 + [False]).__next__))
    ranking, calls = count(s, lambda: s.best_stats("Ring 1", lambda: True))
    again, zero = count(s, lambda: s.best_stats("Ring 1", lambda: True))
    assert none is None and few == 4 and 4 < calls <= 40 and zero == 0 and again is ranking


def test_a_copy_gets_in_during_a_ranking(s):
    s.check_item(LOW, s.evaluate_item_text(LOW))
    out = {}
    t = threading.Thread(target=lambda: out.update(r=s.best_stats("Weapon 1", lambda: True)))
    t.start()
    time.sleep(0.03)
    card = s.check_item(_item("01"), s.evaluate_item_text(_item("01")))
    t.join()
    assert card.verdict.dps_pct is not None and out["r"].gains


def test_ranking_first_still_stores_the_build_stats(s):
    assert s.build_stats() is None
    assert s.best_stats("Ring 1", lambda: True).gains
    assert s.build_stats() is not None


def test_pair(s):
    text = ring("+1 to Level of all Spell Skills", "-110 to maximum Life")
    card = s.check_item(text, s.evaluate_item_text(text))
    fix = ring("+110 to maximum Life", "+20% to all Elemental Resistances").replace("Doom", "Life")
    pair, calls = count(s, lambda: s.what_would_work(card, (Partner("Life Loop", fix, RINGS),)))
    assert pair is not None and calls <= 24


FIX = ring("+110 to maximum Life", "+20% to all Elemental Resistances").replace("Doom", "Life")
BROKEN = ring("+1 to Level of all Spell Skills", "-110 to maximum Life")


def test_a_ring_copied_before_is_tried_beside_this_one(s):
    s.check_item(FIX, s.evaluate_item_text(FIX))
    card = s.check_item(BROKEN, s.evaluate_item_text(BROKEN))
    assert card.fixable
    pair = s.what_would_work(card)
    assert pair is not None and pair.partner.startswith("Life")


def test_a_weapon_copied_before_is_tried_in_the_compared_set_only(s):
    s.check_item(_item("06"), s.evaluate_item_text(_item("06")))  # a wand
    (row,) = s.recent_cards()
    assert "Weapon 1 Swap" in row.candidate_slots  # what its card offers to save it in
    liked = replace(row.verdict.answer, outcome=Outcome.BETTER)
    s.recent_cards = lambda: [replace(row, verdict=replace(row.verdict, answer=liked))]
    card = s.check_item(BROKEN, s.evaluate_item_text(BROKEN))
    assert [p.slots for p in s._partners(card)] == [("Weapon 1", "Weapon 2")]


def test_nothing_copied_before_finds_nothing(s):
    card = s.check_item(BROKEN, s.evaluate_item_text(BROKEN))
    assert s.what_would_work(card) is None


def test_an_older_card_is_not_searched(s):
    card = s.check_item(BROKEN, s.evaluate_item_text(BROKEN))
    s.evaluate_item_text(_item("01"))
    with pytest.raises(PairError, match="Copy the item again"):
        s.what_would_work(card)
