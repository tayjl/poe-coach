from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.core.skillspage import skills_page
from poecoach.guide.lookup import guide_status
from poecoach.guide.pobguide import choose_guide, pob_guide_builds, pob_guide_family
from poecoach.guide.stages import group_families, pick_stage
from poecoach.ingest.buildfile import scan_folder
from poecoach.ingest.pobxml import read_skills

POB = Path(__file__).parent.parent / "fixtures" / "pob"
BUILDS = Path(__file__).parent.parent / "fixtures" / "build"
# Derived fixture (see fixtures/pob/README.md): replace with a real multi-ItemSet guide export.
XML = (POB / "guide_two_sets.xml").read_text(encoding="utf-8")
STAGES = (POB / "guide_stage_sets.xml").read_text(encoding="utf-8")


def test_item_sets_become_synthetic_build_files():
    builds = pob_guide_builds(XML)
    assert [b.name for b in builds] == ["Act 1-3", "Endgame"]
    assert [b.path.name for b in builds] == ["1", "2"]
    assert builds[0].path.parent.name.startswith("pob:") and len(builds[0].sha256) == 64
    assert builds[0].skills  # from <Skills>


def test_slots_unique_and_rare_priorities():
    endgame = pob_guide_builds(XML)[1]
    by = {s.slot: s for s in endgame.slots}
    assert by["Weapon1"].unique_name == "Lifesprig"
    ring = by["Ring1"]
    assert ring.unique_name is None
    assert [p.text_raw for p in ring.priorities][:2] == [
        "+82 to maximum Mana",
        "+16 to Intelligence",
    ]
    assert [p.rank for p in ring.priorities] == [1, 2, 3]  # implicit excluded
    assert "Weapon1" not in {s.slot for s in pob_guide_builds(XML)[0].slots}  # emptied in set 1


def test_stages_are_ordered_and_lookup_works():
    fam = pob_guide_family(XML)
    assert [s.label for s in fam.stages] == ["Act 1-3", "Endgame"]  # the set titles, untrimmed
    assert fam.stages[0].act_from == 1
    act = pick_stage(fam, 1, 10)
    assert act.label == "Act 1-3"
    ref = guide_status(fam, act, "Weapon1", "Lifesprig", 10)
    assert (ref.status, ref.from_stage) == ("later", "Endgame")


def test_unknown_titles_keep_file_order():
    xml = XML.replace('title="Act 1-3"', 'title="Zeta"').replace('title="Endgame"', 'title="Alpha"')
    fam = pob_guide_family(xml)
    assert [s.ordinal for s in fam.stages] == [0, 1]
    assert [s.build.name for s in fam.stages] == ["Zeta", "Alpha"]
    assert [s.label for s in fam.stages] == ["Zeta", "Alpha"]  # not the "1"/"2" file number


def test_no_item_sets():
    assert pob_guide_family(XML.replace("<Items ", "<Nope ").replace("</Items>", "</Nope>")) is None


def test_sets_and_specs_pair_with_item_sets_by_title():
    act1, act2, endgame = pob_guide_builds(STAGES)
    assert [k.id for k in act1.skills] == ["Metadata/Items/Gem/SkillGemManaDrain"]
    assert [k.id for k in act2.skills] == ["Metadata/Items/Gem/SkillGemContagion"]
    assert act2.skills[0].supports == ("Metadata/Items/Gems/SupportGemScattershot",)
    assert [p.id for p in act1.passives] == ["101", "102"]
    assert endgame.skills == ()  # no "Endgame" skill set: not another stage's
    assert endgame.passives == ()  # its own spec is empty


def test_weapon_sets_and_no_level_intervals():
    act2 = pob_guide_builds(STAGES)[1]
    assert [(p.id, p.weapon_set) for p in act2.passives] == [
        ("101", None),
        ("102", None),
        ("103", 1),
        ("104", 2),
    ]
    assert all(p.level_interval is None for p in act2.passives)


def test_several_sets_with_no_matching_title_are_left_out():
    xml = STAGES.replace('title="Act 1">\n\t\t\t<Slot', 'title="Other">\n\t\t\t<Slot')
    other = pob_guide_builds(xml)[0]
    assert (other.name, other.skills, other.passives) == ("Other", (), ())


def test_untitled_item_set_matches_none_of_several():
    untitled = pob_guide_builds(STAGES.replace('<ItemSet id="1" title="Act 1">', "<ItemSet>"))[0]
    assert (untitled.skills, untitled.passives) == ((), ())


def test_one_skill_set_and_spec_serve_every_stage():
    act1, endgame = pob_guide_builds(XML)
    assert act1.skills and act1.skills == endgame.skills
    assert act1.passives and act1.passives == endgame.passives
    assert all(p.id.isdigit() for p in act1.passives)
    assert {p.id for p in act1.passives if p.weapon_set == 1} >= {"3492", "56063"}


def test_passives_do_not_move_level_floors_or_stage_choice():
    fam = pob_guide_family(STAGES)
    assert [(s.lvl_min, s.lvl_max) for s in fam.stages] == [(1, 100)] * 3
    bare = group_families([replace(b, passives=()) for b in pob_guide_builds(STAGES)])[0]
    for act in (None, 1, 2):
        for level in (None, 1, 50, 100):
            assert pick_stage(fam, act, level).label == pick_stage(bare, act, level).label


def test_build_file_wins_unless_pinned():
    builds, _ = scan_folder(BUILDS)
    mine = [b for b in builds if "Fake Guide" in b.name]
    pasted = pob_guide_family(XML)
    assert choose_guide(mine, pasted, False) is not pasted
    assert choose_guide(mine, pasted, False).author == "FAKEAUTHOR"
    assert choose_guide(mine, pasted, True) is pasted
    assert choose_guide([], pasted, False) is pasted
    assert choose_guide(mine, None, True).key == group_families(mine)[0].key
    assert choose_guide([], None, False) is None


def _code(groups):
    body = "".join(
        f'<Skill enabled="{on}">'
        + "".join(f'<Gem gemId="Metadata/Items/Gems/{g}" enabled="true"/>' for g in gems)
        + "</Skill>"
        for on, gems in groups
    )
    return (
        f'<PathOfBuilding2><Build level="60" mainSocketGroup="1"/><Skills>{body}</Skills>'
        '<Items><ItemSet id="1"/></Items></PathOfBuilding2>'
    )


@pytest.mark.parametrize(
    "groups",
    [
        [("true", ["SkillGemCastOnCritical", "SkillGemComet", "SupportGemScattershot"])],
        [("false", ["SkillGemSpark", "SupportGemScattershot"]), ("true", ["SkillGemComet"])],
        [("true", ["SkillGemSpark", "SupportOlrothsConviction"])],
        [("true", ["SupportOlrothsConviction", "SkillGemSpark"])],
    ],
    ids=["two actives", "disabled group", "odd support", "odd support first"],
)
def test_same_code_as_build_and_guide_has_no_differences(groups):
    xml = _code(groups)
    stage = pob_guide_family(xml).stages[0]
    page = skills_page(read_skills(xml), stage, None, 60, None)
    assert page.changes == ()
    assert {r.state for r in page.rows if r.enabled} == {"match"}
    assert {g.state for r in page.rows if r.enabled for g in r.supports} <= {"match"}


def test_disabled_group_rule_and_unknown_support_id():
    xml = _code([("true", ["SkillGemNew", "SupportGemNew"])])
    assert [(k.id[-11:], k.supports) for k in pob_guide_builds(xml)[0].skills] == [
        ("SkillGemNew", ("Metadata/Items/Gems/SupportGemNew",))
    ]
    # PoB's rule: neither `enabled` nor `active` means disabled.
    assert pob_guide_builds(xml.replace('<Skill enabled="true">', "<Skill>"))[0].skills == ()
    active = xml.replace('<Skill enabled="true">', '<Skill active="true">')
    assert pob_guide_builds(active)[0].skills


def test_a_gem_without_an_id_is_known_by_its_name():
    xml = (
        '<PathOfBuilding2><Skills><Skill enabled="true">'
        '<Gem nameSpec="Comet"/><Gem nameSpec="Multishot I"/><Gem nameSpec="Spark"/>'
        '<Gem nameSpec="Brand New Gem"/><Gem/>'
        '</Skill></Skills><Items><ItemSet id="1"/></Items></PathOfBuilding2>'
    )
    skills = pob_guide_builds(xml)[0].skills
    # a unique name gives the id; a repeated or unknown one stays a name
    assert [k.id for k in skills] == ["SkillGemComet", "Spark", "Brand New Gem"]
    assert [s.rsplit("/", 1)[-1] for s in skills[0].supports] == ["SupportGemScattershot"]


@pytest.mark.parametrize("count", ["\u00b2", "9" * 5000])
def test_an_unreadable_implicit_count_loads_the_item_without_mods(count):
    xml = XML.replace("Implicits: ", f"Implicits: {count}\nWas: ")
    assert xml != XML
    builds = pob_guide_builds(xml)
    assert [b.name for b in builds] == ["Act 1-3", "Endgame"]
    by = {s.slot: s for s in builds[1].slots}
    assert by["Weapon1"].unique_name == "Lifesprig"  # named, so it needs no mods
    assert "Ring1" not in by  # a rare without mods asks for nothing
