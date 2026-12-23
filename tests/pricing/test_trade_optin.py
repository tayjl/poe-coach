"""The opt-in trade search. Synthetic answers: this endpoint was never called."""

import json
from pathlib import Path

import pytest
from pricehelpers import FIXTURES, LEAGUE, Web, item, offline, unique

from poecoach.core.models import Confidence
from poecoach.engine.manager import _UA
from poecoach.pricing import trade_optin
from poecoach.pricing.trade_optin import TradeRefused, TradeSearch, rate_wait

RARE = item("11_body_rare_advanced")
LIMITS = {
    "X-Rate-Limit-Policy": "trade-search-request-limit",
    "X-Rate-Limit-Rules": "Ip",
    "X-Rate-Limit-Ip": "5:10:60,15:60:300",
    "X-Rate-Limit-Ip-State": "1:10:0,1:60:0",
}


def listing(amount, code="exalted"):
    return {"id": "a", "listing": {"price": {"type": "~price", "amount": amount, "currency": code}}}


class Site:
    """Answers the search and the fetch; a test changes what it needs."""

    def __init__(self):
        self.ids = [f"id{n}" for n in range(12)]
        self.rows = [listing(n) for n in range(1, 11)]
        self.search = (200, LIMITS, None)
        self.fetch = (200, LIMITS, None)

    def __call__(self, req):
        if "/api/trade2/search/" in req.full_url:
            status, headers, body = self.search
            found = {"id": "Q1", "result": self.ids, "total": len(self.ids)}
            return status, headers, body or json.dumps(found).encode()
        status, headers, body = self.fetch
        return status, headers, body or json.dumps({"result": self.rows}).encode()


@pytest.fixture
def site():
    return Site()


@pytest.fixture
def web(site):
    return Web(site)


@pytest.fixture
def prices(setup):
    service = setup.service()
    service.refresh()
    return service


def refused(search, one=RARE):
    with pytest.raises(TradeRefused) as e:
        search.search(one)
    return e.value


def test_off_by_default_and_sends_nothing(prices, web):
    search = TradeSearch(prices, opener=web)
    assert refused(search).reason == "disabled"
    search.enabled = True
    search.enabled = False
    assert refused(search).reason == "disabled"
    assert web.requests == []


def test_nothing_else_in_the_package_reaches_the_trade_site(setup, prices):
    prices.worth(RARE)
    setup.clock.forward(hours=7)
    prices.refresh()
    assert not any("pathofexile" in u for u in setup.web.urls)


def test_one_search_and_one_fetch_per_call(prices, web):
    band = TradeSearch(prices, enabled=True, opener=web).search(RARE)

    assert [r.get_method() for r in web.requests] == ["POST", "GET"]
    search, fetch = web.requests
    assert search.full_url == (
        "https://www.pathofexile.com/api/trade2/search/poe2/Conquerors%20of%20Wraeclast"
    )
    assert json.loads(search.data)["query"]["stats"][0]["filters"]
    assert fetch.full_url.endswith(f"/fetch/{','.join(f'id{n}' for n in range(10))}"
                                   "?query=Q1&realm=poe2")  # fmt: skip
    assert (band.low, band.median, band.count) == (3, 5.5, 10)
    assert (band.confidence, band.source) == (Confidence.HIGH, "trade site")


def test_no_cookie_ever_and_an_honest_user_agent(prices, web, site):
    site.search = (200, {**LIMITS, "Set-Cookie": "POESESSID=abc"}, None)
    search = TradeSearch(prices, enabled=True, opener=web)
    search.search(RARE)
    search.search(RARE)
    assert len(web.requests) == 4
    for req in web.requests:
        assert "cookie" not in {k.lower() for k, _ in req.header_items()}
        assert "POESESSID" not in str(req.header_items())
        assert req.get_header("User-agent") == _UA


@pytest.mark.parametrize(
    ("count", "confidence"),
    [(10, Confidence.HIGH), (9, Confidence.LOW), (3, Confidence.LOW), (2, Confidence.NONE)],
)
def test_confidence_follows_the_number_of_prices(prices, web, site, count, confidence):
    site.rows = [listing(5)] * count
    band = TradeSearch(prices, enabled=True, opener=web).search(RARE)
    assert (band.count, band.confidence) == (count, confidence)


def test_other_currencies_are_converted_or_left_out(prices, web, site):
    site.rows = [
        listing(1, "divine"),
        listing(10, "chaos"),
        listing(400),
        listing(5, "no-such-orb"),
        {"id": "b", "listing": {}},
        None,
    ]
    band = TradeSearch(prices, enabled=True, opener=web).search(RARE)
    assert band.count == 3
    assert band.low == pytest.approx(113.39, abs=0.01)
    assert band.median == pytest.approx(312.62, abs=0.01)


def test_no_listings_is_no_price(prices, web, site):
    site.ids = []
    assert TradeSearch(prices, enabled=True, opener=web).search(RARE) is None
    assert len(web.requests) == 1


@pytest.mark.parametrize("status", [403, 429])
@pytest.mark.parametrize("step", ["search", "fetch"])
def test_403_and_429_switch_it_off_for_the_session(setup, prices, web, site, status, step):
    setattr(site, step, (status, {"Retry-After": "10"}, b"{}"))
    search = TradeSearch(prices, enabled=True, opener=web)
    assert refused(search).reason == "off"
    assert search.off_for_session
    sent = len(web.requests)

    setup.clock.forward(days=1)
    search.enabled = False
    search.enabled = True  # toggling the setting doesn't bring it back
    assert refused(search).reason == "off"
    assert len(web.requests) == sent


def test_a_reached_limit_is_waited_out(setup, prices, web, site):
    site.search = (200, {**LIMITS, "X-Rate-Limit-Ip-State": "5:10:0,5:60:0"}, None)
    search = TradeSearch(prices, enabled=True, opener=web)
    search.search(RARE)
    sent = len(web.requests)
    e = refused(search)
    assert (e.reason, e.wait_s) == ("wait", 10)
    assert len(web.requests) == sent
    setup.clock.forward(seconds=10)
    search.search(RARE)
    assert len(web.requests) == sent + 2


@pytest.mark.parametrize(
    ("state", "wait"),
    [("1:10:0,1:60:0", 0), ("5:10:0,5:60:0", 10), ("2:10:0,15:60:0", 60), ("6:10:60,6:60:0", 60)],
)
def test_rate_headers(state, wait):
    headers = {k.lower(): v for k, v in LIMITS.items()} | {"x-rate-limit-ip-state": state}
    assert rate_wait(headers) == wait


def test_rate_headers_missing_or_unreadable():
    assert rate_wait({}) == 0
    assert rate_wait({"x-rate-limit-rules": "Ip"}) == 60
    assert rate_wait({"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "a:b:c",
                      "x-rate-limit-ip-state": "1:2:3"}) == 60  # fmt: skip


@pytest.mark.parametrize("body", [b"<html>", b"[]", b"{}", b'{"id": "Q", "result": 5}'])
def test_a_malformed_answer_is_a_plain_failure(prices, web, site, body):
    site.search = (200, LIMITS, body)
    search = TradeSearch(prices, enabled=True, opener=web)
    assert refused(search).reason == "failed"
    assert not search.off_for_session


def test_offline_is_a_plain_failure(prices):
    assert refused(TradeSearch(prices, enabled=True, opener=Web(offline))).reason == "failed"


def test_unsuitable_items_send_nothing(prices, web):
    search = TradeSearch(prices, enabled=True, opener=web)
    for one in (unique("Headhunter", "Heavy Belt"), item("05_wand_rare_unidentified")):
        assert refused(search, one).reason == "unsuitable"
    assert web.requests == []


def test_every_call_is_recorded(setup, prices, web, site):
    search = TradeSearch(prices, enabled=True, opener=web)
    search.search(RARE)
    site.search = (429, {"Retry-After": "60"}, b"{}")
    refused(search)
    refused(search)  # refused before sending, so not a search
    rows = setup.rows("SELECT ts, query_hash, status, rate_state FROM trade_searches ORDER BY id")
    assert [r[2] for r in rows] == [200, 429]
    assert rows[0][1] == rows[1][1] and len(rows[0][1]) == 64
    assert "x-rate-limit-ip-state=1:10:0,1:60:0" in rows[0][3]
    assert "retry-after=60" in rows[1][3]
    assert LEAGUE not in str(rows)


def test_the_wording_is_the_agreed_one():
    text = (Path(FIXTURES).parents[1] / "docs/design/architecture.md").read_text(encoding="utf-8")
    assert f'- Toggle label: "{trade_optin.TOGGLE_LABEL}".' in text
    assert f'- Help text, always visible: "{trade_optin.HELP_TEXT}"' in text
    assert f"`{trade_optin.CONFIRM_ON}` and `{trade_optin.CONFIRM_OFF}`" in text
