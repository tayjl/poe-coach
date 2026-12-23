"""Parse Path of Exile 2 Build Planner `.build` files (JSON) into plain dataclasses."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

Interval = tuple[int, int]


class BuildFileError(ValueError):
    """The file is unreadable, not valid JSON, or not a JSON object."""


@dataclass(frozen=True)
class Passive:
    id: str
    level_interval: Interval | None = None
    weapon_set: int | None = None
    additional_text: str | None = None


@dataclass(frozen=True)
class Skill:
    id: str
    level_interval: Interval | None = None
    supports: tuple[str, ...] = ()


@dataclass(frozen=True)
class PriorityLine:
    rank: int
    text_raw: str
    stat_key: str | None = None  # filled in later by the item parser's mod mapping


@dataclass(frozen=True)
class Slot:
    slot: str
    level_interval: Interval | None = None
    unique_name: str | None = None
    item_name: str | None = None  # first un-numbered line of additional_text (the base type)
    priorities: tuple[PriorityLine, ...] = ()


@dataclass(frozen=True)
class BuildFile:
    path: Path
    sha256: str
    name: str
    author: str
    link: str
    ascendancy: str
    passives: tuple[Passive, ...] = ()
    skills: tuple[Skill, ...] = ()
    slots: tuple[Slot, ...] = ()


# "1. text 2. text" on one line or one per line. The space after the dot keeps "3.1 Life" intact.
_RANK = re.compile(r"(?<!\S)(\d{1,2})\.\s+")
_BULLET = re.compile(r"^[-*\u2022]\s+")
_TAG = re.compile(r"<[^<>{}]*>\{")
# Maxroll's layout around the stats: "Stat Priority", a drawn line, "Required:", "Optional:"
_LAYOUT = re.compile(r"^(?:stat priority|required|optional)\s*:?$|^[-=_]{3,}$", re.IGNORECASE)
_TRADE_WORDS = re.compile(r"^pseudo\s+|\s*\(local\)", re.IGNORECASE)  # trade-site filter words
# One inventory with a cell per item: `slot_x` is the item's place in it.
_GRIDS = ("Flask1", "Charm1")


def _plain(text: str) -> str:
    """Without the game's markup: "<b>{Required:}" is "Required:". A tag may span lines."""
    out: list[str] = []
    tags: list[bool] = []  # per open brace: it belongs to a tag
    pos = 0
    while pos < len(text):
        if tag := _TAG.match(text, pos):
            tags.append(True)
            pos = tag.end()
            continue
        char = text[pos]
        pos += 1
        if char == "{":
            tags.append(False)
        elif char == "}" and tags and tags.pop():
            continue
        out.append(char)
    return "".join(out)


def parse_priorities(additional_text: str | None) -> tuple[str | None, tuple[PriorityLine, ...]]:
    """Split a slot's additional_text into (item_name, ranked lines).

    Real files look like "Withered Wand\\n1. 9% increased Cast Speed\\n2. ...": the first
    line is the base type, then one numbered mod per line. Un-numbered bullet lines after
    that are ranked in order. Lines are kept verbatim (including "or" alternatives), apart from
    markup, layout lines and trade-site words. A second list ("Optional:", or numbers that start
    again) ranks after the first.
    """
    if not additional_text:
        return None, ()
    item_name: str | None = None
    lines: list[PriorityLine] = []
    titled = False  # "Stat Priority" has been read: what follows are stats, not a base
    before = 0  # the last rank of the lists before this one

    def last() -> int:
        return max((p.rank for p in lines), default=0)

    def add(text: str, rank: int | None = None) -> None:
        nonlocal before
        if text := _TRADE_WORDS.sub("", text.strip()):
            if rank is None:
                rank = last() + 1 - before
            elif any(p.rank == before + rank for p in lines):
                before = last()
            lines.append(PriorityLine(before + rank, text))

    for raw in _plain(additional_text).splitlines():
        line = raw.strip()
        if not line:
            continue
        if _LAYOUT.match(line):
            titled, before = True, last()
            continue
        parts = _RANK.split(line)
        if len(parts) > 1:
            # parts = [head, rank, text, rank, text, ...]; head is text before the first rank
            head = parts[0].strip()
            if head and item_name is None and not lines:
                item_name = head
            for rank, text in zip(parts[1::2], parts[2::2], strict=True):
                add(text, int(rank))
        elif lines or titled or item_name is not None:
            add(_BULLET.sub("", line))
        else:
            item_name = line
    return item_name, tuple(lines)


def _interval(value: object) -> Interval | None:
    if (
        isinstance(value, list | tuple)
        and len(value) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        return (value[0], value[1])
    return None


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _dicts(value: object) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _passive(d: dict) -> Passive:
    ws = d.get("weapon_set")
    text = d.get("additional_text")
    return Passive(
        id=_str(d.get("id")),
        level_interval=_interval(d.get("level_interval")),
        weapon_set=ws if isinstance(ws, int) and not isinstance(ws, bool) else None,
        additional_text=text if isinstance(text, str) else None,
    )


def _skill(d: dict) -> Skill:
    supports = tuple(_str(s.get("id")) for s in _dicts(d.get("support_skills")) if s.get("id"))
    return Skill(_str(d.get("id")), _interval(d.get("level_interval")), supports)


def _slot(d: dict) -> Slot:
    item_name, priorities = parse_priorities(
        d["additional_text"] if isinstance(d.get("additional_text"), str) else None
    )
    unique = d.get("unique_name")
    slot, x = _str(d.get("inventory_id")), d.get("slot_x")
    if slot in _GRIDS and type(x) is int and x > 0:
        slot = f"{slot[:-1]}{x + 1}"
    return Slot(
        slot=slot,
        level_interval=_interval(d.get("level_interval")),
        unique_name=unique if isinstance(unique, str) and unique else None,
        item_name=item_name,
        priorities=priorities,
    )


def parse_build(path: str | Path) -> BuildFile:
    """Read one `.build` file. Missing keys become empty values; bad JSON raises BuildFileError."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BuildFileError(f"{path.name}: cannot read file: {exc}") from exc
    return parse_build_bytes(data, path)


def parse_build_bytes(data: bytes, path: Path) -> BuildFile:
    """`parse_build` for a file that is not on disk yet; `path` is where it will be."""
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:  # not UTF-8, not JSON, a huge number, too deep
        raise BuildFileError(f"{path.name}: invalid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise BuildFileError(f"{path.name}: top level is not a JSON object")
    return BuildFile(
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        name=_str(doc.get("name")),
        author=_str(doc.get("author")),
        link=_str(doc.get("link")),
        ascendancy=_str(doc.get("ascendancy")),
        passives=tuple(_passive(d) for d in _dicts(doc.get("passives"))),
        skills=tuple(_skill(d) for d in _dicts(doc.get("skills"))),
        slots=tuple(_slot(d) for d in _dicts(doc.get("inventory_slots"))),
    )


def scan_folder(folder: str | Path) -> tuple[list[BuildFile], list[tuple[Path, BuildFileError]]]:
    """Parse every `*.build` in folder (sorted by name). Bad files are returned, not raised."""
    builds: list[BuildFile] = []
    errors: list[tuple[Path, BuildFileError]] = []
    for p in sorted(Path(folder).glob("*.build"), key=lambda x: x.name.lower()):
        try:
            builds.append(parse_build(p))
        except BuildFileError as exc:
            errors.append((p, exc))
    return builds, errors
