"""The opt-in rare price check on the official trade site (architecture.md D1). OFF by default.

NEVER RUN LIVE. Written from the request and answer shapes in Exiled Exchange 2 and poe2scout
(both MIT) and from GGG's rate-limit documentation. The endpoint itself is not documented by GGG.

One explicit call sends one search and one fetch. No login, no Cookie header, an honest
User-Agent. It waits when the site says so and stays off for the session after a 403 or 429.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import sqlite3
import statistics
import threading
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from poecoach.core.models import PriceBand
from poecoach.ingest.itemtext import ParsedItem
from poecoach.pricing import http
from poecoach.pricing.service import PriceService, confidence_for
from poecoach.pricing.tradelink import build_query

log = logging.getLogger(__name__)

# Settings -> Prices. The exact wording from architecture.md, "Opt-in wording".
TOGGLE_LABEL = "Check rare prices from inside poe-coach (experimental)"
HELP_TEXT = (
    "Off: Search on trade opens the trade site in your browser. On: poe-coach runs one search on "
    "the official trade site each time you click. GGG doesn't document this for apps, so it may "
    "stop working or be limited, and using it is at your own risk. poe-coach never uses your "
    "login and waits when the site asks it to."
)
CONFIRM_ON = "Turn on"
CONFIRM_OFF = "Keep off"

SOURCE = "trade site"
_API = "https://www.pathofexile.com/api/trade2"
_FETCH_MAX = 10  # results one fetch may ask for
_MIN_MODS = 2  # fewer than this and the "similar" items aren't similar
_UNREADABLE_WAIT = 60  # seconds, when a rate header can't be read


class TradeRefused(Exception):
    """No price. `reason`: disabled | off | wait | unsuitable | failed. str() is for the player."""

    def __init__(self, reason: str, message: str, wait_s: int = 0) -> None:
        super().__init__(message)
        self.reason = reason
        self.wait_s = wait_s


def rate_wait(headers: dict[str, str]) -> int:
    """Seconds to leave this endpoint alone, from the X-Rate-Limit-* headers.

    Each rule is "hits:period:penalty" and its state "hits so far:period:penalty left".
    """
    wait = 0
    for rule in filter(None, (r.strip() for r in headers.get("x-rate-limit-rules", "").split(","))):
        name = f"x-rate-limit-{rule.lower()}"
        try:
            limits = [[int(n) for n in x.split(":")] for x in headers[name].split(",")]
            states = [[int(n) for n in x.split(":")] for x in headers[f"{name}-state"].split(",")]
            for (most, period, _), (hits, _, penalty) in zip(limits, states, strict=True):
                if penalty > 0:
                    wait = max(wait, penalty)
                elif hits >= most:
                    wait = max(wait, period)
        except (KeyError, ValueError):
            wait = max(wait, _UNREADABLE_WAIT)
    return wait


class TradeSearch:
    """Keep one instance for the whole app run: "off for the session" lives in it.

    Set `enabled` from the setting; turning it on again does not undo a 403 or 429.
    """

    def __init__(
        self, prices: PriceService, enabled: bool = False, opener: http.Opener | None = None
    ) -> None:
        self.enabled = enabled
        self._prices = prices
        self._opener = opener
        self._busy = threading.Lock()
        self._off = False
        self._ready_at: dict[str, datetime] = {}

    @property
    def off_for_session(self) -> bool:
        return self._off

    def search(self, item: ParsedItem) -> PriceBand | None:
        """Asking prices of the cheapest similar listings, or None when there are none.

        Blocks on the network, so call it off the UI thread. Raises TradeRefused.
        """
        self._check()
        league = self._prices.league
        body = build_query(item)
        if league is None:
            raise TradeRefused("unsuitable", "The league isn't known yet.")
        if item.rarity != "Rare" or len(body["query"]["stats"][0]["filters"]) < _MIN_MODS:
            raise TradeRefused("unsuitable", "Not enough known mods to search for.")
        if not self._busy.acquire(blocking=False):
            raise TradeRefused("wait", "A search is already running.")
        try:
            return self._search(json.dumps(body, sort_keys=True).encode(), league)
        finally:
            self._busy.release()

    def _check(self) -> None:
        if not self.enabled:
            raise TradeRefused("disabled", "Price checks on the trade site are off in Settings.")
        if self._off:
            raise TradeRefused(
                "off", "The trade site limited us, so price checks are off until you restart."
            )
        # Both must be free before we start, or the search would be spent for nothing.
        now = self._prices.now()
        left = max(((t - now).total_seconds() for t in self._ready_at.values()), default=0)
        if left > 0:
            wait = math.ceil(left)
            raise TradeRefused("wait", f"The trade site asks us to wait {wait} s.", wait)

    def _search(self, body: bytes, league: str) -> PriceBand | None:
        status: int | None = None
        states: list[str] = []

        def ask(step: str, url: str, data: bytes | None = None) -> dict[str, Any]:
            nonlocal status
            status = None
            headers = {"Content-Type": "application/json"} if data else None
            resp = http.send(url, self._opener, headers, data)
            status = resp.status
            states.append(f"{step} {_state_text(resp.headers)}")
            now = self._prices.now()
            wait = max(rate_wait(resp.headers), http.retry_after(resp, now))
            if wait:
                self._ready_at[step] = now + timedelta(seconds=wait)
            if status in (403, 429):
                self._off = True
                self._check()  # raises "off"
            if status != 200:
                raise TradeRefused("failed", f"The trade site answered with an error ({status}).")
            answer = json.loads(resp.body)
            if not isinstance(answer, dict):
                raise http.BadAnswer("not an object")
            return answer

        try:
            found = ask("search", f"{_API}/search/poe2/{quote(league, safe='')}", body)
            ids = [quote(str(i), safe="") for i in found["result"][:_FETCH_MAX]]
            if not ids:
                return None
            query_id = quote(str(found["id"]), safe="")
            rows = ask("fetch", f"{_API}/fetch/{','.join(ids)}?query={query_id}&realm=poe2")
            return self._band(rows["result"])
        except http.NoAnswer as e:
            raise TradeRefused("failed", "The trade site didn't answer.") from e
        except (http.BadAnswer, ValueError, TypeError, KeyError, AttributeError) as e:
            raise TradeRefused("failed", "The trade site's answer couldn't be read.") from e
        finally:
            digest = hashlib.sha256(league.encode() + body).hexdigest()
            try:
                self._prices.cache.record_search(
                    self._prices.now(), digest, status, "; ".join(states)
                )
            except sqlite3.Error as e:  # a busy database must not cost the player the answer
                log.warning("trade search not recorded: %s", e)

    def _band(self, rows: list[dict[str, Any] | None]) -> PriceBand | None:
        """Only listings with a price we can turn into exalted orbs count."""
        values = []
        for row in rows:
            price = ((row or {}).get("listing") or {}).get("price")
            rate = self._prices.to_exalted(str(price["currency"])) if price else None
            value = float(price["amount"]) * rate if rate else 0.0
            if math.isfinite(value) and value > 0:
                values.append(value)
        if not values:
            return None
        values.sort()
        return PriceBand(
            low=values[
                (len(values) - 1) // 4
            ],  # lower quartile, so of 5 or more one bait listing can't set it
            median=statistics.median(values),
            count=len(values),
            confidence=confidence_for(len(values)),
            source=SOURCE,
            as_of=self._prices.now().isoformat(timespec="seconds"),
        )


def _state_text(headers: dict[str, str]) -> str:
    kept = (k for k in sorted(headers) if k == "retry-after" or k.startswith("x-rate-limit-"))
    return " ".join(f"{k}={headers[k]}" for k in kept) or "no limits sent"
