"""Group parsed `.build` files into guide families and order/pick stages."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace

from poecoach.ingest.buildfile import BuildFile

MAX_LEVEL = 100

# Sort ranks: "Campaign" first, "Lvl a-b" -> a (below 100), ACT n -> n*10, then interlude,
# early/mid endgame, endgame, late endgame, anything unparsed.
_RANK_CAMPAIGN = 0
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
_CAMPAIGN = re.compile(r"^(campaign|levell?ing)(\s*\(\d+\))?$", re.I)  # "(1)": saved twice
_INTERLUDE = re.compile(r"^interlude", re.I)
_EARLY = re.compile(r"^early\s+(endgame|waystones|mapping)", re.I)
_MID = re.compile(r"^mid\s+(endgame|waystones|mapping)", re.I)
_ENDGAME = re.compile(r"^endgame(?:\s*\(([^)]*)\))?", re.I)
_LATE = re.compile(r"^late\s+endgame(?:\s*\([^)]*\))?", re.I)
_ENDGAME_WORD = re.compile(r"\b(endgame|mapping|waystones)\b", re.I)
_TRAILING_NUM = re.compile(r"(\d+)\s*$")
_DIGIT = re.compile(r"\d")
_COPY = re.compile(r" \[\d+\]$")  # guide/download.py numbers a name another guide uses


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
    title: str = ""  # the file's whole name, when `label` is only a part of it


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
    if _CAMPAIGN.match(text):
        return _RANK_CAMPAIGN, text, None, None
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


def _stem(build: BuildFile) -> str:
    return _COPY.sub("", build.path.stem)


def split_name(build: BuildFile) -> tuple[str, str]:
    """(the guide's title, the stage) in one file's name; "" for what isn't in it. A title has a
    dash of its own: the rest of "Endgame T1 maps" or "Interlude 2" is about the stage."""
    name = build.name.strip() or _stem(build)
    head, _, tail = name.partition(" - ")
    if _classify(head):
        return tail.strip(" -:|"), head.strip()
    title, _, last = name.rpartition(" - ")
    if title and _classify(last):
        return title.strip(" -:|"), last.strip()
    return (name, info[1]) if (info := _classify(_stem(build))) else ("", "")


def family_key(build: BuildFile) -> str:
    """Files of one guide share the guide link (titles are truncated differently per file)."""
    return build.link.strip().lower() or f"{build.author}|{build.ascendancy}".lower()


def _lvl_floor(build: BuildFile) -> int:
    lows = [x.level_interval[0] for x in (*build.skills, *build.passives) if x.level_interval]
    return max(lows, default=1)


def _level_start(*names: str) -> int | None:
    """The first level of a "Lvl a-b" file, which beats its skills' unlock levels."""
    m = next(filter(None, (_LEVELS.match(n.strip()) for n in names)), None)
    return int(m[1]) if m else None


def _is_endgame(stage: Stage) -> bool:
    if stage.rank == _RANK_UNKNOWN:  # "Guide name - Early Mapping"
        return bool(_ENDGAME_WORD.search(stage.label.rsplit(" - ", 1)[-1]))
    return stage.rank >= _RANK_EARLY


def has_content(stage: Stage) -> bool:
    return bool(stage.build.skills or stage.build.passives or stage.build.slots)


def next_stage(family: Family, cur: Stage) -> Stage | None:
    """The base stage after `cur`; an empty guide file asks for nothing. Files whose names say
    nothing of their order follow each other only when one starts at a later level, and never
    follow an endgame stage: they may be for levelling."""
    for s in family.stages:
        if s.variant is None and has_content(s) and (_is_endgame(s) or not _is_endgame(cur)):
            if s.rank > cur.rank:
                return s
            if s.rank == cur.rank == _RANK_UNKNOWN and s.lvl_min > cur.lvl_min:
                return s
    return None


def may_go_on(family: Family, cur: Stage) -> bool:
    """A file listed later could come after `cur`, but only its name puts it there: no next stage
    can be named, and the guide can't be called complete."""
    return any(
        s.ordinal > cur.ordinal and s.rank == _RANK_UNKNOWN and s.variant is None and has_content(s)
        for s in family.stages
    )


def pinned_stage(family: Family, pin: int | str | None) -> Stage | None:
    """The stage the player set: its position or its label. Labels get shorter when the files of a
    guide share a title, so a label saved before or after that is found by the whole name."""
    if not isinstance(pin, str):
        return next((s for s in family.stages if s.ordinal == pin), None)
    low = pin.lower()
    for name in (lambda s: s.label, lambda s: s.title):
        if found := next((s for s in family.stages if name(s).lower() == low), None):
            return found
    # the end of a name, unless it's part of the title in every file
    longer = [s for s in family.stages if s.title.rpartition(" - ")[2].lower() == low]
    return longer[0] if len(longer) == 1 and longer[0].label == longer[0].title else None


def told_apart_by_hand(a: Stage, b: Stage) -> bool:
    """Endgame stages that start at the same level: nothing in the files or the log says when to
    move on, so only the player can."""
    return _is_endgame(a) and _is_endgame(b) and a.lvl_min == b.lvl_min


def _without_examples(build: BuildFile) -> BuildFile:
    """Mobalytics' levelling files carry the author's own early items, not stats to aim for: one
    rolled mod per slot ("Adds 1 to 4 Physical Damage"). When no slot lists more than that, the
    mods are dropped and the bases stay. Other files are taken at their word."""
    if "mobalytics." not in build.link.lower():
        return build
    listed = [s.priorities for s in build.slots if s.priorities and not s.unique_name]
    if len(listed) < 3 or any(len(p) > 1 or not _DIGIT.search(p[0].text_raw) for p in listed):
        return build
    return replace(build, slots=tuple(replace(s, priorities=()) for s in build.slots))


def _file_num(build: BuildFile) -> int:
    m = _TRAILING_NUM.search(build.path.stem)
    return int(m[1]) if m else 0


def build_family(key: str, builds: list[BuildFile]) -> Family:
    named = []
    for b in builds:
        # a pasted guide's set titles are the labels ("Act 1-3")
        pasted = str(b.path).startswith("pob:") and b.name.strip()
        # The in-file name is the primary source; the filename covers renamed/blank names.
        info = _classify(b.name) or _classify(_stem(b))
        named.append((b, pasted, pasted or _stem(b), info))
    # Maxroll names the stage last: "Guide title - Early Mapping". Only a title that several files
    # share tells the stage from the title's own words ("Bossing - Titan - Endgame").
    titles = [whole.rpartition(" - ")[0] for _, _, whole, info in named if info is None]
    shared = len(titles) > 1 and titles[0] and len(set(titles)) == 1
    rows = []
    for b, pasted, whole, info in named:
        start = _level_start(b.name, _stem(b))
        if info is None:
            last = whole.rpartition(" - ")[2] if shared else whole
            rank, _, acts, variant = (shared and _classify(last)) or (_RANK_UNKNOWN, "", None, None)
            label = last
            start = _level_start(last) if shared else start
        else:
            rank, label, acts, variant = info
            label = pasted or label
        order = (rank, variant or "", _file_num(b), b.path.name.lower())
        rows.append((*order, b, label, acts, variant, whole, start or _lvl_floor(b)))
    rows.sort(key=lambda r: r[:4])

    floors: list[int] = []
    running = 1
    for r in rows:  # level floor never goes down along the progression
        running = max(running, r[9])
        floors.append(running)

    stages = []
    for i, (rank, _v, _n, _f, b, label, acts, variant, whole, _s) in enumerate(rows):
        later = [f for f, r in zip(floors[i + 1 :], rows[i + 1 :], strict=True) if f > floors[i]]
        lvl_max = later[0] - 1 if later else MAX_LEVEL
        first, last = acts or (None, None)
        stage = Stage(i, label, first, last, floors[i], lvl_max, b, rank, variant, whole)
        if not _is_endgame(stage):
            stage = replace(stage, build=_without_examples(b))
        stages.append(stage)
    return Family(key, rows[0][4].author if rows else "", tuple(stages))


def group_families(builds: list[BuildFile]) -> list[Family]:
    groups: dict[str, list[BuildFile]] = {}
    for b in builds:
        groups.setdefault(family_key(b), []).append(b)
    out: list[Family] = []
    for key, group in groups.items():
        out += [build_family(key, group)] if group[0].link.strip() else _by_title(key, group)
    return out


def _by_title(key: str, builds: list[BuildFile]) -> list[Family]:
    """Files without a link: their author and class may have made several guides. Files that share
    a title are one, and so are files that each have their own ("ACT 1 - Start", "ENDGAME -
    Bossing") unless two of them are the same stage. A file whose name has no stage is a build by
    itself, or part of the guide it is named after."""
    named = []
    for b in builds:
        title, stage = split_name(b)
        if not stage:
            name = b.name.strip() or _stem(b)
            title = name.rpartition(" - ")[0] or _TRAILING_NUM.sub("", name).strip() or name
        named.append((title.lower(), stage.lower(), b))
    # titles are cut to a different length per file; one that fits two guides is neither's
    # and one that has a stage the longer one has too is another guide's
    has: dict[str, set[str]] = {}
    for title, stage, _ in named:
        has.setdefault(title, set()).add(stage)
    full: dict[str, str] = {}
    for title in sorted(has, key=len, reverse=True):
        longer = {f for f in full.values() if f.startswith(title)}
        fits = title and len(longer) == 1 and all(map(has[title].isdisjoint, map(has.get, longer)))
        full[title] = longer.pop() if fits else title
    stages = Counter(full[t] for t, stage, _ in named if stage)
    many = {t for t, n in stages.items() if t and n > 1}
    rest = [(stage, full[t]) for t, stage, _ in named if stage and full[t] not in many]
    apart = len({stage for stage, _ in rest}) < len(rest)
    if len(many) == 1 and not any(t for _, t in rest):  # files that only say their stage
        (guide,) = many
        theirs = {stage for t, stage, _ in named if full[t] == guide}
        if not apart and theirs.isdisjoint(stage for stage, _ in rest):
            full[""] = guide
    first = next((t for _, t in rest if t), "")
    groups: dict[str, list[BuildFile]] = {}
    for title, stage, b in named:
        t = full[title]
        if t not in many and (stage or t in stages) and not apart:
            t = first
        groups.setdefault(t, []).append(b)
    return [build_family(f"{key}|{t}", group) for t, group in groups.items()]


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
    if pin is not None and (pinned := pinned_stage(family, pin)):
        return pinned
    base_ranks = {s.rank for s in stages if s.variant is None}
    pool = [s for s in stages if s.variant is None or s.rank not in base_ranks]
    pool = [s for s in pool if has_content(s)] or pool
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
