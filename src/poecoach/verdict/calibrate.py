"""Calibration (I6): compare the numbers the game shows with the app's, and name the likely cause.

Pure rules, no engine and no DB: `services.calibrate` gathers the inputs. `diff` is app minus
game, so a negative diff means the app is short. Causes are deterministic and ranked, at most 3.
The one thing solved outright is the attribute split (which Attribute node gives which attribute):
it moves no number except the three attributes, so the totals tell us exactly.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from poecoach.core.models import CalCause, CalibrationResult, CalRow, QuestRow

FIELDS = ("life", "es", "mana", "spirit", "fire", "cold", "lightning", "chaos", "str", "dex", "int")
LABELS = {
    "life": "Life",
    "es": "Energy shield",
    "mana": "Mana",
    "spirit": "Spirit",
    "fire": "Fire resistance (as shown)",
    "cold": "Cold resistance (as shown)",
    "lightning": "Lightning resistance (as shown)",
    "chaos": "Chaos resistance (as shown)",
    "str": "Strength",
    "dex": "Dexterity",
    "int": "Intelligence",
}
_RESISTS = ("fire", "cold", "lightning", "chaos")
_DEFAULT_RES_CAP = 75
_ATTRS = ("str", "dex", "int")
_ATTRIBUTE_NODE = 5  # an Attribute node gives +5 to the one chosen
_MAX_CAUSES = 3
# a stat quest label ends "(+10% to Cold Resistance)", "(+30 to Spirit)", "(+20 to maximum Life)"
_EFFECT = re.compile(r"\(\+(\d+)%? to (?:maximum )?(Fire|Cold|Lightning|Chaos|Spirit|Life)\b")


@dataclass(frozen=True)
class Context:
    """What the cause rules know besides the numbers."""

    quests: Sequence[QuestRow] = ()
    unknown_slots: Sequence[tuple[str, str]] = ()  # (slot, label) with no known item
    unspent: int | None = None
    over_budget: int = 0
    unknown_weapon_sets: int = 0
    unknown_attributes: int = 0  # Attribute nodes whose choice isn't known


def clean_readings(readings: Mapping[str, object]) -> dict[str, float]:
    """The user's numbers, or ValueError: known fields only, finite, and only a resistance may be
    below zero."""
    out: dict[str, float] = {}
    for key, value in readings.items():
        if key not in FIELDS:
            raise ValueError(f"unknown stat {key!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key}: {value!r} is not a number")
        if not math.isfinite(value) or (value < 0 and key not in _RESISTS):
            raise ValueError(f"{key}: {value!r} is not a valid reading")
        out[key] = float(value)
    if not out:
        raise ValueError("no readings given")
    return out


def solve_attributes(
    game: Mapping[str, float], app: Mapping[str, float], unknown_nodes: int
) -> dict[str, int]:
    """attribute -> how many unknown nodes it has: every +5 the game shows above the app is one
    node, never more than the nodes with no known choice."""
    left = max(unknown_nodes, 0)
    out: dict[str, int] = {}
    for a in _ATTRS:
        if a not in game or a not in app or left == 0:
            continue
        gap = game[a] - app[a]
        if gap > 0 and gap % _ATTRIBUTE_NODE == 0:
            n = min(int(gap // _ATTRIBUTE_NODE), left)
            out[a] = n
            left -= n
    return out


def attribute_counts(
    game: Mapping[str, float], app: Mapping[str, float], guessed: Mapping[str, int]
) -> dict[str, int] | None:
    """How many Attribute passives give which attribute, when `app` has them as in `guessed` and
    the game shows `game`. None when no choice explains the difference: something else is off."""
    out, left = {}, 0
    for a in _ATTRS:
        gap = game[a] - app[a]
        moved = round(gap / _ATTRIBUTE_NODE)
        # "4% increased Attributes" makes one worth a little more
        if abs(gap - moved * _ATTRIBUTE_NODE) > max(1.0, 0.1 * abs(gap)):
            return None
        out[a] = guessed.get(a, 0) + moved
        left += moved
    return out if left == 0 and min(out.values()) >= 0 else None


def _apply_split(app: dict[str, float], game: Mapping[str, float], split: dict[str, int]) -> None:
    """Move the solved nodes in `app`: out of the attributes where the game shows less (where
    the app had put them), into the ones where it shows more."""
    owed = sum(split.values())
    for a in _ATTRS:
        if owed and a in game and a not in split:
            surplus = app[a] - game[a]
            if surplus > 0 and surplus % _ATTRIBUTE_NODE == 0:
                n = min(owed, int(surplus // _ATTRIBUTE_NODE))
                app[a] -= n * _ATTRIBUTE_NODE
                owed -= n
    for a, n in split.items():
        app[a] += n * _ATTRIBUTE_NODE


def _row(stat: str, game: float, app: float) -> CalRow:
    # Confirmed in game: the PoE2 character panel shows the CAPPED resist, as PoB does. The min()
    # is only a safety net for an uncapped number. BuildStats carries no cap, so the cap is the
    # default or, if the app is above it, the app's own value.
    shown = min(game, max(_DEFAULT_RES_CAP, app)) if stat in _RESISTS else game
    diff = round(app - shown, 2)
    return CalRow(stat, LABELS[stat], game, app, diff, abs(diff) <= max(2.0, 0.01 * shown))


def _effect(label: str) -> tuple[str, int] | None:
    m = _EFFECT.search(label)
    return (m.group(2).lower(), int(m.group(1))) if m else None


def _quest_cause(row: CalRow, quests: Sequence[QuestRow]) -> CalCause | None:
    """A stat off by exactly one quest's reward. diff < 0: the app lacks it, so look at the
    quests it has as not done; diff > 0: the quests it counts as done."""
    if row.diff != int(row.diff):
        return None
    wanted = "not_done" if row.diff < 0 else "done"
    hits = [
        q
        for q in quests
        if q.kind == "stat"
        and q.value == wanted
        and _effect(q.label) == (row.stat, int(abs(row.diff)))
    ]
    if not hits:
        return None
    names = " or ".join(q.label for q in hits[:2])
    n = int(abs(row.diff))
    if row.diff < 0:
        text = f"{row.label} is {n} lower than the game's. Have you done {names}? Mark it done."
    else:
        text = f"{row.label} is {n} higher than the game's. Is {names} really done?"
    return CalCause("missing_quest", text, "open_quests")


def _causes(rows: Sequence[CalRow], ctx: Context) -> tuple[CalCause, ...]:
    off = {r.stat: r for r in rows if not r.ok}
    out: list[CalCause] = []
    resists = [r for r in rows if r.stat in _RESISTS]
    penalty_off = (
        len(resists) == len(_RESISTS)
        and not any(r.ok for r in resists)
        and len({r.diff for r in resists}) == 1
    )
    if penalty_off:
        n = int(abs(resists[0].diff))
        way = "lower" if resists[0].diff < 0 else "higher"
        out.append(
            CalCause(
                "act_penalty",
                f"Every resistance is {n} {way} than the game's: the act's resistance penalty "
                "differs. Check which act the app thinks you are in.",
            )
        )
    for stat in ("life", "spirit", *_RESISTS):
        if stat in off and not (penalty_off and stat in _RESISTS):
            if (cause := _quest_cause(off[stat], ctx.quests)) is not None:
                out.append(cause)
    if ("life" in off or "es" in off) and ctx.unknown_slots:
        slot, label = ctx.unknown_slots[0]
        out.append(
            CalCause(
                "capture_slot",
                f"Life or energy shield is off and your {label} isn't known. Copy it in game.",
                f"capture:{slot}",
            )
        )
    short = any(r.diff < 0 for r in off.values() if r.stat in ("life", "es", "mana", "spirit"))
    if short and ctx.unspent:
        out.append(
            CalCause(
                "unspent_points",
                f"The app is short and you have {ctx.unspent} unspent passive points: "
                "the game may count nodes the app doesn't.",
                "open_tree",
            )
        )
    if off and (ctx.over_budget > 0 or ctx.unknown_weapon_sets > 0):
        out.append(
            CalCause(
                "check_tree",
                "The tree has more nodes than your points, or weapon-set nodes that aren't "
                "known. Check it.",
                "open_tree",
            )
        )
    return tuple(out[:_MAX_CAUSES])


def calibrate(
    game: Mapping[str, float], app: Mapping[str, float], ctx: Context | None = None
) -> CalibrationResult:
    """`game` (cleaned readings) against `app` (the engine's numbers, same keys). Only the stats
    the user gave get a row. A solved attribute split is applied to the app's attribute totals
    first, so a split that explains the numbers leaves those rows ok."""
    ctx = ctx or Context()
    app = dict(app)
    split = solve_attributes(game, app, ctx.unknown_attributes)
    _apply_split(app, game, split)
    rows = tuple(_row(f, game[f], app[f]) for f in FIELDS if f in game and f in app)
    return CalibrationResult(
        rows=rows,
        causes=_causes(rows, ctx),
        attributes_fixed=sum(split.values()),
        ok=all(r.ok for r in rows),
    )
