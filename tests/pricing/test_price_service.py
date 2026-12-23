"""Bulk prices: fetching, the cache, backing off, and what worth() says."""

import json
import threading
import time

import pytest
from pricehelpers import (
    EMPTY,
    LAST_MODIFIED,
    LEAGUE,
    currency,
    edited,
    item,
    offline,
    scout_answer,
    unique,
)

from poecoach.core.models import Confidence, PriceBand, RareTier
from poecoach.engine.manager import _UA
from poecoach.pricing import scout

DIVINE = currency("Divine Orb")
HEADHUNTER = unique("Headhunter", "Heavy Belt")


def test_refresh_then_worth(setup):
    s = setup.service()
    assert s.worth(DIVINE) is None
    assert s.refresh_due()

    result = s.refresh()

    assert result.error is None
    assert set(result.updated) == set(scout.CATEGORIES)
    assert s.league == LEAGUE
    assert "Standard" in s.leagues
    divine = s.worth(DIVINE)
    assert isinstance(divine, PriceBand)
    assert divine.median == pytest.approx(312.62, abs=0.01)
    assert (divine.unit, divine.source) == ("ex", "poe2scout")
    assert divine.confidence is Confidence.HIGH
    # the hour the source says the price is from, not the time we fetched it
    assert divine.as_of == "2026-12-23T03:00:00+00:00"
    hh = s.worth(HEADHUNTER)
    assert hh.low == hh.median == pytest.approx(110192.57, abs=0.01)
    assert (hh.count, hh.as_of) == (261, "2026-12-22T00:00:00+00:00")
    assert s.worth(item("25_currency_uncut_gem")).median > 0


def test_refresh_works_from_another_thread(setup):
    s = setup.service()
    results = []
    worker = threading.Thread(target=lambda: results.append(s.refresh()))
    worker.start()
    worker.join()
    assert results[0].error is None
    assert s.worth(DIVINE) is not None


def test_low_listing_counts_are_not_confident(setup):
    s = setup.service()
    s.refresh()
    assert s.worth(unique("The Gnashing Sash", "Wide Belt")).confidence is Confidence.NONE
    assert s.worth(currency("Transmutation Shard")).confidence is Confidence.NONE


def test_changed_uniques_are_low_confidence(setup):
    s = setup.service()
    s.refresh()
    for flag in ("Corrupted", "Mirrored"):
        assert s.worth(unique("Headhunter", "Heavy Belt", flag)).confidence is Confidence.LOW


def test_unknown_and_unpriced_items_have_no_worth(setup):
    s = setup.service()
    s.refresh()
    assert s.worth(unique("Not A Real Unique", "Heavy Belt")) is None
    assert s.worth(currency("Headhunter")) is None  # a unique's name is not a currency
    assert s.worth(item("13_helmet_normal")) is None
    assert s.worth(item("gem_essence_drain")) is None


def test_items_without_a_price_are_skipped(setup):
    def change(data):
        data["Items"][0]["CurrentPrice"] = 0
        data["Items"][1]["CurrentPrice"] = None

    names = [i["Text"] for i in json.loads(edited("scout_currency.json", change))["Items"][:2]]
    body = edited("scout_currency.json", change)
    setup.web.answer = lambda r: (
        (200, {}, body) if "category=currency&" in r.full_url else scout_answer(r)
    )
    s = setup.service()
    s.refresh()
    assert [s.worth(currency(n)) for n in names] == [None, None]
    assert s.worth(currency("Exalted Orb")).median == 1


def test_no_recent_log_makes_the_price_old(setup):
    def change(data):
        for i in data["Items"]:
            i["PriceLogs"] = [None] * 7

    body = edited("scout_uniques_accessory.json", change)
    setup.web.answer = lambda r: (
        (200, {}, body) if "category=accessory&" in r.full_url else scout_answer(r)
    )
    s = setup.service()
    s.refresh()
    band = s.worth(HEADHUNTER)
    assert band.as_of.startswith("2026-12-16")  # at least 7 days old
    assert band.confidence is Confidence.LOW


def test_a_rare_never_gets_a_number(setup):
    s = setup.service()
    s.refresh()
    for name in ("01_ring_rare_advanced", "08_staff_rare_copy", "05_wand_rare_unidentified"):
        tier = s.worth(item(name))
        assert isinstance(tier, RareTier)
        assert not any(isinstance(v, (int, float)) for v in tier.to_dict().values())


def test_one_fetch_per_hour(setup):
    s = setup.service()
    s.refresh()
    first = len(setup.web.requests)
    assert len(set(setup.web.urls)) == first == 1 + len(scout.CATEGORIES)

    setup.clock.forward(minutes=59)
    assert not s.refresh_due()
    s.refresh()
    setup.service().refresh()  # an app restart doesn't reset it
    assert len(setup.web.requests) == first

    setup.clock.forward(minutes=2)
    assert s.refresh_due()
    s.refresh()
    again = setup.web.urls[first:]
    assert len(again) == 1 + len(scout.CURRENCY_CATEGORIES)
    assert not any("/Uniques/" in u for u in again)  # uniques wait 6 hours

    setup.clock.forward(hours=5)
    s.refresh()
    assert any("/Uniques/" in u for u in setup.web.urls)


def test_not_modified_keeps_the_rows(setup):
    s = setup.service()
    s.refresh()
    before = s.worth(DIVINE)
    setup.clock.forward(hours=1)
    setup.web.requests.clear()

    result = s.refresh()

    assert result == type(result)()  # nothing updated, no error
    sent = [r.get_header("If-modified-since") for r in setup.web.requests]
    assert sent == [LAST_MODIFIED] * len(sent) and sent
    assert s.worth(DIVINE) == before
    assert not s.refresh_due()
    assert {r[0] for r in setup.rows("SELECT status FROM http_cache")} == {200, 304}


def test_etag_is_sent_back_as_if_none_match(setup):
    def answer(req):
        if req.get_header("If-none-match") == 'W/"abc"':
            return 304, {}, b""
        status, _, body = scout_answer(req)
        return status, {"ETag": 'W/"abc"'}, body

    setup.web.answer = answer
    s = setup.service()
    s.refresh()
    setup.clock.forward(hours=1)
    assert s.refresh().updated == ()
    assert setup.web.requests[-1].get_header("If-none-match") == 'W/"abc"'


def test_second_page_is_fetched_and_survives_a_304(setup):
    def two_pages(data):
        data["Pages"] = 2

    page1 = edited("scout_uniques_accessory.json", two_pages)

    def answer(req):
        if "category=armour&" in req.full_url and not req.get_header("If-modified-since"):
            return 200, {"Last-Modified": LAST_MODIFIED}, page1
        return scout_answer(req)

    setup.web.answer = answer
    s = setup.service()
    s.refresh()
    armour = [u for u in setup.web.urls if "category=armour&" in u]
    assert ["page=1" in armour[0], "page=2" in armour[1], len(armour)] == [True, True, 2]
    setup.web.requests.clear()
    setup.clock.forward(hours=6)
    s.refresh()
    assert len([u for u in setup.web.urls if "category=armour&" in u]) == 2


def test_a_failed_second_page_is_tried_again_after_an_hour(setup):
    def two_pages(data):
        data["Pages"] = 2

    page1 = edited("scout_uniques_accessory.json", two_pages)

    def answer(req):
        if "category=armour&page=2&" in req.full_url:
            return 500, {}, b""
        if "category=armour&" in req.full_url:
            return 200, {}, page1
        return scout_answer(req)

    setup.web.answer = answer
    s = setup.service()
    assert s.refresh().error == "HTTP 500"
    setup.web.answer = scout_answer
    setup.clock.forward(hours=1)
    assert "armour" in s.refresh().updated  # not hidden for 6 hours by page 1's success


def test_offline_uses_the_cache_with_its_age(setup):
    setup.service().refresh()
    setup.web.answer = offline
    setup.clock.forward(hours=30)

    s = setup.service()  # restarted, offline
    result = s.refresh()

    assert result.error.startswith("no answer")
    assert s.league == LEAGUE
    band = s.worth(DIVINE)
    assert band.as_of == "2026-12-23T03:00:00+00:00"  # not refreshed, so the age keeps growing
    assert band.confidence is Confidence.HIGH
    setup.clock.forward(days=4)
    assert s.worth(DIVINE).confidence is Confidence.LOW


def test_offline_retries_after_five_minutes_not_an_hour(setup):
    setup.web.answer = offline
    s = setup.service()
    s.refresh()
    assert len(setup.web.requests) == 1
    assert not s.refresh_due()
    s.refresh()
    assert len(setup.web.requests) == 1
    setup.clock.forward(minutes=5)
    setup.web.answer = scout_answer
    assert s.refresh_due()
    assert s.refresh().error is None


@pytest.mark.parametrize("status", [403, 429, 500, 503])
def test_a_failing_source_is_left_alone(setup, status):
    s = setup.service()
    s.refresh()
    setup.clock.forward(hours=1)
    setup.web.requests.clear()
    setup.web.answer = lambda r: (status, {}, b"")

    assert s.refresh().error == f"HTTP {status}"
    assert len(setup.web.requests) == 1  # stopped at the first failure
    for service in (s, setup.service()):  # also after a restart
        assert not service.refresh_due()
        service.refresh()
    assert len(setup.web.requests) == 1
    assert s.worth(DIVINE) is not None

    setup.clock.forward(hours=1)
    assert s.refresh_due()


def test_retry_after_longer_than_an_hour_is_obeyed(setup):
    setup.web.answer = lambda r: (429, {"Retry-After": "7200"}, b"")
    s = setup.service()
    s.refresh()
    setup.clock.forward(minutes=119)
    assert not s.refresh_due()
    setup.clock.forward(minutes=1)
    assert s.refresh_due()


@pytest.mark.parametrize(
    "body",
    [b"<html>", b"\xff\xfe", b"[]", b"null", b'{"Items": [{}], "Pages": 1}', b'{"Items": 3}'],
)
def test_malformed_prices_keep_the_old_ones(setup, body):
    s = setup.service()
    s.refresh()
    before = s.worth(DIVINE)
    setup.clock.forward(hours=1)
    setup.web.answer = lambda r: (
        (200, {"ETag": '"bad"'}, body) if "ByCategory" in r.full_url else scout_answer(r)
    )

    assert s.refresh().error
    assert s.worth(DIVINE) == before
    assert not s.refresh_due()
    assert setup.rows("SELECT 1 FROM http_cache WHERE etag = '\"bad\"'") == []


@pytest.mark.parametrize("body", [b"nope", b"[]", b"{}", b"[1]", b'[{"Value": "x"}]'])
def test_malformed_league_list(setup, body):
    setup.web.answer = lambda r: (200, {}, body)
    s = setup.service()
    assert s.refresh().error
    assert len(setup.web.requests) == 1
    assert s.league is None


def test_one_broken_category_does_not_starve_the_others(setup):
    first = scout.CATEGORIES[0]
    setup.web.answer = lambda r: (
        (500, {}, b"") if f"category={first}&" in r.full_url else scout_answer(r)
    )
    s = setup.service()
    assert s.refresh().updated == ()
    setup.clock.forward(hours=1)
    result = s.refresh()
    assert set(result.updated) == set(scout.CATEGORIES) - {first}
    assert result.error == "HTTP 500"


def test_wrong_league_override_sends_nothing_and_shows_nothing(setup):
    s = setup.service()
    s.refresh()
    sent = len(setup.web.requests)
    s.league = "No Such League"
    assert s.worth(DIVINE) is None  # never another league's price
    assert not s.refresh_due()
    assert "unknown league" in s.refresh().error
    assert len(setup.web.requests) == sent

    s.league = None
    assert s.league == LEAGUE
    assert s.worth(DIVINE) is not None


def test_wrong_league_before_the_list_is_known_asks_once(setup):
    setup.service().refresh()
    s = setup.service(league="No Such League")
    sent = len(setup.web.requests)
    assert s.refresh().error == "HTTP 400"
    s.refresh()
    assert len(setup.web.requests) == sent + 1
    s.league = LEAGUE  # correcting it works at once
    assert s.worth(DIVINE) is not None


def test_override_picks_another_real_league(setup):
    def answer(req):
        if "/Standard/" in req.full_url:
            return 200, {}, EMPTY
        return scout_answer(req)

    setup.web.answer = answer
    s = setup.service(league="Standard")
    assert s.refresh().error is None
    assert s.league == "Standard"
    assert not any("Conquerors" in u for u in setup.web.urls)


def test_requests_are_honest_and_carry_no_cookie(setup):
    setup.web.answer = lambda r: (lambda a: (a[0], {**a[1], "Set-Cookie": "session=1"}, a[2]))(
        scout_answer(r)
    )
    s = setup.service()
    s.refresh()
    setup.clock.forward(hours=1)
    s.refresh()
    for req in setup.web.requests:
        names = {k.lower() for k, _ in req.header_items()}
        assert "cookie" not in names
        assert req.get_header("User-agent") == _UA
        assert req.get_method() == "GET"
        assert req.host == "api.poe2scout.com"


def test_worth_is_a_fast_lookup(setup):
    s = setup.service()
    s.refresh()
    items = [DIVINE, HEADHUNTER, item("23_crossbow_rare_advanced_runes_corrupted")]
    sent = len(setup.web.requests)
    s.cache.close()  # worth() must not need the database
    start = time.perf_counter()
    for _ in range(100):
        for one in items:
            s.worth(one)
    assert (time.perf_counter() - start) / 300 < 0.005
    assert s.cache._conn is None
    assert len(setup.web.requests) == sent


def test_trade_currency_codes(setup):
    s = setup.service()
    assert s.to_exalted("exalted") == 1
    assert s.to_exalted("divine") is None
    s.refresh()
    assert s.to_exalted("divine") == pytest.approx(312.62, abs=0.01)
    assert s.to_exalted("greater-chaos-orb") == pytest.approx(33.17, abs=0.01)
    assert s.to_exalted("no-such-orb") is None
