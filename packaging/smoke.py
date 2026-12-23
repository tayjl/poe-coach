"""Check a built folder: `uv run python packaging/smoke.py DIST/poe-coach [--engine ENGINE_ROOT]`.

Everything runs as a made-up player in a new temp folder: own app data, Documents and game log, so
no real data is read or written. ENGINE_ROOT (the folder holding active.json) is copied there;
without it the PoB checks are skipped. The app is closed the way Setup closes it.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).parents[1]
FIX = ROOT / "tests" / "fixtures"
RING = FIX / "items" / "01_ring_rare_advanced.txt"


def check(ok: bool, what: str, detail: object = "") -> None:
    print(
        f"{'ok  ' if ok else 'FAIL'} {what}" + (f": {detail}" if detail != "" else ""), flush=True
    )
    if not ok:
        raise SystemExit(1)


def made_up_player(tmp: Path) -> None:
    """Point every folder the app looks in at `tmp`, for this process and the ones it starts."""
    docs = tmp / "home" / "Documents" / "My Games" / "Path of Exile 2"
    logs = tmp / "programs" / "Grinding Gear Games" / "Path of Exile 2" / "logs"
    for folder in (docs, logs, tmp / "local", tmp / "roaming"):
        folder.mkdir(parents=True)
    os.environ |= {
        "LOCALAPPDATA": str(tmp / "local"),
        "APPDATA": str(tmp / "roaming"),
        "USERPROFILE": str(tmp / "home"),
        "ProgramFiles": str(tmp / "programs"),
        "ProgramFiles(x86)": str(tmp / "programs"),
    }
    shutil.copyfile(FIX / "clientlog" / "campaign.txt", logs / "Client.txt")
    shutil.copytree(FIX / "build", docs / "BuildPlanner")
    (docs / "poe2_production_Config.ini").write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )


def saved_pair() -> None:
    """What the player would do in the app first: choose the character and paste a PoB code."""
    from poecoach.core.services import Services, SourceChoice
    from poecoach.ingest.pobcode import encode_pob_code
    from poecoach.platform.paths import documents_dir

    check(documents_dir() == Path(os.environ["USERPROFILE"], "Documents"), "Documents is made up")
    code = encode_pob_code((FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8"))
    services = Services()
    services.create_pair("TestLich", build=SourceChoice("code", code=code), activate=True)
    services.close()


def run_cli(app: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run(
        [str(app / "poecoach.exe"), *args], capture_output=True, encoding="utf-8", timeout=180
    )
    if "Traceback" in r.stderr:
        check(False, "poecoach.exe " + " ".join(args), r.stderr)
    return r.returncode, r.stdout.strip()


def mcp_tools(app: Path) -> list[str]:
    """The tools `poecoach mcp` offers, asked over stdio as an AI app does."""
    hello = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "smoke", "version": "0"},
    }
    proc = subprocess.Popen(
        [str(app / "poecoach.exe"), "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    killer = threading.Timer(60, proc.kill)  # a server that never answers
    killer.start()
    try:
        for message in (
            {"id": 1, "method": "initialize", "params": hello},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
        ):
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline() or b"{}") if "id" in message else {}
        proc.stdin.close()
        proc.wait(15)
        return [t["name"] for t in reply.get("result", {}).get("tools", [])]
    finally:
        killer.cancel()
        proc.kill()


def package_data(app: Path) -> None:
    src = ROOT / "src" / "poecoach"
    files = [
        p
        for p in src.rglob("*")
        if p.is_file() and p.suffix != ".py" and "__pycache__" not in p.parts
    ]
    digest = {p: hashlib.sha256(p.read_bytes()).digest() for p in files}
    bad = []
    for p, want in digest.items():
        built = app / "_internal" / "poecoach" / p.relative_to(src)
        if not built.is_file() or hashlib.sha256(built.read_bytes()).digest() != want:
            bad.append(str(p.relative_to(src)))
    check(
        bool(files) and not bad, f"{len(files)} package data files are in the build", bad or "same"
    )


def processes(app: Path) -> dict[int, str]:
    """pid -> command line of everything running from the built folder."""
    script = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8;"  # a path may have any letter
        " Get-CimInstance Win32_Process | Where-Object ExecutablePath |"
        " Select-Object ProcessId, ExecutablePath, CommandLine | ConvertTo-Json -Compress"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout
    return {
        p["ProcessId"]: p["CommandLine"] or ""
        for p in json.loads(out)
        if Path(p["ExecutablePath"]).is_relative_to(app)
    }


def visible_windows(pids: set[int]) -> list[str]:
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            title = ctypes.create_unicode_buffer(200)
            user32.GetWindowTextW(wintypes.HWND(hwnd), title, 200)
            found.append(title.value)
        return True

    user32.EnumWindows(each, 0)
    return found


def close_like_setup(app: Path) -> int:
    """Have Windows' Restart Manager close what uses these exes, as installer.iss does (force)."""
    rm = ctypes.WinDLL("rstrtmgr")
    session, key = wintypes.DWORD(), ctypes.create_unicode_buffer(33)
    if error := rm.RmStartSession(ctypes.byref(session), 0, key):
        return error
    try:
        files = (wintypes.LPCWSTR * 2)(str(app / "poe-coach.exe"), str(app / "poecoach.exe"))
        return rm.RmRegisterResources(session, 2, files, 0, None, 0, None) or rm.RmShutdown(
            session, 1, None
        )
    finally:
        rm.RmEndSession(session)


def wait_for(condition, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while not (done := condition()) and time.monotonic() < end:
        time.sleep(0.5)
    return bool(done)


def fetched(tmp: Path) -> list[tuple[str, int]]:
    """What the app has asked the price source for, and the answers' HTTP status."""
    uri = (tmp / "local" / "poe-coach" / "coach.db").as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        return conn.execute("SELECT url, status FROM http_cache").fetchall()


def run_app(app: Path, tmp: Path, engine: bool, *args: str) -> None:
    errors = tmp / "app-errors.txt"
    with errors.open("wb") as err:
        proc = subprocess.Popen([str(app / "poe-coach.exe"), *args], stdout=err, stderr=err)
    name = " ".join(["poe-coach.exe", *args])
    try:
        if engine:
            started = wait_for(
                lambda: any("--pob-worker" in c for c in processes(app).values()), 60
            )
            check(started, f"{name} started its PoB worker")
        time.sleep(5)
        check(proc.poll() is None, f"{name} is running")
        if not args:  # over HTTPS, from the packaged app: the engine's download needs the same
            online = wait_for(lambda: any(status == 200 for _, status in fetched(tmp)), 60)
            check(online, f"{name} fetched the price lists", len(fetched(tmp)))
        titles = visible_windows(set(processes(app)))
        check(titles == ([] if args else ["poe-coach"]), f"{name} windows on screen", titles)
        check((error := close_like_setup(app)) == 0, f"{name} closes when Setup asks", error)
        check(wait_for(lambda: proc.poll() is not None, 15), f"{name} exit code", proc.returncode)
        check(wait_for(lambda: not processes(app), 10), f"{name} left no process behind")
    finally:
        for pid in processes(app):
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    text = errors.read_text(encoding="utf-8", errors="replace").strip()
    check("Traceback" not in text, f"{name} wrote no traceback", text or "nothing written")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="the built folder")
    parser.add_argument("--engine", type=Path, help="engine folder to copy (it is only read)")
    args = parser.parse_args()
    app = args.app.resolve()
    check(not processes(app), "nothing runs from this folder yet")

    size = sum(p.stat().st_size for p in app.rglob("*") if p.is_file())
    print(f"     {app}: {size / 1e6:.1f} MB")
    package_data(app)

    # a Windows user name can have a space and any letter
    prefix = "poe-coach smöke Ж "
    with tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True) as d:
        tmp = Path(d)
        made_up_player(tmp)
        if args.engine:
            shutil.copytree(args.engine, tmp / "local" / "poe-coach" / "engine")

        from poecoach import __version__

        code, out = run_cli(app, "--version")
        check((code, out) == (0, f"poecoach {__version__}"), "poecoach.exe --version", out)
        code, out = run_cli(app, "status", "--json", "--db", str(tmp / "empty.db"))
        check(code == 1 and json.loads(out)["character"] is None, "status, new database", out)
        saved_pair()
        code, out = run_cli(app, "status", "--json")
        check(code == 0 and json.loads(out)["character"] == "TestLich", "status, saved pair", out)
        if args.engine:
            code, out = run_cli(app, "item", "--json", str(RING))
            verdict = json.loads(out)["verdict"] or {}
            check(code == 0 and verdict.get("method") == "pob", "item check on the PoB engine", out)
        check(bool(names := mcp_tools(app)), "poecoach.exe mcp lists its tools", names)
        run_app(app, tmp, bool(args.engine))
        run_app(app, tmp, False, "--tray")
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
