"""The file a player sends when an answer looks wrong: all it was worked out from, and no names."""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Iterable, Sequence
from datetime import datetime
from itertools import count
from pathlib import Path
from typing import Any

from poecoach.core.models import Verdict
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import has_party, without_ids, without_names

FORMAT = "poecoach-report/1"
ABOUT = (
    "An answer of poe-coach that looks wrong, saved by the player. In it: the item, the gear, gems "
    "and passives. Not in it: the character's name, the account and the notes in PoB."
)
MAX_NOTE = 500


def _nameless(answer: dict[str, Any], names: Iterable[str | None]) -> dict[str, Any]:
    """A verdict as JSON, without the build's name and the characters' `names`."""
    if answer.get("snapshot"):
        answer["snapshot"]["name"] = None
    for finding in (answer.get("answer") or {}).get("findings", ()):
        if finding["code"] == "other_character":
            finding["subject"] = "?"
    # only in sentences: elsewhere a character called Spark would take the skill's name along
    known = sorted((re.escape(n) for n in set(names) if n), key=len, reverse=True)
    if known:
        pattern = re.compile(rf"(?<!\w)(?:{'|'.join(known)})(?!\w)")
        answer["reason"] = pattern.sub("?", answer["reason"])
        for key in ("warnings", "lines", "chips"):
            answer[key] = [pattern.sub("?", text) for text in answer[key]]
    return answer


def _facts(inputs: tuple[Any, ...]) -> dict[str, Any]:
    parts = zip(("who", "guide", "unique", "check"), inputs[1:], strict=True)
    facts = {k: dataclasses.asdict(v) if v is not None else None for k, v in parts}
    who = facts["who"]
    who["worn"] = {slot: without_ids(text) for slot, text in who["worn"].items()}
    who["other_character"] = who["other_character"] and "?"
    if who["snapshot"]:
        who["snapshot"]["name"] = None
    return facts


def report_text(
    *,
    version: str,
    said: str,
    note: str,
    item_text: str,
    verdict: Verdict,
    inputs: tuple[Any, ...] | None,
    builds: Sequence[str],
    names: Iterable[str | None],
) -> str:
    """`inputs` are `decide`'s, or None when they aren't known any more: then `builds` are how the
    character is now, not at the answer. `builds`: the build, and the one without the guide's
    passives if there was one. `names`: the characters'."""
    data = {
        "report": FORMAT,
        "about": ABOUT,
        "app": version,
        "player_says": said,
        "player_note": note.strip()[:MAX_NOTE],
        "item": without_ids(item_text),
        "answer": _nameless(verdict.to_dict(), names),
        "worked_out_from": None if inputs is None else _facts(inputs),
        "pob_codes_from": "now" if inputs is None else "the answer",
        "pob_codes": [encode_pob_code(without_names(xml)) for xml in builds],
        "party_left_out": any(has_party(xml) for xml in builds),
    }
    return json.dumps(data, ensure_ascii=False, indent=1)


def save(text: str, folder: Path) -> Path:
    """A new file in `folder`; never one that is there already."""
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"poe-coach-report-{datetime.now():%Y%m%d-%H%M%S}"
    for n in count(1):
        path = folder / f"{stem}{f'-{n}' if n > 1 else ''}.txt"
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write(text)
        except FileExistsError:
            continue
        return path
    raise AssertionError  # never reached: `count` doesn't end
