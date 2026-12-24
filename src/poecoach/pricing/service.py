"""PriceService: what an item is worth, from the local price tables.

`worth()` never touches the network or the database, so any thread may call it.
`refresh()` blocks on the network: call it from one background worker.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from poecoach.core.models import Confidence, PriceBand, RareTier
from poecoach.ingest.itemtext import ParsedItem
from poecoach.pricing import http, scout
from poecoach.pricing.cache import Connect, Fetch, PriceCache
from poecoach.pricing.rare import rate
from poecoach.pricing.scout import Price

log = logging.getLogger(__name__)

_HOUR = timedelta(hours=1)
_UNIQUE_EVERY = timedelta(hours=6)  # the source prices uniques about once a day
_OFFLINE_RETRY = timedelta(minutes=5)  # no answer at all, e.g. the PC has just woken up
_OLD = timedelta(days=3)  # a price older than this is never high confidence
_PAUSE = 0.25  # seconds between two requests
_MAX_PAGES = 10

# Trade-site currency codes whose name isn't just the code with spaces.
_CURRENCY_NAMES = {
    "divine": "divine orb",
    "chaos": "chaos orb",
    "regal": "regal orb",
    "vaal": "vaal orb",
    "alch": "orb of alchemy",
    "annul": "orb of annulment",
    "chance": "orb of chance",
    "aug": "orb of augmentation",
    "transmute": "orb of transmutation",
    "mirror": "mirror of kalandra",
}

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class Refresh:
    updated: tuple[str, ...] = ()  # categories with new prices
    error: str | None = None  # for the log or Settings; the cached prices stay in use


class _Stop(Exception):
    """End this refresh; the message is Refresh.error, the status what http_cache holds."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def confidence_for(count: int) -> Confidence:
    if count >= 10:
        return Confidence.HIGH
    return Confidence.LOW if count >= 3 else Confidence.NONE


class PriceService:
    """`connect` returns a new SQLite connection, e.g. `lambda: db.open(path)`.

    `league` overrides the current league. Assign `service.league = None` to follow it again.
    """

    def __init__(
        self,
        connect: Connect,
        opener: http.Opener | None = None,
        clock: Clock | None = None,
        league: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache = PriceCache(connect)
        self.now: Clock = clock or (lambda: datetime.now(UTC))
        self._opener = opener
        self._sleep = sleep
        self._busy = threading.Lock()
        self._leagues: scout.Leagues | None = None
        self._override = league
        self._retry_at: datetime | None = None
        self._last_league = self.cache.last_league(scout.SOURCE)
        self._prices: dict[tuple[bool, str], Price] = {}
        self._loading = threading.Lock()  # Settings and a refresh both load: the last one wins
        self._load()

    # -- league -------------------------------------------------------------------------

    @property
    def league(self) -> str | None:
        """The override, else the current league, else the league of the newest cached prices."""
        current = self._leagues.current if self._leagues else None
        return self._override or current or self._last_league

    @league.setter
    def league(self, name: str | None) -> None:
        self._override = name or None
        self._load()

    @property
    def leagues(self) -> tuple[str, ...]:
        """Names for a picker. Empty until a refresh has fetched the list."""
        return self._leagues.names if self._leagues else ()

    def _load(self) -> None:
        """Swap in the league's prices in one assignment, so worth() needs no lock."""
        with self._loading:
            league = self.league
            rows = self.cache.prices(scout.SOURCE, league) if league else []
            self._prices = {(c in scout.UNIQUE_CATEGORIES, p.key): p for c, p in rows}

    # -- lookup -------------------------------------------------------------------------

    def worth(self, item: ParsedItem) -> PriceBand | RareTier | None:
        """A band for uniques and currency (per unit), a tier for rares, None when unknown."""
        if item.rarity == "Rare":
            return rate(item)
        if item.rarity not in ("Unique", "Currency", "Gem"):
            return None
        # The source prices uncorrupted copies, so a changed one can be worth something else.
        return self._band(item.rarity == "Unique", item.name, item.corrupted or item.mirrored)

    def unique_worth(self, name: str) -> PriceBand | None:
        """The band of a unique the player doesn't have."""
        return self._band(True, name)

    def _band(self, unique: bool, name: str, changed: bool = False) -> PriceBand | None:
        price = self._prices.get((unique, scout.item_key(name)))
        if price is None:
            return None
        count = int(price.volume or 0)
        confidence = confidence_for(count)
        if confidence is Confidence.HIGH and (changed or self.now() - price.as_of > _OLD):
            confidence = Confidence.LOW
        return PriceBand(
            low=price.value_ex,
            median=price.value_ex,  # the source gives one number, not a spread
            count=count,
            confidence=confidence,
            source=scout.SOURCE,
            as_of=price.as_of.isoformat(timespec="seconds"),
        )

    def to_exalted(self, code: str) -> float | None:
        """Exalted orbs for one unit of a trade-site currency code, or None when unknown."""
        if code == "exalted":
            return 1.0
        name = _CURRENCY_NAMES.get(code, code.replace("-", " "))
        price = self._prices.get((False, name))
        return price.value_ex if price else None

    # -- refresh ------------------------------------------------------------------------

    def refresh_due(self) -> bool:
        """True when refresh() would send a request now. Cheap; no network."""
        fetches = self.cache.fetches(scout.BASE)
        if self._blocked(fetches):
            return False
        if self._due(fetches.get(scout.LEAGUES_URL)):
            return True
        league = self.league
        return self._known(league) and bool(self._due_categories(league, fetches))

    def refresh(self) -> Refresh:
        """Fetch what is due. Never raises for a network, data or database problem."""
        if not self._busy.acquire(blocking=False):
            return Refresh(error="a refresh is already running")
        updated: list[str] = []
        error = None
        try:
            self._refresh(updated)
        except _Stop as e:
            error = str(e)
        except sqlite3.Error as e:
            error = f"database: {e}"
        finally:
            self._busy.release()
        if error:
            log.info("price refresh stopped: %s", error)
        return Refresh(tuple(updated), error)

    def _refresh(self, updated: list[str]) -> None:
        fetches = self.cache.fetches(scout.BASE)
        if self._blocked(fetches):
            return
        if self._due(fetches.get(scout.LEAGUES_URL)):
            self._refresh_leagues(fetches.get(scout.LEAGUES_URL))
        league = self.league
        if league is None:
            raise _Stop("no current league")
        if not self._known(league):
            raise _Stop(f"unknown league {league!r}")
        try:
            for category in self._due_categories(league, fetches):
                if self._refresh_category(league, category, fetches):
                    updated.append(category)
        finally:
            if updated:
                self._load()

    def _refresh_leagues(self, before: Fetch | None) -> None:
        # Without the list in memory a 304 would leave us with nothing, so ask for it in full.
        resp = self._get(scout.LEAGUES_URL, before if self._leagues else None)
        if resp is None:
            return
        old = self.league
        with self._reading(scout.LEAGUES_URL):
            self._leagues = scout.parse_leagues(resp.body)
        self.cache.store(scout.LEAGUES_URL, http.validator_of(resp), self.now())
        if self.league != old:
            self._load()

    def _refresh_category(self, league: str, category: str, fetches: dict[str, Fetch]) -> bool:
        try:
            return self._refresh_pages(league, category, fetches)
        except _Stop as e:
            # _due_categories looks at page 1 only, so a failed page 2 has to show there.
            self.cache.mark(scout.category_url(league, category), e.status, self.now())
            raise

    def _refresh_pages(self, league: str, category: str, fetches: dict[str, Fetch]) -> bool:
        changed = False
        page = pages = 1
        while page <= min(pages, _MAX_PAGES):
            url = scout.category_url(league, category, page)
            self._sleep(_PAUSE)
            resp = self._get(url, fetches.get(url))
            if resp is None:  # unchanged, so it has the same pages as last time
                pages += scout.category_url(league, category, page + 1) in fetches
            else:
                now = self.now()
                with self._reading(url):
                    prices, pages = scout.parse_prices(resp.body, category, now)
                self.cache.store(
                    url, http.validator_of(resp), now, scout.SOURCE, league, category, prices
                )
                changed = True
            page += 1
        return changed

    def _get(self, url: str, before: Fetch | None) -> http.Response | None:
        """The answer, or None for "not modified". Anything else is recorded and ends the run."""
        validator = before.validator if before else None
        try:
            with self._reading(url):
                resp = http.send(url, self._opener, http.conditional(validator))
        except http.NoAnswer as e:
            self.cache.mark(url, None, self.now())
            raise _Stop(f"no answer: {e}") from e
        if resp.status == 200:
            return resp
        now = self.now()
        self.cache.mark(url, resp.status, now)
        if resp.status == 304 and validator:
            return None
        if wait := http.retry_after(resp, now):
            self._retry_at = now + timedelta(seconds=wait)
        raise _Stop(f"HTTP {resp.status}", resp.status)

    @contextmanager
    def _reading(self, url: str) -> Iterator[None]:
        try:
            yield
        except http.BadAnswer as e:
            self.cache.mark(url, 0, self.now())
            raise _Stop(str(e), 0) from e

    # -- what is due --------------------------------------------------------------------

    def _known(self, league: str | None) -> bool:
        return league is not None and (self._leagues is None or league in self._leagues.names)

    def _due(self, last: Fetch | None, every: timedelta = _HOUR) -> bool:
        if last is None:
            return True
        if not last.ok:  # after a failure: soon when nobody answered, else in an hour
            every = _HOUR if last.status is not None else _OFFLINE_RETRY
        # A time in the future means the PC's clock was moved back: ask again.
        return not timedelta(0) <= self.now() - last.fetched_at < every

    def _due_categories(self, league: str | None, fetches: dict[str, Fetch]) -> list[str]:
        """Longest-waiting first, so one broken category can't keep the others from updating."""
        if league is None:
            return []
        due = []
        for category in scout.CATEGORIES:
            last = fetches.get(scout.category_url(league, category))
            every = _UNIQUE_EVERY if category in scout.UNIQUE_CATEGORIES else _HOUR
            if self._due(last, every):
                due.append((last.fetched_at.timestamp() if last else 0.0, category))
        return [category for _, category in sorted(due, key=lambda x: x[0])]

    def _blocked(self, fetches: dict[str, Fetch]) -> bool:
        """True while a failure is too recent to try the source again."""
        if self._retry_at and self.now() < self._retry_at:
            return True
        league = self.league
        for f in fetches.values():
            if f.ok or self._due(f):
                continue
            # A plain 4xx is about that one league, so another league may still be asked for.
            this_league = league is not None and f.url.startswith(scout.league_url(league))
            if f.status in (None, 0, 403, 429) or f.status >= 500 or this_league:
                return True
            if f.url == scout.LEAGUES_URL:
                return True
        return False
