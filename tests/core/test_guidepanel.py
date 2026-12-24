"""The guide panel's model (overlay build plan §2): one test per row of the rules table."""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.core.guidepanel import (
    GuidePanel,
    LastItem,
    ModCompare,
    ModMark,
    OpenSlot,
    PanelAdvice,
    PanelCounts,
    PanelStep,
    _amount,
    build_guide_panel,
)
from poecoach.core.models import (
    Answer,
    BuildStats,
    CardHistoryRow,
    Certainty,
    GuideTarget,
    Lead,
    Method,
    Outcome,
    SlotView,
    StageView,
    Verdict,
    VerdictKind,
)
from poecoach.core.pairs import Pair, PairSource
from poecoach.core.skillspage import SkillChange, SkillRow, SkillsPage
from poecoach.core.treepage import TreePage, TreeRun
from poecoach.guide.lines import gem_name
from poecoach.guide.stages import Family, Stage, group_families
from poecoach.ingest.buildfile import BuildFile, PriorityLine, Slot, scan_folder
from poecoach.ingest.itemtext import parse_item

FIXTURES = Path(__file__).parents[1] / "fixtures"
FAMILY = max(group_families(scan_folder(FIXTURES / "build")[0]), key=lambda f: len(f.stages))


def _item(name: str):
    return parse_item((FIXTURES / "items" / name).read_text(encoding="utf-8"))


RING = _item("02_ring_rare_copy.txt")
UNIQUE_RING = _item("20_ring_unique_advanced.txt")
UNIDENTIFIED = _item("16_boots_rare_unidentified.txt")


def _slot(slot="Ring1", unique=None, lines=(), interval=None, base="Ruby Ring"):
    priorities = tuple(PriorityLine(n, t) for n, t in enumerate(lines, 1))
    return Slot(slot, interval, unique, base, priorities)


def _stage(*slots, ordinal=0, label="ACT 1", lvl_min=1, lvl_max=15):
    build = BuildFile(Path(f"{label}.build"), "", label, "Me", "", "Lich", slots=slots)
    return Stage(ordinal, label, 1, 1, lvl_min, lvl_max, build, ordinal * 10)


def _view(stage, **kw):
    kw.setdefault("passives", 1)
    return StageView(stage.ordinal, stage.label, stage.lvl_min, stage.lvl_max, **kw)


def _pair(state="ok"):
    guide = PairSource("planner", "Guide", Path("x/ACT 1.build"), None, None, None, state)
    return Pair(1, "p", "Me", "Witch", 10, True, None, guide)


def _worn(slot, item, **kw):
    kw.setdefault("source", "captured")
    return SlotView(slot, slot, name=item.name or item.base, item_text="text", **kw)


_DEFAULT = object()  # None is a value here: "no stage fits"
TREE = TreePage(guide_nodes=frozenset({1}), left=0, next_reason="complete")
SKILLS = SkillsPage(stage="ACT 1")


def _panel(*slots, worn=(), items=None, stage=_DEFAULT, **kw) -> GuidePanel:
    """`slots` are the guide's rows of the only stage; `worn` is (slot, item) pairs."""
    own = _stage(*slots)
    stage = own if stage is _DEFAULT else stage
    family = kw.pop("family", Family("k", "Me", (stage or own,)))
    args = dict(
        pair=_pair(),
        family=family,
        stage=stage,
        next_stage=None,
        pin=None,
        stages=tuple(_view(s) for s in family.stages) if family else (),
        who="Lich",
        level=10,
        act=1,
        log_found=True,
        slots=tuple(_worn(s, i) for s, i in worn),
        items=dict(worn) if items is None else items,
        has_build=True,
        engine_state="ready",
        stats_error=None,
        stats=BuildStats(),
        skills=SKILLS,
        tree=TREE,
        last_card_name=None,
        cards=(),
    )
    return build_guide_panel(**(args | kw))


def test_imports_no_qt_database_or_services():
    code = (
        "import sys, poecoach.core.guidepanel; "
        "assert not {'PySide6', 'sqlite3', 'poecoach.core.services'} & set(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


# -- status ------------------------------------------------------------------------------


def _fixture_panel(**kw):
    stage = FAMILY.stages[0]
    kw.setdefault("family", FAMILY)
    kw.setdefault("stage", stage)
    return _panel(**kw)


@pytest.mark.parametrize(
    ("kw", "status"),
    [
        ({}, "ok"),
        ({"pair": None}, "no_guide"),
        ({"family": None, "stage": None}, "no_guide"),
        ({"pair": _pair("missing"), "family": None, "stage": None}, "guide_missing"),
        ({"log_found": False, "level": None}, "no_log"),
        ({"log_found": False}, "ok"),  # the level is still known
        ({"level": None}, "level_unknown"),
        ({"level": None, "pin": FAMILY.stages[0].label}, "ok"),
        ({"level": None, "pin": "nonsense"}, "level_unknown"),
        ({"stage": None}, "no_stage"),
    ],
)
def test_status_first_match_wins(kw, status):
    panel = _fixture_panel(**kw)
    assert panel.status == status
    assert (panel.stage is None) == (status != "ok")
    if status != "ok":
        assert (panel.gear, panel.steps, panel.open_slots, panel.advice) == ((), (), (), ())
        assert panel.counts == PanelCounts()
        assert (panel.skills, panel.tree, panel.finished) == (None, None, False)


def test_head_and_guide_file():
    panel = _fixture_panel()
    assert (panel.title, panel.author, panel.guide_file) == ("Lich guide", FAMILY.author, None)
    assert _fixture_panel(who=None).title == "Guide"
    missing = _fixture_panel(pair=_pair("missing"), family=None, stage=None)
    assert (missing.guide_file, missing.title, missing.stages) == ("ACT 1.build", None, ())


def test_no_stage_says_where_the_guide_starts():
    panel = _fixture_panel(stage=None)
    assert panel.first_level == min(s.lvl_min for s in FAMILY.stages)
    assert len(panel.stages) > 0


# -- stages and the current one ----------------------------------------------------------


def test_stages_are_the_non_empty_ones_and_the_current():
    a, empty, c = _stage(), _stage(ordinal=1, label="X"), _stage(ordinal=2, label="ACT 2")
    family = Family("k", "", (a, empty, c))
    views = (_view(a), _view(empty, passives=0), _view(c))
    panel = _panel(family=family, stage=c, stages=views)
    assert [v.label for v in panel.stages] == ["ACT 1", "ACT 2"]
    assert (panel.stage.position, panel.stage.total, panel.stage.ordinal) == (2, 2, 2)
    assert panel.author is None
    panel = _panel(family=family, stage=empty, stages=views)
    assert [v.label for v in panel.stages] == ["ACT 1", "X", "ACT 2"]
    assert panel.stage.position == 2


def test_by_hand_and_auto():
    slot = _slot()
    act1, act2 = _stage(slot), _stage(slot, ordinal=1, label="ACT 2", lvl_min=16, lvl_max=100)
    family = Family("k", "", (act1, act2))
    plain = _panel(family=family, stage=act1).stage
    assert (plain.by_hand, plain.auto) == (False, None)
    pinned = _panel(family=family, stage=act2, pin="act 2").stage
    assert (pinned.by_hand, pinned.auto, pinned.label) == (True, "ACT 1", "ACT 2")
    agreeing = _panel(family=family, stage=act1, pin="ACT 1").stage
    assert (agreeing.by_hand, agreeing.auto) == (True, None)
    gone = _panel(family=family, stage=act1, pin="Old label").stage
    assert (gone.by_hand, gone.auto) == (False, None)
    unknown_level = _panel(family=family, stage=act2, pin="ACT 2", level=None).stage
    assert (unknown_level.by_hand, unknown_level.auto) == (True, None)


# -- gear --------------------------------------------------------------------------------


def test_one_row_per_slot_in_guide_order():
    panel = _panel(
        _slot("Belt1"),
        _slot("Ring1", interval=(1, 5), lines=["life"]),
        _slot("Ring1", interval=(6, 20), lines=["fire resistance"]),
        _slot("Ring1", interval=(30, 40)),
        _slot("Helm1", interval=(1, 5)),  # over: nothing is asked now
    )
    assert [r.slot for r in panel.gear] == ["Belt", "Ring 1"]
    assert [m.text for m in panel.gear[1].mods] == ["fire resistance"]


def test_later():
    row = _panel(_slot(unique="X", interval=(20, 100))).gear[0]
    assert (row.state, row.from_level) == ("later", 20)
    row = _panel(_slot(interval=(20, 100), lines=["life"])).gear[0]
    assert (row.state, row.mods) == ("later", (ModMark("life", "unknown"),))


def test_unique_worn_in_either_ring_or_get():
    wanted = _slot("Ring1", unique=UNIQUE_RING.name)
    row = _panel(wanted, worn=[("Ring 2", UNIQUE_RING)]).gear[0]
    assert (row.state, row.worn_name, row.worn_source) == ("worn", UNIQUE_RING.name, "captured")
    assert (row.unique, row.base, row.from_level) == (UNIQUE_RING.name, None, None)
    row = _panel(wanted, worn=[("Ring 1", RING)]).gear[0]
    assert (row.state, row.worn_name) == ("get", RING.name)


@pytest.mark.parametrize(
    ("lines", "state", "marks", "hit"),
    [
        (["+#% to Lightning Resistance"], "worn", ["hit"], 1),
        (["+#% to Lightning Resistance", "+# to maximum Life"], "partial", ["hit", "missing"], 1),
        (["+# to maximum Life"], "partial", ["missing"], 0),
        (["gibberish"], "unknown", ["unknown"], 0),
        ([], "open", [], 0),  # a base alone: nothing to check
    ],
)
def test_rare(lines, state, marks, hit):
    row = _panel(_slot(lines=lines), worn=[("Ring 1", RING)]).gear[0]
    assert (row.state, [m.state for m in row.mods], row.hit) == (state, marks, hit)
    assert row.total == sum(m != "unknown" for m in marks)
    assert (row.base, row.unique) == ("Ruby Ring", None)


@pytest.mark.parametrize("unique", [None, "Some Unique"])
def test_gear_unknown(unique):
    wanted = _slot("Boots1", unique=unique, lines=["+# to maximum Life"])
    assert _panel(wanted).gear[0].state == "get"  # the build has nothing there
    assert _panel(wanted, has_build=False).gear[0].state == "unknown"
    row = _panel(wanted, worn=[("Boots", UNIDENTIFIED)]).gear[0]
    assert row.state == "unknown"
    assert (row.hit, row.total) == (0, 0)
    unreadable = _panel(wanted, worn=[("Boots", RING)], items={}).gear[0]
    assert unreadable.state == "unknown"


# -- resists and advice ------------------------------------------------------------------


STATS = BuildStats(
    res={"fire": 63, "cold": 40, "lightning": 75, "chaos": 0},
    res_missing={"fire": 12, "cold": 35, "chaos": 75},
)


def test_open_slots_take_the_largest_gap_first():
    # a base alone asks for nothing, so the belt is as open as the slots that are not listed
    panel = _panel(_slot("Ring2", lines=["life"]), _slot("Belt1"), stats=STATS)
    assert panel.open_slots == (
        OpenSlot("Ring 1", "Ring 1", "cold", 40, 75),
        OpenSlot("Amulet", "Amulet", "fire", 63, 75),
    )
    assert panel.advice == (
        PanelAdvice("resist", "Ring 1", "Ring 1", "cold", 40, 75),
        PanelAdvice("resist", "Amulet", "Amulet", "fire", 63, 75),
    )


def test_advice_is_at_most_two_and_needs_a_gap_and_numbers():
    res = {"fire": 1, "cold": 2, "lightning": 3}
    all_three = BuildStats(res=res, res_missing={"fire": 5, "cold": 6, "lightning": 7})
    panel = _panel(stats=all_three)
    assert [o.slot for o in panel.open_slots] == ["Ring 2", "Ring 1", "Amulet"]
    assert len(panel.advice) == 2
    assert _panel(stats=BuildStats(res=res)).open_slots == ()
    assert _panel(stats=STATS, stats_error="boom").open_slots == ()


@pytest.mark.parametrize(
    ("kw", "numbers"),
    [
        ({"has_build": False}, "no_build"),
        ({"engine_state": "not_installed", "stats": None}, "failed"),
        ({"engine_state": "broken"}, "failed"),
        ({"stats_error": "boom"}, "failed"),
        ({"stats": None}, "loading"),
        ({"engine_state": "update_available"}, "ready"),
        ({}, "ready"),
    ],
)
def test_numbers(kw, numbers):
    assert _panel(**kw).numbers == numbers


@pytest.mark.parametrize(
    ("kw", "own", "answers"),
    [
        ({"has_build": False}, True, True),  # from the log, the guide and copied gear
        ({"has_build": False, "stats": None}, None, False),
        ({"has_build": False, "stats_error": "boom"}, False, False),
        ({"has_build": False, "engine_state": "not_installed"}, None, False),
        ({"stats": None}, None, False),
        ({}, None, True),
    ],
)
def test_items_can_be_judged_without_a_pob_build(kw, own, answers):
    panel = _panel(**kw)
    assert (panel.own_numbers, panel.answers) == (own, answers)


# -- counts and steps --------------------------------------------------------------------


def _change(kind="add_skill", skill="Spark", gem="Spark", **kw):
    return SkillChange(kind, skill, gem, **kw)


def _run(*nodes, **kw):
    return TreeRun(nodes, "Deadly Draw", **kw)


def test_counts_and_steps_come_from_the_same_lists():
    skills = SkillsPage(
        changes=(
            _change("upgrade_support", "Spark", "Pierce II", replaces="Pierce I"),
            _change("add_support", "Spark", "Martial Tempo", from_level=5),
            _change("add_skill", "Comet", "Comet", from_level=40),  # not unlocked yet
            _change("add_skill", "Orb", "Orb", stage="ACT 2"),
        )
    )
    tree = TreePage(guide_nodes=frozenset({7}), left=2, next=(_run(5, 7, points=2, now=True),))
    panel = _panel(
        _slot("Ring1", lines=["+#% to Lightning Resistance", "+# to maximum Life"]),
        _slot("Belt1", lines=["+# to maximum Life"]),
        worn=[("Ring 1", RING), ("Belt", RING)],
        skills=skills,
        tree=tree,
    )
    assert panel.counts == PanelCounts(2, 2, 2)
    assert panel.steps == (
        PanelStep("gear", "improve", "Ruby Ring", "Ring 1", None, "Ring 1"),
        PanelStep("skills", "swap_support", "Pierce II", "Spark", None, "Spark", skills.changes[0]),
        PanelStep("tree", "spend", "Deadly Draw", None, 2, "7"),
    )
    assert not panel.finished


@pytest.mark.parametrize(
    ("kind", "panel_kind", "where"),
    [("add_skill", "add_skill", None), ("add_support", "add_support", "Spark")],
)
def test_skill_step_kinds(kind, panel_kind, where):
    step = _panel(skills=SkillsPage(changes=(_change(kind),))).steps[0]
    assert (step.kind, step.where) == (panel_kind, where)


@pytest.mark.parametrize(("unique", "kind"), [(None, "get_rare"), ("X", "get_unique")])
def test_get_steps(unique, kind):
    step = _panel(_slot(unique=unique)).steps[0]
    assert (step.kind, step.name) == (kind, unique or "Ruby Ring")


def test_uniques_come_before_empty_slots_and_missing_stats():
    lacking = _slot("Ring1", lines=["+# to maximum Life"])
    rows = [lacking, _slot("Belt1"), _slot("Charm1", unique="Fake Charm")]
    for left, first in ((rows, "Fake Charm"), (rows[:2], "Ruby Ring"), (rows[:1], "Ruby Ring")):
        panel = _panel(*left, worn=[("Ring 1", RING)])
        assert [r.slot for r in panel.gear][0] == "Ring 1"  # the list keeps the guide's order
        assert panel.steps[0].name == first
    kinds = [_panel(*r, worn=[("Ring 1", RING)]).steps[0].kind for r in (rows, rows[:2], rows[:1])]
    assert kinds == ["get_unique", "get_rare", "improve"]


def test_a_slot_without_stats_asks_for_nothing_once_filled():
    panel = _panel(_slot("Ring1"), worn=[("Ring 1", RING)])
    assert (panel.counts.gear, panel.steps, panel.finished) == (0, (), True)
    assert _panel(_slot("Ring1")).gear[0].state == "get"
    lacking = _slot("Belt1", lines=["+# to maximum Life"])
    names = _panel(_slot("Ring1"), lacking, worn=[("Ring 1", RING)], has_build=False)
    assert [s.target for s in names.steps] == ["Belt"]


def test_plain_flasks_and_charms_come_last():
    """A belt may not have the slot, and then the step would never go away."""
    charm, lacking = _slot("Charm3"), _slot("Ring1", lines=["+# to maximum Life"])
    worn = [("Ring 1", RING)]
    assert _panel(charm, lacking, worn=worn).steps[0].target == "Ring 1"
    assert _panel(charm, worn=worn).steps[0].target == "Charm 3"
    unique = _slot("Charm3", unique="Fake Charm")
    assert _panel(lacking, unique, worn=worn).steps[0].target == "Charm 3"


def test_stats_after_the_third_are_listed_but_not_counted():
    lines = [
        "+#% to Lightning Resistance",
        "+# to maximum Life",
        "+#% to Cold Resistance",
        "+# to maximum Energy Shield",
        "gibberish",
        "+#% to Lightning Resistance or +#% to Fire Resistance",
    ]
    row = _panel(_slot(lines=lines), worn=[("Ring 1", RING)]).gear[0]
    assert (len(row.mods), row.total) == (3, 3)
    assert [m.text for m in row.more] == lines[3:]
    assert [m.state for m in row.more][1:] == ["unknown", "hit"]
    unread = _panel(_slot(lines=lines), worn=[("Ring 1", UNIDENTIFIED)]).gear[0]
    assert (unread.total, {m.state for m in unread.more}) == (0, {"unknown"})


def _endgame():
    slot = _slot()
    names = ("EARLY ENDGAME", "ENDGAME", "LATE ENDGAME")
    ranks = (200, 300, 310)
    return tuple(
        replace(_stage(slot, ordinal=n, label=name, lvl_min=58, lvl_max=100), rank=rank)
        for n, (name, rank) in enumerate(zip(names, ranks, strict=True))
    )


def test_only_the_player_can_leave_a_stage_that_starts_with_the_next():
    early, end, late = _endgame()
    kw = dict(family=Family("k", "", (early, end, late)), level=80, act=None)
    first = _panel(stage=early, next_stage=end, **kw).stage
    assert (first.next_by_hand, first.auto) == ("ENDGAME", None)
    # the level fits both, so Automatic's pick is no better
    second = _panel(stage=end, next_stage=late, pin="ENDGAME", **kw).stage
    assert (second.next_by_hand, second.auto) == ("LATE ENDGAME", None)
    assert _panel(stage=late, pin="LATE ENDGAME", **kw).stage.next_by_hand is None
    act1, act2 = _stage(_slot()), _stage(_slot(), ordinal=1, label="ACT 2")
    assert _panel(stage=act1, next_stage=act2).stage.next_by_hand is None


def test_a_guide_with_files_in_no_known_order_is_not_complete():
    first, second = (
        replace(_stage(_slot(), ordinal=n, label=name), rank=1000)
        for n, name in enumerate(("Bossing", "Farming"))
    )
    kw = dict(family=Family("k", "", (first, second)), worn=[("Ring 1", RING)])
    assert not _panel(stage=first, **kw).finished
    assert _panel(stage=second, **kw).finished


def test_each_unique_once_at_its_first_stage():
    def view(ordinal, label, start, *targets):
        found = tuple(GuideTarget(slot, slot, name, from_level=lv) for slot, name, lv in targets)
        return StageView(ordinal, label, start, 100, targets=found)

    stages = (
        view(0, "ACT 1", 1, ("Ring 1", None, None), ("Belt", "Fake Belt", 12)),
        view(1, "ACT 2", 20, ("Belt", "Fake Belt", None), ("Ring 1", UNIQUE_RING.name, None)),
    )
    panel = _panel(worn=[("Ring 2", UNIQUE_RING)], stages=stages)
    assert [(u.name, u.stage, u.from_level, u.worn) for u in panel.uniques] == [
        ("Fake Belt", "ACT 1", 12, False),
        (UNIQUE_RING.name, "ACT 2", 20, True),
    ]
    assert {u.worn for u in _panel(stages=stages).uniques} == {None}  # no gear is known


def test_gear_count_is_none_when_it_cannot_compare():
    assert _panel(_slot()).counts.gear is None  # no worn item is known
    belt = _slot("Belt1", lines=["+# to maximum Life"])
    unchecked = _panel(belt, worn=[("Ring 1", RING)], has_build=False)
    assert unchecked.counts.gear is None  # not 0: the belt was never seen
    assert not unchecked.finished


def test_skill_count_is_none_without_a_comparison():
    assert _panel(skills=SkillsPage(missing="no_guide")).counts.skills is None
    assert _panel(skills=None).counts.skills is None


@pytest.mark.parametrize(
    ("tree", "count"),
    [
        (TREE, 0),
        (replace(TREE, left=3, next_reason="level"), 0),
        (replace(TREE, left=3, next=(_run(1, points=4),), next_reason=None), 3),
        (replace(TREE, left=3, next=(_run(1, now=True),), next_reason=None), 3),
        (replace(TREE, left=None), None),
        (replace(TREE, left=3, next_reason="no_class"), None),
        (replace(TREE, left=3, next_reason="no_route"), None),
        (replace(TREE, left=3, guide_nodes=frozenset(), next_reason=None), None),
        (None, None),
    ],
)
def test_tree_count(tree, count):
    panel = _panel(tree=tree)
    assert panel.counts.tree == count
    assert [s.points for s in panel.steps] == ([count] if count else [])


def test_without_a_build_steps_name_what_the_guide_wants():
    row = SkillRow(gem_name("SkillGemSpark"), None)
    skills = SkillsPage(rows=(replace(row, from_level=40), row), missing="no_build")
    panel = _panel(_slot("Belt1"), has_build=False, skills=skills, tree=TreePage())
    assert panel.counts == PanelCounts()
    assert [(s.view, s.name) for s in panel.steps] == [("gear", "Ruby Ring"), ("skills", "Spark")]


def test_finished():
    wanted = _slot(lines=["+#% to Lightning Resistance"])
    worn = [("Ring 1", RING)]
    panel = _panel(wanted, worn=worn)
    assert panel.finished
    assert (panel.counts, panel.steps) == (PanelCounts(0, 0, 0), ())
    assert not _panel(wanted, worn=worn, next_stage=_stage(label="ACT 2")).finished
    later = SkillsPage(rows=(SkillRow("Comet", "later"),))
    assert not _panel(wanted, worn=worn, skills=later).finished
    assert not _panel(wanted, worn=worn, tree=replace(TREE, next_reason="level")).finished


def test_last_item():
    row = CardHistoryRow(1, "t", "Old Ring", next(iter(VerdictKind)), next(iter(Method)))
    assert _panel().last is None
    assert _panel(cards=(row,)).last == LastItem("Old Ring", False)
    assert _panel(cards=(row,), last_card_name="New").last == LastItem("New", True)
    assert _panel(pair=None, cards=(row,)).last == LastItem("Old Ring", False)


def test_another_character_in_game_blocks_everything():
    kw = dict(mismatch=True, playing="Bob", switch_to=7, last_card_name="Ring", stats=STATS)
    panel = _fixture_panel(**kw)
    assert (panel.status, panel.character, panel.playing, panel.switch_to) == (
        "other_character",
        "Me",
        "Bob",
        7,
    )
    assert (panel.stage, panel.stages, panel.level, panel.title) == (None, (), None, None)
    assert (panel.gear, panel.steps, panel.advice, panel.counts) == ((), (), (), PanelCounts())
    assert panel.last == LastItem("Ring", False)
    assert _fixture_panel(**(kw | {"pair": None})).status == "no_guide"


def test_points_that_cannot_pay_the_next_run_are_still_a_step():
    tree = replace(TREE, left=3, next=(_run(5, 7, points=4),), next_reason=None)
    panel = _panel(tree=tree)
    assert panel.steps == (PanelStep("tree", "spend", "Deadly Draw", None, 3, "7"),)
    assert not panel.finished


def test_without_a_build_nothing_says_add_or_points():
    skills = SkillsPage(changes=(_change("add_support"),))
    tree = replace(TREE, left=3, next=(_run(1, now=True),), next_reason=None)
    panel = _panel(has_build=False, skills=skills, tree=tree)
    assert panel.steps == ()
    assert panel.counts == PanelCounts()


# -- the last checked item's answer ------------------------------------------------------


NEW_RING = _item("01_ring_rare_advanced.txt")


def _verdict(outcome=Outcome.BETTER, method=Method.POB, **kw):
    kw.setdefault("slot", "Ring 1")
    answer = Answer(outcome, certainty=Certainty.LIKELY, **kw)
    return Verdict(VerdictKind.UPGRADE, method, dps_pct=6.2, answer=answer)


def _judged(*slots, verdict=None, **kw):
    kw.setdefault("worn", [("Ring 1", RING)])
    kw.setdefault("last_card_name", NEW_RING.name)
    kw.setdefault("last_item", NEW_RING)
    return _panel(*slots, last_verdict=verdict or _verdict(), **kw)


def test_the_cards_verdict_is_passed_through_untouched():
    verdict = _verdict()
    assert _judged(verdict=verdict).last.verdict is verdict
    kind, method = VerdictKind.UPGRADE, Method.POB
    row = CardHistoryRow(1, "t", "Old Ring", kind, method, verdict=verdict)
    assert _panel(cards=(row,)).last == LastItem("Old Ring", False, verdict)


def test_a_better_item_is_advice_above_the_resistances():
    panel = _judged(_slot("Ring2", lines=["life"]), stats=STATS)
    assert [(a.kind, a.slot) for a in panel.advice] == [("item", "Ring 1"), ("resist", "Ring 1")]


@pytest.mark.parametrize(
    "kw",
    [
        {"verdict": _verdict(Outcome.TRADE_OFF)},
        {"verdict": _verdict(Outcome.NOT_YET, then=Outcome.BETTER)},
        {"verdict": _verdict(lead=Lead.GUIDE_PICK)},
        {"verdict": _verdict(lead=Lead.GUIDE_KEEP)},
        {"verdict": _verdict(method=Method.ROUGH)},
        {"verdict": Verdict(VerdictKind.UPGRADE, Method.POB)},  # PoB is still checking
        {"stats": None},
        {"stats_error": "boom"},
        {"has_build": False},
        {"last_card_name": None},  # out of date
        {"worn": [("Ring 1", NEW_RING)]},  # worn by now
    ],
)
def test_what_is_no_advice(kw):
    assert _judged(**kw).advice == ()


LINES = ["+#% to Lightning Resistance", "+# to maximum Life", "#% increased Mana Regeneration Rate"]


def test_guide_mods_of_the_worn_and_the_new_item():
    panel = _judged(_slot("Ring1", lines=LINES), _slot("Belt1", lines=LINES), last_item=RING)
    ring, belt = panel.gear
    assert ring.compare == (
        ModCompare(LINES[0], "+13%", "+13%", True, True),
        ModCompare(LINES[1], "none", "none", False, False),
        ModCompare(LINES[2], "+38%", "+38%", True, True),
    )
    assert belt.compare == ()


def test_an_item_that_cannot_be_read_is_unknown_and_an_empty_slot_has_none():
    wanted = _slot("Ring1", lines=LINES[:1])
    for kw in ({"items": {}}, {"worn": [("Ring 1", UNIDENTIFIED)]}):
        (row,) = _judged(wanted, last_item=RING, **kw).gear[0].compare
        assert (row.worn, row.worn_hit, row.new_hit) == (None, None, True)
    (row,) = _judged(wanted, last_item=None).gear[0].compare
    assert (row.new, row.new_hit) == (None, None)
    (row,) = _judged(wanted, worn=(), last_item=RING).gear[0].compare
    assert (row.worn, row.worn_hit) == ("none", False)


def test_no_comparison_without_a_current_answer():
    wanted = _slot("Ring1", lines=LINES)
    for kw in ({"stats": None}, {"has_build": False}, {"last_card_name": None}):
        assert _judged(wanted, **kw).gear[0].compare == ()


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("+24 to maximum Life", "+24"),
        ("9% increased Attack Speed", "+9%"),
        ("15% reduced Attribute Requirements", "−15%"),
        ("-5% to Fire Resistance", "−5%"),
        ("Adds 3 to 7 Fire Damage", "3–7"),
        ("Cannot be Frozen", "yes"),
    ],
)
def test_amounts(text, said):
    assert _amount(text) == said


def test_another_characters_answer_is_not_current():
    last = _fixture_panel(mismatch=True, last_card_name="X", last_verdict=_verdict()).last
    assert (last.current, last.verdict) == (False, _verdict())
