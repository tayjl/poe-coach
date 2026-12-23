"""Best stats for one slot of the loaded build (decision-engine plan §5): PoB adds one mod line at a
time to the worn item, and the score of plan §1.2 orders what that changed.

Nothing is cached here or in the worker. A cache key needs all the numbers rest on: the loaded
build's XML with its main skill, the slot, the worn text, level, stage and engine version.
"""

from __future__ import annotations

import re
from collections.abc import Generator
from dataclasses import dataclass

from poecoach.calc.compare import SlotDelta, evaluate
from poecoach.calc.engine import (
    EMPTY_SLOT,
    NO_NUMBERS,
    UNKNOWN_BASE,
    WORN_UNKNOWN,
    EngineClient,
    EngineError,
)
from poecoach.verdict.answer import net_score

MAX_PROBES = 40
MAX_SHOWN = 5
# Lines DPS and EHP never show: left out before the cap, so that they don't use up probes.
_UTILITY = re.compile(r"Rarity of Items|per enemy killed|^Leech |Attribute Requirements")


@dataclass(frozen=True)
class StatGain:
    lines: tuple[str, ...]  # one mod; a hybrid has two or three lines
    dps_pct: float
    ehp_pct: float
    movement_pct: float | None
    score: float


@dataclass(frozen=True)
class Ranking:
    gains: tuple[StatGain, ...]  # best first, at most MAX_SHOWN; () = nothing moves enough
    not_tried: int = 0  # mod groups beyond MAX_PROBES


def _with(text: str, lines: list[str]) -> str:
    # its own section: the last one may be "Corrupted" or a mod header's
    return "\n".join((text.rstrip(), "--------", *lines))


def _unmoved(d: SlotDelta) -> bool:
    changes = (d.dps_pct, d.ehp_pct, d.movement_pct or 0.0)
    return all(c is not None and abs(c) < 1e-6 for c in changes)


def rank_stats(
    client: EngineClient, slot: str, worn_text: str, level: int, stage: str | None
) -> Generator[None, None, Ranking | None]:
    """One PoB call per step. `worn_text` is what the loaded build wears in `slot`. None = can't
    tell: no item there, one PoB doesn't know, another item than the text says, or no stage.
    Other engine problems raise EngineError."""
    if stage is None or not worn_text.strip():
        return None
    try:
        groups = client.mod_groups(slot, level)
        yield
        same = evaluate(client, slot, _with(worn_text, []))
        yield
    except EngineError as e:
        if e.code in (EMPTY_SLOT, UNKNOWN_BASE, WORN_UNKNOWN, NO_NUMBERS):
            return None
        raise
    if not _unmoved(same):
        return None
    lines = [g["lines"] for g in groups if not all(_UTILITY.search(line) for line in g["lines"])]
    tried = lines[: MAX_PROBES - 1]  # putting the worn item back was one
    gains = []
    for mod in tried:
        try:
            d = evaluate(client, slot, _with(worn_text, mod))
        except EngineError as e:
            if e.code != NO_NUMBERS:
                raise
            d = None
        if d and None not in (d.dps_pct, d.ehp_pct) and d.falls_back is None:
            score = net_score(stage, d.dps_pct, d.ehp_pct, d.movement_pct)
            if score > 0:
                gains.append(StatGain(tuple(mod), d.dps_pct, d.ehp_pct, d.movement_pct, score))
        yield
    gains.sort(key=lambda g: -g.score)
    return Ranking(tuple(gains[:MAX_SHOWN]), len(lines) - len(tried))
