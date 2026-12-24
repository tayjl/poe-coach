"""The certainty checks: a few more PoB calls for the slot the first answer chose (decision-engine
plan §2, §4). They add what would change the answer, and may make it Sure; the answer itself
never changes here.

`second_pass` asks PoB, `settle` (pure, called by verdict/decide.py) puts the result in the answer.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Generator, Iterable, Mapping
from dataclasses import dataclass
from itertools import chain, zip_longest
from typing import TYPE_CHECKING

from poecoach.calc.compare import SlotDelta, evaluate
from poecoach.calc.engine import NO_NUMBERS, NO_SWITCH, EngineClient, EngineError
from poecoach.core.models import Answer, Certainty, Finding, Outcome
from poecoach.ingest.itemtext import ParsedItem
from poecoach.verdict.answer import Facts, answer

if TYPE_CHECKING:
    from poecoach.verdict.decide import Check

MAX_CALLS = 4
_QUALITY = re.compile(r"^Quality: ?\+?(\d+)", re.MULTILINE)
_RUNE = re.compile(r"\(rune\)|\{rune\}|^Rune: (?!None)", re.MULTILINE)  # game copy or PoB's text
# Not yet is about what blocks the item, not about how good it is: never compared with these.
_WEIGHED = (Outcome.BETTER, Outcome.WORSE, Outcome.TRADE_OFF, Outcome.SAME)
_SAME_AS_WORN = {"runes": "empty_sockets", "quality": "quality"}  # matched -> the note it answers


@dataclass(frozen=True)
class Recheck:
    name: str | None  # the PoB condition that was true; None = with the worn runes and quality
    delta: SlotDelta


def quality(text: str) -> int:
    found = _QUALITY.search(text)
    return int(found[1]) if found else 0


def empty_sockets(item: ParsedItem) -> bool | None:
    """The game never says a socket is empty, and prints two equal runes as one line."""
    if not item.sockets or len(item.runes) >= item.sockets:
        return False
    return None if item.runes else True


def _lines(
    lines: tuple[tuple[str, ...], ...] | None, names: tuple[str, ...] | None
) -> tuple[tuple[str, ...], ...]:
    return tuple((name,) for name in names or ()) if lines is None else lines


def asks(item: ParsedItem, delta: SlotDelta, worn: Mapping[str, str]) -> tuple[str | None, ...]:
    """What to ask PoB again about this swap (`Recheck.name`s); () = the first answer is final.
    Nothing brings back a skill the swap stops."""
    if None in (delta.dps_pct, delta.ehp_pct) or delta.extra_stops or delta.falls_back:
        return ()
    held = "" if delta.slot in delta.ignored else worn.get(delta.slot, "")
    out: list[str | None] = []
    if held and not item.corrupted and not item.mirrored:
        runes = empty_sockets(item) and _RUNE.search(held)
        if runes or quality(held) > (item.quality or 0):
            out.append(None)
    # the first condition of every line, then the second of each: one line may wait for many
    lines = (*_lines(delta.new_condition_lines, delta.new_conditions),
             *_lines(delta.worn_condition_lines, delta.worn_conditions))  # fmt: skip
    out += dict.fromkeys(name for name in chain(*zip_longest(*lines)) if name)
    return tuple(out[:MAX_CALLS])


def second_pass(
    client: EngineClient,
    text: str,
    item: ParsedItem,
    check: Check,
    first: Answer,
    worn: Mapping[str, str],
) -> Generator[None, None, Check]:
    """At most one PoB call per step; returns `check` with the rechecks, for `decide`. The build
    `check` was made on must be the loaded one at every step. What PoB can't answer is left out."""
    found: list[Recheck] = []
    delta = next((d for d in check.deltas if d.slot == first.slot), None)
    extras = tuple((group, index) for _, group, index in check.extras)
    for name in asks(item, delta, worn) if delta else ():
        how = {"conditions": (name,)} if name else {"match_worn": True}
        try:
            found.append(Recheck(name, evaluate(client, delta.slot, text, extras=extras, **how)))
        except EngineError as e:
            if e.code not in (NO_SWITCH, NO_NUMBERS):
                break
        yield
    return dataclasses.replace(check, rechecks=tuple(found))


def _improves(old: Outcome, new: Outcome) -> bool:
    if new is Outcome.BETTER:
        return old is not Outcome.BETTER
    return old is Outcome.WORSE and new in (Outcome.TRADE_OFF, Outcome.SAME)


def _moves(d: SlotDelta) -> list[float | None]:
    """Every change of the swap that PoB has a number for."""
    pairs = [*(d.measured or {}).values(), d.mana_cost, d.minion_limit, d.spirit]
    pairs += [*(d.attributes or {}).values()]
    pairs += [(before, d.resists.get(e)) for e, before in d.resists_before.items()]
    out = [d.dps_pct, d.ehp_pct, d.movement_pct, d.life, d.es, *d.extras]
    for before, after in (p or (None, None) for p in pairs):
        if before == after:  # both may be None, or without limit
            out.append(0.0)
        else:  # nan is like nothing else: a number that comes or goes is a difference
            out.append(math.nan if None in (before, after) else after - before)
    return out


def _idle(base: SlotDelta, again: Iterable[Recheck]) -> set[str]:
    """Conditions that change nothing here when true, say of a line for bows on a mace build. Only
    where a line waits for that alone: with two, both may have to be true."""
    lines = (*(base.new_condition_lines or ()), *(base.worn_condition_lines or ()))
    names = {name for line in lines for name in line}
    names -= {name for line in lines if len(line) > 1 for name in line}
    now = _moves(base)
    return {r.name for r in again if r.name in names and _alike(now, _moves(r.delta))}


def _alike(now: list[float | None], then: list[float | None]) -> bool:
    return len(now) == len(then) and all(
        a is b is None or None not in (a, b) and math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
        for a, b in zip(now, then, strict=True)
    )


def _conditions_met(f: Facts) -> Facts:
    slots = tuple(dataclasses.replace(s, worn_conditions=()) for s in f.slots)
    return dataclasses.replace(f, slots=slots, new_conditions=())


def _sure(first: Answer, base: Facts, again: Mapping[str | None, Facts]) -> bool:
    """Would it be Sure whether the condition is true or not? Only for a single condition: two
    could tip the answer together, which nobody asked PoB."""
    slot = next(s for s in base.slots if s.slot == first.slot)
    names = {*(base.new_conditions or ()), *(slot.worn_conditions or ())}
    if len(names) != 1 or not names <= again.keys():
        return False
    both = [answer(_conditions_met(f)) for f in (base, again[names.pop()])]
    return all(b.certainty is Certainty.SURE and b.outcome is first.outcome for b in both)


def settle(
    first: Answer, base: Facts, delta: SlotDelta, again: Iterable[tuple[Recheck, Facts]]
) -> Answer:
    """`first` with what the rechecks showed. `base` is what it was made from, `delta` its swap,
    and each recheck comes with its own facts."""
    again = list(again)
    said: list[Finding] = []
    replaced: set[tuple[str, str | None]] = {
        (code, name)
        for name in _idle(delta, (r for r, _ in again))
        for code in ("condition", "worn_condition")
    }
    for r, facts in again:
        outcome = answer(facts).outcome
        if r.name is None:
            if r.delta.matched and _improves(first.outcome, outcome):
                said.append(Finding(f"runes_{outcome}", "note", "_".join(r.delta.matched)))
                replaced |= {("runes", _SAME_AS_WORN[m]) for m in r.delta.matched}
        elif outcome is not first.outcome and {outcome, first.outcome} <= set(_WEIGHED):
            said.append(Finding(f"condition_{outcome}", "note", r.name))
            replaced |= {("condition", r.name), ("worn_condition", r.name)}
    findings = [f for f in first.findings if (f.code, f.subject) not in replaced]
    leading = [i for i, f in enumerate(findings) if f.role != "note" or f.code == "resist_fixed"]
    at = leading[-1] + 1 if leading else 0
    findings[at:at] = said
    sure = not said and _sure(first, base, {r.name: facts for r, facts in again})
    return dataclasses.replace(
        first,
        findings=tuple(findings),
        certainty=Certainty.SURE if sure else first.certainty,
    )
