"""The "next" row: fixed rules over numbers already known. Pure: no database, engine or Qt."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from poecoach.core.guidepanel import WeakSlot
from poecoach.core.models import BuildStats, QuestRow, SlotView
from poecoach.guide.quests import NO_CHOICE, NOT_DONE


@dataclass(frozen=True)
class NextStep:
    kind: str  # attribute | resist | quests | guide_stats | unread | weakest
    count: str  # "2", "−12%", "3", "0/2"
    label: str  # 3 words or fewer
    target: str  # "stat:dex" | "stat:fire" | "slot:Gloves" | "tab:progress"
    tooltip: str


def next_steps(
    stats: BuildStats | None,
    slots: Sequence[SlotView],
    quests: Sequence[QuestRow],
    weakest: WeakSlot | None = None,
) -> tuple[NextStep, ...]:
    """0 to 3 steps. The order of the rules is the priority; each gives at most one."""
    found = (
        _attribute(stats),
        _resist(stats),
        _quests(quests),
        _guide(slots),
        _unread(slots),
        _weakest(weakest),
    )
    return tuple(step for step in found if step is not None)[:3]


def _attribute(stats: BuildStats | None) -> NextStep | None:
    if stats is None:
        return None
    have = {"str": stats.str_, "dex": stats.dex, "int": stats.int_}
    # max() keeps the first of equal gaps, so ties go str, dex, int
    gap, attr = max(((stats.req.get(a, 0) - have[a], a) for a in have), key=lambda pair: pair[0])
    if gap <= 0:
        return None
    return NextStep(
        "attribute",
        str(gap),
        f"{attr} short",
        f"stat:{attr}",
        f"Needs {stats.req[attr]} {attr.title()}, you have {have[attr]} (PoB)",
    )


def _resist(stats: BuildStats | None) -> NextStep | None:
    if stats is None:
        return None
    # chaos is left out: it stays in the defence table
    gap, element = max(
        ((stats.res_missing.get(e, 0), e) for e in ("fire", "cold", "lightning")),
        key=lambda pair: pair[0],
    )
    if gap <= 0:
        return None
    return NextStep(
        "resist",
        f"−{gap:g}%",
        f"{element} resist",
        f"stat:{element}",
        f"{element.title()} resist is {gap:g}% under the cap (PoB)",
    )


def _quests(quests: Sequence[QuestRow]) -> NextStep | None:
    # point quests are inferred from the act and cannot be set, so they never count
    open_ = [
        q
        for q in quests
        if q.reached and q.kind in ("stat", "choice") and q.value in (NOT_DONE, NO_CHOICE)
    ]
    if not open_:
        return None
    return NextStep(
        "quests",
        str(len(open_)),
        "quest rewards",
        "tab:progress",
        "\n".join(["Not marked as taken:", *(q.label for q in open_)]),
    )


def _guide(slots: Sequence[SlotView]) -> NextStep | None:
    lacking = [
        s
        for s in slots
        if s.mods_missing and s.weapon_set not in (2, 3) and (s.rarity or "").upper() != "UNIQUE"
    ]
    if not lacking:
        return None
    # min() keeps the first of equals, so the last tie-break is slot order
    worst = min(lacking, key=lambda s: (-len(s.mods_missing), len(s.mods_hit)))
    hit = len(worst.mods_hit)
    return NextStep(
        "guide_stats",
        f"{hit}/{hit + len(worst.mods_missing)}",
        "guide stats",
        f"slot:{worst.slot}",
        "\n".join([f"{worst.label} lacks:", *worst.mods_missing]),
    )


def _unread(slots: Sequence[SlotView]) -> NextStep | None:
    # weapons are left out: an empty off-hand is normal with a two-hander
    unread = [s for s in slots if s.source == "unknown" and s.weapon_set is None]
    if not unread:
        return None
    return NextStep(
        "unread",
        str(len(unread)),
        "slots not read",
        f"slot:{unread[0].slot}",
        "\n".join(["Not read yet:", *(s.label for s in unread)]),
    )


def _weakest(weak: WeakSlot | None) -> NextStep | None:
    if weak is None:
        return None
    return NextStep(
        "weakest",
        weak.label,
        "weakest slot",
        f"slot:{weak.slot}",
        "\n".join(["A rare with these would add most:", *weak.stats]),
    )
