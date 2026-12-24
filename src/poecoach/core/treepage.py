"""The data of the Tree page: my tree, the guide's, points and what to take next.

Pure: no Qt, no database, no services. Unknown is None or empty with a reason code, never 0.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection
from dataclasses import dataclass

from poecoach.guide.stages import Stage
from poecoach.ingest.pobxml import SpecData, active_spec, parse_root
from poecoach.tree.advise import Advice, Gain, Run, next_runs
from poecoach.tree.budget import ASC_MAX, shared_weapon_set_points
from poecoach.tree.edit import orphans
from poecoach.tree.graph import TreeGraph, costs_point, is_start
from poecoach.tree.layout import TreeLayout
from poecoach.tree.replay import ReplayedTree, sid_index

# PoB's classInternalId (TreeData/1_0/tree.lua)
CLASS_IDS = dict(enumerate(("Witch", "Ranger", "Duelist", "Shadow"), 1)) | dict(
    enumerate(("Warrior", "Sorceress", "Huntress", "Mercenary", "Monk", "Druid"), 6)
)

# jewels and ascendancy nodes that let PoB keep passives with no route from my start
_UNCONNECTED = re.compile(r"without being connected|starting point", re.IGNORECASE)


@dataclass(frozen=True)
class TreeRun:  # one thing to take next, in walking order
    nodes: tuple[int, ...]  # the last one is the target
    target: str  # node name
    from_level: int | None = None
    stage: str | None = None  # label, set only when it belongs to the next stage
    points: int = 0  # passive (or ascendancy) points the run costs
    now: bool = False  # the points left pay for it and every run before it
    ref: str | None = None  # node the direction is from
    direction: str | None = None  # n ne e se s sw w nw, as the layout draws it (y down)


@dataclass(frozen=True)
class TreePage:
    nodes: frozenset[int] = frozenset()
    weapon_sets: tuple[tuple[int, int], ...] = ()  # (node, 1 | 2)
    attributes: tuple[tuple[int, str], ...] = ()  # (node, "str" | "dex" | "int")
    attributes_unset: tuple[int, ...] = ()  # taken, choice unknown
    log_only: tuple[int, ...] = ()  # seen in Client.txt, not in the build
    guide_nodes: frozenset[int] = frozenset()  # this stage
    off_guide: tuple[int, ...] = ()  # taken, not in this stage
    next: tuple[TreeRun, ...] = ()
    unreached: int | None = 0  # guide nodes with no route from my tree; None: tree not known
    ranked: bool = False  # `next` begins with what adds most per point: the guide has no order
    used: int | None = None
    left: int | None = None  # None = see left_reason
    left_reason: str | None = None  # "no_level" | "log_incomplete" | "unknown_node" | "over"
    asc_used: int | None = None  # of budget.ASC_MAX (8)
    source: str = "none"  # "pob" | "log" | "edited" | "none"
    build_at: str | None = None
    can_undo: bool = False
    question: str | None = None  # "pob_changed"
    read_only: str | None = None  # "no_build" | "old_tree" | "no_layout" | "free_nodes"
    dropped: int = 0  # nodes the PoB save lists but PoB doesn't keep
    ascendancy: str | None = None  # the character's
    home: int | None = None  # its class start node; None: no layout or unknown class
    # why `next` is empty, when there are a tree and a guide to compare: "log_incomplete" |
    # "no_class" | "level" | "weapon_set" | "asc_full" | "no_route" | "unknown_node" | "complete"
    next_reason: str | None = None
    next_level: int | None = None  # "level" only: the lowest level at which a pick opens


@dataclass(frozen=True)
class TreeEditResult:
    ok: bool
    added: tuple[int, ...] = ()
    removed: tuple[int, ...] = ()  # includes nodes cut off by a removal
    # "read_only" | "question" | "no_route" | "not_editable" | "asc_limit" | "nothing"
    code: str | None = None


def tree_page(
    layout: TreeLayout | None,
    tree: SpecData | None,
    source: str,
    replayed: ReplayedTree | None,
    stage: Stage | None,
    next_stage: Stage | None,
    level: int | None,
    class_: str | None,
    ascendancy: str | None,
    *,
    log_seen: Collection[int] = (),
    build_at: str | None = None,
    can_undo: bool = False,
    question: str | None = None,
    graph: TreeGraph | None = None,
    xml: str = "",
    gain: Gain | None = None,
) -> TreePage:
    """`tree` is the chosen build tree (PoB's or the edited one; None: no build) and `source`
    says which, "pob" or "edited" (ignored without a tree). `log_seen` is the log's nodes an
    edit already knew about, so a node removed there stays removed. `level`, `class_` and
    `ascendancy` are the character's. `graph` is `TreeGraph(layout)` if the caller has it. `xml`
    is the PoB build the tree came from: its jewels decide whether unconnected nodes are kept."""
    logged = replayed.nodes if replayed else ()
    mine = set()
    if tree:
        mine = {*tree.nodes, *(n for ns in tree.weapon_sets.values() for n in ns)}
    if layout is not None:
        graph = graph or TreeGraph(layout)
    dropped: set[int] = set()
    if tree and source == "pob" and layout is not None:
        dropped = pob_drops(layout, graph, tree, class_, xml)
        mine -= dropped
    nodes = mine | (set(logged) - set(log_seen))
    if tree is None:
        known = replayed is not None and (bool(replayed.nodes) or replayed.complete)
        source = "log" if known else "none"
    # a late log without a build shows some nodes, not the tree: nothing is counted or advised
    partial = source == "log" and not replayed.complete
    # a node the layout lacks can't be counted, nor told apart as regular or ascendancy
    lacking = layout is not None and bool(
        mine - layout.nodes.keys() or (replayed and replayed.unknown)
    )
    if layout is not None:
        nodes &= layout.nodes.keys()

    sets = {n: s for s, ns in sorted(tree.weapon_sets.items()) for n in ns} if tree else {}
    chosen = {n: a for a, ns in tree.attributes.items() for n in ns} if tree else {}
    if layout is None:
        read_only = "no_layout"
    elif tree is None:
        read_only = "no_build"
    elif tree.tree_version != layout.tree_version:
        read_only = "old_tree"
    elif may_keep_unconnected(graph, mine, xml):
        read_only = "free_nodes"
    else:
        read_only = None

    log_only: tuple[int, ...] = ()
    if tree:
        log_only = tuple(
            sorted(n for n in nodes - mine if layout is None or not is_start(layout.nodes[n]))
        )
    page = dict(
        nodes=frozenset(nodes),
        weapon_sets=tuple(sorted((n, s) for n, s in sets.items() if n in nodes)),
        attributes=tuple(sorted((n, a) for n, a in chosen.items() if n in nodes)),
        log_only=log_only,
        source=source,
        build_at=build_at if tree else None,
        can_undo=can_undo,
        question=question,
        read_only=read_only,
        dropped=len(dropped),
        ascendancy=ascendancy,
        home=min(graph.roots(class_, None), default=None) if layout else None,
    )

    # a tree of another version can't be measured against this layout
    usable = layout is not None and read_only != "old_tree"
    used = asc_used = None
    if usable and source != "none" and not partial and not lacking:
        paid = [n for n in nodes if costs_point(layout.nodes[n])]
        regular = [n for n in paid if not layout.nodes[n].get("asc")]
        asc_used = len(paid) - len(regular)
        used = len(regular) - shared_weapon_set_points(
            [sum(1 for n in regular if sets.get(n) == s) for s in (1, 2)]
        )
    left, reason = None, None
    if partial:
        reason = "log_incomplete"
    elif lacking:
        reason = "unknown_node"
    elif level is None:
        reason = "no_level"
    elif replayed is None or not replayed.complete:
        reason = "log_incomplete"
    elif used is not None:
        spare = level - 1 + replayed.points + replayed.ws_points - used
        if spare < 0:
            reason = "over"
        else:
            left = spare
    page.update(used=used, asc_used=asc_used, left=left, left_reason=reason)
    if partial:
        page["unreached"] = None

    if not usable:
        return TreePage(**page)
    page["attributes_unset"] = tuple(
        sorted(n for n in nodes if layout.nodes[n].get("attr") and n not in chosen)
    )

    index = sid_index(layout)
    want, unknown, sets_only = guide_passives(stage, layout, index)
    set_only = sets_only.keys()
    page["guide_nodes"] = frozenset(want)
    if source == "none" or not (want or unknown):
        return TreePage(**page)  # no tree or no guide: nothing to compare
    if want:
        page["off_guide"] = tuple(
            sorted(n for n in nodes - want.keys() if not is_start(layout.nodes[n]))
        )

    if partial:
        return TreePage(**page, next_reason="log_incomplete")

    # a route can't honour a weapon set yet, so those nodes are not advised
    label = None
    done = want.keys() - set_only <= nodes
    set_left = set_only - nodes
    if not unknown and done and next_stage is not None:  # stage complete
        want, unknown, sets_only = guide_passives(next_stage, layout, index)
        set_only = sets_only.keys()
        label = next_stage.label
        set_left |= set_only - nodes
    want = {n: lv for n, lv in want.items() if n not in set_only}
    if not graph.roots(class_, None):  # no route is known, so none can be counted as missing
        page["unreached"] = None
        return TreePage(**page, next_reason="no_class")
    full = asc_used is not None and asc_used >= ASC_MAX

    def picks(lv: int | None, gain: Gain | None = None) -> tuple[Advice, list[Run]]:
        """The advice at `lv` and its runs in the page's order: only the first few are shown,
        so ascendancy picks must not push every passive one out. A route never leaves its
        area, so neither kind can need a run of the other."""
        advice = next_runs(graph, nodes, want, lv, class_, ascendancy, gain)
        passive = [r for r in advice.runs if not graph.asc(r.nodes[0])]
        asc = [] if full else [r for r in advice.runs if graph.asc(r.nodes[0])]
        if not passive:
            return advice, asc
        return advice, passive[:2] + asc[:1] + passive[2:] + asc[1:]

    if gain is not None and log_only:  # the build PoB has lacks them: on both sides, then
        saved = gain

        def gain(new: tuple[int, ...]) -> float | None:
            return saved((*log_only, *new))

    advice, runs = picks(level, gain)
    page["next"] = _tree_runs(graph, runs, nodes, left, label)
    page["ranked"] = advice.ranked
    page["unreached"] = advice.unreached + unknown
    if runs:
        return TreePage(**page)

    missing = want.keys() - nodes
    reason, opens = "complete", None
    if picks(None)[1]:  # there is a route, so the level holds them back
        reason = "level"
        later = {want[n] for n in missing if want[n] is not None and want[n] > level}
        opens = next(lv for lv in sorted(later) if picks(lv)[1])
    elif set_left and not missing:
        reason = "weapon_set"
    elif full and picks(None)[0].runs:  # routes there are, all of them ascendancy ones
        reason = "asc_full"
    elif missing:
        reason = "no_route"
    elif unknown:
        reason = "unknown_node"
    return TreePage(**page, next_reason=reason, next_level=opens)


def _tree_runs(
    graph: TreeGraph,
    runs: list[Run],
    taken: set[int],
    left: int | None,
    label: str | None,
) -> tuple[TreeRun, ...]:
    out = []
    spent = 0
    previous = None  # target of the passive run before
    for r in runs:
        target = r.nodes[-1]
        points = sum(costs_point(graph.nodes[n]) for n in r.nodes)
        now, ref = False, None
        # ascendancy points are not counted, so `left` says nothing about an ascendancy run
        if not graph.asc(r.nodes[0]):
            spent += points
            now = left is not None and spent <= left  # `runs` are all reached at this level
            ref = previous if previous is not None else _taken_landmark(graph, r.nodes[0], taken)
            previous = target
        name, direction = None, None
        if ref is not None:
            name = graph.nodes[ref].get("name") or None
            direction = _direction(graph.nodes[ref], graph.nodes[target]) if name else None
        out.append(
            TreeRun(
                r.nodes,
                graph.nodes[target].get("name", ""),
                r.from_level,
                label,
                points,
                now,
                name if direction else None,
                direction,
            )
        )
    return tuple(out)


def _taken_landmark(graph: TreeGraph, first: int, taken: set[int]) -> int | None:
    """The nearest taken notable or keystone, walking taken nodes back from `first`."""
    queue, seen = [first], {first}
    for node in queue:  # grows while walked: breadth first
        for n in graph.neighbours(node):
            if n in seen or n not in taken or graph.asc(n):
                continue
            if graph.nodes[n]["type"] in ("Notable", "Keystone"):
                return n
            seen.add(n)
            queue.append(n)
    return None


def _direction(a: dict, b: dict) -> str | None:
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    if not (dx or dy):
        return None
    sector = round(math.atan2(-dy, dx) / (math.pi / 4)) % 8  # y points down
    return ("e", "ne", "n", "nw", "w", "sw", "s", "se")[sector]


def may_keep_unconnected(graph: TreeGraph, mine: set[int], xml: str) -> bool:
    """Is something in the tree that lets PoB keep unconnected nodes? Which ones depends on
    jewel radii, so then none is judged."""
    known = (graph.nodes[n] for n in mine if n in graph.nodes)
    if any(_UNCONNECTED.search(t) for node in known for t in node.get("stats") or ()):
        return True
    if not xml:
        return False
    root = parse_root(xml)
    spec = active_spec(root.find("Tree"))
    if spec is None:
        return False
    # a chosen node variant ("Path of the Warrior") isn't in the layout's stats
    if spec.find("Overrides/VariantOverride") is not None:
        return True
    socketed = {
        s.get("itemId")
        for s in spec.findall("Sockets/Socket")
        if s.get("nodeId") in {str(n) for n in mine}
    }
    return any(
        i.get("id") in socketed and _UNCONNECTED.search(i.text or "")
        for i in root.findall("Items/Item")
    )


def pob_drops(
    layout: TreeLayout,
    graph: TreeGraph,
    tree: SpecData,
    class_: str | None,
    xml: str,
) -> set[int]:
    """The nodes of a PoB save that PoB itself doesn't keep: joined to no start (a tree saved
    on an older version and relabelled). Empty when that can't be judged: another tree version,
    a node the layout lacks (it may be the link), or something that keeps unconnected nodes.
    The build's own class and ascendancy count; `class_` only if the save names no class.
    Starts are never dropped."""
    mine = {*tree.nodes, *(n for ns in tree.weapon_sets.values() for n in ns)}
    if (
        tree.tree_version != layout.tree_version
        or mine - layout.nodes.keys()
        or may_keep_unconnected(graph, mine, xml)
    ):
        return set()
    if tree.class_internal_id:
        class_ = CLASS_IDS.get(tree.class_internal_id)
    sid = f"Ascendancy{tree.ascendancy_internal_id}Start"
    own = next(
        (
            n["asc"]
            for n in graph.nodes.values()
            if n.get("ascStart") and n["sid"].rstrip("_") == sid
        ),
        None,
    )
    sets = {n: s for s, ns in tree.weapon_sets.items() for n in ns}
    return {
        n
        for n in orphans(graph, mine, sets, class_, own)
        # an ascendancy that can't be told: its nodes are left alone
        if not is_start(graph.nodes[n]) and (own or not graph.asc(n))
    }


def guide_passives(
    stage: Stage | None, layout: TreeLayout, index: dict[str, int]
) -> tuple[dict[int, int | None], int, dict[int, int]]:
    """(node -> the level it is meant from, how many ids the layout doesn't have, node -> the one
    weapon set it is meant for). A `.build` file names nodes, a pasted code numbers them; no
    name is all digits. Starts are left out."""
    want: dict[int, int | None] = {}
    unknown: set[str] = set()
    sets: dict[int, set[int]] = {}
    for p in stage.build.passives if stage else ():
        node = int(p.id) if p.id.isascii() and p.id.isdigit() else index.get(p.id)
        if node not in layout.nodes:
            unknown.add(p.id)
        elif not is_start(layout.nodes[node]):
            level = p.level_interval[0] if p.level_interval else None
            old = want.get(node, level)
            want[node] = None if level is None or old is None else min(old, level)
            sets.setdefault(node, set()).update(
                (p.weapon_set,) if p.weapon_set in (1, 2) else (1, 2)
            )
    return want, len(unknown), {n: min(s) for n, s in sets.items() if len(s) == 1}
