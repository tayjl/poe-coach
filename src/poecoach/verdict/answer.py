"""The decision engine's answer to "better or worse?" (decision-engine plan §1, §6, §7).

Pure: plain facts in, an `Answer` out. `None` in any fact means "not known": it is named in an
`unchecked` finding and never read as fine.

Findings: a `weighed` one holds the % change in `after`; a level gate holds the character's level
in `before` and the item's in `need`; `attribute` and `spirit` ones hold the points short before and
after the swap. `attribute_at_least` holds lower bounds: the two readings of the game's rule (does
an item's own attribute count towards its requirement?) disagree. `attribute_check` has no numbers.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from poecoach.core.models import Answer, Certainty, Finding, Lead, Outcome

STAGES = ("levelling", "early", "endgame")  # campaign; endgame to level 80; 80+

# Every number the answer rests on. All are judgement calls until there are player labels.
TUNING = {
    # Kill speed carries the campaign; later a death costs maps and experience.
    "dps_weight": {"levelling": 1.2, "early": 0.9, "endgame": 0.8},
    "ehp_weight": {"levelling": 0.8, "early": 1.1, "endgame": 1.2},
    # Fire/cold/lightning a character needs; None = the build's cap, the endgame norm.
    "resist_need": {"levelling": 35, "early": 60, "endgame": None},
    "move_weight": 0.5,  # comfort: counts, but lightly
    "dead_band_pct": 3.0,  # below this, rolls and rounding decide
    "move_dead_band_pct": 5.0,  # movement rolls come in bigger steps
    "clear_ratio": 3.0,  # "clearly outweighs": 2 gives wrong calls, 4 too many trade-offs
    "rounding": 0.5,  # a smaller change is not a change (the Sure rule)
    "jitter_pct": 1.0,  # Sure must survive DPS and EHP being this far off
    "resist_drop_note": 10,  # an already short resistance falling this much is worth saying
    "stale_gear_levels": 5,  # worn gear older than this may no longer be what is worn
    "later_reach_levels": 15,  # further away than this is "not for a while"
}

ATTRIBUTES = ("str", "dex", "int")
RESISTS = ("fire", "cold", "lightning", "chaos")
# The numbers, besides DPS, EHP, movement, extra skills and resistances, that must be known
# to call an answer one-sided.
MEASURED = (
    "max_hit_physical",
    "max_hit_fire",
    "max_hit_cold",
    "max_hit_lightning",
    "max_hit_chaos",
    "mana",
    "mana_regen",
    "life_regen",
    "es_recharge",
    "leech",
    "stun_threshold",
)

_RANK = {
    Outcome.BETTER: 4,
    Outcome.TRADE_OFF: 3,
    Outcome.NOT_YET: 2,
    Outcome.SAME: 1,
    Outcome.WORSE: 0,
}


_PER_ATTRIBUTE_PASSIVE = 5


@dataclass(frozen=True)
class Resist:
    before: float
    after: float
    cap: float | None = None  # the build's real cap; chaos needs none


@dataclass(frozen=True)
class SlotFacts:
    """The swap into one legal slot."""

    slot: str
    dps_pct: float | None = None
    ehp_pct: float | None = None
    movement_pct: float | None = None
    stops: tuple[str, ...] = ()  # main or extra skills that had a number and now have none
    # (name, group, index) of the extra ones; the main skill stops when dps_pct is None
    extra_stops: tuple[tuple[str, int, int], ...] = ()
    # (main skill, weapon set) when the skill can't use the item and runs from that set instead
    falls_back: tuple[str, int] | None = None
    # Points short (before, after), if the item's own attributes count towards its requirement
    attributes: Mapping[str, tuple[int, int]] | None = None
    attributes_unaided: Mapping[str, tuple[int, int]] | None = None  # and if they don't
    attribute_totals: Mapping[str, int] | None = None  # what the character has after the swap
    spirit: tuple[int, int] | None = None  # points short (before, after)
    resists: Mapping[str, Resist] | None = None
    measured: Mapping[str, tuple[float | None, float | None]] | None = None  # MEASURED keys
    # (before, after); None = PoB has none, as for a skill without a limit
    mana_cost: tuple[float | None, float | None] | None = None  # per second; higher is worse
    minion_limit: tuple[float | None, float | None] | None = None
    # chosen skill (name, group, index) -> DPS %; {} = none chosen
    extras: Mapping[tuple[str, int, int], float | None] | None = None
    worn_unread: tuple[str, ...] | None = None
    worn_conditions: tuple[str, ...] | None = None
    worn_guide_pick: str | None = None  # the worn unique's name, if the guide wants it now
    lost_grants: tuple[str, ...] | None = None  # granted skills nothing grants after the swap
    emptied: tuple[str, ...] = ()  # slots the swap takes off besides `slot`
    emptied_guide_picks: tuple[str, ...] = ()  # uniques in them that the guide wants now
    ignored: tuple[str, ...] = ()  # slots whose saved item is in neither side of the numbers
    # chosen skill -> the weapon set it runs from when it can't use the new item: its number is
    # that set's, never a gain the item brings
    extra_falls_back: Mapping[tuple[str, int, int], int] = field(default_factory=dict)


@dataclass(frozen=True)
class Facts:
    """The new item, the character, and the swap per legal slot."""

    slots: tuple[SlotFacts, ...] = ()
    stage: str | None = None  # one of STAGES
    main_skill: str | None = None
    base_has_dps: bool | None = None  # the build has a DPS number before any swap
    refusal: str | None = None  # why there are no numbers: no_build, no_engine, main_skill, ...
    level: int | None = None
    required_level: int | None = None  # 0 = the item asks for none
    required_attributes: Mapping[str, int] | None = None  # the new item's own; {} = none
    gear_level: int | None = None  # the level the worn gear was read at
    calibration_mismatch: bool | None = None
    old_tree: bool = False  # PoB has the build on the tree of before the last big patch
    other_character: str | None = None  # whose build this is, while another character is played
    unidentified: bool = False
    unique: bool = False
    corrupted: bool = False
    guide: str | None = None  # uniques only: now | later | earlier | not_listed
    guide_other_set: bool = False  # wanted now, but in the weapon set that isn't compared
    new_unread: tuple[str, ...] | None = None
    new_conditions: tuple[str, ...] | None = None
    empty_sockets: bool | None = None
    lower_quality: bool | None = None  # than the worn item
    grants: tuple[str, ...] | None = None
    unvalued_grant: str | None = None  # something the build uses that PoB gives no number for
    # a key of explain.ASSUMED -> how many: no Sure on what nobody has seen
    assumed: Mapping[str, int] = field(default_factory=dict)
    unseen: tuple[str, ...] = ()  # worn slots nobody has copied (refusal "not_copied")


def answer(facts: Facts) -> Answer:
    wanted = facts.unique and facts.guide == "now"
    if (refusal := _refusal(facts, wanted)) is not None:
        return _refused(facts, wanted, refusal)
    if facts.stage is None:
        return _any_stage(facts, wanted)

    # A slot holding a guide pick is left alone while another slot can take the item.
    slots = [s for s in facts.slots if not _picks(s)] or list(facts.slots)
    judged = [(s, _judge(facts, s, wanted)) for s in slots]
    if wanted:  # a slot where the guide unique can be worn now beats one where it can't
        judged = [j for j in judged if j[1][0].outcome is not Outcome.NOT_YET] or judged
    slot, (result, _net) = max(judged, key=lambda j: (_RANK[j[1][0].outcome], j[1][1]))

    lead = Lead.BUILD
    worn_pick = _named(_picks(slot))
    if wanted:
        # Two guide picks against each other: the numbers decide which.
        if result.outcome is not Outcome.NOT_YET and worn_pick is None:
            lead = Lead.GUIDE_PICK
    elif worn_pick and result.outcome in (Outcome.BETTER, Outcome.TRADE_OFF, Outcome.SAME):
        lead = Lead.GUIDE_KEEP
    return dataclasses.replace(result, lead=lead, replaces_guide=worn_pick)


def _refusal(f: Facts, wanted: bool) -> Finding | None:
    def no(code: str, subject: str | None = None) -> Finding:
        return Finding(code, "refuse", subject)

    if wanted and f.guide_other_set:
        return no("other_set")
    if f.unidentified:
        return no("unidentified")
    if f.refusal == "not_copied" and f.unseen:
        return Finding("not_copied", "refuse", f.unseen[0], after=len(f.unseen))
    if f.refusal:
        return no(f.refusal)
    if not f.slots:
        return no("no_engine")
    if f.base_has_dps is not True:
        return no("no_dps", f.main_skill)
    if f.unique and not wanted:  # a unique is often all in the line or grant PoB can't see
        if f.new_unread:
            return no("unread", f.new_unread[0])
        if f.unvalued_grant:
            return no("grants", f.unvalued_grant)
    if any(not s.stops and (s.dps_pct is None or s.ehp_pct is None) for s in f.slots):
        return no("no_numbers")
    return None


def _picks(s: SlotFacts) -> tuple[str, ...]:
    """The worn guide picks this swap would take off."""
    return ((s.worn_guide_pick,) if s.worn_guide_pick else ()) + s.emptied_guide_picks


def _named(picks: tuple[str, ...]) -> str | None:
    return " and ".join(picks) or None


def _level_gate(f: Facts) -> Finding | None:
    if f.level is None or f.required_level is None or f.required_level <= f.level:
        return None
    far = f.required_level - f.level > TUNING["later_reach_levels"]
    return Finding("level", "gate", "far" if far else None, before=f.level, need=f.required_level)


def _unchecked(*subjects: str) -> list[Finding]:
    return [Finding("unchecked", "note", s) for s in subjects]


def _refused(f: Facts, wanted: bool, refusal: Finding) -> Answer:
    """No numbers to judge by. A guide unique still leads, unless the item text blocks it."""
    gate = _level_gate(f) if wanted else None
    findings = [gate, refusal] if gate else [refusal]
    if wanted:
        if f.level is None or f.required_level is None:
            findings += _unchecked("level")
        findings += _unchecked("attributes", "spirit")
    picks = [_picks(s) for s in f.slots]
    taken = bool(picks) and all(picks)  # no slot without a guide pick: the build leads
    guide_leads = wanted and not gate and (f.guide_other_set or not taken)
    return Answer(
        Outcome.NOT_YET if gate else Outcome.CANT_TELL,
        lead=Lead.GUIDE_PICK if guide_leads else Lead.BUILD,
        certainty=Certainty.LIKELY if gate else None,
        findings=tuple(findings),
        guide=f.guide,
        replaces_guide=_named(picks[0]) if taken else None,
    )


def _any_stage(f: Facts, wanted: bool) -> Answer:
    """Stage unknown: answer only what every stage agrees on."""
    all_three = [answer(dataclasses.replace(f, stage=s)) for s in STAGES]
    if len({(a.outcome, a.then, a.slot) for a in all_three}) > 1:
        return _refused(f, wanted, Finding("stage", "refuse"))
    first = all_three[0]
    return dataclasses.replace(
        first,
        certainty=Certainty.LIKELY,
        findings=(*first.findings, *_unchecked("stage")),
    )


def _log(pct: float) -> float:
    """A % change on a scale where swapping back is the same step the other way; the floor keeps
    -100% finite."""
    return math.log(max(1 + pct / 100, 1e-9))


def _counts(pct: float, dead: float) -> bool:
    """Is it past the dead band? +3% and the -2.9% that undoes it are the same step."""
    return abs(_log(pct)) >= _log(dead) - 1e-9


def _scores(
    stage: str, dps: float, ehp: float, move: float | None
) -> list[tuple[str, float, float]]:
    """(name, % change, score) for every number past its dead band."""
    band = TUNING["dead_band_pct"]
    rows = (
        ("dps", dps, TUNING["dps_weight"][stage], band),
        ("ehp", ehp, TUNING["ehp_weight"][stage], band),
        ("movement", move, TUNING["move_weight"], TUNING["move_dead_band_pct"]),
    )
    return [
        (name, p, weight * _log(p))
        for name, p, weight, dead in rows
        if p is not None and _counts(p, dead)
    ]


def _weigh(scores: list[tuple[str, float, float]]) -> tuple[Outcome, float]:
    gain = sum(s for *_, s in scores if s > 0)
    loss = -sum(s for *_, s in scores if s < 0)
    ratio = TUNING["clear_ratio"]
    if not scores:
        outcome = Outcome.SAME
    elif gain >= ratio * loss:
        outcome = Outcome.BETTER
    elif loss >= ratio * gain:
        outcome = Outcome.WORSE
    else:
        outcome = Outcome.TRADE_OFF
    return outcome, gain - loss


def net_score(stage: str, dps: float, ehp: float, move: float | None) -> float:
    """Gain minus loss of plan §1.2, to order swaps by."""
    return _weigh(_scores(stage, dps, ehp, move))[1]


def _stable(stage: str, s: SlotFacts, outcome: Outcome) -> bool:
    j = TUNING["jitter_pct"]
    return all(
        _weigh(_scores(stage, s.dps_pct + a, s.ehp_pct + b, s.movement_pct))[0] is outcome
        for a in (-j, 0, j)
        for b in (-j, 0, j)
    )


def _resist_findings(
    stage: str, s: SlotFacts
) -> tuple[list[Finding], list[Finding], list[Finding]]:
    """(fell below need, rose to need, already short and falling further)."""
    fell, fixed, drop = [], [], []
    for element in RESISTS[:3]:  # chaos has no need line: EHP already counts it
        r = (s.resists or {}).get(element)
        if r is None or r.cap is None:
            continue
        line = TUNING["resist_need"][stage]
        need = r.cap if line is None else min(line, r.cap)
        values = {"subject": element, "before": r.before, "after": r.after, "need": need}
        if r.before >= need > r.after:
            fell.append(Finding("resist_below_need", "note", **values))
        elif r.before < need <= r.after:
            fixed.append(Finding("resist_fixed", "note", **values))
        elif r.before < need and r.before - r.after >= TUNING["resist_drop_note"]:
            drop.append(Finding("resist_drop", "note", **values))
    return fell, fixed, drop


def _shortfalls(f: Facts, s: SlotFacts) -> tuple[list[Finding], list[Finding]]:
    """(what blocks the item, what is short already or may be)."""
    gates = [g] if (g := _level_gate(f)) else []
    warnings = []
    asks = f.required_attributes
    for name in ATTRIBUTES:
        low = (s.attributes or {}).get(name)
        if low is None:
            continue  # named as unchecked
        high = (s.attributes_unaided or {}).get(name)
        before, after = low
        code = "attribute" if high == low else "attribute_at_least"
        check = Finding("attribute_check", "note", name)
        guessed = f.assumed.get("attributes")
        if guessed:  # only what no other choice could cover blocks it
            have, asked = (s.attribute_totals or {}).get(name), (asks or {}).get(name)
            own = after if after > before else 0
            if asked and have is not None:  # PoB asks what the base does, the text what it says
                own = max(own, asked - have)
            if (short := own - _PER_ATTRIBUTE_PASSIVE * guessed) > 0:
                gates.append(Finding("attribute_at_least", "gate", name, 0, short))
            elif (after or high is None or high[1]) and (after > before or asked):
                warnings.append(check)
            continue
        if after > before:
            gates.append(Finding(code, "gate", name, before, after))
            continue
        if after:
            # Short before the swap too: the item itself may be what can't be used.
            have = (s.attribute_totals or {}).get(name)
            own = 0 if asks is not None and not asks.get(name) else None
            if own is None and asks is not None and have is not None:
                own = max(0, asks[name] - have)
            (gates if own else warnings).append(
                Finding(code, "gate" if own else "note", name, before, after)
            )
            if own is None:
                warnings.append(check)
        if high is not None and (high[1] > high[0] or (high[1] and not after)):
            warnings.append(check)
    if s.spirit is not None and s.spirit[1]:
        grown = s.spirit[1] > s.spirit[0]
        (gates if grown else warnings).append(
            Finding("spirit", "gate" if grown else "note", None, *s.spirit)
        )
    return gates, list(dict.fromkeys(warnings))


def _missing(f: Facts, s: SlotFacts) -> list[str]:
    resists = s.resists or {}
    measured = s.measured or {}
    checks = {
        "level": f.level is None or f.required_level is None,
        "attributes": any(
            a not in (s.attributes or {}) or a not in (s.attributes_unaided or {})
            for a in ATTRIBUTES
        ),
        "spirit": s.spirit is None,
        "resists": any(e not in resists for e in RESISTS)
        or any(resists[e].cap is None for e in RESISTS[:3] if e in resists),
        "movement": s.movement_pct is None,
        "side_numbers": any(measured.get(k, (None, None)) == (None, None) for k in MEASURED),
        "extra_skills": s.extras is None
        or any(v is None and skill not in s.extra_stops for skill, v in s.extras.items()),
        "unread": f.new_unread is None or s.worn_unread is None,
        "conditions": f.new_conditions is None or s.worn_conditions is None,
        "sockets": f.empty_sockets is None,
        "quality": f.lower_quality is None,
        "grants": f.grants is None or s.lost_grants is None,
        "gear_age": f.gear_level is None,
        "calibration": f.calibration_mismatch is None,
    }
    return [name for name, missing in checks.items() if missing]


def _solid_ground(f: Facts, s: SlotFacts, wanted: bool) -> bool:
    """What any Sure needs, whatever it rests on."""
    return (
        f.level is not None
        and f.required_level is not None
        and f.gear_level is not None
        and f.level - f.gear_level <= TUNING["stale_gear_levels"]
        and s.attributes is not None
        and s.attributes_unaided is not None
        and all(s.attributes.get(a, (1, 1))[0] == 0 for a in ATTRIBUTES)
        and all(s.attributes_unaided.get(a) == s.attributes.get(a) for a in ATTRIBUTES)
        and s.spirit is not None
        and s.spirit[0] == 0
        and not f.calibration_mismatch  # the plan asks for no *known* mismatch
        and not f.old_tree
        and not f.assumed
        and f.other_character is None
        and not s.ignored
        and f.empty_sockets is False
        and f.lower_quality is False
        and f.new_conditions == ()
        and s.worn_conditions == ()
        # either could be a drawback or a gain: departs from plan 6.1 on purpose
        and f.new_unread == ()
        and s.worn_unread == ()
        and not (wanted and f.unvalued_grant)
    )


def _change(before: float | None, after: float | None) -> float | None:
    if before is None:
        return None  # unknown, or new: either way not proof of one side
    if after is None:
        return -math.inf  # gone counts as a loss
    if before:
        return (after - before) / abs(before) * 100
    return math.copysign(math.inf, after) if after else 0.0


def _one_sided(f: Facts, s: SlotFacts, outcome: Outcome) -> bool:
    """Better with nothing measured going down, or Worse with nothing going up."""
    against = -1 if outcome is Outcome.BETTER else 1
    # A skill given up is a loss no number shows
    if outcome is Outcome.BETTER and s.lost_grants != ():
        return False
    if s.extras is None or s.resists is None or s.measured is None or s.extra_falls_back:
        return False
    if any(e not in s.resists or s.resists[e].cap is None for e in RESISTS[:3]):
        return False  # without the cap, a need line could not have been checked
    changes: list[float | None] = [s.dps_pct, s.ehp_pct, s.movement_pct, *s.extras.values()]
    changes += [
        s.resists[e].after - s.resists[e].before if e in s.resists else None for e in RESISTS
    ]
    changes += [_change(*s.measured.get(key, (None, None))) for key in MEASURED]
    for pair, better in ((s.mana_cost, -1), (s.minion_limit, 1)):
        if pair not in (None, (None, None)):
            c = _change(*pair)
            changes.append(None if c is None else c * better)
    return all(c is not None and c * against <= TUNING["rounding"] for c in changes)


def _notes(f: Facts, s: SlotFacts) -> list[Finding]:
    notes = [Finding("ignored", "note", name) for name in s.ignored]
    if f.old_tree:
        notes.append(Finding("old_tree", "note"))
    notes += [Finding("assumed", "note", name, after=n) for name, n in f.assumed.items()]
    for key in MEASURED:
        before, after = (s.measured or {}).get(key, (None, None))
        if before is not None and (after is None or after < before):
            code = "mana" if key.startswith("mana") else "side_loss"
            notes.append(Finding(code, "note", key, before, after))
    before, after = s.mana_cost or (None, None)
    if None not in (before, after) and after > before:
        notes.append(Finding("side_loss", "note", "mana_cost", before, after))
    before, after = s.minion_limit or (None, None)
    if before is not None and (after is None or after < before):
        notes.append(Finding("side_loss", "note", "minion_limit", before, after))
    for skill, pct in (s.extras or {}).items():
        if skill in s.extra_falls_back:
            notes.append(Finding("falls_back", "note", skill[0], after=s.extra_falls_back[skill]))
        elif pct is not None and _counts(pct, TUNING["dead_band_pct"]):
            notes.append(Finding("extra_skill", "note", skill[0], after=pct))
    notes += [Finding("unread", "note", line) for line in (*(f.new_unread or ()),)]
    notes += [Finding("unread", "note", line) for line in (s.worn_unread or ())]
    new = f.new_conditions or ()
    notes += [Finding("condition", "note", name) for name in new]
    notes += [Finding("worn_condition", "note", n) for n in s.worn_conditions or () if n not in new]
    if f.gear_level is not None and f.level is not None:
        if f.level - f.gear_level > TUNING["stale_gear_levels"]:
            notes.append(Finding("old_gear", "note", before=f.gear_level))
    if f.empty_sockets:
        notes.append(Finding("runes", "note", "empty_sockets"))
    if f.lower_quality:
        notes.append(Finding("runes", "note", "quality"))
    if f.corrupted:
        notes.append(Finding("corrupted", "note"))
    if f.calibration_mismatch:
        notes.append(Finding("calibration", "note"))
    notes += [Finding("grants", "note", name) for name in f.grants or ()]
    if f.unvalued_grant:
        notes.append(Finding("grants", "note", f.unvalued_grant))
    return notes + _unchecked(*_missing(f, s))


def _judge(f: Facts, s: SlotFacts, wanted: bool) -> tuple[Answer, float]:
    """The build's answer for one slot, and its net score for choosing between slots."""
    gates, warnings = _shortfalls(f, s)
    warnings += [Finding("grants_lost", "note", name) for name in s.lost_grants or ()]
    warnings += [Finding("comes_off", "note", name) for name in s.emptied]
    if f.other_character is not None:
        warnings.insert(0, Finding("other_character", "note", f.other_character))
    weighed: list[Finding] = []
    changed: list[Finding] = []  # what overruled the weighing
    notes: list[Finding] = []
    sure = False
    if s.stops or s.extra_stops:
        outcome, net = Outcome.WORSE, -math.inf
        names = dict.fromkeys((*s.stops, *(name for name, *_ in s.extra_stops)))
        changed = [Finding("skill_stops", "gate", name) for name in names]
        # by number, not name: an extra copy of the main skill may stop while the main one runs
        sure = all(o.stops and o.dps_pct is None for o in f.slots) and _solid_ground(f, s, wanted)
    else:
        scores = _scores(f.stage, s.dps_pct, s.ehp_pct, s.movement_pct)
        outcome, net = _weigh(scores)
        stable = _stable(f.stage, s, outcome)
        sure = (
            outcome in (Outcome.BETTER, Outcome.WORSE)
            and stable
            and _solid_ground(f, s, wanted)
            and _one_sided(f, s, outcome)
        )
        if s.falls_back:
            back = Finding("falls_back", "note", s.falls_back[0], after=s.falls_back[1])
            warnings.append(back)
            if outcome is not Outcome.WORSE:  # a gain of the other weapon set, not of the item
                outcome, net, sure = Outcome.WORSE, -math.inf, False
                changed = [dataclasses.replace(back, role="gate")]
                warnings.remove(back)
        sign = -1 if outcome is Outcome.WORSE else 1
        weighed = [
            Finding(name, "weighed", after=p)
            for name, p, score in sorted(scores, key=lambda r: -sign * r[2])
        ]
        fell, fixed, notes = _resist_findings(f.stage, s)
        if outcome is Outcome.BETTER and fell:
            outcome, sure = Outcome.TRADE_OFF, False
            changed = [dataclasses.replace(x, role="gate") for x in fell]
            notes += fixed
        elif outcome is Outcome.SAME and fixed and not fell:
            outcome = Outcome.BETTER
            changed = fixed
        else:
            notes += fell + fixed
        if not stable:
            notes.append(Finding("close_call", "note"))

    then = None
    if gates and (wanted or outcome in (Outcome.BETTER, Outcome.TRADE_OFF)):
        outcome, then, sure = Outcome.NOT_YET, outcome, False
        findings = [*gates, *changed, *weighed]
    else:
        findings = [*changed, *weighed, *gates]
    result = Answer(
        outcome,
        certainty=Certainty.SURE if sure else Certainty.LIKELY,
        slot=s.slot,
        then=then,
        findings=(*findings, *warnings, *notes, *_notes(f, s)),
        move_pct=s.movement_pct,
        guide=f.guide,
    )
    return result, net
