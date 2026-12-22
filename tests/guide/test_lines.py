import importlib.util
from pathlib import Path

import pytest

from poecoach.guide.lines import Gem, gem_info, gem_name, gems

GEMS = "Metadata/Items/Gems/"

_spec = importlib.util.spec_from_file_location(
    "gen_gems", Path(__file__).resolve().parents[2] / "scripts" / "gen_gems.py"
)
gen_gems = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen_gems)

# Trimmed from PoB2 v0.26.0 Data/Gems.lua.
LUA = """return {
\t["Metadata/Items/Gems/SkillGemMultishotSupport"] = {
\t\tname = "Multishot I",
\t\tgameId = "Metadata/Items/Gems/SupportGemScattershot",
\t\ttags = {
\t\t\tsupport = true,
\t\t},
\t\tgemType = "Support",
\t\tgemFamily = "Additional Projectiles",
\t},
\t["Metadata/Items/Gems/SkillGemIceNova"] = {
\t\tname = "Ice Nova",
\t\tgameId = "Metadata/Items/Gems/SkillGemIceNova",
\t\tgemType = "Spell",
\t},
}
"""


def test_gem_name_is_the_real_name_not_the_id():
    assert gem_name(GEMS + "SupportGemScattershot") == "Multishot I"


def test_gem_info_type_and_family():
    assert gem_info(GEMS + "SupportGemScattershot") == Gem(
        "Multishot I", "Support", "Additional Projectiles"
    )
    # a support whose id lacks "SupportGem"
    assert gem_info(GEMS + "SupportOlrothsConviction").type == "Support"


@pytest.mark.parametrize(
    ("gem_id", "name"),
    [(GEMS + "SkillGemNotYetReleased", "Not Yet Released"), ("SupportGemNewThing", "New Thing")],
)
def test_unknown_id_falls_back_to_the_id_words(gem_id, name):
    assert gem_info(gem_id) is None
    assert gem_name(gem_id) == name


def test_empty_id():
    assert gem_info("") is None
    assert gem_name("") == ""


def test_generator_keys_by_game_id_and_repeats_identically(tmp_path):
    (tmp_path / "Data").mkdir()
    (tmp_path / "Data" / "Gems.lua").write_text(LUA, encoding="utf-8")
    assert gen_gems.parse_gems(LUA) == {
        "SupportGemScattershot": ["Multishot I", "Support", "Additional Projectiles"],
        "SkillGemIceNova": ["Ice Nova", "Spell", None],
    }
    out = [tmp_path / "a.json", tmp_path / "b.json"]
    for path in out:
        assert gen_gems.main([str(tmp_path), "--out", str(path)]) == 0
    assert out[0].read_bytes() == out[1].read_bytes()


def test_generator_refuses_two_gems_on_one_id():
    ice = 'gameId = "Metadata/Items/Gems/SkillGemIceNova"'
    clash = LUA.replace(ice, 'gameId = "Metadata/Items/Gems/SupportGemScattershot"')
    with pytest.raises(ValueError, match="SupportGemScattershot"):
        gen_gems.parse_gems(clash)


def test_generator_reports_a_missing_engine(tmp_path):
    assert gen_gems.main([str(tmp_path), "--out", str(tmp_path / "x.json")]) == 1
    assert not (tmp_path / "x.json").exists()


def test_gems_table_is_keyed_by_id_tail():
    assert gems()["SupportGemScattershot"][0] == "Multishot I"
