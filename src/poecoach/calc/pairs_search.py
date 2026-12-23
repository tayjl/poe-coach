"""What would make this work? (decision-engine plan §3.2): the copied item together with one other
item the player had lately, both swapped in at once."""

from __future__ import annotations

import dataclasses
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from poecoach.calc.compare import SlotDelta, candidate_slots, evaluate
from poecoach.calc.engine import (
    ILLEGAL_SLOT,
    NO_NUMBERS,
    UNKNOWN_BASE,
    WORN_UNKNOWN,
    EngineClient,
    EngineError,
)
from poecoach.core.models import Answer, Outcome
from poecoach.ingest.itemtext import ParsedItem, parse_item
from poecoach.verdict.answer import ATTRIBUTES, answer, net_score
from poecoach.verdict.worn import match_worn

if TYPE_CHECKING:
    from poecoach.verdict.decide import Character, Check, Guide

MAX_CALLS = 24


@dataclass(frozen=True)
class Partner:
    name: str
    text: str
    slots: tuple[str, ...]  # PoB slots it could go in


@dataclass(frozen=True)
class ItemPair:
    """Better together than what is worn now. Always said as "If you still have {partner}"."""

    partner: str
    slot: str  # of the copied item
    partner_slot: str
    dps_pct: float
    ehp_pct: float


def offered(a: Answer) -> bool:
    """Is there something another item could fix? A level is not. Nothing is tried on passives
    only the guide knows of: a pair is judged once, not with and without them."""
    if any(f.code == "assumed" and f.subject == "passives" for f in a.findings):
        return False
    if any(f.code == "level" and f.role == "gate" for f in a.findings):
        return False
    if a.outcome is Outcome.WORSE:
        return bool(a.findings) and a.findings[0].role == "gate"
    return a.outcome in (Outcome.TRADE_OFF, Outcome.NOT_YET)


def _over(both: float, alone: float) -> float:
    return ((1 + both / 100) / max(1 + alone / 100, 1e-9) - 1) * 100


class _Search:
    def __init__(self, client: EngineClient) -> None:
        self.client, self.calls = client, 0

    def swap(self, slot: str, text: str, **how) -> SlotDelta | None:
        """None = the game would not allow it, or PoB doesn't know one of the items
        or has no number for them."""
        self.calls += 1
        try:
            return evaluate(self.client, slot, text, **how)
        except EngineError as e:
            if e.code not in (ILLEGAL_SLOT, WORN_UNKNOWN, UNKNOWN_BASE, NO_NUMBERS):
                raise
            return None


def _judged(
    item: ParsedItem, other: ParsedItem, at: str, d: SlotDelta, who: Character, guide: Guide,
    check: Check,
) -> Answer:  # fmt: skip
    from poecoach.verdict.decide import facts_of  # it imports verdict/certainty.py and calc

    f = facts_of(item, who, guide, None, dataclasses.replace(check, deltas=(d,), rechecks=None))
    (slot,) = f.slots
    if at in who.guide_picks:
        picks = (*slot.emptied_guide_picks, who.guide_picks[at])
        slot = dataclasses.replace(slot, emptied_guide_picks=picks)
    asked = {a: max(i.requirements.get(a, 0) for i in (item, other)) for a in ATTRIBUTES}
    return answer(
        dataclasses.replace(
            f,
            slots=(slot,),
            unique=f.unique or other.rarity.upper() == "UNIQUE",
            required_level=max(f.required_level or 0, d.required_level or 0),
            required_attributes={a: n for a, n in asked.items() if n},
        )
    )


def find_pair(
    client: EngineClient,
    text: str,
    item: ParsedItem,
    first: Answer,
    partners: Sequence[Partner],
    who: Character,
    guide: Guide,
    check: Check,
) -> Generator[None, None, ItemPair | None]:
    """One PoB call per step, at most MAX_CALLS; the first pair that is Better with nothing in the
    way, or None. `check` is the first answer's, on the loaded build; `who.guide_picks` must cover
    the partners' slots too, so that no guide pick is taken off."""
    if not offered(first) or who.stage is None:
        return None
    search = _Search(client)
    extras = tuple((group, index) for _, group, index in check.extras)
    slots = [d.slot for d in check.deltas]
    # weapons only in the set the numbers are about: elsewhere they would seem to change nothing
    weapon_set = check.deltas[0].weapon_set if check.deltas else None
    hands = candidate_slots("Wands", weapon_set) if weapon_set in (1, 2, 3) else slots
    for partner in partners:
        other = parse_item(partner.text)
        if not isinstance(other, ParsedItem) or other.unidentified:
            continue
        # a worn item in another slot is a plain swap, which the first answer already covers
        if match_worn(partner.text, {**who.worn, "copied": text}).kind != "new":
            continue
        alone: dict[str, SlotDelta | None] = {}
        for slot in slots:
            for at in partner.slots:
                if at == slot or (at.startswith("Weapon ") and at not in hands):
                    continue
                if search.calls >= MAX_CALLS:
                    return None
                d = search.swap(slot, "", swaps=((slot, text), (at, partner.text)), extras=extras)
                yield
                if d is None or d.dps_pct is None:
                    continue
                a = _judged(item, other, at, d, who, guide, check)
                if a.outcome is not Outcome.BETTER or a.replaces_guide:
                    continue
                # the partner must not be what does it all
                if at not in alone:
                    if search.calls >= MAX_CALLS:
                        return None
                    alone[at] = search.swap(at, partner.text)
                    yield
                p = alone[at]
                if p is not None and p.dps_pct is not None:
                    if p.ehp_pct is None:
                        continue
                    dps, ehp = _over(d.dps_pct, p.dps_pct), _over(d.ehp_pct, p.ehp_pct)
                    if net_score(who.stage, dps, ehp, None) <= 0:
                        continue
                return ItemPair(partner.name, slot, at, d.dps_pct, d.ehp_pct)
    return None
