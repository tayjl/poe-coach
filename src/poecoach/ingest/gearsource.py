"""Where "my build" comes from. The user's PoB2 is never run: its XML is only read."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from poecoach.ingest.pobcode import MAX_XML_BYTES, PobCodeError, decode_pob_code

_MAX_DEPTH = 2  # PoB allows build subfolders


@dataclass(frozen=True)
class GearXml:
    xml: str
    origin: str  # file path or "pasted code"
    sha256: str


def _gear(xml: str, origin: str) -> GearXml:
    return GearXml(xml, origin, hashlib.sha256(xml.encode("utf-8")).hexdigest())


class GearSource(Protocol):
    name: str

    def available(self) -> bool: ...

    def fetch(self) -> GearXml | None: ...


def list_saves(folder: Path) -> list[Path]:
    """`*.xml` files up to 2 folder levels deep, newest first."""
    found: list[Path] = []
    stack = [(folder, 0)]
    try:
        while stack:
            d, depth = stack.pop()
            for p in d.iterdir():
                if p.is_dir() and depth < _MAX_DEPTH:
                    stack.append((p, depth + 1))
                elif p.suffix.lower() == ".xml" and p.is_file():
                    found.append(p)
    except OSError:
        return []
    dated: list[tuple[int, Path]] = []
    for p in found:
        try:
            dated.append((p.stat().st_mtime_ns, p))
        except OSError:
            continue  # vanished between listing and stat: skip just this file
    return [p for _, p in sorted(dated, key=lambda t: t[0], reverse=True)]


class PobSavesSource:
    """Newest PoB2 save in the Builds folder (or one chosen file). Lists and reads only."""

    name = "pob_saves"

    def __init__(self, folder: Path | None, chosen: Path | None = None) -> None:
        self.folder = folder
        self.chosen = chosen

    def available(self) -> bool:
        if self.chosen is not None:
            return self.chosen.is_file()
        return self.folder is not None and bool(list_saves(self.folder))

    def fetch(self) -> GearXml | None:
        if self.chosen is not None:
            candidates = [self.chosen]
        else:
            candidates = list_saves(self.folder) if self.folder is not None else []
        for path in candidates:
            try:
                if path.stat().st_size > MAX_XML_BYTES:
                    continue
                xml = decode_pob_code(path.read_text(encoding="utf-8"), MAX_XML_BYTES)
            except (OSError, UnicodeDecodeError, PobCodeError):
                continue  # not a PoE2 build (settings, PoE1 save, half-written): try the next
            return _gear(xml, str(path))
        return None


class PobCodeSource:
    """A pasted PoB code. fetch() raises PobCodeError with a user-facing message."""

    name = "pob_code"

    def __init__(self, code: str) -> None:
        self.code = code

    def available(self) -> bool:
        return bool(self.code.strip())

    def fetch(self) -> GearXml | None:
        if not self.available():
            return None
        return _gear(decode_pob_code(self.code), "pasted code")
