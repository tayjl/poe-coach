"""Download, verify, extract and activate the pinned PoB2 engine (ADR 0001). No Qt.

Layout under the engine root: ``<root>/<tag>/`` per installed version and ``<root>/active.json``
(``{"active": tag, "previous": tag|None}``), switched with a temp file and ``os.replace``.
Nothing is downloaded unless ``install`` is called. It fetches only the files the worker reads, with
HTTP Range requests into the pinned release zip (engine_files.json, written by
scripts/gen_engine_files.py). The whole zip is the way back, and only after the user saw its size.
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
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any

from poecoach import __version__

_HERE = Path(__file__).parent
_CHUNK = 1024 * 256
_TIMEOUT = 10  # seconds, for connect and for each socket read
log = logging.getLogger(__name__)
_MAX_GAP = 64 * 1024  # unneeded bytes worth fetching to save a request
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
class EngineFile:
    """One file inside the release zip. Its local header has no extra field (the script checks)."""

    path: str
    local_header_offset: int
    compressed_size: int
    compression: int  # zip method: 0 stored, 8 deflate
    extracted_size: int
    sha256: str  # of the extracted file

    @property
    def end(self) -> int:
        return self.local_header_offset + 30 + len(self.path.encode()) + self.compressed_size


@dataclass(frozen=True)
class EngineFiles:
    """The files to fetch, stamped with the release zip they were listed from."""

    tag: str
    zip_sha256: str
    zip_size: int
    files: tuple[EngineFile, ...]

    @cached_property
    def ranges(self) -> list[tuple[int, int, list[EngineFile]]]:
        """(start, end, files) per request: neighbours share one, over gaps up to _MAX_GAP."""
        out: list[tuple[int, int, list[EngineFile]]] = []
        for f in sorted(self.files, key=lambda f: f.local_header_offset):
            if out and f.local_header_offset - out[-1][1] <= _MAX_GAP:
                start, end, files = out[-1]
                out[-1] = (start, max(end, f.end), files)
                files.append(f)
            else:
                out.append((f.local_header_offset, f.end, [f]))
        return out

    @cached_property
    def download_bytes(self) -> int:
        return sum(end - start for start, end, _ in self.ranges)

    @cached_property
    def extracted_bytes(self) -> int:
        return sum(f.extracted_size for f in self.files)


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
    exclude_suffixes: tuple[str, ...] = ()
    files: EngineFiles | None = None
    legacy_tree: LegacyTreePin | None = None

    def wants(self, name: str) -> bool:
        """Is this file of the release zip part of the engine we install?"""
        return _allowed(name, self.include) and not name.endswith(self.exclude_suffixes)


def load_files(path: Path | None = None) -> EngineFiles:
    d = json.loads((path or _HERE / "engine_files.json").read_text(encoding="utf-8"))
    files = tuple(EngineFile(*row) for row in d["files"])
    return EngineFiles(d["tag"], d["zip_sha256"], d["zip_size"], files)


def load_pin(path: Path | None = None, files: bool = True) -> Pin:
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
        exclude_suffixes=tuple(data["extract"]["exclude_suffixes"]),
        files=load_files() if files else None,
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


class _RangeError(Exception):
    """A part of the zip did not arrive as pinned; `kind` as in LegacyTreeError."""

    def __init__(self, message: str, kind: str = "hash") -> None:
        super().__init__(message)
        self.kind = kind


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


def fetch_range(
    open_: Opener,
    url: str,
    start: int,
    length: int,
    on_bytes: Callable[[int], None] | None = None,
    cancel: threading.Event | None = None,
) -> bytes:
    """Up to `length` bytes of `url` from `start` (fewer if the server stops early)."""
    req = urllib.request.Request(
        url, headers={"User-Agent": _UA, "Range": f"bytes={start}-{start + length - 1}"}
    )
    buf = bytearray()
    try:
        opened = open_(req)
    except urllib.error.HTTPError as e:
        if e.code == 416:
            raise _RangeError("The download server refused the range request.", "range") from e
        raise
    with opened as resp:
        if getattr(resp, "status", None) != 206:  # a 200 would be the whole 400 MB zip
            raise _RangeError("The download server ignored the range request.", "range")
        while chunk := resp.read(_CHUNK):
            if cancel is not None and cancel.is_set():
                raise _Cancelled
            buf += chunk
            if len(buf) > length:
                raise _RangeError("The download is larger than expected.")
            if on_bytes:
                on_bytes(len(buf))
    if cancel is not None and cancel.is_set():
        raise _Cancelled
    return bytes(buf)


def read_entry(buf: bytes, f: EngineFile | LegacyTreePin) -> bytes:
    """The checked contents of the zip entry whose local header starts at buf[0]."""
    if len(buf) < 30 or buf[:4] != b"PK\x03\x04":
        raise _RangeError(f"The download has no zip entry where {f.path} should be.")
    name_len, extra_len = struct.unpack("<HH", buf[26:30])
    if buf[30 : 30 + name_len] != f.path.encode():
        raise _RangeError(f"The download has the wrong file where {f.path} should be.")
    body_at = 30 + name_len + extra_len
    body = buf[body_at : body_at + f.compressed_size]
    if len(body) != f.compressed_size:
        raise _RangeError(f"The download of {f.path} is incomplete.", "network")
    try:
        if f.compression == 8:
            data = zlib.decompressobj(-15).decompress(body, f.extracted_size + 1)  # bounded
        elif f.compression == 0:
            data = body
        else:
            raise _RangeError(f"{f.path} uses an unsupported compression.")
    except zlib.error as e:
        raise _RangeError(f"The download of {f.path} is corrupt.") from e
    if len(data) != f.extracted_size or hashlib.sha256(data).hexdigest() != f.sha256:
        raise _RangeError(f"{f.path} failed its SHA-256 check.")
    return data


def _target(staging: Path, name: str) -> Path:
    target = (staging / name).resolve()
    if not target.is_relative_to(staging.resolve()):
        raise _Refused(f"The engine download contains an unsafe path ({name!r}).")
    return target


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
        self._full_zip = False  # parts can't be fetched: offer the whole zip, at its real size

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

    def _parts(self) -> EngineFiles | None:
        """The files to fetch one by one, or None when the whole zip is the download."""
        pin, files = self.pin, self.pin.files
        if files is None or self._full_zip:
            return None
        if (files.tag, files.zip_sha256, files.zip_size) != (pin.tag, pin.sha256, pin.size):
            log.warning("engine_files.json is for %s, not for the pinned release", files.tag)
            return None
        return files

    def _download_bytes(self) -> int:
        parts = self._parts()
        return parts.download_bytes if parts else self.pin.size

    def status(self, message: str | None = None) -> EngineStatus:
        active, previous = self._pointer()
        if previous is not None and not (self.root / previous).is_dir():
            previous = None
        size = self._download_bytes()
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
                "update_available",
                f"Engine {active} is installed; {self.pin.tag} is available ({mib} MiB).",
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
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir()
            if parts := self._parts():
                self._fetch_parts(parts, staging, progress, cancel)
            else:
                tmp = Path(tempfile.mkdtemp(prefix=".download-", dir=self.root))
                zip_path = tmp / self.pin.url.rsplit("/", 1)[-1]
                self._download(zip_path, progress, cancel)
                self._extract(zip_path, staging, cancel)
                zip_path.unlink(missing_ok=True)
            self._finish(staging)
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
        parts = self._parts()
        extracted = parts.extracted_bytes if parts else self.pin.extracted_bytes
        need = self._download_bytes() + extracted
        free = shutil.disk_usage(self.root).free
        if free < need:
            raise _Refused(
                f"Not enough free disk space for the engine: about {need // 1048576} MiB needed, "
                f"{free // 1048576} MiB free. Free some space and try again."
            )

    def _fetch_parts(
        self,
        parts: EngineFiles,
        staging: Path,
        progress: Progress | None,
        cancel: threading.Event | None,
    ) -> None:
        """Fetch each range and write its files, every one checked against its pinned SHA-256."""
        for f in parts.files:  # the whole list first
            if _safe_name(f.path) != f.path:
                raise _Refused(f"The engine file list contains an unsafe path ({f.path!r}).")
        done, total = 0, parts.download_bytes
        for start, end, files in parts.ranges:

            def on_bytes(n: int, before: int = done) -> None:
                if progress:
                    progress(before + n, total)

            for last_try in (False, True):
                try:
                    buf = fetch_range(
                        self._open, self.pin.url, start, end - start, on_bytes, cancel
                    )
                    if len(buf) != end - start:
                        raise _RangeError("The engine download is incomplete.", "network")
                    view = memoryview(buf)
                    for f in files:
                        at = f.local_header_offset - start
                        self._write(staging, f.path, read_entry(bytes(view[at : f.end - start]), f))
                    break
                except _RangeError as e:
                    log.warning("engine range %d-%d: %s", start, end, e)
                    if e.kind == "network" and last_try:
                        raise _Refused(f"{e} Check your connection and try again.") from e
                    if e.kind == "range" or last_try:
                        # Never switch by itself: the user agreed to the small size.
                        self._full_zip = True
                        raise _Refused(
                            "The small download did not work here. The full download is "
                            f"{round(self.pin.size / 1048576)} MiB; start it again to use that."
                        ) from e
            done += end - start

    @staticmethod
    def _write(staging: Path, name: str, data: bytes) -> None:
        target = _target(staging, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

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
        with zipfile.ZipFile(zip_path) as zf:
            names = [(i, _safe_name(i.filename)) for i in zf.infolist()]  # whole archive first
            for info, name in names:
                if info.is_dir() or not self.pin.wants(name):
                    continue
                if cancel is not None and cancel.is_set():
                    raise _Cancelled
                target = _target(staging, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)

    def _finish(self, staging: Path) -> None:
        """Add the bundled file, then check the DLLs and the required files."""
        pin = self.pin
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

        def on_bytes(n: int) -> None:
            if progress:
                progress(n, want)

        try:
            buf = fetch_range(
                self._open, self.pin.url, lt.local_header_offset, want, on_bytes, cancel
            )
            return read_entry(buf, lt)
        except _Cancelled:
            raise LegacyTreeCancelled("Download cancelled.") from None
        except _RangeError as e:
            raise LegacyTreeError(str(e), e.kind) from e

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
