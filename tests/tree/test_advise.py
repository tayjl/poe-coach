"""The 'Next' rule on a hand-made tree."""

from synthetic_tree import make_layout

from poecoach.tree.advise import Advice, Run, next_runs
from poecoach.tree.graph import TreeGraph
from poecoach.tree.layout import TreeLayout

# 1(start) - 2 - 3 - 4N - 5 - 6K       2 - 7 - 8      9S - 1      10 (island)
# 20(asc start) - 21 - 22N
_TYPES = {1: "ClassStart", 4: "Notable", 6: "Keystone", 9: "Socket", 20: "AscendClassStart"}
_EDGES = ((1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (2, 7), (7, 8), (1, 9), (20, 21), (21, 22))


def _graph():
    nodes = {
        i: {"id": i, "type": _TYPES.get(i, "Notable" if i == 22 else "Normal")}
        for i in (*range(1, 11), 20, 21, 22)
    }
    nodes[1]["classStart"] = ["Witch"]
    nodes[20]["ascStart"] = 1
    for i in (20, 21, 22):
        nodes[i]["asc"] = "Lich"
    edges = tuple((a, b, 0) for a, b in _EDGES)
    return TreeGraph(TreeLayout("test", "1_0", (0, 0, 1, 1), {}, nodes, edges))


def _next(want, have=(), level=None, asc="Lich"):
    if not isinstance(want, dict):
        want = dict.fromkeys(want)
    return next_runs(_graph(), have, want, level, "Witch", asc)


def test_nearest_targets_first_then_leftover_small_nodes():
    got = _next([8, 7, 6, 5, 4, 3, 2, 9])
    assert [r.nodes for r in got.runs] == [(9,), (2, 3, 4), (5, 6), (7, 8)]
    assert got.unreached == 0


def test_the_order_does_not_depend_on_the_input_order():
    want = [2, 3, 4, 5, 6, 7, 8, 9, 21, 22]
    assert _next(want, have=[3, 2]) == _next(want[::-1], have=[2, 3])


def test_no_run_passes_an_unowned_node_outside_the_guide():
    have, want = {2}, {4, 6, 8, 9, 22}  # 3, 5, 7 and 21 are not in the guide
    got = _next(want, have=have)
    assert [r.nodes for r in got.runs] == [(9,)]
    assert got.unreached == 4
    assert all(n in want for r in got.runs for n in r.nodes)


def test_guide_nodes_above_the_level_are_held_back_not_unreached():
    want = {2: 2, 3: 10, 4: 40, 5: 3, 9: None}
    got = _next(want, level=10)
    assert got == Advice((Run((9,)), Run((2, 3), 10)), 0)  # 5 waits behind 4
    assert _next(want, level=None).runs[1] == Run((2, 3, 4), 40)


def test_ascendancy_runs_need_their_ascendancy():
    assert _next([21, 22]).runs == (Run((21, 22)),)
    assert _next([21, 22], asc=None) == Advice((), 2)


def test_unknown_and_island_nodes_are_counted_and_starts_are_free():
    assert _next([1, 20, 10, 424242, 2]) == Advice((Run((2,)),), 2)


def test_nothing_to_do():
    assert _next([]) == Advice()
    assert _next([2], have=[2]) == Advice()


def test_runs_on_the_shared_synthetic_tree():
    graph = TreeGraph(make_layout())
    got = next_runs(graph, [], dict.fromkeys([2, 3, 1000]), None, "Witch", None)
    assert [r.nodes for r in got.runs] == [(2, 1000), (3,)]


def test_other_starts_are_not_guide_nodes():
    graph = TreeGraph(make_layout())
    advice = next_runs(graph, (), {5000: None, 3000: None}, None, "Witch", "Lich")
    assert advice == Advice()


# 5 is held but joined to nothing, as a jewel lets PoB keep it
def test_no_route_starts_at_an_unconnected_node():
    assert _next([6], have=[5]) == Advice((), 1)


def test_an_unconnected_node_is_reached_from_the_tree_and_never_listed():
    got = _next([2, 3, 4, 5, 6], have=[5])
    assert got == Advice((Run((2, 3, 4)), Run((6,))), 0)


def test_a_route_runs_through_a_held_unconnected_node():
    assert _next([2, 4], have=[3]) == Advice((Run((2, 4)),), 0)
