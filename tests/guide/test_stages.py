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
