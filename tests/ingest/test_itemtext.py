"""Item text parser tests: 31 fixtures (see tests/fixtures/items/SOURCES.md)."""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from poecoach.ingest.itemtext import (
    ParsedItem,
    ParseError,
    mod_template,
    parse_item,
    priority_stat_keys,
    stat_key_for,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "items"
NAMES = sorted(p.stem for p in FIXTURES.glob("*.txt"))


def load(name: str) -> ParsedItem | ParseError:
    return parse_item((FIXTURES / f"{name}.txt").read_text(encoding="utf-8"))


def item(name: str) -> ParsedItem:
    result = load(name)
    assert isinstance(result, ParsedItem), result
    return result


def test_fixture_count():
    assert len(NAMES) == 31


@pytest.mark.parametrize("name", NAMES)
def test_fixture_matches_expected(name):
    result = load(name)
    actual = {"error": result.reason} if isinstance(result, ParseError) else asdict(result)
    expected = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    assert json.loads(json.dumps(actual)) == expected


def test_advanced_copy_has_tiers_affixes_and_rolls():
    it = item("21_two_hand_mace_magic_advanced")
    assert it.advanced and it.slot == "weapon" and it.base == "Temple Maul"
    prefix, suffix = it.explicits
    assert (prefix.affix, prefix.affix_name, prefix.tier) == ("prefix", "Crackling", 7)
    assert prefix.values == (1, 50) and prefix.ranges == ((1, 4), (46, 66))
    assert prefix.stat_key == "stat_3336890334"
    assert (suffix.affix, suffix.tier, suffix.values) == ("suffix", 8, (8,))
    assert suffix.text == "+8 to Strength"


def test_normal_copy_has_no_tiers_but_same_stat_keys():
    plain = item("04_amulet_magic_copy")
    assert not plain.advanced
    assert all(m.tier is None and m.affix is None for m in plain.explicits)
    adv = item("01_ring_rare_advanced")
    strength = {m.stat_key for m in adv.explicits if m.text == "+12 to Strength"}
    assert strength == {m.stat_key for m in plain.explicits if "Strength" in m.text}


def test_rare_ring_header_requirements_and_implicit():
    it = item("02_ring_rare_copy")
    assert (it.item_class, it.rarity, it.name, it.base, it.slot) == (
        "Rings",
        "Rare",
        "Morbid Whorl",
        "Ruby Ring",
        "ring",
    )
    assert it.item_level == 39 and it.requirements == {"level": 23}
    assert [m.text for m in it.implicits] == ["+27% to Fire Resistance"]
    assert len(it.explicits) == 4


def test_magic_base_is_found_inside_affixed_name():
    it = item("17_boots_magic_advanced")
    assert it.base == "Dunerunner Sandals" and it.slot == "boots"


def test_normal_item_drops_superior_and_reads_quality_and_requirements():
    it = item("13_helmet_normal")
    assert (it.rarity, it.base, it.quality, it.slot) == ("Normal", "Divine Crown", 9, "helmet")
    assert it.requirements == {"level": 75, "str": 67, "int": 67}
    assert it.explicits == ()


def test_unidentified_items_have_no_name_and_no_mods():
    for name, req in (
        ("05_wand_rare_unidentified", {"int": 113}),
        ("16_boots_rare_unidentified", {"int": 78}),
    ):
        it = item(name)
        assert it.unidentified and it.name == "" and it.requirements == req
        assert it.explicits == ()
    assert item("05_wand_rare_unidentified").grants_skill == "Level 15 Volatile Dead"
    tier = item("28_ring_magic_unidentified_tier")
    assert tier.unidentified and tier.implicits[0].affix == "implicit"


def test_corrupted_runes_enchant_sockets_fractured():
    it = item("23_crossbow_rare_advanced_runes_corrupted")
    assert it.corrupted and it.fractured and it.sockets == 2 and it.quality == 20
    assert [m.stat_key for m in it.runes] == ["stat_1509134228", "stat_1368271171"]
    assert [m.text for m in it.enchants] == ["45% increased Elemental Damage with Attacks"]
    assert it.explicits[0].fractured and it.explicits[4].desecrated
    assert it.explicits[3].values == (7.59,) and it.explicits[3].ranges == ((7, 7.9),)
    assert item("12_body_rare_copy_corrupted").corrupted


def test_enchant_allocates_and_desecrated_flags():
    it = item("03_amulet_rare_advanced_enchant_fractured")
    assert it.enchants[0].text == "Allocates Cooked" and it.enchants[0].stat_key == "allocates"
    assert it.fractured and it.explicits[3].fractured and it.explicits[5].desecrated


def test_unique_flavour_text_is_not_a_mod_and_unscalable_suffix_is_stripped():
    it = item("07_staff_unique_advanced_desecrated")
    assert it.description == ("In ghastly pits beneath the world,",)
    assert it.explicits[3].text == "67% increased Desecrated Modifier magnitudes"
    assert it.explicits[3].affix == "unique"
    assert it.explicits[0].desecrated


def test_mirrored_unique():
    it = item("19_belt_unique_advanced_mirrored")
    assert it.mirrored and it.rarity == "Unique" and it.slot == "belt"


def test_currency_and_gem_are_parsed_without_gear_fields():
    cur = item("26_currency_stack")
    assert (cur.rarity, cur.name, cur.slot, cur.properties) == (
        "Currency",
        "Exalted Orb",
        None,
        {"Stack Size": "3/20"},
    )
    gem = item("27_gem_meta")
    assert gem.rarity == "Gem" and gem.item_class is None and gem.name == "Mirage Archer"


@pytest.mark.parametrize("name", ["29_not_item_text", "30_not_item_truncated"])
def test_non_item_text_is_a_parse_error(name):
    assert isinstance(load(name), ParseError)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "\n\n",
        "--------",
        "Rarity:",
        "Rarity: Rare\n--------\n--------",
        "\x00\xff" * 50,
        "x" * 50_000,
    ],
)
def test_random_text_never_raises(text):
    assert isinstance(parse_item(text), ParseError)


def test_non_string_input_is_a_parse_error():
    assert isinstance(parse_item(None), ParseError)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]


def test_crlf_and_extra_whitespace():
    text = (FIXTURES / "02_ring_rare_copy.txt").read_text(encoding="utf-8")
    assert parse_item(text.replace("\n", "\r\n") + "\r\n\r\n") == parse_item(text)


def test_mod_template_normalises_numbers_ranges_and_sign():
    assert mod_template("+(5-8) to Strength") == mod_template("+8 to Strength") == "# to Strength"
    assert mod_template("Adds (1-2) to 3 Physical Damage") == "Adds # to # Physical Damage"


def test_mapped_mod_coverage_on_fixtures():
    mapped = total = 0
    for name in NAMES:
        result = load(name)
        if isinstance(result, ParsedItem):
            for m in (*result.implicits, *result.enchants, *result.runes, *result.explicits):
                total += 1
                mapped += m.stat_key is not None
    # only the unique line "Enemies you Kill have a #% chance to Explode" is absent from PoB data
    assert total >= 90 and mapped >= total - 1, (mapped, total)


def test_parse_time_under_5ms_per_item():
    texts = [
        (FIXTURES / f"{n}.txt").read_text(encoding="utf-8")
        for n in NAMES
        if isinstance(load(n), ParsedItem)
    ]
    parse_item(texts[0])  # warm the mods.json cache
    start = time.perf_counter()
    rounds = 20
    for _ in range(rounds):
        for t in texts:
            parse_item(t)
    per_item = (time.perf_counter() - start) / (rounds * len(texts))
    assert per_item < 0.005, per_item


ES = "stat_3489782002"
FIRE = "stat_3372524247"
COLD = "stat_4220027924"
CAST = "stat_2891184298"


def test_stat_key_for_matches_placeholders_and_rolled_values():
    assert stat_key_for("+# to maximum Energy Shield") == ES
    assert stat_key_for("+57 to maximum Energy Shield") == ES
    assert stat_key_for("9% increased Cast Speed") == CAST
    assert stat_key_for("#% increased Cast Speed") == CAST
    assert stat_key_for("not a real mod") is None
    assert stat_key_for("") is None


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("+# to maximum Energy Shield", [ES]),
        ("1. +# to maximum Energy Shield", [ES]),
        ("- +# to maximum Energy Shield", [ES]),
        ("9% increased Cast Speed", [CAST]),
        ("+#% to Fire Resistance or +#% to Cold Resistance", [FIRE, COLD]),
        ("+#% to Fire Resistance/+#% to Cold Resistance", [FIRE, COLD]),
        ("+#% to Fire Resistance or +#% to Fire Resistance", [FIRE]),
        ("+#% to Fire Resistance or something vague", [FIRE]),
        ("Movement Speed boots", []),
        ("", []),
    ],
)
def test_priority_stat_keys(line, expected):
    assert priority_stat_keys(line) == expected


@pytest.mark.parametrize(
    ("total", "part", "other"),
    [
        ("+#% total Resistance", "+12% to Chaos Resistance", "+12 to Strength"),
        ("+#% total Elemental Resistance", "+12% to Cold Resistance", "+12% to Chaos Resistance"),
        ("+# total Attributes", "+9 to Dexterity", "+12% to Cold Resistance"),
    ],
)
def test_the_trade_sites_sums_count_what_adds_to_them(total, part, other):
    keys = priority_stat_keys(total)
    assert stat_key_for(part) in keys and stat_key_for(other) not in keys
    assert None not in keys and len(keys) == len(set(keys)) >= 7
