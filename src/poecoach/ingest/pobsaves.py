"""Watch the PoB2 Builds folder for "my build". Polled from Services.tick(); never runs PoB2."""

from __future__ import annotations

import logging
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from poecoach.ingest.gearsource import GearXml, PobSavesSource, list_saves

log = logging.getLogger(__name__)

NEWEST = "newest"
FILE = "file"

_Sig = tuple[str, int, int]  # path, mtime_ns, size


@dataclass(frozen=True)
class SaveRead:
    gear: GearXml
    mtime_ns: int


def _sig(path: Path) -> _Sig | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def save_mtime(path: Path) -> int | None:
    """mtime_ns of the save with one stat, or None if there is no such file."""
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns if stat.S_ISREG(st.st_mode) else None


def file_date(at: float) -> str:
    """A file time (seconds) as ISO text. Windows can't convert one from before 1970."""
    return datetime.fromtimestamp(min(max(at, 0), 4e9), UTC).isoformat(timespec="seconds")


def read_save(path: Path) -> SaveRead | None:
    """Read this save and no other. None if it is gone or not a readable PoB2 build."""
    mtime_ns = save_mtime(path)  # before the read: a write during it then shows as changed
    if mtime_ns is None:
        return None
    gear = PobSavesSource(None, chosen=path).fetch()
    return SaveRead(gear, mtime_ns) if gear else None


def pick_save(folder: Path | None, mode: str, chosen: Path | None) -> Path | None:
    """The file to follow: the pinned one in "file" mode, else the newest save."""
    if mode == FILE and chosen is not None:
        return chosen if chosen.is_file() else None
    saves = list_saves(folder) if folder is not None else []
    return saves[0] if saves else None


class SaveWatcher:
    """A changed save is read only once its (mtime, size) is the same on two polls, because PoB
    may still be writing it. The caller dedupes by `gear.sha256`."""

    def __init__(self) -> None:
        self._read: _Sig | None = None
        self._pending: _Sig | None = None

    def poll(
        self, folder: Path | None, mode: str, chosen: Path | None, force: bool = False
    ) -> SaveRead | None:
        """A fresh read of the followed save, or None (unchanged, still settling, nothing to
        read). `force` (the Sync button) skips the settle wait and the unchanged check."""
        path = pick_save(folder, mode, chosen)
        sig = _sig(path) if path is not None else None
        if sig is None:
            self._pending = None
            return None
        if not force:
            if sig == self._read:
                self._pending = None
                return None
            if sig != self._pending:
                self._pending = sig
                return None
        self._pending = None
        self._read = sig
        source = PobSavesSource(folder, chosen=path if mode == FILE else None)
        gear = source.fetch()
        if gear is None:
            log.info("no readable PoB2 build in %s", path)
            return None
        read_sig = _sig(Path(gear.origin))
        return SaveRead(gear, read_sig[1] if read_sig else sig[1])
