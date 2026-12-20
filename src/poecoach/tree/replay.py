"""Client.txt passive replay: which character an allocation belongs to, and what it adds up to.

Fed the stored log events in order (`feed`), one at a time, so a live poll costs one call per
new event and a start-up fold one pass; nothing re-reads the log. State is small: per character
an ordered set of string ids, a level and two counters. String ids are resolved against the
layout only when asked (`resolve`), so a replay can run before the layout file exists.

Attribution (the log never names the character on an allocation): an allocation belongs to the
character of the last own signal (a level line, `has been slain`, own chat). `LOG FILE OPENING`
clears it, and allocations before the next signal are dropped and counted in `unmatched`. The
caller feeds only own signals (the Tailer filters by roster plus known characters).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from poecoach.tree.budget import Budget, budget
from poecoach.tree.layout import TreeLayout

_SIGNALS = ("level", "death", "own_chat")


@dataclass
class _Char:
    nodes: dict[str, None] = field(default_factory=dict)  # string ids, in allocation order
    level: int | None = None
    points: int = 0
    ws_points: int = 0


@dataclass(frozen=True)
class ReplayedTree:
    """What the log says one character has allocated."""

    character: str
    nodes: tuple[int, ...]  # every resolved node, in allocation order
    regular: tuple[int, ...]  # main-tree nodes (no class start, no ascendancy)
    ascendancy: tuple[int, ...]
    pool_nodes: tuple[int, ...]  # the last regular nodes the weapon-set pool pays for
    attribute_nodes: tuple[int, ...]  # free Attribute nodes: the log never says which attribute
    unknown: tuple[str, ...]  # string ids the layout doesn't have
    budget: Budget
    level: int | None
    log_unmatched: int  # log-wide: allocations dropped for want of a character


def sid_index(layout: TreeLayout) -> dict[str, int]:
    """string id -> node id."""
    return {n["sid"]: i for i, n in layout.nodes.items() if n.get("sid")}


class Replay:
    def __init__(self) -> None:
        self._chars: dict[str, _Char] = {}
        self._current: str | None = None
        self.unmatched = 0

    @property
    def current(self) -> str | None:
        """The character the next allocation would be attributed to."""
        return self._current

    @property
    def characters(self) -> tuple[str, ...]:
        return tuple(self._chars)

    def feed(self, kind: str, payload: Mapping[str, Any]) -> None:
        """One stored log event (`log_events.kind` and its payload); other kinds are ignored."""
        if kind in _SIGNALS:
            name = payload["character"]
            char = self._chars.setdefault(name, _Char())
            self._current = name
            if kind == "level":
                char.level = max(char.level or 0, payload["level"])
        elif kind == "log_opened":
            self._current = None
        elif kind in ("passive_alloc", "passive_unalloc", "points"):
            char = self._chars.get(self._current) if self._current else None
            if char is None:
                if kind != "points":
                    self.unmatched += 1
            elif kind == "points":
                if payload["weapon_set"]:
                    char.ws_points += payload["points"]
                else:
                    char.points += payload["points"]
            elif kind == "passive_alloc":
                char.nodes.pop(payload["id"], None)  # a re-allocation moves to the end
                char.nodes[payload["id"]] = None
            else:
                char.nodes.pop(payload["id"], None)

    def resolve(
        self, character: str, layout: TreeLayout, index: Mapping[str, int] | None = None
    ) -> ReplayedTree | None:
        """`character`'s replayed tree against `layout`, or None if the log never named them.
        `index` is `sid_index(layout)`, passed in by a caller that resolves often."""
        char = self._chars.get(character)
        if char is None:
            return None
        index = index if index is not None else sid_index(layout)
        nodes: list[int] = []
        unknown: list[str] = []
        for sid in char.nodes:
            if sid in index:
                nodes.append(index[sid])
            else:
                unknown.append(sid)
        regular: list[int] = []
        asc: list[int] = []
        attrs: list[int] = []
        for i in nodes:
            n = layout.nodes[i]
            if n["type"] == "ClassStart" or n.get("ascStart"):
                continue  # free: never costs a point
            (asc if n.get("asc") else regular).append(i)
            if n.get("attr"):
                attrs.append(i)
        b = budget(char.level, char.points, char.ws_points, len(regular), len(asc))
        return ReplayedTree(
            character=character,
            nodes=tuple(nodes),
            regular=tuple(regular),
            ascendancy=tuple(asc),
            pool_nodes=tuple(regular[len(regular) - b.pool_used :]) if b.pool_used else (),
            attribute_nodes=tuple(attrs),
            unknown=tuple(unknown),
            budget=b,
            level=char.level,
            log_unmatched=self.unmatched,
        )
