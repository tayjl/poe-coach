"""Is a unique listed by the guide for a slot: now, later, earlier, or not at all."""

from __future__ import annotations

import re

from poecoach.core.models import GuideRef
from poecoach.guide.stages import Family, Stage
from poecoach.ingest.buildfile import Slot

_DIGITS = re.compile(r"\d+$")


def slot_kind(slot_id: str) -> str:
    # Ring1/Ring2 and Weapon1/Weapon2 are interchangeable: compare without the number.
    return _DIGITS.sub("", slot_id).lower()


def _matches(slot: Slot, kind: str, name: str) -> bool:
    return (
        slot.unique_name is not None
        and slot.unique_name.casefold() == name
        and slot_kind(slot.slot) == kind
    )


def guide_status(
    family: Family, stage: Stage | None, slot_prefix: str, unique_name: str, level: int | None
) -> GuideRef:
    """Where the guide puts `unique_name` in a slot, relative to `stage` and `level`.

    `level` None skips the interval check (every listing in the stage counts as now).
    """
    kind, name = slot_kind(slot_prefix), unique_name.casefold()
    if stage is None:
        return GuideRef("not_listed", slot_prefix, unique_name)

    later: list[tuple[int, int, Stage, int, Slot]] = []
    earlier = False
    for st in family.stages:
        for s in st.build.slots:
            if not _matches(s, kind, name):
                continue
            start, end = s.level_interval or (st.lvl_min, st.lvl_max)
            if st.ordinal == stage.ordinal:
                if s.level_interval is None or level is None or start <= level <= end:
                    return GuideRef("now", s.slot, s.unique_name, stage.label)
                if level < start:
                    later.append((st.ordinal, start, st, start, s))
                else:
                    earlier = True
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
                earlier = True
    if later:
        _o, _l, st, from_level, s = min(later, key=lambda t: t[:2])
        return GuideRef("later", s.slot, s.unique_name, stage.label, st.label, from_level)
    if earlier:
        return GuideRef("earlier", slot_prefix, unique_name, stage.label)
    return GuideRef("not_listed", slot_prefix, unique_name, stage.label)
