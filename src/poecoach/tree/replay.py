"""Client.txt passive replay: which character an allocation belongs to, and what it adds up to.

Fed the stored log events in order (`feed`), one at a time, so a live poll costs one call per
new event and a start-up fold one pass; nothing re-reads the log. State is small: per character
an ordered set of string ids, a level and two counters. String ids are resolved against the
layout only when asked (`resolve`), so a replay can run before the layout file exists.

Attribution (the log never names the character on an allocation): an allocation belongs to the
character of the last own signal (a level line, `has been slain`, own chat). `LOG FILE OPENING`
clears it, and changes before the next signal wait for that signal. They are its character's when
they refund what it has; until then `resolve` counts them for whoever they fit. Otherwise they are
dropped and counted in `unmatched`. Every other character they could be of says so (`unclear`,
`lost`): the player may have switched before the signal. The caller feeds only own signals (the
Tailer filters by roster plus known characters).

Points with no character make every log incomplete: they could be anyone's.

A level line lower than the one before means the name was reused: nodes and points start over.
Telling that from an older log read later needs the line's time (`feed(..., ts=)`); without it
the highest level stands and nothing is cleared. With it, an event already fed (a copied log)
is ignored, and so is one from a day before the character's newest level line. A points line
repeated straight after itself may be a second grant in the same second (times are to the
second), so the log is then incomplete.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from poecoach.tree.budget import Budget, budget
from poecoach.tree.graph import costs_point, is_start
from poecoach.tree.layout import TreeLayout

_SIGNALS = ("level", "death", "own_chat")
_KINDS = (*_SIGNALS, "log_opened", "passive_alloc", "passive_unalloc", "points")
_Change = tuple[str, str, str | None]  # kind, string id, ts


@dataclass
class _Char:
    nodes: dict[str, None] = field(default_factory=dict)  # string ids, in allocation order
    level: int | None = None
    complete: bool = False  # the log follows this character from its first level line
    points: int = 0
    ws_points: int = 0
    day: str = ""  # of the newest level line
    changes: int = 0  # how often its passives changed
    refunds: list[str] = field(default_factory=list)  # every one, also of what it took again
    # Of changes that may be another character's: what it may have taken, and what of `nodes` it
    # may have refunded. Until the log shows for certain.
    unclear: set[str] = field(default_factory=set)
    lost: set[str] = field(default_factory=set)

    def older(self, ts: str | None) -> bool:
        """From a day before the newest level line: an older log, read later."""
        return ts is not None and ts[:10] < self.day

    def level_line(self, payload: Mapping[str, Any], ts: str | None) -> None:
        level = payload["level"]
        if ts is None:
            if self.level is None:
                self.complete = level == 2
            self.level = max(self.level or 0, level)
            return
        if self.older(ts):  # no drop (as in _store_event)
            return
        remade = self.level is not None and level < self.level
        if remade:
            self.changes += 1
            self.nodes.clear()
            self.refunds.clear()
            self.unclear.clear()
            self.lost.clear()
            self.points = self.ws_points = 0
        if remade or self.level is None:
            self.complete = level == 2  # the first level a character can log
        self.day, self.level = ts[:10], level

    def change(self, kind: str, sid: str) -> None:
        self.nodes.pop(sid, None)  # a re-allocation moves to the end
        self.unclear.discard(sid)
        self.lost.discard(sid)
        if kind == "passive_alloc":
            self.nodes[sid] = None
        else:
            self.refunds.append(sid)

    def started_late(self) -> None:
        """The log lacks some of its points after all."""
        self.changes += self.complete  # the passives are judged differently from now on
        self.complete = False

    def take(self, loose: list[_Change]) -> bool:
        """The changes before a signal that names this one: its own if they fit, else a doubt."""
        loose = [c for c in loose if not self.older(c[2])]
        if self._fits(loose):
            for kind, sid, _ in loose:
                self.change(kind, sid)
            return True
        if not self.complete:  # refunds of what it took before the log started
            gone = [sid for kind, sid, _ in loose if kind == "passive_unalloc"]
            self.refunds += [sid for sid in gone if sid not in self.nodes]
        self.doubt(loose)
        return False

    def doubt(self, loose: list[_Change]) -> None:
        """Changes that may have been its own, before a switch to the one the signal names."""
        for kind, sid, ts in loose:
            if self.older(ts):
                continue
            into = self.lost if sid in self.nodes else self.unclear
            if (kind == "passive_alloc") is (into is self.unclear):
                into.add(sid)
            else:  # back to what the log shows
                into.discard(sid)

    def _fits(self, loose: list[_Change]) -> bool:
        """Only a refund of what it has can tell."""
        held, told = set(self.nodes), False
        whole = self.complete and not self.unclear and not self.lost
        for kind, sid, _ in loose:
            if whole and (sid in held) is (kind == "passive_alloc"):
                return False
            if kind == "passive_alloc":
                held.add(sid)
            else:
                told = told or sid in self.nodes
                held.discard(sid)
        return told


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
    points: int = 0  # `Passive Skill Points` the log showed
    ws_points: int = 0
    complete: bool = False  # False: the log started late, so the points undercount
    refunds: tuple[int, ...] = ()  # every passive refunded, also when taken again later
    unclear: tuple[int, ...] = ()  # maybe taken too: the log didn't say by whom
    lost: int = 0  # how many of `nodes` may have been refunded: likewise


def sid_index(layout: TreeLayout) -> dict[str, int]:
    """string id -> node id."""
    return {n["sid"]: i for i, n in layout.nodes.items() if n.get("sid")}


class Replay:
    def __init__(self) -> None:
        self._chars: dict[str, _Char] = {}
        self._current: str | None = None
        self._seen: set[tuple[Any, ...]] = set()  # events already fed, to skip repeats
        self._last: tuple[Any, ...] | None = None  # the event fed just before
        self._loose: list[list[_Change]] = []  # nobody's so far, per start of the game
        self._loose_seen = 0  # ever
        self.unmatched = 0

    @property
    def current(self) -> str | None:
        """The character the next allocation would be attributed to."""
        return self._current

    @property
    def characters(self) -> tuple[str, ...]:
        return tuple(self._chars)

    def changes(self, character: str) -> int:
        """Goes up whenever `character`'s passives change, or how much of them is known."""
        char = self._chars.get(character)
        return char.changes + self._loose_seen if char else 0

    def feed(self, kind: str, payload: Mapping[str, Any], ts: str | None = None) -> None:
        """One stored log event (`log_events.kind`, its payload and `ts`); other kinds are
        ignored."""
        if kind not in _KINDS:
            return
        if ts is not None:
            line = (ts, kind, *sorted(payload.items()))
            twice, self._last = line == self._last, line
            if line in self._seen:
                # A copied log repeats a run of lines; two grants sit next to each other.
                char = self._chars.get(self._current) if self._current else None
                if twice and kind == "points" and char and not char.older(ts):
                    char.started_late()
                return
            self._seen.add(line)
        if kind in _SIGNALS:
            name = payload["character"]
            self._settle(self._chars.get(name))
            char = self._chars.setdefault(name, _Char())
            self._current = name
            if kind == "level":
                char.level_line(payload, ts)
        elif kind == "log_opened":
            self._current = None
            if self._loose and self._loose[-1]:
                self._loose.append([])
        else:
            char = self._chars.get(self._current) if self._current else None
            if char is None:
                if kind != "points":
                    self.unmatched += 1
                    self._loose_seen += 1
                    if not self._loose:
                        self._loose.append([])
                    self._loose[-1].append((kind, payload["id"], ts))
                    return
                for other in self._chars.values():
                    if not other.older(ts):
                        other.started_late()
            elif char.older(ts):
                return
            elif kind == "points":
                if payload["weapon_set"]:
                    char.ws_points += payload["points"]
                else:
                    char.points += payload["points"]
            else:
                char.changes += 1
                char.change(kind, payload["id"])

    def _settle(self, named: _Char | None) -> None:
        """A signal names `named` (None = a new one): whose were the changes before it?"""
        for loose in self._loose:
            if named is not None and named.take(loose):
                self.unmatched -= len(loose)
            for char in self._chars.values():
                if char is not named:
                    char.doubt(loose)
        # until now `resolve` gave them to whoever it was asked about
        self._loose_seen += len(self._loose)
        self._loose = []

    def resolve(
        self, character: str, layout: TreeLayout, index: Mapping[str, int] | None = None
    ) -> ReplayedTree | None:
        """`character`'s replayed tree against `layout`, or None if the log never named them.
        `index` is `sid_index(layout)`, passed in by a caller that resolves often."""
        char = self._chars.get(character)
        if char is None:
            return None
        if self._loose:
            char = copy.deepcopy(char)
            for loose in self._loose:
                char.take(loose)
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
            if is_start(n):
                continue  # free: never costs a point
            (asc if n.get("asc") else regular).append(i)
            if n.get("attr"):
                attrs.append(i)
        asc_used = sum(1 for i in asc if costs_point(layout.nodes[i]))
        b = budget(char.level, char.points, char.ws_points, len(regular), asc_used)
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
            points=char.points,
            ws_points=char.ws_points,
            complete=char.complete,
            refunds=tuple(index[s] for s in char.refunds if s in index),
            unclear=tuple(index[s] for s in sorted(char.unclear) if s in index),
            lost=len(char.lost),
        )
