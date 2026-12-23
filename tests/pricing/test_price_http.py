"""The request helper: limits, gzip, no redirects, no cookies."""

import gzip
import urllib.request
from datetime import UTC, datetime
from email.message import Message

import pytest
from pricehelpers import Web

from poecoach.pricing import http
from poecoach.pricing.http import BadAnswer, NoAnswer, Response, retry_after, send

URL = "https://example.test/x"


def web(status=200, headers=None, body=b""):
    return Web(lambda _: (status, headers or {}, body))


def test_gzip_is_unpacked():
    assert send(URL, web(headers={"Content-Encoding": "gzip"}, body=gzip.compress(b"hi"))).body == (
        b"hi"
    )


def test_gzip_bomb_and_plain_oversize_are_refused(monkeypatch):
    monkeypatch.setattr(http, "_MAX_BYTES", 1000)
    bomb = gzip.compress(b"0" * 1_000_000)
    with pytest.raises(BadAnswer):
        send(URL, web(headers={"Content-Encoding": "gzip"}, body=bomb))
    with pytest.raises(BadAnswer):
        send(URL, web(body=b"0" * 1001))


def test_corrupt_or_cut_gzip_is_refused():
    for body in (b"not gzip", gzip.compress(b"hello" * 100)[:-10]):
        with pytest.raises(BadAnswer):
            send(URL, web(headers={"Content-Encoding": "gzip"}, body=body))


def test_a_slow_answer_is_given_up(monkeypatch):
    monkeypatch.setattr(http, "_TOTAL_TIMEOUT", -1)
    with pytest.raises(NoAnswer):
        send(URL, web(body=b"x"))


def test_only_https():
    with pytest.raises(ValueError):
        send("http://example.test/x", web())


def test_the_real_opener_has_no_cookies_and_follows_no_redirect():
    kinds = [type(h) for h in http._OPENER.handlers]
    assert not any(issubclass(k, urllib.request.HTTPCookieProcessor) for k in kinds)
    redirects = [h for h in http._OPENER.handlers
                 if isinstance(h, urllib.request.HTTPRedirectHandler)]  # fmt: skip
    assert [type(h) for h in redirects] == [http._NoRedirect]
    req = urllib.request.Request(URL)
    assert redirects[0].redirect_request(req, None, 302, "x", Message(), "https://evil/") is None


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("", 0),
        ("60", 60),
        ("Wed, 23 Dec 2026 04:31:00 GMT", 60),
        ("Wed, 23 Dec 2026 04:00:00 GMT", 0),
        ("soon", 0),
    ],
)
def test_retry_after(value, seconds):
    now = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
    assert retry_after(Response(429, {"retry-after": value}, b""), now) == seconds
