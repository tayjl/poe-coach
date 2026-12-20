"""Download, verify, extract and activate the pinned PoB2 engine (ADR 0001). No Qt.

Layout under the engine root: ``<root>/<tag>/`` per installed version and ``<root>/active.json``
(``{"active": tag, "previous": tag|None}``), switched with a temp file and ``os.replace``.
Nothing is downloaded unless ``install`` is called.
"""

from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import struct
import tempfile
import threading
import tomllib
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from poecoach import __version__

_HERE = Path(__file__).parent
_CHUNK = 1024 * 256
_TIMEOUT = 10  # seconds, for connect and for each socket read
log = logging.getLogger(__name__)
_DEF_LUA = "_SimpleGraphic.def.lua"  # bundled in the repo, not in the release zip
_REQUIRED = ("Launch.lua", "Data", "lua51.dll", "lua-utf8.dll", "_SimpleGraphic.def.lua")
_UA = f"poe-coach/{__version__} (+https://github.com/tayjl/poe-coach)"
# Version folders are the only directories this module creates, trusts from the pointer or prunes.
_TAG_RE = re.compile(r"^v\d[A-Za-z0-9._-]*$")

Progress = Callable[[int, int], None]
Opener = Callable[[urllib.request.Request], AbstractContextManager[Any]]


@dataclass(frozen=True)
class EngineStatus:
    state: str  # 'not_installed' | 'ready' | 'broken' | 'update_available'
    active_version: str | None
    pinned_version: str
    download_bytes: int
    previous_version: str | None
    message: str


@dataclass(frozen=True)
class LegacyTreePin:
    version: str
    path: str  # inside the zip and, relative to the version folder, on disk
    local_header_offset: int
    compressed_size: int
    compression: int  # zip method: 0 stored, 8 deflate
    extracted_size: int
    sha256: str


class LegacyTreeError(Exception):
    """The legacy tree add-on could not be installed or removed.

    `kind` is what callers map to user wording: hash | busy | disk | network | range | locked | fs |
    consent | unavailable | cancelled. The message is for logs.
    """

    def __init__(self, message: str, kind: str = "hash") -> None:
        super().__init__(message)
        self.kind = kind


class LegacyTreeCancelled(LegacyTreeError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "cancelled")


@dataclass(frozen=True)
class Pin:
    tag: str
    url: str
    sha256: str
    size: int
    licence_file: str
    dll: str
    dll_sha256: str
    utf8_dll: str
    utf8_sha256: str
    extra_files: dict[str, str]
    include: tuple[str, ...]
    extracted_bytes: int
    legacy_tree: LegacyTreePin | None = None


def load_pin(path: Path | None = None) -> Pin:
    data = tomllib.loads((path or _HERE / "pin.toml").read_text(encoding="utf-8"))
    e, r = data["engine"], data["runtime"]
    lt = data.get("legacy_tree")
    return Pin(
        tag=e["tag"],
        url=e["url"],
        sha256=e["sha256"],
        size=e["size"],
        licence_file=e["licence_file"],
        dll=r["dll"],
        dll_sha256=r["dll_sha256"],
        utf8_dll=r["utf8_dll"],
        utf8_sha256=r["lua_utf8_sha256"],
        extra_files=dict(data["extra_files"]),
        include=tuple(data["extract"]["include"]),
        extracted_bytes=data["extract"]["extracted_bytes_approx"],
        legacy_tree=LegacyTreePin(**lt) if lt else None,
    )


def default_engine_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "poe-coach" / "engine"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


class _Cancelled(Exception):
    pass


class _Refused(Exception):
    """An expected failure; the message is shown to the user."""


def _urlopen(req: urllib.request.Request) -> AbstractContextManager[Any]:
    # Also the per-read timeout, so keep it short: a stalled socket delays cancel by this much.
    return urllib.request.urlopen(req, timeout=_TIMEOUT)  # noqa: S310 - https URL from the pin


def _allowed(name: str, include: tuple[str, ...]) -> bool:
    return any(name == i or (i.endswith("/") and name.startswith(i)) for i in include)


def _safe_name(name: str) -> str:
    p = PurePosixPath(name.replace("\\", "/"))
    # ":" anywhere covers drive letters and NTFS alternate data streams (``a.lua:stream``)
    if p.is_absolute() or ".." in p.parts or ":" in name:
        raise _Refused(f"The engine download contains an unsafe path ({name!r}); refusing it.")
    return p.as_posix()


class EngineManager:
    def __init__(
        self,
        root: Path | None = None,
        pin: Pin | None = None,
        opener: Opener | None = None,
        def_lua: Path | None = None,
    ) -> None:
        self.root = Path(root) if root else default_engine_root()
        self.pin = pin or load_pin()
        self._open = opener or _urlopen
        self._def_lua = def_lua or _HERE / "_SimpleGraphic.def.lua"
        self._busy = threading.Lock()

    # -- status -------------------------------------------------------------------------

    def _pointer(self) -> tuple[str | None, str | None]:
        try:
            d = json.loads((self.root / "active.json").read_text(encoding="utf-8"))

            def tag(v: object) -> str | None:  # the file is user-writable: never trust a path
                return v if isinstance(v, str) and _TAG_RE.match(v) else None

            return tag(d.get("active")), tag(d.get("previous"))
        except (OSError, ValueError, AttributeError):
            return None, None

    def _missing(self, version: str) -> list[str]:
        d = self.root / version
        return [n for n in (*_REQUIRED, self.pin.licence_file) if not (d / n).exists()]

    def version_dir(self, version: str) -> Path:
        return self.root / version

    def status(self, message: str | None = None) -> EngineStatus:
        active, previous = self._pointer()
        if previous is not None and not (self.root / previous).is_dir():
            previous = None
        size = self.pin.size
        mib = round(size / 1048576)

        def mk(state: str, msg: str) -> EngineStatus:
            return EngineStatus(
                state, active, self.pin.tag, size, previous, message if message else msg
            )

        if active is None:
            return mk("not_installed", f"Engine not installed. Download is {mib} MiB.")
        missing = self._missing(active)
        if missing:
            return mk(
                "broken",
                f"Engine files are missing ({', '.join(missing)}); antivirus may have removed "
                f"them. Download the engine again ({mib} MiB).",
            )
        if active != self.pin.tag:
            return mk(
                "update_available", f"Engine {active} is installed; {self.pin.tag} is available."
            )
        return mk("ready", f"Engine {active} is ready.")

    # -- install ------------------------------------------------------------------------

    def install(
        self, progress: Progress | None = None, cancel: threading.Event | None = None
    ) -> EngineStatus:
        if not self._busy.acquire(blocking=False):
            return self.status("An engine download is already running.")
        tmp: Path | None = None
        staging = self.root / f".staging-{self.pin.tag}"
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            self._sweep()
            self._check_disk()
            tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=self.root))
            zip_path = tmp / self.pin.url.rsplit("/", 1)[-1]
            self._download(zip_path, progress, cancel)
            self._extract(zip_path, staging, cancel)
            zip_path.unlink(missing_ok=True)
            self._activate(staging)
            return self.status(f"Engine {self.pin.tag} installed.")
        except _Cancelled:
            return self.status("Download cancelled.")
        except _Refused as e:
            return self.status(str(e))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            return self.status(
                f"Could not download the engine ({_reason(e)}). Check your connection."
            )
        except (OSError, zipfile.BadZipFile) as e:
            return self.status(f"Engine install failed: {e}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            if tmp is not None:
                shutil.rmtree(tmp, ignore_errors=True)
            self._busy.release()

    def _sweep(self) -> None:
        """Remove what a crashed or killed install left behind (we hold the install lock)."""
        for p in self.root.glob(".download-*"):
            shutil.rmtree(p, ignore_errors=True)
        for p in self.root.glob(".staging-*"):
            shutil.rmtree(p, ignore_errors=True)
        for p in self.root.glob(".active-*.tmp"):
            p.unlink(missing_ok=True)
        for p in self.root.glob(".old-*"):  # an interrupted swap: put the old install back
            final = self.root / p.name.removeprefix(".old-")
            if final.exists():
                shutil.rmtree(p, ignore_errors=True)
            else:
                try:
                    os.replace(p, final)
                except OSError as e:  # locked: leave it for the next run, don't block installs
                    log.warning("could not restore %s: %s", p.name, e)

    def _check_disk(self) -> None:
        need = self.pin.size + self.pin.extracted_bytes
        free = shutil.disk_usage(self.root).free
        if free < need:
            raise _Refused(
                f"Not enough free disk space for the engine: about {need // 1048576} MiB needed, "
                f"{free // 1048576} MiB free. Free some space and try again."
            )

    def _download(self, dest: Path, progress: Progress | None, cancel: threading.Event | None):
        pin = self.pin
        req = urllib.request.Request(pin.url, headers={"User-Agent": _UA})
        h = hashlib.sha256()
        done = 0
        with self._open(req) as resp, dest.open("wb") as out:
            length = resp.headers.get("Content-Length") if resp.headers else None
            try:
                declared = int(length) if length is not None else None
            except ValueError:  # malformed header: the byte count and hash below still decide
                declared = None
            if declared is not None and declared != pin.size:
                raise _Refused("The engine download has an unexpected size; refusing it.")
            while chunk := resp.read(_CHUNK):
                if cancel is not None and cancel.is_set():
                    raise _Cancelled
                done += len(chunk)
                if done > pin.size:
                    raise _Refused("The engine download is larger than expected; refusing it.")
                h.update(chunk)
                out.write(chunk)
                if progress:
                    progress(done, pin.size)
        if cancel is not None and cancel.is_set():
            raise _Cancelled
        if done != pin.size:
            raise _Refused(
                f"The engine download is incomplete ({done} of {pin.size} bytes); try again."
            )
        if h.hexdigest() != pin.sha256:
            raise _Refused("The engine download failed its SHA-256 check; it was deleted.")

    def _extract(self, zip_path: Path, staging: Path, cancel: threading.Event | None) -> None:
        pin = self.pin
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        root = staging.resolve()
        with zipfile.ZipFile(zip_path) as zf:
            names = [(i, _safe_name(i.filename)) for i in zf.infolist()]  # whole archive first
            for info, name in names:
                if info.is_dir() or not _allowed(name, pin.include):
                    continue
                if cancel is not None and cancel.is_set():
                    raise _Cancelled
                target = (staging / name).resolve()
                if not target.is_relative_to(root):
                    raise _Refused(f"The engine download contains an unsafe path ({name!r}).")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        for fname, want in pin.extra_files.items():
            src = self._def_lua if fname == _DEF_LUA else _HERE / fname
            if sha256_file(src) != want:
                raise _Refused(f"The bundled {fname} does not match its pinned hash.")
            shutil.copyfile(src, staging / fname)
        for fname, want in ((pin.dll, pin.dll_sha256), (pin.utf8_dll, pin.utf8_sha256)):
            f = staging / fname
            if not f.is_file() or sha256_file(f) != want:
                raise _Refused(f"{fname} is missing or does not match the pinned hash.")
        missing = [n for n in (*_REQUIRED, pin.licence_file) if not (staging / n).exists()]
        if missing:
            raise _Refused(f"The engine download is missing files: {', '.join(missing)}.")

    def _activate(self, staging: Path) -> None:
        tag = self.pin.tag
        active, previous = self._pointer()
        final = self.root / tag
        old = self.root / f".old-{tag}"
        moved = False
        if (
            final.exists()
        ):  # reinstall of a broken or current version: keep it until the swap is done
            shutil.rmtree(old, ignore_errors=True)
            os.replace(final, old)
            moved = True
        try:
            os.replace(staging, final)
            new_previous = active if active not in (None, tag) else previous
            self._write_pointer(tag, new_previous)
        except BaseException:
            shutil.rmtree(final, ignore_errors=True)
            if moved:
                os.replace(old, final)
            raise
        shutil.rmtree(old, ignore_errors=True)
        self._prune(keep={tag, new_previous})

    def _write_pointer(self, active: str | None, previous: str | None) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".active-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"active": active, "previous": previous}, f)
            os.replace(tmp, self.root / "active.json")
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def _prune(self, keep: set[str | None]) -> None:
        for d in self.root.iterdir():
            if d.is_dir() and _TAG_RE.match(d.name) and d.name not in keep:
                shutil.rmtree(d, ignore_errors=True)

    # -- rollback -----------------------------------------------------------------------

    def rollback(self) -> EngineStatus:
        if not self._busy.acquire(blocking=False):
            return self.status("An engine download is running; try again when it finishes.")
        try:
            active, previous = self._pointer()
            if previous is None or not (self.root / previous).is_dir():
                return self.status("There is no previous engine version to go back to.")
            self._write_pointer(previous, active)
            return self.status(f"Switched back to engine {previous}.")
        finally:
            self._busy.release()

    # -- legacy 0.5 passive tree add-on ---------------------------------------------------
    # One file of the pinned release zip, fetched with an HTTP Range request. It lives inside the
    # active version's folder, so a new engine version starts without it and rollback keeps
    # whatever the old folder had.

    def _legacy_file(self) -> Path | None:
        lt, (active, _) = self.pin.legacy_tree, self._pointer()
        if lt is None or active is None or self.status().state not in ("ready", "update_available"):
            return None
        return self.root / active / lt.path

    def legacy_tree_status(self) -> str:
        """'installed' | 'not_installed' | 'unavailable' (no usable engine, or no pinned add-on).

        Size check only; the SHA-256 is verified when the file is downloaded. If the active engine
        is older than the pin, the tree still comes from the pinned zip, SHA-checked at install.
        """
        f, lt = self._legacy_file(), self.pin.legacy_tree
        if f is None or lt is None:
            return "unavailable"
        try:
            return "installed" if f.stat().st_size == lt.extracted_size else "not_installed"
        except OSError:
            return "not_installed"

    def install_legacy_tree(
        self, progress: Progress | None = None, cancel: threading.Event | None = None
    ) -> str:
        """Fetch, verify and write tree.lua. Raises LegacyTreeError (Cancelled on cancel).

        Services wraps these errors into (status, message) tuples.
        """
        lt = self.pin.legacy_tree
        if lt is None:
            raise LegacyTreeError("Install the PoB engine first.", "unavailable")
        if not self._busy.acquire(blocking=False):
            raise LegacyTreeError("An engine download is already running.", "busy")
        tmp: Path | None = None
        try:
            # Resolved under the lock: an engine update can't switch the active tag under us.
            dest = self._legacy_file()
            if dest is None:
                raise LegacyTreeError("Install the PoB engine first.", "unavailable")
            need = lt.compressed_size + 2 * lt.extracted_size
            free = shutil.disk_usage(self.root).free
            if free < need:
                raise LegacyTreeError(
                    f"Not enough free disk space: about {need // 1048576 + 1} MiB needed, "
                    f"{free // 1048576} MiB free.",
                    "disk",
                )
            data = self._fetch_legacy(lt, progress, cancel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(prefix=".tree-", suffix=".tmp", dir=dest.parent)
            tmp = Path(name)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, dest)
            tmp = None
            return "installed"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise LegacyTreeError(
                f"Could not download the legacy tree ({_reason(e)}). Check your connection.",
                "network",
            ) from e
        except OSError as e:
            raise LegacyTreeError(f"Legacy tree install failed: {e}", _fs_kind(e)) from e
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
            self._busy.release()

    def _fetch_legacy(
        self, lt: LegacyTreePin, progress: Progress | None, cancel: threading.Event | None
    ) -> bytes:
        slack = 1024  # room for the local header's name and extra field (51 bytes for this file)
        want = 30 + len(lt.path) + slack + lt.compressed_size
        start = lt.local_header_offset
        req = urllib.request.Request(
            self.pin.url,
            headers={"User-Agent": _UA, "Range": f"bytes={start}-{start + want - 1}"},
        )
        buf = bytearray()
        with self._open(req) as resp:
            if getattr(resp, "status", None) != 206:  # a 200 would be the whole 400 MB zip
                raise LegacyTreeError(
                    "The download server ignored the range request; refusing it.", "range"
                )
            while chunk := resp.read(_CHUNK):
                if cancel is not None and cancel.is_set():
                    raise LegacyTreeCancelled("Download cancelled.")
                buf += chunk
                if len(buf) > want:
                    raise LegacyTreeError("The legacy tree download is larger than expected.")
                if progress:
                    progress(len(buf), want)
        if cancel is not None and cancel.is_set():
            raise LegacyTreeCancelled("Download cancelled.")
        if len(buf) < 30 or bytes(buf[:4]) != b"PK\x03\x04":
            raise LegacyTreeError("The legacy tree download is not a zip entry; refusing it.")
        name_len, extra_len = struct.unpack("<HH", buf[26:30])
        body_at = 30 + name_len + extra_len
        if bytes(buf[30 : 30 + name_len]) != lt.path.encode():
            raise LegacyTreeError("The legacy tree download is the wrong file; refusing it.")
        body = bytes(buf[body_at : body_at + lt.compressed_size])
        if len(body) != lt.compressed_size:
            raise LegacyTreeError("The legacy tree download is incomplete; try again.", "network")
        try:
            if lt.compression == 8:
                data = zlib.decompressobj(-15).decompress(body, lt.extracted_size + 1)  # bounded
            elif lt.compression == 0:
                data = body
            else:
                raise LegacyTreeError("The legacy tree uses an unsupported compression.")
        except zlib.error as e:
            raise LegacyTreeError("The legacy tree download is corrupt; try again.") from e
        if len(data) != lt.extracted_size or hashlib.sha256(data).hexdigest() != lt.sha256:
            raise LegacyTreeError("The legacy tree download failed its SHA-256 check; discarded.")
        return data

    def remove_legacy_tree(self) -> str:
        if not self._busy.acquire(blocking=False):
            raise LegacyTreeError("An engine download is already running.", "busy")
        try:
            f = self._legacy_file()
            if f is not None:
                try:
                    f.unlink(missing_ok=True)
                except OSError as e:  # Windows: PoB2 has the file open
                    raise LegacyTreeError(
                        f"Could not remove the legacy tree: {e}", _fs_kind(e)
                    ) from e
                try:
                    f.parent.rmdir()  # only if empty
                except OSError:
                    pass
            return self.legacy_tree_status()
        finally:
            self._busy.release()


def _fs_kind(e: OSError) -> str:
    if getattr(e, "winerror", None) in (32, 33) or e.errno == errno.EBUSY:
        return "locked"  # sharing/lock violation: PoB2 has the file open
    if e.errno == errno.ENOSPC:
        return "disk"
    return "fs"


def _reason(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    return str(getattr(e, "reason", e) or type(e).__name__)
