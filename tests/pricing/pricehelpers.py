"""A fake web for the pricing tests: nothing here opens a socket."""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path

from poecoach.ingest.itemtext import ParsedItem, parse_item
from poecoach.pricing.service import PriceService
from poecoach.storage import db

FIXTURES = Path(__file__).parents[1] / "fixtures"
LEAGUE = "Conquerors of Wraeclast"
START = datetime(2026, 12, 23, 4, 30, tzinfo=UTC)
LAST_MODIFIED = "Wed, 23 Dec 2026 04:31:40 GMT"
EMPTY = b'{"CurrentPage": 1, "Pages": 1, "Total": 0, "Items": []}'

Answer = tuple[int, dict[str, str], bytes]


def fixture(name: str) -> bytes:
    return (FIXTURES / "prices" / name).read_bytes()


def item(name: str) -> ParsedItem:
    parsed = parse_item((FIXTURES / "items" / f"{name}.txt").read_text(encoding="utf-8"))
    assert isinstance(parsed, ParsedItem)
    return parsed


def item_from(text: str) -> ParsedItem:
    parsed = parse_item(text)
    assert isinstance(parsed, ParsedItem)
    return parsed


def currency(name: str) -> ParsedItem:
    return item_from(f"Item Class: Stackable Currency\nRarity: Currency\n{name}\n--------\nx")


def unique(name: str, base: str, extra: str = "") -> ParsedItem:
    return item_from(f"Item Class: Belts\nRarity: Unique\n{name}\n{base}\n--------\n{extra}")


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def forward(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


class Resp(io.BytesIO):
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        super().__init__(body)
        self.status, self.headers = status, headers


class Web:
    """An opener that behaves like urllib: 200 is returned, any other status is raised."""

    def __init__(self, answer: Callable[[urllib.request.Request], Answer]) -> None:
        self.answer = answer
        self.requests: list[urllib.request.Request] = []

    def __call__(self, req: urllib.request.Request) -> Resp:
        self.requests.append(req)
        status, headers, body = self.answer(req)
        if status == 200:
            return Resp(status, headers, body)
        msg = Message()
        for k, v in headers.items():
            msg[k] = v
        raise urllib.error.HTTPError(req.full_url, status, "x", msg, io.BytesIO(body))

    @property
    def urls(self) -> list[str]:
        return [r.full_url for r in self.requests]


def scout_answer(req: urllib.request.Request) -> Answer:
    """What poe2scout sends, including a 304 when asked with the date it gave out."""
    url = req.full_url
    assert url.startswith("https://api.poe2scout.com/poe2/Leagues")
    if req.get_header("If-modified-since") == LAST_MODIFIED:
        return 304, {}, b""
    if url.endswith("/Leagues"):
        body = fixture("scout_leagues.json")
    elif "/Conquerors%20of%20Wraeclast/" not in url:
        return 400, {}, b'"Invalid league."'
    elif "category=accessory&" in url:
        body = fixture("scout_uniques_accessory.json")
    elif "category=currency&" in url:
        body = fixture("scout_currency.json")
    elif "category=uncutgems&" in url:
        body = fixture("scout_uncutgems.json")
    else:
        body = EMPTY
    return 200, {"Last-Modified": LAST_MODIFIED}, body


def offline(req: urllib.request.Request) -> Answer:
    raise urllib.error.URLError("no network")


class Setup:
    """A service on a temporary database, with a clock and a web the test controls."""

    def __init__(self, path: Path) -> None:
        self.path = path / "coach.db"
        with_schema = db.open(self.path)
        db.migrate(with_schema)
        with_schema.close()
        self.clock = Clock()
        self.web = Web(scout_answer)
        self.services: list[PriceService] = []

    def connect(self):
        return db.open(self.path)

    def service(self, **kwargs) -> PriceService:
        made = PriceService(
            self.connect, opener=self.web, clock=self.clock, sleep=lambda _: None, **kwargs
        )
        self.services.append(made)
        return made

    def close(self) -> None:
        for made in self.services:
            made.cache.close()

    def rows(self, sql: str) -> list[tuple]:
        conn = db.open(self.path)
        try:
            return [tuple(r) for r in conn.execute(sql)]
        finally:
            conn.close()


def edited(name: str, change: Callable[[dict], None]) -> bytes:
    """A fixture with one thing changed, for shapes the live answer didn't happen to show."""
    data = json.loads(fixture(name))
    change(data)
    return json.dumps(data).encode()
