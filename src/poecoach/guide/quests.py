"""Quest rewards: the data (from data/quests.json), value validation and the act auto-fill.

Quest keys are only ever taken from quests.json: PoB ignores a mistyped key silently. A stored
value is `done`/`not_done` for a stat quest, or the option text (`None` = nothing picked yet) for a
list quest. The weapon-set point quests have no PoB input, so they are shown but never stored.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from importlib import resources

DONE = "done"
NOT_DONE = "not_done"
NO_CHOICE = "None"  # PoB's own "Nothing" entry of a list quest, and its default


class QuestError(ValueError):
    """A bad quest key or value. `code` is stable: callers branch on it, not on the text."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Quest:
    key: str
    act: int
    area: str
    label: str
    kind: str  # stat | choice | points
    options: tuple[str, ...]
    points: int
    area_level: int = 0
    info: str = ""
    stat: str = ""  # empty for a list quest: its rewards are the options


@functools.cache
def quests() -> tuple[Quest, ...]:
    """All 29 entries, in the engine's order."""
    raw = json.loads(
        resources.files("poecoach.data").joinpath("quests.json").read_text(encoding="utf-8")
    )
    out = []
    for q in raw["quests"]:
        label = f"{q['area']}: {q['info']}"
        if q.get("stat"):
            label += f" ({q['stat']})"
        out.append(
            Quest(
                key=q["key"],
                act=q["act"],
                area=q["area"],
                label=label,
                kind=q["kind"],
                options=tuple(q.get("options", ())),
                points=q["quest_points"],
                area_level=q["area_level"],
                info=q["info"],
                stat=q.get("stat", ""),
            )
        )
    return tuple(out)


def validate(key: str, value: str) -> str:
    """`value` for quest `key`, or QuestError (unknown_quest, no_config_input, bad_quest_value)."""
    q = next((q for q in quests() if q.key == key), None)
    if q is None:
        raise QuestError("unknown_quest", f"{key!r} is not a quest")
    if q.kind == "points":
        raise QuestError(
            "no_config_input", f"{key!r} is a weapon-set point quest; it has no choice"
        )
    ok = (DONE, NOT_DONE) if q.kind == "stat" else (NO_CHOICE, *q.options)
    if value not in ok:
        raise QuestError("bad_quest_value", f"{value!r} is not a valid value for {key!r}")
    return value


def reached(quest: Quest, act: int | None) -> bool:
    """The character is in this quest's act or past it (an unknown act, e.g. endgame, is not)."""
    return act is not None and quest.act <= act


def auto_done(act: int | None) -> dict[str, str]:
    """Stat quests of the acts the character has finished (an act before the current one) -> done.
    Choices stay open: only the player knows what was picked."""
    if act is None:
        return {}
    return {q.key: DONE for q in quests() if q.kind == "stat" and q.act < act}
