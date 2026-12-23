"""One AI backend, described as data."""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from poecoach.ai import AiError
from poecoach.ai.keys import VENDOR_HOSTS, check_base_url, is_local, key_for, origin

API_MODES = {
    "agent_cli": ("process_oneshot",),
    "http": ("anthropic_messages", "chat_completions"),
}
OUTPUTS = ("text", "claude_stream", "codex_jsonl", "opencode_json")
_SUFFIXES = (".exe", ".cmd", ".bat")  # what can be started without a shell on Windows
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
# Goes into a command line: no spaces, quotes or shell characters, and never a leading dash.
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@#+\[\]-]{0,199}")


@dataclass(frozen=True)
class AdapterProfile:
    name: str
    display_name: str
    kind: str  # agent_cli | http
    api_mode: str  # process_oneshot | anthropic_messages | chat_completions
    env_vars: tuple[str, ...] = ()  # environment variables that may hold its key
    base_url: str = ""
    default_model: str = ""  # empty: an agent CLI uses its own; an HTTP backend must have one
    command: tuple[str, ...] = ()  # may hold {system_file} and {prompt}; no shell is involved
    model_args: tuple[str, ...] = ()  # added to the command when there is a model: {model}
    output: str = "text"  # what the command prints: one of OUTPUTS
    env: tuple[tuple[str, str], ...] = field(default=(), repr=False)  # extra, for the command
    timeout_s: float = 180.0  # for the whole answer
    source: str = "built-in"  # or the name of the user's file

    def __post_init__(self) -> None:
        def need(ok: object, message: str) -> None:
            if not ok:
                raise AiError("profile", message)

        need(_NAME.fullmatch(self.name), "name must be lower-case letters, digits, - or _")
        need(self.kind in API_MODES, "kind must be agent_cli or http")
        modes = API_MODES[self.kind]
        need(self.api_mode in modes, f"api_mode must be {' or '.join(modes)}")
        need(self.output in OUTPUTS, f"output must be one of {', '.join(OUTPUTS)}")
        need(5 <= self.timeout_s <= 1800, "timeout_s must be between 5 and 1800")
        need(
            not self.default_model or _MODEL.fullmatch(self.default_model),
            "That isn't a usable model name.",
        )
        if self.kind == "agent_cli":
            need(self.command and self.command[0].strip(), "command is missing")
        else:
            check_base_url(self.base_url)

    def with_choice(self, model: str | None = None, base_url: str | None = None) -> AdapterProfile:
        """This backend with the user's model and address; empty values change nothing."""
        changes: dict[str, object] = {}
        if model and model.strip():
            changes["default_model"] = model.strip()
        if base_url and base_url.strip() and self.kind == "http":
            changes["base_url"] = check_base_url(base_url)
            if origin(base_url) != origin(self.base_url):
                # another variable was meant for the old address; keys.py guards the vendors' own
                changes["env_vars"] = tuple(v for v in self.env_vars if v in VENDOR_HOSTS)
        return dataclasses.replace(self, **changes)

    def problem(self) -> str | None:
        """Why it can't be used now, or None. Never raises and never touches the network."""
        try:
            if self.kind == "agent_cli":
                if find_command(self.command[0]) is None:
                    return f"{self.display_name} isn't installed, or isn't on PATH."
                return None
            if not self.default_model:
                return f"Choose a model for {self.display_name} in Settings."
            if not is_local(self.base_url) and key_for(self.base_url, self.env_vars) is None:
                return f"{self.display_name} needs an API key. Add one in Settings."
            return None
        except AiError as e:
            return str(e)
        except Exception as e:
            return f"{self.display_name} couldn't be checked ({type(e).__name__})."

    def is_available(self) -> bool:
        """Installed, or set up with a model and key. It doesn't prove that a sign-in works."""
        return self.problem() is None


def find_command(name: str) -> Path | None:
    """The program from PATH, or a full path to one.

    Not shutil.which on Windows: before Python 3.12 that looks in the current folder first, so a
    planted claude.exe there would win.
    """
    if sys.platform != "win32":
        found = shutil.which(name)
        return Path(found) if found else None
    given = Path(name)
    if given.is_absolute():
        return given if given.is_file() else None
    if given.name != name:
        return None  # a relative path depends on the current folder
    suffixes = (
        ("",) if given.suffix.lower() in (".exe", ".cmd", ".bat") else (".exe", ".cmd", ".bat")
    )
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        base = Path(folder.strip('"'))
        if not base.is_absolute():
            continue
        for suffix in suffixes:
            candidate = base / f"{name}{suffix}"
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue
    return None
