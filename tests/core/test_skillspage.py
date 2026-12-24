from pathlib import Path

import pytest

from poecoach.core.skillspage import GemRow, SkillChange, SkillsPage, skills_page
from poecoach.guide.pobguide import pob_guide_family
from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import BuildFile, Skill
from poecoach.ingest.pobcode import decode_pob_code
from poecoach.ingest.pobxml import PobGem, PobSkill, parse_root, read_skills

SPARK, COMET, NOVA = "SkillGemSpark", "SkillGemComet", "SkillGemIceNova"
MULTI1, MULTI2 = "SupportGemScattershot", "SupportGemScattershotTwo"
WILD2 = "SupportGemWildshardsTwo"  # same family as Multishot, another gem
TEMPO2 = "SupportGemMartialTempoTwo"
AT = "2026-12-22T10:00:00"
POB = Path(__file__).parent.parent / "fixtures" / "pob"


def _id(tail):
    return f"Metadata/Items/Gems/{tail}"


def gem(tail="", name="", level=None, quality=None, enabled=True):
    return PobGem(name, _id(tail) if tail else "", level, enabled, quality)


def group(*gems, main=False, enabled=True):
    return PobSkill(tuple(gem(g) if isinstance(g, str) else g for g in gems), main, enabled)


def skill(tail, *supports, levels=None):
    return Skill(_id(tail), levels, tuple(_id(s) for s in supports))


def stage(*skills, label="Act 1"):
    build = BuildFile(Path("x.build"), "", label, "", "", "", skills=skills)
    return Stage(0, label, 1, 1, 1, 100, build)


def page(mine, cur, nxt=None, level=20) -> SkillsPage:
    return skills_page(mine, cur, nxt, level, AT)


def states(p):
    return [(r.name, r.state) for r in p.rows]


def gems(row):
    return [(g.name, g.state) for g in row.supports]


def change_names(p):
    return [(c.kind, c.skill, c.gem, c.stage) for c in p.changes]


def test_no_build_shows_guide_rows_with_no_state():
    p = page(None, stage(skill(SPARK, MULTI1)), stage(skill(COMET), label="Act 2"))
    assert p.missing == "no_build"
    assert states(p) == [("Spark", None)]
    assert p.rows[0].supports == (GemRow("Multishot I", None),)
    assert p.rows[0].level is None and p.rows[0].quality is None
    assert p.changes == () and p.build_at is None
    assert (p.stage, p.next_stage) == ("Act 1", "Act 2")


def test_no_guide_and_stage_without_skills_are_not_compared():
    mine = (group(SPARK, MULTI1, main=True),)
    for cur in (None, stage()):
        p = page(mine, cur, stage(skill(COMET), label="Act 2"))
        assert p.missing == "no_guide"
        assert states(p) == [("Spark", None)]
        assert gems(p.rows[0]) == [("Multishot I", None)]
        assert p.changes == () and p.build_at == AT


def test_neither():
    assert page(None, None) == SkillsPage(missing="neither")


def test_empty_next_stage_adds_nothing():
    p = page((group(SPARK),), stage(skill(SPARK)), stage(label="Act 2"))
    assert p.changes == () and p.next_stage == "Act 2"


def test_empty_build_is_known_to_lack_the_skill():
    assert states(page((), stage(skill(SPARK)))) == [("Spark", "missing")]


def test_match_keeps_my_level_and_quality():
    mine = (group(gem(SPARK, level=12, quality=0), gem(MULTI1, level=3), main=True),)
    p = page(mine, stage(skill(SPARK, MULTI1)))
    (row,) = p.rows
    assert (row.state, row.level, row.quality, row.main) == ("match", 12, 0, True)
    assert row.supports == (GemRow("Multishot I", "match", 3, None),)
    assert p.missing is None and p.changes == ()


def test_partial_missing_and_extra():
    mine = (group(SPARK, TEMPO2, main=True), group(NOVA))
    p = page(mine, stage(skill(SPARK, MULTI1), skill(COMET, MULTI1)))
    assert states(p) == [("Spark", "partial"), ("Ice Nova", "extra"), ("Comet", "missing")]
    assert gems(p.rows[0]) == [("Multishot I", "missing"), ("Rapid Attacks II", "extra")]
    assert gems(p.rows[2]) == [("Multishot I", "missing")]
    assert change_names(p) == [
        ("add_support", "Spark", "Multishot I", None),
        ("add_skill", "Comet", "Comet", None),
    ]


def test_extra_supports_alone_are_not_a_change():
    p = page((group(SPARK, MULTI1),), stage(skill(SPARK)))
    assert states(p) == [("Spark", "match")]
    assert gems(p.rows[0]) == [("Multishot I", "extra")]
    assert p.changes == ()


def test_upgrade_needs_the_same_name_not_only_the_family():
    p = page((group(SPARK, MULTI1),), stage(skill(SPARK, MULTI2)))
    assert p.rows[0].supports == (GemRow("Multishot II", "upgrade", replaces="Multishot I"),)
    assert p.changes == (
        SkillChange(
            "upgrade_support", "Spark", "Multishot II", "Multishot I", gem_id=_id(MULTI2), group=0
        ),
    )

    other = page((group(SPARK, WILD2),), stage(skill(SPARK, MULTI2)))
    assert gems(other.rows[0]) == [("Multishot II", "missing"), ("Wildshards II", "extra")]


def test_higher_rank_than_the_guide_is_not_a_gap():
    p = page((group(SPARK, MULTI2),), stage(skill(SPARK, MULTI1)))
    assert states(p) == [("Spark", "match")]
    assert gems(p.rows[0]) == [("Multishot II", "match")]


def test_no_id_matches_by_unique_name():
    mine = (group(gem(name="Comet"), gem(name="Multishot I")),)
    p = page(mine, stage(skill(COMET, MULTI1)))
    assert states(p) == [("Comet", "match")]
    assert gems(p.rows[0]) == [("Multishot I", "match")]


def test_no_id_and_repeated_name_is_unknown_not_missing():
    # "Spark" is both the gem and a unique item's triggered skill.
    p = page((group(gem(name="Spark"), main=True),), stage(skill(SPARK, MULTI1)))
    assert states(p) == [("Spark", None)]
    assert p.changes == ()


def test_duplicate_skill_in_two_groups():
    mine = (group(SPARK, main=True), group(SPARK, MULTI1))
    p = page(mine, stage(skill(SPARK, MULTI1)))
    assert [(r.state, r.main) for r in p.rows] == [("extra", True), ("match", False)]
    assert p.changes == ()


def test_disabled_group_does_not_count():
    p = page((group(SPARK, enabled=False),), stage(skill(SPARK)))
    assert [(r.state, r.enabled) for r in p.rows] == [(None, False), ("missing", True)]


def test_disabled_support_does_not_count():
    p = page((group(SPARK, gem(MULTI1, enabled=False)),), stage(skill(SPARK, MULTI1)))
    assert gems(p.rows[0]) == [("Multishot I", "missing")]


@pytest.mark.parametrize("main", [None, 0, 1])
def test_the_main_skill_keeps_its_place(main):
    mine = tuple(group(tail, main=n == main) for n, tail in enumerate((COMET, SPARK)))
    p = page(mine, stage(skill(SPARK), skill(COMET)))
    assert [(r.name, r.main) for r in p.rows] == [("Comet", main == 0), ("Spark", main == 1)]


def test_the_pairing_does_not_follow_the_main_skill():
    for main in (0, 1):
        mine = tuple(group(SPARK, main=n == main) for n in range(2))
        assert states(page(mine, stage(skill(SPARK)))) == [("Spark", "match"), ("Spark", "extra")]


def test_later_unknown_level_and_from_level():
    cur = stage(skill(COMET, MULTI1, levels=(30, 100)))
    later = page((), cur, level=20)
    assert (later.rows[0].state, later.rows[0].from_level) == ("later", 30)
    assert gems(later.rows[0]) == [("Multishot I", None)]
    assert later.changes[0].from_level == 30

    unknown = page((), cur, level=None)
    assert unknown.rows[0].state is None
    assert page((), cur, level=30).rows[0].state == "missing"


def test_repeated_entry_for_later_supports_is_one_skill():
    cur = stage(
        skill(SPARK, MULTI1, levels=(1, 20)),
        skill(SPARK, MULTI1, TEMPO2, levels=(21, 100)),
    )
    p = page((group(SPARK, MULTI1),), cur, level=10)
    assert states(p) == [("Spark", "match")] and p.changes == ()
    grown = page((group(SPARK, MULTI1),), cur, level=21)
    assert states(grown) == [("Spark", "partial")]


def test_change_order_and_next_stage_without_repeats():
    mine = (group(NOVA), group(SPARK, main=True))
    cur = stage(
        skill("SkillGemCastOnCritical", levels=(15, 100)),
        skill(COMET, levels=(8, 100)),
        skill(NOVA, MULTI1),
        skill(SPARK, TEMPO2, levels=(18, 100)),
    )
    nxt = stage(skill(COMET), skill(SPARK, TEMPO2, MULTI1), label="Act 2")
    p = page(mine, cur, nxt)
    expected = [
        ("add_support", "Spark", "Rapid Attacks II", None),
        ("add_support", "Ice Nova", "Multishot I", None),
        ("add_skill", "Comet", "Comet", None),
        ("add_skill", "Cast on Critical", "Cast on Critical", None),
        ("add_support", "Spark", "Multishot I", "Act 2"),
    ]
    assert change_names(p) == expected
    assert page(mine, cur, nxt) == p


BLEED3, BLEED4 = "SupportGemLacerateThree", "SupportGemLacerateFour"


def test_rank_iv_is_above_iii():
    higher = page((group(SPARK, BLEED4),), stage(skill(SPARK, BLEED3)))
    assert gems(higher.rows[0]) == [("Bleed IV", "match")] and higher.changes == ()
    lower = page((group(SPARK, BLEED3),), stage(skill(SPARK, BLEED4)))
    assert lower.rows[0].supports == (GemRow("Bleed IV", "upgrade", replaces="Bleed III"),)
    assert change_names(lower) == [("upgrade_support", "Spark", "Bleed IV", None)]


def test_unknown_level_keeps_the_first_interval_entry_only():
    cur = stage(
        skill(SPARK, MULTI1, levels=(1, 20)),
        skill(SPARK, MULTI1, TEMPO2, levels=(21, 100)),
    )
    p = page((group(SPARK, MULTI1),), cur, level=None)
    assert states(p) == [("Spark", "match")] and p.changes == ()
    # Without intervals a repeat is a second socket group.
    two = page((group(SPARK),), stage(skill(SPARK), skill(SPARK)), level=None)
    assert states(two) == [("Spark", "match"), ("Spark", "missing")]


def test_a_repeated_skill_pairs_by_shared_supports_not_by_guide_order():
    mine = (group(SPARK), group(SPARK, MULTI1, main=True))
    p = page(mine, stage(skill(SPARK), skill(SPARK, MULTI1)))
    assert states(p) == [("Spark", "match"), ("Spark", "match")]
    assert gems(p.rows[0]) == [] and gems(p.rows[1]) == [("Multishot I", "match")]
    assert p.changes == ()


def _fixture_xml(path):
    text = path.read_text(encoding="utf-8")
    return decode_pob_code(text) if path.suffix == ".txt" else text


@pytest.mark.parametrize(
    "path", sorted((*POB.glob("*.xml"), *POB.glob("codes/*.txt"))), ids=lambda p: p.name
)
def test_a_pob_fixture_against_itself_has_no_differences(path):
    xml = _fixture_xml(path)
    root = parse_root(xml)
    sets = root.findall("Skills/SkillSet")
    family = pob_guide_family(xml)
    stages = family.stages
    if len(sets) > 1:  # only the stage of the active skill set is the same skills
        active = root.find("Skills").get("activeSkillSet")
        title = next(s.get("title") for s in sets if s.get("id") == active)
        stages = [s for s in stages if s.label == title]
    assert stages
    level = int(root.find("Build").get("level"))
    for cur in stages:
        p = skills_page(read_skills(xml), cur, None, level, None)
        assert p.changes == ()
        found = {r.state for r in p.rows} | {g.state for r in p.rows for g in r.supports}
        assert not found & {"missing", "extra", "partial", "upgrade"}


def _named(groups, ids):
    """A PoB code; `ids` False leaves the gemIds of `groups` out, so only the names are left.
    One more group always has its id, so the guide is never empty."""
    anchor = f'<Skill enabled="true"><Gem gemId="{_id(NOVA)}"/></Skill>'
    body = anchor + "".join(
        '<Skill enabled="true">'
        + "".join(
            f'<Gem nameSpec="{name}" enabled="true"'
            + (f' gemId="{_id(tail)}"' if ids else "")
            + "/>"
            for tail, name in g
        )
        + "</Skill>"
        for g in groups
    )
    return (
        f'<PathOfBuilding2><Build level="60" mainSocketGroup="1"/><Skills>{body}</Skills>'
        '<Items><ItemSet id="1"/></Items></PathOfBuilding2>'
    )


NAMED = {
    "unique names": [[(COMET, "Comet"), (MULTI1, "Multishot I")]],
    "repeated name": [[(SPARK, "Spark"), (MULTI1, "Multishot I")]],
    "repeated name twice": [[(SPARK, "Spark")], [(SPARK, "Spark"), (MULTI1, "Multishot I")]],
}
UNKNOWN = [[("SkillGemNew", "Brand New Gem")]]


@pytest.mark.parametrize("groups", NAMED.values(), ids=NAMED)
@pytest.mark.parametrize("sides", [(False, False), (True, False), (False, True)])
def test_gems_without_an_id_are_no_difference(groups, sides):
    build, guide = (_named(groups, ids) for ids in sides)
    cur = pob_guide_family(guide).stages[0]
    p = skills_page(read_skills(build), cur, None, 60, None)
    assert p.changes == ()
    found = {r.state for r in p.rows} | {g.state for r in p.rows for g in r.supports}
    assert not found & {"missing", "extra", "partial", "upgrade"}


@pytest.mark.parametrize("sides", [(False, False), (True, False)])
def test_an_unknown_name_without_an_id_is_no_difference(sides):
    build, guide = (_named(UNKNOWN, ids) for ids in sides)
    p = skills_page(read_skills(build), pob_guide_family(guide).stages[0], None, 60, None)
    assert p.changes == ()
    assert not {r.state for r in p.rows} & {"missing", "extra"}
    lacking = skills_page((), pob_guide_family(guide).stages[0], None, 60, None)
    assert [c.gem for c in lacking.changes] == ["Ice Nova"]  # its kind is unknown: no "add"


def test_a_gem_known_only_by_name_that_i_lack_is_still_missing():
    guide = _named([[(SPARK, "Spark")]], False)
    p = skills_page((), pob_guide_family(guide).stages[0], None, 60, None)
    assert states(p) == [("Ice Nova", "missing"), ("Spark", "missing")]
    assert ("add_skill", "Spark", "Spark", None) in change_names(p)


def test_supports_of_a_skill_not_in_the_guide_are_extra():
    p = page((group(SPARK, MULTI1), group(NOVA, TEMPO2)), stage(skill(SPARK, MULTI1)))
    assert states(p)[1] == ("Ice Nova", "extra")
    assert gems(p.rows[1]) == [("Rapid Attacks II", "extra")]
    assert p.changes == ()
