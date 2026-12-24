"""Plain sentences for what the engine found: `Verdict.reason` and `warnings`, which the CLI and
agents read. The card has its own, shorter words (ui/answerview.py)."""

from __future__ import annotations

import math
import re

from poecoach.core.models import Answer, Finding, Lead, Outcome

ATTRIBUTES = {"str": "Strength", "dex": "Dexterity", "int": "Intelligence"}

# Every refusal code -> why there is no answer and what to do about it. {} = Finding.subject.
REFUSALS = {
    "unidentified": "Identify it first; its mods are hidden.",
    "no_build": "No gear known yet. Finish setup on the Character tab, "
    "or paste a PoB code (Settings → Pairs).",
    "bad_build": "Path of Building can't load your build.",
    "tree_version": "Path of Building doesn't have your build's passive tree version.",
    "legacy_tree": "Your build is on the old 0.5 tree. Install it in Settings → Engine.",
    "no_engine": "Path of Building isn't installed (Settings → Engine).",
    "timeout": "Path of Building took too long. Copy the item again.",
    "crashed": "Path of Building stopped. Copy the item again.",
    "no_numbers": "Path of Building gave no numbers.",
    "main_skill": "Pick your main skill first.",
    "main_skill_gone": "Your main skill is gone from your build. Pick another.",
    "no_skill": "No damage skill found in your build.",
    "no_dps": "Path of Building has no DPS number for {}.",
    "weapon_set": "It isn't known which weapon set your main skill uses.",
    "other_set": "Your guide wants it in your other weapon set, which isn't compared.",
    "needs_one_hander": "It needs a one-hand weapon beside it, and yours takes two hands.",
    "needs_bow": "It needs a bow, and you aren't wearing one.",
    "illegal_slot": "It can't be held with your main-hand weapon.",
    "unknown_base": "Path of Building doesn't know this base.",
    "worn_unknown": "Path of Building doesn't know the item you're wearing there.",
    "not_compared": "This kind of item isn't compared yet.",
    "unread": "Path of Building can't read this line: {}",
    "grants": "Path of Building has no number for {}, which it grants.",
    "stage": "The answer depends on your level, which isn't known yet.",
    "not_copied": "Copy the gear you wear first: {}.",
    "passives": "The answer depends on passives the game's log doesn't show.",
}
# What the numbers rest on when there is no PoB build and nobody has seen it in the game
ASSUMED = {
    "passives": "Passives taken from your guide, not seen in the game",
    "attributes": "Attribute picks that are a guess",
    "unplaced": "Passives not counted, as nobody knows which",
    "gems": "Your gems aren't confirmed",
    "gear": "Your other weapon set isn't copied",
    "jewels": "Your jewels aren't counted",
}
_COUNTED = ("passives", "attributes", "unplaced")
_HANDS = {
    "Weapon 1": "main hand",
    "Weapon 2": "off hand",
    "Weapon 1 Swap": "main hand of set 2",
    "Weapon 2 Swap": "off hand of set 2",
    "Weapon 1 Set 3": "main hand of set 3",
    "Weapon 2 Set 3": "off hand of set 3",
}
_SIDE_LOSSES = {
    "mana": "mana",
    "mana_regen": "mana regeneration",
    "life_regen": "life regeneration",
    "es_recharge": "energy shield recharge",
    "leech": "life leech",
    "stun_threshold": "stun threshold",
    "minion_limit": "minion limit",
}
_WOULD_BE = {
    "better": "better",
    "worse": "worse",
    "trade_off": "a trade-off",
    "same": "about the same",
}
_MATCHED = {"runes": "runes", "quality": "quality", "runes_quality": "runes and quality"}


def worn_line(slot: str | None, updated: bool) -> str:
    if updated:
        return f"Updated your {slot} from this copy."
    return f"You're wearing this in {slot}."


def signed_pct(x: float) -> str:
    """'+4%', '−1%' (a real minus sign), '0%' when it rounds to nothing. Halves round away from
    zero, as on the card."""
    n = int(math.copysign(math.floor(abs(x) + 0.5), x))
    return f"{'+' if n > 0 else '−' if n < 0 else ''}{abs(n)}%"


def condition(name: str) -> str:
    """PoB's name for a condition in words: "KilledRecently" -> "killed recently", "Enemy:LowLife"
    -> "enemy low life"."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace(":", " ").lower()


def unseen(f: Finding) -> str:
    """The worn gear nobody has copied: "Helmet and 3 more"."""
    more = f" and {f.after - 1:.0f} more" if f.after and f.after > 1 else ""
    return f"{_HANDS.get(f.subject, f.subject)}{more}"


def refusal(f: Finding) -> str:
    text = REFUSALS.get(f.code, REFUSALS["no_numbers"])
    if f.code == "not_copied":
        return text.format(unseen(f))
    return text.format(f.subject or "your main skill")


def sentence(f: Finding) -> str:
    """One finding as a sentence; empty for one that says nothing worth a warning."""
    who = f.subject
    match f.code:
        case "skill_stops":
            return f"Stops {who}."
        case "falls_back":
            return f"{who} can't use it and falls back to weapon set {f.after:.0f}."
        case "level":
            return f"Needs level {f.need:.0f}; you're {f.before:.0f}."
        case "attribute":
            return f"{f.after:.0f} {ATTRIBUTES.get(who, who)} short."
        case "attribute_at_least":
            return f"At least {f.after:.0f} {ATTRIBUTES.get(who, who)} short."
        case "attribute_check":
            return f"Check your {ATTRIBUTES.get(who, who)}: it may be short."
        case "spirit":
            return f"{f.after:.0f} Spirit short."
        case "resist_below_need" | "resist_drop":
            return f"{who.title()} resistance falls to {f.after:.0f}% ({f.need:.0f}% wanted)."
        case "resist_fixed":
            return f"Brings {who} resistance up to {f.after:.0f}%."
        case "comes_off":
            return f"Your {who} comes off."
        case "grants_lost":
            return f"You lose {who}."
        case "mana" | "side_loss":
            if who == "mana_cost":
                return "Raises your mana cost."
            what = _SIDE_LOSSES.get(who) or f"{who.removeprefix('max_hit_')} hit you can survive"
            return f"Lowers your {what}."
        case "extra_skill":
            return f"{who}: {signed_pct(f.after)} DPS."
        case "unread":
            return f"Path of Building doesn't count: {who}"
        case "condition":
            return f"Part of it only counts on this condition: {condition(who)}."
        case "worn_condition":
            return f"Part of your worn item only counts on this condition: {condition(who)}."
        case "condition_better" | "condition_worse" | "condition_trade_off" | "condition_same":
            would = _WOULD_BE[f.code.removeprefix("condition_")]
            return f"It is {would} when this condition is true: {condition(who)}."
        case "runes_better" | "runes_trade_off" | "runes_same":
            would = _WOULD_BE[f.code.removeprefix("runes_")]
            return f"It is {would} with the same {_MATCHED[who]} as your worn item."
        case "ignored":
            return f"Not counted: your saved {who}."
        case "other_character":
            return f"Compared for {who}, not the character you're playing."
        case "old_tree":
            return "Your build is on the old 0.5 tree."
        case "old_gear":
            return f"Your gear is from level {f.before:.0f}."
        case "assumed":
            n = f": {f.after:.0f}" if f.after and who in _COUNTED else ""
            return f"{ASSUMED[who]}{n}."
        case "calibration":
            return "Path of Building and the game disagree about your character."
    return ""


def reason(a: Answer, dps_pct: float | None, ehp_pct: float | None, guide_line: str) -> str:
    """The one line that says why. `guide_line` is used when the guide leads."""
    if a.lead is Lead.GUIDE_PICK:
        return guide_line
    if a.lead is Lead.GUIDE_KEEP:
        return f"It would replace your guide pick {a.replaces_guide}."
    first = a.findings[0] if a.findings else None
    if a.outcome is Outcome.CANT_TELL:
        return refusal(first) if first else REFUSALS["no_numbers"]
    if first is not None and first.role == "gate" and (text := sentence(first)):
        return text
    if dps_pct is None or ehp_pct is None:
        return ""
    where = f" against your {a.slot}" if a.slot else ""
    return f"DPS {signed_pct(dps_pct)} and EHP {signed_pct(ehp_pct)}{where}."


def warnings(a: Answer, said: str) -> tuple[str, ...]:
    """Everything else worth knowing before wearing it, without what `said` already says."""
    out = [refusal(f) if f.role == "refuse" else sentence(f) for f in a.findings]
    return tuple(dict.fromkeys(t for t in out if t and t != said))
