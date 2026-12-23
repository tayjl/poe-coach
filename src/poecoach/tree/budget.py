"""Passive point budgets: the F8 formula (PoB2 `Build.lua` EstimatePlayerProgress) plus the
weapon-set pool the log shows. Pure, no Qt.

The log gives the points a character was *told about* (`You have received N ... Points`), so a
log that started late undercounts. Callers decide whether that matters; this module only does
the arithmetic.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

from poecoach.guide import quests as quests_mod

ASC_MAX = 8  # ascendancy points
_LEVEL_CAP = 100
_BASE_POINTS = 99  # the main passive points PoB allows at level 100, before quest and extra points


@cache
def _acts() -> tuple[tuple[int, int], ...]:
    """PoB's acts table: index i is act i + 1 -> (area level, weapon-set points of its quests and
    every act before it). Act 1 is (1, 0)."""
    table: dict[int, list[int]] = {1: [1, 0]}
    for q in quests_mod.quests():
        if q.kind != "points":
            continue
        i = q.act + 1
        if i not in table:
            table[i] = [q.area_level, q.points + table[i - 1][1]]
        else:
            table[i][0] = max(table[i][0], q.area_level)
            table[i][1] += q.points
    return tuple((v[0], v[1]) for _, v in sorted(table.items()))


def points_by_level(level: int) -> int:
    """Main-tree passives a character of `level` can have taken, its quests done as PoB expects."""
    return level - 1 + max(points for area, points in _acts() if area <= level)


def max_weapon_set_points() -> int:
    """Weapon-set points from all quests (PoB's `maxWeaponSets`)."""
    return _acts()[-1][1]


def max_points(extra: int = 0) -> int:
    """The most main-tree nodes PoB allows (`99 + maxWeaponSets + extra`)."""
    return _BASE_POINTS + max_weapon_set_points() + extra


def shared_weapon_set_points(used: Sequence[int]) -> int:
    """Points PoB deducts for nodes that sit in more than one weapon set: each set's count
    beyond the busiest set's (a node in every set is paid once)."""
    return sum(used) - max(used, default=0)


def estimate_level(points_used: int, shared: int = 0, extra: int = 0) -> tuple[int, int]:
    """(character level, act) PoB's tree header estimates for `points_used` main-tree nodes
    (not counting ascendancy), `shared` from `shared_weapon_set_points` and `extra` points
    from mods."""
    acts = _acts()
    act = 0
    while True:
        act += 1
        level_floor, quest_points = acts[act - 1]
        level = min(max(points_used + 1 - quest_points - extra - shared, level_floor), _LEVEL_CAP)
        if act == len(acts) or level <= acts[act][0]:
            return level, act


@dataclass(frozen=True)
class Budget:
    points_total: int | None  # main points known from the level and the log; None: no level
    points_used: int  # regular nodes the main points pay for
    pool_used: int  # regular nodes beyond them, paid from the weapon-set pool
    ws_total: int
    asc_used: int
    unspent: int | None
    over_budget: int  # regular nodes beyond main points and pool together


def budget(
    level: int | None,
    logged_points: int,
    logged_ws_points: int,
    regular_used: int,
    asc_used: int = 0,
    extra: int = 0,
) -> Budget:
    """main = level - 1 + logged `Passive Skill Points` + extra; the weapon-set pool is the
    logged `Weapon Set Passive Skill Points`. Regular nodes beyond main fall into the pool, and
    past both they are `over_budget`."""
    if level is None:
        return Budget(None, regular_used, 0, logged_ws_points, asc_used, None, 0)
    total = max(level, 1) - 1 + logged_points + extra
    beyond = max(regular_used - total, 0)
    pool = min(beyond, logged_ws_points)
    return Budget(
        points_total=total,
        points_used=regular_used - beyond,
        pool_used=pool,
        ws_total=logged_ws_points,
        asc_used=asc_used,
        unspent=max(total - regular_used, 0),
        over_budget=beyond - pool,
    )
