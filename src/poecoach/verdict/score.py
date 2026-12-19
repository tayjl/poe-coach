"""Rough verdict for one parsed item against the current guide stage (method ``rough``).

There is no snapshot of the worn gear yet, so "better than what I wear" cannot be judged.
The kind comes from how much of the guide's ranked priority list for the slot the item
covers (calc.heuristic: weight 1/rank, so the first line is worth the most):

- unidentified item                                   -> unknown (mods are hidden)
- guide has no slot entry, or no readable priorities  -> unknown (unless it fixes resists)
- UPGRADE      coverage >= 0.50 and at least min(2, readable priorities in the slot) matched
- SIDEGRADE    coverage >= 0.25 and at least 1 priority matched
- FIX_RESISTS  less coverage, but the item adds >= 30 total fire+cold+lightning resistance
- SKIP         everything else

Warnings (never change the kind): unidentified, corrupted, level requirement above the
character's level. ``res_deltas`` is what the item itself gives, not a change against gear.
``dps_pct`` and ``ehp_pct`` stay None: exact numbers need the PoB engine.
"""

from __future__ import annotations

from poecoach.calc.heuristic import (
    SlotMatch,
    best_match,
    is_gear,
    resist_totals,
    stage_slots_for,
)
from poecoach.core.models import Method, Verdict, VerdictKind
from poecoach.guide.stages import Stage
from poecoach.ingest.itemtext import ParsedItem

UPGRADE_COVERAGE = 0.50
UPGRADE_MIN_MATCHES = 2
SIDEGRADE_COVERAGE = 0.25
FIX_RESISTS_MIN_TOTAL = 30


def _names(match: SlotMatch) -> str:
    return " and ".join(line.text_raw for line in match.matched[:2])


def _warnings(item: ParsedItem, level: int | None) -> tuple[str, ...]:
    out = []
    if item.unidentified:
        out.append("Unidentified: its mods are hidden, so identify it for a real verdict.")
    if item.corrupted:
        out.append("Corrupted: it cannot be modified further.")
    need = item.requirements.get("level")
    if need is not None and level is not None and need > level:
        out.append(f"Needs level {need}; you are level {level}.")
    return tuple(out)


def score_item(item: ParsedItem, stage: Stage, level: int | None = None) -> Verdict:
    """Verdict for a gear item against `stage`. `level` is the character's level, if known."""
    if not is_gear(item):
        raise ValueError("score_item needs a gear item")
    warnings = _warnings(item, level)
    label = item.slot

    def verdict(
        kind: VerdictKind,
        reason: str,
        slot: str | None = None,
        res_deltas: dict[str, float] | None = None,
    ) -> Verdict:
        return Verdict(
            kind=kind,
            method=Method.ROUGH,
            slot=slot or item.slot,
            res_deltas=res_deltas or {},
            reason=reason,
            warnings=warnings,
            stage_label=stage.label,
        )

    if item.unidentified:
        return verdict(VerdictKind.UNKNOWN, "Identify it first; its mods are hidden.")

    res = resist_totals(item)
    slots = stage_slots_for(item, stage)
    if not slots:
        reason = f"Your guide has no {label} entry at this stage."
        return verdict(VerdictKind.UNKNOWN, reason, None, res)

    match = best_match(item, slots)
    assert match is not None  # slots is not empty
    res_total = sum(res.get(e, 0.0) for e in ("fire", "cold", "lightning"))
    matches = f"Matches {_names(match)} from your guide."

    needed = min(UPGRADE_MIN_MATCHES, match.mappable)  # a one-priority slot can still be an upgrade
    if match.coverage >= UPGRADE_COVERAGE and len(match.matched) >= needed:
        return verdict(VerdictKind.UPGRADE, matches, match.slot, res)
    if match.coverage >= SIDEGRADE_COVERAGE and match.matched:
        return verdict(VerdictKind.SIDEGRADE, matches, match.slot, res)
    if res_total >= FIX_RESISTS_MIN_TOTAL:
        reason = f"Adds {res_total:g}% elemental resistance but few of your guide's {label} picks."
        return verdict(VerdictKind.FIX_RESISTS, reason, match.slot, res)
    if match.mappable == 0:
        reason = f"Your guide lists no readable {label} priorities."
        return verdict(VerdictKind.UNKNOWN, reason, match.slot, res)
    if match.matched:
        reason = f"Only matches {_names(match)}, a low priority in your guide."
    else:
        reason = f"Matches none of your guide's {label} priorities."
    return verdict(VerdictKind.SKIP, reason, match.slot, res)
