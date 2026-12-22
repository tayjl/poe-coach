"""Edit checks (design 3.5) on a hand-made tree with `locked` and `choice` nodes."""

import pytest

from poecoach.tree.edit import EditCheck, check_edit
from poecoach.tree.graph import TreeGraph
from poecoach.tree.layout import TreeLayout

# 1(start) - 2 - 3 - 4 - 5     3 - 6(locked) - 7     4 - 8(choice)     10 (island)
# 100(asc start) - 101 - 102 - ... - 110
ASC = tuple(range(101, 111))


def _graph():
    nodes = {i: {"id": i, "type": "Normal"} for i in (*range(1, 9), 10, 100, *ASC)}
    nodes[1].update(type="ClassStart", classStart=["Witch"])
    nodes[6]["locked"] = 1
    nodes[8]["choice"] = 1
    nodes[100].update(type="AscendClassStart", ascStart=1)
    for i in (100, *ASC):
        nodes[i]["asc"] = "Lich"
    edges = [(1, 2), (2, 3), (3, 4), (4, 5), (3, 6), (6, 7), (4, 8), (100, 101)]
    edges += list(zip(ASC, ASC[1:], strict=False))
    return TreeGraph(
        TreeLayout("test", "1_0", (0, 0, 1, 1), {}, nodes, tuple((a, b, 0) for a, b in edges))
    )


def _edit(have=(), add=(), remove=(), sets=(), **kw):
    return check_edit(_graph(), have, add, remove, "Witch", "Lich", sets, **kw)


def _no(code):
    return EditCheck(False, code=code)


def test_add_takes_the_route_and_remove_takes_the_cut_off_nodes():
    assert _edit(add=[4]) == EditCheck(True, added=(2, 3, 4))
    assert _edit([2, 3, 4, 5], remove=[3]) == EditCheck(True, removed=(3, 4, 5))


def test_remove_then_add_in_one_edit_reports_the_net_change():
    assert _edit([2, 3, 4], add=[5], remove=[4]) == EditCheck(True, added=(5,))


@pytest.mark.parametrize("reason", ["no_build", "old_tree", "no_layout", "no_class_id"])
def test_read_only_for_the_callers_reason(reason):
    assert _edit(add=[2], read_only=reason) == _no("read_only")


def test_read_only_without_a_layout_or_a_known_class():
    assert check_edit(None, [], [2], [], "Witch", None) == _no("read_only")
    assert check_edit(_graph(), [2], [], [2], None, None) == _no("read_only")


@pytest.mark.parametrize("target", [10, 424242])
def test_no_route(target):
    assert _edit(add=[target]) == _no("no_route")


def test_one_bad_target_changes_nothing():
    assert _edit(add=[2, 10]) == _no("no_route")


@pytest.mark.parametrize("edit", [{}, {"add": [2]}, {"remove": [5]}])
def test_nothing(edit):
    assert _edit([2], **edit) == _no("nothing")


@pytest.mark.parametrize("target", [1, 6, 7, 8])  # a start, locked, behind locked, choice
def test_fixed_nodes_cannot_be_added(target):
    assert _edit(add=[target]) == _no("not_editable")


@pytest.mark.parametrize("node", [6, 8, 3, 4])  # itself fixed, or it would cut a fixed one off
def test_fixed_nodes_cannot_be_removed(node):
    assert _edit([2, 3, 4, 6, 7, 8], remove=[node]) == _no("not_editable")


def test_an_owned_fixed_node_can_be_built_from():
    assert _edit([2, 3, 6], add=[7]) == EditCheck(True, added=(7,))


def test_a_route_through_weapon_set_nodes_is_refused():
    assert _edit([2, 3], add=[5], sets=[(3, 1)]) == _no("not_editable")


def test_weapon_set_nodes_are_not_removed_directly_or_by_being_cut_off():
    assert _edit([2, 3, 4], remove=[4], sets=[(4, 2)]) == _no("not_editable")
    assert _edit([2, 3, 4], remove=[3], sets=[(4, 2)]) == _no("not_editable")


def test_each_weapon_set_is_checked_with_the_main_tree():
    # set 2's node 4 reaches the tree only through set 1's node 3: already unconnected, so it
    # stays; the main node 5 behind it is unconnected too and is not dropped by this edit
    assert _edit([2, 3, 4, 5], remove=[5], sets=[(3, 1), (4, 2)]) == EditCheck(True, removed=(5,))
    assert _edit([2, 3, 4], remove=[2], sets=[(3, 1), (4, 1)]) == _no("not_editable")


def test_a_new_node_never_hangs_off_an_unconnected_one():
    assert _edit([4], add=[5]) == EditCheck(True, added=(2, 3, 5))


def test_ascendancy_limit_is_eight_and_the_start_is_free():
    have = [100, *ASC[:7]]
    assert _edit(have, add=[ASC[7]]) == EditCheck(True, added=(ASC[7],))
    assert _edit(have, add=[ASC[8]]) == _no("asc_limit")
    over = [*ASC]  # already over: removing is still allowed
    assert _edit(over, remove=[ASC[-1]]) == EditCheck(True, removed=(ASC[-1],))
    assert _edit(over, add=[2]) == EditCheck(True, added=(2,))


def test_chosen_options_do_not_count_towards_the_limit():
    graph = _graph()
    for i in ASC[:2]:
        graph.nodes[i].update(choice=1, free=1)
    have = [100, *ASC[:9], 424242]  # 7 paid, and an id the layout doesn't have
    assert check_edit(graph, have, [ASC[9]], [], "Witch", "Lich") == EditCheck(True, (ASC[9],))
    for i in ASC[:2]:
        del graph.nodes[i]["free"]  # a choice node that is not an option is paid for
    assert check_edit(graph, have, [ASC[9]], [], "Witch", "Lich") == _no("asc_limit")
