"""What the player said about a character that has no PoB build (`own_facts`): read and save.

Nothing here opens a transaction, takes a lock or checks pair_gen: the caller does all three.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from poecoach.calc.slots import POB_GEAR_SLOTS
from poecoach.ingest.pobxml import PobGem

ATTRIBUTES = ("str", "dex", "int")
Gems = tuple[tuple[PobGem, ...], ...]  # one group per skill, the skill first, then its supports


def empty_slots(conn: sqlite3.Connection, character_id: int) -> frozenset[str]:
    """The slots the player wears nothing in."""
    slots = _read(conn, character_id, "empty_slots") or []
    return frozenset(s for s in slots if s in POB_GEAR_SLOTS)


def save_empty_slots(conn: sqlite3.Connection, character_id: int, slots: Iterable[str]) -> None:
    _write(conn, character_id, "empty_slots", json.dumps(sorted(set(slots))))


def gems(conn: sqlite3.Connection, character_id: int) -> tuple[Gems, bool]:
    """(groups, True): all of the player's gems, as they confirmed them. (groups, False): only
    the ones they copied. A gem without a level is as high as the character can use."""
    held = _read(conn, character_id, "gems") or {"groups": [], "confirmed": False}
    groups = tuple(tuple(PobGem(**g) for g in group) for group in held["groups"])
    return groups, held["confirmed"]


def save_gems(
    conn: sqlite3.Connection,
    character_id: int,
    groups: Sequence[Sequence[PobGem]],
    confirmed: bool,
) -> None:
    rows = [[dataclasses.asdict(g) for g in group] for group in groups]
    _write(conn, character_id, "gems", json.dumps({"confirmed": confirmed, "groups": rows}))


def attributes(conn: sqlite3.Connection, character_id: int, refunds: int) -> dict[str, int] | None:
    """How many Attribute passives give which attribute, or None when nobody knows. `refunds`:
    how many Attribute passives were ever refunded; one more since, and nobody knows."""
    held = _read(conn, character_id, "attributes")
    return held["counts"] if held and held["refunds"] == refunds else None


def save_attributes(
    conn: sqlite3.Connection, character_id: int, counts: Mapping[str, int], refunds: int
) -> None:
    value = {"counts": {a: counts.get(a, 0) for a in ATTRIBUTES}, "refunds": refunds}
    _write(conn, character_id, "attributes", json.dumps(value))


def _read(conn: sqlite3.Connection, character_id: int, column: str) -> Any:
    row = conn.execute(
        f"SELECT {column} FROM own_facts WHERE character_id = ? AND stale = 0", (character_id,)
    ).fetchone()
    return json.loads(row[0]) if row and row[0] else None


def _write(conn: sqlite3.Connection, character_id: int, column: str, value: str | None) -> None:
    # what was said about the old character is no start for the new one
    conn.execute("DELETE FROM own_facts WHERE character_id = ? AND stale = 1", (character_id,))
    conn.execute(
        f"INSERT INTO own_facts (character_id, {column}) VALUES (?, ?) "
        f"ON CONFLICT (character_id) DO UPDATE SET {column} = excluded.{column}",
        (character_id, value),
    )


def set_stale(conn: sqlite3.Connection, character_id: int) -> None:
    """The character was remade: nothing is read until `settle_stale`."""
    conn.execute("UPDATE own_facts SET stale = 1 WHERE character_id = ?", (character_id,))


def has_stale(conn: sqlite3.Connection, character_id: int) -> bool:
    sql = "SELECT 1 FROM own_facts WHERE character_id = ? AND stale = 1"
    return conn.execute(sql, (character_id,)).fetchone() is not None


def settle_stale(conn: sqlite3.Connection, character_id: int, keep: bool) -> None:
    sql = "UPDATE own_facts SET stale = 0" if keep else "DELETE FROM own_facts"
    conn.execute(f"{sql} WHERE character_id = ? AND stale = 1", (character_id,))
