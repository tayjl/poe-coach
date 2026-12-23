"""The rare tier rule."""

import pytest
from pricehelpers import item, item_from

from poecoach.core.models import Confidence, Tier
from poecoach.ingest.itemtext import _data
from poecoach.pricing.rare import RATED, rate


def rare(item_class: str, base: str, *mods: str):
    return item_from(
        f"Item Class: {item_class}\nRarity: Rare\nDoom Knot\n{base}\n--------\n"
        "Item Level: 80\n--------\n" + "\n".join(mods)
    )


def ring(*mods: str):
    return rare("Rings", "Ruby Ring", *mods)


def test_three_strong_mods_are_likely_valuable():
    tier = rate(ring("+110 to maximum Life", "+40% to Cold Resistance", "+22% to Chaos Resistance"))
    assert (tier.tier, tier.confidence) == (Tier.VALUABLE, Confidence.LOW)
    # best roll first: 40 of 36, then 110 of 100 and 22 of 20
    assert tier.reasons == ("3 strong mods: Cold resistance, Life, Chaos resistance",)


def test_two_strong_mods_are_only_worth_a_check():
    tier = rate(ring("+110 to maximum Life", "+40% to Cold Resistance", "+5% to Fire Resistance"))
    assert (tier.tier, tier.confidence) == (Tier.CHECK, Confidence.LOW)
    assert tier.reasons[0].startswith("2 strong mods")


def test_three_solid_mods_are_worth_a_check():
    tier = rate(ring("+75 to maximum Life", "+25% to Cold Resistance", "+25% to Fire Resistance"))
    assert tier.tier is Tier.CHECK
    assert tier.reasons[0].startswith("3 solid mods")


def test_weak_rolls_are_vendor():
    tier = rate(ring("+20 to maximum Life", "+8% to Cold Resistance", "+9 to Strength"))
    assert (tier.tier, tier.confidence) == (Tier.VENDOR, Confidence.LOW)
    assert tier.reasons == ("No strong mods",)


def test_the_roll_is_judged_for_its_own_kind_of_item():
    mods = ("+110 to maximum Life", "+40% to Cold Resistance", "+40% to Fire Resistance")
    assert rate(ring(*mods)).tier is Tier.VALUABLE
    # 110 life is a weak roll on a body armour
    assert rate(rare("Body Armours", "Raider Plate", *mods)).tier is Tier.CHECK


def test_boots_need_movement_speed():
    mods = ("+130 to maximum Life", "+40% to Cold Resistance", "+40% to Fire Resistance")
    slow = rate(rare("Boots", "Rawhide Boots", *mods))
    assert slow.tier is Tier.CHECK
    assert "No strong movement speed" in slow.reasons
    fast = rate(rare("Boots", "Rawhide Boots", *mods, "30% increased Movement Speed"))
    assert fast.tier is Tier.VALUABLE


def test_unidentified_and_unrated_items_are_not_judged():
    for name in ("05_wand_rare_unidentified", "16_boots_rare_unidentified"):
        tier = rate(item(name))
        assert (tier.tier, tier.confidence) == (Tier.CHECK, Confidence.NONE)
    jewel = rate(rare("Jewels", "Ruby", "10% increased Fire Damage"))
    assert (jewel.tier, jewel.confidence) == (Tier.CHECK, Confidence.NONE)


def test_an_unknown_mod_is_never_a_vendor():
    tier = rate(ring("+5 to maximum Life", "Something nobody has ever seen 5 times"))
    assert tier.tier is Tier.CHECK
    assert "1 mod we don't recognise" in tier.reasons


def test_a_top_tier_mod_we_do_not_rate_is_never_a_vendor():
    text = (
        "Item Class: Rings\nRarity: Rare\nDoom Knot\nRuby Ring\n--------\n"
        "Item Level: 80\n--------\n"
        '{ Suffix Modifier "of the Titan" (Tier: 1) - Attribute }\n+33(31-33) to Strength'
    )
    tier = rate(item_from(text))
    assert tier.tier is Tier.CHECK
    assert "1 top-tier mod we don't rate" in tier.reasons


@pytest.mark.parametrize(
    "name",
    ["01_ring_rare_advanced", "02_ring_rare_copy", "11_body_rare_advanced", "18_belt_rare_copy"],
)
def test_ordinary_fixtures_are_never_called_valuable(name):
    tier = rate(item(name))
    assert tier.tier is not Tier.VALUABLE
    assert tier.confidence is Confidence.LOW


def test_every_rated_stat_is_one_the_parser_can_produce():
    known = set(_data()["mods"].values())
    assert set(RATED) <= known
