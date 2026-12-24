"""The Skills page's data: my PoB gems against the guide's, for this stage and the next."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from poecoach.guide.lines import gem_info, gem_name
from poecoach.guide.pobguide import keys_by_name
from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import Skill
from poecoach.ingest.pobxml import GemEdit, PobGem, PobSkill

_RANKS = {"I": 1, "II": 2, "III": 3, "IV": 4}
_RANK = re.compile(rf" ({'|'.join(_RANKS)})$")


@dataclass(frozen=True)
class GemRow:
    name: str  # data/gems.json, else PoB's nameSpec
    state: str | None  # "match" | "missing" | "upgrade" | "extra"; None = cannot compare
    level: int | None = None  # my build only; the guide file has no gem level
    quality: int | None = None  # my build only
    replaces: str | None = None  # state "upgrade": the rank I have now ("Multishot I")


@dataclass(frozen=True)
class SkillRow:
    name: str
    state: str | None  # "match" | "partial" (support differs) | "missing" | "later" | "extra"
    supports: tuple[GemRow, ...] = ()
    level: int | None = None
    quality: int | None = None
    main: bool = False  # PoB's main socket group
    enabled: bool = True
    from_level: int | None = None  # guide


@dataclass(frozen=True)
class SkillChange:
    kind: str  # "add_skill" | "add_support" | "upgrade_support"
    skill: str
    gem: str
    replaces: str | None = None
    from_level: int | None = None
    stage: str | None = None  # label, set only when it belongs to the next stage
    gem_id: str = ""  # the guide's id of `gem`
    group: int | None = None  # which of my socket groups `skill` is in, from 0; None = a new one


@dataclass(frozen=True)
class SkillsPage:
    rows: tuple[SkillRow, ...] = ()
    changes: tuple[SkillChange, ...] = ()
    stage: str | None = None
    next_stage: str | None = None
    build_at: str | None = None  # snapshots.taken_at: how old "now" is
    missing: str | None = None  # "no_build" | "no_guide" | "neither"
    added: tuple[str, ...] = ()  # gems the player said they socketed since, that can be undone


@dataclass(frozen=True)
class _Gem:
    """One of my gems, identified as far as the save allows."""

    key: str | None  # last part of the gem id; None = no id and the name is not unique
    name: str
    support: bool
    pob: PobGem


@dataclass(frozen=True)
class _Have:
    """One of my active gems with the supports of its socket group."""

    active: _Gem
    supports: tuple[_Gem, ...]
    main: bool
    enabled: bool
    group: int = 0


def _tail(gem_id: str) -> str:
    return gem_id.rsplit("/", 1)[-1]


def _mine(gem: PobGem) -> _Gem:
    key = _tail(gem.gem_id) or None
    if key:
        info = gem_info(key)
        support = info.type == "Support" if info else "SupportGem" in key
        return _Gem(key, info.name if info else gem.name or gem_name(key), support, gem)
    keys = keys_by_name().get(gem.name, [])
    support = bool(keys) and all(gem_info(k).type == "Support" for k in keys)
    return _Gem(keys[0] if len(keys) == 1 else None, gem.name, support, gem)


def _haves(mine: tuple[PobSkill, ...]) -> list[_Have]:
    out = []
    for n, group in enumerate(mine):
        found = [_mine(g) for g in group.gems if g.gem_id or g.name]
        supports = tuple(g for g in found if g.support and g.pob.enabled)
        out.extend(
            _Have(g, supports, group.main, group.enabled and g.pob.enabled, n)
            for g in found
            if not g.support
        )
    return out


def _from_level(skill: Skill) -> int | None:
    return skill.level_interval[0] if skill.level_interval else None


def _is_later(skill: Skill, level: int | None) -> bool:
    return level is not None and (_from_level(skill) or 0) > level


def _entries(stage: Stage | None, level: int | None) -> list[Skill]:
    """The stage's skills that still apply: current ones first, then those still to come.

    `.build` files repeat a skill with a later interval to change its supports, so an entry
    whose interval is over, or a future repeat of a listed skill, is not a second skill.
    With no level, the first of the entries with an interval stands for the skill.
    """
    skills = [
        s
        for s in (stage.build.skills if stage else ())
        if level is None or not s.level_interval or s.level_interval[1] >= level
    ]
    if level is None:
        first: dict[str, Skill] = {}
        for s in skills:
            if s.level_interval:
                first.setdefault(_tail(s.id), s)
        skills = [s for s in skills if not s.level_interval or first[_tail(s.id)] is s]
    out = [s for s in skills if not _is_later(s, level)]
    seen = {_tail(s.id) for s in out}
    for s in sorted((s for s in skills if _is_later(s, level)), key=_from_level):
        if _tail(s.id) not in seen:
            seen.add(_tail(s.id))
            out.append(s)
    return out


def current_skills(stage: Stage | None, level: int) -> list[Skill]:
    """The stage's skills a character of `level` should have now, each once."""
    out: dict[str, Skill] = {}
    for s in _entries(stage, level):
        if not _is_later(s, level):
            out.setdefault(_tail(s.id), s)
    return list(out.values())


def _pair(
    entries: Sequence[Skill], haves: Sequence[_Have]
) -> tuple[dict[int, Skill | None], list[Skill]]:
    """(my row index -> its guide skill, guide skills I do not have).

    A row paired with None may or may not be a guide skill (no id, repeated name).
    """

    def shared(pair: tuple[int, int]) -> int:
        wanted = {_tail(s) for s in entries[pair[0]].supports}
        return len(wanted & {x for g in haves[pair[1]].supports for x in (g.key, g.name)})

    same = [
        (n, i)
        for n, skill in enumerate(entries)
        for i, h in enumerate(haves)
        if h.enabled and h.active.key == _tail(skill.id)
    ]
    # Of several copies, the pairs sharing the most supports go first; ties keep list order.
    found: dict[int, int] = {}  # entry -> my row
    for n, i in sorted(same, key=shared, reverse=True):
        if n not in found and i not in found.values():
            found[n] = i
    paired: dict[int, Skill | None] = {found[n]: entries[n] for n in sorted(found)}
    gaps = []
    for n, skill in enumerate(entries):
        if n in found:
            continue
        key, name = _tail(skill.id), gem_name(skill.id)
        known = gem_info(key) is not None
        unsure = [
            i
            for i, h in enumerate(haves)
            if h.enabled
            and i not in paired
            and h.active.name == name
            and (h.active.key is None or not known)
        ]
        if unsure:
            paired[unsure[0]] = None
        # A bare name no gem has may as well be a support: never ask for it.
        elif known or "/" in skill.id or skill.id in keys_by_name():
            gaps.append(skill)
    return paired, gaps


def _base_rank(name: str) -> tuple[str, int]:
    m = _RANK.search(name)
    return (name[: m.start()], _RANKS[m[1]]) if m else (name, 0)


def _row(gem: _Gem, state: str | None, name: str | None = None, **more: str) -> GemRow:
    return GemRow(name or gem.name, state, gem.pob.level, gem.pob.quality, **more)


def _supports(skill: Skill, have: Sequence[_Gem]) -> tuple[GemRow, ...]:
    """The guide's supports in its order, then mine that it does not list."""
    wanted = list(dict.fromkeys(_tail(s) for s in skill.supports))
    free = list(have)
    rows: dict[str, GemRow] = {}
    # Exact gems first, so a rank is never taken from the guide entry that names it.
    for key in wanted:
        if gem := next((g for g in free if g.key == key), None):
            free.remove(gem)
            rows[key] = _row(gem, "match")
    for key in wanted:
        if key in rows:
            continue
        info, name = gem_info(key), gem_name(key)
        base, rank = _base_rank(name)
        for gem in free:
            theirs = gem_info(gem.key) if gem.key else None
            if not (info and theirs and info.family and info.family == theirs.family):
                continue
            my_base, my_rank = _base_rank(gem.name)
            if my_base == base:
                free.remove(gem)
                # A higher rank than the guide's is not a gap.
                rows[key] = (
                    GemRow(name, "upgrade", replaces=gem.name)
                    if my_rank < rank
                    else _row(gem, "match")
                )
                break
        else:
            by_name = (g for g in free if g.name == name and (g.key is None or not info))
            if gem := next(by_name, None):
                free.remove(gem)
                rows[key] = _row(gem, None)
            else:
                rows[key] = GemRow(name, "missing")
    return (
        *(rows[k] for k in wanted),
        *(_row(g, "extra" if g.key else None) for g in free),
    )


def _my_row(have: _Have, skill: Skill | None, comparable: bool) -> SkillRow:
    if skill:
        supports = _supports(skill, have.supports)
        states = {g.state for g in supports}
        if states & {"missing", "upgrade"}:
            state = "partial"
        else:
            state = None if None in states else "match"
    else:
        state = "extra" if comparable and have.enabled and have.active.key else None
        # Nothing in the guide asks for them, so they are owned extras, not unknowns.
        supports = tuple(_row(g, "extra" if state else None) for g in have.supports)
    return SkillRow(
        have.active.name,
        state,
        supports,
        have.active.pob.level,
        have.active.pob.quality,
        have.main,
        have.enabled,
        _from_level(skill) if skill else None,
    )


def _guide_row(skill: Skill, level: int | None, compared: bool) -> SkillRow:
    start = _from_level(skill)
    if not compared:
        state = None
    elif _is_later(skill, level):
        state = "later"
    else:
        # With no level, a skill that unlocks after level 1 may still be to come.
        state = None if level is None and (start or 0) > 1 else "missing"
    gem_state = "missing" if state == "missing" else None
    return SkillRow(
        gem_name(skill.id),
        state,
        tuple(GemRow(gem_name(s), gem_state) for s in skill.supports),
        from_level=start,
    )


def _changes(
    entries: Sequence[Skill], haves: Sequence[_Have], stage: str | None = None
) -> list[tuple[bool, SkillChange]]:
    """(is a support of the main skill, change), by the level the guide unlocks it."""
    paired, gaps = _pair(entries, haves)
    out = []
    for i, skill in paired.items():
        if not skill:
            continue
        name, start = haves[i].active.name, _from_level(skill)
        ids = {gem_name(_tail(s)): s for s in skill.supports}
        for gem in _supports(skill, haves[i].supports):
            if gem.state in ("missing", "upgrade"):
                kind = "add_support" if gem.state == "missing" else "upgrade_support"
                change = SkillChange(
                    kind,
                    name,
                    gem.name,
                    gem.replaces,
                    start,
                    stage,
                    ids.get(gem.name, ""),
                    haves[i].group,
                )
                out.append((haves[i].main, change))
    for skill in gaps:
        name = gem_name(skill.id)
        change = SkillChange(
            "add_skill", name, name, None, _from_level(skill), stage, gem_id=skill.id
        )
        out.append((False, change))
    return sorted(out, key=lambda c: c[1].from_level or 0)


def gem_edit(
    groups: Sequence[Sequence[PobGem]], change: SkillChange, level: int | None
) -> GemEdit | None:
    """`change` done by the player, on the socket groups `change.group` counts in; None when they
    are no longer the ones it was made for. `level`: of a new skill gem; the save, the guide and the
    log all lack it. None also when the gem is there already."""
    gem_id = change.gem_id if "/" in change.gem_id else ""  # a bare name is no id
    if change.kind == "add_skill":
        if any(g.enabled and _mine(g).name == change.gem for group in groups for g in group):
            return None
        return GemEdit(PobGem(change.gem, gem_id, level, True, 0))
    if change.group is None or change.group >= len(groups):
        return None
    group = groups[change.group]
    names = [_mine(g).name for g in group]
    if change.skill not in names:
        return None
    old = change.replaces if change.kind == "upgrade_support" else change.gem
    at = names.index(old) if old in names else None  # listed but switched off: it is in now
    if at is None and change.kind == "upgrade_support":
        return None
    if at is not None and change.kind == "add_support" and group[at].enabled:
        return None
    return GemEdit(PobGem(change.gem, gem_id, 1, True, 0), change.group, at)


def skills_page(
    mine: tuple[PobSkill, ...] | None,
    stage: Stage | None,
    next_stage: Stage | None,
    level: int | None,
    build_at: str | None,
) -> SkillsPage:
    """`mine` None = no build. A stage without skills is unknown, not empty: nothing is compared."""
    entries = _entries(stage, level)
    missing = None
    if mine is None:
        missing = "no_build" if entries else "neither"
    elif not entries:
        missing = "no_guide"

    changes: dict[tuple[str, str, str], SkillChange] = {}
    if mine is None:
        rows = [_guide_row(s, level, compared=False) for s in entries]
    else:
        haves = _haves(mine)
        paired, gaps = _pair(entries, haves)
        rows = [
            _my_row(h, paired.get(i), bool(entries) and i not in paired)
            for i, h in enumerate(haves)
        ]
        rows += [_guide_row(s, level, compared=True) for s in gaps]
        if entries:
            now = sorted(_changes(entries, haves), key=lambda c: not c[0])
            label = next_stage.label if next_stage else None
            later = _changes(_entries(next_stage, level), haves, label)
            for _, c in (*now, *later):
                changes.setdefault((c.kind, c.skill, c.gem), c)

    return SkillsPage(
        rows=tuple(rows),
        changes=tuple(changes.values()),
        stage=stage.label if stage else None,
        next_stage=next_stage.label if next_stage else None,
        build_at=build_at if mine is not None else None,
        missing=missing,
    )
