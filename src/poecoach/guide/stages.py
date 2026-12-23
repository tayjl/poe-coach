"""Group parsed `.build` files into guide families and order/pick stages."""

from __future__ import annotations

import re
from dataclasses import dataclass

from poecoach.ingest.buildfile import BuildFile

MAX_LEVEL = 100

# Sort ranks: "Lvl a-b" -> a (below 100), ACT n -> n*10, then interlude, early/mid endgame,
# endgame, late endgame, anything unparsed.
_RANK_INTERLUDE = 100
_RANK_EARLY = 200
_RANK_MID = 210
_RANK_ENDGAME = 300
_RANK_LATE = 310
_RANK_UNKNOWN = 1000
# With no act known (town, unknown zone), a character below this is still levelling.
_MIN_ENDGAME_LEVEL = 40

_ACT = re.compile(r"^acts?\s*(\d+)(?:\s*(?:[-–—]|to)\s*(\d+))?(\s*[-–—]\s*endgame)?", re.I)
_LEVELS = re.compile(r"^(?:lvl|levels?)\s*(\d+)\s*(?:[-–—]|to)\s*\d+", re.I)
_INTERLUDE = re.compile(r"^interlude", re.I)
_EARLY = re.compile(r"^early\s+(endgame|waystones)", re.I)
_MID = re.compile(r"^mid\s+(endgame|waystones)", re.I)
_ENDGAME = re.compile(r"^endgame(?:\s*\(([^)]*)\))?", re.I)
_LATE = re.compile(r"^late\s+endgame(?:\s*\([^)]*\))?", re.I)
_ENDGAME_WORD = re.compile(r"\b(endgame|mapping|waystones)\b", re.I)
_TRAILING_NUM = re.compile(r"(\d+)\s*$")


@dataclass(frozen=True)
class Stage:
    ordinal: int
    label: str
    act_from: int | None  # None for interlude/endgame stages (no act number)
    act_to: int | None
    lvl_min: int
    lvl_max: int
    build: BuildFile
    rank: int = _RANK_UNKNOWN
    variant: str | None = None  # e.g. "LOW LIFE"; variants are only picked via a pin


@dataclass(frozen=True)
class Family:
    key: str
    author: str
    stages: tuple[Stage, ...]


def _classify(text: str) -> tuple[int, str, tuple[int, int] | None, str | None] | None:
    """(rank, label, (first act, last act), variant) from the text before the build title,
    or None."""
    text = text.strip()
    if m := _ACT.match(text):
        first = int(m[1])
        acts = (first, max(first, int(m[2] or first)))
        # "- Endgame" is the end of that act, so it follows the act's own file.
        return first * 10 + bool(m[3]), m[0].strip(), acts, None
    if m := _LEVELS.match(text):
        return min(int(m[1]), _RANK_INTERLUDE - 1), m[0], None, None
    if m := _LATE.match(text):
        return _RANK_LATE, m[0], None, None
    if m := _INTERLUDE.match(text):
        return _RANK_INTERLUDE, m[0], None, None
    if m := _EARLY.match(text):
        return _RANK_EARLY, m[0], None, None
    if m := _MID.match(text):
        return _RANK_MID, m[0], None, None
    if m := _ENDGAME.match(text):
        return _RANK_ENDGAME, m[0].strip(), None, (m[1].strip() or None) if m[1] else None
    return None


def family_key(build: BuildFile) -> str:
    """Files of one guide share the guide link (titles are truncated differently per file)."""
    return build.link.strip().lower() or f"{build.author}|{build.ascendancy}".lower()


def _lvl_floor(build: BuildFile) -> int:
    lows = [x.level_interval[0] for x in (*build.skills, *build.passives) if x.level_interval]
    return max(lows, default=1)


def _level_start(build: BuildFile) -> int | None:
    """The first level of a "Lvl a-b" file, which beats its skills' unlock levels."""
    m = _LEVELS.match(build.name.strip()) or _LEVELS.match(build.path.stem)
    return int(m[1]) if m else None


def _is_endgame(stage: Stage) -> bool:
    if stage.rank == _RANK_UNKNOWN:  # "Guide name - Early Mapping"
        return bool(_ENDGAME_WORD.search(stage.label.rsplit(" - ", 1)[-1]))
    return stage.rank >= _RANK_EARLY


def _file_num(build: BuildFile) -> int:
    m = _TRAILING_NUM.search(build.path.stem)
    return int(m[1]) if m else 0


def build_family(key: str, builds: list[BuildFile]) -> Family:
    rows = []
    for b in builds:
        # The in-file name is the primary source; the filename covers renamed/blank names.
        info = _classify(b.name) or _classify(b.path.stem)
        rank, label, acts, variant = info or (_RANK_UNKNOWN, b.path.stem, None, None)
        if str(b.path).startswith("pob:") and b.name.strip():
            label = b.name.strip()  # a pasted guide's set titles are the labels ("Act 1-3")
        rows.append(
            (rank, variant or "", _file_num(b), b.path.name.lower(), b, label, acts, variant)
        )
    rows.sort(key=lambda r: r[:4])

    floors: list[int] = []
    running = 1
    for r in rows:  # level floor never goes down along the progression
        running = max(running, _level_start(r[4]) or _lvl_floor(r[4]))
        floors.append(running)

    stages = []
    for i, (rank, _v, _n, _f, b, label, acts, variant) in enumerate(rows):
        later = [f for f, r in zip(floors[i + 1 :], rows[i + 1 :], strict=True) if f > floors[i]]
        lvl_max = later[0] - 1 if later else MAX_LEVEL
        first, last = acts or (None, None)
        stages.append(Stage(i, label, first, last, floors[i], lvl_max, b, rank, variant))
    return Family(key, rows[0][4].author if rows else "", tuple(stages))


def group_families(builds: list[BuildFile]) -> list[Family]:
    groups: dict[str, list[BuildFile]] = {}
    for b in builds:
        groups.setdefault(family_key(b), []).append(b)
    return [build_family(k, v) for k, v in groups.items()]


def pick_stage(
    family: Family, act: int | None, level: int | None, pin: int | str | None = None
) -> Stage | None:
    """Choose the stage to compare against, or None when the guide has none for now.

    pin (ordinal or label, case-insensitive) always wins. Otherwise a character in the acts
    (an act is known, or the level is below _MIN_ENDGAME_LEVEL) never gets an endgame stage,
    and later an endgame stage needs its level floor. Then: the stage for the current act
    (from act 5 an interlude counts too), else a reached "Lvl a-b" stage starting above the
    latest earlier act the guide covers, else that act; then the highest level floor <= level
    (the earliest of the stages sharing it).
    A variant is auto-picked only when the family has no base stage of the same rank
    (e.g. only "ENDGAME (LOW LIFE)"). Files with nothing in them are not auto-picked.
    """
    stages = family.stages
    if pin is not None:
        for s in stages:
            if s.ordinal == pin or (isinstance(pin, str) and s.label.lower() == pin.lower()):
                return s
    base_ranks = {s.rank for s in stages if s.variant is None}
    pool = [s for s in stages if s.variant is None or s.rank not in base_ranks]
    pool = [s for s in pool if s.build.skills or s.build.passives or s.build.slots] or pool
    if act is not None or (level is not None and level < _MIN_ENDGAME_LEVEL):
        pool = [s for s in pool if not _is_endgame(s)]
    elif level is not None:
        # Past the acts: a reachable endgame stage beats an act file that shares its floor.
        late = [s for s in pool if _is_endgame(s) and s.lvl_min <= level]
        pool = late or [s for s in pool if not _is_endgame(s)]
    if not pool:
        return None
    if act is not None:
        acts = [s for s in pool if s.act_from is not None]
        # Acts 5 and 6 are the interludes and the epilogue: guides name that stretch INTERLUDE.
        exact = [
            s
            for s in pool
            if (s.act_from is not None and s.act_from <= act <= s.act_to)  # type: ignore[operator]
            or (act >= 5 and s.rank == _RANK_INTERLUDE)
        ]
        earlier = [s for s in acts if s.act_to < act]  # type: ignore[operator]
        if exact:
            pool = exact
        elif earlier:
            # A "Lvl a-b" stage that starts later than that act, and is reached, has moved past it.
            ranges = [
                s
                for s in pool
                if s.act_from is None
                and s.rank < _RANK_INTERLUDE
                and level is not None
                and earlier[-1].lvl_min < s.lvl_min <= level
            ]
            pool = ranges or [earlier[-1]]
        elif acts:
            pool = pool[:1]
    if level is None:
        return pool[0]
    fit = [s for s in pool if s.lvl_min <= level]
    return max(fit, key=lambda s: s.lvl_min) if fit else pool[0]  # ties: the earliest
