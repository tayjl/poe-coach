"""PoB2 headless worker: `python -m poecoach.calc.worker --engine DIR --user DIR`.

One request per stdin line, one response per stdout line (JSON, UTF-8). The first line written
after boot is the `version` response, which tells the client the engine is ready; a failed
boot writes `{"ok": false, "err": ...}` and exits non-zero.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
from pathlib import Path
from typing import BinaryIO

HEADLESS_LUA = Path(__file__).with_name("headless.lua")
_LUA_GLOBALSINDEX = -10002  # LuaJIT / Lua 5.1 pseudo-index of the globals table


def protect_stdout() -> BinaryIO:
    """Return a private binary handle on the real stdout, then point fd 1 at stderr.

    PoB prints debug text through the C stdout; without this it would corrupt the JSON stream.
    """
    ipc_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(ipc_fd, "wb", buffering=0)


def serve(handle, stdin: BinaryIO, out: BinaryIO) -> None:
    """Answer each request line with `handle(line) -> response line`, until stdin closes."""
    for raw in stdin:
        try:
            line = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            out.write(b'{"ok": false, "err": "bad request"}\n')
            continue
        if line:
            out.write(handle(line).encode("utf-8") + b"\n")


class LuaHost:
    """A LuaJIT state (lua51.dll from the engine folder) running headless.lua.

    Subprocess-only: it chdirs into the engine folder and adds its DLL directory process-wide.
    """

    def __init__(self, engine_dir: Path, user_dir: Path) -> None:
        # Lua loads lua-utf8.dll and PoB loads Data/, Modules/ relative to the engine folder.
        os.add_dll_directory(str(engine_dir))
        # Lua asks for ".\lua-utf8.dll", and a frozen exe doesn't search the current folder.
        ctypes.windll.kernel32.SetDllDirectoryW(str(engine_dir))
        os.chdir(engine_dir)
        user_dir.mkdir(parents=True, exist_ok=True)
        lib = ctypes.CDLL(str(engine_dir / "lua51.dll"))
        vp, ci, cp, sz = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t
        lib.luaL_newstate.restype = vp
        lib.luaL_openlibs.argtypes = [vp]
        lib.luaL_loadbuffer.argtypes = [vp, cp, sz, cp]
        lib.luaL_loadbuffer.restype = ci
        lib.lua_pcall.argtypes = [vp, ci, ci, ci]
        lib.lua_pcall.restype = ci
        lib.lua_getfield.argtypes = [vp, ci, cp]
        lib.lua_setfield.argtypes = [vp, ci, cp]
        lib.lua_pushlstring.argtypes = [vp, cp, sz]
        lib.lua_tolstring.argtypes = [vp, ci, ctypes.POINTER(sz)]
        lib.lua_tolstring.restype = vp
        lib.lua_settop.argtypes = [vp, ci]
        self._lib = lib
        self._state = lib.luaL_newstate()
        if not self._state:
            raise RuntimeError("could not create a Lua state")
        lib.luaL_openlibs(self._state)
        self._set_global("POECOACH_ENGINE_DIR", engine_dir.as_posix())
        self._set_global("POECOACH_USER_DIR", user_dir.as_posix())
        code = HEADLESS_LUA.read_bytes()
        if lib.luaL_loadbuffer(self._state, code, len(code), b"@headless.lua") != 0:
            raise RuntimeError(self._pop_text())
        if lib.lua_pcall(self._state, 0, 0, 0) != 0:
            raise RuntimeError(self._pop_text())

    def _set_global(self, name: str, value: str) -> None:
        data = value.encode("utf-8")
        self._lib.lua_pushlstring(self._state, data, len(data))
        self._lib.lua_setfield(self._state, _LUA_GLOBALSINDEX, name.encode())

    def _pop_text(self) -> str:
        n = ctypes.c_size_t()
        ptr = self._lib.lua_tolstring(self._state, -1, ctypes.byref(n))
        text = ctypes.string_at(ptr, n.value).decode("utf-8", "replace") if ptr else "unknown error"
        self._lib.lua_settop(self._state, 0)
        return text

    def rpc(self, line: str) -> str:
        data = line.encode("utf-8")
        self._lib.lua_getfield(self._state, _LUA_GLOBALSINDEX, b"__rpc")
        self._lib.lua_pushlstring(self._state, data, len(data))
        failed = self._lib.lua_pcall(self._state, 1, 1, 0) != 0
        text = self._pop_text()
        if failed:  # __rpc never raises, so this is an engine fault
            return json.dumps({"ok": False, "err": f"engine fault: {text}"})
        return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="poecoach.calc.worker")
    parser.add_argument("--engine", type=Path, required=True, help="engine version folder")
    parser.add_argument("--user", type=Path, required=True, help="PoB user-data folder for us")
    args = parser.parse_args(argv)

    out = protect_stdout()
    try:
        host = LuaHost(args.engine.resolve(), args.user.resolve())
    except Exception as exc:  # noqa: BLE001 - report any boot failure to the client
        out.write(json.dumps({"ok": False, "err": f"boot failed: {exc}"}).encode() + b"\n")
        return 1
    out.write(host.rpc('{"op":"version"}').encode("utf-8") + b"\n")
    serve(host.rpc, sys.stdin.buffer, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
