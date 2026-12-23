"""Settings → AI with an in-memory keyring and an empty PATH. No real key, no network."""

import logging

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit

from poecoach.ui.ai_settings import AiSettings

KEY = "sk-test-0123456789abcdef"
OPENAI = "poe-coach:https://api.openai.com/v1"


class FakeKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.saved = {}

    def get_password(self, service, username):
        return self.saved.get(service)

    def set_password(self, service, username, password):
        self.saved[service] = password

    def delete_password(self, service, username):
        if service not in self.saved:
            raise PasswordDeleteError("not found")
        del self.saved[service]


@pytest.fixture(autouse=True)
def ring(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr("keyring.core._keyring_backend", fake)
    assert keyring.get_keyring() is fake
    return fake


@pytest.fixture(autouse=True)
def bin_dir(monkeypatch, tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return folder


@pytest.fixture
def group(qtbot, services):
    made = AiSettings(services)
    qtbot.addWidget(made)
    made.resize(960, 400)
    made.show()
    settled(qtbot, made)
    return made


def settled(qtbot, group):
    qtbot.waitUntil(lambda: group._state is not None and not group._stale and not group._busy)


def pick(qtbot, group, name):
    group.backend.setCurrentIndex(group.backend.findData(name))
    group.backend.activated.emit(group.backend.currentIndex())
    settled(qtbot, group)


def edit(qtbot, group, field, text):
    field.setText(text)
    field.editingFinished.emit()
    settled(qtbot, group)


def everything_shown(group):
    found = [w.text() + w.toolTip() + w.accessibleName() for w in group.findChildren(QLabel)]
    found += [w.text() + w.placeholderText() for w in group.findChildren(QLineEdit)]
    for combo in group.findChildren(QComboBox):
        found += [combo.itemText(i) for i in range(combo.count())]
    return " ".join(found)


def test_automatic_with_nothing_installed(group):
    texts = [group.backend.itemText(i) for i in range(group.backend.count())]
    assert texts == [
        "Automatic",
        "OpenCode · not ready",
        "Claude Code · not ready",
        "Codex · not ready",
        "Anthropic API · not ready",
        "OpenAI-compatible · not ready",
    ]
    assert "isn't installed" in group.backend.itemData(1, Qt.ItemDataRole.ToolTipRole)
    assert group.status.full_text() == "None found. Optional: the app works without one."
    assert group.sent.full_text() == "Nothing is sent until you ask."
    for row in (group.model_row, group.address_row, group.key_row, group.presets_row):
        assert not row.isVisible()


def test_an_installed_agent(qtbot, group, services, bin_dir):
    (bin_dir / "claude.exe").write_text("")
    group.refresh()
    settled(qtbot, group)
    assert group.status.full_text() == "✓ Using Claude Code: it is installed."
    pick(qtbot, group, "claude")
    assert services.settings["ai.adapter"] == "claude"
    assert group.status.full_text() == "✓ Ready"
    assert group.model_row.isVisible() and not group.key_row.isVisible()
    assert group.sent.full_text().endswith("to Claude Code.")
    pick(qtbot, group, "codex")
    assert group.status.full_text().startswith("! Codex isn't installed")
    pick(qtbot, group, None)
    assert services.settings["ai.adapter"] is None


def test_model(qtbot, group, services):
    pick(qtbot, group, "anthropic")
    assert group.model.text() == "" and group.model.placeholderText() == "claude-sonnet-5-6"
    edit(qtbot, group, group.model, "claude-opus-5-6")
    assert services.settings["ai.models"] == {"anthropic": "claude-opus-5-6"}
    edit(qtbot, group, group.model, "x & calc")
    assert services.settings["ai.models"] == {"anthropic": "claude-opus-5-6"}
    assert "usable model name" in group.status.full_text()
    edit(qtbot, group, group.model, "")
    assert services.settings["ai.models"] == {}


def test_address_and_presets(qtbot, group, services):
    pick(qtbot, group, "openai")
    assert group.address.text() == "https://api.openai.com/v1"
    assert [b.text() for b in group.presets] == ["OpenAI", "OpenRouter", "Ollama", "LM Studio"]
    group.presets[2].click()
    settled(qtbot, group)
    assert services.settings["ai.base_urls"] == {"openai": "http://localhost:11434/v1"}
    assert group.key.placeholderText() == "Not needed on this PC"
    assert group.sent.full_text().endswith("to localhost:11434 on this PC.")
    group.presets[0].click()  # the default: nothing to remember
    settled(qtbot, group)
    assert services.settings["ai.base_urls"] == {}


def test_a_refused_address_takes_no_key(qtbot, group, services, ring):
    pick(qtbot, group, "openai")
    edit(qtbot, group, group.address, "http://far.test/v1")
    assert "https" in group.status.full_text() and "ai.base_urls" not in services.settings
    group.key.setText(KEY)
    assert not group.key_save.isEnabled()
    qtbot.keyClick(group.key, Qt.Key.Key_Return)
    assert ring.saved == {}
    pick(qtbot, group, "anthropic")
    assert group.address.text() == "https://api.anthropic.com" and group.key.text() == ""


def test_save_and_delete_a_key_without_ever_showing_it(qtbot, group, services, ring, caplog):
    caplog.set_level(logging.DEBUG)
    pick(qtbot, group, "openai")
    assert group.key.echoMode() == QLineEdit.EchoMode.Password
    group.key.setText(KEY)
    group.key_save.click()
    assert group.key.text() == "" and not group.key.isUndoAvailable()
    settled(qtbot, group)
    assert ring.saved == {OPENAI: KEY}
    assert group.key_saved.isVisible() and not group.key.isVisible()
    group.refresh()
    settled(qtbot, group)
    assert KEY not in everything_shown(group) + repr(group._state) + caplog.text
    assert KEY not in repr(services.settings)
    # another address has no key
    group.presets[1].click()
    settled(qtbot, group)
    assert not group.key_saved.isVisible() and group.key.isVisible()
    group.presets[0].click()
    settled(qtbot, group)
    group.key_delete.click()
    settled(qtbot, group)
    assert ring.saved == {} and group.key.isVisible()


def test_a_subscription_token_is_refused_in_the_backends_words(qtbot, group, ring):
    pick(qtbot, group, "anthropic")
    group.key.setText("sk-ant-oat01-abcdefghijklmnop")
    group.key_save.click()
    settled(qtbot, group)
    assert ring.saved == {} and group.key.text() == ""
    assert "Claude subscription token" in group.status.full_text()
    assert "sk-ant" not in everything_shown(group)


def test_an_environment_key(qtbot, group, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    pick(qtbot, group, "anthropic")
    assert group.key.placeholderText() == "Found in the environment"
    assert group.status.full_text() == "✓ Ready"
    assert KEY not in everything_shown(group)


def test_skipped_files(qtbot, group, tmp_path):
    folder = tmp_path / "local" / "poe-coach" / "adapters"
    folder.mkdir(parents=True)
    (folder / "bad.toml").write_text('name = "x"')
    group.refresh()
    settled(qtbot, group)
    label = group.skipped.itemAt(0).widget()
    assert label.full_text() == "! bad.toml skipped: kind is missing"


def test_a_chosen_backend_that_is_gone(qtbot, group, services):
    services.settings["ai.adapter"] = "mine"
    group.refresh()
    settled(qtbot, group)
    assert group.backend.currentText() == "mine · gone"
    assert "isn't available any more" in group.status.full_text()
