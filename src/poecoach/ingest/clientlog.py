"""Incremental Client.txt tailer. Read-only; emits typed events for the lines we understand.

Real line shapes (PoE2 1.0, English client):
  2026/12/15 21:29:11 14653062 3ef23181 [INFO Client 3788] : Name (Class) is now level 2
  ... [INFO Client 3788] : Name has been slain.
  ... [DEBUG Client 3788] Generating level 15 area "G1_town" with seed 1
  ... [INFO Client 3788] [SCENE] Set Source [Clearfell Encampment]     (also "(null)"/"(unknown)")
  ... [INFO Client 3788] Successfully allocated passive skill id: melee17, name: Melee Damage
  ... [INFO Client 3788] : You have received 2 Passive Skill Points.
  ... [INFO Client 3788] : You have received 2 Weapon Set Passive Skill Points.
  ... [INFO Client 3788] Successfully unallocated passive skill id: melee17, name: Melee Damage
  2026/12/15 21:29:11 ***** LOG FILE OPENING *****     (no normal prefix)
The bracket of a level line is the class, or the ascendancy once ascended.
System messages start with ": "; chat lines start with a channel sigil (# $ & @) and never match.
"""

from __future__ import annotations

import hashlib
import os
import re
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from importlib.resources import files
from pathlib import Path

from poecoach.tree.classes import resolve_class

_PREFIX = r"^(?P<ts>\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) \d+ [0-9a-f]+ \[(?P<lvl>[A-Z]+) Client \d+\] "
_LINE = re.compile(_PREFIX + r"(?P<msg>.*)$")
_LEVEL = re.compile(r"^: (?P<name>\S+) \((?P<cls>[^)]+)\) is now level (?P<level>\d+)\s*$")
_DEATH = re.compile(r"^: (?P<name>\S+) has been slain\.\s*$")
_GEN = re.compile(r'^Generating level (?P<level>\d+) area "(?P<area>[^"]+)"')
_SCENE = re.compile(r"^\[SCENE\] Set Source \[(?P<name>[^\]]*)\]")
# Ids can end in "_" or hold digits ("intelligence35_", "AscendancyWitch3Notable6_0").
_ALLOC = re.compile(r"^Successfully allocated passive skill id: (?P<id>[^,]+), name: (?P<name>.*)$")
_UNALLOC = re.compile(
    r"^Successfully unallocated passive skill id: (?P<id>[^,]+), name: (?P<name>.*)$"
)
_CHAT = re.compile(r"^[#$&@%](?P<name>\S+?):")
_OPENING = re.compile(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d \*{5} LOG FILE OPENING \*{5}\s*$")
_POINTS = re.compile(r"^: You have received (?P<n>\d+) (?P<ws>Weapon Set )?Passive Skill Points?\.")
_NO_SCENE = {"(null)", "(unknown)", ""}


@dataclass(frozen=True)
class LevelEvent:
    ts: datetime
    character: str
    char_class: str  # base class, resolved from the ascendancy when the line names one
    level: int
    ascendancy: str | None = None


@dataclass(frozen=True)
class DeathEvent:
    ts: datetime
    character: str


@dataclass(frozen=True)
class OwnChat:
    ts: datetime
    character: str


@dataclass(frozen=True)
class LogOpened:
    """\"LOG FILE OPENING\": the game restarted, so the active character is unknown again."""

    ts: datetime


@dataclass(frozen=True)
class ZoneEvent:
    ts: datetime
    area_id: str
    area_level: int
    zone_name: str | None
    act: int | None
    kind: str | None  # campaign | cruel | hideout | endgame | league | None (id not in zones.toml)


@dataclass(frozen=True)
class PassiveAllocEvent:
    ts: datetime
    passive_id: str
    name: str
    allocated: bool = True  # False: a refund


@dataclass(frozen=True)
class PointsGrantedEvent:
    ts: datetime
    points: int
    weapon_set: bool


Event = (
    LevelEvent
    | DeathEvent
    | ZoneEvent
    | PassiveAllocEvent
    | PointsGrantedEvent
    | OwnChat
    | LogOpened
)


@lru_cache(maxsize=1)
def _area_table() -> tuple[dict, ...]:
    raw = files("poecoach").joinpath("guide", "data", "zones.toml").read_text(encoding="utf-8")
    areas = tomllib.loads(raw)["area"]
    return tuple(sorted(areas, key=lambda a: len(a["prefix"]), reverse=True))


def lookup_area(area_id: str) -> dict | None:
    """The zones.toml entry with the longest prefix matching `area_id`."""
    return next((a for a in _area_table() if area_id.startswith(a["prefix"])), None)


class Tailer:
    """Poll Client.txt for new complete lines.

    own_characters: names from Config.ini `active_builds`. Level-ups and deaths are only emitted
    for these. If empty, level-ups (any character) and zones are still emitted, but NO deaths:
    a "has been slain" line carries no class, so a party member's death cannot be told from ours.

    any_level: also emit level-ups of other names, so a new character can be offered. Deaths and
    chat still need an own name. None: only while own_characters is empty.

    file_gen identifies the current incarnation of the file (hash of its first line plus the
    creation time on Windows), plus "#n" once that same file has been cleared n-1 times. It
    changes when the log is truncated or replaced, so (file_gen, offset) stays unique across
    rotations. Pass the stored value to resume.
    """

    def __init__(
        self,
        path: Path,
        offset: int = 0,
        own_characters: Iterable[str] = (),
        file_gen: str | None = None,
        any_level: bool | None = None,
    ) -> None:
        self.path = Path(path)
        self.offset = offset
        self.own_characters = set(own_characters)
        self.any_level = any_level
        self.active_character: str | None = None
        self.file_gen = file_gen
        # Byte offset of the line that produced each event of the last poll(), parallel to its
        # result; with file_gen it is a stable key for storing events without duplicates.
        self.event_offsets: list[int] = []
        self._pending_zone: tuple[datetime, str, int] | None = None

    def _current_gen(self, st: os.stat_result) -> str:
        with self.path.open("rb") as f:
            head = f.read(4096).split(b"\n", 1)[0]
        birth = st.st_ctime_ns if sys.platform == "win32" else getattr(st, "st_birthtime", 0)
        return hashlib.sha1(head + str(birth).encode()).hexdigest()

    def poll(self) -> list[Event]:
        self.event_offsets = []
        try:
            st = self.path.stat()
            size = st.st_size
            old, _, count = (self.file_gen or "").partition("#")
            base = self._current_gen(st) if size else old or None
            gen = self.file_gen if base == old else base
            if old and base == old and size < self.offset:  # cleared in place: offsets repeat
                gen = f"{old}#{int(count or 1) + 1}"
            if size < self.offset or (self.file_gen and gen != self.file_gen):  # rotated
                self.offset = 0
                self._pending_zone = None
            self.file_gen = gen
            if size == self.offset:
                return []
            with self.path.open("rb") as f:
                f.seek(self.offset)
                data = f.read(size - self.offset)
        except OSError:
            return []
        end = data.rfind(b"\n")
        if end < 0:  # only a partial line so far
            return []
        pos = self.offset
        self.offset += end + 1
        events: list[Event] = []
        for raw in data[:end].split(b"\n"):
            found = self._parse(raw.decode("utf-8", errors="replace").rstrip("\r"))
            events.extend(found)
            self.event_offsets.extend([pos] * len(found))
            pos += len(raw) + 1
        return events

    def _flush_zone(self, zone_name: str | None) -> list[Event]:
        if self._pending_zone is None:
            return []
        ts, area_id, level = self._pending_zone
        self._pending_zone = None
        info = lookup_area(area_id)
        return [
            ZoneEvent(
                ts,
                area_id,
                level,
                zone_name,
                info.get("act") if info else None,
                info["kind"] if info else None,
            )
        ]

    def _parse(self, line: str) -> list[Event]:
        if _OPENING.match(line):
            self.active_character = None
            self._pending_zone = None
            return [LogOpened(datetime.strptime(line[:19], "%Y/%m/%d %H:%M:%S"))]
        m = _LINE.match(line)
        if not m:
            return []
        try:
            ts = datetime.strptime(m["ts"], "%Y/%m/%d %H:%M:%S")
        except ValueError:
            return []
        msg = m["msg"]

        if g := _GEN.match(msg):
            out = self._flush_zone(None)  # previous area never got a scene name
            self._pending_zone = (ts, g["area"], int(g["level"]))
            return out
        if s := _SCENE.match(msg):
            name = s["name"].strip()
            return [] if name in _NO_SCENE else self._flush_zone(name)
        if lv := _LEVEL.match(msg):
            name = lv["name"]
            own = not self.own_characters or name in self.own_characters
            any_level = not self.own_characters if self.any_level is None else self.any_level
            if name not in self.own_characters and not any_level:
                return []
            if own:  # a stranger let through by any_level is not who is playing
                self.active_character = name
            cls, asc = resolve_class(lv["cls"])
            return [LevelEvent(ts, name, cls, int(lv["level"]), asc)]
        if d := _DEATH.match(msg):
            if d["name"] not in self.own_characters:  # also true with no roster: see class doc
                return []
            return [DeathEvent(ts, d["name"])]  # death stats and the who-is-playing signal
        if c := _CHAT.match(msg):
            return [OwnChat(ts, c["name"])] if c["name"] in self.own_characters else []
        if a := _ALLOC.match(msg):
            return [PassiveAllocEvent(ts, a["id"].strip(), a["name"].strip())]
        if u := _UNALLOC.match(msg):
            return [PassiveAllocEvent(ts, u["id"].strip(), u["name"].strip(), allocated=False)]
        if p := _POINTS.match(msg):
            return [PointsGrantedEvent(ts, int(p["n"]), bool(p["ws"]))]
        return []
