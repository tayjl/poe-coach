"""A file on the clipboard, in a window station of its own: never the real clipboard."""

import subprocess
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("Windows clipboard", allow_module_level=True)

CODE = """
import ctypes, sys
from ctypes import wintypes
user32, shell32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("shell32")
user32.CreateWindowStationW.restype = user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
station = user32.CreateWindowStationW(None, 0, 0x37F, None)
assert station and user32.SetProcessWindowStation(wintypes.HANDLE(station)), "no own station"
desktop = user32.CreateDesktopW("test", None, None, 0, 0x1FF, None)
assert desktop and user32.SetThreadDesktop(wintypes.HANDLE(desktop)), "no own desktop"
user32.CreateWindowExW.restype = wintypes.HWND
hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)

from poecoach.platform.win32 import copy_file
assert copy_file(sys.argv[1], hwnd)
assert user32.OpenClipboard(None)
formats, last = [], 0
while last := user32.EnumClipboardFormats(last):
    formats.append(last)
user32.GetClipboardData.restype = wintypes.HANDLE
shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
drop = user32.GetClipboardData(15)
name = ctypes.create_unicode_buffer(300)
count = shell32.DragQueryFileW(drop, 0xFFFFFFFF, None, 0)
shell32.DragQueryFileW(drop, 0, name, 300)
user32.CloseClipboard()
print(formats, count, ascii(name.value))
"""


def test_only_the_file_is_copied_not_its_path_as_text(tmp_path):
    file = tmp_path / "J\u00f6rg \u0416" / "report.txt"
    run = subprocess.run(
        [sys.executable, "-c", CODE, str(file)], capture_output=True, text=True, timeout=60
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == f"[15] 1 {ascii(str(file))}"  # 15: files; text would be 1 or 13
