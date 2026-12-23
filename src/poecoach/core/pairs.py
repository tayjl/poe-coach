"""Saved character + build pairs: the types, and their SQL (tables from migration 0007).

Nothing here makes a pair active on its own: only `create_pair(activate=True)` and
`activate_pair`, both user actions. Writers join a transaction the caller already holds.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from poecoach.ingest.pobsaves import file_date, save_mtime

PLACEHOLDER = "My character"  # owned gear captured before the log named anyone; never offered
_MAX_NAME = 60

# The next `seq`, for use inside an INSERT/upsert of captured_gear or snapshots, so that the app
# and the CLI sharing the file cannot hand out the same one.
NEXT_SEQ = (
    "(SELECT 1 + MAX(COALESCE((SELECT MAX(seq) FROM captured_gear), 0), "
    "COALESCE((SELECT MAX(seq) FROM snapshots), 0)))"
)

_PAIR_SQL = (
    "SELECT p.*, c.name AS character, c.class, c.ascendancy, c.level, "
    "b.level AS build_level, b.taken_at AS build_taken_at, "
    "g.level AS guide_level, g.taken_at AS guide_taken_at "
    "FROM tracked_pairs p JOIN characters c ON c.id = p.character_id "
    "LEFT JOIN snapshots b ON b.id = p.build_snapshot_id "
    "LEFT JOIN snapshots g ON g.id = p.guide_snapshot_id"
)


@dataclass(frozen=True)
class SourceChoice:
    """What the user picked; exactly one of path/code/snapshot_id."""

    kind: str  # "save" (path) | "code" (code or snapshot_id) | "planner" (path of a .build)
    path: Path | None = None
    code: str | None = None
    snapshot_id: int | None = None


@dataclass(frozen=True)
class SourceInfo:
    """One selectable row."""

    kind: str
    label: str  # file stem, "Pasted code", or the guide's family and stage
    path: Path | None
    snapshot_id: int | None
    level: int | None  # codes only; a save is not opened to list it
    at: str | None  # ISO: file time for files, import time for codes


@dataclass(frozen=True)
class PairSource(SourceInfo):
    state: str  # "ok" | "changed" (file differs from the last import, or never read) | "missing"


@dataclass(frozen=True)
class Pair:
    id: int
    name: str
    character: str
    class_: str | None  # ascendancy once ascended, like LiveState
    level: int | None
    active: bool
    build: PairSource | None  # None = captured gear only
    guide: PairSource | None  # None = no guide chosen


@dataclass(frozen=True)
class DetectedCharacter:
    name: str
    class_: str | None
    level: int | None
    last_seen: str | None
    own: bool  # False = seen in the log, may be a party member
    playing: bool


@dataclass(frozen=True)
class PairState:
    status: str  # "none_saved" | "none_active" | "ok" | "other_character"
    pair: Pair | None  # the active one
    playing: str | None  # character the log last showed; None = unknown
    playing_pair_ids: tuple[int, ...]  # saved pairs of that character
    remade: bool = False  # the active character was remade: ask before clearing its old data


class PairError(ValueError):
    """str(e) is for the user. `code`: unknown_pair | bad_name | name_taken | bad_character |
    bad_source | unreadable_save | no_pair | other_character |
    stale_card | bad_guide | guide_there | no_game_folder."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """BEGIN IMMEDIATE ... COMMIT, or nothing when the caller already holds one."""
    if conn.in_transaction:
        yield
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


# -- reads ------------------------------------------------------------------------------


def pair_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every pair by name: the tracked_pairs columns plus those `to_pair` reads."""
    return conn.execute(f"{_PAIR_SQL} ORDER BY p.name").fetchall()


def pair_row(conn: sqlite3.Connection, pair_id: int) -> sqlite3.Row:
    row = conn.execute(f"{_PAIR_SQL} WHERE p.id = ?", (pair_id,)).fetchone()
    if row is None:
        raise _unknown_pair()
    return row


def active_row(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(f"{_PAIR_SQL} WHERE p.active = 1").fetchone()


def to_pair(row: sqlite3.Row) -> Pair:
    """Stats the pair's files (no DB access): call it outside any lock."""
    build = guide = None
    if row["build_kind"]:
        build = _source(
            row["build_kind"],
            row["build_path"],
            row["build_snapshot_id"],
            row["build_level"],
            row["build_taken_at"],
            row["build_mtime_ns"],
        )
    if row["guide_kind"]:
        guide = _source(
            row["guide_kind"],
            row["guide_path"],
            row["guide_snapshot_id"],
            row["guide_level"],
            row["guide_taken_at"],
        )
    return Pair(
        id=row["id"],
        name=row["name"],
        character=row["character"],
        class_=row["ascendancy"] or row["class"],
        level=row["level"],
        active=bool(row["active"]),
        build=build,
        guide=guide,
    )


def _source(
    kind: str,
    path: str | None,
    snapshot_id: int | None,
    level: int | None,
    taken_at: str | None,
    imported_mtime_ns: int | None = None,
) -> PairSource:
    if kind == "code":
        return PairSource(kind, "Pasted code", None, snapshot_id, level, taken_at, "ok")
    file = Path(path)
    mtime = save_mtime(file)
    if mtime is None:
        state, at = "missing", None
    else:
        at = file_date(mtime / 1e9)
        state = "changed" if kind == "save" and mtime != imported_mtime_ns else "ok"
    return PairSource(kind, file.stem, file, snapshot_id, None, at, state)


def pair_state(rows: list[sqlite3.Row], playing: str | None) -> PairState:
    """From `pair_rows`; stats the active pair's files."""
    active = next((r for r in rows if r["active"]), None)
    if not rows:
        status = "none_saved"
    elif active is None:
        status = "none_active"
    elif playing is not None and playing != active["character"]:
        status = "other_character"
    else:
        status = "ok"
    return PairState(
        status,
        to_pair(active) if active is not None else None,
        playing,
        tuple(r["id"] for r in rows if r["character"] == playing),
    )


def detected_characters(
    conn: sqlite3.Connection, roster: Iterable[str], playing: str | None
) -> list[DetectedCharacter]:
    """Stored characters, last seen first, then roster names the log has not shown."""
    unseen = set(roster) - {PLACEHOLDER}
    out = []
    for r in conn.execute(
        "SELECT name, class, ascendancy, level, last_seen, own FROM characters "
        "WHERE name <> ? ORDER BY last_seen DESC, name",
        (PLACEHOLDER,),
    ):
        name = r["name"]
        own = bool(r["own"]) or name in unseen
        unseen.discard(name)
        out.append(
            DetectedCharacter(
                name,
                r["ascendancy"] or r["class"],
                r["level"],
                r["last_seen"],
                own,
                name == playing,
            )
        )
    out += [DetectedCharacter(n, None, None, None, True, n == playing) for n in sorted(unseen)]
    return out


def stored_codes(conn: sqlite3.Connection, role: str) -> list[SourceInfo]:
    """Pasted codes of a role ('mine' | 'guide'), one per XML (the newest), newest first."""
    rows = conn.execute(
        "SELECT id, level, taken_at FROM snapshots WHERE id IN ("
        "SELECT MAX(id) FROM snapshots WHERE source = 'code' AND role = ? AND xml IS NOT NULL "
        "GROUP BY COALESCE(sha256, id)) ORDER BY id DESC",
        (role,),
    )
    return [
        SourceInfo("code", "Pasted code", None, r["id"], r["level"], r["taken_at"]) for r in rows
    ]


def visible_captures(
    conn: sqlite3.Connection,
    character_id: int,
    snapshot_id: int | None,
    supplied: Collection[str],
) -> dict[str, tuple[str, str]]:
    """slot -> (raw, captured at) of the captures that show over the build `snapshot_id`,
    whose filled slots are `supplied` (PobBuild.slots). A newer import hides, never deletes;
    so does clearing a remade character's old gear (stale = 2)."""
    seq = 0
    if snapshot_id is not None:
        row = conn.execute("SELECT seq FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        seq = row["seq"] if row else 0
    rows = conn.execute(
        "SELECT slot, raw, ts, seq FROM captured_gear WHERE character_id = ? AND stale < 2",
        (character_id,),
    )
    return {
        r["slot"]: (r["raw"], r["ts"])
        for r in rows
        if r["slot"].startswith("Jewel:") or r["slot"] not in supplied or r["seq"] >= seq
    }


# -- writes -----------------------------------------------------------------------------


def create_pair(
    conn: sqlite3.Connection, character: str, name: str | None = None, activate: bool = False
) -> int:
    """A pair with no build or guide yet (`set_build`/`set_guide`, in the same `transaction`).
    Marks the character as the user's own, adding it if the log never showed it."""
    character = character.strip()
    if not 0 < len(character) <= _MAX_NAME or any(ch.isspace() for ch in character):
        raise PairError("bad_character", "Enter a character name.")
    with transaction(conn):
        # Game names ignore case: keep the stored spelling, or one character becomes two.
        row = conn.execute(
            "SELECT name FROM characters WHERE name = ? COLLATE NOCASE "
            "ORDER BY name = ? DESC, own DESC, last_seen DESC LIMIT 1",
            (character, character),
        ).fetchone()
        character = row["name"] if row else character
        if name is None:
            name, n = character, 1
            while _name_taken(conn, name):
                n += 1
                name = f"{character[: _MAX_NAME - len(str(n)) - 1]} {n}"
        else:
            name = _check_name(conn, name)
        conn.execute(
            "INSERT INTO characters (name, own) VALUES (?, 1) "
            "ON CONFLICT(name) DO UPDATE SET own = 1",
            (character,),
        )
        pair_id = conn.execute(
            "INSERT INTO tracked_pairs (name, character_id, created_at) "
            "SELECT ?, id, ? FROM characters WHERE name = ?",
            (name, datetime.now(UTC).isoformat(timespec="seconds"), character),
        ).lastrowid
        if activate:
            activate_pair(conn, pair_id)
    return pair_id


def rename_pair(conn: sqlite3.Connection, pair_id: int, name: str) -> None:
    with transaction(conn):
        pair_row(conn, pair_id)
        conn.execute(
            "UPDATE tracked_pairs SET name = ? WHERE id = ?",
            (_check_name(conn, name, pair_id), pair_id),
        )


def set_build(
    conn: sqlite3.Connection,
    pair_id: int,
    kind: str | None,
    path: Path | None = None,
    snapshot_id: int | None = None,
    mtime_ns: int | None = None,
) -> None:
    """Replace the build columns. kind None = captured gear only."""
    _update(
        conn,
        "UPDATE tracked_pairs SET build_kind = ?, build_path = ?, build_snapshot_id = ?, "
        "build_mtime_ns = ? WHERE id = ?",
        (kind, str(path) if path else None, snapshot_id, mtime_ns, pair_id),
    )


def set_guide(
    conn: sqlite3.Connection,
    pair_id: int,
    kind: str | None,
    path: Path | None = None,
    snapshot_id: int | None = None,
) -> None:
    """Replace the guide columns and clear the stage pin."""
    _update(
        conn,
        "UPDATE tracked_pairs SET guide_kind = ?, guide_path = ?, guide_snapshot_id = ?, "
        "stage_pin = NULL WHERE id = ?",
        (kind, str(path) if path else None, snapshot_id, pair_id),
    )


def follow_file(conn: sqlite3.Connection, pair_id: int, side: str, path: Path) -> None:
    """The `.build` that pair's `side` ("guide" | "build") uses has another name now. Unlike
    `set_guide` this keeps the stage pin: it is still the same guide."""
    _update(
        conn,
        f"UPDATE tracked_pairs SET {side}_kind = 'planner', {side}_path = ? WHERE id = ?",
        (str(path), pair_id),
    )


def set_stage_pin(conn: sqlite3.Connection, pin: int | str | None) -> None:
    """On the active pair."""
    value = None if pin is None else json.dumps(pin)
    if not conn.execute(
        "UPDATE tracked_pairs SET stage_pin = ? WHERE active = 1", (value,)
    ).rowcount:
        raise PairError("no_pair", "Choose a pair first.")


def activate_pair(conn: sqlite3.Connection, pair_id: int) -> None:
    with transaction(conn):
        pair_row(conn, pair_id)
        conn.execute("UPDATE tracked_pairs SET active = 0 WHERE active = 1")
        conn.execute("UPDATE tracked_pairs SET active = 1 WHERE id = ?", (pair_id,))


def delete_pair(conn: sqlite3.Connection, pair_id: int) -> None:
    """Only the pair: character, gear, quests, calibrations, log and snapshots stay."""
    _update(conn, "DELETE FROM tracked_pairs WHERE id = ?", (pair_id,))


def _update(conn: sqlite3.Connection, sql: str, args: tuple) -> None:
    if not conn.execute(sql, args).rowcount:
        raise _unknown_pair()


def _unknown_pair() -> PairError:
    return PairError("unknown_pair", "That pair is gone.")


def _name_taken(conn: sqlite3.Connection, name: str, pair_id: int | None = None) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM tracked_pairs WHERE name = ? AND id IS NOT ?", (name, pair_id)
        ).fetchone()
        is not None
    )


def _check_name(conn: sqlite3.Connection, name: str, pair_id: int | None = None) -> str:
    name = name.strip()
    if not 0 < len(name) <= _MAX_NAME:
        raise PairError("bad_name", f"Use 1 to {_MAX_NAME} characters.")
    if _name_taken(conn, name, pair_id):
        raise PairError("name_taken", "That name is taken.")
    return name
