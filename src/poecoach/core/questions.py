"""The short questions the app asks in a town or hideout, and what a zone has to offer.

Pure: no Qt, no database. One question at a time, never outside a town, each asked once. A yes only
says what the game's log can't show: which item was put on, and that the player moved on to another
stage of the guide.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.core.models import CardHistoryRow, Lead, Outcome, SlotView, StageView
from poecoach.guide.quests import Quest
from poecoach.verdict.worn import match_worn

FRESH = timedelta(hours=24)  # an item checked before that was decided on long ago


@dataclass(frozen=True)
class Question:
    kind: str  # worn | stage
    name: str  # the item, or the next stage's label
    key: str = ""  # what it is about: the slot, or the stage
    # The number behind the answer. worn: the check's id; stage: how many of its uniques there are.
    # Asked again only for a higher one.
    mark: int = 0
    old: str | None = None  # worn: what is in that slot now
    text: str = ""  # worn: the copied item
    total: int = 0  # stage: how many uniques it wants
    gen: int = 0  # Services.pair_gen it was made under


@dataclass(frozen=True)
class Reward:
    """A permanent quest reward in the zone the player is in."""

    key: str
    who: str  # whom to beat or what to find
    text: str  # the reward; several to pick from are joined with " or "
    choices: int = 0  # how many there are to pick one from


def worn_question(
    cards: Sequence[CardHistoryRow],
    slots: Sequence[SlotView],
    asked: Mapping[str, int],
    now: datetime,
) -> Question | None:
    """The newest item that was better, or that the guide wants, and that isn't worn as far as the
    app knows. `cards` newest first; `asked`: slot -> the newest check asked about there. An item
    checked before the slot's present one came in was compared with something else."""
    worn = {v.slot: v for v in slots if v.item_text}
    texts = {slot: v.item_text for slot, v in worn.items()}
    for card in cards:
        answer = card.verdict.answer if card.verdict else None
        if answer is None or answer.slot not in POB_GEAR_SLOTS or not card.item_text:
            continue
        better = answer.lead is Lead.BUILD and answer.outcome is Outcome.BETTER
        if not better and not (answer.lead is Lead.GUIDE_PICK and answer.guide == "now"):
            continue
        slot, at = answer.slot, _time(card.at, now)
        if at is None or now - at > FRESH or card.id <= asked.get(slot, 0):
            continue
        have = worn.get(slot)
        since = _time(have.at, now) if have else None
        if since is not None and since > at:
            continue
        if match_worn(card.item_text, texts).kind != "new":
            continue
        old = have.name if have else None
        return Question("worn", card.item_name, slot, card.id, old, card.item_text)
    return None


def stage_question(
    now: StageView | None,
    after: StageView | None,
    slots: Sequence[SlotView],
    cards: Sequence[CardHistoryRow],
    asked: Mapping[str, int],
) -> Question | None:
    """Is it time for `after`, a stage only the player can move on to? Once half of the uniques it
    adds are there, worn or copied."""
    if now is None or after is None:
        return None
    before = {n.casefold() for t in now.targets if (n := t.unique_name)}
    wants = {n.casefold() for t in after.targets if (n := t.unique_name)}
    have = {v.name.casefold() for v in slots if v.name and _unique(v.rarity)}
    have |= {c.item_name.casefold() for c in cards if _unique(c.rarity)}
    new, got = wants - before, len(wants & have)
    if not new or 2 * len(new & have) < len(new) or got <= asked.get(after.label, 0):
        return None
    return Question("stage", after.label, after.label, got, total=len(wants))


def rewards_here(
    place: Mapping | None, quests: Sequence[Quest], had: Collection[str]
) -> tuple[Reward, ...]:
    """The rewards of the zone `place` (the log's last one) that aren't in `had`."""
    if not place or not place.get("zone_name") or place.get("kind") != "campaign":
        return ()
    here = _area(place["zone_name"])
    return tuple(
        Reward(
            q.key,
            q.info,
            q.stat or " or ".join(o.replace("\n\t", ", ") for o in q.options),
            len(q.options),
        )
        for q in quests
        if q.act == place.get("act") and _area(q.area) == here and q.key not in had
    )


def _area(name: str) -> str:
    """PoB writes "Isle Of Kin" and "Azak Bog", the game "Isle of Kin" and "The Azak Bog"."""
    return name.casefold().removeprefix("the ").strip()


def _unique(rarity: str | None) -> bool:
    return (rarity or "").upper() == "UNIQUE"


def _time(text: str | None, now: datetime) -> datetime | None:
    try:
        at = datetime.fromisoformat(text or "")
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=now.tzinfo)
