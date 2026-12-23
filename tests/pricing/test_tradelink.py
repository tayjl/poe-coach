"""The "Search on trade" link."""

import json
from urllib.parse import parse_qs, unquote, urlsplit

from pricehelpers import LEAGUE, currency, item, item_from, unique

from poecoach.pricing.tradelink import SITE, search_url


def opened(link: str) -> tuple[str, dict]:
    parts = urlsplit(link)
    assert f"{parts.scheme}://{parts.netloc}" == "https://www.pathofexile.com"
    return unquote(parts.path), json.loads(parse_qs(parts.query, strict_parsing=True)["q"][0])


def test_unique_is_searched_by_name_and_base():
    path, body = opened(search_url(unique("Headhunter", "Heavy Belt"), LEAGUE))
    assert path == f"/trade2/search/poe2/{LEAGUE}"
    assert (body["query"]["name"], body["query"]["type"]) == ("Headhunter", "Heavy Belt")
    assert body["sort"] == {"price": "asc"}


def test_rare_is_searched_by_category_and_its_best_mods():
    _, body = opened(search_url(item("11_body_rare_advanced"), LEAGUE))
    types = body["query"]["filters"]["type_filters"]["filters"]
    assert types == {"rarity": {"option": "nonunique"}, "category": {"option": "armour.chest"}}
    stats = body["query"]["stats"][0]["filters"]
    assert len(stats) <= 3
    # fire resistance 36 of 36 beats life 112 of 200; both a little below the item's own roll
    assert stats[0] == {"id": "explicit.stat_3372524247", "value": {"min": 32}}
    assert stats[1] == {"id": "explicit.stat_3299347043", "value": {"min": 100}}


def test_local_mods_use_the_id_of_the_item_itself():
    text = "Item Class: {}\nRarity: Rare\nDoom Knot\n{}\n--------\nItem Level: 80\n--------\n{}"
    speed = "20% increased Attack Speed"
    cases = {
        ("Bows", "Shortbow"): "explicit.stat_210067635",
        ("Gloves", "Suede Bracers"): "explicit.stat_681332047",
    }
    for (cls, base), want in cases.items():
        _, body = opened(search_url(item_from(text.format(cls, base, speed)), LEAGUE))
        assert body["query"]["stats"][0]["filters"][0]["id"] == want


def test_added_damage_uses_the_average():
    text = (
        "Item Class: Bows\nRarity: Rare\nDoom Knot\nShortbow\n--------\nItem Level: 80\n--------\n"
        "Adds 20 to 40 Physical Damage"
    )
    _, body = opened(search_url(item_from(text), LEAGUE))
    assert body["query"]["stats"][0]["filters"][0]["value"] == {"min": 27}


def test_a_class_without_a_category_falls_back_to_the_base():
    text = (
        "Item Class: Shields\nRarity: Rare\nDoom Knot\nSplintered Tower Shield\n--------\n"
        "Item Level: 80\n--------\n+40% to Fire Resistance"
    )
    _, body = opened(search_url(item_from(text), LEAGUE))
    assert body["query"]["type"] == "Splintered Tower Shield"
    assert "category" not in body["query"]["filters"]["type_filters"]["filters"]


def test_currency_and_unidentified_rares():
    _, body = opened(search_url(currency("Divine Orb"), LEAGUE))
    assert body["query"]["type"] == "Divine Orb"
    _, body = opened(search_url(item("05_wand_rare_unidentified"), LEAGUE))
    assert body["query"]["type"] == "Volatile Wand"


def test_without_a_league_it_is_the_plain_trade_page():
    assert search_url(currency("Divine Orb"), None) == SITE


def test_the_league_name_cannot_change_the_address():
    link = search_url(currency("Divine Orb"), "../../x?y=1#z")
    assert urlsplit(link).path.startswith("/trade2/search/poe2/..%2F")
    assert urlsplit(link).fragment == ""
