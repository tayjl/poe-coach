"""Tree pathing on the synthetic tree: shortest path, orphans, ascendancy limits."""

import pytest
from synthetic_tree import (
    ATTRIBUTE,
    CLASS_START,
    LICH_NODES,
    LICH_START,
    OTHER_CLASS_START,
    SOCKET,
    TITAN_NODE,
    make_layout,
    reg,
)

from poecoach.tree.graph import TreeGraph


@pytest.fixture(scope="module")
def graph():
    return TreeGraph(make_layout())


def test_path_from_the_class_start_is_a_straight_line(graph):
    assert graph.path(set(), reg(3), "Witch", None) == [reg(1), reg(2), reg(3)]


def test_path_starts_from_the_nearest_allocated_node(graph):
    assert graph.path({reg(1), reg(2)}, SOCKET, "Witch", None) == [SOCKET]
    assert graph.path({reg(1), reg(2)}, ATTRIBUTE, "Witch", None) == [ATTRIBUTE]


def test_path_never_runs_through_another_class_start(graph):
    # Warrior's start links reg1 to reg5, a two-hop shortcut; the road is the chain
    assert graph.path(set(), reg(5), "Witch", None) == [reg(i) for i in range(1, 6)]
    assert graph.path(set(), OTHER_CLASS_START, "Witch", None) is None


def test_path_for_an_allocated_node_is_empty_and_for_an_unknown_one_none(graph):
    assert graph.path({reg(1)}, reg(1), "Witch", None) == []
    assert graph.path(set(), 424242, "Witch", None) is None


def test_unknown_class_has_no_roots_so_nothing_is_reachable(graph):
    assert graph.path(set(), reg(1), None, None) is None
    assert graph.path(set(), reg(1), "Nobody", None) is None


def test_ascendancy_nodes_need_their_own_ascendancy(graph):
    assert graph.path(set(), LICH_NODES[1], "Witch", "Lich") == [LICH_NODES[0], LICH_NODES[1]]
    assert graph.path(set(), LICH_NODES[1], "Witch", None) is None
    assert graph.path(set(), TITAN_NODE, "Witch", "Lich") is None  # another ascendancy's node
    assert graph.path(set(), TITAN_NODE, "Warrior", "Titan") == [TITAN_NODE]


def test_ascendancy_routes_never_use_the_main_tree(graph):
    # the main tree links reg3 -> LICH_NODES[1]; the route still goes through the start side
    path = graph.path({reg(1), reg(2), reg(3)}, LICH_NODES[1], "Witch", "Lich")
    assert path == [LICH_NODES[0], LICH_NODES[1]]


def test_a_start_node_is_never_a_target(graph):
    assert graph.path(set(), LICH_START, "Witch", "Lich") is None
    assert graph.path(set(), CLASS_START, "Witch", None) is None


def test_removing_a_node_takes_the_orphans_with_it(graph):
    alloc = {reg(i) for i in range(1, 7)} | {SOCKET, ATTRIBUTE}
    assert graph.remove(alloc, reg(3), "Witch", None) == {reg(i) for i in range(3, 7)}
    assert graph.remove(alloc, reg(1), "Witch", None) == alloc  # everything hangs off it
    assert graph.remove(alloc, reg(6), "Witch", None) == {reg(6)}


def test_removing_an_unallocated_node_still_reports_orphans(graph):
    assert graph.remove({reg(1), reg(3)}, reg(9), "Witch", None) == {reg(3)}


def test_orphans_include_another_ascendancys_nodes_but_not_with_an_unknown_class(graph):
    alloc = {reg(1), LICH_NODES[0], TITAN_NODE}
    assert graph.orphans(alloc, "Witch", "Lich") == {TITAN_NODE}
    assert graph.orphans(alloc, "Nobody", None) == set()  # can't judge: nothing is dropped


def test_roots(graph):
    assert graph.roots("Witch", "Lich") == {CLASS_START, LICH_START}
    assert graph.roots("Witch", None) == {CLASS_START}
