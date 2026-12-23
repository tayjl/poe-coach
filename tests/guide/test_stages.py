from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.guide.stages import (
    build_family,
    group_families,
    may_go_on,
    next_stage,
    pick_stage,
    pinned_stage,
    told_apart_by_hand,
)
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


def _guide(*stages):
    return group_families([_bf(f"{name} - x", floor) for name, floor in stages])[0]


# Acts 1 and 2 only, then overlapping level ranges, an interlude and endgame.
_MIXED = (
    ("ACT 1", 1),
    ("ACT 2", 14),
    ("Lvl 30-50", 30),
    ("Lvl 45-60", 45),
    ("INTERLUDE", 52),
    ("Early Endgame", 65),
)


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [
        (1, 11, "ACT 1"),
        (1, None, "ACT 1"),
        (2, 20, "ACT 2"),
        (2, 48, "ACT 2"),  # an exact act beats any level range
        (3, 29, "ACT 2"),
        (3, 35, "Lvl 30-50"),
        (3, 47, "Lvl 45-60"),  # overlapping ranges: the higher floor
        (3, None, "ACT 2"),
        (4, 45, "Lvl 45-60"),
        (4, 55, "Lvl 45-60"),  # an interlude is not act 4
        (5, 44, "INTERLUDE"),  # it is act 5, floor reached or not, like any exact act
        (5, 54, "INTERLUDE"),
        (5, None, "INTERLUDE"),
        (6, 60, "INTERLUDE"),
        (6, None, "INTERLUDE"),
        (None, 11, "ACT 1"),
        (None, 35, "Lvl 30-50"),
        (None, 60, "INTERLUDE"),
        (None, 70, "Early Endgame"),
        (None, None, "ACT 1"),
    ],
)
def test_pick_with_ranges_and_interlude(act, level, label):
    assert pick_stage(_guide(*_MIXED), act, level).label == label


_ALL_ACTS = tuple((f"ACT {n}", floor) for n, floor in enumerate((1, 14, 28, 38, 48, 55), 1))


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [
        (1, 11, "ACT 1"),
        (2, 20, "ACT 2"),
        (3, 35, "ACT 3"),  # not the range that starts higher
        (4, 45, "ACT 4"),
        (5, 54, "ACT 5"),
        (6, 57, "ACT 6"),
        (5, 58, "INTERLUDE"),  # counts as the same act: the higher floor wins
        (6, 60, "INTERLUDE"),
        (5, None, "ACT 5"),
        (None, 50, "ACT 5"),
        (None, 70, "Endgame"),
    ],
)
def test_pick_with_every_act(act, level, label):
    f = _guide(*_ALL_ACTS, ("Lvl 30-50", 30), ("INTERLUDE", 58), ("Endgame", 65))
    assert pick_stage(f, act, level).label == label


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [(act, level, "ACT 4") for act, level in ((4, 45), (5, 54), (6, 60), (5, None))],
)
def test_without_an_interlude_the_latest_act_stays(act, level, label):
    assert pick_stage(_guide(*_ALL_ACTS[:4]), act, level).label == label


@pytest.mark.parametrize(
    ("act", "level", "label"),
    [
        (1, 11, "Lvl 1-23"),  # the owner's level 11 case
        (2, 25, "Lvl 23-46"),
        (3, 35, "Lvl 23-46"),
        (4, 45, "Lvl 23-46"),
        (5, 54, "INTERLUDE"),
        (6, 60, "INTERLUDE"),
        (None, 11, "Lvl 1-23"),
        (None, None, "Lvl 1-23"),
    ],
)
def test_pick_without_any_act_stage(act, level, label):
    f = _guide(("Lvl 1-23", 1), ("Lvl 23-46", 23), ("INTERLUDE", 52), ("Endgame", 65))
    assert pick_stage(f, act, level).label == label


def test_an_act_range_covers_every_act_in_it():
    f = _guide(("Act 1-3", 1), ("Act 4-6", 34), ("Lvl 20-40", 20))
    first = next(s for s in f.stages if s.label == "Act 1-3")
    assert (first.act_from, first.act_to) == (1, 3)
    for act in (1, 2, 3):
        assert pick_stage(f, act, 30).label == "Act 1-3"


def test_a_range_no_higher_than_the_earlier_act_does_not_win():
    assert pick_stage(_guide(("ACT 2", 30), ("Lvl 30-50", 30)), 3, 35).label == "ACT 2"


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


def _listing(name, *lists, link="https://mobalytics.gg/x"):
    from poecoach.ingest.buildfile import PriorityLine, Slot

    ids = ("Weapon1", "Gloves1", "Ring1", "Ring2")
    slots = tuple(
        Slot(i, None, None, "Base", tuple(PriorityLine(n, t) for n, t in enumerate(texts, 1)))
        for i, texts in zip(ids, lists, strict=False)
    )
    return replace(_bf(name, link=link), slots=slots)


@pytest.mark.parametrize(
    ("lists", "kept"),
    [
        # Mobalytics' levelling files: the author's own magic items
        ([["Adds 1 to 4 Physical Damage"], ["Adds 1 to 4 Physical Damage"], ["+10 to Life"]], 0),
        ([["Adds 1 to 4 Physical Damage", "8% increased Attack Speed"], ["+10 to Life"]], 3),
        # written by hand, one wish per slot
        ([["increased Physical Damage"], ["maximum Life"], ["Cold Resistance"]], 3),
        ([["Adds 1 to 4 Physical Damage"], ["+10 to Life"]], 2),  # too few to tell
    ],
)
def test_example_items_are_not_stats_to_aim_for(lists, kept):
    (fam,) = group_families([_listing("ACT 1 - x", *lists)])
    slots = fam.stages[0].build.slots
    assert sum(len(s.priorities) for s in slots) == kept
    assert {s.item_name for s in slots} == {"Base"}


ONE_EACH = (["+5 to Level of all Minion Skills"], ["35% increased Movement Speed"], ["+3 to Life"])


@pytest.mark.parametrize(
    ("name", "link"),
    [
        ("ENDGAME - x", "https://mobalytics.gg/x"),  # one stat each is a wish by then
        ("ACT 1 - x", "https://maxroll.gg/x"),
        ("ACT 1 - x", ""),  # a pasted code or a file of one's own
    ],
)
def test_one_stat_per_slot_is_only_an_example_in_mobalytics_levelling_files(name, link):
    (fam,) = group_families([_listing(name, *ONE_EACH, link=link)])
    assert [p.text_raw for s in fam.stages[0].build.slots for p in s.priorities] == [
        t for (t,) in ONE_EACH
    ]


def test_only_endgame_stages_that_start_together_need_the_player():
    names = ("ACT 1 - x", "EARLY ENDGAME - x", "ENDGAME - x", "LATE ENDGAME - x")
    floors = (1, 58, 58, 75)
    (fam,) = group_families([_bf(n, f) for n, f in zip(names, floors, strict=True)])
    act, early, end, late = fam.stages
    assert told_apart_by_hand(early, end)
    assert not told_apart_by_hand(act, early) and not told_apart_by_hand(end, late)
    assert pick_stage(fam, None, 95) is late and pick_stage(fam, None, 70) is early


def test_a_title_all_files_share_is_not_part_of_the_stage():
    """Maxroll: "<guide> - Campaign", "<guide> - Early Mapping"."""
    (fam,) = group_families([_bf("My - Guide - Campaign", 45), _bf("My - Guide - Mapping", 60)])
    assert [s.label for s in fam.stages] == ["Campaign", "Mapping"]
    assert pick_stage(fam, None, 70).label == "Mapping"
    (alone,) = group_families([_bf("My Guide - Campaign")])
    assert alone.stages[0].label == "My Guide - Campaign"
    (mixed,) = group_families([_bf("A - One"), _bf("B - Two")])
    assert {s.label for s in mixed.stages} == {"A - One", "B - Two"}


def _maxroll(*names, floor=60):
    (fam,) = group_families([_bf(f"My Guide - {n}", floor) for n in names])
    return fam


def test_maxroll_stages_follow_each_other():
    fam = _maxroll("Endgame", "Campaign", "Early Mapping")
    assert [s.label for s in fam.stages] == ["Campaign", "Early Mapping", "Endgame"]
    campaign, mapping, end = fam.stages
    assert next_stage(fam, campaign) is mapping and next_stage(fam, mapping) is end
    assert next_stage(fam, end) is None and not may_go_on(fam, end)
    assert told_apart_by_hand(mapping, end) and not told_apart_by_hand(campaign, mapping)
    assert pick_stage(fam, None, 90) is mapping  # nothing says when to move on
    assert pick_stage(fam, 3, 40) is campaign


def test_an_order_only_the_names_give_is_not_named():
    fam = _maxroll("Bossing", "Farming")
    first, last = fam.stages
    assert next_stage(fam, first) is None and may_go_on(fam, first)
    assert not may_go_on(fam, last)
    later = group_families([_bf("G - Bossing", 60), _bf("G - Farming", 80)])[0]
    assert next_stage(later, later.stages[0]) is later.stages[1]  # its level says so


@pytest.mark.parametrize("pin", ["My Guide - Endgame", "endgame"])
def test_a_stage_set_by_hand_survives_a_shorter_or_longer_label(pin):
    for fam in (_maxroll("Early Mapping", "Endgame"), _maxroll("Endgame")):
        assert pick_stage(fam, None, 90, pin).title == "My Guide - Endgame"
    assert pinned_stage(_maxroll("Early Mapping"), pin) is None
    assert pinned_stage(_maxroll("Early Mapping"), None) is None


@pytest.mark.parametrize(
    ("heads", "tail", "act", "level", "picked"),
    [
        (("ACT 1", "ACT 2", "BOSSING"), "Leveling", None, 20, "ACT 2"),
        (("ACT 1", "ENDGAME", "BOSSING"), "Endgame", None, 90, "ENDGAME"),
        (("ACT 1", "ACT 2", "GEAR"), "Act 1-3", 2, 20, "ACT 2"),
        (("ACT 1", "ENDGAME", "BOSSING", "GEAR"), "Endgame", None, 90, "ENDGAME"),
    ],
)
def test_a_guides_own_title_is_not_a_stage(heads, tail, act, level, picked):
    floors = {"ACT 1": 1, "ACT 2": 15, "ENDGAME": 65}
    (fam,) = group_families([_bf(f"{h} - Titan - {tail}", floors.get(h, 1)) for h in heads])
    assert fam.stages[0].label == "ACT 1"
    assert pick_stage(fam, act, level).label == picked
    # nor does a stage set by hand land on a file for its title
    assert pinned_stage(fam, "Leveling") is None and pinned_stage(fam, "Act 1-3") is None


def test_nothing_that_may_be_for_levelling_follows_endgame():
    fam = _maxroll("Campaign (1)", "Early Mapping", "Endgame", "Starter")
    assert [s.label for s in fam.stages] == ["Campaign (1)", "Early Mapping", "Endgame", "Starter"]
    assert next_stage(fam, fam.stages[2]) is None and may_go_on(fam, fam.stages[2])


def test_level_ranges_at_the_end_of_a_name_count():
    fam = _maxroll("Lvl 1-22", "Lvl 23-45", "Lvl 46-65", floor=1)
    assert [(s.lvl_min, s.lvl_max) for s in fam.stages] == [(1, 22), (23, 45), (46, 100)]
    assert pick_stage(fam, None, 50).label == "Lvl 46-65"


def test_a_label_beats_a_longer_name_that_ends_the_same():
    fam = build_family("k", [_bf("ENDGAME - x"), _bf("Low Life - ENDGAME")])
    assert pinned_stage(fam, "ENDGAME").label == "ENDGAME"


@pytest.mark.parametrize(
    "guides",
    [
        [["ACT 1 - One", "ENDGAME - One"], ["ACT 1 - Two", "ENDGAME - Two"]],
        [["ACT 1 - One", "ENDGAME - One"], ["ACT 2 - Two"]],
        [["ENDGAME - One"], ["ENDGAME - Two"]],
        [["ACT 1 - One", "ENDGAME - One and more"]],  # titles are cut to different lengths
        [[f"{s} - Lich {x}" for s in ("ACT 1", "ENDGAME")] for x in ("Ice", "Fire")]
        + [["ACT 2 - Lich"]],
        [["ACT 1 - Start", "ACT 2 - Contagion", "ENDGAME - Chaos Lich"]],
        [["ACT 1 - Start", "ACT 2 - Contagion"], ["ACT 1 - G", "ENDGAME - G"]],
        [["Act 1 Leveling", "Act 2 Leveling", "Endgame T1 maps", "Endgame bossing"]],
        [["ACT 1", "ACT 2", "Interlude 1", "Interlude 2", "ENDGAME"]],
        [["ACT 1", "ACT 2 - G", "ENDGAME - G"]],
        [["ACT 1", "ACT 2"], ["ACT 1 - G", "ENDGAME - G"]],
        [["ACT 1 - G", "ENDGAME - G"], ["My lich"], ["My other lich"]],
        [["ACT 1 - G"], ["My lich"]],
        [["G - Campaign", "G - Endgame", "G - Starter"], ["H - Campaign", "H - Endgame"]],
        [["Part 1", "Part 2"]],
    ],
)
def test_guides_without_a_link(guides):
    files = [
        replace(_bf(n, link=""), author="", path=Path(f"{n}.build")) for g in guides for n in g
    ]
    for order in (files, files[::-1]):
        found = {frozenset(s.build.name for s in f.stages) for f in group_families(order)}
        assert found == {frozenset(g) for g in guides}
