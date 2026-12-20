"""Read `active_builds` from poe2_production_Config.ini.

The ini holds one line, `active_builds=[{"character":"X","path":"file:C:/.../Y.build"},...]`.
The file is not valid for configparser (duplicate keys, bare values), so scan for the line.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_LINE = re.compile(r"^active_builds=(.*)$", re.MULTILINE)


def _file_uri_to_path(uri: str) -> Path:
    p = uri[len("file:") :] if uri.startswith("file:") else uri
    if re.match(r"^//+[A-Za-z]:", p):  # file:///C:/x
        p = p.lstrip("/")
    return Path(p)


_DISPLAY = re.compile(r"^\[DISPLAY\]\s*$(.*?)(?=^\[|\Z)", re.MULTILINE | re.DOTALL)
_FLAG = re.compile(r"^(fullscreen|borderless_windowed_fullscreen)=(true|false)\s*$", re.MULTILINE)


def read_display_mode(path: Path | None) -> str | None:
    """'fullscreen' | 'windowed_fullscreen' | 'windowed' from the [DISPLAY] section, else None
    (no file, no section, or neither flag present). Exclusive fullscreen wins over borderless."""
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    section = _DISPLAY.search(text)
    if section is None:
        return None
    flags = {k: v == "true" for k, v in _FLAG.findall(section.group(1))}
    if not flags:
        return None
    if flags.get("fullscreen"):
        return "fullscreen"
    return "windowed_fullscreen" if flags.get("borderless_windowed_fullscreen") else "windowed"


def read_active_builds(path: Path | None) -> dict[str, Path]:
    """Character name -> `.build` path. Empty dict if the file or entry is missing or malformed."""
    if path is None:
        return {}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        m = _LINE.search(text)
        entries = json.loads(m.group(1).strip()) if m else []
    except (OSError, ValueError):
        return {}
    builds: dict[str, Path] = {}
    if not isinstance(entries, list):
        return {}
    for e in entries:
        if isinstance(e, dict) and isinstance(e.get("character"), str):
            raw = e.get("path")
            if isinstance(raw, str) and raw:
                builds[e["character"]] = _file_uri_to_path(raw)
    return builds
