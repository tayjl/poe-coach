"""What to take next: the guide's missing nodes as runs from my tree. Pure, no Qt, no database."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass

from poecoach.tree.graph import TreeGraph, costs_point, is_start

_TARGETS = ("Notable", "Keystone", "Socket")
MAX_RANKED = 3  # runs put in order by gain: as many as the Tree page shows
MAX_CHOICES = 12  # targets weighed for each, the nearest ones

# What taking these nodes would add to the build, as a score; None = can't tell.
Gain = Callable[[tuple[int, ...]], float | None]


@dataclass(frozen=True)
class Run:
    nodes: tuple[int, ...]  # in walking order; the last one is the target
    from_level: int | None = None  # the highest guide level among them


@dataclass(frozen=True)
class Advice:
    runs: tuple[Run, ...] = ()
    unreached: int = 0  # guide nodes with no route from my tree
    ranked: bool = False  # the first runs are in order of gain per point


def next_runs(
    graph: TreeGraph,
    have: Collection[int],
    want: Mapping[int, int | None],
    level: int | None,
    class_: str | None,
    ascendancy: str | None,
    gain: Gain | None = None,
) -> Advice:
    """`want` is the guide: node id -> the level it is meant from (None: no level). Walks only
    through missing guide nodes to the nearest notable, keystone or jewel socket, takes that
    run and repeats; runs of leftover small nodes come last. Nodes above `level` are held
    back. A held node joined to no root (a jewel keeps it) starts no route, as in PoB; a
    route from the tree may run through it. Where the guide gives no order of its own, `gain`
    picks the first few passive runs instead: the most per point among the nearest."""
    roots = graph.roots(class_, ascendancy)
    held = set(have) | roots
    owned = roots | graph.connected(held, class_, ascendancy)
    loose = held - owned
    # another class's or ascendancy's start is never something to take
    missing = {n for n in set(want) - held if n not in graph.nodes or not is_start(graph.nodes[n])}
    # before holding any back: a node that only has to wait is not one without a route
    reachable = {n for n, _ in walk(graph, owned, missing | loose, ascendancy)}
    pending = {
        n for n in reachable & missing if level is None or want[n] is None or want[n] <= level
    }
    runs: list[Run] = []
    if len({want[n] for n in pending if not graph.asc(n)}) > 1:
        gain = None  # its levels say what comes first
    ranked: list[tuple[int, ...]] = []  # the paths picked by gain

    def path_to(end: int, prev: Mapping[int, int]) -> list[int]:
        path = [end]
        while (parent := prev[path[-1]]) in prev:
            path.append(parent)
        return path[::-1]

    while pending:
        prev: dict[int, int] = {}
        end = None
        ends: list[int] = []
        choosing = gain is not None and len(ranked) < MAX_RANKED
        for node, parent in walk(graph, owned, pending | loose, ascendancy):
            prev[node] = parent
            if node not in pending:
                continue  # already held
            end = node
            if graph.nodes[node]["type"] in _TARGETS:
                ends.append(node)
                # ascendancy points are others: such a run keeps its turn
                if not choosing or graph.asc(ends[0]) or len(ends) == MAX_CHOICES:
                    break  # otherwise `end` stays the farthest leftover
        if end is None:
            break  # what is left lies behind a held-back node
        path = path_to(ends[0] if ends else end, prev)
        if choosing and ends and not graph.asc(ends[0]):
            taken = tuple(n for run in ranked for n in run)
            routes = [
                tuple(n for n in path_to(e, prev) if n in pending) for e in ends if not graph.asc(e)
            ]
            best = _most_per_point(graph, taken, routes, gain)
            if best is None:
                gain = None  # the nearest first, as without it
            else:
                ranked.append(best)
                path = list(best)
        # what the run now joins to the tree starts routes too
        owned |= roots | graph.connected(held.union(owned, path), class_, ascendancy)
        loose -= owned
        path = [n for n in path if n in pending]
        pending.difference_update(path)
        while path:  # past a nearer target there are two runs
            stop = next(
                (i for i, n in enumerate(path, 1) if graph.nodes[n]["type"] in _TARGETS), len(path)
            )
            run, path = path[:stop], path[stop:]
            levels = [lv for n in run if (lv := want[n]) is not None]
            runs.append(Run(tuple(run), max(levels, default=None)))
    return Advice(tuple(runs), len(missing - reachable), bool(ranked))


def _most_per_point(
    graph: TreeGraph, taken: tuple[int, ...], routes: list[tuple[int, ...]], gain: Gain
) -> tuple[int, ...] | None:
    """The route that adds most per point on top of `taken`; the nearest of equals. None when
    none adds anything. One that can't be weighed (it stops the main skill, say) is passed over."""
    before = gain(taken)
    if before is None:
        return None
    best, most = None, 0.0
    for route in routes:
        after = gain((*taken, *route))
        points = sum(costs_point(graph.nodes[n]) for n in route)
        if after is not None and (each := (after - before) / max(points, 1)) > most + 1e-9:
            best, most = route, each
    return best


def walk(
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
