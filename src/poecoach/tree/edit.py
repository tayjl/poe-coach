"""The checks on adding and removing tree nodes. Pure, no Qt, no database.

We check connection ourselves: PoB loads an unconnected node without a word. Weapon-set,
locked and multiple-choice nodes are shown but not edited here.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from poecoach.tree.budget import ASC_MAX
from poecoach.tree.graph import TreeGraph, costs_point, is_start


@dataclass(frozen=True)
class EditCheck:
    ok: bool
    added: tuple[int, ...] = ()  # in walking order
    removed: tuple[int, ...] = ()  # includes nodes cut off by a removal
    code: str | None = None  # "read_only" | "no_route" | "not_editable" | "asc_limit" | "nothing"


def check_edit(
    graph: TreeGraph | None,
    have: Collection[int],
    add: Sequence[int],
    remove: Sequence[int],
    class_: str | None,
    ascendancy: str | None,
    weapon_sets: Iterable[tuple[int, int]] = (),
    read_only: str | None = None,
) -> EditCheck:
    """Apply `remove`, then `add` (each target with the route to it), to `have`, the whole tree
    including its `weapon_sets` (node, 1 | 2). All or nothing. `read_only` is the caller's
    reason the tree can't be edited; no layout or an unknown class is one too."""
    if graph is None or read_only or not graph.roots(class_, None):
        return _refuse("read_only")
    sets = dict(weapon_sets)
    taken = set(have)
    nodes = set(taken)

    drop = nodes & set(remove)
    if drop:
        rest = nodes - drop
        # only what this removal cuts off: an already unconnected node is not ours to drop
        cut = orphans(graph, rest, sets, class_, ascendancy) - orphans(
            graph, nodes, sets, class_, ascendancy
        )
        gone = drop | cut
        if any(n in sets or _fixed(graph, n) for n in gone):
            return _refuse("not_editable")
        nodes -= gone

    order: list[int] = []
    for target in add:
        if target in nodes:
            continue
        main = graph.connected(nodes - sets.keys(), class_, ascendancy)
        path = graph.path(main, target, class_, ascendancy)
        if path is None:
            root = target in graph.roots(class_, ascendancy)
            return _refuse("not_editable" if root else "no_route")
        path = [n for n in path if n not in nodes or n in sets]
        if any(n in sets or _fixed(graph, n) for n in path):
            return _refuse("not_editable")
        nodes.update(path)
        order += path

    added = tuple(n for n in order if n not in taken)
    removed = tuple(sorted(taken - nodes))
    if not added and not removed:
        return _refuse("nothing")
    if any(graph.asc(n) for n in added):
        used = sum(
            1 for n in nodes if n in graph.nodes and graph.asc(n) and costs_point(graph.nodes[n])
        )
        if used > ASC_MAX:
            return _refuse("asc_limit")
    return EditCheck(True, added, removed)


def _refuse(code: str) -> EditCheck:
    return EditCheck(False, code=code)


def _fixed(graph: TreeGraph, node: int) -> bool:
    """A start, locked or multiple-choice node: never added or removed by hand."""
    n = graph.nodes.get(node)
    return n is not None and bool(n.get("locked") or n.get("choice") or is_start(n))


def orphans(
    graph: TreeGraph,
    nodes: set[int],
    sets: dict[int, int],
    class_: str | None,
    ascendancy: str | None,
) -> set[int]:
    """Unconnected nodes: the main tree alone, then each weapon set on top of it."""
    main = nodes - sets.keys()
    out = graph.orphans(main, class_, ascendancy)
    for s in set(sets.values()):
        extra = {n for n in nodes if sets.get(n) == s}
        out |= graph.orphans(main | extra, class_, ascendancy) & extra
    return out
