"""poe2scout: the bulk price source. URLs and parsing only; service.py does the fetching.

Checked against the live API on 2026-12-23 (docs/research/09-price-sources.md). A unique's price
is its cheapest uncorrupted listing, logged about once a day; `volume` is the number of listings.
A currency's price is the last full hour on the currency exchange; `volume` is the units traded.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from poecoach.pricing.http import BadAnswer

SOURCE = "poe2scout"
BASE = "https://api.poe2scout.com/"
LEAGUES_URL = f"{BASE}poe2/Leagues"

UNIQUE_CATEGORIES = ("accessory", "armour", "weapon", "flask", "jewel", "map", "sanctum")
CURRENCY_CATEGORIES = (
    "currency", "fragments", "runes", "essences", "ultimatum", "expedition", "ritual",
    "vaultkeys", "breach", "abyss", "uncutgems", "lineagesupportgems", "delirium", "incursion",
    "idol", "verisium", "vaal",
)  # fmt: skip
CATEGORIES = CURRENCY_CATEGORIES + UNIQUE_CATEGORIES
_PER_PAGE = 250  # the API's maximum
_POINTS = 7


@dataclass(frozen=True)
class Leagues:
    names: tuple[str, ...]
    current: str | None  # the softcore challenge league


@dataclass(frozen=True)
class Price:
    key: str  # item_key() of the name
    value_ex: float
    volume: float | None
    as_of: datetime  # when the source says the price is from, never later than the truth


def item_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def league_url(league: str) -> str:
    return f"{LEAGUES_URL}/{quote(league, safe='')}/"


def category_url(league: str, category: str, page: int = 1) -> str:
    unique = category in UNIQUE_CATEGORIES
    query = {
        "category": category,
        "page": page,
        "perPage": _PER_PAGE,
        "dataPoints": _POINTS,
        "frequencyHours": 24 if unique else 1,
        "referenceCurrency": "exalted",
    }
    kind = "Uniques" if unique else "Currencies"
    return f"{league_url(league)}{kind}/ByCategory?{urlencode(query)}"


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError as e:  # covers bad UTF-8 too
        raise BadAnswer("not JSON") from e


def parse_leagues(body: bytes) -> Leagues:
    try:
        rows = [(str(x["Value"]), x["IsCurrent"] is True) for x in _json(body)]
    except (TypeError, KeyError) as e:
        raise BadAnswer("unexpected league list") from e
    if not rows:
        raise BadAnswer("empty league list")
    current = next((name for name, now in rows if now and not name.startswith("HC ")), None)
    return Leagues(tuple(name for name, _ in rows), current)


def parse_prices(body: bytes, category: str, now: datetime) -> tuple[list[Price], int]:
    """(prices, number of pages). Items without a price are left out, never priced at 0."""
    unique = category in UNIQUE_CATEGORIES
    window = timedelta(hours=_POINTS * (24 if unique else 1))
    try:
        data = _json(body)
        out = []
        for item in data["Items"]:
            value = float(item["CurrentPrice"] or 0)
            if not (math.isfinite(value) and value > 0):
                continue
            volume = item["CurrentQuantity"]
            newest = next((log["Time"] for log in item["PriceLogs"] if log), None)
            # No entry in the window: the price is older than that, so say at least that old.
            as_of = datetime.fromisoformat(newest) if newest else now - window
            name = item["Name"] if unique else item["Text"]
            out.append(
                Price(item_key(name), value, None if volume is None else float(volume), as_of)
            )
        return out, int(data["Pages"])
    except (TypeError, KeyError, ValueError, AttributeError) as e:
        raise BadAnswer("unexpected price list") from e
