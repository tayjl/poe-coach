"""The stored passive tree edits (`tree_revisions`): which tree counts, and the writes.

One row is a whole tree; the newest for (pair, build_ref) decides. Nothing here opens a
transaction or checks pair_gen: the caller does both.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from poecoach.ingest.pobxml import SpecData

_ATTRS = ("str", "dex", "int")


@dataclass(frozen=True)
class TreeChoice:
    spec: SpecData  # the tree to show and compute with
    edited: bool = False  # `spec` is the stored edit, not the PoB tree
    question: str | None = None  # "pob_changed"
    log_seen: frozenset[int] = frozenset()  # edited only: shown = spec | (log nodes - log_seen)
    can_undo: bool = False


def build_ref(kind: str | None, path: str | None) -> str | None:
    """The `build_ref` of a pair's build, or None when it has no PoB build."""
    if kind == "code":
        return "code"
    return f"save:{os.path.normcase(path)}" if kind == "save" else None


def base_key(spec: SpecData) -> str:
    """Hash of the tree choice alone, so a save that changes only gear keeps the same key."""
    parts = [
        spec.class_internal_id,
        spec.ascendancy_internal_id,
        spec.tree_version,
        sorted(set(spec.nodes)),
        [sorted(set(spec.weapon_sets.get(n, ()))) for n in (1, 2)],
        [sorted(set(spec.attributes.get(a, ()))) for a in _ATTRS],
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def read(conn: sqlite3.Connection, pair_id: int, ref: str, base: SpecData) -> TreeChoice:
    """Apply the newest row to `base`, the current PoB tree."""
    row = _newest(conn, pair_id, ref)
    if row is None:
        return TreeChoice(base)
    key = base_key(base)
    current = row["base_key"] == key
    if row["source"] == "editor":
        mine = _spec(row, base)
        if current:
            seen = frozenset(json.loads(row["log_seen"]))
            return TreeChoice(mine, edited=True, log_seen=seen, can_undo=True)
        if base_key(mine) != key:
            return TreeChoice(base, question="pob_changed")
        # PoB has these edits now: forget them, or PoB's next change would ask about them
        seen = json.loads(row["log_seen"])
        conn.execute(
            "DELETE FROM tree_revisions WHERE pair_id = ? AND build_ref = ?", (pair_id, ref)
        )
        if seen:  # the log still lists what the user removed; an empty base_key keeps undo off
            _insert(conn, pair_id, ref, "pob", base, base, seen, key="")
        return TreeChoice(base, log_seen=frozenset(seen))
    seen = json.loads(row["log_seen"]) if row["source"] == "pob" else ()
    return TreeChoice(base, log_seen=frozenset(seen), can_undo=current)


def stored(conn: sqlite3.Connection, pair_id: int, ref: str, base: SpecData) -> SpecData | None:
    """The newest stored tree, also while a question keeps it from counting."""
    row = _newest(conn, pair_id, ref)
    return _spec(row, base) if row else None


def save_edit(
    conn: sqlite3.Connection,
    pair_id: int,
    ref: str,
    base: SpecData,
    tree: SpecData,
    log_seen: Iterable[int] = (),
) -> None:
    """Store `tree`, the whole tree after an edit made on the PoB tree `base`."""
    _insert(conn, pair_id, ref, "editor", base, tree, log_seen)


def undo(conn: sqlite3.Connection, pair_id: int, ref: str, base: SpecData) -> bool:
    """Delete the newest row, if it was made on the current PoB tree."""
    row = _newest(conn, pair_id, ref)
    if row is None or row["base_key"] != base_key(base):
        return False
    conn.execute("DELETE FROM tree_revisions WHERE id = ?", (row["id"],))
    return True


def use_pob(conn: sqlite3.Connection, pair_id: int, ref: str, base: SpecData) -> bool:
    """Reset, or "Use PoB": a `pob` row, so it can be undone. False if PoB already counts."""
    choice = read(conn, pair_id, ref, base)
    if not choice.edited and choice.question is None:
        return False
    # log nodes removed before PoB caught up stay removed (the row `read` left behind)
    kept = conn.execute(
        "SELECT log_seen FROM tree_revisions WHERE pair_id = ? AND build_ref = ? "
        "AND base_key = '' ORDER BY id DESC LIMIT 1",
        (pair_id, ref),
    ).fetchone()
    _insert(conn, pair_id, ref, "pob", base, base, json.loads(kept["log_seen"]) if kept else ())
    return True


def keep_mine(conn: sqlite3.Connection, pair_id: int, ref: str, base: SpecData) -> bool:
    """Answer "pob_changed" with the edits: copy them onto the new PoB tree."""
    if read(conn, pair_id, ref, base).question is None:
        return False
    row = _newest(conn, pair_id, ref)
    seen = json.loads(row["log_seen"])
    _insert(conn, pair_id, ref, "editor", base, _spec(row, base), seen)
    return True


def _newest(conn: sqlite3.Connection, pair_id: int, ref: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM tree_revisions WHERE pair_id = ? AND build_ref = ? ORDER BY id DESC LIMIT 1",
        (pair_id, ref),
    ).fetchone()


def _spec(row: sqlite3.Row, base: SpecData) -> SpecData:
    """The row's tree. The class is not stored: it is the PoB build's."""
    sets = json.loads(row["weapon_sets"])
    attrs = json.loads(row["attributes"])
    return replace(
        base,
        ascendancy_internal_id=row["ascendancy"],
        tree_version=row["tree_version"],
        nodes=tuple(json.loads(row["nodes"])),
        weapon_sets={s: tuple(int(n) for n, v in sets.items() if v == s) for s in (1, 2)},
        attributes={a: tuple(int(n) for n, v in attrs.items() if v == a) for a in _ATTRS},
    )


def _insert(
    conn: sqlite3.Connection,
    pair_id: int,
    ref: str,
    source: str,
    base: SpecData,
    tree: SpecData,
    log_seen: Iterable[int],
    key: str | None = None,
) -> None:
    # A pair that is gone gives a NULL character_id, which the table refuses.
    conn.execute(
        "INSERT INTO tree_revisions (character_id, pair_id, build_ref, base_key, source, "
        "tree_version, ascendancy, nodes, weapon_sets, attributes, log_seen, created_at) VALUES "
        "((SELECT character_id FROM tracked_pairs WHERE id = ?), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            pair_id,
            pair_id,
            ref,
            base_key(base) if key is None else key,
            source,
            tree.tree_version,
            tree.ascendancy_internal_id,
            json.dumps(sorted(set(tree.nodes))),
            json.dumps({str(n): s for s, ns in sorted(tree.weapon_sets.items()) for n in ns}),
            json.dumps({str(n): a for a, ns in tree.attributes.items() for n in ns}),
            json.dumps(sorted(set(log_seen))),
            datetime.now(UTC).isoformat(timespec="seconds"),
        ),
    )
