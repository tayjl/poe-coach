"""Which AI backend answers: the pick in the window, then settings, environment, PATH, none."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from poecoach.ai import AiError
from poecoach.ai.profile import AdapterProfile
from poecoach.ai.registry import Registry

# Settings keys; values: a profile name, {profile name: model}, {profile name: base URL}.
SETTING_ADAPTER = "ai.adapter"
SETTING_MODELS = "ai.models"
SETTING_URLS = "ai.base_urls"

NONE_TEXT = (
    "No AI is set up. Install OpenCode, Claude Code or Codex, or add an API key in Settings. "
    "Everything else in the app works without one."
)
_ON_PATH = ("opencode", "claude", "codex")


@dataclass(frozen=True)
class Resolution:
    profile: AdapterProfile | None  # None: show `text`
    source: str  # pick | settings | environment | path | none
    text: str  # one line: which one and why, or what is missing


def configured(profile: AdapterProfile, get_setting: Callable[[str], Any] | None) -> AdapterProfile:
    """The backend with the model and address saved in settings. AiError when one is unusable."""
    if get_setting is None:
        return profile

    def saved(key: str) -> str | None:
        values = get_setting(key)
        value = values.get(profile.name) if isinstance(values, dict) else None
        return value if isinstance(value, str) else None

    return profile.with_choice(saved(SETTING_MODELS), saved(SETTING_URLS))


def resolve(
    registry: Registry,
    get_setting: Callable[[str], Any] | None = None,
    pick: str | None = None,
) -> Resolution:
    """No network. A backend the user chose is never swapped for another one: the brief would go
    to a company they didn't pick."""
    chosen = get_setting(SETTING_ADAPTER) if get_setting else None
    for name, source in ((pick, "pick"), (chosen, "settings")):
        if not name:
            continue
        profile = registry.get(name)
        if profile is None:
            return Resolution(None, source, "The chosen AI isn't available any more. Pick another.")
        return _usable(profile, source, get_setting, "you chose it")

    for name, variables in (
        ("anthropic", ("ANTHROPIC_API_KEY",)),
        ("openai", ("OPENAI_API_KEY", "OPENAI_BASE_URL")),
    ):
        profile = registry.get(name)
        variable = next((v for v in variables if os.environ.get(v, "").strip()), None)
        if profile is None or variable is None:
            continue
        if name == "openai" and (url := os.environ.get("OPENAI_BASE_URL", "").strip()):
            try:
                profile = profile.with_choice(base_url=url)
            except AiError:
                continue
        found = _usable(profile, "environment", get_setting, f"{variable} is set")
        if found.profile is not None:
            return found

    for name in _ON_PATH:
        profile = registry.get(name)
        if profile is None:
            continue
        found = _usable(profile, "path", get_setting, "it is installed")
        if found.profile is not None:
            return found
    return Resolution(None, "none", NONE_TEXT)


def _usable(
    profile: AdapterProfile, source: str, get_setting: Callable[[str], Any] | None, why: str
) -> Resolution:
    try:
        profile = configured(profile, get_setting)
        problem = profile.problem()
    except AiError as e:
        problem = str(e)
    if problem is not None:
        return Resolution(None, source, problem)
    return Resolution(profile, source, f"Using {profile.display_name}: {why}.")
