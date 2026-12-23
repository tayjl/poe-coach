"""Plain functions over Services that return JSON-able dicts (the shared layer for CLI/MCP/AI).

Every dict carries ``"schema": SCHEMA``. Keys are stable; see README "Command line".
``TOOLS`` lists them: the CLI's subcommands and the MCP server's tools both come from it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from poecoach.core.models import SCHEMA, ActionSource, NextAction
from poecoach.core.services import CardStatus, Services
from poecoach.guide.lines import look_for

NO_BUILD = "No gear or PoB build saved for this character yet. Add one in the poe-coach app."


def status(svc: Services) -> dict[str, Any]:
    """LiveState keys (character, class, level, act, zone, stage_label, ...) plus log_found.
    ``character`` is the one the user chose in the app, null until then."""
    return {**svc.live_state().to_dict(), "log_found": svc.log_found}


def evaluate_item(svc: Services, text: str) -> dict[str, Any]:
    """status is a CardStatus value; verdict is a Verdict dict only when status == "verdict"."""
    card = svc.evaluate_item_text(text)
    card = svc.check_item(text, card)  # the answer, or "can't tell" with the reason
    if card.verdict is not None and card.verdict.answer is not None:
        card = svc.finish_checks(card)  # what would change it
    return {
        "schema": SCHEMA,
        "status": card.status.value,
        "item_name": card.item_name,
        "item_base": card.item_base,
        "rarity": card.rarity,
        "verdict": card.verdict.to_dict() if card.verdict else None,
        "worn_slot": card.worn_slot,
        "worn_conflict": card.worn_conflict is not None,
        "lines": list(card.lines),
    }


def has_verdict(result: dict[str, Any]) -> bool:
    return result["status"] == CardStatus.VERDICT.value


def guide_next(svc: Services) -> dict[str, Any]:
    """Current and next guide stage plus a "what to look for" list.

    ``actions`` holds one NextAction per slot of the current stage: kind "look_for", source
    "guide", text "<slot>: <top priority>; <next>; ..." (guide rank order). All of stage,
    next_stage and actions are empty (None / []) when the character has no guide.
    """
    pos = svc.guide_position()
    if pos is None:
        return {"schema": SCHEMA, "stage": None, "next_stage": None, "actions": []}
    cur, nxt = pos
    actions = []
    for slot in cur.build.slots:
        if text := look_for(slot):
            actions.append(NextAction("look_for", text, ActionSource.GUIDE).to_dict())
    return {
        "schema": SCHEMA,
        "stage": cur.label,
        "next_stage": nxt.label if nxt else None,
        "actions": actions,
    }


def gear(svc: Services) -> dict[str, Any]:
    """``slots``: one SlotView per worn slot, source "unknown" when nothing is known for it."""
    return {"schema": SCHEMA, "slots": [v.to_dict() for v in svc.character_slots()]}


def stats(svc: Services) -> dict[str, Any]:
    """PoB's numbers for the build as a BuildStats dict, or null with the reason in ``error``."""
    svc.refresh_build_stats()
    found = svc.build_stats()
    return {
        "schema": SCHEMA,
        "stats": found.to_dict() if found else None,
        "error": None if found else svc.build_stats_error() or NO_BUILD,
    }


def next_steps(svc: Services) -> dict[str, Any]:
    """What the app says to do next: up to 3 ``steps``, then the guide's gem and passive changes.
    ``error`` is as in stats(): without PoB's numbers no step is about resistances or attributes.
    """
    error = stats(svc)["error"]
    svc.refresh_page_data()
    page = svc.page_data()
    skills, tree = page.skills, page.tree
    return {
        "schema": SCHEMA,
        "steps": [asdict(s) for s in page.next_steps],
        "skills": None
        if skills is None
        else {"missing": skills.missing, "changes": [asdict(c) for c in skills.changes]},
        "tree": None
        if tree is None
        else {
            "left": tree.left,
            "left_reason": tree.left_reason,
            "next": [asdict(r) for r in tree.next],
            "next_reason": tree.next_reason,
        },
        "error": error,
    }


@dataclass(frozen=True)
class Tool:
    """``name`` over MCP, ``command`` on the command line, the same JSON from both."""

    name: str
    command: str
    summary: str  # for --help
    description: str  # for an AI agent
    call: Callable[..., dict[str, Any]]
    inputs: Mapping[str, str] = field(default_factory=dict)  # required text -> what it is
    read_only: bool = True


TOOLS = (
    Tool(
        "status",
        "status",
        "current character, zone and guide stage",
        "Who the player is and where: the character they chose in poe-coach, its class, level, "
        "act, zone and guide stage. Call it first. A null character means none is chosen yet, "
        "and only the player can choose one, in the app. Other null fields are not known.",
        status,
    ),
    Tool(
        "evaluate_item",
        "item",
        "judge an item against your build and guide",
        "Better or worse? Judges one Path of Exile 2 item against the player's worn gear, build "
        "and guide. Read `verdict.answer`: `outcome` (better, worse, same, trade_off, not_yet, "
        "cant_tell), `certainty` (sure, likely) and `findings`, most important first. "
        "`verdict.reason` says it in words. When `answer` is null or `verdict.method` is not "
        "`pob` there are no Path of Building numbers: say you can't tell if it is better. "
        "`verdict` is null unless `status` is `verdict`. Can take several seconds. The check is "
        "added to the item history in the app; nothing else changes.",
        evaluate_item,
        {"text": "The whole item text, as Ctrl+C in the game copies it, line breaks included."},
        read_only=False,
    ),
    Tool(
        "guide_next",
        "guide next",
        "current/next stage and what to look for",
        "What the player's guide asks for at their current stage: the stage, the one after it, "
        "and per gear slot the stats to look for, best first. It comes from the guide alone and "
        "does not look at what is worn. `stage` is null when no guide stage fits.",
        guide_next,
    ),
    Tool(
        "gear",
        "gear",
        "what the character is wearing",
        "What the player's character wears, slot by slot: the item's name, base, rarity and full "
        "text, when it was read (`at`), and which of the guide's top stats it has (`mods_hit`) or "
        "lacks (`mods_missing`). A slot whose `source` is `unknown` has not been read: that does "
        "not mean it is empty.",
        gear,
    ),
    Tool(
        "stats",
        "stats",
        "your build's numbers from Path of Building",
        "The build's numbers, worked out by Path of Building: life, energy shield, effective hit "
        "pool, DPS of the main skill, resistances and how far each is under its cap, attributes "
        "and more. `stats` is null when there are none, and `error` says why. A null or absent "
        "number is unknown, never 0. Can take several seconds.",
        stats,
    ),
    Tool(
        "next_steps",
        "steps",
        "what to fix next in your build",
        "What to do next: up to three `steps`, most important first (missing attributes, "
        "resistances under the cap, quest rewards not taken, gear that lacks guide stats, slots "
        "not read), then the gem changes (`skills`) and passives (`tree`) the guide wants. If "
        "`error` is set there were no Path of Building numbers, so resistances and attributes "
        "were not checked. Can take several seconds.",
        next_steps,
    ),
)
