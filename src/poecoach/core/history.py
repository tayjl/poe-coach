"""Level and death history of one character, from its ``log_events`` rows. Pure."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class LevelPoint:
    at: str  # log time, local, ISO, no zone
    level: int


@dataclass(frozen=True)
class LevelHistory:
    points: tuple[LevelPoint, ...] = ()
    deaths: tuple[str, ...] = ()  # times, same format
    from_start: bool = False  # first point is level 2: nothing missing before it


def level_history(rows: Iterable[tuple[str, str, dict]]) -> LevelHistory:
    """Fold ``(ts, kind, payload)`` rows of one character name, ordered by day then id."""
    points: list[LevelPoint] = []
    deaths: list[str] = []
    for ts, kind, payload in rows:
        if not isinstance(payload, dict):
            continue
        if kind == "death":
            deaths.append(ts)
        elif kind == "level":
            level = payload.get("level")
            if type(level) is not int:
                continue
            if points and level == points[-1].level:
                continue
            if points and level < points[-1].level:
                # The name was reused: everything so far belongs to the old character.
                points.clear()
                deaths.clear()
            points.append(LevelPoint(ts, level))
    return LevelHistory(tuple(points), tuple(deaths), bool(points) and points[0].level == 2)
