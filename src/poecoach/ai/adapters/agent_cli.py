"""One agent CLI process per question: no shell, an empty folder, and no process left behind."""

from __future__ import annotations

import codecs
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from poecoach.ai import AiError, Chunk
from poecoach.ai.adapters import Feed
from poecoach.ai.brief import Prompt
from poecoach.ai.keys import redact
from poecoach.ai.profile import AdapterProfile, find_command

log = logging.getLogger(__name__)

_MAX_COMMAND = 32_000  # Windows allows 32,767 characters
_MAX_OUTPUT = 20_000_000  # bytes, events included
_MAX_LINE = 4_000_000  # characters in one JSON line
_EXIT_GRACE_S = 2.0  # how long a helper may hold the output open after the agent has ended
_PLACEHOLDER = re.compile(r"\{(prompt|system_file|model)\}")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_TOOL_TEXT = "The agent tried to use a tool, so it was stopped."
_CODEX_TOOLS = ("command_execution", "file_change", "mcp_tool_call", "web_search")


def run(profile: AdapterProfile, prompt: Prompt, cancel: threading.Event) -> Iterator[Chunk]:
    """Text chunks, then a done chunk. AiError for anything else, a cancel included."""
    exe = find_command(profile.command[0])
    if exe is None:
        raise AiError("not_found", f"{profile.display_name} isn't installed, or isn't on PATH.")
    with tempfile.TemporaryDirectory(prefix="poecoach-ask-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        argv, stdin = _command(profile, exe, prompt, Path(tmp) / "instructions.md")
        started = time.monotonic()
        proc, tree = _start(profile, argv, work)
        feed = Feed(cancel, profile.timeout_s)
        errors = bytearray()
        threads = [
            threading.Thread(target=target, args=args, daemon=True, name=f"ai-{target.__name__}")
            for target, args in (
                (_write, (proc, stdin.encode("utf-8", "replace"))),
                (_read, (proc, feed)),
                (_read_errors, (proc, errors)),
            )
        ]
        try:
            for thread in threads:
                thread.start()
            yield from _answer(profile, proc, tree, feed, errors, threads[2])
        finally:
            feed.stop()
            tree.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                log.warning("ask %s: the process didn't end", profile.name)
            for thread in threads:
                thread.join(timeout=2)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except OSError:
                    pass
            took = time.monotonic() - started
            log.info("ask %s: exit %s after %.1f s", profile.name, proc.returncode, took)


def _command(
    profile: AdapterProfile, exe: Path, prompt: Prompt, system_file: Path
) -> tuple[list[str], str]:
    """The arguments, and what goes to stdin."""
    template = profile.command[1:]
    if profile.default_model:
        template += profile.model_args
    used = {m.group(1) for part in template for m in _PLACEHOLDER.finditer(part)}
    text = prompt.user
    if "system_file" in used:
        system_file.write_text(prompt.system, encoding="utf-8")
    else:
        text = f"{prompt.system}\n{prompt.user}"
    values = {"prompt": text, "system_file": str(system_file), "model": profile.default_model}
    # Windows hands a .cmd file to cmd.exe, which reads the arguments again: an item name with an
    # & in it could then start a program.
    if exe.suffix.lower() in (".cmd", ".bat"):
        if "prompt" in used:
            raise AiError(
                "command",
                f"{exe.name} can't take the question as an argument safely. "
                "Remove {prompt} from its adapter file, so that it goes to standard input.",
            )
        if any(re.search(r'[&|<>^%!"]', values[name]) for name in used):
            raise AiError("command", f"{exe.name} can't be started safely from this folder.")
    # one pass, so a placeholder inside the player's text is never filled in
    argv = [
        str(exe),
        *(_PLACEHOLDER.sub(lambda m: values[m.group(1)], part) for part in template),
    ]
    if len(subprocess.list2cmdline(argv)) > _MAX_COMMAND:
        raise AiError("command", "The question is too long for this agent's command line.")
    return argv, "" if "prompt" in used else text


def _start(
    profile: AdapterProfile, argv: list[str], work: Path
) -> tuple[subprocess.Popen[bytes], _Tree]:
    tree = _Tree()
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=work,
            env={**os.environ, **dict(profile.env)},
            **tree.popen_args,
        )
    except (OSError, ValueError) as e:
        tree.kill()
        reason = f"error {e.winerror}" if getattr(e, "winerror", None) else type(e).__name__
        raise AiError("start", f"{profile.display_name} couldn't be started ({reason}).") from None
    if not tree.adopt(proc):
        proc.kill()
        tree.kill()
        proc.communicate()
        raise AiError("start", f"{profile.display_name} couldn't be started safely.")
    return proc, tree


def _write(proc: subprocess.Popen[bytes], data: bytes) -> None:
    try:
        proc.stdin.write(data)
        proc.stdin.close()
    except (OSError, ValueError):
        pass  # it ended without reading everything; its exit code says why


def _read(proc: subprocess.Popen[bytes], feed: Feed) -> None:
    try:
        while data := proc.stdout.read1(65536):
            if not feed.put(data):
                return
    except (OSError, ValueError):
        pass
    feed.put(None)


def _read_errors(proc: subprocess.Popen[bytes], tail: bytearray) -> None:
    try:
        while data := proc.stderr.read1(65536):
            tail += data
            del tail[:-4000]
    except (OSError, ValueError):
        pass


def _answer(
    profile: AdapterProfile,
    proc: subprocess.Popen[bytes],
    tree: _Tree,
    feed: Feed,
    errors: bytearray,
    errors_thread: threading.Thread,
) -> Iterator[Chunk]:
    reader = _READERS[profile.output]()
    ended_at: float | None = None

    def idle() -> None:
        nonlocal ended_at
        if proc.poll() is None:
            return
        ended_at = ended_at or time.monotonic()
        if time.monotonic() - ended_at > _EXIT_GRACE_S:
            tree.kill()

    size = 0
    for data in feed.items(idle):
        size += len(data)
        if size > _MAX_OUTPUT:
            raise AiError("too_long", "The answer was far too long, so it was stopped.")
        for text in reader.feed(data):
            yield Chunk("text", text)
    for text in reader.feed(b"", final=True):
        yield Chunk("text", text)
    try:
        code = proc.wait(timeout=_EXIT_GRACE_S)
    except subprocess.TimeoutExpired:
        code = 0  # it has said everything; the caller ends it
    if code == 0 and reader.error is None:
        yield Chunk("done")
        return
    errors_thread.join(timeout=1)
    detail = _short(reader.error or reader.last_error or errors.decode("utf-8", "replace"))
    raise AiError(
        "agent",
        f"{profile.display_name} stopped with an error: {detail}"
        if detail
        else f"{profile.display_name} stopped with an error (exit code {code}).",
    )


def _short(text: str) -> str:
    text = redact(" ".join(_ANSI.sub("", text).split()))
    return text if len(text) <= 300 else "…" + text[-299:]


# -- what the agents print ----------------------------------------------------------------


class _Text:
    """Plain text, passed on as it comes."""

    def __init__(self) -> None:
        self.error: str | None = None  # the agent said it failed
        self.last_error: str | None = None  # it complained; only matters if it also failed
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def feed(self, data: bytes, final: bool = False) -> Iterator[str]:
        if text := self._decoder.decode(data, final):
            yield text


class _JsonLines(_Text):
    def __init__(self) -> None:
        super().__init__()
        self._rest = ""

    def feed(self, data: bytes, final: bool = False) -> Iterator[str]:
        self._rest += self._decoder.decode(data, final)
        *lines, self._rest = self._rest.split("\n")
        if final:
            lines.append(self._rest)
            self._rest = ""
        if len(self._rest) > _MAX_LINE:
            raise AiError("too_long", "The answer was far too long, so it was stopped.")
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # a stray notice between the events
            if isinstance(event, dict) and (text := self.event(event)):
                yield text

    def event(self, event: dict[str, Any]) -> str | None:
        raise NotImplementedError


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


class _Claude(_JsonLines):
    """`--output-format stream-json --include-partial-messages`."""

    def __init__(self) -> None:
        super().__init__()
        self._sent = False

    def event(self, event: dict[str, Any]) -> str | None:
        if event.get("type") == "stream_event":
            inner = _dict(event.get("event"))
            if _dict(inner.get("content_block")).get("type") == "tool_use":
                raise AiError("tool", _TOOL_TEXT)
            delta = _dict(inner.get("delta"))
            if delta.get("type") == "text_delta":
                self._sent = True
                return _str(delta.get("text"))
        elif event.get("type") == "result":
            result = _str(event.get("result"))
            if event.get("is_error"):  # an API error still has the subtype "success"
                self.error = result or _str(event.get("subtype")) or "unknown error"
            elif not self._sent:
                return result
        return None


class _Codex(_JsonLines):
    """`codex exec --json`: whole messages, not pieces of them."""

    def __init__(self) -> None:
        super().__init__()
        self._sent = False

    def event(self, event: dict[str, Any]) -> str | None:
        kind, item = event.get("type"), _dict(event.get("item"))
        if item.get("type") in _CODEX_TOOLS:
            raise AiError("tool", _TOOL_TEXT)
        if kind == "item.completed" and item.get("type") == "agent_message":
            text = _str(item.get("text"))
            if text and self._sent:
                text = f"\n\n{text}"
            self._sent = self._sent or bool(text)
            return text
        if kind == "turn.failed":
            self.error = _str(_dict(event.get("error")).get("message")) or "unknown error"
        elif kind == "error":  # also sent for a dropped connection that it then restores
            self.last_error = _str(event.get("message"))
        return None


class _OpenCode(_JsonLines):
    """`opencode run --format json`."""

    def __init__(self) -> None:
        super().__init__()
        self._part: Any = None

    def event(self, event: dict[str, Any]) -> str | None:
        kind, part = event.get("type"), _dict(event.get("part"))
        if kind == "tool_use":
            raise AiError("tool", _TOOL_TEXT)
        if kind == "text":
            text, part_id = _str(part.get("text")), (part.get("messageID"), part.get("id"))
            if text and self._part not in (None, part_id):
                text = f"\n\n{text}"
            self._part = part_id
            return text
        if kind == "error":
            self.error = _str(_dict(event.get("error")).get("message")) or "unknown error"
        return None


_READERS: dict[str, type[_Text]] = {
    "text": _Text,
    "claude_stream": _Claude,
    "codex_jsonl": _Codex,
    "opencode_json": _OpenCode,
}


# -- ending the whole process tree --------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.restype = ctypes.c_long

    _CREATE_SUSPENDED = 0x4
    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMITS = 9

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _Tree:
        """A job object: every process the agent starts belongs to it and ends with it, also when
        the app itself dies."""

        # Suspended until it is in the job, or a quick child could escape. Below normal priority,
        # because the game is running.
        popen_args = {
            "creationflags": subprocess.CREATE_NO_WINDOW
            | subprocess.BELOW_NORMAL_PRIORITY_CLASS
            | _CREATE_SUSPENDED
        }

        def __init__(self) -> None:
            self._job = _kernel32.CreateJobObjectW(None, None)
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
            self._ok = bool(self._job) and bool(
                _kernel32.SetInformationJobObject(
                    self._job, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
                )
            )

        def adopt(self, proc: subprocess.Popen[bytes]) -> bool:
            handle = int(proc._handle)
            return (
                self._ok
                and bool(_kernel32.AssignProcessToJobObject(self._job, handle))
                and _ntdll.NtResumeProcess(handle) >= 0
            )

        def kill(self) -> None:
            if self._job:
                _kernel32.TerminateJobObject(self._job, 1)
                _kernel32.CloseHandle(self._job)
                self._job = None

else:
    import signal

    class _Tree:
        """A process group, so the package also works where the tests may run."""

        popen_args = {"start_new_session": True}

        def __init__(self) -> None:
            self._group: int | None = None

        def adopt(self, proc: subprocess.Popen[bytes]) -> bool:
            self._group = proc.pid
            return True

        def kill(self) -> None:
            if self._group is not None:
                try:
                    os.killpg(self._group, signal.SIGKILL)
                except OSError:
                    pass
                self._group = None
