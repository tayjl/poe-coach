import contextlib
import time
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from poecoach.calc.slots import BUILD_TO_POB, POB_GEAR_SLOTS, build_slot, pob_slot
from poecoach.ingest.pobcode import PobCodeError, decode_pob_code, encode_pob_code
from poecoach.ingest.pobxml import (
    apply_overrides,
    parse_root,
    read_pob_xml,
    read_skills,
    read_spec,
    set_resistance_penalty,
    write_spec,
)

FIX = Path(__file__).parent.parent / "fixtures" / "pob"
JANE = (FIX / "jane_lich.xml").read_text(encoding="utf-8")
TITAN = (FIX / "titan_2h.xml").read_text(encoding="utf-8")

NEW_RING = "Rarity: RARE\nDoom Coil\nSapphire Ring\n--------\n+40 to maximum Life"


def test_read_jane():
    b = read_pob_xml(JANE)
    assert (b.class_name, b.ascendancy, b.level, b.tree_version) == ("Witch", "Lich", 50, "1_0")
    assert b.slots["Ring 1"].startswith("Rarity: RARE\nCataclysm Circle\nPrismatic Ring")
    assert "Ring 3" not in b.slots and "Arm 1" not in b.slots  # itemId 0 = empty
    assert {"Helmet", "Body Armour", "Weapon 1", "Charm 1", "Flask 1"} <= set(b.slots)
    names = [g.name for g in b.gems]
    assert "Soul Extraction" in names and "Mana Drain" in names
    assert all(g.gem_id.startswith("Metadata/Items/Gem") for g in b.gems)


def test_read_titan_uses_active_item_set():
    b = read_pob_xml(TITAN)
    assert (b.class_name, b.ascendancy, b.level) == ("Warrior", "Titan", 96)
    assert "Weapon 1" in b.slots and "Weapon 2" in b.slots


def test_legacy_tree_version():
    assert read_pob_xml((FIX / "titan_2h_tree05.xml").read_text(encoding="utf-8")).tree_version == (
        "0_5"
    )


def _two_specs(active: str | None) -> str:
    attr = "" if active is None else f' activeSpec="{active}"'
    return (
        f"<PathOfBuilding2><Tree{attr}>"
        '<Spec treeVersion="0_1" classInternalId="1" nodes="1,2"/>'
        '<Spec treeVersion="1_0" classInternalId="2" nodes="3,4">'
        '<Sockets><Socket nodeId="3" itemId="7"/></Sockets></Spec>'
        "</Tree></PathOfBuilding2>"
    )


def test_active_spec_is_a_position():
    xml = _two_specs("2")
    spec = read_spec(xml)
    assert spec is not None and spec.nodes == (3, 4)
    assert read_pob_xml(xml).tree_version == "1_0"

    out = write_spec(xml, replace(spec, nodes=(5, 6)))
    first, second = parse_root(out).findall("Tree/Spec")
    assert ET.tostring(first) == ET.tostring(parse_root(xml).find("Tree/Spec"))
    assert second.get("nodes") == "5,6"
    assert second.find("Sockets/Socket").get("itemId") == "7"


def test_a_too_high_active_spec_means_the_last():
    xml = _two_specs("3")
    spec = read_spec(xml)
    assert spec is not None and spec.nodes == (3, 4)
    out = write_spec(xml, replace(spec, nodes=(9,)))
    assert [s.get("nodes") for s in parse_root(out).findall("Tree/Spec")] == ["1,2", "9"]


@pytest.mark.parametrize("active", [None, "", "x", "-1", "0"])
def test_unusable_active_spec_means_the_first(active):
    xml = _two_specs(active)
    spec = read_spec(xml)
    assert spec is not None and spec.nodes == (1, 2)
    out = write_spec(xml, replace(spec, nodes=(9,)))
    assert [s.get("nodes") for s in parse_root(out).findall("Tree/Spec")] == ["9", "3,4"]


def _skills_xml(main: str = ' mainSocketGroup="2"') -> str:
    return (
        f'<PathOfBuilding2><Build{main}/><Skills activeSkillSet="5">'
        '<SkillSet id="1"><Skill enabled="true"><Gem nameSpec="Other"/></Skill></SkillSet>'
        '<SkillSet id="5">'
        '<Skill enabled="false"><Gem nameSpec="Spark" level="3" quality="20"/>'
        '<Gem nameSpec="Added" enabled="false"/></Skill>'
        '<Skill enabled="true"><Gem nameSpec="Fireball" quality="0"/></Skill>'
        "<Skill/>"
        "</SkillSet></Skills></PathOfBuilding2>"
    )


def test_read_skills_active_set_groups_main_and_quality():
    off, main, empty = read_skills(_skills_xml())
    assert [g.name for g in off.gems] == ["Spark", "Added"]
    assert (off.main, off.enabled) == (False, False)
    assert [(g.level, g.quality, g.enabled) for g in off.gems] == [
        (3, 20, True),
        (None, None, False),
    ]
    assert (main.main, main.enabled, main.gems[0].quality) == (True, True, 0)
    assert (empty.gems, empty.main, empty.enabled) == ((), False, False)


@pytest.mark.parametrize(
    ("attr", "expected"),
    [
        ("", 0),
        (' mainSocketGroup="x"', 0),
        (' mainSocketGroup="9"', 2),
        (' mainSocketGroup="0"', None),
    ],
)
def test_read_skills_main_group_edges(attr, expected):
    mains = [n for n, s in enumerate(read_skills(_skills_xml(attr))) if s.main]
    assert mains == ([] if expected is None else [expected])


def test_read_skills_old_and_empty_saves():
    group = '<Skill enabled="true"><Gem nameSpec="A"/></Skill>'
    old = f"<PathOfBuilding2><Skills>{group}</Skills></PathOfBuilding2>"
    assert [g.name for s in read_skills(old) for g in s.gems] == ["A"]
    assert read_skills("<PathOfBuilding2/>") == ()
    jane = read_skills(JANE)
    assert tuple(g for s in jane for g in s.gems) == read_pob_xml(JANE).gems
    assert sum(s.main for s in jane) == 1


def test_read_rejects_poe1_and_garbage():
    with pytest.raises(PobCodeError):
        read_pob_xml("<PathOfBuilding/>")
    with pytest.raises(PobCodeError):
        read_pob_xml("<nope")


def test_apply_overrides_replaces_slot_item_only():
    before = read_pob_xml(JANE)
    out = apply_overrides(JANE, {"Ring 2": NEW_RING, "Ring 3": NEW_RING})
    after = read_pob_xml(out)
    assert after.slots["Ring 2"] == NEW_RING
    assert after.slots["Ring 3"] == NEW_RING  # was empty
    assert after.slots["Ring 1"] == before.slots["Ring 1"]
    assert {k: v for k, v in after.slots.items() if k not in ("Ring 2", "Ring 3")} == {
        k: v for k, v in before.slots.items() if k != "Ring 2"
    }
    assert after.gems == before.gems and after.level == before.level
    assert apply_overrides(JANE, {}) is not None
    assert read_pob_xml(apply_overrides(JANE, {})) == before


def test_apply_overrides_leaves_other_item_sets_alone():
    two = JANE.replace(
        '<ItemSet id="1" title="Default" weaponSet="1">',
        '<ItemSet id="2" title="Other" weaponSet="1"><Slot itemId="1" itemPbURL="" name="Ring 1"/>'
        '</ItemSet><ItemSet id="1" title="Default" weaponSet="1">',
    )
    out = apply_overrides(two, {"Ring 1": NEW_RING})
    assert read_pob_xml(out).slots["Ring 1"] == NEW_RING
    assert 'itemId="1"' in out.split('title="Other"')[1].split("</ItemSet>")[0]


def test_apply_overrides_unknown_slot():
    with pytest.raises(ValueError, match="Ring 9"):
        apply_overrides(JANE, {"Ring 9": NEW_RING})


def test_set_resistance_penalty_adds_then_updates():
    out = set_resistance_penalty(JANE, -20)
    assert 'name="resistancePenalty" number="-20"' in out or (
        'number="-20"' in out and 'name="resistancePenalty"' in out
    )
    again = set_resistance_penalty(out, -60)
    assert again.count('name="resistancePenalty"') == 1
    assert 'number="-60"' in again and 'number="-20"' not in again
    assert read_pob_xml(again) == read_pob_xml(JANE)


def test_set_resistance_penalty_overwrites_string_value():
    xml = (
        '<PathOfBuilding2><Config activeConfigSet="1"><ConfigSet id="1">'
        '<Input string="x" name="resistancePenalty"/></ConfigSet></Config></PathOfBuilding2>'
    )
    out = set_resistance_penalty(xml, 0)
    assert "string=" not in out and 'number="0"' in out


def test_slot_map_covers_every_pob_gear_slot_in_the_fixtures():
    used = set(read_pob_xml(JANE).slots) | set(read_pob_xml(TITAN).slots)
    assert used <= set(POB_GEAR_SLOTS)
    for build_id, pob in BUILD_TO_POB.items():
        assert build_slot(pob) == build_id and pob_slot(build_id) == pob
    assert pob_slot("Nope") is None and build_slot("Nope") is None
    # ids seen in real Build Planner files
    real = "Weapon1 Weapon2 Offhand1 Offhand2 Helm1 BodyArmour1 Gloves1 Boots1 Amulet1 Ring1"
    real += " Ring2 Belt1 Charm1 Flask1"
    assert all(pob_slot(i) for i in real.split())


def test_read_and_overrides_refuse_entity_bomb():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><PathOfBuilding2>&a;</PathOfBuilding2>'
    with pytest.raises(PobCodeError, match="isn't a Path of Building 2 build"):
        read_pob_xml(bomb)
    with pytest.raises(PobCodeError, match="isn't a Path of Building 2 build"):
        apply_overrides(bomb, {})


def test_weapon_set_3_maps_and_overrides_accept_it():
    assert pob_slot("Weapon3") == "Weapon 1 Set 3" and pob_slot("Offhand3") == "Weapon 2 Set 3"
    assert build_slot("Weapon 2 Set 3") == "Offhand3"
    assert {"Weapon 1 Set 3", "Weapon 2 Set 3"} <= set(POB_GEAR_SLOTS)
    out = apply_overrides(JANE, {"Weapon 1 Set 3": "Rarity: NORMAL\nDriftwood Wand"})
    assert 'name="Weapon 1 Set 3"' in out


def test_write_spec_keeps_variants_and_second_ascendancy_of_the_same_ascendancy():
    xml = (
        '<PathOfBuilding2><Tree activeSpec="1"><Spec treeVersion="1_0" classInternalId="1" '
        'ascendancyInternalId="Witch3" secondaryAscendClassId="1" nodes="1,2"><Overrides>'
        '<VariantOverride nodeId="2" effectId="9"/></Overrides></Spec></Tree></PathOfBuilding2>'
    )
    spec = read_spec(xml)
    assert spec is not None
    new = parse_root(write_spec(xml, replace(spec, nodes=(1, 2, 3)))).find("Tree/Spec")
    assert new.get("secondaryAscendClassId") == "1"
    assert new.find("Overrides/VariantOverride").attrib == {"nodeId": "2", "effectId": "9"}

    other = replace(spec, ascendancy_internal_id="Witch1")
    new = parse_root(write_spec(xml, other)).find("Tree/Spec")
    assert new.get("secondaryAscendClassId") is None
    assert new.find("Overrides/VariantOverride") is None


# -- line breaks and tabs inside attributes (PoB's custom mods and two-line quest rewards) ------


def _custom_mods(xml: str) -> str:
    return next(i for i in parse_root(xml).iter("Input") if i.get("name") == "customMods").get(
        "string"
    )


@pytest.mark.parametrize("eol", ["\n", "\r\n", "\r"], ids=["lf", "crlf", "cr"])
def test_line_breaks_and_tabs_in_attributes_survive_read_and_write(eol):
    xml = (
        "<PathOfBuilding2><Config activeConfigSet='1'><ConfigSet id='1'>"
        f"<Input name='customMods' string='a > \"b\"{eol}{eol}\tc'/>"
        "</ConfigSet></Config></PathOfBuilding2>"
    )
    assert _custom_mods(xml) == 'a > "b"\n\n\tc'
    out = set_resistance_penalty(xml, -60)
    # PoB's own reader takes the raw characters; it does not decode &#10;
    assert 'string="a &gt; &quot;b&quot;\n\n\tc"' in out
    assert "&#" not in out
    assert _custom_mods(out) == 'a > "b"\n\n\tc'


def test_line_breaks_outside_attribute_values_are_left_alone():
    xml = (
        '<?xml version="1.0"?>\n<!-- <a b="\n"> -->\n<PathOfBuilding2\n\ta="1"\n>'
        '<Item>x="\ny"</Item><![CDATA[<a b="\n">]]></PathOfBuilding2>'
    )
    root = parse_root(xml)
    assert root.attrib == {"a": "1"}
    assert root.find("Item").text == 'x="\ny"'
    assert root.find("Item").tail == '<a b="\n">'


def test_a_processing_instruction_cannot_hide_the_markup_after_it():
    xml = '<PathOfBuilding2><?x <!-- ?><Config a="1\n2"/><!-- --></PathOfBuilding2>'
    assert parse_root(xml).find("Config").get("a") == "1\n2"


def _parse_seconds(head: str, opener: str, tail: str, count: int) -> float:
    xml = head + opener * count + tail
    best = float("inf")
    for _ in range(3):
        started = time.perf_counter()
        with contextlib.suppress(PobCodeError):  # the unterminated ones are refused
            parse_root(xml)
        best = min(best, time.perf_counter() - started)
    return best


@pytest.mark.parametrize(
    ("head", "opener", "tail"),
    [
        ("<PathOfBuilding2><?x ", "<!--", "?></PathOfBuilding2>"),
        ("<PathOfBuilding2><?x ", "<![CDATA[", "?></PathOfBuilding2>"),
        ("<PathOfBuilding2>", "<!--", ""),
        ("<PathOfBuilding2>", "<![CDATA[", ""),
        ("<PathOfBuilding2>", "<?", ""),
    ],
    ids=["comments-in-pi", "cdata-in-pi", "open-comment", "open-cdata", "open-pi"],
)
def test_many_unclosed_openers_take_linear_time(head, opener, tail):
    # 8 times the input: about 8 times as long when linear, 64 times when every opener rescans.
    small = _parse_seconds(head, opener, tail, 1000)
    assert _parse_seconds(head, opener, tail, 8000) < 24 * small + 0.1


def test_an_entity_in_the_source_stays_text():
    xml = '<PathOfBuilding2><Build a="&amp;#10;"/></PathOfBuilding2>'
    assert 'a="&amp;#10;"' in set_resistance_penalty(xml, -60)


@pytest.mark.parametrize(
    "xml",
    [
        '<!DOCTYPE x [<!ENTITY a "b">]><PathOfBuilding2 a="\n"/>',
        '<PathOfBuilding2 a="\n<"/>',
        '<PathOfBuilding2 a="\n',
    ],
    ids=["dtd", "lt-in-attribute", "unterminated"],
)
def test_bad_xml_is_still_refused(xml):
    with pytest.raises(PobCodeError):
        parse_root(xml)


def test_a_pasted_code_keeps_custom_mods():
    xml = (FIX / "custom_mods.xml").read_text(encoding="utf-8")
    assert _custom_mods(decode_pob_code(encode_pob_code(xml))).count("\n") == 2
