from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.guide.stages import group_families, pick_stage
from poecoach.ingest.buildfile import BuildFile, scan_folder

FIX = Path(__file__).parent.parent / "fixtures" / "build"
REAL = Path.home() / "Documents" / "My Games" / "Path of Exile 2" / "BuildPlanner"


def _bf(name, floor=1, link="L", author="A"):
    from poecoach.ingest.buildfile import Skill

    return BuildFile(
        path=Path(f"{name}.build"),
        sha256="",
        name=name,
        author=author,
        link=link,
        ascendancy="",
        skills=(Skill("g", (floor, 100)),),
    )


def test_fixture_families():
    builds, errors = scan_folder(FIX)
    assert len(errors) == 1
    fams = {f.key: f for f in group_families(builds)}
    assert len(fams) == 2
    fake = fams["https://example.invalid/builds/fake-guide"]
    assert [s.label for s in fake.stages] == ["ACT 1", "ACT 2", "EARLY ENDGAME"]
    assert [s.ordinal for s in fake.stages] == [0, 1, 2]
    assert [(s.act_from, s.act_to) for s in fake.stages] == [(1, 1), (2, 2), (None, None)]
    assert [(s.lvl_min, s.lvl_max) for s in fake.stages] == [(6, 13), (14, 30), (31, 100)]
    other = fams["https://example.invalid/builds/other"]
    assert len(other.stages) == 1 and other.stages[0].act_from == 1


def test_ordering_with_interlude_and_variants():
    builds = [
        _bf("ENDGAME (LOW LIFE) - x"),
        _bf("ENDGAME - x"),
        _bf("MID ENDGAME - x"),
        _bf("EARLY ENDGAME - x"),
        _bf("INTERLUDE 1 - x"),
        _bf("ACT 10 - x"),
        _bf("ACT 2 - x"),
        _bf("ACT 4 - Endgame - x"),
        _bf("Early Waystones - x"),
        _bf("Mystery"),
    ]
    (fam,) = group_families(builds)
    assert [s.label for s in fam.stages] == [
        "ACT 2",
        "ACT 4 - Endgame",
        "ACT 10",
        "INTERLUDE",
        "EARLY ENDGAME",
        "Early Waystones",
        "MID ENDGAME",
        "ENDGAME",
        "ENDGAME (LOW LIFE)",
        "Mystery",
    ]
    low = fam.stages[8]
    assert low.variant == "LOW LIFE" and fam.stages[7].variant is None


def test_filename_used_when_name_blank():
    b = replace(_bf(""), path=Path("ACT 3 - Something.build"))
    (fam,) = group_families([b])
    assert fam.stages[0].act_from == 3


def test_shared_link_groups_despite_different_title_suffix():
    a = _bf("ACT 1 - [1.0] Foo League S", link="U")
    b = _bf("ACT 2 - [1.0] Foo Lic", link="U")
    c = _bf("ACT 1 - [1.0] Foo League S", link="V")
    assert sorted(len(f.stages) for f in group_families([a, b, c])) == [1, 2]


def test_no_link_falls_back_to_author():
    a = _bf("ACT 1 - x", link="", author="Z")
    b = _bf("ACT 2 - x", link="", author="Z")
    assert len(group_families([a, b])) == 1


@pytest.fixture
def fam():
    builds = [
        _bf("ACT 1 - x", 6),
        _bf("ACT 2 - x", 14),
        _bf("ACT 4 - Endgame - x", 31),
        _bf("EARLY ENDGAME - x", 31),
        _bf("ENDGAME - x", 60),
        _bf("ENDGAME (LOW LIFE) - x", 70),
    ]
    return group_families(builds)[0]


def test_pick_by_act(fam):
    assert pick_stage(fam, 1, 1).label == "ACT 1"
    assert pick_stage(fam, 2, 20).label == "ACT 2"
    assert pick_stage(fam, 4, 40).label == "ACT 4 - Endgame"


def test_pick_missing_act_uses_latest_earlier(fam):
    assert pick_stage(fam, 3, 25).label == "ACT 2"
    assert pick_stage(fam, 6, 50).label == "ACT 4 - Endgame"


def test_pick_by_level_without_act(fam):
    assert pick_stage(fam, None, 5).label == "ACT 1"  # below every floor -> first
    assert pick_stage(fam, None, 45).label == "EARLY ENDGAME"
    assert pick_stage(fam, None, 65).label == "ENDGAME"
    assert pick_stage(fam, None, 95).label == "ENDGAME"  # variant never auto-picked
    assert pick_stage(fam, None, None).label == "ACT 1"


def test_lone_variant_is_auto_picked():
    (f,) = group_families([_bf("ACT 1 - x", 6), _bf("ENDGAME (LOW LIFE) - x", 40)])
    assert pick_stage(f, None, 80).label == "ENDGAME (LOW LIFE)"


def test_pick_pin_wins(fam):
    assert pick_stage(fam, 1, 1, pin="endgame (low life)").label == "ENDGAME (LOW LIFE)"
    assert pick_stage(fam, 1, 1, pin=3).label == "EARLY ENDGAME"
    assert pick_stage(fam, 1, 1, pin="nonsense").label == "ACT 1"  # unknown pin ignored


def test_pick_empty_family():
    from poecoach.guide.stages import Family

    assert pick_stage(Family("k", "", ()), 1, 1) is None


@pytest.fixture
def level_guide():
    """A guide named by level ranges; its intervals are gem unlock levels, not stage floors."""
    empty = replace(_bf("My link - x"), skills=())
    builds = [
        _bf("Early Endgame - x", 58),
        _bf("Endgame - x", 58),
        _bf("Late Endgame (Full screen) - x", 58),
        _bf("Lvl 1-23 - x", 10),
        _bf("Lvl 23-46 - x", 10),
        _bf("Lvl 46-65 - x", 31),
        empty,
    ]
    return group_families(builds)[0]


def test_level_range_names_are_stages(level_guide):
    assert [s.label for s in level_guide.stages][:6] == [
        "Lvl 1-23",
        "Lvl 23-46",
        "Lvl 46-65",
        "Early Endgame",
        "Endgame",
        "Late Endgame (Full screen)",
    ]
    assert [s.lvl_min for s in level_guide.stages][:4] == [1, 23, 46, 58]


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [
        (1, 11, "Lvl 1-23"),
        (None, 13, "Lvl 1-23"),
        (2, 30, "Lvl 23-46"),
        (4, 60, "Lvl 46-65"),  # in the acts: neither endgame nor the empty file
        (None, 50, "Lvl 46-65"),  # below the endgame files' floor
        (None, 60, "Early Endgame"),  # three endgame files share a floor: the earliest
        (None, 90, "Early Endgame"),
    ],
)
def test_pick_by_level_range(level_guide, act, level, label):
    assert pick_stage(level_guide, act, level).label == label


def _pasted(*titles):
    """A pasted guide: no level intervals, so every stage floor is 1."""
    builds = [
        replace(_bf(t), path=Path(f"pob:abc/{i}"), skills=(), slots=())
        for i, t in enumerate(titles)
    ]
    return group_families(builds)[0]


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [
        (None, 1, "Act 1-3"),
        (None, 39, "Act 1-3"),
        (None, 40, "Early Endgame"),
        (None, 100, "Early Endgame"),
        (2, 20, "Act 1-3"),
        (5, 45, "Act 4-6"),
    ],
)
def test_shared_floor_picks_the_earliest(act, level, label):
    f = _pasted("Act 1-3", "Act 4-6", "Early Endgame", "Endgame")
    assert pick_stage(f, act, level).label == label


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [(1, 1, "Leveling"), (None, 39, "Leveling"), (None, 90, "Mapping")],
)
def test_pasted_guide_with_unranked_titles(act, level, label):
    assert pick_stage(_pasted("Leveling", "Mapping", "Final"), act, level).label == label


@pytest.mark.parametrize("name", ["Level 1 to 23", "Lvl 1 to 23", "levels 1to23"])
def test_level_range_written_with_to(name):
    (f,) = group_families([_bf(f"{name} - x", 10), _bf("Level 23 to 46 - x", 10)])
    assert [(s.lvl_min, s.label) for s in f.stages] == [(1, name), (23, "Level 23 to 46")]


@pytest.mark.parametrize("dash", ["-", " - ", "\u2013", " \u2013 ", "\u2014", " \u2014 "])
def test_dashes_in_stage_names(dash):
    (f,) = group_families(
        [
            _bf(f"Lvl 1{dash}23 - x", 10),
            _bf(f"Lvl 23{dash}46 - x", 10),
            _bf(f"ACT 4{dash}Endgame - x", 10),
            _bf("Endgame - x", 58),
        ]
    )
    assert [(s.lvl_min, s.act_from) for s in f.stages] == [
        (1, None),
        (23, None),
        (23, 4),
        (58, None),
    ]
    assert f.stages[2].label == f"ACT 4{dash}Endgame"
    assert pick_stage(f, None, 30).label == f"Lvl 23{dash}46"


@pytest.mark.parametrize("title", ["x", "[1.0] x", "Zed"])
def test_act_endgame_file_follows_its_act(title):
    (f,) = group_families(
        [_bf(f"ACT 4 - {title}", 31), _bf("ACT 4 - Endgame - x", 31), _bf("ACT 6 - x", 50)]
    )
    assert [s.label for s in f.stages] == ["ACT 4", "ACT 4 - Endgame", "ACT 6"]
    assert pick_stage(f, 4, 40).label == "ACT 4"
    assert pick_stage(f, 5, 45).label == "ACT 4 - Endgame"


@pytest.mark.parametrize(("act", "level"), [(1, 11), (None, 11), (4, 60)])
def test_endgame_only_guide_has_no_stage_in_the_acts(act, level):
    (f,) = group_families([_bf("Early Endgame - x"), _bf("Endgame - x")])
    assert pick_stage(f, act, level) is None
    assert pick_stage(f, act, level, pin="Endgame").label == "Endgame"


@pytest.mark.skipif(not REAL.is_dir(), reason="no local BuildPlanner folder")
def test_real_buildplanner_folder():
    builds, _ = scan_folder(REAL)
    fams = group_families(builds)
    lich = [f for f in fams if any("contagion" in s.build.path.name.lower() for s in f.stages)]
    if not lich:
        pytest.skip("Lich guide not present")
    stages = lich[0].stages
    assert len(stages) in (6, 7)
    assert [s.rank for s in stages] == sorted(s.rank for s in stages)
    shield = [f for f in fams if any("shield wall" in s.build.path.name.lower() for s in f.stages)]
    assert shield and all(f is not lich[0] for f in shield)
