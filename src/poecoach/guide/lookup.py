"""Is a unique listed by the guide for a slot: now, later, earlier, or not at all."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from poecoach.core.models import GuideRef
from poecoach.guide.stages import Family, Stage
from poecoach.ingest.buildfile import Slot

_DIGITS = re.compile(r"\d+$")
_HANDS = ("weapon", "offhand")
_NEAREST = ("now", "later", "earlier", "not_listed")


def slot_kind(slot_id: str) -> str:
    """The slot id without its number: a ring listed for Ring1 fits Ring2."""
    return _DIGITS.sub("", slot_id).lower()


def _matches(slot: Slot, wanted: str, name: str) -> bool:
    if slot.unique_name is None or slot.unique_name.casefold() != name:
        return False
    # The number of a hand is its weapon set, so it counts; a bare "Weapon" takes any set.
    if slot_kind(wanted) in _HANDS and wanted[-1:].isdigit():
        return slot.slot.lower() == wanted.lower()
    return slot_kind(slot.slot) == slot_kind(wanted)


def guide_status(
    family: Family, stage: Stage | None, slot_prefix: str, unique_name: str, level: int | None
) -> GuideRef:
    """Where the guide puts `unique_name` in a slot, relative to `stage` and `level`.

    `level` None skips the interval check (every listing in the stage counts as now).
    """
    name = unique_name.casefold()
    if stage is None:
        return GuideRef("not_listed", slot_prefix, unique_name)

    later: list[tuple[int, int, Stage, int, Slot]] = []
    earlier: list[Stage] = []
    for st in family.stages:
        for s in st.build.slots:
            if not _matches(s, slot_prefix, name):
                continue
            start, end = s.level_interval or (st.lvl_min, st.lvl_max)
            if st.ordinal == stage.ordinal:
                if s.level_interval is None or level is None or start <= level <= end:
                    return GuideRef("now", s.slot, s.unique_name, stage.label)
                if level < start:
                    later.append((st.ordinal, start, st, start, s))
                else:
                    earlier.append(st)
            elif st.ordinal > stage.ordinal:
                later.append(
                    (
                        st.ordinal,
                        start,
                        st,
                        s.level_interval[0] if s.level_interval else st.lvl_min,
                        s,
                    )
                )
            else:
                earlier.append(st)
    if later:
        _o, _l, st, from_level, s = min(later, key=lambda t: t[:2])
        return GuideRef("later", s.slot, s.unique_name, stage.label, st.label, from_level)
    if earlier:  # `from_stage` is then the last stage that lists it
        last = max(earlier, key=lambda st: st.ordinal)
        return GuideRef("earlier", slot_prefix, unique_name, stage.label, last.label)
    return GuideRef("not_listed", slot_prefix, unique_name, stage.label)


def guide_place(
    family: Family, stage: Stage | None, slots: Sequence[str], unique_name: str, level: int | None
) -> tuple[GuideRef, bool]:
    """`guide_status` over `slots`, the `.build` ids an item can go in (both hands of the weapon
    set for a one-hander), and True if the guide wants it now but only in another weapon set."""

    def nearest(ids: Iterable[str]) -> GuideRef:
        found = (guide_status(family, stage, i, unique_name, level) for i in ids)
        return min(found, key=lambda ref: _NEAREST.index(ref.status))

    here = nearest(slots)
    kinds = dict.fromkeys(_DIGITS.sub("", s) for s in slots if slot_kind(s) in _HANDS)
    if here.status == "now" or not kinds:
        return here, False
    anywhere = nearest(kinds)
    if _NEAREST.index(anywhere.status) < _NEAREST.index(here.status):
        here = anywhere
    return here, here.status == "now"
