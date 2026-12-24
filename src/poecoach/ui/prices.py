"""What an item is worth, in the few words the card and the Loot page have room for."""

from __future__ import annotations

from typing import TYPE_CHECKING

from poecoach.core.models import Confidence, PriceBand, RareTier, Tier
from poecoach.ui.widgets import ago, fmt_big

if TYPE_CHECKING:
    from poecoach.core.guidepanel import UniqueHint

# a guess from the mods alone: never a number, and never called a price
TIERS = {
    Tier.VENDOR: "Vendor it",
    Tier.CHECK: "Maybe worth selling",
    Tier.VALUABLE: "Likely worth selling",
}


def _amount(ex: float) -> str:
    if ex >= 10:
        return fmt_big(ex)
    return f"{ex:.1f}".removesuffix(".0") if ex >= 1 else f"{ex:.2g}"


def worth_text(worth: PriceBand | RareTier | None) -> tuple[str, str]:
    """(the words, a tooltip saying what they rest on); empty when nothing is known."""
    if isinstance(worth, RareTier):
        # we can't tell anything about it: say nothing rather than "maybe"
        if worth.confidence is Confidence.NONE:
            return "", ""
        return TIERS[worth.tier], "\n".join((*worth.reasons, "A guess from its mods, not a price"))
    if worth is None:
        return "", ""
    lines = [f"Lowest listing on {worth.source}, {ago(worth.as_of) or 'time not known'}"]
    if worth.confidence is not Confidence.HIGH:
        lines.append("Few listings or an old price: it may be off")
    sure = "" if worth.confidence is Confidence.HIGH else " · Unsure"
    return f"~{_amount(worth.low)} {worth.unit}{sure}", "\n".join(lines)


GONE = "Can't be found any more"


def hint_parts(hint: UniqueHint | None) -> tuple[str, ...]:
    """What is known about getting a unique: its level, its price, its boss."""
    if hint is None:
        return ()
    if hint.gone:
        return (GONE,)
    said = (f"Lv {hint.level}" if (hint.level or 0) > 1 else "", worth_text(hint.price)[0])
    drops = f"From {' or '.join(hint.drops)}" if hint.drops else ""
    return tuple(text for text in (*said, drops) if text)


def worth_saying(worth: PriceBand | RareTier | None) -> bool:
    """Worth a line on the card without being asked: the player might throw it away."""
    if isinstance(worth, RareTier):
        return worth.tier is Tier.VALUABLE
    return worth is not None and worth.low >= 1
