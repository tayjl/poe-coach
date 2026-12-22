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

from poecoach.calc.compare import SlotDelta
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
)

THRESHOLD_PCT = 3.0  # architecture §1: DPS or EHP moving by this much is a real change
FIX_RESIST_POINTS = 10  # a gap must shrink by this many points for FIX RESISTS
LATER_REACH_LEVELS = 15  # §9.3: a non-guide item is "later" up to this many levels away
STALE_GEAR_LEVELS = 5  # the "Gear from level N" chip
MAX_CHIPS = 3

_DIGITS = re.compile(r"\s*\d+$")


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
) -> Verdict:
    """`rough` is `score_item`'s verdict, the fallback. `delta` is None when PoB gave no numbers
    (no build, engine off, error, unknown base); `unavailable` then says why (shown as Rough)."""
    if item.unidentified:  # row 1
        return dataclasses.replace(rough, reason_code="unidentified")

    need = item.requirements.get("level") or (unique.req_level if unique else None)
    lvl_ok = need is None or level is None or need <= level
    g = guide.status if guide is not None and item.rarity.upper() == "UNIQUE" else None
    pob = delta is not None
    dps = delta.dps_pct if delta else 0.0
    ehp = delta.ehp_pct if delta else 0.0
    opened, closed = resist_moves(delta) if delta else ([], [])
    is_up = pob and (dps >= THRESHOLD_PCT or ehp >= THRESHOLD_PCT)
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
        if pob and dps <= -THRESHOLD_PCT and ehp <= -THRESHOLD_PCT:  # §9.1
            warnings = (
                f"PoB scores your {slot} higher (DPS {pct(dps)} · EHP {pct(ehp)}); "
                "your guide still picks this.",
            )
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
            dps_pct=round(dps, 1),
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
            lines += [numbers_line(delta), resist_line(delta)]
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
