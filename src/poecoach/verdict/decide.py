"""One item check, pure: gathers the facts `answer` needs and puts its answer in a `Verdict`.

`Services` reads the character and asks PoB; nothing here does I/O. The rule itself is in
verdict/answer.py. A price never gets in: it cannot change an answer.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import zip_longest

from poecoach.calc.compare import SlotDelta
from poecoach.core.models import (
    Answer,
    GuideRef,
    Lead,
    Method,
    Outcome,
    SnapshotRef,
    UniqueFacts,
    Verdict,
    VerdictKind,
)
from poecoach.ingest.itemtext import ParsedItem
from poecoach.verdict import explain
from poecoach.verdict.answer import ATTRIBUTES, Facts, Resist, SlotFacts, answer
from poecoach.verdict.certainty import Recheck, asks, empty_sockets, quality, settle
from poecoach.verdict.worn import worn_ref

_CAMPAIGN_END = 65  # levels: maps start about here
_EARLY_END = 80  # decision-engine plan §1.2
# What the stored `kind` says for an answer. The guide's lead comes on top.
_KINDS = {
    Outcome.BETTER: VerdictKind.UPGRADE,
    Outcome.WORSE: VerdictKind.SKIP,
    Outcome.SAME: VerdictKind.SIDEGRADE,
    Outcome.TRADE_OFF: VerdictKind.SIDEGRADE,
    Outcome.NOT_YET: VerdictKind.LATER,
    Outcome.CANT_TELL: VerdictKind.UNKNOWN,
}
_LEADS = {Lead.GUIDE_PICK: VerdictKind.GUIDE_PICK, Lead.GUIDE_KEEP: VerdictKind.SIDEGRADE}


@dataclass(frozen=True)
class Character:
    """Who the item is judged for."""

    stage: str | None = None  # play_stage()
    level: int | None = None
    worn: Mapping[str, str] = field(default_factory=dict)  # PoB slot -> item text
    guide_picks: Mapping[str, str] = field(default_factory=dict)  # PoB slot -> unique wanted now
    snapshot: SnapshotRef | None = None
    calibration_mismatch: bool | None = None  # None = never compared with the game
    other_character: str | None = None  # the build's owner, while another one is being played


@dataclass(frozen=True)
class Guide:
    """What the player's guide says about the item."""

    stage_label: str | None = None  # None = no guide, or no stage of it fits
    ref: GuideRef | None = None  # uniques only
    other_set: bool = False  # wanted now, but in the weapon set that isn't compared
    match: tuple[int, int] | None = None  # rares and magic: (has, wants)


@dataclass(frozen=True)
class Check:
    """What PoB said about it: the swap per slot, or why there is none."""

    deltas: tuple[SlotDelta, ...] = ()
    main_skill: str | None = None
    # (name, engine skill group, index) of the other chosen skills, in the order of the deltas'
    extras: tuple[tuple[str, int, int], ...] = ()
    old_tree: bool = False
    engine_version: str | None = None
    refusal: str | None = None  # a key of explain.REFUSALS
    rechecks: tuple[Recheck, ...] | None = None  # certainty.second_pass; None = not run yet
    assumed: tuple[str, ...] = ()  # keys of explain.ASSUMED: what nobody saw in the game
    attribute_guesses: int = 0  # Attribute passives whose choice nobody knows
    unseen: tuple[str, ...] = ()  # worn slots that must be copied first (refusal "not_copied")
    logged: Check | None = None  # the same swap without the passives only the guide knows of


def play_stage(act: int | None, level: int | None) -> str | None:
    """Which of answer.STAGES the character is in; None when neither act nor level is known. A
    high level in an act zone is a visit, not the campaign."""
    if level is not None and level >= _EARLY_END:
        return "endgame"
    if act is not None:
        return "levelling"
    if level is None:
        return None
    return "levelling" if level < _CAMPAIGN_END else "early"


def _worn(d: SlotDelta, who: Character) -> str:
    """The item text the numbers compare with; empty for a slot that is empty for PoB."""
    return "" if d.slot in d.ignored else who.worn.get(d.slot, "")


def _slot(d: SlotDelta, who: Character, check: Check) -> SlotFacts:
    return SlotFacts(
        d.slot,
        d.dps_pct,
        d.ehp_pct,
        movement_pct=d.movement_pct,
        stops=d.stops,
        extra_stops=d.extra_stops,
        falls_back=d.falls_back,
        attributes=d.attributes,
        attributes_unaided=d.attributes_unaided,
        attribute_totals=d.attribute_totals,
        spirit=d.spirit,
        resists={
            e.lower(): Resist(d.resists_before[e], v, d.resists_before[e] + d.resist_gap_before[e])
            for e, v in d.resists.items()
            if e in d.resists_before and e in d.resist_gap_before
        },
        measured=d.measured,
        mana_cost=d.mana_cost,
        minion_limit=d.minion_limit,
        extras=dict(zip(check.extras, d.extras, strict=True)),
        worn_unread=d.worn_unread,
        worn_conditions=d.worn_conditions,
        worn_guide_pick=who.guide_picks.get(d.slot),
        lost_grants=d.lost_grants,
        emptied=d.emptied,
        emptied_guide_picks=tuple(who.guide_picks[s] for s in d.emptied if s in who.guide_picks),
        ignored=d.ignored,
        extra_falls_back={
            skill: at
            for skill, at in zip(check.extras, d.extra_falls_back, strict=False)
            if at is not None
        },
    )


def facts_of(
    item: ParsedItem, who: Character, guide: Guide, unique: UniqueFacts | None, check: Check
) -> Facts:
    """Everything known about the swap, for `answer`."""
    first = check.deltas[0] if check.deltas else None
    level = (  # the item's own text first; a game copy that asks for nothing says nothing
        item.requirements.get("level")
        or (unique.req_level if unique else None)
        or (first.required_level if first else None)
        or 0
    )
    unvalued = None
    if unique is not None and unique.used_by_build:
        unvalued = next((g for g in unique.grants if g != check.main_skill), None)
    return Facts(
        slots=tuple(_slot(d, who, check) for d in check.deltas),
        stage=who.stage,
        main_skill=check.main_skill,
        base_has_dps=bool(check.deltas),  # PoB refuses to compare a build without one
        refusal=check.refusal,
        level=who.level,
        required_level=level,
        required_attributes={
            a: item.requirements[a] for a in ATTRIBUTES if item.requirements.get(a)
        },
        gear_level=who.snapshot.level_at if who.snapshot else None,
        calibration_mismatch=who.calibration_mismatch,
        old_tree=check.old_tree,
        other_character=who.other_character,
        unidentified=item.unidentified,
        unique=item.rarity.upper() == "UNIQUE",
        corrupted=item.corrupted,
        guide=guide.ref.status if guide.ref else None,
        guide_other_set=guide.other_set,
        new_unread=first.new_unread if first else None,
        new_conditions=first.new_conditions if first else None,
        empty_sockets=empty_sockets(item),
        lower_quality=any(quality(_worn(d, who)) > (item.quality or 0) for d in check.deltas),
        grants=first.grants if first else None,
        unvalued_grant=unvalued,
        assumed=check.assumed,
        attribute_guesses=check.attribute_guesses,
        unseen=check.unseen,
    )


def _swapped(a: Answer, b: Answer) -> bool:
    return {a.then or a.outcome, b.then or b.outcome} == {Outcome.BETTER, Outcome.WORSE}


def decide(
    item: ParsedItem,
    who: Character,
    guide: Guide,
    unique: UniqueFacts | None = None,
    check: Check | None = None,
) -> Verdict:
    """The verdict for one item. `check` None: PoB hasn't been asked yet, so there is no answer
    (`Verdict.answer` None), except for an unidentified item, which PoB would score wrongly."""
    verdict = Verdict(
        VerdictKind.UNKNOWN,
        Method.ROUGH,
        stage_label=guide.stage_label,
        guide=guide.ref,
        guide_match=guide.match,
        unique=unique,
        snapshot=who.snapshot,
    )
    if check is None:
        if not item.unidentified:
            return verdict
        check = Check()
    facts = facts_of(item, who, guide, unique, check)
    a = answer(facts)
    if check.logged is not None and not check.refusal:
        # the same answer from what the log shows, in the best slot and in the one just chosen
        there = tuple(d for d in check.logged.deltas if d.slot == a.slot)
        logged = (check.logged, dataclasses.replace(check.logged, deltas=there))
        again = [answer(facts_of(item, who, guide, unique, c)) for c in logged if c.deltas]
        if check.logged.refusal or any(_swapped(a, b) for b in again):
            a = answer(dataclasses.replace(facts, refusal="passives"))
    d = next((d for d in check.deltas if d.slot == a.slot), None)
    due = d is not None and bool(asks(item, d, who.worn))
    if due and check.rechecks is not None:
        again = [
            (r, facts_of(item, who, guide, unique, dataclasses.replace(check, deltas=(r.delta,))))
            for r in check.rechecks
        ]
        a = settle(a, facts, again)
    a = dataclasses.replace(a, checks_done=not due or check.rechecks is not None)
    ref = guide.ref
    wanted = f"Your guide uses {ref.unique_name} at {ref.stage_label}." if ref else ""
    dps = None if d is None or d.dps_pct is None else round(d.dps_pct, 1)
    ehp = None if d is None or d.ehp_pct is None else round(d.ehp_pct, 1)
    reason = explain.reason(a, dps, ehp, wanted)
    verdict = dataclasses.replace(
        verdict,
        kind=_LEADS.get(a.lead, _KINDS[a.outcome]),
        slot=a.slot,
        reason=reason,
        reason_code=a.findings[0].code if a.findings else "",
        warnings=explain.warnings(a, reason),
        answer=a,
    )
    return verdict if d is None else _with_numbers(verdict, d, who, check, dps, ehp)


def _with_numbers(
    v: Verdict, d: SlotDelta, who: Character, check: Check, dps: float | None, ehp: float | None
) -> Verdict:
    before = {e: r for e, r in d.resists_before.items() if e in d.resists}
    return dataclasses.replace(
        v,
        method=Method.POB,
        dps_pct=dps,
        ehp_pct=ehp,
        life=round(d.life),
        es=round(d.es),
        res_after={e.lower(): float(r) for e, r in d.resists.items()},
        res_gaps={e.lower(): float(g) for e, g in d.resist_gap.items() if g > 0},
        # The build's real cap before the swap (raised max res), straight from PoB.
        res_gaps_before={
            e.lower(): max(0, int(g)) for e, g in d.resist_gap_before.items() if e in before
        },
        res_deltas={e.lower(): float(d.resists[e] - r) for e, r in before.items()},
        compared_to=worn_ref(d.slot, raw) if (raw := _worn(d, who)) else None,
        legacy_tree=check.old_tree,
        engine_version=check.engine_version,
        main_skill=check.main_skill,
        extra_dps=tuple(  # no number for one that runs from another weapon set instead
            (name, None if at else pct)
            for (name, *_), pct, at in zip_longest(check.extras, d.extras, d.extra_falls_back)
        ),
    )
