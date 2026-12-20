"""Client for the PoB2 headless worker: one persistent subprocess, timeouts, restart with backoff.

Any failure raises `EngineError` with a reason a human can read; callers turn that into a Rough
verdict with `rough_fallback`. Nothing here blocks on a restart: while the backoff runs, calls fail
fast so the card stays on the heuristic result.
"""

from __future__ import annotations

import dataclasses
import json
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from poecoach.core.models import Method, Verdict
from poecoach.engine.manager import EngineManager

BOOT_TIMEOUT = 60.0
OP_TIMEOUT = 10.0
LOAD_TIMEOUT = 60.0  # a cold build load (and its replay after a restart) is far slower than a swap
MAX_LOG_BYTES = 1_000_000
BACKOFF = (1.0, 2.0, 4.0, 8.0, 16.0, 30.0)  # seconds before the 1st, 2nd, ... restart attempt


class EngineError(Exception):
    """The engine could not answer; the message is the reason shown to the user."""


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
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if command is None:
            if engine_dir is None or user_dir is None:
                raise ValueError("engine_dir and user_dir are required without a command")
            command = [
                sys.executable, "-m", "poecoach.calc.worker",
                "--engine", str(engine_dir), "--user", str(user_dir),
            ]  # fmt: skip
        self._command = list(command)
        self._log_path = (user_dir / "worker.log") if user_dir else None
        self._boot_timeout = boot_timeout
        self._op_timeout = op_timeout
        self._load_timeout = load_timeout
        self._backoff = tuple(backoff)
        self._clock = clock
        self._lock = threading.Lock()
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
            raise EngineError(status.message or f"PoB engine is {status.state}")
        user_dir = manager.root.parent / "engine-user"
        return cls(manager.version_dir(status.active_version), user_dir, **kwargs)

    # -- public ops ---------------------------------------------------------------------------

    def load(self, xml: str) -> dict[str, Any]:
        """Load a PoB2 build XML; returns its stats (plus `legacy_tree: "0_5"` on the old tree)."""
        with self._lock:
            self._xml = None  # a failed load must not be replayed after a restart
            self._ensure_running()
            res = self._exchange({"op": "load", "xml": xml}, self._load_timeout)
            self._xml = xml
            self._failures = 0
            return res

    def stats(self) -> dict[str, Any]:
        return self._op({"op": "stats"})

    def eval_item(self, slot: str, text: str, full_dps: bool = False) -> dict[str, Any]:
        """Swap `text` into `slot` of the loaded build: {before, after, delta, full_dps_enabled}."""
        return self._op({"op": "eval_item", "slot": slot, "text": text, "full_dps": full_dps})

    def tree(self, version: str = "1_0") -> dict[str, Any]:
        """The passive tree's geometry (nodes, edges, groups, bounds); needs no loaded build."""
        return self._op({"op": "tree", "version": version})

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
            return res

    def _ensure_running(self) -> None:
        if self._closing:
            raise EngineError("PoB engine is closed")
        if self._proc is not None and self._proc.poll() is None:
            return
        if self._proc is not None:  # it died between calls
            self._fail("PoB worker exited")
        now = self._clock()
        if now < self._retry_at:
            raise EngineError(f"PoB worker is restarting; retry in {self._retry_at - now:.0f}s")
        self._spawn()
        if self._xml is not None:
            try:
                self._exchange({"op": "load", "xml": self._xml}, self._load_timeout)
            except EngineError:
                self._xml = None  # the worker is alive but empty; don't pretend it has a build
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
            raise self._fail(f"PoB worker timed out after {timeout:g}s ({what})") from None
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
        raise EngineError(err)

    def _closed(self) -> EngineError:
        self._kill()
        return EngineError("PoB engine is closed")

    def _fail(self, reason: str) -> EngineError:
        """Kill the worker, schedule the next restart attempt, and return the error to raise."""
        self._kill()
        delay = self._backoff[min(self._failures, len(self._backoff) - 1)] if self._backoff else 0
        self._failures += 1
        self._retry_at = self._clock() + delay
        return EngineError(reason)

    def _kill(self) -> None:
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


def rough_fallback(verdict: Verdict, error: Exception | str) -> Verdict:
    """The verdict to show when the PoB check failed: Rough, with the reason in `warnings`."""
    reason = str(error) or "unknown error"
    return dataclasses.replace(
        verdict,
        method=Method.ROUGH,
        engine_version=None,
        warnings=(*verdict.warnings, f"PoB check unavailable: {reason}"),
    )
