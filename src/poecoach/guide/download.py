"""Downloaded build guides: find them in Downloads, read them, put them in the game's folder.

Guide sites hand out a zip with one `.build` file per stage. Only those files are taken, by their
bare names: the game doesn't look into subfolders. The zip is untrusted, so names, sizes and counts
are checked before anything is written. No Qt, no database.
"""

from __future__ import annotations

import contextlib
import itertools
import logging
import lzma
import math
import os
import re
import shutil
import struct
import tempfile
import time
import zipfile
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from poecoach.guide.stages import (
    Family,
    Stage,
    build_family,
    group_families,
    has_content,
    split_name,
)
from poecoach.ingest.buildfile import BuildFile, BuildFileError, parse_build_bytes
from poecoach.ingest.pobsaves import file_date

MAX_FILE = 2 * 1024 * 1024  # a real one is about 10 kB
MAX_FILES = 60
MAX_ENTRIES = 2000  # in the whole zip
MAX_SCAN = 60  # newest files of Downloads that are opened
MAX_FOUND = 5

log = logging.getLogger(__name__)

_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DEVICES = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.IGNORECASE)


_DAMAGED = (  # what reading a broken or hostile zip can raise, besides OSError
    zipfile.BadZipFile,
    zlib.error,
    lzma.LZMAError,
    struct.error,
    EOFError,
    ValueError,
    RuntimeError,
)


class GuideFileError(Exception):
    """The message is for the player."""


@dataclass(frozen=True)
class GuideDownload:
    """One guide that can be added: a zip, or the loose `.build` files of one guide."""

    paths: tuple[Path, ...]
    title: str
    author: str
    stages: int
    at: str  # ISO: when it was downloaded
    state: str = "new"  # "new" | "added" (nothing to do) | "older_there" (would replace files)
    replaces: int = 0  # files that would go
    there: int = 0  # stages of the guides those are from
    there_titles: tuple[str, ...] = ()
    key: str = ""  # the guide's family key
    stale: bool = False  # the copy that is there is newer
    whole: bool = True  # all of the guide, not just some stages


@dataclass(frozen=True)
class AddedGuide:
    path: Path  # one of its files: what a pair stores as its guide
    title: str
    stages: int
    followed: bool  # a pair follows it now


@dataclass(frozen=True)
class Placement:
    """What adding would do to the game's folder."""

    write: Mapping[str, str]  # name in the folder -> name in the download
    names: Mapping[str, str]  # name in the download -> its name in the folder, new or not
    old: Mapping[Path, str]  # file there now that would go -> name of one that comes instead
    there: Family | None = None  # what is there of the download's (main) guide
    loses: tuple[Family, ...] = ()  # the guides there that files go from, each whole


def _safe_name(name: str) -> str | None:
    """A bare file name Windows takes, or None."""
    name = _BAD_CHARS.sub("_", name).strip().rstrip(". ")
    stem = name[: -len(".build")] if name.lower().endswith(".build") else ""
    if not stem.strip(". _") or len(name) > 180 or _DEVICES.match(name):
        return None
    return name


def _read_zip(path: Path) -> dict[str, bytes]:
    found: list[tuple[PurePosixPath, zipfile.ZipInfo]] = []
    out: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as zf:
        entries = zf.infolist()
        if len(entries) > MAX_ENTRIES:
            raise GuideFileError("That zip holds too many files to be a build guide.")
        for info in entries:
            inside = PurePosixPath(info.filename.replace("\\", "/"))
            if info.is_dir() or not inside.name.lower().endswith(".build"):
                continue
            if inside.name.startswith(".") or "__MACOSX" in inside.parts:
                continue
            found.append((inside, info))
        if len(found) > MAX_FILES:
            raise GuideFileError("That zip holds too many files to be a build guide.")
        twice = Counter(inside.name.lower() for inside, _ in found)
        for inside, info in found:
            if info.flag_bits & 1:
                raise GuideFileError("That zip has a password.")
            # "Act 1/Tree.build" and "Act 2/Tree.build" may not become one file
            folder = inside.parent.name if twice[inside.name.lower()] > 1 else ""
            name = _safe_name(f"{folder} - {inside.name}" if folder else inside.name)
            if name is None:
                continue
            taken = {n.lower() for n in out}
            name = next(n for n in _numbered(name) if n.lower() not in taken)
            with zf.open(info) as f:
                data = f.read(MAX_FILE + 1)
            if len(data) > MAX_FILE:
                raise GuideFileError("A file in that zip is too big to be a build guide.")
            out[name] = data
    return out


def read_guide_files(paths: Iterable[Path]) -> dict[str, bytes]:
    """File name -> content of every readable guide file in `paths` (zips and `.build` files).
    Raises GuideFileError when there is none."""
    out: dict[str, bytes] = {}
    for path in paths:
        try:
            if path.suffix.lower() == ".zip":
                out |= _read_zip(path)
            elif path.suffix.lower() == ".build" and (name := _safe_name(path.name)):
                with path.open("rb") as f:
                    data = f.read(MAX_FILE + 1)
                if len(data) <= MAX_FILE:
                    out[name] = data
        except _DAMAGED as e:
            raise GuideFileError("That zip is damaged. Download it again.") from e
        except OSError as e:
            raise GuideFileError("Can't read that file. Is it still downloading?") from e
    good = {name: data for name, data in out.items() if _parsed(name, data) is not None}
    if not good:
        raise GuideFileError("No build guide in there. A guide download holds .build files.")
    return good


def _parsed(name: str, data: bytes, folder: Path | None = None) -> BuildFile | None:
    try:
        return parse_build_bytes(data, (folder or Path()) / name)
    except BuildFileError:
        return None


def main_family(files: Mapping[str, bytes], folder: Path | None = None) -> Family:
    """The guide with the most stages in `files`, as if they lay in `folder`."""
    builds = [b for name, data in files.items() if (b := _parsed(name, data, folder)) is not None]
    return max(group_families(builds), key=lambda f: len(f.stages))


def guide_title(family: Family) -> str:
    """The guide's name without the stage, from the least shortened file name. A file whose name
    has no stage ("My character") speaks for the guide only when there is no other."""
    titles = [t for s in family.stages if (t := _title_of(s))]
    names = [_name_of(s) for s in family.stages]
    return max(titles or names, key=len, default="") or family.author or "Guide"


def stage_count(family: Family) -> int:
    """Stages with something in them: Mobalytics adds an empty file for a linked character."""
    return sum(map(has_content, family.stages)) or len(family.stages)


def _title_of(stage: Stage) -> str:
    """The guide's name in one file, without its stage; "" when no stage was found in it."""
    if title := split_name(stage.build)[0]:
        return title
    if stage.label == stage.title:
        return ""
    name = stage.build.name.strip() or stage.build.path.stem
    title = name.removeprefix(stage.label).removesuffix(stage.label).strip(" -:|")
    return "" if title.isdigit() else title  # "Interlude 2"


def _name_of(stage: Stage) -> str:
    return _title_of(stage) or stage.build.name.strip(" -:|") or stage.build.path.stem


def _same_stage(a: Stage, b: Stage) -> bool:
    """Do two files of one guide hold the same stage? Alone, a file named "Title - Endgame"
    doesn't show which part of its name is the stage, so its label says too much."""
    (title_a, stage_a), (title_b, stage_b) = (
        [x.lower() for x in split_name(s.build)] for s in (a, b)
    )
    alike = title_a.startswith(title_b) or title_b.startswith(title_a)
    return a.label.lower() == b.label.lower() or (alike and stage_a == stage_b != "")


def _numbered(name: str) -> Iterator[str]:
    yield name
    for n in itertools.count(2):  # stages.py leaves this out of the stage's name
        yield f"{name[: -len('.build')]} [{n}].build"


def plan(files: Mapping[str, bytes], folder: Path | None, whole: bool = True) -> Placement:
    """Compare `files` with the game's folder. Only files of the same guide are ever replaced: a
    name another guide uses gets a number instead. `whole`: `files` are all of a guide, so its
    other stages there are left over from an older copy and would show twice; else only stages
    that `files` have too go. Raises GuideFileError if a file in the way can't be read."""
    there: dict[str, tuple[Path, bytes | None]] = {}
    for path in sorted(folder.glob("*.build")) if folder and folder.is_dir() else ():
        try:
            there[path.name.lower()] = path, path.read_bytes()
        except OSError:
            there[path.name.lower()] = path, None
    new = {Path(n): b for n, data in files.items() if (b := _parsed(n, data))}
    held = {
        path: b
        for path, data in there.values()
        if data and (b := _parsed(path.name, data, path.parent))
    }
    # grouped together, as the app will read them afterwards
    guides = group_families([*new.values(), *held.values()])
    guide_of = {s.build.path: f for f in guides for s in f.stages}

    write: dict[str, str] = {}
    names: dict[str, str] = {}
    old: dict[Path, str] = {}
    for name, data in files.items():
        for final in _numbered(name):
            if final.lower() in (n.lower() for n in names.values()):
                continue
            path, now = there.get(final.lower(), (None, b""))
            if path is not None and now is None:
                raise GuideFileError(f"Can't read {path.name} in the game's folder.")
            if path is None or now != data:
                if path is not None and guide_of.get(path) is not guide_of[Path(name)]:
                    continue  # another guide's
                write[final] = name
                if path is not None:
                    old[path] = final
            names[name] = final
            break
    kept = {n.lower() for n in names.values()}
    for f in guides:
        mine = [s for s in f.stages if s.build.path in new]
        for s in f.stages:
            path = s.build.path
            if not mine or path in new or path in old or path.name.lower() in kept:
                continue
            # without a link only an equal title shows that it's this guide's, not the player's own
            title = split_name(s.build)[0].lower()
            ours = s.build.link.strip() or (
                title and any(title == split_name(m.build)[0].lower() for m in mine)
            )
            if (whole and ours) or any(_same_stage(s, m) for m in mine):
                old[path] = names[mine[0].build.path.name]
    main = guide_of[main_family(files).stages[0].build.path]
    before = {f.key: [held[s.build.path] for s in f.stages if s.build.path in held] for f in guides}
    return Placement(
        write,
        names,
        old,
        build_family(main.key, before[main.key]) if before[main.key] else None,
        tuple(
            build_family(f.key, before[f.key])
            for f in guides
            if any(s.build.path in old for s in f.stages)
        ),
    )


def is_whole(paths: Iterable[Path]) -> bool:
    """A zip holds all of a guide; loose files may be only some of its stages."""
    return all(p.suffix.lower() == ".zip" for p in paths)


def describe(paths: Iterable[Path], folder: Path | None) -> GuideDownload:
    """What `paths` hold. Raises GuideFileError."""
    paths = tuple(paths)
    files = read_guide_files(paths)
    family = main_family(files)
    whole = is_whole(paths)
    todo = plan(files, folder, whole)
    before = newest(s.build.path for s in todo.there.stages) if todo.there else 0.0
    return GuideDownload(
        paths,
        guide_title(family),
        family.author,
        stage_count(family),
        file_date(newest(paths)),
        "older_there" if todo.old else "new" if todo.write else "added",
        replaces=len(todo.old),
        there=sum(map(stage_count, todo.loses)),
        there_titles=tuple(map(guide_title, todo.loses)),
        key=family.key,
        stale=newest(paths) < before and bool(todo.old or (whole and todo.write)),
        whole=whole,
    )


def newest(paths: Iterable[Path]) -> float:
    return max(map(_mtime, paths), default=0.0)


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def find_downloads(downloads: Path | None, folder: Path | None) -> list[GuideDownload]:
    """The newest guides in the Downloads folder, newest first. Reads only zips and `.build`
    files at its top; anything that isn't a guide is passed over without a word."""
    if downloads is None:
        return []
    try:
        files = [p for p in downloads.iterdir() if p.suffix.lower() in (".zip", ".build")]
    except OSError:
        return []
    files.sort(key=_mtime, reverse=True)
    groups: list[tuple[Path, ...]] = []
    loose: list[Path] = []
    for path in files[:MAX_SCAN]:
        if path.suffix.lower() == ".zip":
            groups.append((path,))
        else:
            loose.append(path)
    groups += _by_guide(loose)
    groups.sort(key=lambda g: max(map(_mtime, g)), reverse=True)
    found: list[GuideDownload] = []
    seen: dict[str, float] = {}  # guide -> stages in the newest download of it
    for group in groups:
        try:
            guide = describe(group, folder)
        except GuideFileError:
            continue
        except Exception:  # anything can lie in Downloads: one odd file must not hide the rest
            log.warning("unreadable download passed over", exc_info=True)
            continue
        if seen.get(guide.key, 0) >= guide.stages:  # an older download, or "guide (1).zip"
            continue
        seen[guide.key] = math.inf if guide.whole else guide.stages
        if guide.stale:
            continue
        found.append(guide)
        if len(found) == MAX_FOUND:
            break
    return found


def _by_guide(loose: Iterable[Path]) -> list[tuple[Path, ...]]:
    builds = []
    for path in loose:
        try:
            if path.stat().st_size <= MAX_FILE:
                builds.append(parse_build_bytes(path.read_bytes(), path))
        except (OSError, BuildFileError):
            continue
    return [tuple(s.build.path for s in f.stages) for f in group_families(builds)]


def place(files: Mapping[str, bytes], folder: Path, todo: Placement, keep: Path, at: float) -> None:
    """Write `todo.write` into `folder`, dated `at` (the download's time, so a later look can
    tell which is newer; one in the future would outdate every later download). The files in
    `todo.old` are copied to `keep` first and then go. All or nothing: a failure puts the folder
    back and raises GuideFileError."""
    at = min(max(at, 0.0), time.time())
    staged: list[tuple[Path, Path]] = []
    added: list[Path] = []
    kept: list[tuple[Path, Path]] = []
    try:
        folder.mkdir(exist_ok=True)
        if todo.old:
            keep.mkdir(parents=True)
            for path in todo.old:
                copy = keep / path.name
                shutil.copy2(path, copy)
                if copy.read_bytes() != path.read_bytes():
                    raise OSError(f"copy of {path.name} differs")
                kept.append((path, copy))
        for final, name in todo.write.items():
            # not *.build until it is whole: the game and our own scan read that pattern
            fd, tmp = tempfile.mkstemp(prefix=".poe-coach-", suffix=".tmp", dir=folder)
            staged.append((Path(tmp), folder / final))
            with os.fdopen(fd, "wb") as f:
                f.write(files[name])
            os.utime(tmp, (at, at))
        for path, _copy in kept:
            path.unlink()
        for tmp_path, final in staged:
            os.rename(tmp_path, final)  # on Windows it never overwrites
            added.append(final)
    except OSError as e:
        for final in added:
            with contextlib.suppress(OSError):
                final.unlink()
        for path, copy in kept:
            with contextlib.suppress(OSError):
                if not path.exists():
                    shutil.copy2(copy, path)
        raise GuideFileError("Couldn't save the guide. Is one of its files open?") from e
    finally:
        for tmp_path, _final in staged:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
