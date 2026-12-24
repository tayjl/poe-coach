"""The Tree page data (design 2.3) on the synthetic tree."""

import math
from dataclasses import replace
from pathlib import Path

import pytest
from synthetic_tree import (
    ATTRIBUTE,
    CLASS_START,
    LICH_NODES,
    LICH_START,
    OTHER_CLASS_START,
    SOCKET,
    TITAN_START,
    make_layout,
    reg,
)

from poecoach.calc.engine import EngineClient
from poecoach.core.treepage import TreePage, TreeRun, _direction, tree_page
from poecoach.engine.manager import EngineManager
from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import BuildFile, Passive
from poecoach.ingest.pobxml import SpecData, read_pob_xml, read_spec, write_spec
from poecoach.tree.graph import TreeGraph
from poecoach.tree.layout import ensure_layout, load_layout
from poecoach.tree.replay import Replay

LAYOUT = make_layout()
FIXTURES = Path(__file__).parents[1] / "fixtures" / "pob"


def _spec(*nodes, **kw):
    kw.setdefault("tree_version", "1_0")
    return SpecData(1, "Witch3", nodes=nodes, **kw)


def _stage(*ids, label="Act 1"):
    passives = tuple(
        Passive(str(i[0]), (i[1], 100)) if isinstance(i, tuple) else Passive(str(i)) for i in ids
    )
    build = BuildFile(Path("g.build"), "", "", "", "", "Lich", passives=passives)
    return Stage(0, label, 1, 1, 1, 100, build)


def _log(*sids, first=2, level=10, points=0, ws=0):
    replay = Replay()
    for lv in (first, level):
        replay.feed("level", {"character": "Me", "level": lv})
    if points:
        replay.feed("points", {"points": points, "weapon_set": False})
    if ws:
        replay.feed("points", {"points": ws, "weapon_set": True})
    for sid in sids:
        replay.feed("passive_alloc", {"id": sid})
    return replay.resolve("Me", LAYOUT)


def _page(tree=None, log=None, stage=None, next_stage=None, level=10, **kw):
    kw.setdefault("source", "pob")
    return tree_page(
        kw.pop("layout", LAYOUT),
        tree,
        kw.pop("source"),
        log,
        stage,
        next_stage,
        level,
        kw.pop("class_", "Witch"),
        kw.pop("ascendancy", "Lich"),
        **kw,
    )


def test_nothing_known_is_none_never_zero():
    page = _page(stage=_stage("reg1"), level=None)
    assert page == TreePage(
        guide_nodes=frozenset({reg(1)}),
        left_reason="no_level",
        read_only="no_build",
        ascendancy="Lich",
        home=CLASS_START,
    )
    assert (page.used, page.left, page.asc_used, page.next, page.off_guide) == (
        None,
        None,
        None,
        (),
        (),
    )


def test_no_layout():
    page = _page(_spec(reg(1)), layout=None, stage=_stage("reg1"))
    assert page.read_only == "no_layout"
    assert page.nodes == {reg(1)}
    assert (page.used, page.left, page.asc_used) == (None, None, None)
    assert (page.guide_nodes, page.next) == (frozenset(), ())


def test_old_tree_is_not_measured():
    page = _page(_spec(reg(1), tree_version="0_5"), _log(), stage=_stage("reg2"))
    assert page.read_only == "old_tree"
    assert (page.used, page.left, page.next, page.off_guide) == (None, None, (), ())


def test_points_left():
    page = _page(_spec(reg(1), reg(2)), _log(points=3, ws=2), level=10)
    assert (page.used, page.left, page.left_reason) == (2, 9 + 3 + 2 - 2, None)


def test_points_left_unknown_reasons():
    tree = _spec(reg(1), reg(2), reg(3))
    assert _page(tree, _log(), level=None).left_reason == "no_level"
    for log in (None, _log(first=5)):
        page = _page(tree, log)
        assert (page.used, page.left, page.left_reason) == (3, None, "log_incomplete")
    page = _page(tree, _log(), level=2)
    assert (page.left, page.left_reason) == (None, "over")
    assert _page(tree, _log(), level=4).left == 0


def test_a_remade_character_starts_a_complete_log_again():
    replay = Replay()
    for lv, day in ((30, "1"), (2, "2")):
        replay.feed("level", {"character": "Me", "level": lv}, ts=f"2026/01/0{day}")
    assert replay.resolve("Me", LAYOUT).complete


def test_weapon_sets_share_points():
    tree = _spec(
        *(reg(i) for i in range(1, 7)),
        weapon_sets={1: (reg(3), reg(4)), 2: (reg(5), reg(6), reg(70))},
    )
    page = _page(tree, _log(), source="edited")
    assert page.used == 7 - 2
    assert dict(page.weapon_sets) == {reg(3): 1, reg(4): 1, reg(5): 2, reg(6): 2, reg(70): 2}


def test_starts_are_free_and_never_guide_nodes():
    tree = _spec(CLASS_START, LICH_START, reg(1), LICH_NODES[0])
    guide = _stage(CLASS_START, OTHER_CLASS_START, LICH_START, TITAN_START, "reg1", "reg2")
    page = _page(tree, stage=guide)
    assert (page.used, page.asc_used) == (1, 1)
    assert page.guide_nodes == {reg(1), reg(2)}
    assert page.off_guide == (LICH_NODES[0],)
    assert page.next == (TreeRun((reg(2),), "reg2", points=1),)
    assert page.unreached == 0


def test_free_nodes_cost_nothing():
    nodes = dict(LAYOUT.nodes)
    nodes[LICH_NODES[1]] = {**nodes[LICH_NODES[1]], "free": 1}
    page = _page(_spec(*LICH_NODES[:2]), layout=replace(LAYOUT, nodes=nodes))
    assert page.asc_used == 1


def test_attributes():
    tree = _spec(reg(1), reg(2), ATTRIBUTE)
    assert _page(tree).attributes_unset == (ATTRIBUTE,)
    page = _page(replace(tree, attributes={"int": (ATTRIBUTE,)}))
    assert (page.attributes, page.attributes_unset) == (((ATTRIBUTE, "int"),), ())


def test_log_only_nodes_and_removed_ones():
    log = _log("reg2", "reg3")
    page = _page(_spec(reg(1)), log, source="edited", log_seen={reg(3)}, can_undo=True)
    assert page.nodes == {reg(1), reg(2)}
    assert (page.log_only, page.used, page.source, page.can_undo) == ((reg(2),), 2, "edited", True)


def test_a_log_tree_without_a_build():
    page = _page(log=_log("reg1", "witch_start"), build_at="x")
    assert (page.source, page.read_only, page.used, page.log_only) == ("log", "no_build", 1, ())
    assert page.build_at is None
    assert _page(log=_log()).used == 0  # followed from level 2: really none
    assert _page(log=_log(first=5)).used is None


def test_no_guide():
    page = _page(_spec(reg(1)), stage=_stage())
    assert (page.guide_nodes, page.off_guide, page.next) == (frozenset(), (), ())


def test_next_run_unreached_and_off_guide():
    guide = _stage("reg1", "reg2", ("reg3", 50), "nope", "424242", "AscendancyWarrior1Notable1")
    page = _page(_spec(reg(1), SOCKET), stage=guide)
    assert page.next == (TreeRun((reg(2),), "reg2", points=1),)
    assert page.unreached == 3  # nope, 424242, another ascendancy's notable
    assert page.off_guide == (SOCKET,)


def test_a_complete_stage_shows_the_next_one():
    page = _page(
        _spec(reg(1)),
        stage=_stage("reg1"),
        next_stage=_stage("reg1", ("reg2", 5), label="Act 2"),
    )
    assert page.next == (TreeRun((reg(2),), "reg2", 5, "Act 2", points=1),)
    assert page.guide_nodes == {reg(1)}  # still this stage


def test_an_unknown_class_has_no_next_and_nothing_unreached():
    page = _page(_spec(), stage=_stage("reg2"), class_=None, ascendancy=None)
    assert (page.next, page.unreached, page.next_reason) == ((), None, "no_class")


def _set_stage(*passives, **kw):
    stage = _stage(**kw)
    return replace(stage, build=replace(stage.build, passives=passives))


def _why(page):
    assert not page.next
    return page.next_reason, page.next_level


@pytest.mark.parametrize(
    "tree, guide, kw, why",
    [
        ((1,), ("reg1",), {}, ("complete", None)),
        ((1,), ("reg1",), {"next_stage": _stage("reg1")}, ("complete", None)),
        ((1,), ("reg1",), {"next_stage": _stage()}, ("complete", None)),
        ((1,), (("reg2", 50), ("reg3", 30)), {}, ("level", 50)),
        ((1,), (("reg2", 30), ("reg3", 50)), {}, ("level", 30)),
        ((1,), ("reg1",), {"next_stage": _stage(("reg2", 50))}, ("level", 50)),
        ((1,), ("AscendancyWarrior1Notable1",), {}, ("no_route", None)),
        ((1,), ("reg1", "nope"), {"next_stage": _stage("reg2")}, ("unknown_node", None)),
        ((1,), ("nope",), {}, ("unknown_node", None)),
        ((1,), (("reg2", 50), "nope", "AscendancyWarrior1Notable1"), {}, ("level", 50)),
        ((1,), ("AscendancyWarrior1Notable1", "nope"), {}, ("no_route", None)),
        ((1,), (("reg2", 50),), {"class_": None, "ascendancy": None}, ("no_class", None)),
        ((1,), ("reg1",), {"class_": None, "ascendancy": None}, ("no_class", None)),
    ],
)
def test_why_there_is_no_next_pick(tree, guide, kw, why):
    page = _page(_spec(*(reg(i) for i in tree)), stage=_stage(*guide), **kw)
    assert _why(page) == why
    assert (page.unreached is None) == (why[0] == "no_class")


def test_only_weapon_set_nodes_left():
    stage = _set_stage(Passive("reg1"), Passive("reg2", None, 2))
    for kw in ({}, {"next_stage": _stage("reg1", label="Act 2")}):
        assert _why(_page(_spec(reg(1)), stage=stage, **kw)) == ("weapon_set", None)
    page = _page(_spec(reg(1)), stage=_stage("reg1"), next_stage=stage)
    assert _why(page) == ("weapon_set", None)
    # both taken: complete
    assert _why(_page(_spec(reg(1), reg(2)), stage=stage)) == ("complete", None)
    # a node with no way to it as well: that is the reason, not the weapon set
    lost = _set_stage(
        Passive("reg1"),
        Passive("reg2", None, 2),
        Passive("nope"),
        Passive("AscendancyWarrior1Notable1"),
    )
    assert _why(_page(_spec(reg(1)), stage=lost)) == ("no_route", None)


def test_eight_points_left_and_the_next_stage_is_all_higher_level():
    page = _page(
        _spec(reg(1)),
        _log(level=10),
        _stage("reg1"),
        _stage("reg1", ("reg2", 40), ("reg3", 45), label="Act 2"),
    )
    assert (page.left, page.unreached) == (8, 0)
    assert _why(page) == ("level", 40)


def test_a_partial_log_is_the_first_reason():
    page = _page(log=_log("reg3", first=59, level=60), stage=_stage("reg1"), class_=None)
    assert _why(page) == ("log_incomplete", None)


def test_no_next_reason_with_a_pick_or_with_nothing_to_compare():
    assert _page(_spec(reg(1)), stage=_stage("reg2")).next_reason is None
    for page in (
        _page(_spec(reg(1)), stage=_stage()),
        _page(_spec(reg(1))),
        _page(stage=_stage("reg1")),
        _page(_spec(reg(1), tree_version="0_5"), stage=_stage("reg1")),
    ):
        assert (page.next, page.next_reason, page.next_level) == ((), None, None)


def test_a_build_with_free_nodes_is_view_only_but_still_advised():
    node = {**LAYOUT.nodes[reg(1)], "stats": ["can be Allocated without being connected"]}
    layout = replace(LAYOUT, nodes={**LAYOUT.nodes, reg(1): node})
    page = _page(_spec(reg(1), reg(20)), _log(), _stage("reg2"), layout=layout)
    assert page.read_only == "free_nodes"
    assert (page.used, page.left) == (2, 7)
    assert [r.nodes for r in page.next] == [(reg(2),)]


LICH_EXTRA = tuple(range(2101, 2109))  # a second branch off the Lich start, to spend points on
LICH_FIFTH = 2005


def _busy_layout():
    """Five ascendancy notables to take and four passive ones (reg2, 4, 6, 8)."""
    nodes = dict(LAYOUT.nodes)
    for i in (2, 4, 6, 8):
        nodes[reg(i)] = {**nodes[reg(i)], "type": "Notable"}
    like = nodes[LICH_NODES[0]]
    for n, type_ in ((LICH_FIFTH, "Notable"), *((n, "Normal") for n in LICH_EXTRA)):
        sid = f"AscendancyWitch3Extra{n}"
        nodes[n] = {**like, "id": n, "sid": sid, "name": sid, "type": type_}
    chain = (LICH_START, *LICH_EXTRA)
    edges = [(a, b, 0) for a, b in zip(chain, chain[1:], strict=False)]
    edges.append((LICH_START, LICH_FIFTH, 0))
    return replace(LAYOUT, nodes=nodes, edges=(*LAYOUT.edges, *edges))


ASC_GUIDE = (
    *(f"AscendancyWitch3Notable{k}" for k in range(1, 5)),
    f"AscendancyWitch3Extra{LICH_FIFTH}",
)


def _order(passives, tree=(), **kw):
    """The next runs as "p" (passive) and "a" (ascendancy) with the target of each."""
    stage = _stage(*ASC_GUIDE, *(f"reg{i}" for i in range(1, passives * 2 + 1)))
    page = _page(_spec(*tree), stage=stage, layout=_busy_layout(), **kw)
    return page, [("a" if r.nodes[0] >= LICH_START else "p", r.nodes[-1]) for r in page.next]


@pytest.mark.parametrize(
    "passives, kinds", [(4, "ppappaaaa"), (2, "ppaaaaa"), (1, "paaaaa"), (0, "aaaaa")]
)
def test_passive_picks_are_never_pushed_out_by_ascendancy_ones(passives, kinds):
    _, order = _order(passives)
    assert "".join(k for k, _ in order) == kinds
    # each kind keeps its own order, so no run comes before one it needs
    assert [n for k, n in order if k == "p"] == [reg(i * 2) for i in range(1, passives + 1)]
    assert [n for k, n in order if k == "a"] == [n for k, n in _order(0)[1]]


def test_no_ascendancy_picks_with_all_points_used():
    page, order = _order(2, LICH_EXTRA)
    assert page.asc_used == 8
    assert order == [("p", reg(2)), ("p", reg(4))]
    page, order = _order(0, LICH_EXTRA)
    assert (order, page.next_reason, page.next_level) == ([], "asc_full", None)


def test_unknown_ascendancy_points_leave_none_out():
    page, order = _order(1, (*LICH_EXTRA, 99999))
    assert page.asc_used is None
    assert "".join(k for k, _ in order) == "paaaaa"


@pytest.mark.parametrize(
    "guide, why",
    [
        ((("reg2", 50), ASC_GUIDE[0]), ("level", 50)),
        (((ASC_GUIDE[0], 50),), ("asc_full", None)),  # a level would never open it
        ((ASC_GUIDE[0], "nope"), ("asc_full", None)),
        ((ASC_GUIDE[0], "AscendancyWarrior1Notable1"), ("asc_full", None)),
        (("AscendancyWarrior1Notable1",), ("no_route", None)),
    ],
)
def test_where_full_ascendancy_stands_among_the_reasons(guide, why):
    page = _page(_spec(reg(1), *LICH_EXTRA), stage=_stage(*guide), layout=_busy_layout())
    assert _why(page) == why


def test_question_is_passed_through():
    assert _page(_spec(), question="pob_changed").question == "pob_changed"


def test_a_late_log_without_a_build_counts_and_advises_nothing():
    guide = _stage("reg1", "reg2", "reg3")
    page = _page(log=_log("reg3", first=59, level=60), stage=guide, level=60)
    assert (page.source, page.nodes) == ("log", {reg(3)})
    assert (page.used, page.asc_used, page.left, page.unreached) == (None, None, None, None)
    assert (page.next, page.left_reason) == ((), "log_incomplete")
    assert page.guide_nodes == {reg(1), reg(2), reg(3)}


def test_a_node_the_layout_lacks_makes_left_unknown():
    page = _page(_spec(reg(1), 999999), _log())
    assert (page.left, page.left_reason) == (None, "unknown_node")
    page = _page(log=_log("reg1", "from_a_newer_tree"))
    assert (page.left, page.left_reason) == (None, "unknown_node")


def test_weapon_set_guide_nodes_are_shown_but_not_advised():
    passives = (Passive("reg1"), Passive("reg2", None, 2), Passive("attr1", None, 1))
    stage = _stage()
    stage = replace(stage, build=replace(stage.build, passives=passives))
    page = _page(_spec(), stage=stage)
    assert page.guide_nodes == {reg(1), reg(2), ATTRIBUTE}
    assert [r.nodes for r in page.next] == [(reg(1),)]
    assert page.unreached == 0
    # the main tree of this stage is done: the weapon-set nodes don't hold the next one back
    page = _page(_spec(reg(1)), stage=stage, next_stage=_stage("reg1", "reg2", label="Act 2"))
    assert page.next == (TreeRun((reg(2),), "reg2", None, "Act 2", points=1),)


def test_a_node_the_layout_lacks_makes_every_total_unknown():
    for page in (
        _page(_spec(reg(1), 999999), _log()),
        _page(_spec(reg(1), 999999), level=None),
        _page(_spec(reg(1)), _log("from_a_newer_tree")),
        _page(log=_log("reg1", "from_a_newer_tree")),
    ):
        assert (page.used, page.asc_used, page.left) == (None, None, None)
        assert page.left_reason == "unknown_node"


def test_nodes_pob_does_not_keep_are_dropped_and_counted():
    page = _page(_spec(CLASS_START, reg(1), reg(2), reg(20), reg(21)), _log(), level=10)
    assert page.nodes == {CLASS_START, reg(1), reg(2)}
    assert (page.dropped, page.used, page.left) == (2, 2, 7)


def test_a_dropped_node_is_advised_again_and_kept_if_the_log_has_it():
    page = _page(_spec(reg(1), reg(3)), stage=_stage("reg2", "reg3"))
    assert [r.nodes for r in page.next] == [(reg(2), reg(3))]
    page = _page(_spec(reg(1), reg(3)), _log("reg3"))
    assert (page.nodes, page.log_only, page.dropped) == ({reg(1), reg(3)}, (reg(3),), 1)


def test_a_weapon_set_branch_is_kept():
    # main reg1; set 1 runs reg2-reg3 off it; set 2's reg4 would need set 1's nodes
    tree = _spec(reg(1), reg(2), reg(3), reg(4), weapon_sets={1: (reg(2), reg(3)), 2: (reg(4),)})
    page = _page(tree)
    assert (page.nodes, page.dropped) == ({reg(1), reg(2), reg(3)}, 1)
    page = _page(_spec(weapon_sets={1: (reg(1), reg(2))}))
    assert (page.nodes, page.dropped) == ({reg(1), reg(2)}, 0)


def test_the_builds_class_is_used_not_the_characters():
    page = _page(_spec(reg(1), reg(2)), class_="Titan class nobody has", ascendancy=None)
    assert (page.nodes, page.dropped) == ({reg(1), reg(2)}, 0)
    tree = replace(_spec(reg(20)), class_internal_id=0)  # a save that names no class
    assert _page(tree).dropped == 1


@pytest.mark.parametrize(
    "tree",
    [
        replace(_spec(reg(20)), class_internal_id=99),
        _spec(reg(20), 999999),
        _spec(reg(20), tree_version="0_5"),
    ],
    ids=["unknown class", "unknown node", "old tree"],
)
def test_nothing_is_dropped_when_it_cannot_be_judged(tree):
    page = _page(tree)
    assert (reg(20) in page.nodes, page.dropped) == (True, 0)


def test_an_edited_tree_is_untouched():
    page = _page(_spec(reg(20)), source="edited")
    assert (page.nodes, page.dropped) == ({reg(20)}, 0)


def test_home_and_ascendancy_with_and_without_a_tree():
    for tree in (None, _spec(reg(1))):
        page = _page(tree)
        assert (page.home, page.ascendancy) == (CLASS_START, "Lich")
        page = _page(tree, class_=None, ascendancy=None)
        assert (page.home, page.ascendancy) == (None, None)
        page = _page(tree, layout=None)
        assert (page.home, page.ascendancy) == (None, "Lich")


@pytest.fixture(scope="module")
def pob(tmp_path_factory):
    """(worker, real layout); skips when the engine is not installed."""
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    tmp = tmp_path_factory.mktemp("treepage-engine")
    client = EngineClient(manager.version_dir(status.active_version), tmp / "user")
    yield client, load_layout(ensure_layout(client, tmp, "test"))
    client.close()


def _real_page(layout, xml):
    spec, build = read_spec(xml), read_pob_xml(xml)
    # xml as the services pass it: its jewels and node variants decide what can be judged
    return _page(spec, layout=layout, class_=build.class_name, ascendancy=build.ascendancy, xml=xml)


@pytest.mark.pob
def test_a_relabelled_old_tree_counts_what_pob_keeps(pob):
    client, layout = pob
    xml = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    page = _real_page(layout, xml)
    assert (len(page.nodes), page.dropped) == (42, 87)
    assert client.load(xml)["loaded"]["allocated"] == 42
    kept = write_spec(xml, replace(read_spec(xml), nodes=tuple(page.nodes)))
    assert client.load(kept)["loaded"]["allocated"] == 42  # the very same 42


@pytest.mark.pob
@pytest.mark.parametrize(
    "name", sorted(p.name for p in FIXTURES.glob("*.xml") if p.name != "titan_2h.xml")
)
def test_other_sample_builds_drop_nothing(pob, name):
    xml = (FIXTURES / name).read_text(encoding="utf-8")
    if read_spec(xml) is None:
        pytest.skip("no tree")
    # bare_no_nodes is a skeleton: weapon-set nodes without a main tree, PoB keeps none
    assert _real_page(pob[1], xml).dropped == (8 if name == "bare_no_nodes.xml" else 0)


FROM_NOTHING = (
    "Passives in radius of Chaos Inoculation can be Allocated without being connected to your tree"
)


def _jewelled(tree, text, socket, extra=""):
    xml = (
        '<PathOfBuilding2><Tree activeSpec="1"><Spec>'
        f'<Sockets><Socket nodeId="{socket}" itemId="1"/></Sockets>{extra}</Spec></Tree>'
        f'<Items><Item id="1">{text}</Item></Items></PathOfBuilding2>'
    )
    return _page(tree, xml=xml)


def test_a_socketed_jewel_for_unconnected_passives_drops_nothing():
    tree = _spec(reg(1), SOCKET, reg(20))
    for text in (FROM_NOTHING, "Can Allocate Passive Skills from the Ranger's starting point"):
        page = _jewelled(tree, text, SOCKET)
        assert (reg(20) in page.nodes, page.dropped) == (True, 0)


def test_other_jewels_and_jewels_outside_the_tree_still_drop():
    tree = _spec(reg(1), SOCKET, reg(20))
    dropped = _page(tree).dropped
    assert dropped >= 1
    assert _jewelled(tree, "+5 to Strength", SOCKET).dropped == dropped
    assert _jewelled(tree, FROM_NOTHING, reg(99)).dropped == dropped


def test_a_chosen_node_variant_drops_nothing():
    override = '<Overrides><VariantOverride nodeId="1" effectId="2"/></Overrides>'
    assert _jewelled(_spec(reg(20)), "", SOCKET, override).dropped == 0


def test_an_allocated_node_that_frees_allocation_drops_nothing():
    node = {**LAYOUT.nodes[reg(1)], "stats": [FROM_NOTHING]}
    layout = replace(LAYOUT, nodes={**LAYOUT.nodes, reg(1): node})
    assert _page(_spec(reg(1), reg(20)), layout=layout).dropped == 0


@pytest.mark.pob
def test_from_nothing_keeps_what_pob_keeps(pob):
    client, layout = pob
    graph = TreeGraph(layout)
    sockets = (i for i, n in layout.nodes.items() if n["type"] == "Socket" and not n.get("asc"))
    path = min(filter(None, (graph.path((), i, "Witch", None) for i in sockets)), key=len)
    keystone = next(n for n in layout.nodes.values() if n.get("name") == "Chaos Inoculation")
    near = sorted(
        (i for i, n in layout.nodes.items() if n["type"] == "Normal" and i not in path),
        key=lambda i: math.dist(
            (layout.nodes[i]["x"], layout.nodes[i]["y"]), (keystone["x"], keystone["y"])
        ),
    )[:3]
    nodes = (*path, *near)
    xml = (
        '<PathOfBuilding2><Build targetVersion="0_1" level="50" className="Witch"/>'
        '<Tree activeSpec="1"><Spec classInternalId="1" ascendancyInternalId="" '
        f'treeVersion="1_0" masteryEffects="" nodes="{",".join(map(str, nodes))}">'
        f'<Sockets><Socket nodeId="{path[-1]}" itemId="1"/></Sockets></Spec></Tree>'
        '<Items activeItemSet="1"><Item id="1">\nRarity: UNIQUE\nFrom Nothing\nDiamond\n'
        f'Radius: Small\nImplicits: 0\n{FROM_NOTHING}\n</Item><ItemSet id="1"/></Items>'
        "</PathOfBuilding2>"
    )
    page = _page(read_spec(xml), layout=layout, ascendancy=None, xml=xml)
    assert (page.nodes, page.dropped) == (set(nodes), 0)
    client.load(xml)
    with client._lock:  # ask about exactly these nodes
        res = client._exchange({"op": "load", "xml": xml, "nodes": list(nodes)}, 60)
    assert res["loaded"]["allocated"] == len(nodes)


def _placed(**kinds):
    """The layout with the i-th regular node moved and retyped: reg2=("Notable", x, y)."""
    nodes = dict(LAYOUT.nodes)
    for name, (kind, x, y) in kinds.items():
        n = reg(int(name.removeprefix("reg")))
        nodes[n] = {**nodes[n], "type": kind, "x": x, "y": y}
    return replace(LAYOUT, nodes=nodes)


def _guide_to(last):
    return _stage(*(f"reg{i}" for i in range(1, last + 1)))


def test_run_points_order_and_direction():
    layout = _placed(
        reg2=("Keystone", 0.0, 0.0), reg4=("Notable", 10.0, 0.0), reg6=("Notable", 10.0, 10.0)
    )
    tree = _spec(reg(1), reg(2), reg(3))
    args = dict(layout=layout, stage=_guide_to(6))
    first, second = _page(tree, _log(), **args).next
    assert (first.nodes, first.points, first.now) == ((reg(4),), 1, True)
    # walked back over the taken small node to the taken keystone
    assert (first.ref, first.direction) == ("reg2", "e")
    # the second run is measured from the first one's target; y points down
    assert (second.points, second.now, second.ref, second.direction) == (2, True, "reg4", "s")

    # 2 points left: the running total (1 + 2) no longer pays for the second run
    page = _page(tree, _log(level=6), level=6, **args)
    assert page.left == 2
    assert [r.now for r in page.next] == [True, False]


def test_run_without_points_or_reference():
    page = _page(_spec(reg(1)), stage=_guide_to(3))  # no log: the points left are unknown
    assert page.left is None
    assert [(r.points, r.now, r.ref, r.direction) for r in page.next] == [(2, False, None, None)]


def test_ascendancy_run_shows_the_name_only():
    stage = _stage("AscendancyWitch3Notable1")
    (run,) = _page(_spec(), _log(), stage=stage).next
    assert (run.points, run.now, run.ref, run.direction) == (1, False, None, None)


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [
        (1, 0, "e"),
        (1, -1, "ne"),
        (0, -1, "n"),
        (-1, -1, "nw"),
        (-1, 0, "w"),
        (-1, 1, "sw"),
        (0, 1, "s"),
        (1, 1, "se"),
        (10, -4, "e"),
        (0, 0, None),
    ],
)
def test_direction_sectors(x, y, expected):
    assert _direction({"x": 0, "y": 0}, {"x": x, "y": y}) == expected


def test_passives_only_the_log_has_are_weighed_on_both_sides():
    """PoB has the tree of the save: a route from a newer passive isn't joined to that."""
    asked = []

    def gain(nodes):
        asked.append(nodes)
        return float(len(nodes))

    layout = _placed(reg4=("Notable", 10.0, 0.0), reg6=("Notable", 10.0, 10.0))
    log = _log("reg1", "reg2")
    page = _page(_spec(reg(1)), log, _guide_to(6), layout=layout, gain=gain)
    assert page.log_only == (reg(2),) and page.ranked
    assert asked and all(nodes[0] == reg(2) for nodes in asked)
