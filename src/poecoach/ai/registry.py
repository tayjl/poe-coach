"""The known AI backends: the built-in ones, plus the user's own TOML files (docs/ai.md)."""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from poecoach.ai import AiError
from poecoach.ai.profile import AdapterProfile

log = logging.getLogger(__name__)

ANTHROPIC_MODEL = "claude-sonnet-5-6"
# For Settings: addresses that speak the OpenAI chat format.
OPENAI_STYLE_URLS = (
    ("OpenAI", "https://api.openai.com/v1"),
    ("OpenRouter", "https://openrouter.ai/api/v1"),
    ("Ollama", "http://localhost:11434/v1"),
    ("LM Studio", "http://localhost:1234/v1"),
)

_OPENCODE_AGENT = {
    "agents": {
        "poe-coach": {
            "mode": "primary",
            "system": "Follow the instructions at the start of the message. Use no tools.",
            "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        }
    }
}
_CODEX_OFF = (
    "shell_tool",
    "view_image",
    "multi_agent",
    "apps",
    "plugins",
    "browser_use",
    "computer_use",
    "image_generation",
    "hooks",
)

# In auto-detect order. docs/ai.md says what was checked for each command.
BUILT_IN = (
    AdapterProfile(
        name="opencode",
        display_name="OpenCode",
        kind="agent_cli",
        api_mode="process_oneshot",
        command=(
            "opencode",
            "run",
            "--standalone",
            "--archived",
            "--format",
            "json",
            "--agent",
            "poe-coach",
        ),
        model_args=("--model", "{model}"),
        output="opencode_json",
        env=(("OPENCODE_CONFIG_CONTENT", json.dumps(_OPENCODE_AGENT)),),
    ),
    AdapterProfile(
        name="claude",
        display_name="Claude Code",
        kind="agent_cli",
        api_mode="process_oneshot",
        command=(
            "claude",
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--system-prompt-file",
            "{system_file}",
            "--tools",
            "",
            "--strict-mcp-config",
            "--safe-mode",
            "--no-session-persistence",
            "--permission-prompts",
            "none",
        ),
        model_args=("--model", "{model}"),
        output="claude_stream",
        # the process tree is ended after the answer, which must not hit an update half-way
        env=(("DISABLE_AUTOUPDATER", "1"),),
    ),
    AdapterProfile(
        name="codex",
        display_name="Codex",
        kind="agent_cli",
        api_mode="process_oneshot",
        command=(
            "codex",
            "exec",
            "--json",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--ignore-user-config",
            "--ignore-rules",
            "--color",
            "never",
            *(part for name in _CODEX_OFF for part in ("--disable", name)),
            "-c",
            "web_search=disabled",
        ),
        model_args=("-m", "{model}"),
        output="codex_jsonl",
    ),
    AdapterProfile(
        name="anthropic",
        display_name="Anthropic API",
        kind="http",
        api_mode="anthropic_messages",
        env_vars=("ANTHROPIC_API_KEY",),
        base_url="https://api.anthropic.com",
        default_model=ANTHROPIC_MODEL,
    ),
    AdapterProfile(
        name="openai",
        display_name="OpenAI-compatible",
        kind="http",
        api_mode="chat_completions",
        env_vars=("OPENAI_API_KEY", "OPENROUTER_API_KEY"),
        base_url="https://api.openai.com/v1",
    ),
)

_MAX_FILE = 64 * 1024
_STRINGS = ("name", "display_name", "kind", "api_mode", "base_url", "default_model", "output")
_LISTS = ("env_vars", "command", "model_args")


@dataclass(frozen=True)
class SkippedFile:
    file: str
    reason: str


@dataclass(frozen=True)
class Registry:
    profiles: tuple[AdapterProfile, ...]
    skipped: tuple[SkippedFile, ...] = ()  # the user's files that couldn't be used, and why

    def get(self, name: str | None) -> AdapterProfile | None:
        return next((p for p in self.profiles if p.name == name), None)


def adapters_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "poe-coach" / "adapters"


def load(folder: Path | None = None) -> Registry:
    """The built-in backends and the user's files. Only reads: nothing here creates the folder,
    downloads a file or runs a command."""
    profiles = {p.name: p for p in BUILT_IN}
    skipped: list[SkippedFile] = []
    try:
        files = sorted((folder if folder is not None else adapters_dir()).glob("*.toml"))
    except OSError:
        files = []
    seen: dict[str, str] = {}
    for path in files:
        try:
            profile = _from_file(path, profiles, seen)
        except AiError as e:
            skipped.append(SkippedFile(path.name, str(e)))
        except tomllib.TOMLDecodeError as e:
            skipped.append(SkippedFile(path.name, f"not valid TOML: {e}"))
        except (OSError, UnicodeDecodeError):
            skipped.append(SkippedFile(path.name, "couldn't be read as a UTF-8 text file"))
        else:
            seen[profile.name] = path.name
            profiles[profile.name] = profile
    for s in skipped:
        log.warning("adapter file %s skipped", s.file)
    return Registry(tuple(profiles.values()), tuple(skipped))


def _from_file(
    path: Path, known: dict[str, AdapterProfile], seen: dict[str, str]
) -> AdapterProfile:
    if path.stat().st_size > _MAX_FILE:
        raise AiError("profile", "the file is too big")
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    values: dict[str, Any] = {"source": path.name}
    for key, value in data.items():
        if key in _STRINGS and isinstance(value, str):
            values[key] = value
        elif key in _LISTS and _all_strings(value):
            values[key] = tuple(value)
        elif key == "env" and isinstance(value, dict) and _all_strings(list(value.values())):
            values[key] = tuple(value.items())
        elif key == "timeout_s" and isinstance(value, (int, float)) and value is not True:
            values[key] = float(value)
        elif key in (*_STRINGS, *_LISTS, "env", "timeout_s"):
            raise AiError("profile", f"{key} has the wrong type")
        else:
            raise AiError("profile", f"unknown setting {key}")
    name = values.get("name")
    if not name:
        raise AiError("profile", "name is missing")
    if name in seen:
        raise AiError("profile", f"{seen[name]} already sets up {name}")
    base = known.get(name)
    if base is not None:
        return dataclasses.replace(base, **values)  # what the file leaves out stays as it was
    values.setdefault("display_name", name)
    for key in ("kind", "api_mode"):
        if key not in values:
            raise AiError("profile", f"{key} is missing")
    return AdapterProfile(**values)


def _all_strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)
