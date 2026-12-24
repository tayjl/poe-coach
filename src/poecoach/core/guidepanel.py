"""The guide panel's data: one model, built from what the services already hold.

Pure: no Qt, no database, no services. Core sends kinds, names and numbers; the UI owns the
words. Unknown is None or empty, never 0. The stage is always the character's current one.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from poecoach.calc.heuristic import item_stat_keys
from poecoach.calc.slots import POB_GEAR_SLOTS, POB_TO_BUILD, pob_slot
from poecoach.core.models import (
    BuildStats,
    CardHistoryRow,
    Lead,
    Method,
    Outcome,
    PriceBand,
    SlotView,
    StageView,
    Verdict,
)
from poecoach.core.questions import Question, Reward
from poecoach.core.setup import SLOTS as SETUP_SLOTS
from poecoach.core.skillspage import SkillChange, SkillsPage
from poecoach.core.treepage import TreePage
from poecoach.guide.lines import check_priorities, priorities, top_priorities
from poecoach.guide.lookup import slot_kind
from poecoach.guide.stages import (
    Family,
    Stage,
    may_go_on,
    pick_stage,
    pinned_stage,
    told_apart_by_hand,
)
from poecoach.ingest.buildfile import Slot
from poecoach.ingest.itemtext import ParsedItem, priority_stat_keys

if TYPE_CHECKING:
    from poecoach.core.pairs import Pair

# where a resist is put first among the slots the guide leaves open
_OPEN_ORDER = (
    "Ring 2",
    "Ring 1",
    "Amulet",
    "Belt",
    "Gloves",
    "Boots",
    "Helmet",
    "Body Armour",
)
_ROLL = re.compile(r"[+-]?\d+(?:\.\d+)?%?")
_RESISTS = ("fire", "cold", "lightning")  # as core/next_steps.py: chaos under cap is no gap
_CHANGE_KINDS = {
    "add_skill": "add_skill",
    "add_support": "add_support",
    "upgrade_support": "swap_support",
}


@dataclass(frozen=True)
class PanelStage:
    ordinal: int
    position: int  # its place in GuidePanel.stages, from 1
    total: int
    label: str
    lvl_min: int
    lvl_max: int
    by_hand: bool
    auto: str | None  # the stage Automatic would pick, only when the level fits it better
    next_by_hand: str | None = None  # the next stage, when only the player can move on to it


@dataclass(frozen=True)
class PanelCounts:  # None = can't compare: hide the number
    gear: int | None = None
    skills: int | None = None
    tree: int | None = None


@dataclass(frozen=True)
class PanelStep:
    view: str  # gear | skills | tree
    # get_unique | get_rare | improve | add_skill | add_support | swap_support | spend
    kind: str
    name: str
    where: str | None
    points: int | None
    target: str  # slot, skill name or node id
    change: SkillChange | None = None  # a gem step the player can call done


@dataclass(frozen=True)
class UniqueHint:
    """How to get a unique, as far as the app knows. Empty = not known."""

    level: int | None = None  # to wear it
    price: PriceBand | None = None
    drops: tuple[str, ...] = ()  # bosses
    gone: bool = False  # it can't be found any more


@dataclass(frozen=True)
class ModMark:
    text: str
    state: str  # hit | missing | unknown


@dataclass(frozen=True)
class ModCompare:
    """One guide mod on the worn and the last checked item. The value is the roll as text, "none"
    when the item lacks the mod, None (its hit too) when the item can't be read."""

    text: str
    worn: str | None
    new: str | None
    worn_hit: bool | None
    new_hit: bool | None


@dataclass(frozen=True)
class GearRow:
    slot: str
    label: str
    # worn | partial | get | later | unknown | open (worn, and the guide lists no stats for it)
    state: str
    unique: str | None
    base: str | None
    from_level: int | None  # None once reached
    mods: tuple[ModMark, ...]
    hit: int
    total: int  # mods that were checked; 0 = none were
    worn_name: str | None
    worn_source: str | None
    worn_at: str | None
    compare: tuple[ModCompare, ...] = ()  # only on the slot the current answer is about
    more: tuple[ModMark, ...] = ()  # what the guide lists after `mods`; never counted
    hint: UniqueHint | None = None  # a unique that is still to get


@dataclass(frozen=True)
class PanelUnique:
    """A unique the guide wants, at the first stage that lists it."""

    name: str
    label: str
    stage: str
    from_level: int
    worn: bool | None  # None: nothing is known about the gear
    hint: UniqueHint | None = None


@dataclass(frozen=True)
class OpenSlot:
    slot: str
    label: str
    element: str
    value: int
    cap: int


@dataclass(frozen=True)
class PanelAdvice:
    kind: str  # resist | item (its name and numbers are GuidePanel.last's)
    slot: str | None
    label: str | None
    element: str | None
    value: int | None
    cap: int | None


@dataclass(frozen=True)
class WeakSlot:
    """The worn slot where a rare with a few good stats would add most."""

    slot: str
    label: str
    dps_pct: float
    ehp_pct: float
    stats: tuple[str, ...]  # those stats, one mod each


@dataclass(frozen=True)
class LastItem:
    name: str
    current: bool  # False = "Earlier: <name>"
    verdict: Verdict | None = None  # the card's own; its answer is None while PoB checks


@dataclass(frozen=True)
class GuidePanel:
    # ok | no_guide | other_character | guide_missing | no_log | level_unknown | no_stage
    status: str
    title: str | None = None
    author: str | None = None
    guide_file: str | None = None  # file name, for guide_missing
    stage: PanelStage | None = None
    stages: tuple[StageView, ...] = ()  # the guide's stages in order, for looking
    first_level: int | None = None  # no_stage: where the guide starts
    level: int | None = None  # None = not known; last known when the game is closed
    numbers: str = "no_build"  # ready | loading | failed | no_build
    # no_build only. True: numbers from the log and copied gear; False: the engine failed at them
    own_numbers: bool | None = None
    own_gear: bool = False  # no_build only: the player told the gear and gems in setup
    gear: tuple[GearRow, ...] = ()
    open_slots: tuple[OpenSlot, ...] = ()
    skills: SkillsPage | None = None
    tree: TreePage | None = None
    counts: PanelCounts = PanelCounts()
    steps: tuple[PanelStep, ...] = ()  # at most 3: first of gear, of skills, of tree
    finished: bool = False
    advice: tuple[PanelAdvice, ...] = ()  # at most 2
    last: LastItem | None = None  # None = nothing checked yet
    character: str | None = None  # the followed pair's
    playing: str | None = None  # other_character: who the game log shows
    switch_to: int | None = None  # other_character: the one saved pair of `playing`
    uniques: tuple[PanelUnique, ...] = ()  # of the whole guide
    ask: Question | None = None  # only in a town or hideout
    rewards: tuple[Reward, ...] = ()  # in the zone the player is in
    undo: str = ""  # the gem the player just called done, while it can be taken back
    weakest: WeakSlot | None = None  # None: not worked out for the gear worn now

    @property
    def answers(self) -> bool:
        """Can an item be judged now?"""
        return self.numbers == "ready" or bool(self.own_numbers)

    @property
    def compared(self) -> bool:
        """Is it known what the character has? Then a step can say what to add."""
        return self.numbers != "no_build" or self.own_gear


def build_guide_panel(
    *,
    pair: Pair | None,
    family: Family | None,
    stage: Stage | None,
    next_stage: Stage | None,
    pin: int | str | None,
    stages: Sequence[StageView],
    who: str | None,
    level: int | None,
    act: int | None,
    log_found: bool,
    slots: Sequence[SlotView],
    items: Mapping[str, ParsedItem],
    has_build: bool,
    own_gear: bool = False,
    engine_state: str,
    stats_error: str | None,
    stats: BuildStats | None,
    skills: SkillsPage | None,
    tree: TreePage | None,
    last_card_name: str | None,
    cards: Sequence[CardHistoryRow],
    mismatch: bool = False,
    playing: str | None = None,
    switch_to: int | None = None,
    last_verdict: Verdict | None = None,
    last_item: ParsedItem | None = None,
    hints: Mapping[str, UniqueHint] | None = None,
    undo: str = "",
) -> GuidePanel:
    """`family`, `stage` and `next_stage` are the services' own (current family and stage, next
    base stage); `stages` are all of the family's stages as views; `who` is the ascendancy, else
    the class; `items` is PoB slot -> the parsed item of each view in `slots` that can be read;
    `last_verdict` and `last_item` belong to `last_card_name`, the card that is still valid;
    `hints`: a unique's name -> how to get it."""
    hints = hints or {}
    works = engine_state in ("ready", "update_available") and not stats_error
    own_numbers = None
    if not has_build and (stats_error or (works and stats is not None)):
        own_numbers = not stats_error
    if not has_build:
        numbers = "no_build"
    elif not works:
        numbers = "failed"
    else:
        numbers = "loading" if stats is None else "ready"
    if last_card_name:
        last = LastItem(last_card_name, True, last_verdict)
    else:
        last = LastItem(cards[0].item_name, False, cards[0].verdict) if cards else None
    if pair is not None and mismatch:
        # level, stage and title would all be someone else's: say nothing but who is who
        return GuidePanel(
            "other_character",
            numbers=numbers,
            own_numbers=own_numbers,
            last=replace(last, current=False) if last else None,
            character=pair.character,
            playing=playing,
            switch_to=switch_to,
        )

    by_hand = family is not None and pinned_stage(family, pin) is not None
    guide = pair.guide if pair else None
    guide_file = None
    if pair is None:
        status = "no_guide"
    elif guide is not None and guide.state == "missing":
        status = "guide_missing"
        guide_file = guide.path.name if guide.path else guide.label
    elif family is None:
        status = "no_guide"
    elif not log_found and level is None:
        status = "no_log"
    elif level is None and not by_hand:
        status = "level_unknown"  # pick_stage would guess the first stage
    elif stage is None:
        status = "no_stage"
    else:
        status = "ok"

    if status in ("no_guide", "guide_missing"):
        family, stages = None, ()
    shown = tuple(
        v
        for v in stages
        if v.targets or v.skills or v.passives or (stage and v.ordinal == stage.ordinal)
    )
    head = dict(
        status=status,
        title=(f"{who} guide" if who else "Guide") if family else None,
        author=(family.author or None) if family else None,
        guide_file=guide_file,
        stages=shown,
        level=level,
        numbers=numbers,
        own_numbers=own_numbers,
        own_gear=own_gear and not has_build,
        last=last,
        character=pair.character if pair and family else None,  # only stages need it
        uniques=_uniques(shown, items, hints),
        undo=undo,
    )
    if status == "no_stage":
        return GuidePanel(**head, first_level=min((v.lvl_min for v in shown), default=None))
    if status != "ok":
        return GuidePanel(**head)

    view = next(v for v in shown if v.ordinal == stage.ordinal)
    auto = None
    if by_hand and level is not None:
        found = pick_stage(family, act, level)
        if found and found.ordinal != stage.ordinal and not told_apart_by_hand(found, stage):
            auto = found.label
    by_hand_next = next_stage and told_apart_by_hand(stage, next_stage)
    known = has_build or own_gear
    gear = tuple(
        replace(row, hint=hints.get(row.unique)) if row.unique and row.state != "worn" else row
        for row in _gear(stage, view, slots, items, level, has_build, known)
    )
    judged = last_verdict if last_card_name and numbers == "ready" else None
    answer = judged.answer if judged else None
    advice = []
    if answer and answer.slot:
        gear = tuple(
            replace(row, compare=_compare(row, items.get(row.slot), last_item))
            if row.slot == answer.slot
            else row
            for row in gear
        )
        if (
            answer.outcome is Outcome.BETTER
            and answer.lead is Lead.BUILD
            and judged.method is Method.POB
            and last_item not in items.values()  # worn by now
        ):
            advice.append(PanelAdvice("item", answer.slot, answer.slot, None, None, None))
    open_slots = _open_slots(stage, stats) if numbers == "ready" else ()

    advice += [
        PanelAdvice("resist", o.slot, o.label, o.element, o.value, o.cap) for o in open_slots
    ]

    worn_known = any(v.item_text for v in slots)
    wanted = [r for r in gear if r.state in ("get", "partial")]
    gear_count = len(wanted) if worn_known else None
    # "nothing to get" can't be said while a slot is still unchecked
    if gear_count == 0 and any(r.state == "unknown" for r in gear):
        gear_count = None

    changes = []
    # nothing to compare with: no changes and no points to spend
    compared = known and skills is not None and not skills.missing
    if compared:
        # a gem that unlocks later is not asked for yet
        changes = [c for c in skills.changes if c.stage is None and not _later(c.from_level, level)]
    skill_count = len(changes) if compared else None
    tree_count, run = _tree_now(tree) if has_build else (None, None)

    steps = []
    if not known:  # names only: the UI drops the verb
        wanted = [r for r in gear if r.state not in ("worn", "later", "open")]
    # uniques, then empty slots, then items that lack a stat; the guide's order within each.
    # Plain flasks and charms last: a belt may not have the slot.
    wanted.sort(
        key=lambda r: (r.unique is None, r.slot.startswith(_SMALL_SLOTS), r.state == "partial")
    )
    if wanted:
        row = wanted[0]
        if row.state == "partial":
            kind = "improve"
        else:
            kind = "get_unique" if row.unique else "get_rare"
        name = row.unique or row.base or row.label
        steps.append(PanelStep("gear", kind, name, row.label, None, row.slot))
    if changes:
        c = changes[0]
        where = None if c.kind == "add_skill" else c.skill
        steps.append(PanelStep("skills", _CHANGE_KINDS[c.kind], c.gem, where, None, c.skill, c))
    elif not known and skills is not None:
        if first := next((r for r in skills.rows if not _later(r.from_level, level)), None):
            steps.append(PanelStep("skills", "add_skill", first.name, None, None, first.name))
    if run is not None and tree_count:
        target = str(run.nodes[-1])
        steps.append(PanelStep("tree", "spend", run.target, None, tree_count, target))

    finished = (
        next_stage is None
        and not may_go_on(family, stage)
        and gear_count == skill_count == tree_count == 0
        and all(r.state in ("worn", "open") for r in gear)
        and not any(r.state in (None, "later") for r in skills.rows)
        and tree.next_reason == "complete"
    )
    return GuidePanel(
        **head,
        stage=PanelStage(
            stage.ordinal,
            shown.index(view) + 1,
            len(shown),
            stage.label,
            stage.lvl_min,
            stage.lvl_max,
            by_hand,
            auto,
            next_stage.label if by_hand_next else None,
        ),
        gear=gear,
        open_slots=open_slots,
        skills=skills,
        tree=tree,
        counts=PanelCounts(gear_count, skill_count, tree_count),
        steps=tuple(steps),
        finished=finished,
        advice=tuple(advice[:2]),
    )


_SMALL_SLOTS = ("Flask", "Charm")


def _later(from_level: int | None, level: int | None) -> bool:
    return from_level is not None and level is not None and from_level > level


def _entry(entries: list[Slot], level: int | None) -> Slot | None:
    """The slot's row for now, else the next to come; None when every row is past."""
    if level is None:
        return entries[0]
    for s in entries:
        if not s.level_interval or s.level_interval[0] <= level <= s.level_interval[1]:
            return s
    ahead = [s for s in entries if s.level_interval[0] > level]
    return min(ahead, key=lambda s: s.level_interval[0], default=None)


def _gear(
    stage: Stage,
    view: StageView,
    slots: Sequence[SlotView],
    items: Mapping[str, ParsedItem],
    level: int | None,
    has_build: bool,
    known: bool,
) -> tuple[GearRow, ...]:
    named: dict[str, list[Slot]] = {}
    for s in stage.build.slots:
        if (slot := pob_slot(s.slot)) in POB_GEAR_SLOTS:
            named.setdefault(slot, []).append(s)
    labels = {t.slot: t.label for t in view.targets}
    worn = {v.slot: v for v in slots if v.item_text}
    rows = []
    for slot, entries in named.items():
        gs = _entry(entries, level)
        if gs is None:
            continue
        have, item = worn.get(slot), items.get(slot)
        start = gs.level_interval[0] if gs.level_interval else None
        later = _later(start, level)
        mods: tuple[ModMark, ...] = ()
        more: tuple[ModMark, ...] = ()
        hit = total = 0
        # nothing known for the slot: a build would list what is worn there, and so would setup for
        # those it asks for
        told = has_build or (known and slot in SETUP_SLOTS)
        empty = "get" if told else "unknown"
        if gs.unique_name:
            match = None if later else _wearing(gs, worn, items)
            if later:
                state = "later"
            elif match:
                state, have, item = "worn", worn[match], items[match]
            elif have is None:
                state = empty
            elif item is None or item.unidentified:
                state = "unknown"
            else:
                state = "get"
        else:
            hits: list[str] = []
            missing: list[str] = []
            if later:
                state = "later"
            elif have is None:
                state = empty
            elif not gs.priorities:
                state = "open"
            elif item is None or item.unidentified:
                state = "unknown"
            else:
                hits, missing = check_priorities(gs, item)
                if not hits and not missing:
                    state = "unknown"  # no line of the guide's can be checked
                else:
                    state = "partial" if missing else "worn"
            hit, total = len(hits), len(hits) + len(missing)
            top = top_priorities(gs, only_readable=bool(total))
            if total:
                mods = tuple(
                    ModMark(p.text_raw, "hit" if p.text_raw in hits else "missing") for p in top
                )
            else:
                mods = tuple(ModMark(p.text_raw, "unknown") for p in top)
            have_keys = item_stat_keys(item) if total else set()
            for p in priorities(gs):
                if p not in top:
                    keys = priority_stat_keys(p.text_raw) if total else []
                    known = "hit" if have_keys.intersection(keys) else "missing"
                    more += (ModMark(p.text_raw, known if keys else "unknown"),)
        rows.append(
            GearRow(
                slot=slot,
                label=labels.get(slot, slot),
                state=state,
                unique=gs.unique_name,
                base=None if gs.unique_name else gs.item_name,
                from_level=start if later else None,
                mods=mods,
                hit=hit,
                total=total,
                worn_name=(item.name or item.base) if item else (have.name if have else None),
                worn_source=have.source if have else None,
                worn_at=have.at if have else None,
                more=more,
            )
        )
    return tuple(rows)


def _compare(
    row: GearRow, worn: ParsedItem | None, new: ParsedItem | None
) -> tuple[ModCompare, ...]:
    """The guide mods that can be checked, on both items."""
    empty = row.worn_name is None  # a build is loaded: nothing is worn there
    out = []
    for mod in row.mods:
        if keys := priority_stat_keys(mod.text):
            old = ("none", False) if empty else _roll(worn, keys)
            now = _roll(new, keys)
            out.append(ModCompare(mod.text, old[0], now[0], old[1], now[1]))
    return tuple(out)


def _roll(item: ParsedItem | None, keys: list[str]) -> tuple[str | None, bool | None]:
    """(what the item rolled for these stats, whether it has them)."""
    if item is None or item.unidentified:
        return None, None
    found = [
        _amount(m.text)
        for m in (*item.implicits, *item.enchants, *item.runes, *item.explicits)
        if m.stat_key in keys
    ]
    return (", ".join(found), True) if found else ("none", False)


def _amount(text: str) -> str:
    """What a mod line rolled: "+24 to maximum Life" -> "+24", "9% increased Attack Speed" -> "+9%",
    "Adds 3 to 7 Fire Damage" -> "3–7"."""
    rolls = _ROLL.findall(text)
    if not rolls:
        return "yes"
    if len(rolls) == 1 and rolls[0][0] not in "+-":
        sign = "+" if "increased" in text else "-" if "reduced" in text else ""
        rolls = [sign + rolls[0]]
    return "–".join(rolls).replace("-", "−")


def _wearing(gs: Slot, worn: Mapping[str, SlotView], items: Mapping[str, ParsedItem]) -> str | None:
    """The slot the guide's unique is worn in (either ring, any weapon set), or None."""
    kind, name = slot_kind(gs.slot), gs.unique_name.casefold()
    return next(
        (
            s
            for s in worn
            if s in items
            and slot_kind(POB_TO_BUILD.get(s, "")) == kind
            and (items[s].name or items[s].base or "").casefold() == name
        ),
        None,
    )


def _uniques(
    stages: Sequence[StageView],
    items: Mapping[str, ParsedItem],
    hints: Mapping[str, UniqueHint],
) -> tuple[PanelUnique, ...]:
    """Every unique of the guide once, in stage order."""
    worn = {(i.name or i.base or "").casefold() for i in items.values()}
    found: dict[str, PanelUnique] = {}
    for stage in stages:
        for t in stage.targets:
            if t.unique_name and (name := t.unique_name.casefold()) not in found:
                found[name] = PanelUnique(
                    t.unique_name,
                    t.label,
                    stage.label,
                    max(t.from_level or 0, stage.lvl_min),
                    name in worn if items else None,
                    hints.get(t.unique_name),
                )
    return tuple(found.values())


def _open_slots(stage: Stage, stats: BuildStats) -> tuple[OpenSlot, ...]:
    # a base alone asks for nothing
    covered = {pob_slot(s.slot) for s in stage.build.slots if s.unique_name or s.priorities}
    gaps = sorted(
        (
            (stats.res_missing[e], e)
            for e in _RESISTS
            if e in stats.res and round(stats.res_missing.get(e, 0)) > 0
        ),
        key=lambda g: -g[0],
    )
    free = (s for s in _OPEN_ORDER if s not in covered)
    return tuple(
        OpenSlot(slot, slot, e, round(stats.res[e]), round(stats.res[e] + gap))
        for slot, (gap, e) in zip(free, gaps, strict=False)
    )


def _tree_now(tree: TreePage | None):
    """(points to spend now, the run to spend them on); the count is None when the tree
    can't be compared with the guide."""
    if tree is None or tree.left is None:
        return None, None
    # points that can't pay for a whole run still go towards the first one
    fallback = tree.next[0] if tree.left > 0 and tree.next else None
    if run := next((r for r in tree.next if r.now), fallback):
        return tree.left, run
    if not tree.guide_nodes or tree.next_reason not in (None, "complete", "level", "asc_full"):
        return None, None
    return 0, None
