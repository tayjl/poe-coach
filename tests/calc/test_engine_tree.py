"""The worker `tree` op against the real PoB2 engine (`-m pob`)."""

import math
import time
from pathlib import Path

import pytest
from perf_targets import TREE, TREE_OP_MAX_S

from poecoach.calc.engine import EngineError
from poecoach.core.treepage import tree_page
from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import BuildFile, Passive
from poecoach.ingest.pobxml import read_spec
from poecoach.tree.budget import ASC_MAX
from poecoach.tree.graph import TreeGraph, is_start
from poecoach.tree.layout import ensure_layout, load_layout

pytestmark = pytest.mark.pob
JANE = Path(__file__).parent.parent / "fixtures" / "pob" / "jane_lich.xml"


def test_tree_layout_counts_and_speed(pob_client):
    pob_client.tree()  # boots the worker (2-3 s) so the timing below is the op alone
    started = time.perf_counter()
    tree = pob_client.tree()
    elapsed = time.perf_counter() - started

    assert elapsed <= TREE_OP_MAX_S
    assert len(tree["nodes"]) == TREE["nodes"]
    assert len(tree["edges"]) == TREE["edges"]
    assert sum(1 for n in tree["nodes"] if n["type"] == "OnlyImage") == TREE["only_image"]
    assert sum(1 for e in tree["edges"] if e[2] != 0) == TREE["arcs"]
    assert tree["version"] == "1_0"
    assert tree["image_opens"] == 0  # the op itself never opens TreeData art
    xs = [n["x"] for n in tree["nodes"]]
    assert tree["bounds"][0] <= min(xs) and max(xs) <= tree["bounds"][2]


def test_tree_nodes_carry_stat_texts_and_marks(pob_client):
    nodes = {n["id"]: n for n in pob_client.tree()["nodes"]}

    assert all(isinstance(s, str) for n in nodes.values() for s in n["stats"])
    assert sum(1 for n in nodes.values() if n["stats"]) > len(nodes) // 2
    assert {n.get("locked") for n in nodes.values()} == {None, 1}
    assert {n.get("choice") for n in nodes.values()} == {None, 1}
    assert nodes[479]["locked"] == 1  # has an unlockConstraint in tree.lua
    assert nodes[37]["choice"] == 1  # isMultipleChoiceOption in tree.lua


def test_full_layout_free_nodes_points_and_tree_page(pob_client, tmp_path):
    layout = load_layout(ensure_layout(pob_client, tmp_path, "test"))
    graph = TreeGraph(layout)
    free = {i for i, n in layout.nodes.items() if n.get("free")}

    assert all(layout.nodes[i].get("asc") for i in free)
    assert 37 in free  # a chosen ascendancy option: PoB charges nothing
    assert any(n.get("choice") and i not in free for i, n in layout.nodes.items())

    # a saved PoB build lists its start nodes; they are neither points nor nodes to take
    spec = read_spec(JANE.read_text(encoding="utf-8"))
    starts = {i for i in spec.nodes if i in layout.nodes and is_start(layout.nodes[i])}
    assert len(starts) == 2
    assert set(spec.nodes) <= layout.nodes.keys()  # else the page calls points left unknown
    build = BuildFile(JANE, "", "", "", "", "Lich", passives=tuple(map(Passive, map(str, starts))))
    guide = Stage(0, "Act 1", 1, 1, 1, 100, build)
    page = tree_page(layout, spec, "pob", None, guide, None, 90, "Witch", "Lich", graph=graph)

    paid = [i for i in set(spec.nodes) - starts if i not in free]
    assert page.asc_used == sum(1 for i in paid if layout.nodes[i].get("asc"))
    assert 0 < page.asc_used <= ASC_MAX
    assert page.used + page.asc_used <= len(paid)  # less only by weapon-set sharing
    assert (page.guide_nodes, page.next, page.unreached) == (frozenset(), (), 0)
    assert page.left_reason == "log_incomplete" and page.read_only is None


def test_layout_arcs_and_straight_links(pob_client, tmp_path):
    layout = load_layout(ensure_layout(pob_client, tmp_path, "test"))
    edges = {(a, b): orbit for a, b, orbit in layout.edges}
    at = {i: (n["x"], n["y"]) for i, n in layout.nodes.items()}

    for (a, b), centre in layout.arcs.items():
        assert math.dist(at[a], centre) == pytest.approx(math.dist(at[b], centre), abs=1e-6)

    # PoB links these (for allocation) but draws nothing
    undrawn = set()
    for a, b in edges:
        p, q = layout.nodes[a], layout.nodes[b]
        if a == b or p.get("asc") != q.get("asc") or "classStart" in p or "classStart" in q:
            undrawn.add((a, b))
    straight = edges.keys() - layout.arcs.keys() - undrawn
    assert layout.arcs.keys() <= edges.keys() - undrawn
    assert (len(layout.arcs), len(undrawn)) == (TREE["curved"], TREE["undrawn"])
    assert len(layout.arcs) + len(straight) + len(undrawn) == len(edges)
    # 2147483647 is no orbit radius: always a straight line, even within one orbit of a group
    assert not any(edges[e] == 2147483647 for e in layout.arcs)

    # PoB draws this one link as an exact semicircle: the centre is off the chord just enough
    # for "the shorter arc" to mean PoB's side (its midpoint is left of the group, x smaller)
    (cx, cy), (ax, ay), (bx, by) = layout.arcs[11722, 31517], at[11722], at[31517]
    gx, gy = layout.groups[layout.nodes[11722]["g"]]
    assert math.dist((cx, cy), (gx, gy)) == pytest.approx(0.01)
    assert cx > gx and cy > gy
    assert math.dist(((ax + bx) / 2, (ay + by) / 2), (cx, cy)) == pytest.approx(0.01)


def test_tree_rejects_a_bad_version(pob_client):
    with pytest.raises(EngineError, match="bad tree version"):
        pob_client.tree("../x")
