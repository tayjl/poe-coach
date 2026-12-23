"""Win32 helpers for the UI via ctypes. Read-only except our own hotkeys and our own windows.

Nothing here sends input to, injects into or reads memory from another process. Off Windows every
function returns a neutral value so imports and tests work anywhere.
"""

from __future__ import annotations

import fnmatch
import ntpath
import struct
import sys
import time

IS_WINDOWS = sys.platform == "win32"

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
VK_ESCAPE = 0x1B

_POE_EXE_PATTERN = "PathOfExile*.exe"
_QT_KEY_F1 = 0x01000030
_QT_KEY_F24 = 0x01000047
_QT_KEY_ESCAPE = 0x01000000
_QUNS_RUNNING_D3D_FULL_SCREEN = 3
_ERROR_ALREADY_EXISTS = 183
_ASFW_ANY = 0xFFFFFFFF
_CF_HDROP = 15
_GMEM_MOVEABLE = 0x0002

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.VkKeyScanW.argtypes = [wintypes.WCHAR]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CreateEventW.restype = wintypes.HANDLE
    _kernel32.CreateEventW.argtypes = [
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    _kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalLock.restype = wintypes.LPVOID
    for _call in (_kernel32.GlobalLock, _kernel32.GlobalUnlock, _kernel32.GlobalFree):
        _call.argtypes = [wintypes.HGLOBAL]
    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]


def claim_instance(name: str, wake: bool = True) -> int | None:
    """Be the one running copy called `name`: returns the event the next copy will set, held until
    this process ends. None = another copy has it; `wake` has just told it to show itself."""
    if not IS_WINDOWS:
        return 0
    handle = _kernel32.CreateEventW(None, False, False, "Local\\" + name)
    if handle and ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        if wake:
            _user32.AllowSetForegroundWindow(_ASFW_ANY)  # or its window opens behind this one
            _kernel32.SetEvent(handle)
        _kernel32.CloseHandle(handle)
        return None
    return handle or 0


def copy_file(path: str, hwnd: int) -> bool:
    """Put the file on the clipboard for our window `hwnd`, as Explorer's Copy does. Not through Qt:
    it adds the path as text, and the path has the Windows user name. False = nothing copied."""
    if not IS_WINDOWS:
        return False
    # DROPFILES: where the names start, no drop point, wide characters
    data = struct.pack("<IiiII", 20, 0, 0, 0, 1) + (path + "\0\0").encode("utf-16-le")
    for _ in range(10):  # another program may have it open for a moment
        if _user32.OpenClipboard(hwnd):
            break
        time.sleep(0.01)
    else:
        return False
    try:
        memory = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(data))
        start = memory and _kernel32.GlobalLock(memory)
        if not start:
            return False
        ctypes.memmove(start, data, len(data))
        _kernel32.GlobalUnlock(memory)
        if _user32.EmptyClipboard() and _user32.SetClipboardData(_CF_HDROP, memory):
            return True  # the memory is Windows' now
        _kernel32.GlobalFree(memory)
        return False
    finally:
        _user32.CloseClipboard()


def exe_matches_poe(exe: str | None) -> bool:
    """True for PathOfExile.exe, PathOfExileSteam.exe, PathOfExile_x64.exe (case-insensitive)."""
    if not exe:
        return False
    return fnmatch.fnmatch(ntpath.basename(exe).casefold(), _POE_EXE_PATTERN.casefold())


def foreground_exe() -> str | None:
    """Full path of the process that owns the foreground window, or None."""
    if not IS_WINDOWS:
        return None
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = _kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        return buf.value
    finally:
        _kernel32.CloseHandle(handle)


def is_poe_foreground() -> bool:
    return exe_matches_poe(foreground_exe())


def register_hotkey(hotkey_id: int, modifiers: int, vk: int) -> bool:
    """Register a thread-level hotkey (WM_HOTKEY goes to the calling thread's queue)."""
    if not IS_WINDOWS:
        return False
    return bool(_user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, vk))


def unregister_hotkey(hotkey_id: int) -> None:
    if IS_WINDOWS:
        _user32.UnregisterHotKey(None, hotkey_id)


def is_exclusive_fullscreen() -> bool:
    """True when a Direct3D exclusive-fullscreen app owns the screen (overlays can't show)."""
    if not IS_WINDOWS:
        return False
    state = ctypes.c_int(0)
    if _shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return False
    return state.value == _QUNS_RUNNING_D3D_FULL_SCREEN


def vk_from_qt_key(key: int) -> int | None:
    """Map a Qt.Key value to a Windows virtual-key code; None if we can't."""
    if key == _QT_KEY_ESCAPE:
        return VK_ESCAPE
    if _QT_KEY_F1 <= key <= _QT_KEY_F24:
        return 0x70 + (key - _QT_KEY_F1)  # VK_F1..VK_F24
    if 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A or key == 0x20:
        return key  # digits, letters and space share ASCII and VK values
    if 0x21 <= key <= 0x7E and IS_WINDOWS:
        scan = _user32.VkKeyScanW(chr(key))
        return scan & 0xFF if scan != -1 else None
    return None
