"""Compose the PoB2 build XML the engine loads, from our own state (tree, gear, skills, quests).

Pure: no DB, no engine. Everything is validated before any XML is written, because a bad value
costs a lot downstream: a non-numeric `resistancePenalty` fails the whole load with a Lua error,
a mistyped quest key is ignored silently, and a missing `targetVersion` or `nodes` makes PoB load
a default Ranger without a word (the post-load check in `calc/engine.py` catches the last one).

The composer always emits a complete build, because the worker keeps state between loads.
With a base XML (a PoB snapshot) it edits that; without one it writes the S1 bare skeleton.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from importlib import resources

from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.ingest.pobcode import PobCodeError
from poecoach.ingest.pobxml import (
    PobGem,
    SpecData,
    apply_overrides,
    bare_xml,
    penalty_for_act,
    quest_inputs,
    set_resistance_penalty,
    write_build,
    write_quest_inputs,
    write_skills,
    write_spec,
)

NO_CHOICE = "None"  # PoB's "Nothing" entry of a list quest, and its default
_PENALTIES = frozenset(penalty_for_act(act) for act in range(1, 7)) | {penalty_for_act(None)}


class ComposeError(ValueError):
    """The build could not be composed. `code` is stable: callers branch on it, not on the text."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class QuestInput:
    key: str
    kind: str  # stat (boolean) | choice (string)
    options: tuple[str, ...] = ()


@functools.cache
def quest_inputs_by_key() -> dict[str, QuestInput]:
    """The config-driven quests, from data/quests.json (generated from the engine's own data)."""
    raw = json.loads(
        resources.files("poecoach.data").joinpath("quests.json").read_text(encoding="utf-8")
    )
    return {
        q["key"]: QuestInput(q["key"], q["kind"], tuple(q.get("options", ())))
        for q in raw["quests"]
        if q["use_config"]
    }


def _quest_value(q: QuestInput, value: object) -> str | bool:
    """`value` as the input PoB takes for `q`, or ComposeError."""
    if q.kind == "stat":
        if isinstance(value, bool):
            return value
        if value in ("true", "false"):
            return value == "true"
    elif value == NO_CHOICE or value in q.options:
        return str(value)
    raise ComposeError("bad_quest_value", f"{value!r} is not a valid value for {q.key!r}")


def _default(q: QuestInput) -> str | bool:
    return True if q.kind == "stat" else NO_CHOICE  # PoB's own defaults: every stat quest taken


def validate_penalty(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value not in _PENALTIES:
        raise ComposeError(
            "bad_penalty", f"resistancePenalty must be one of {sorted(_PENALTIES)}, got {value!r}"
        )
    return value


def compose_xml(
    *,
    base_xml: str | None = None,
    level: int | None = None,
    spec: SpecData | None = None,
    items: Mapping[str, str] | None = None,
    skills: Sequence[Sequence[PobGem]] | None = None,
    main_socket_group: int | None = None,
    main_active_skill: int | None = None,
    quests: Mapping[str, object] | None = None,
    resistance_penalty: int | None = None,
    valid_nodes: Collection[int] | None = None,
) -> str:
    """The build XML to load.

    Each piece, highest priority first:
    - level, tree (`spec`), skills, main group: what is given, else the base XML's, else a
      bare build needs `level` and `spec` (ComposeError "incomplete").
    - main_active_skill: the 1-based active skill of the main group, else the group's own.
    - items: `items` (slot -> raw text) replace the base XML's slots; a bare build has only these.
    - quests: all 17 inputs are always written. Value = `quests`, else the base XML's own input
      (a PoB import), else PoB's default (stat quest taken, list quest "None").
    - resistancePenalty: `resistance_penalty` (from `penalty_for_act`), else Endgame (-60).
    `valid_nodes` (the layout's ids for the tree version), when given, must contain every node.
    """
    # -- validate everything first --------------------------------------------------------------
    penalty = validate_penalty(-60 if resistance_penalty is None else resistance_penalty)
    known = quest_inputs_by_key()
    given: dict[str, str | bool] = {}
    for key, value in (quests or {}).items():
        if key not in known:
            raise ComposeError("unknown_quest", f"unknown quest input {key!r}")
        given[key] = _quest_value(known[key], value)
    if level is not None and not (isinstance(level, int) and 1 <= level <= 100):
        raise ComposeError("bad_level", f"level must be 1-100, got {level!r}")
    if main_active_skill is not None and (
        isinstance(main_active_skill, bool)
        or not isinstance(main_active_skill, int)
        or main_active_skill < 1
    ):
        raise ComposeError(
            "bad_main_skill", f"main_active_skill must be 1 or more, got {main_active_skill!r}"
        )
    unknown = [s for s in (items or {}) if s not in POB_GEAR_SLOTS]
    if unknown:
        raise ComposeError("unknown_slot", f"unknown PoB slot {unknown[0]!r}")
    if spec is not None:
        every = {*spec.nodes, *(n for ns in spec.weapon_sets.values() for n in ns)}
        every.update(n for ns in spec.attributes.values() for n in ns)
        missing = sorted(n for n in every if valid_nodes is not None and n not in valid_nodes)
        if missing:
            raise ComposeError(
                "unknown_node", f"node {missing[0]} is not in tree {spec.tree_version}"
            )
        if not spec.nodes:
            raise ComposeError("no_nodes", "a build with no allocated nodes loads as a Ranger")
    if base_xml is None and (level is None or spec is None):
        raise ComposeError("incomplete", "a build without a base needs a level and a tree")

    # -- write ----------------------------------------------------------------------------------
    try:
        xml = base_xml if base_xml is not None else bare_xml()
        existing = quest_inputs(xml)
        if spec is not None:
            xml = write_spec(xml, spec)
        if skills is not None:
            xml = write_skills(xml, skills)
        # after the skills: writing them resets every group's active skill
        xml = write_build(
            xml,
            level=level,
            main_socket_group=main_socket_group,
            main_active_skill=main_active_skill,
        )
        if items:
            xml = apply_overrides(xml, dict(items), mark_hands=True)
        inputs: dict[str, str | bool] = {}
        for key, q in known.items():
            if key in given:
                inputs[key] = given[key]
                continue
            try:
                inputs[key] = _quest_value(q, existing[key]) if key in existing else _default(q)
            except ComposeError:  # a stale option text from an older PoB: fall back, don't fail
                inputs[key] = _default(q)
        xml = write_quest_inputs(xml, inputs)
        return set_resistance_penalty(xml, penalty)
    except PobCodeError as e:
        raise ComposeError("bad_base", str(e)) from e
