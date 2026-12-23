"""Locate the PoE2 files we read. Every function returns None instead of raising."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from xml.etree import ElementTree

POE2_STEAM_APP_ID = "2694490"
_DEFAULT_INSTALLDIR = "Path of Exile 2"
_FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"
_FOLDERID_DOWNLOADS = "{374DE290-123F-4565-9164-39C4925E467B}"


def _program_files_dirs() -> list[Path]:
    names = ("ProgramFiles(x86)", "ProgramFiles")
    return [Path(v) for n in names if (v := os.environ.get(n))]


def _steam_dirs() -> list[Path]:
    """Where Steam says it is, for one that isn't under Program Files."""
    if sys.platform != "win32":
        return []
    import winreg

    out = []
    for hive, key, name in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                out.append(Path(winreg.QueryValueEx(k, name)[0]))
        except (OSError, TypeError):
            continue
    return out


def _library_paths(vdf: Path) -> list[Path]:
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    # VDF escapes backslashes: "C:\\Program Files (x86)\\Steam"
    return [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', text)]


def find_client_log(
    steam_roots: Iterable[Path] | None = None,
    standalone_dirs: Iterable[Path] | None = None,
    game: Path | None = None,
) -> Path | None:
    """Client.txt beside the running `game`, via Steam libraries with appmanifest_2694490.acf,
    then the standalone install."""
    try:
        if game is not None and (log := game.parent / "logs" / "Client.txt").is_file():
            return log
        roots = (
            list(steam_roots)
            if steam_roots is not None
            else [*(p / "Steam" for p in _program_files_dirs()), *_steam_dirs()]
        )
        libraries: list[Path] = []
        for root in roots:
            libraries.append(root)
            libraries.extend(_library_paths(root / "steamapps" / "libraryfolders.vdf"))
        for lib in libraries:
            manifest = lib / "steamapps" / f"appmanifest_{POE2_STEAM_APP_ID}.acf"
            if not manifest.is_file():
                continue
            m = re.search(
                r'"installdir"\s+"([^"]+)"',
                manifest.read_text(encoding="utf-8", errors="replace"),
            )
            installdir = m.group(1) if m else _DEFAULT_INSTALLDIR
            log = lib / "steamapps" / "common" / installdir / "logs" / "Client.txt"
            if log.is_file():
                return log
        dirs = (
            list(standalone_dirs)
            if standalone_dirs is not None
            else [p / "Grinding Gear Games" / _DEFAULT_INSTALLDIR for p in _program_files_dirs()]
        )
        for d in dirs:
            log = d / "logs" / "Client.txt"
            if log.is_file():
                return log
    except (OSError, ValueError):
        return None
    return None


def _known_folder(folder_id: str) -> Path | None:
    """A shell folder by its id; follows OneDrive redirection."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    ole32 = ctypes.OleDLL("ole32")
    shell32 = ctypes.OleDLL("shell32")
    guid = GUID()
    ole32.CLSIDFromString(folder_id, ctypes.byref(guid))
    out = ctypes.c_wchar_p()
    try:
        shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
        return Path(out.value) if out.value else None
    finally:
        ole32.CoTaskMemFree(out)


def _user_folder(folder_id: str, name: str) -> Path | None:
    try:
        folder = _known_folder(folder_id)
    except (OSError, AttributeError):
        folder = None
    if folder is None:
        folder = Path.home() / name
    return folder if folder.is_dir() else None


def documents_dir() -> Path | None:
    return _user_folder(_FOLDERID_DOCUMENTS, "Documents")


def downloads_dir() -> Path | None:
    return _user_folder(_FOLDERID_DOWNLOADS, "Downloads")


def poe2_docs_dir(documents: Path | None = None) -> Path | None:
    docs = documents if documents is not None else documents_dir()
    if docs is None:
        return None
    d = docs / "My Games" / "Path of Exile 2"
    return d if d.is_dir() else None


def config_ini_path(poe2_docs: Path | None = None) -> Path | None:
    d = poe2_docs if poe2_docs is not None else poe2_docs_dir()
    f = d / "poe2_production_Config.ini" if d else None
    return f if f is not None and f.is_file() else None


def buildplanner_dir(poe2_docs: Path | None = None) -> Path | None:
    d = poe2_docs if poe2_docs is not None else poe2_docs_dir()
    b = d / "BuildPlanner" if d else None
    return b if b is not None and b.is_dir() else None


def buildplanner_home() -> Path | None:
    """Where the game looks for `.build` files, whether or not that folder is there yet."""
    d = poe2_docs_dir()
    return d / "BuildPlanner" if d else None


def _settings_build_path(settings: Path) -> Path | None:
    """`<Misc buildPath>` of PoB2 Settings.xml (Main.lua:609) if set and an existing folder."""
    try:
        misc = ElementTree.parse(settings).getroot().find("Misc")
    except (OSError, ElementTree.ParseError):
        return None
    value = misc.get("buildPath") if misc is not None else None
    if not value:
        return None
    try:
        p = Path(value)
        return p if p.is_dir() else None
    except (OSError, ValueError):
        return None


def pob2_builds_dir(override: Path | None = None, documents: Path | None = None) -> Path | None:
    """Where PoB2 saves builds: override, Settings.xml buildPath, <Documents>/.../Builds, portable.

    PoB2 source: Modules/Main.lua:87-91 (userPath), :609 (buildPath), :884 (defaultBuildPath).
    """
    try:
        if override is not None and override.is_dir():
            return override
        docs = documents if documents is not None else documents_dir()
        if docs is not None:
            user = docs / "Path of Building (PoE2)"
            custom = _settings_build_path(user / "Settings.xml")
            if custom is not None:
                return custom
            if (user / "Builds").is_dir():
                return user / "Builds"
        appdata = os.environ.get("APPDATA")
        if appdata:
            portable = Path(appdata) / "Path of Building Community (PoE2)" / "Builds"
            if portable.is_dir():
                return portable
    except (OSError, ValueError):
        return None
    return None
