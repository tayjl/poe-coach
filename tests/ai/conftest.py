"""No test here may reach the internet, the real Credential Manager or a real agent CLI."""

import socket
import sys
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from poecoach.ai.profile import AdapterProfile

FAKE_AGENT = Path(__file__).with_name("fake_agent.py")


class FakeKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.saved = {}

    def get_password(self, service, username):
        return self.saved.get((service, username))

    def set_password(self, service, username, password):
        self.saved[service, username] = password

    def delete_password(self, service, username):
        if (service, username) not in self.saved:
            raise PasswordDeleteError("not found")
        del self.saved[service, username]


@pytest.fixture(autouse=True)
def ring(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr("keyring.core._keyring_backend", fake)
    assert keyring.get_keyring() is fake
    return fake


@pytest.fixture(autouse=True)
def bin_dir(monkeypatch, tmp_path):
    """The only folder on PATH, empty: the agents installed on this PC are never found."""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    return folder


@pytest.fixture(autouse=True)
def _only_this_pc(monkeypatch):
    real = socket.create_connection

    def guarded(address, *args, **kwargs):
        assert address[0] in ("127.0.0.1", "localhost"), f"a test tried to reach {address[0]}"
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", guarded)


@pytest.fixture
def agent():
    """A profile that runs fake_agent.py in the given mode."""

    def make(mode, *args, **changes):
        values = {
            "name": "fake",
            "display_name": "Fake agent",
            "kind": "agent_cli",
            "api_mode": "process_oneshot",
            "command": (sys.executable, "-I", str(FAKE_AGENT), mode, *args),
            "timeout_s": 30.0,
        }
        return AdapterProfile(**{**values, **changes})

    return make
