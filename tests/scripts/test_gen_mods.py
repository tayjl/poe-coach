"""scripts/gen_mods.py on a tiny fake PoB2 Data folder."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "gen_mods.py"
spec = importlib.util.spec_from_file_location("gen_mods", SCRIPT)
assert spec and spec.loader
gen_mods = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen_mods)


def _mod(key: str, lines: list[str], hashes: dict[int, str]) -> str:
    texts = ", ".join(f'"{t}"' for t in lines)
    trade = " ".join(f'[{h}] = {{ "{t}" }},' for h, t in hashes.items())
    return (
        f'	["{key}"] = {{ type = "Suffix", affix = "x", {texts}, statOrder = {{ 1 }}, level = 1, '
        'group = "g", weightKey = { }, weightVal = { }, modTags = { }, '
        f"tradeHashes = {{ {trade} }} }},"
    )


MOD_ITEM = "\n".join(
    [
        "-- generated",
        "return {",
        _mod("Strength1", ["+(5-8) to Strength"], {4080418644: "+(5-8) to Strength"}),
        _mod(
            "Armour1",
            ["+(9-16) to Armour", "+(6-10) to Evasion Rating"],
            {3484657501: "+(9-16) to Armour", 53045048: "+(6-10) to Evasion Rating"},
        ),
        _mod(
            "Phys1",
            ["Adds (1-2) to 3 Physical Damage to Attacks"],
            {3032590688: "Adds (1-2) to 3 Physical Damage to Attacks"},
        ),
        _mod("Dup1", ["+(9-12) to Strength"], {999: "+(9-12) to Strength"}),
        _mod("Junk1", ["(1-2)"], {1: "(1-2)"}),
        _mod("NoHash", ["ignored"], {}),
        "}",
    ]
)

RING_BASES = """-- generated
return function(itemBases)

itemBases["Metadata/Items/Rings/FourRing1"] = {
	name = "Iron Ring",
	type = "Ring",
	tags = { default = true, ring = true, },
	implicit = "Adds 1 to 4 Physical Damage to Attacks",
	req = { },
}
itemBases["Metadata/Items/Rings/FourRing2"] = {
	name = "Lazuli Ring",
	type = "Ring",
	req = { },
}
end
"""

WAND_BASES = """return function(itemBases)
itemBases["Metadata/Items/Weapons/Wands/FourWand1"] = {
	name = "Withered Wand",
	type = "Wand",
}
itemBases["Metadata/Items/Fishing/Rod"] = {
	name = "Odd Thing",
	type = "Mystery Type",
}
end
"""


@pytest.fixture
def pob(tmp_path: Path) -> Path:
    data = tmp_path / "pob" / "Data"
    (data / "Bases").mkdir(parents=True)
    (data / "ModItem.lua").write_text(MOD_ITEM, encoding="utf-8")
    (data / "Bases" / "ring.lua").write_text(RING_BASES, encoding="utf-8")
    (data / "Bases" / "wand.lua").write_text(WAND_BASES, encoding="utf-8")
    return tmp_path / "pob"


def test_generates_stamped_json(pob: Path, tmp_path: Path):
    out = tmp_path / "out" / "mods.json"
    assert gen_mods.main([str(pob), "--out", str(out), "--version", "9.9.9"]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["pob_version"] == "9.9.9"
    assert data["generated"].endswith("Z")
    # first definition wins on a clash (Strength1 before Dup1); multi-line mods give one entry each
    assert data["mods"] == {
        "# to Strength": "stat_4080418644",
        "# to Armour": "stat_3484657501",
        "# to Evasion Rating": "stat_53045048",
        "Adds # to # Physical Damage to Attacks": "stat_3032590688",
    }
    assert data["bases"] == {"Iron Ring": "Ring", "Lazuli Ring": "Ring", "Withered Wand": "Wand"}
    assert data["types"] == {
        "Ring": {"class": "Rings", "slot": "ring"},
        "Wand": {"class": "Wands", "slot": "weapon"},
    }


def test_output_is_deterministic_apart_from_stamp(pob: Path):
    a = gen_mods.build(pob, "1", "t")
    b = gen_mods.build(pob, "1", "t")
    assert a == b and list(a["mods"]) == sorted(a["mods"])


def test_rejects_folder_without_data(tmp_path: Path):
    with pytest.raises(SystemExit):
        gen_mods.build(tmp_path, "1", "t")


def test_rejects_empty_data(tmp_path: Path):
    (tmp_path / "Data" / "Bases").mkdir(parents=True)
    with pytest.raises(SystemExit):
        gen_mods.build(tmp_path, "1", "t")


def test_template_matches_item_text_normalisation():
    from poecoach.ingest.itemtext import mod_template

    for text in (
        "+(5-8) to Strength",
        "-(10-5)% to X",
        "Adds (1-2) to (4-6) Fire Damage",
        "(2.5-3.5)% a",
    ):
        assert gen_mods.template(text) == mod_template(text)
