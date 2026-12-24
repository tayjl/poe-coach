"""Compare one item against the loaded PoB build in every slot it could take (verdict-engine §4.5).

An unknown base makes the worker answer with an error, which surfaces here as `EngineError`:
there is never a zero delta standing in for "could not check".
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from poecoach.calc.engine import ILLEGAL_SLOT, WORN_UNKNOWN, EngineClient, EngineError
from poecoach.calc.slots import ITEM_SLOT_BUILD_IDS, pob_slot

ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")
ATTRIBUTES = ("Str", "Dex", "Int")
# verdict/answer.py MEASURED name -> the worker's output key
_MEASURED = {
    "max_hit_physical": "PhysicalMaximumHitTaken",
    "max_hit_fire": "FireMaximumHitTaken",
    "max_hit_cold": "ColdMaximumHitTaken",
    "max_hit_lightning": "LightningMaximumHitTaken",
    "max_hit_chaos": "ChaosMaximumHitTaken",
    "mana": "Mana",
    "mana_regen": "ManaRegenRecovery",
    "life_regen": "LifeRegenRecovery",
    "es_recharge": "EnergyShieldRecharge",
    "leech": "LifeLeechRateTotal",
    "stun_threshold": "StunThreshold",
}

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
        "Quarterstaves",
        "Traps",
        "Fishing Rods",
        "Bows",
        "Crossbows",
        "Talismans",
        "Two Hand Swords",
        "Two Hand Axes",
        "Two Hand Maces",
    }
)
_OFFHAND_CLASSES = frozenset({"Shields", "Bucklers", "Foci", "Quivers"})


@dataclass(frozen=True)
class SlotDelta:
    slot: str
    dps_pct: float | None  # % change of the main skill's DPS; None = the swap leaves no number
    ehp_pct: float | None  # % change of TotalEHP; None = PoB has no usable number on a side
    life: float  # absolute change
    es: float  # absolute change
    resists: dict[str, int]  # per element, after the swap (capped by PoB, may be negative)
    resist_gap: dict[str, int]  # per element, points still under the cap after the swap
    # The same two before the swap, so a verdict can say whether a gap opened or closed.
    resists_before: dict[str, int] = field(default_factory=dict)
    resist_gap_before: dict[str, int] = field(default_factory=dict)
    # The same swap for the skills asked about, in that order; None = no number
    extras: tuple[float | None, ...] = ()
    # Skills that had a number and have none after the swap, the main skill first
    stops: tuple[str, ...] = ()
    # Everything below is None when PoB did not say. Pairs are (before, after).
    movement_pct: float | None = None
    attributes: dict[str, tuple[int, int]] | None = None  # "str"... -> points short
    attribute_totals: dict[str, int] | None = None  # "str"... -> what the character has after
    spirit: tuple[int, int] | None = None  # points short
    # math.inf = no hit of that type can kill
    measured: dict[str, tuple[float | None, float | None]] | None = None
    mana_cost: tuple[float | None, float | None] | None = None  # per second; higher is worse
    minion_limit: tuple[float | None, float | None] | None = None
    required_level: int | None = None  # of the new item; 0 = none
    new_unread: tuple[str, ...] | None = None  # lines PoB cannot read, or never counts
    new_conditions: tuple[str, ...] | None = None  # PoB names, not true in this build
    grants: tuple[str, ...] | None = None
    worn_unread: tuple[str, ...] | None = None
    worn_conditions: tuple[str, ...] | None = None
    # the same conditions per line that waits for them
    new_condition_lines: tuple[tuple[str, ...], ...] | None = None
    worn_condition_lines: tuple[tuple[str, ...], ...] | None = None
    worn_grants: tuple[str, ...] | None = None
    # points short when an item's own attributes don't count for its own requirement
    attributes_unaided: dict[str, tuple[int, int]] | None = None
    # (name, engine skill group, index) of each asked skill that had a number and has none after
    extra_stops: tuple[tuple[str, int, int], ...] = ()
    lost_grants: tuple[str, ...] | None = None  # skills nothing grants after the swap
    emptied: tuple[str, ...] = ()  # slots the swap takes off besides `slot`
    # Slots whose saved item is in neither side: an off hand that can't be held with the main
    # hand, or an item whose base PoB doesn't know
    ignored: tuple[str, ...] = ()
    # (main skill, weapon set): the skill can't use the new item and runs from that set instead,
    # so the numbers after the swap are that set's and never a gain the item brings
    falls_back: tuple[str, int] | None = None
    # the same for the skills asked about, in the order of `extras`; None = runs where it did
    extra_falls_back: tuple[int | None, ...] = ()
    matched: tuple[str, ...] = ()  # "runes", "quality": what the new item was given of the worn one
    weapon_set: int | None = None  # the main skill's, whose weapon slots are compared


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


def _ehp_pct(before: float, after: float) -> float | None:
    """The worker sends 0 for a missing or infinite EHP, and no real one is 0."""
    return _pct(after - before, before) if before > 0 and after > 0 else None


def _value(stats: dict, key: str) -> float | None:
    return math.inf if key in stats.get("unlimited", ()) else stats.get(key)


def _pair(before: dict, after: dict, key: str) -> tuple[float | None, float | None]:
    return _value(before, key), _value(after, key)


def _facts(res: dict) -> dict:
    """The SlotDelta fields beyond the headline numbers; absent keys stay None."""
    before, after = res["before"], res["after"]
    own = res.get("own_after") or after  # the set the item goes in: what it asks for shows there
    out: dict = {}
    moved = _pair(before, after, "EffectiveMovementSpeedMod")
    if None not in moved:
        out["movement_pct"] = _pct(moved[1] - moved[0], moved[0])
    short = {}
    for a in ATTRIBUTES:
        need, have = _pair(before, own, f"Req{a}"), _pair(before, own, a)
        if None not in (*need, *have):
            short[a.lower()] = tuple(max(0, round(n - h)) for n, h in zip(need, have, strict=True))
    out["attributes"] = short or None
    totals = {a.lower(): _value(own, a) for a in ATTRIBUTES}
    out["attribute_totals"] = {a: round(v) for a, v in totals.items() if v is not None} or None
    unaided = {}
    alone = res.get("unaided") or {}
    for a in ATTRIBUTES:
        more = _pair(alone.get("before") or {}, alone.get("after") or {}, f"Unaided{a}")
        if a.lower() in short and None not in more:
            unaided[a.lower()] = tuple(
                max(x, round(y)) for x, y in zip(short[a.lower()], more, strict=True)
            )
    out["attributes_unaided"] = unaided or None
    spirit = _pair(before, own, "SpiritUnreserved")
    if None not in spirit:
        out["spirit"] = tuple(max(0, round(-v)) for v in spirit)
    measured = {name: _pair(before, after, key) for name, key in _MEASURED.items()}
    if any(v != (None, None) for v in measured.values()):
        out["measured"] = measured
    if (cost := _pair(before, after, "ManaPerSecondCost")) != (None, None):
        out["mana_cost"] = cost
    # PoB reports 0 for minions that Spirit limits (skeletons): that is no limit, not none allowed
    limit = tuple(v or None for v in _pair(before, after, "ActiveMinionLimit"))
    if limit != (None, None):
        out["minion_limit"] = limit
    out["extra_stops"] = tuple(
        (x["name"], x["group"], x["index"]) for x in res.get("extras") or () if x.get("stops")
    )
    if (lost := res.get("lost_grants")) is not None:
        out["lost_grants"] = tuple(lost)
    out["emptied"] = tuple(res.get("emptied") or ())
    out["extra_falls_back"] = tuple(x.get("falls_back") for x in res.get("extras") or ())
    out["ignored"] = tuple(res.get("ignored") or ())
    out["matched"] = tuple(res.get("matched") or ())
    out["weapon_set"] = res.get("weapon_set")
    if back := res.get("falls_back"):
        out["falls_back"] = (back["name"], back["set"])
    if item := res.get("item"):
        new, worn = item["new"], item["worn"]
        out["required_level"] = new.get("level")
        # an empty Lua table arrives as [] or {}: both are an empty tuple
        out["new_unread"] = tuple(new["unread"])
        out["new_conditions"] = tuple(new["conditions"])
        out["grants"] = tuple(new["grants"])
        out["worn_unread"] = tuple(worn["unread"])
        out["worn_conditions"] = tuple(worn["conditions"])
        out["worn_grants"] = tuple(worn["grants"])
        for side, said in (("new", new), ("worn", worn)):
            if (lines := said.get("condition_lines")) is not None:
                out[f"{side}_condition_lines"] = tuple(tuple(names) for names in lines)
    return out


def evaluate(client: EngineClient, slot: str, item_text: str, **how: Any) -> SlotDelta:
    """One PoB call: `item_text` in `slot`. `how` are `EngineClient.eval_item`'s other arguments
    (extras, swaps, conditions, match_worn)."""
    res = client.eval_item(slot, item_text, **{k: v for k, v in how.items() if v})
    before, after, delta = res["before"], res["after"], res["delta"]
    return SlotDelta(
        slot=slot,
        dps_pct=_pct(delta["dps"], before["dps"]) if "dps" in delta else None,
        ehp_pct=_ehp_pct(before["TotalEHP"], after["TotalEHP"]),
        life=delta["Life"],
        es=delta["EnergyShield"],
        resists={e: int(after[f"{e}Resist"]) for e in ELEMENTS},
        resist_gap={e: int(after[f"Missing{e}Resist"]) for e in ELEMENTS},
        resists_before={e: int(before[f"{e}Resist"]) for e in ELEMENTS},
        resist_gap_before={e: int(before[f"Missing{e}Resist"]) for e in ELEMENTS},
        extras=tuple(x["dps_pct"] for x in res.get("extras", ())),
        stops=tuple(res.get("stops", ())),
        **_facts(res),
    )


def nodes_gain(client: EngineClient, nodes: Sequence[int]) -> tuple[float, float]:
    """(DPS, EHP) in % with the passives `nodes` taken as well: one PoB call."""
    res = client.eval_nodes(nodes)
    before, after = res["before"], res["after"]
    ehp = _ehp_pct(before["TotalEHP"], after["TotalEHP"])
    return _pct(after["dps"] - before["dps"], before["dps"]), ehp or 0.0


def compare(
    client: EngineClient,
    item_text: str,
    slots: Sequence[str],
    extras: Sequence[tuple[int, int]] = (),
) -> list[SlotDelta]:
    """One `SlotDelta` per slot, in the order given. Raises `EngineError` if PoB cannot evaluate.

    A slot the game would not allow, or whose worn item PoB doesn't know, is left out; if that is
    every slot, the error is raised.
    A slot where the main skill loses its number (say the swap takes away its weapon) is left
    out too, unless every slot does: then they are all returned with `dps_pct` None.
    """
    out: list[SlotDelta] = []
    refused: EngineError | None = None
    for slot in slots:
        try:
            out.append(evaluate(client, slot, item_text, extras=extras))
        except EngineError as e:
            if e.code not in (ILLEGAL_SLOT, WORN_UNKNOWN):
                raise
            refused = e
    if refused is not None and not out:
        raise refused
    return [d for d in out if d.dps_pct is not None] or out
