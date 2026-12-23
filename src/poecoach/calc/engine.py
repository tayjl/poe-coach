"""Client for the PoB2 headless worker: one persistent subprocess, timeouts, restart with backoff.

Any failure raises `EngineError` with a reason a human can read and a code; the card then says it
can't tell, and why. Nothing here blocks on a restart: while the backoff runs, calls fail fast.
"""

from __future__ import annotations

import json
import queue
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from poecoach.engine.manager import EngineManager
from poecoach.ingest.pobcode import PobCodeError
from poecoach.ingest.pobxml import active_spec, parse_root

BOOT_TIMEOUT = 60.0
OP_TIMEOUT = 10.0
LOAD_TIMEOUT = 60.0  # a cold build load (and its replay after a restart) is far slower than a swap
MAX_LOG_BYTES = 1_000_000
BACKOFF = (1.0, 2.0, 4.0, 8.0, 16.0, 30.0)  # seconds before the 1st, 2nd, ... restart attempt
IDLE_TIMEOUT = 600.0  # the worker exits this long after the later of the last op and `touch()`
NO_DPS = "PoB has no DPS number"  # how headless.lua starts that refusal
ILLEGAL_SLOT = "illegal_slot"  # EngineError.code for a swap the game would not allow
WORN_UNKNOWN = "worn_unknown"  # and for one against a worn item whose base PoB doesn't know
UNKNOWN_BASE = "unknown_base"  # for an item PoB can't build
NO_SWITCH = "no_switch"  # for a condition PoB's Configuration has no plain tick for
NO_NUMBERS = "no_numbers"  # for a swap that leaves an infinite DPS or none that can be compared
EMPTY_SLOT = "empty_slot"  # for the mods of a slot that holds nothing


class EngineError(Exception):
    """The engine could not answer; the message is the reason shown to the user."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        # What kind of refusal it is (REFUSALS in verdict/explain.py), for callers to branch on;
        # None = PoB's own words, without a code
        self.code = code


def worker_command() -> list[str]:
    """How to start the worker. A frozen app has no `python -m`: its console exe does it, because
    the windowed one has no stdin or stdout of its own (packaging/cli_entry.py)."""
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).with_name("poecoach.exe")), "--pob-worker"]
    return [sys.executable, "-m", "poecoach.calc.worker"]


class EngineClient:
    def __init__(
        self,
        engine_dir: Path | None = None,
        user_dir: Path | None = None,
        *,
        command: Sequence[str] | None = None,
        boot_timeout: float = BOOT_TIMEOUT,
        op_timeout: float = OP_TIMEOUT,
        load_timeout: float = LOAD_TIMEOUT,
        backoff: Sequence[float] = BACKOFF,
        idle_timeout: float = IDLE_TIMEOUT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if command is None:
            if engine_dir is None or user_dir is None:
                raise ValueError("engine_dir and user_dir are required without a command")
            command = [*worker_command(), "--engine", str(engine_dir), "--user", str(user_dir)]
        self._command = list(command)
        self._log_path = (user_dir / "worker.log") if user_dir else None
        self._boot_timeout = boot_timeout
        self._op_timeout = op_timeout
        self._load_timeout = load_timeout
        self._backoff = tuple(backoff)
        self._clock = clock
        self._idle_timeout = idle_timeout
        self._last_activity = clock()
        self._idle_timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._timer_lock = threading.Lock()  # guards `_idle_timer` only
        self._closing = False  # set by close() and never cleared, so nothing respawns afterwards
        self._proc: subprocess.Popen[bytes] | None = None
        self._lines: queue.Queue[bytes | None] = queue.Queue()
        self._failures = 0
        self._retry_at = 0.0
        self._xml: str | None = None  # re-sent after a restart
        self.version: dict[str, Any] = {}

    @classmethod
    def from_manager(cls, manager: EngineManager, **kwargs: Any) -> EngineClient:
        status = manager.status()
        if status.state not in ("ready", "update_available") or not status.active_version:
            raise EngineError(status.message or f"PoB engine is {status.state}", "no_engine")
        user_dir = manager.root.parent / "engine-user"
        return cls(manager.version_dir(status.active_version), user_dir, **kwargs)

    # -- public ops ---------------------------------------------------------------------------

    def load(self, xml: str) -> dict[str, Any]:
        """Load a PoB2 build XML; returns its stats (plus `legacy_tree: "0_5"` on the old tree)."""
        with self._lock:
            self._xml = None  # a failed load must not be replayed after a restart
            self._ensure_running()
            try:
                res = self._exchange(
                    {"op": "load", "xml": xml, "nodes": _expected(xml).get("nodes", [])},
                    self._load_timeout,
                )
                self._failures = 0
                if (why := load_mismatch(xml, res)) is not None:
                    raise EngineError(f"load_mismatch: {why}", "bad_build")
            except EngineError:
                # A build that failed to load can break every later load in the same worker.
                # No backoff: the next call gets a fresh one at once.
                self._kill()
                raise
            self._xml = xml
            self._last_activity = self._clock()
            return res

    def stats(self, *, recalc: bool = False) -> dict[str, Any]:
        """The loaded build's numbers; `recalc` computes them again from PoB's tables as they
        are now, so a swap that was not put back shows."""
        return self._op({"op": "stats", "recalc": recalc})

    def skills(self) -> dict[str, Any]:
        """Every active skill of the loaded build's own socket groups, each as if it were the main
        one: {skills: [{group, index, id, name, part, value, unit, granted, triggered}], enemy}.
        `group` and `index` are 1-based; `value` and `unit` are None when PoB has no number."""
        res = self._op({"op": "skills"})
        unknown = {"part": None, "value": None, "unit": None}
        return {"skills": [unknown | s for s in res["skills"]], "enemy": res.get("enemy")}

    def eval_item(
        self,
        slot: str,
        text: str,
        full_dps: bool = False,
        extras: Sequence[tuple[int, int]] = (),
        swaps: Sequence[tuple[str, str | None]] = (),
        conditions: Sequence[str] = (),
        match_worn: bool = False,
    ) -> dict[str, Any]:
        """Swap `text` into `slot` of the loaded build: {before, after, delta, item,
        full_dps_enabled}. `swaps` ((slot, text or None to empty it) pairs) changes several
        slots at once and replaces `slot` and `text`. With `extras` ((group, index) pairs)
        also `extras: [{group, index, dps_pct}]`, dps_pct None when that skill has no number.
        `stops` names the skills that had a number and lost it; `delta.dps` is then absent for
        the main one. EngineError when the build itself has no number, or with code
        ILLEGAL_SLOT.
        `conditions` (names from `item`) computes both sides with those ticked in PoB's
        Configuration, else NO_SWITCH. `match_worn` gives the new item the worn one's runes and
        quality where the player could; `matched` lists which of "runes" and "quality"."""
        req: dict[str, Any] = {"op": "eval_item", "slot": slot, "text": text, "full_dps": full_dps}
        if swaps:
            req["swaps"] = [{"slot": s, "text": t} for s, t in swaps]
        if extras:
            req["extras"] = [list(pair) for pair in extras]
        if conditions:
            req["conditions"] = list(conditions)
        if match_worn:
            req["match_worn"] = True
        res = self._op(req)
        if extras:
            res["extras"] = [{"dps_pct": None} | e for e in res["extras"]]
        return res

    def mod_groups(self, slot: str, level: int) -> list[dict[str, Any]]:
        """[{group, level, lines}]: per mod group that can appear on the item worn in `slot`, a
        middle roll of the best tier up to `level`, without the lines PoB can't read or that wait
        for a condition. EngineError EMPTY_SLOT when nothing is worn there."""
        return list(self._op({"op": "mod_groups", "slot": slot, "level": level})["groups"])

    def eval_nodes(
        self,
        add: Sequence[int] = (),
        remove: Sequence[int] = (),
        attribute: tuple[int, str] | None = None,
    ) -> dict[str, Any]:
        """What the loaded build would show with passive nodes added or removed, without a
        reload: {before, after, delta}. `add` must connect to the allocated set (through itself),
        else EngineError("not_connected: <id>"). `attribute=(node_id, "Strength" | "Dexterity" |
        "Intelligence")` previews that Free Attribute choice (node allocated or in `add`)."""
        req: dict[str, Any] = {"op": "eval_nodes", "add": list(add), "remove": list(remove)}
        if attribute is not None:
            req["attribute"] = {"id": attribute[0], "name": attribute[1]}
        return self._op(req)

    def tree(self, version: str = "1_0") -> dict[str, Any]:
        """The passive tree's geometry (nodes, edges, groups, bounds); needs no loaded build."""
        return self._op({"op": "tree", "version": version})

    def touch(self) -> None:
        """Note activity outside the engine (a Client.txt line) so the idle clock restarts.
        Never starts the worker."""
        self._last_activity = self._clock()

    def close(self) -> None:
        self._closing = True
        proc = self._proc
        if proc is not None:  # unblock a caller holding the lock: its read sees EOF and raises
            try:
                proc.kill()
            except OSError:
                pass
        with self._lock:
            self._kill()

    # -- internals ----------------------------------------------------------------------------

    def _op(self, request: dict[str, Any]) -> Any:
        with self._lock:
            self._ensure_running()
            res = self._exchange(request, self._op_timeout)
            self._failures = 0  # only a real answer ends the backoff, not a good boot hello
            self._last_activity = self._clock()
            return res

    def _ensure_running(self) -> None:
        if self._closing:
            raise EngineError("PoB engine is closed", "no_engine")
        if self._proc is not None and self._proc.poll() is None:
            return
        if self._proc is not None:  # it died between calls
            self._fail("PoB worker exited")
        now = self._clock()
        if now < self._retry_at:
            raise EngineError(
                f"PoB worker is restarting; retry in {self._retry_at - now:.0f}s", "crashed"
            )
        self._spawn()
        if self._xml is not None:
            try:
                self._exchange({"op": "load", "xml": self._xml}, self._load_timeout)
            except EngineError:
                self._xml = None  # don't pretend the next worker has a build
                self._kill()
                raise

    def _spawn(self) -> None:
        stderr: Any = subprocess.DEVNULL
        if self._log_path is not None:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            # PoB's debug noise (also avoids a full pipe); append so a crash log survives a respawn.
            too_big = self._log_path.exists() and self._log_path.stat().st_size > MAX_LOG_BYTES
            stderr = self._log_path.open("wb" if too_big else "ab")
        try:
            self._proc = subprocess.Popen(
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise self._fail(f"cannot start the PoB worker ({exc})") from exc
        finally:
            if stderr is not subprocess.DEVNULL:
                stderr.close()
        if self._closing:  # close() ran before it could see this process
            raise self._closed()
        self._lines = queue.Queue()  # one reader thread and one queue per process
        threading.Thread(target=self._pump, args=(self._proc, self._lines), daemon=True).start()
        try:
            hello = self._unwrap(self._read(self._boot_timeout, "boot"))
        except EngineError:
            if self._closing:
                raise self._closed() from None
            raise
        if self._closing:
            raise self._closed()
        self.version = hello if isinstance(hello, dict) else {}
        self._last_activity = self._clock()
        self._arm_idle(self._idle_timeout)

    def _arm_idle(self, delay: float) -> None:
        """One sleeping timer thread (no polling); it re-arms itself for the time still left."""
        if self._idle_timeout <= 0:
            return
        timer = threading.Timer(delay, self._idle_check)
        timer.daemon = True
        with self._timer_lock:  # the busy branch calls this without `_lock`: swap, never add
            if self._closing:
                return
            if self._idle_timer is not None:
                self._idle_timer.cancel()
            self._idle_timer = timer
            timer.start()

    def _idle_check(self) -> None:
        """Stop the worker if it has been idle for `idle_timeout`, else wait out the rest.

        Skips while an op holds the lock (that op is activity). The next op restarts the worker
        and replays the loaded build, as after a crash but without a backoff."""
        if self._closing:
            return
        if not self._lock.acquire(blocking=False):
            self._arm_idle(self._idle_timeout)
            return
        try:
            if self._closing or self._proc is None:
                return
            left = self._idle_timeout - (self._clock() - self._last_activity)
            if left > 0:
                self._arm_idle(left)
            else:
                self._kill()
        finally:
            self._lock.release()

    @staticmethod
    def _pump(proc: subprocess.Popen[bytes], lines: queue.Queue[bytes | None]) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                lines.put(line)
        except (OSError, ValueError):  # the client closed the pipe while killing the worker
            pass
        lines.put(None)  # EOF: the process exited or closed its stdout

    def _exchange(self, request: dict[str, Any], timeout: float) -> Any:
        assert self._proc is not None and self._proc.stdin is not None
        try:
            self._proc.stdin.write(json.dumps(request).encode("utf-8") + b"\n")
            self._proc.stdin.flush()
        except OSError as exc:
            raise self._fail(f"PoB worker is gone ({exc})") from exc
        return self._unwrap(self._read(timeout, request["op"]))

    def _read(self, timeout: float, what: str) -> dict[str, Any]:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            why = f"PoB worker timed out after {timeout:g}s ({what})"
            raise self._fail(why, "timeout") from None
        if line is None:
            raise self._fail(f"PoB worker exited during {what}")
        try:
            msg = json.loads(line)
        except ValueError:
            msg = None
        if not isinstance(msg, dict) or "ok" not in msg:
            raise self._fail("PoB worker sent a malformed reply")
        return msg

    def _unwrap(self, msg: dict[str, Any]) -> Any:
        if msg["ok"]:
            return msg.get("res")
        err = str(msg.get("err", "unknown error"))
        if err.startswith("boot failed"):
            raise self._fail(err)
        # The worker is alive and said no (bad item, bad build): not a crash, so no restart.
        raise EngineError(err, msg.get("code"))

    def _closed(self) -> EngineError:
        self._kill()
        return EngineError("PoB engine is closed", "no_engine")

    def _fail(self, reason: str, code: str = "crashed") -> EngineError:
        """Kill the worker, schedule the next restart attempt, and return the error to raise."""
        self._kill()
        delay = self._backoff[min(self._failures, len(self._backoff) - 1)] if self._backoff else 0
        self._failures += 1
        self._retry_at = self._clock() + delay
        return EngineError(reason, code)

    def _kill(self) -> None:
        with self._timer_lock:
            timer, self._idle_timer = self._idle_timer, None
        if timer is not None:
            timer.cancel()
        proc, self._proc = self._proc, None
        if proc is None:
            return
        proc.kill()
        for stream in (proc.stdin, proc.stdout):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass
        proc.wait()


def _expected(xml: str) -> dict[str, Any]:
    """What the build XML asks for (class, ascendancy, level, node ids); a missing fact is absent.

    Unreadable XML gives {}: the worker's own error is the better message.
    """
    try:
        root = parse_root(xml)
    except PobCodeError:
        return {}
    out: dict[str, Any] = {}
    if (build := root.find("Build")) is not None:
        if build.get("targetVersion") is None:
            out["no_target_version"] = True
        if build.get("level") is not None:
            out["level"] = build.get("level")
    spec = active_spec(root.find("Tree"))
    if spec is not None:
        for key, attr in (("class", "classInternalId"), ("ascendancy", "ascendancyInternalId")):
            if spec.get(attr) is not None:
                out[key] = spec.get(attr)
        out["nodes"] = [int(n) for n in dict.fromkeys(re.findall(r"\d+", spec.get("nodes", "")))]
    return out


def load_mismatch(xml: str, res: Any) -> str | None:
    """Why PoB's loaded build differs from what `xml` asked for, else None.

    PoB loads a default Ranger without a word when the Spec's `nodes` is missing, so the worker
    reports what it loaded and we compare. A check is skipped when the xml or the reply doesn't
    carry that fact (older saves, a worker that doesn't report). The node check only asks that
    some listed node got allocated: old saves list nodes the current tree has dropped, so an
    exact count would reject real builds (the composer checks node ids exactly, before writing).
    """
    loaded = res.get("loaded") if isinstance(res, dict) else None
    if not isinstance(loaded, dict):
        return None
    want = _expected(xml)
    if want.get("no_target_version"):
        return "the build has no targetVersion, so PoB may keep the previous build's state"
    if "class" in want and str(loaded.get("class")) != want["class"]:
        return f"class is {loaded.get('class')}, build says {want['class']}"
    if "ascendancy" in want and loaded.get("ascendancy") != want["ascendancy"]:
        return f"ascendancy is {loaded.get('ascendancy')!r}, build says {want['ascendancy']!r}"
    if "level" in want and str(loaded.get("level")) != want["level"]:
        return f"level is {loaded.get('level')}, build says {want['level']}"
    if want.get("nodes") and not loaded.get("allocated"):
        return f"none of the {len(want['nodes'])} nodes are allocated"
    return None
