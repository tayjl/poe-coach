"""Compare one item against the loaded PoB build in every slot it could take (verdict-engine §4.5).

An unknown base makes the worker answer with an error, which surfaces here as `EngineError`:
there is never a zero delta standing in for "could not check".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from poecoach.calc.engine import NO_DPS, EngineClient, EngineError
from poecoach.calc.slots import ITEM_SLOT_BUILD_IDS, pob_slot

ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")

# Item Class lines (as the game prints them). One-hand weapons fit both weapon slots of a set;
# two-handers only the first; off-hands only the second.
_ONE_HAND_CLASSES = frozenset(
    {
        "Wands",
        "Sceptres",
        "Daggers",
        "Claws",
        "Flails",
        "Spears",
        "One Hand Swords",
        "One Hand Axes",
        "One Hand Maces",
    }
)
_TWO_HAND_CLASSES = frozenset(
    {
        "Staves",
        "Bows",
        "Crossbows",
        "Talismans",
        "Two Hand Swords",
        "Two Hand Axes",
        "Two Hand Maces",
    }
)
_OFFHAND_CLASSES = frozenset({"Shields", "Foci", "Quivers"})


@dataclass(frozen=True)
class SlotDelta:
    slot: str
    dps_pct: float  # % change of the main skill's DPS; 0 when the build has none
    ehp_pct: float  # % change of TotalEHP
    life: float  # absolute change
    es: float  # absolute change
    resists: dict[str, int]  # per element, after the swap (capped by PoB, may be negative)
    resist_gap: dict[str, int]  # per element, points still under the cap after the swap
    # The same two before the swap, so a verdict can say whether a gap opened or closed.
    resists_before: dict[str, int] = field(default_factory=dict)
    resist_gap_before: dict[str, int] = field(default_factory=dict)
    # The same swap for the skills asked about, in that order; None = no number
    extras: tuple[float | None, ...] = ()


def _pob(build_id: str) -> str:
    slot = pob_slot(build_id)
    assert slot is not None, build_id
    return slot


def candidate_slots(item_class: str | None, active_weapon_set: int = 1) -> tuple[str, ...]:
    """PoB slots an item of this Item Class could go in; () when none is modelled.

    Only rings and weapons/off-hands are mapped: every other class has one slot and needs no choice.
    """
    if item_class == "Rings":
        return tuple(_pob(b) for b in ITEM_SLOT_BUILD_IDS["ring"])
    n = active_weapon_set - 1 if active_weapon_set in (1, 2, 3) else 0
    first, second = _pob(ITEM_SLOT_BUILD_IDS["weapon"][n]), _pob(ITEM_SLOT_BUILD_IDS["offhand"][n])
    if item_class in _ONE_HAND_CLASSES:
        return (first, second)
    if item_class in _TWO_HAND_CLASSES:
        return (first,)
    if item_class in _OFFHAND_CLASSES:
        return (second,)
    return ()


def _pct(delta: float, before: float) -> float:
    return delta / before * 100 if before else 0.0


def compare(
    client: EngineClient,
    item_text: str,
    slots: Sequence[str],
    extras: Sequence[tuple[int, int]] = (),
) -> list[SlotDelta]:
    """One `SlotDelta` per slot, in the order given. Raises `EngineError` if PoB cannot evaluate.

    A slot where the main skill has no DPS number (say the swap takes away its weapon) is left
    out; if that is every slot, the error is raised.
    """
    out: list[SlotDelta] = []
    no_number: EngineError | None = None
    for slot in slots:
        try:
            res = client.eval_item(slot, item_text, **({"extras": extras} if extras else {}))
        except EngineError as e:
            if not str(e).startswith(NO_DPS):
                raise
            no_number = e
            continue
        before, after, delta = res["before"], res["after"], res["delta"]
        out.append(
            SlotDelta(
                slot=slot,
                dps_pct=_pct(delta["dps"], before["dps"]),
                ehp_pct=_pct(delta["TotalEHP"], before["TotalEHP"]),
                life=delta["Life"],
                es=delta["EnergyShield"],
                resists={e: int(after[f"{e}Resist"]) for e in ELEMENTS},
                resist_gap={e: int(after[f"Missing{e}Resist"]) for e in ELEMENTS},
                resists_before={e: int(before[f"{e}Resist"]) for e in ELEMENTS},
                resist_gap_before={e: int(before[f"Missing{e}Resist"]) for e in ELEMENTS},
                extras=tuple(x["dps_pct"] for x in res.get("extras", ())),
            )
        )
    if no_number is not None and not out:
        raise no_number
    return out


def best(deltas: Sequence[SlotDelta]) -> SlotDelta | None:
    """The slot with the largest gain, where a slot's gain is the larger of its DPS% and EHP%.

    Ties keep the earlier slot (so Ring 1 over Ring 2). None for an empty list.
    """
    return max(deltas, key=lambda d: max(d.dps_pct, d.ehp_pct), default=None)
