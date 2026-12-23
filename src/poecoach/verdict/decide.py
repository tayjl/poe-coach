"""The verdict decision table (verdict-engine.md §2), pure: no I/O, no engine, no database.

`decide` takes what the services layer has already gathered (parsed item, the rough verdict,
guide status, unique facts, the best PoB slot delta or None, the character level) and returns the
final Verdict with its §3 lines and chips. Row 1 (unidentified) is handled here; row 2 (a copy of
a worn item) never gets a verdict and is decided in `Services` from `match_worn`. Price never
appears: it cannot change a kind.
"""

from __future__ import annotations

import dataclasses
import re

from poecoach.calc.compare import THRESHOLD_PCT, SlotDelta, Weighed, weigh
from poecoach.calc.engine import rough_fallback
from poecoach.calc.slots import pob_slot
from poecoach.core.models import (
    GuideRef,
    Method,
    SnapshotRef,
    UniqueFacts,
    Verdict,
    VerdictKind,
    WornRef,
)
from poecoach.ingest.itemtext import ParsedItem
from poecoach.verdict.explain import (
    closes_phrase,
    numbers_line,
    pct,
    resist_line,
    resist_moves,
    signed,
)

FIX_RESIST_POINTS = 10  # a gap must shrink by this many points for FIX RESISTS
LATER_REACH_LEVELS = 15  # §9.3: a non-guide item is "later" up to this many levels away
STALE_GEAR_LEVELS = 5  # the "Gear from level N" chip
MAX_CHIPS = 3

_DIGITS = re.compile(r"\s*\d+$")
_ATTRIBUTE_NAMES = {"str": "Strength", "dex": "Dexterity", "int": "Intelligence"}


def _shortfalls(delta: SlotDelta) -> tuple[list[str], list[str]]:
    """(new or grown shortfalls, as "71 Strength"; attributes to check by hand).

    Short on both of PoB's readings = short. Short only when an item's own attributes are left
    out = the sources disagree, so it is a thing to check, and an exact number is only claimed
    when the two readings agree."""
    short, check = [], []
    unaided = delta.attributes_unaided or {}
    for key, name in _ATTRIBUTE_NAMES.items():
        before, after = (delta.attributes or {}).get(key, (0, 0))
        low, high = unaided.get(key, (before, after))
        if after > before:
            short.append(f"{'' if high == after else 'at least '}{after} {name}")
        elif high > low:
            check.append(name)
    if delta.spirit is not None and delta.spirit[1] > delta.spirit[0]:
        short.append(f"{delta.spirit[1]} Spirit")
    return short, check


def _and(words: list[str] | tuple[str, ...]) -> str:
    return " and ".join(filter(None, (", ".join(words[:-1]), words[-1])))


def _kind_label(guide_slot: str | None) -> str | None:
    """'Ring' for 'Ring', 'Ring2' or 'Ring 1'; 'Helmet' for 'Helm1'."""
    if not guide_slot:
        return None
    name = pob_slot(guide_slot) or pob_slot(guide_slot + "1") or guide_slot
    return _DIGITS.sub("", name)


def decide(
    item: ParsedItem,
    rough: Verdict,
    *,
    guide: GuideRef | None,
    unique: UniqueFacts | None,
    delta: SlotDelta | None,
    level: int | None,
    legacy_tree: bool = False,
    compared: WornRef | None = None,
    snapshot: SnapshotRef | None = None,
    unavailable: str | None = None,
    replaces: str | None = None,
) -> Verdict:
    """`rough` is `score_item`'s verdict, the fallback. `delta` is None when PoB gave no numbers
    (no build, engine off, error, unknown base); `unavailable` then says why (shown as Rough).
    `replaces` names the worn guide pick (wanted now) that the compared slot holds, if it does."""
    if item.unidentified:  # row 1
        return dataclasses.replace(rough, reason_code="unidentified")

    need = item.requirements.get("level") or (unique.req_level if unique else None)
    lvl_ok = need is None or level is None or need <= level
    g = guide.status if guide is not None and item.rarity.upper() == "UNIQUE" else None
    pob = delta is not None
    # the swap leaves the main skill without a number: that is the answer, not a 0% change
    main_stops = delta is not None and delta.dps_pct is None
    # any chosen skill that stops makes the item worse, whatever the main skill gains
    stops = main_stops or bool(delta and delta.stops)
    names = delta.stops if delta else ()
    stopped = f"Stops {_and(names) if names else 'your main skill'}."
    short, check = _shortfalls(delta) if delta else ([], [])
    dps = (delta.dps_pct or 0.0) if delta else 0.0
    ehp = delta.ehp_pct if delta else 0.0
    opened, closed = resist_moves(delta) if delta else ([], [])
    answer = None if delta is None else Weighed.WORSE if stops else weigh(dps, ehp)[0]
    is_up = answer is Weighed.BETTER
    slot: str | None
    if delta is not None:
        slot = delta.slot
    elif guide is not None and guide.slot and pob_slot(guide.slot):
        slot = pob_slot(guide.slot)
    else:
        slot = rough.slot

    kind: VerdictKind | None = None
    code = reason = ""
    headline_guide = False
    show_numbers = True
    warnings: tuple[str, ...] = ()

    if g == "now" and lvl_ok:  # row 3
        assert guide is not None
        kind, code, headline_guide = VerdictKind.GUIDE_PICK, "guide_now", True
        reason = f"Your guide uses {guide.unique_name} in {slot} at {guide.stage_label}."
        if stops:
            warnings = (stopped,)
        elif answer in (Weighed.WORSE, Weighed.TRADE_OFF):  # §9.1
            lead = (
                f"PoB scores your {slot} higher"
                if answer is Weighed.WORSE
                else f"Trade-off against your {slot}"
            )
            warnings = (f"{lead} (DPS {pct(dps)} · EHP {pct(ehp)}); your guide still picks this.",)
    elif g == "now":  # row 4
        kind, code, headline_guide, show_numbers = VerdictKind.LATER, "guide_now_level", True, False
        reason = f"Your guide uses it now, but it needs level {need}; you're {level}."
    elif g == "later" and not (is_up and not opened and lvl_ok):  # row 5
        assert guide is not None
        kind, code, headline_guide, show_numbers = VerdictKind.LATER, "guide_later", True, lvl_ok
        reach = f" (level {guide.from_level}+)" if guide.from_level else ""
        reason = f"Your guide uses it from {guide.from_stage}{reach}. Keep it."
    elif delta is None:  # row 6: the rough verdict stands
        code = "rough"
    elif stops:
        kind, code, reason = VerdictKind.SKIP, "skill_stops", stopped
    elif is_up and not opened and lvl_ok:  # row 7
        by_dps = dps >= ehp
        kind, code = VerdictKind.UPGRADE, "pob_upgrade"
        reason = f"{pct(dps if by_dps else ehp)} {'DPS' if by_dps else 'EHP'} over your {slot}."
    elif is_up and not opened:  # row 8: needs more levels
        assert need is not None and level is not None
        if need - level <= LATER_REACH_LEVELS:
            kind, code = VerdictKind.LATER, "upgrade_later"
            reason = f"Upgrade at level {need}; you're {level}."
        else:
            kind, code, reason = VerdictKind.SKIP, "needs_level", f"Needs level {need}."
    elif is_up:  # row 9
        kind, code = VerdictKind.SIDEGRADE, "upgrade_opens_gap"
        reason = f"Better, but opens a {opened[0][1]}% {opened[0][0]} gap."
    elif answer is Weighed.TRADE_OFF:
        kind, code = VerdictKind.SIDEGRADE, "trade_off"
        reason = f"{pct(dps)} DPS, {pct(ehp)} EHP."
    elif (
        closed
        and max(b - a for _e, b, a in closed) >= FIX_RESIST_POINTS
        and dps >= -THRESHOLD_PCT
        and ehp >= -THRESHOLD_PCT
    ):  # row 10
        kind, code = VerdictKind.FIX_RESISTS, "fix_resists"
        reason = closes_phrase(*max(closed, key=lambda t: t[1] - t[2])) + "."
    elif abs(dps) < THRESHOLD_PCT and abs(ehp) < THRESHOLD_PCT:  # row 11
        kind, code = VerdictKind.SIDEGRADE, "about_even"
        reason = f"About even with your {slot}."
    elif unique is not None and unique.enabler and unique.used_by_build:  # row 12
        skill = (*unique.grants, *unique.keystones)[0]
        kind, code = VerdictKind.SIDEGRADE, "enabler"
        reason = f"PoB can't value what it grants ({skill}). Check your guide."
    else:  # row 13
        kind, code = VerdictKind.SKIP, "worn_beats"
        reason = f"Your {slot} {compared.rarity if compared else 'item'} beats it."

    # Never tell the player to drop a guide pick: whatever isn't worse or blocked says so instead.
    if (
        replaces
        and answer not in (None, Weighed.WORSE)
        and lvl_ok
        and g != "now"
        and kind is not VerdictKind.LATER
    ):
        kind, code = VerdictKind.SIDEGRADE, "replaces_guide_pick"
        warnings = (f"Replaces your guide pick {replaces}.",)

    if stops and g is not None and stopped not in (*warnings, reason):
        warnings = (*warnings, stopped)
    if short:
        lacking = f"{_and(short)} short"
        if kind in (VerdictKind.UPGRADE, VerdictKind.SIDEGRADE, VerdictKind.FIX_RESISTS):
            kind, code = VerdictKind.LATER, "short"
            reason = f"Not usable yet: {lacking}."
        elif kind is not VerdictKind.SKIP and kind is not None:
            warnings = (*warnings, f"{lacking[0].upper()}{lacking[1:]}.")
    if check and kind is not VerdictKind.SKIP:
        warnings = (*warnings, f"Check {_and(check)}.")
    if delta is not None:
        if delta.emptied:
            warnings = (*warnings, f"Your {_and(delta.emptied)} comes off.")
        if delta.lost_grants:
            warnings = (*warnings, f"You lose {_and(delta.lost_grants)}.")

    if kind is None:
        out = dataclasses.replace(rough, reason_code=code)
    else:
        out = dataclasses.replace(
            rough,
            kind=kind,
            method=Method.POB if pob else Method.ROUGH,
            slot=slot,
            reason=reason,
            reason_code=code,
            warnings=warnings,
            stage_label=(guide.stage_label if guide and guide.stage_label else rough.stage_label),
        )

    lines: list[str] = []
    if delta is not None:
        out = dataclasses.replace(
            out,
            dps_pct=None if main_stops else round(dps, 1),
            ehp_pct=round(ehp, 1),
            life=round(delta.life),
            es=round(delta.es),
            res_after={e.lower(): float(v) for e, v in delta.resists.items()},
            res_gaps={e.lower(): float(v) for e, v in delta.resist_gap.items() if v > 0},
            # The build's real cap before the swap (raised max res), straight from PoB.
            res_gaps_before={
                e.lower(): max(0, int(v))
                for e, v in delta.resist_gap_before.items()
                if e in delta.resists and e in delta.resists_before
            },
            res_deltas={
                e.lower(): float(v - delta.resists_before[e])
                for e, v in delta.resists.items()
                if e in delta.resists_before
            },
        )
        if show_numbers:
            if compared is not None:
                lines.append(f"vs your {compared.slot}: {compared.name} ({compared.rarity})")
            tail = f"EHP {pct(ehp)} · Life {signed(delta.life)} · ES {signed(delta.es)}"
            numbers = f"{stopped[:-1]} · {tail}" if main_stops else numbers_line(delta)
            lines += [numbers, resist_line(delta)]
    if delta is not None and delta.ignored:
        lines.append(
            f"Not counting your saved {_and(delta.ignored)}: can't be held with your main hand."
        )
    if guide is not None and not headline_guide:
        if g == "later":
            lines.append(f"Guide: {guide.unique_name} from {guide.from_stage}")
        elif g == "earlier":
            lines.append(f"Your guide replaced this after {guide.stage_label}.")
        elif g == "not_listed" and code != "enabler":  # example D shows only the unique line
            lines.append(f"Guide: not listed for {_kind_label(guide.slot) or 'this slot'}")
    if unique is not None:
        granted = (*unique.grants, *unique.keystones)
        if unique.used_by_build and granted:
            lines.append(f"Grants {granted[0]} (used by your build)")
    if not lvl_ok and item.rarity.upper() == "UNIQUE":
        lines.append(f"Needs level {need}; you're {level}")

    out = dataclasses.replace(
        out,
        compared_to=compared,
        guide=guide if g is not None else None,
        unique=unique,
        snapshot=snapshot,
        legacy_tree=legacy_tree,
        lines=tuple(lines),
    )
    if delta is None and unavailable:
        out = rough_fallback(out, unavailable)

    chips = []
    if unique is not None and unique.enabler and unique.used_by_build:
        chips.append("Build-enabler")
    if not lvl_ok:
        chips.append(f"Needs level {need}")
    if short:
        chips.append(f"{short[0][0].upper()}{short[0][1:]} short")
    if legacy_tree:
        chips.append("Old 0.5 tree")
    if (
        snapshot is not None
        and snapshot.level_at is not None
        and level is not None
        and level - snapshot.level_at > STALE_GEAR_LEVELS
    ):
        chips.append(f"Gear from level {snapshot.level_at}")
    if item.corrupted:
        chips.append("Corrupted")
    if out.method is Method.ROUGH:
        chips.append("Rough")
    return dataclasses.replace(out, chips=tuple(chips[:MAX_CHIPS]))
