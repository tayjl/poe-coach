"""What to take next: the guide's missing nodes as runs from my tree. Pure, no Qt, no database."""

from __future__ import annotations

from collections import deque
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass

from poecoach.tree.graph import TreeGraph, is_start

_TARGETS = ("Notable", "Keystone", "Socket")


@dataclass(frozen=True)
class Run:
    nodes: tuple[int, ...]  # in walking order; the last one is the target
    from_level: int | None = None  # the highest guide level among them


@dataclass(frozen=True)
class Advice:
    runs: tuple[Run, ...] = ()
    unreached: int = 0  # guide nodes with no route from my tree


def next_runs(
    graph: TreeGraph,
    have: Collection[int],
    want: Mapping[int, int | None],
    level: int | None,
    class_: str | None,
    ascendancy: str | None,
) -> Advice:
    """`want` is the guide: node id -> the level it is meant from (None: no level). Walks only
    through missing guide nodes to the nearest notable, keystone or jewel socket, takes that
    run and repeats; runs of leftover small nodes come last. Nodes above `level` are held
    back. A held node joined to no root (a jewel keeps it) starts no route, as in PoB; a
    route from the tree may run through it."""
    roots = graph.roots(class_, ascendancy)
    held = set(have) | roots
    owned = roots | graph.connected(held, class_, ascendancy)
    loose = held - owned
    # another class's or ascendancy's start is never something to take
    missing = {n for n in set(want) - held if n not in graph.nodes or not is_start(graph.nodes[n])}
    # before holding any back: a node that only has to wait is not one without a route
    reachable = {n for n, _ in _walk(graph, owned, missing | loose, ascendancy)}
    pending = {
        n for n in reachable & missing if level is None or want[n] is None or want[n] <= level
    }
    runs: list[Run] = []
    while pending:
        prev: dict[int, int] = {}
        end = None
        for node, parent in _walk(graph, owned, pending | loose, ascendancy):
            prev[node] = parent
            if node not in pending:
                continue  # already held
            end = node
            if graph.nodes[node]["type"] in _TARGETS:
                break  # otherwise `end` stays the farthest leftover
        if end is None:
            break  # what is left lies behind a held-back node
        path = [end]
        while (parent := prev[path[-1]]) in prev:
            path.append(parent)
        # what the run now joins to the tree starts routes too
        owned |= roots | graph.connected(held.union(owned, path), class_, ascendancy)
        loose -= owned
        path = [n for n in path if n in pending]
        pending.difference_update(path)
        levels = [lv for n in path if (lv := want[n]) is not None]
        runs.append(Run(tuple(path[::-1]), max(levels, default=None)))
    return Advice(tuple(runs), len(missing - reachable))


def _walk(
    graph: TreeGraph, owned: set[int], allowed: set[int], ascendancy: str | None
) -> Iterator[tuple[int, int]]:
    """Breadth first from `owned` through `allowed` nodes only, as (node, the one before it).
    Like `TreeGraph.path`, a route stays in its own area (main tree or ascendancy)."""
    queue = deque(sorted(n for n in owned if n in graph.nodes))
    seen = set(queue)
    while queue:
        cur = queue.popleft()
        for nxt in graph.neighbours(cur):
            if (
                nxt in seen
                or nxt not in allowed
                or graph.asc(nxt) != graph.asc(cur)
                or not graph.may_take(nxt, ascendancy)
            ):
                continue
            seen.add(nxt)
            queue.append(nxt)
            yield nxt, cur
