"""The user's chosen main skill (`tracked_pairs.main_skills`): read, save, clear.

One choice per pair, stored with the build it was made for. Nothing here opens a transaction,
takes a lock or checks pair_gen: the caller does all three.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence

from poecoach.core.mainskill import SkillDps

_MAX = 3  # the main skill and two extras


def read(conn: sqlite3.Connection, pair_id: int, ref: str | None) -> list[dict] | None:
    """`choose`'s `stored`: [{"id", "name", "supports", "group", "index"}], main first (older
    rows have no position). None = never chosen.

    `ref` names the pair's build. A choice made for another build, or a value this module could
    not have written, is None too.
    """
    if ref is None:
        return None
    # As bytes: sqlite3 raises OperationalError on TEXT that is not UTF-8.
    row = conn.execute(
        "SELECT CAST(main_skills AS BLOB) FROM tracked_pairs WHERE id = ?", (pair_id,)
    ).fetchone()
    if row is None or row[0] is None:
        return None
    try:
        doc = json.loads(row[0].decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(doc, dict) or doc.get("build_ref") != ref:
        return None
    skills = doc.get("skills")
    if not isinstance(skills, list) or not 0 < len(skills) <= _MAX:
        return None
    return skills if all(map(_valid, skills)) else None


def save(conn: sqlite3.Connection, pair_id: int, ref: str, skills: Sequence[SkillDps]) -> None:
    """Replace the pair's choice with 1 to 3 skills, main first."""
    if not 0 < len(skills) <= _MAX:
        raise ValueError(f"choose 1 to {_MAX} skills, not {len(skills)}")
    doc = {
        "build_ref": ref,
        "skills": [
            {
                "id": s.id,
                "name": s.name,
                "supports": list(s.supports),
                "group": s.group,
                "index": s.index,
            }
            for s in skills
        ],
    }
    _write(conn, pair_id, json.dumps(doc))


def clear(conn: sqlite3.Connection, pair_id: int) -> None:
    """Back to automatic."""
    _write(conn, pair_id, None)


def _write(conn: sqlite3.Connection, pair_id: int, value: str | None) -> None:
    conn.execute("UPDATE tracked_pairs SET main_skills = ? WHERE id = ?", (value, pair_id))


def _valid(skill: object) -> bool:
    return (
        isinstance(skill, dict)
        and isinstance(skill.get("id"), str)
        and isinstance(skill.get("name"), str)
        and isinstance(skill.get("supports"), list)
        and all(isinstance(g, str) for g in skill["supports"])
        and all(type(skill.get(k, 0)) is int for k in ("group", "index"))
    )
