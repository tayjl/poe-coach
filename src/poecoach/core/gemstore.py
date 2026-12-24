"""Gems the player says they socketed since the PoB save (`gem_edits`): read, add, take back.

Nothing here opens a transaction, takes a lock or checks pair_gen: the caller does all three.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3

from poecoach.ingest.pobxml import GemEdit, PobGem


def read(conn: sqlite3.Connection, pair_id: int, snapshot_id: int) -> tuple[GemEdit, ...]:
    """In the order they were made: each counts on the ones before it."""
    rows = conn.execute(
        "SELECT edit FROM gem_edits WHERE pair_id = ? AND snapshot_id = ? ORDER BY id",
        (pair_id, snapshot_id),
    )
    held = (json.loads(r["edit"]) for r in rows)
    return tuple(GemEdit(PobGem(**e["gem"]), e["group"], e["at"]) for e in held)


def add(conn: sqlite3.Connection, pair_id: int, snapshot_id: int, edit: GemEdit) -> None:
    conn.execute(
        "INSERT INTO gem_edits (pair_id, snapshot_id, edit) VALUES (?, ?, ?)",
        (pair_id, snapshot_id, json.dumps(dataclasses.asdict(edit))),
    )


def undo(conn: sqlite3.Connection, pair_id: int, snapshot_id: int) -> bool:
    """Take back the last one."""
    found = conn.execute(
        "DELETE FROM gem_edits WHERE id = "
        "(SELECT MAX(id) FROM gem_edits WHERE pair_id = ? AND snapshot_id = ?)",
        (pair_id, snapshot_id),
    )
    return found.rowcount > 0
