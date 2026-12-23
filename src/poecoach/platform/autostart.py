"""Start with Windows: one value under the user's Run key, which is the only record of it."""

from __future__ import annotations

import os
import sys
from pathlib import Path

if sys.platform == "win32":
    import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager's "Startup apps" switch: it leaves the Run value and notes its own answer here.
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = "poe-coach"
TRAY_ARG = "--tray"  # ui.app.main: start hidden in the tray
MAX_COMMAND = 260  # Microsoft's documented limit for a Run command

TURNED_OFF = "Windows has this turned off. Turn it on in Task Manager, under Startup apps."
TOO_LONG = "The poe-coach folder path is too long to start with Windows. Move it and try again."
NOT_HERE = "poe-coach can't start with Windows on this PC."


def _exe() -> Path:
    name = "poe-coach.exe" if getattr(sys, "frozen", False) else "pythonw.exe"
    return Path(sys.executable).with_name(name)


def command() -> str:
    module = "" if getattr(sys, "frozen", False) else " -m poecoach.ui.app"
    return f'"{_exe()}"{module} {TRAY_ARG}'


def is_available() -> bool:
    return sys.platform == "win32" and _exe().is_file()


def _read(key: str) -> object:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, VALUE_NAME)[0]
    except OSError:
        return None


def _turned_off() -> bool:
    flag = _read(APPROVED_KEY)
    return isinstance(flag, bytes) and bool(flag) and flag[0] % 2 == 1  # odd = off


def is_enabled() -> bool:
    """Will Windows start this copy? A value left by a copy that has moved doesn't count."""
    if not is_available():
        return False
    stored = _read(RUN_KEY)
    return (
        isinstance(stored, str)
        and os.path.normcase(stored) == os.path.normcase(command())
        and not _turned_off()
    )


def set_enabled(on: bool) -> str | None:
    """Turn it on or off. Returns a message for the user when that didn't work, else None."""
    if not is_available():
        return NOT_HERE if on else None
    if on and len(command()) > MAX_COMMAND:
        return TOO_LONG
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE
        ) as key:
            if on:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as e:
        return f"Could not change the Windows startup setting: {e.strerror or e}"
    return TURNED_OFF if on and _turned_off() else None
