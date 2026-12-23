"""API keys: one per base URL, in Windows Credential Manager, sent only to that base URL."""

from __future__ import annotations

import ipaddress
import logging
import os
import re
from collections.abc import Iterable
from urllib.parse import urlsplit

from poecoach.ai import AiError

log = logging.getLogger(__name__)

# A vendor's own environment key goes to that vendor's address and nowhere else.
VENDOR_HOSTS = {
    "ANTHROPIC_API_KEY": "api.anthropic.com",
    "OPENAI_API_KEY": "api.openai.com",
    "OPENROUTER_API_KEY": "openrouter.ai",
}
_USER = "api-key"
_DEFAULT_PORTS = {"https": 443, "http": 80}
_OAT = "sk-ant-oat"
_KEY_LIKE = re.compile(r"\b(?:sk|pk|key)-[A-Za-z0-9*._-]{6,}")


class Secret:
    """A key that does not show itself in a repr, a format string or a traceback."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "Secret(hidden)"


def check_base_url(url: str) -> str:
    """The address in one spelling, or an AiError. https only, except on this PC."""
    text = url.strip()
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").lower(), parts.port
        extras = parts.username or parts.password or parts.query or parts.fragment
    except ValueError:
        host, port, extras = "", None, None
    if not host or extras or parts.scheme not in _DEFAULT_PORTS or re.search(r"[\s\\]", text):
        raise AiError("url", "That isn't a usable address. It should look like https://host/v1.")
    if parts.scheme == "http" and not _is_local_host(host):
        raise AiError("url", "Use an https address. Plain http only works for this PC (localhost).")
    where = f"[{host}]" if ":" in host else host
    if port is not None and port != _DEFAULT_PORTS[parts.scheme]:
        where += f":{port}"
    return f"{parts.scheme}://{where}{parts.path.rstrip('/')}"


def _is_local_host(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_local(base_url: str) -> bool:
    """True for a model running on this PC, which needs no key."""
    return _is_local_host((urlsplit(base_url).hostname or "").lower())


def origin(base_url: str) -> str:
    parts = urlsplit(check_base_url(base_url))
    return f"{parts.scheme}://{parts.netloc}"


def _checked(key: str) -> str:
    key = key.strip()
    if _OAT in key.lower():
        raise AiError(
            "oauth_token",
            "That is a Claude subscription token, not an API key, so it can't be used here. "
            "Use an API key from the Claude Console, or choose Claude Code instead.",
        )
    if not re.fullmatch(r"[\x21-\x7e]{1,1000}", key):
        raise AiError("bad_key", "That doesn't look like an API key.")
    return key


def _service(base_url: str) -> str:
    return f"poe-coach:{check_base_url(base_url)}"


def save_key(base_url: str, key: str) -> None:
    import keyring  # here and below: its backends are slow to load and most players need none

    service, key = _service(base_url), _checked(key)
    try:
        keyring.set_password(service, _USER, key)
    except Exception as e:
        log.warning("key not saved: %s", type(e).__name__)
    else:
        return
    # raised out here so that the original error, which may hold the key, is not attached
    raise AiError("keyring", "Windows Credential Manager didn't save the key.")


def delete_key(base_url: str) -> None:
    """Forget the key of this address; fine when there is none."""
    import keyring
    from keyring.errors import PasswordDeleteError

    service, failed = _service(base_url), False
    try:
        keyring.delete_password(service, _USER)
    except PasswordDeleteError:
        failed = _stored(service) is not None
    except Exception as e:
        log.warning("key not deleted: %s", type(e).__name__)
        failed = True
    if failed:
        raise AiError("keyring", "Windows Credential Manager didn't delete the key.")


def has_saved_key(base_url: str) -> bool:
    """For Settings: whether a key is stored, never the key. An environment key doesn't count."""
    return _stored(_service(base_url)) is not None


def _stored(service: str) -> str | None:
    import keyring

    try:
        return keyring.get_password(service, _USER) or None
    except Exception as e:
        log.warning("key store not readable: %s", type(e).__name__)
        return None


def key_for(base_url: str, env_vars: Iterable[str] = ()) -> Secret | None:
    """The stored key of this address, else an environment key that belongs to it."""
    url = check_base_url(base_url)
    if stored := _stored(_service(url)):
        return Secret(_checked(stored))
    for name in env_vars:
        home = VENDOR_HOSTS.get(name)
        if home is not None and urlsplit(url).netloc != home:
            continue
        if value := os.environ.get(name, "").strip():
            return Secret(_checked(value))
    return None


def redact(text: str, key: Secret | None = None) -> str:
    """Another program's message without anything that looks like a key."""
    if key is not None:
        text = text.replace(key.reveal(), "[key]")
    return _KEY_LIKE.sub("[key]", text)
