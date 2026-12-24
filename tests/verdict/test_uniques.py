"""scripts/gen_uniques.py on trimmed real blocks, and the committed uniques.json loader."""

import importlib.util
import json
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from poecoach.core.models import UniqueFacts
from poecoach.verdict import uniques

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "scripts" / "gen_uniques.py"
spec = importlib.util.spec_from_file_location("gen_uniques", SCRIPT)
gen_uniques = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen_uniques)

SAMPLE = (ROOT / "tests" / "fixtures" / "uniques" / "sample.lua").read_text(encoding="utf-8")
KEYSTONES = {"Giant's Blood", "Blood Magic"}
BASES = {"Sigil Crest Shield", "Riveted Mitts", "Solar Amulet"}


def parse(lua: str = SAMPLE) -> dict:
    return gen_uniques.parse_uniques(lua, KEYSTONES, BASES)


def test_fixture_has_three_blocks():
    assert list(parse()) == ["Oaksworn", "Treefingers", "Beacon of Azis"]


def test_grants_skill_with_base_after_variant_lines():
    u = parse()["Oaksworn"]
    assert u["base"] == "Sigil Crest Shield"
    assert u["grants"] == ["Raise Shield"]
    assert u["keystones"] == []


def test_keystone_by_name_and_last_variant_only():
    u = parse()["Treefingers"]
    assert u["base"] == "Riveted Mitts"
    assert u["keystones"] == ["Giant's Blood"]
    assert u["grants"] == []


def test_plain_block_has_no_enabler_facts():
    u = parse()["Beacon of Azis"]
    assert (u["grants"], u["keystones"], u["req_level"], u["league"]) == ([], [], None, None)


def test_last_variant_drops_other_variants_lines():
    # Variant 3 is "Current": lines tagged only for 1/2 must not leak in.
    lua = """[[
Old Thing
Variant: Pre 1
Variant: Pre 2
Variant: Current
Ruby Ring
{variant:1}Grants Skill: Level (1-20) Fireball
{variant:1,2}100% of Fire Damage Converted to Cold Damage
{variant:3}Grants Skill: Level (1-20) Ice Nova
]]"""
    u = gen_uniques.parse_uniques(lua)["Old Thing"]
    assert u["grants"] == ["Ice Nova"]
    assert u["mechanics"] == []


def test_explicit_level_league_and_base_after_variant_tag():
    lua = """[[
Seeing Things
{variant:1}Old Mace
{variant:2}Plated Mace
Variant: A
Variant: Current
League: Rise of the Abyssal
Requires Level 55
Keystone Free Line
]]"""
    u = gen_uniques.parse_uniques(lua, bases={"Old Mace", "Plated Mace"})["Seeing Things"]
    assert u["base"] == "Plated Mace"
    assert (u["req_level"], u["league"]) == (55, "Rise of the Abyssal")


def test_repeated_name_keeps_first_block():
    lua = "[[\nTwin\nRuby\n]],[[\nTwin\nEmerald\n]]"
    assert gen_uniques.parse_uniques(lua)["Twin"]["base"] == "Ruby"


def test_base_level_fallback_and_determinism(tmp_path):
    (tmp_path / "Data" / "Bases").mkdir(parents=True)
    (tmp_path / "Data" / "Uniques").mkdir()
    (tmp_path / "TreeData" / "1_0").mkdir(parents=True)
    (tmp_path / "TreeData" / "1_0" / "tree.lua").write_text(
        'x={isKeystone=true,\nname="Giant\'s Blood",\n}', encoding="utf-8"
    )
    (tmp_path / "Data" / "Uniques" / "gloves.lua").write_text(SAMPLE, encoding="utf-8")
    bases = (
        'itemBases["a"] = {\n\tname = "Riveted Mitts",\n\ttype = "Gloves",\n'
        "\treq = { level = 11, str = 16, },\n}\n"
        'itemBases["b"] = {\n\tname = "Solar Amulet",\n\ttype = "Amulet",\n\treq = { },\n}\n'
        'itemBases["c"] = {\n\tname = "Sigil Crest Shield",\n\ttype = "Shield",\n'
        "\treq = { level = 33, },\n}\n"
    )
    (tmp_path / "Data" / "Bases" / "all.lua").write_text(bases, encoding="utf-8")
    out = gen_uniques.build(tmp_path, "v9")
    assert out == gen_uniques.build(tmp_path, "v9")
    got = out["uniques"]
    assert out["pob"] == "v9"
    assert (got["Treefingers"]["slot"], got["Treefingers"]["req_level"]) == ("gloves", 11)
    assert got["Oaksworn"]["slot"] == "offhand" and got["Oaksworn"]["req_level"] == 33
    assert got["Beacon of Azis"]["req_level"] == 1  # base without a level line


def test_stamp_matches_pin():
    pin = tomllib.loads((ROOT / "src" / "poecoach" / "engine" / "pin.toml").read_text("utf-8"))
    assert uniques.pob_version() == pin["engine"]["tag"]


def test_committed_json_shape_and_enabler_rule():
    raw = json.loads((ROOT / "src" / "poecoach" / "data" / "uniques.json").read_text("utf-8"))
    assert len(raw["uniques"]) > 400
    for u in raw["uniques"].values():
        assert set(u) == {
            *("base", "slot", "req_level", "grants", "keystones", "mechanics", "league"),
            *("drops", "gone"),
        }
        assert u["slot"] and u["req_level"]
    assert sum(bool(u["grants"]) for u in raw["uniques"].values()) > 90


def test_loader_facts_and_hand_list():
    o = uniques.unique_facts("Oaksworn")
    assert o and o.grants == ("Raise Shield",) and o.slot == "offhand"
    assert uniques.unique_facts("Treefingers").keystones == ("Giant's Blood",)
    assert uniques.unique_facts("The Anvil").enabler is False
    assert uniques.unique_facts("Blackflame").enabler is True  # enablers.toml [add]
    assert uniques.unique_facts("No Such Unique") is None


def test_hand_list_names_exist_and_have_reasons():
    hand = tomllib.loads((ROOT / "src" / "poecoach" / "data" / "enablers.toml").read_text("utf-8"))
    for table in ("add", "remove"):
        for name, reason in hand[table].items():
            assert uniques.unique_facts(name), name
            assert reason.strip()


def test_cold_load_is_fast():
    # Best of several cold loads: one slow run on a busy machine says nothing about the load.
    best = float("inf")
    for _ in range(5):
        uniques._load.cache_clear()
        t = time.perf_counter()
        uniques.unique_facts("Oaksworn")
        best = min(best, time.perf_counter() - t)
    assert best < 0.100


def test_generator_cli_help_runs():
    r = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True)
    assert r.returncode == 0


def test_weapon_class_skill_alone_is_not_an_enabler():
    assert uniques.unique_facts("Oaksworn").enabler is False  # only Raise Shield
    bloodbarrier = uniques.unique_facts("Bloodbarrier")
    assert bloodbarrier.grants == ("Parry",) and bloodbarrier.enabler is False


def test_weapon_class_skill_plus_another_skill_is_an_enabler():
    assert uniques.unique_facts("Svalinn").grants == ("Raise Shield", "Cast on Block")
    assert uniques.unique_facts("Svalinn").enabler is True
    assert uniques.unique_facts("Spire of Ire").enabler is True  # Spear Throw + Chaotic Surge


def test_to_facts_maps_record_to_wire_type():
    rec = uniques.unique_facts("Svalinn")
    f = uniques.to_facts(rec, True)
    assert isinstance(f, UniqueFacts) and f.used_by_build is True
    assert (f.name, f.req_level, f.enabler, f.grants) == (
        "Svalinn",
        rec.req_level,
        True,
        rec.grants,
    )
    assert uniques.to_facts(rec, False).used_by_build is False
