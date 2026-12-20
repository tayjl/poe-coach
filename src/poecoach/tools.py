"""Plain functions over Services that return JSON-able dicts (the shared layer for CLI/MCP/AI).

Every dict carries ``"schema": "poecoach/1"``. Keys are stable; see README "Command line".
"""

from __future__ import annotations

from typing import Any

from poecoach.core.models import SCHEMA, ActionSource, NextAction
from poecoach.core.services import CardStatus, Services

TOP_PRIORITIES = 3  # per slot, in guide rank order


def status(svc: Services) -> dict[str, Any]:
    """LiveState keys (character, class, level, act, zone, stage_label, ...) plus log_found."""
    return {**svc.live_state().to_dict(), "log_found": svc.log_found}


def evaluate_item(svc: Services, text: str) -> dict[str, Any]:
    """status is a CardStatus value; verdict is a Verdict dict only when status == "verdict"."""
    card = svc.evaluate_item_text(text)
    card = svc.check_item(text, card)  # PoB numbers; falls back to Rough with a reason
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
        lines = sorted(slot.priorities, key=lambda p: p.rank)[:TOP_PRIORITIES]
        if lines:
            text = f"{slot.slot}: " + "; ".join(p.text_raw for p in lines)
            actions.append(NextAction("look_for", text, ActionSource.GUIDE).to_dict())
    return {
        "schema": SCHEMA,
        "stage": cur.label,
        "next_stage": nxt.label if nxt else None,
        "actions": actions,
    }
