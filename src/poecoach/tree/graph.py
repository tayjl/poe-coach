"""Passive tree pathing: shortest path, orphan removal, ascendancy limits. Pure, no Qt.

Works on the layout file's nodes and edges (art-only nodes are already gone). A class's roots
are its start nodes, an ascendancy's roots are its start nodes; those are allocated for free.
Paths ignore `locked` (unlockConstraint) and `choice` (multiple choice); tree/edit.py refuses to
edit such nodes.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from poecoach.tree.layout import TreeLayout

_CLASS_START = "ClassStart"


def is_start(node: Mapping[str, Any]) -> bool:
    """A class or ascendancy start. PoB saves them in the node list; they cost nothing."""
    return node["type"] == _CLASS_START or bool(node.get("ascStart"))


def costs_point(node: Mapping[str, Any]) -> bool:
    """PoB's CountAllocNodes: starts, chosen ascendancy options and granted nodes (`free`)
    are not paid for."""
    return not (is_start(node) or node.get("free"))


class TreeGraph:
    def __init__(self, layout: TreeLayout) -> None:
        self.nodes = layout.nodes
        adj: dict[int, list[int]] = {i: [] for i in layout.nodes}
        for a, b, _orbit in layout.edges:
            if a in adj and b in adj:
                adj[a].append(b)
                adj[b].append(a)
        self._adj = {i: tuple(sorted(n)) for i, n in adj.items()}  # sorted: a stable path
        self._class_roots: dict[str, set[int]] = {}
        self._asc_roots: dict[str, set[int]] = {}
        for i, n in layout.nodes.items():
            for cls in n.get("classStart") or ():
                self._class_roots.setdefault(cls, set()).add(i)
            if n.get("ascStart") and n.get("asc"):
                self._asc_roots.setdefault(n["asc"], set()).add(i)

    def neighbours(self, node: int) -> tuple[int, ...]:
        return self._adj.get(node, ())

    def roots(self, class_: str | None, ascendancy: str | None) -> frozenset[int]:
        out = set(self._class_roots.get(class_ or "", ()))
        out |= self._asc_roots.get(ascendancy or "", set())
        return frozenset(out)

    def asc(self, node: int) -> str | None:
        return self.nodes[node].get("asc")

    def may_take(self, node: int, ascendancy: str | None) -> bool:
        """Can `node` be allocated by a character of this ascendancy (None = not ascended)?"""
        if is_start(self.nodes[node]):
            return False
        asc = self.asc(node)
        return asc is None or asc == ascendancy

    def path(
        self,
        allocated: Collection[int],
        target: int,
        class_: str | None,
        ascendancy: str | None,
    ) -> list[int] | None:
        """Nodes to allocate to reach `target`, in order from the allocated set outward, the
        target last; the shortest such route (ties: the lowest ids). [] if it is already
        allocated, None if it can't be reached (unknown node, another ascendancy's node, or
        no route). A route stays inside the target's own area: the main tree, or its
        ascendancy."""
        if target not in self.nodes:
            return None
        if target in allocated:
            return []
        if not self.may_take(target, ascendancy):
            return None
        area = self.asc(target)
        starts = {n for n in allocated if n in self.nodes and self.asc(n) == area}
        starts |= {r for r in self.roots(class_, ascendancy) if self.asc(r) == area}
        prev: dict[int, int | None] = dict.fromkeys(sorted(starts))
        queue = deque(prev)
        while queue:
            cur = queue.popleft()
            for nxt in self._adj[cur]:
                if nxt in prev or self.asc(nxt) != area or not self.may_take(nxt, ascendancy):
                    continue
                prev[nxt] = cur
                if nxt == target:
                    out = [nxt]
                    while (p := prev[out[-1]]) is not None and p not in starts:
                        out.append(p)
                    return out[::-1]
                queue.append(nxt)
        return None

    def connected(
        self, allocated: Iterable[int], class_: str | None, ascendancy: str | None
    ) -> set[int]:
        """The allocated nodes still joined to a root of this class and ascendancy."""
        mine = {n for n in allocated if n in self.nodes and self.may_take(n, ascendancy)}
        seen: set[int] = set()
        queue = deque(self.roots(class_, ascendancy))
        reach = set(queue)
        while queue:
            cur = queue.popleft()
            for nxt in self._adj[cur]:
                if nxt in reach or nxt not in mine or self.asc(nxt) != self.asc(cur):
                    continue
                reach.add(nxt)
                seen.add(nxt)
                queue.append(nxt)
        return seen

    def orphans(
        self, allocated: Iterable[int], class_: str | None, ascendancy: str | None
    ) -> set[int]:
        """Allocated nodes that no route of allocated nodes joins to a root. Empty when the
        class has no known start (nothing can be judged)."""
        alloc = {n for n in allocated if n in self.nodes}
        if not self._class_roots.get(class_ or ""):
            return set()
        return alloc - self.connected(alloc, class_, ascendancy)
