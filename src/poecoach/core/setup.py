"""What the app still has to ask before it can follow a character: one thing at a time
(docs/design/easier-plan.md, S4). Pure: no Qt, no database.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from poecoach.core.models import CaptureSlot

if TYPE_CHECKING:  # pairs.py brings the database along
    from poecoach.core.pairs import DetectedCharacter

# In the order they are asked. "who" comes before them and "ready" after.
STEPS = ("guide", "gear", "gems", "engine", "attributes", "check")
# The gear every answer rests on: what the "gear" step asks for
BODY_SLOTS = ("Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt")
SLOTS = ("Weapon 1", "Weapon 2", *BODY_SLOTS)
MAX_CHARACTERS = 4


@dataclass(frozen=True)
class Setup:
    step: str  # who | one of STEPS | ready
    characters: tuple[DetectedCharacter, ...] = ()  # step "who": the likeliest first
    slots: tuple[CaptureSlot, ...] = ()  # what the character wears, less a hand a two-hander takes
    later: frozenset[str] = frozenset()  # still open, and put off by the player
    guide: str = ""  # the name of the guide in use
    has_build: bool = False  # a PoB build: gear, gems and passives are known
    who: str = ""  # the character it is about; empty for step "who"
    gen: int | None = None  # the `pair_gen` it was read under, for what the player answers
    done: bool = False  # it was finished once: what is open now waits until the player wants it

    @property
    def next(self) -> CaptureSlot | None:
        """The slot to copy now."""
        return next((s for s in self.slots if s.state == "needed"), None)

    @property
    def got(self) -> int:
        return sum(s.state != "needed" for s in self.slots)


def next_step(needs: Collection[str], later: Collection[str]) -> str:
    return next((s for s in STEPS if s in needs and s not in later), "ready")


def likeliest(found: Sequence[DetectedCharacter]) -> tuple[DetectedCharacter, ...]:
    """Who the player may be on. The log also names party members, so the player's own come first;
    the others stay, as the game doesn't always say which are theirs."""
    ranked = sorted(found, key=lambda c: (not c.playing, not c.own))  # stable: last seen first
    return tuple(ranked[:MAX_CHARACTERS])
