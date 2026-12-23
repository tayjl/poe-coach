"""The character as far as the app knows it without a PoB build: the passives Client.txt shows and
the guide's for what the log missed, the player's gems or the guide's. Pure, no Qt, no engine.

Whatever is not known from the game itself is counted in `Assumed`, so an answer can say so. A
guide says what a character should have, not what it has: it only ever fills points the character
must have spent, and never when the log is complete.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from poecoach.core.skillspage import current_skills
from poecoach.core.treepage import CLASS_IDS, guide_passives
from poecoach.guide.lines import gem_name
from poecoach.guide.stages import Stage
from poecoach.ingest.pobxml import PobGem, SpecData
from poecoach.tree.advise import next_runs, walk
from poecoach.tree.budget import ASC_MAX, points_by_level, shared_weapon_set_points
from poecoach.tree.graph import TreeGraph, costs_point
from poecoach.tree.layout import TreeLayout
from poecoach.tree.replay import ReplayedTree, sid_index

ATTRIBUTES = ("str", "dex", "int")
# The character level each skill gem level asks for (PoB's Data/Skills; the same for every gem)
_GEM_LEVELS = (0, 3, 6, 10, 14, 18, 22, 26, 31, 36, 41, 46, 52, 58, 64, 66, 72, 78, 84, 90)
_ASC_START = re.compile(r"Ascendancy([A-Za-z]+\d+[a-z]?)Start")
# What a class's own part of the tree asks for: the first guess for an Attribute passive
_CLASS_ATTRIBUTES = {
    "Warrior": ("str",),
    "Ranger": ("dex",),
    "Huntress": ("dex",),
    "Witch": ("int",),
    "Sorceress": ("int",),
    "Duelist": ("str", "dex"),
    "Mercenary": ("str", "dex"),
    "Shadow": ("dex", "int"),
    "Monk": ("dex", "int"),
    "Druid": ("str", "int"),
}


@dataclass(frozen=True)
class Assumed:
    """What the numbers rest on that nobody has seen in the game."""

    passives: int = 0  # taken from the guide: the log started too late to show them
    unplaced: int = 0  # points spent on passives neither the log nor the guide can name
    attributes: int = 0  # Attribute passives whose choice is a guess
    gems: bool = False  # the guide's, not the player's

    def __bool__(self) -> bool:
        return bool(self.passives or self.unplaced or self.attributes or self.gems)


@dataclass(frozen=True)
class OwnBuild:
    level: int
    spec: SpecData
    skills: tuple[tuple[PobGem, ...], ...]
    assumed: Assumed
    logged: SpecData | None = None  # without the guide's passives, when there are any; maybe bare

    @property
    def too_little(self) -> bool:
        """So many passives are unknown that the numbers would be another character's."""
        return self.assumed.unplaced > max(5, points_by_level(self.level) // 7)


@dataclass(frozen=True)
class OwnGems:
    """What the player can correct: a group per skill, the skill first, then its supports."""

    groups: tuple[tuple[PobGem, ...], ...]
    mine: bool  # False = nobody confirmed them: the guide's, and what was copied
    top: int = 1  # the level of a gem without one: as high as the character can use


def gem_level(level: int) -> int:
    """The highest level a skill gem can have on a character of `level`."""
    return max(sum(1 for need in _GEM_LEVELS if need <= level), 1)


def guide_gems(stage: Stage | None, level: int) -> tuple[tuple[PobGem, ...], ...]:
    """The guide's skills for now, each with its supports, at the level the character can use."""
    return tuple(
        (
            PobGem(gem_name(s.id), s.id, gem_level(level), True, 0),
            *(PobGem(gem_name(x), x, 1, True, 0) for x in s.supports),
        )
        for s in current_skills(stage, level)
    )


def gems_now(
    stage: Stage | None, level: int, held: Sequence[Sequence[PobGem]], confirmed: bool
) -> tuple[tuple[PobGem, ...], ...]:
    """The gems the player confirmed, or the guide's for now with the copied ones (`held`) in
    their place."""
    if confirmed:
        return tuple(map(tuple, held))
    # no level: as high as the character can use, also after the next level-up
    out = [(dataclasses.replace(g[0], level=None), *g[1:]) for g in guide_gems(stage, level)]
    at = {g[0].name.lower(): i for i, g in enumerate(out)}
    for gem, *_ in held:
        if (i := at.get(gem.name.lower())) is None:
            out.append((gem,))
        else:
            out[i] = (dataclasses.replace(gem, gem_id=out[i][0].gem_id), *out[i][1:])
    return tuple(out)


def own_build(
    layout: TreeLayout,
    graph: TreeGraph,
    *,
    class_: str | None,
    ascendancy: str | None,
    level: int | None,
    replayed: ReplayedTree | None,
    stage: Stage | None,
    skills: Sequence[Sequence[PobGem]] = (),
    confirmed: bool = False,
    attributes: Mapping[str, int] | None = None,
) -> OwnBuild | None:
    """None without a level, a class or a single passive: PoB would load another character.
    `skills` are the player's gems, all of them when `confirmed`, else the guide's stand in for
    those that weren't copied; `attributes` how many Attribute passives give which (str | dex |
    int): the log doesn't say which one gives what, and the totals are the same either way."""
    class_id = next((n for n, name in CLASS_IDS.items() if name == class_), None)
    if level is None or class_id is None or not graph.roots(class_, None):
        return None
    logged = {n for n in (replayed.nodes if replayed else ()) if n in graph.nodes}
    whole = replayed is not None and replayed.complete
    # taken by nobody the log names; what it can't be joined to was another character's
    unclear = {n: None for n in (replayed.unclear if replayed else ()) if n in graph.nodes}
    refunded = (set(replayed.refunds) if replayed else set()) - logged - unclear.keys()
    # taken, and not in this tree: the game was patched before the engine was
    unknown = len(replayed.unknown) if replayed else 0
    guide, _, sets = guide_passives(stage, layout, sid_index(layout))
    guide = {n: from_ for n, from_ in guide.items() if n not in refunded and not whole} | unclear
    held, unplaced, joined = logged, 0, logged
    if not whole or unclear:
        joined = _joined(graph, logged, guide, refunded, class_, ascendancy)
        points = points_by_level(level)
        if whole:  # it shows the quests' points too, so this is not an estimate
            points = max(points, replayed.budget.points_total or 0)
        points -= unknown
        held, over = _filled(graph, joined, guide, sets, level, points, class_, ascendancy)
        unplaced = 0 if whole else over  # a whole log shows what isn't spent
    unplaced += unknown + (replayed.lost if replayed else 0)
    # PoB drops what no route joins to the start, and its numbers would then lack it unsaid
    nodes = graph.connected(held, class_, ascendancy)
    unplaced += sum(1 for n in held - nodes if costs_point(graph.nodes[n]))
    if not nodes:
        return None

    choices = sum(1 for n in nodes if graph.nodes[n].get("attr"))
    known = _mixed(attributes or {})
    if len(known) > choices:  # some were refunded, and nobody knows which
        known = []

    def spec(own: set[int]) -> SpecData:
        chosen = _attributes(graph, own, class_, known)
        by_set = {s: tuple(sorted(n for n in own if sets.get(n) == s)) for s in (1, 2)}
        return SpecData(
            class_internal_id=class_id,
            ascendancy_internal_id=_ascendancy_id(graph, ascendancy),
            tree_version=layout.tree_version,
            nodes=tuple(sorted(own | graph.roots(class_, ascendancy))),
            weapon_sets={s: ns for s, ns in by_set.items() if ns},
            attributes={
                a: tuple(sorted(n for n, v in chosen.items() if v == a)) for a in ATTRIBUTES
            },
        )

    added = sum(1 for n in nodes - logged if costs_point(graph.nodes[n]))
    seen = graph.connected(joined, class_, ascendancy)
    return OwnBuild(
        level=level,
        spec=spec(nodes),
        skills=levelled(gems_now(stage, level, skills, confirmed), level),
        assumed=Assumed(added, unplaced, choices - len(known), not confirmed),
        logged=spec(seen) if nodes != seen else None,
    )


def _joined(
    graph: TreeGraph,
    logged: set[int],
    guide: Mapping[int, int | None],
    refunded: set[int],
    class_: str,
    ascendancy: str | None,
) -> set[int]:
    """`logged` and the passives on the way to it, which the character must have: a log that
    started late lacks the first ones, and PoB drops all that hangs on them. Along the guide
    where that leads there, else the shortest way."""
    held, roots = set(logged), graph.roots(class_, ascendancy)
    for allowed in (held | set(guide), set(graph.nodes) - refunded):
        while True:
            owned = roots | graph.connected(held, class_, ascendancy)
            loose, prev = held - owned, {}
            for node, parent in walk(graph, owned, allowed, ascendancy):
                prev[node] = parent
                if node in loose:
                    break
            else:
                break  # the rest can't be reached this way
            while node in prev:
                held.add(node)
                node = prev[node]
    return held


def _filled(
    graph: TreeGraph,
    logged: set[int],
    guide: Mapping[int, int | None],
    sets: Mapping[int, int],
    level: int,
    points: int,
    class_: str,
    ascendancy: str | None,
) -> tuple[set[int], int]:
    """(`logged` and the guide's passives next to it, up to `points`; how many are left over)."""
    held = set(logged)

    def left(nodes: set[int], asc: bool) -> int:
        """Points not spent on `nodes`, below 0 for more than there are."""
        paid = [n for n in nodes if costs_point(graph.nodes[n]) and bool(graph.asc(n)) is asc]
        if asc:
            return ASC_MAX - len(paid)
        shared = shared_weapon_set_points([sum(sets.get(n) == s for n in paid) for s in (1, 2)])
        return points - (len(paid) - shared)

    for run in next_runs(graph, held, guide, level, class_, ascendancy).runs:
        for n in run.nodes:
            if left(held | {n}, bool(graph.asc(n))) < 0:
                break
            held.add(n)
    return held, max(left(held, False), 0)


def levelled(groups: Sequence[Sequence[PobGem]], level: int) -> tuple[tuple[PobGem, ...], ...]:
    """A gem without a level is as high as the character can use."""
    top = gem_level(level)
    return tuple(
        tuple(g if g.level else dataclasses.replace(g, level=top) for g in group)
        for group in groups
        if group and group[0].enabled
    )


def _mixed(counts: Mapping[str, int]) -> list[str]:
    """The choices behind `counts`, evenly mixed, so that any first part of them is a fair one."""
    at = [((i + 0.5) / n, a) for a in ATTRIBUTES if (n := counts.get(a, 0)) for i in range(n)]
    return [a for _, a in sorted(at)]


def _attributes(
    graph: TreeGraph, nodes: Collection[int], class_: str, known: Sequence[str]
) -> dict[int, str]:
    """Attribute passive -> its choice: the known ones, then the class's own, evenly."""
    usual = _CLASS_ATTRIBUTES.get(class_, ATTRIBUTES)
    out = {}
    for i, n in enumerate(sorted(n for n in nodes if graph.nodes[n].get("attr"))):
        out[n] = known[i] if i < len(known) else usual[(i - len(known)) % len(usual)]
    return out


def _ascendancy_id(graph: TreeGraph, ascendancy: str | None) -> str:
    """'Lich' -> 'Witch3', from the name of its start node; "" when not ascended."""
    for n in graph.roots(None, ascendancy):
        if m := _ASC_START.match(graph.nodes[n].get("sid") or ""):
            return m[1]
    return ""


def without_guess(build: OwnBuild) -> OwnBuild:
    """The same character with only the passives the log shows."""
    if build.logged is None:
        return build
    return dataclasses.replace(build, spec=build.logged)
