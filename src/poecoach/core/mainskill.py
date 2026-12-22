"""Which of a build's skills is its main damage skill, or whether the user must say.

It never picks the highest number: that is often a skill the build does not rely on.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from poecoach.ingest.pobxml import read_skill_marks

_PLACEHOLDER = re.compile(r"\{[^}]*\}|%[sd]")


@dataclass(frozen=True)
class SkillDps:
    group: int
    index: int
    id: str
    name: str
    part: str | None = None
    value: float | None = None  # None = PoB has no number
    unit: str | None = None  # "per_s" | "dot" | "per_use" | "per_minion"
    supports: tuple[str, ...] = ()  # gem ids, from the save
    granted: bool = False
    triggered: bool = False


@dataclass(frozen=True)
class MainSkill:
    state: str  # "auto" | "chosen" | "ask" | "missing" | "none"
    main: SkillDps | None = None
    extras: tuple[SkillDps, ...] = ()
    options: tuple[SkillDps, ...] = ()  # everything with a number, best candidates first
    missing: str | None = None  # name of the chosen skill that is gone
    enemy: str | None = None  # "Pinnacle"; None = no boss
    conditions: int = 0  # conditions switched on in the save


@dataclass(frozen=True)
class Listing:
    """The engine's skill list joined with what the save says. A skill's `group` is its position
    in the save, which is what the XML is marked with; `engine_groups` gives the engine's."""

    skills: tuple[SkillDps, ...]
    engine_groups: Mapping[int, int]  # save position -> the engine's
    mark: tuple[int, int]  # (group, index) as the XML has it, maybe past the saved groups
    guess: int  # the group PoB's import would have marked: the first with the most gems
    enemy: str | None
    conditions: int

    def choose(self, stored: Sequence[Mapping] | None) -> MainSkill:
        group = min(self.mark[0], max(self.engine_groups, default=1))  # like PoB
        result = choose(self.skills, (group, self.mark[1]), self.guess, stored)
        return replace(result, enemy=self.enemy, conditions=self.conditions)


def listing(reply: Mapping[str, Any], xml: str) -> Listing:
    """`reply` is EngineClient.skills() for the build `xml`."""
    marks = read_skill_marks(xml)
    skills: list[SkillDps] = []
    engine_groups: dict[int, int] = {}
    # PoB drops a stale granted group only after reading the mark, so a mark counts the save's
    # groups first; a group the save lacks comes after them, past the dropped ones
    dropped = max((r["saved"] - r["group"] for r in reply["skills"] if "saved" in r), default=0)
    for raw in reply["skills"]:
        saved = raw.get("saved")
        group = saved or raw["group"] + dropped
        gems = marks.groups[saved - 1] if saved and saved <= len(marks.groups) else ()
        name = raw["name"]
        if not name or _PLACEHOLDER.search(name):
            gem = next((g for g in gems if g.get("skillId") == raw["id"]), {})
            name = gem.get("nameSpec") or raw["id"]
        engine_groups[group] = raw["group"]
        skills.append(
            SkillDps(
                group=group,
                index=raw["index"],
                id=raw["id"],
                name=name,
                part=raw.get("part"),
                value=raw.get("value"),
                unit=raw.get("unit"),
                supports=tuple(
                    g["gemId"]
                    for g in gems
                    if "SupportGem" in g.get("gemId", "") and g.get("enabled") != "false"
                ),
                granted=bool(raw.get("granted")),
                triggered=bool(raw.get("triggered")),
            )
        )
    sizes = [len(g) for g in marks.groups]
    active = marks.active
    return Listing(
        skills=tuple(skills),
        engine_groups=engine_groups,
        mark=(
            marks.main_group,
            active[min(marks.main_group, len(active)) - 1] if active else 1,
        ),
        guess=sizes.index(max(sizes)) + 1 if sizes else 1,
        enemy=reply.get("enemy"),
        conditions=marks.conditions,
    )


def choose(
    skills: Sequence[SkillDps],
    marked: tuple[int, int] | None,
    guess: int | None,
    stored: Sequence[Mapping] | None,
) -> MainSkill:
    """Resolve the main skill from the save's mark, or from the user's `stored` choice.

    `marked` is the save's (group, index), `guess` the group PoB's import would have marked,
    `stored` the `skills` list of the saved choice (main first). With state "chosen", a set
    `missing` names an extra that was dropped.

    Options order: own untriggered gems first, then more supports, then save order.
    """
    skills = [s if s.value is None or s.value > 0 else replace(s, value=None) for s in skills]
    options = tuple(
        sorted(
            (s for s in skills if s.value is not None),
            key=lambda s: (s.granted or s.triggered, -len(s.supports), s.group, s.index),
        )
    )
    if stored:
        return _from_stored(skills, stored, options)
    if not options:
        return MainSkill("none")

    main = next((s for s in options if (s.group, s.index) == marked), None)
    if main and not (main.granted or main.triggered):
        # A mark that PoB's import could have set by itself says little about the user's intent.
        doubtful = main.group == guess and any(
            s != main
            and not s.granted
            and len(s.supports) >= len(main.supports)
            and _kind(s.unit) == _kind(main.unit)
            and s.value > main.value
            for s in options
        )
        if not doubtful:
            return MainSkill("auto", main, options=options)
    return MainSkill("ask", options=options)


def _kind(unit: str | None) -> str | None:
    return "per_s" if unit == "dot" else unit


def _from_stored(
    skills: list[SkillDps], stored: Sequence[Mapping], options: tuple[SkillDps, ...]
) -> MainSkill:
    main = _match(skills, stored[0])
    if main is None:
        return MainSkill("missing", options=options, missing=stored[0]["name"])
    extras: list[SkillDps] = []
    gone = None
    for want in stored[1:]:
        found = _match(skills, want)
        # Two stored entries can fall on one group once the other group is gone.
        if found is None or found == main or found in extras:
            gone = gone or want["name"]
        else:
            extras.append(found)
    return MainSkill("chosen", main, tuple(extras), options, gone)


def _match(skills: list[SkillDps], want: Mapping) -> SkillDps | None:
    """The skill with the stored id that shares the most supports, then has the fewest extra
    ones. A tie goes to the one still at the stored position with the stored supports. Else
    twins (same supports and number) give the first in save order, and other ties are None."""
    supports = set(want["supports"])

    def fit(s: SkillDps) -> tuple[int, int]:
        return -len(supports & set(s.supports)), len(set(s.supports) - supports)

    same = [s for s in skills if s.id == want["id"]]
    closest = min(map(fit, same), default=None)
    best = sorted((s for s in same if fit(s) == closest), key=lambda s: (s.group, s.index))
    at = (want.get("group"), want.get("index"))
    for s in best:
        if (s.group, s.index) == at and set(s.supports) == supports:
            return s
    alike = {(tuple(sorted(s.supports)), s.value, s.unit) for s in best}
    return best[0] if len(alike) == 1 else None
