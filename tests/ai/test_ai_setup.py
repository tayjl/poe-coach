"""Keys, profiles, the user's adapter files and the choice of a backend."""

import logging
import traceback

import pytest

from poecoach.ai import AiError, keys, registry, resolve
from poecoach.ai.profile import AdapterProfile, find_command

KEY = "sk-test-0123456789abcdef"
OAT = "sk-ant-oat01-abcdefghijklmnop"
ANTHROPIC = "https://api.anthropic.com"
OPENAI = "https://api.openai.com/v1"


# -- keys ---------------------------------------------------------------------------------


def test_one_key_per_address():
    keys.save_key("https://API.OpenAI.com:443/v1/", f"  {KEY}\n")
    assert keys.has_saved_key(OPENAI)
    assert keys.key_for(OPENAI).reveal() == KEY
    for other in (ANTHROPIC, "https://api.openai.com/v2", "https://api.openai.com.evil.test/v1"):
        assert keys.key_for(other) is None
    keys.delete_key(OPENAI)
    keys.delete_key(OPENAI)  # nothing left: still fine
    assert not keys.has_saved_key(OPENAI)


@pytest.mark.parametrize("token", [OAT, f"Bearer {OAT}", OAT.upper()])
def test_claude_subscription_tokens_are_refused(token, ring, monkeypatch):
    with pytest.raises(AiError, match="subscription token") as e:
        keys.save_key(ANTHROPIC, token)
    assert token not in str(e.value)
    assert ring.saved == {}
    monkeypatch.setenv("ANTHROPIC_API_KEY", token)
    with pytest.raises(AiError, match="subscription token"):
        keys.key_for(ANTHROPIC, ["ANTHROPIC_API_KEY"])


def test_an_environment_key_only_goes_to_its_own_vendor(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    names = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")
    assert keys.key_for(ANTHROPIC, names).reveal() == KEY
    assert keys.key_for(OPENAI, names).reveal() == KEY
    for other in (
        "https://openrouter.ai/api/v1",
        "http://localhost:11434/v1",
        "https://api.openai.com:8443/v1",
        "https://api.openai.com.evil.test/v1",
    ):
        assert keys.key_for(other, names) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://api.openai.com/v1",
        "http://localhost.evil.test/v1",
        "ftp://localhost/v1",
        "https://user:secret-pw@api.openai.com/v1",
        "https://api.openai.com/v1?key=secret-pw",
        "https://exa mple.com",
        "https://host:notaport/v1",
        "api.openai.com",
        "",
    ],
)
def test_unusable_addresses(url):
    with pytest.raises(AiError) as e:
        keys.check_base_url(url)
    assert "secret-pw" not in str(e.value)


def test_local_addresses_may_be_http():
    for url in ("http://localhost:11434/v1", "http://127.0.0.1:1234/v1", "http://[::1]:8080"):
        assert keys.check_base_url(url) == url
        assert keys.is_local(url)


def test_a_key_never_shows(ring, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    secret = keys.Secret(KEY)
    assert KEY not in f"{secret!r} {secret} {[secret]}"

    def broken(*args):
        raise RuntimeError(f"backend said {KEY}")

    for name in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(ring, name, broken)
    for call in (lambda: keys.save_key(OPENAI, KEY), lambda: keys.delete_key(OPENAI)):
        with pytest.raises(AiError) as e:
            call()
        assert KEY not in "".join(traceback.format_exception(e.value))
    assert keys.key_for(OPENAI) is None
    assert KEY not in caplog.text
    with pytest.raises(AiError) as e:
        keys.save_key(OPENAI, "two words")
    assert "two words" not in str(e.value)


# -- profiles and files -------------------------------------------------------------------


def write(folder, name, text):
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_built_ins():
    found = registry.load()  # the user's folder doesn't exist
    assert [p.name for p in found.profiles] == [
        "opencode",
        "claude",
        "codex",
        "anthropic",
        "openai",
    ]
    assert found.skipped == ()
    assert found.get("anthropic").default_model == "claude-sonnet-5-6"
    assert found.get("openai").default_model == ""
    assert not any(p.is_available() for p in found.profiles)  # nothing installed, no key


def test_user_files_add_and_override(tmp_path):
    folder = tmp_path / "adapters"
    write(folder, "a.toml", 'name = "claude"\ndefault_model = "claude-opus-5-6"\n')
    write(
        folder,
        "b.toml",
        'name = "mine"\ndisplay_name = "My agent"\nkind = "agent_cli"\n'
        'api_mode = "process_oneshot"\ncommand = ["my-agent", "--ask"]\ntimeout_s = 60\n'
        '[env]\nMY_TOKEN = "hidden-value"\n',
    )
    found = registry.load(folder)
    assert found.skipped == ()
    claude, mine = found.get("claude"), found.get("mine")
    assert claude.default_model == "claude-opus-5-6" and claude.source == "a.toml"
    assert "stream-json" in claude.command  # what the file leaves out stays
    assert mine.command == ("my-agent", "--ask") and mine.timeout_s == 60
    assert "hidden-value" not in repr(mine)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("name = ", "not valid TOML"),
        ('kind = "http"', "name is missing"),
        ('name = "x"', "kind is missing"),
        ('name = "x"\nkind = "http"\napi_mode = "process_oneshot"', "api_mode must be"),
        ('name = "x"\nkind = "agent_cli"\napi_mode = "process_oneshot"', "command is missing"),
        ('name = "claude"\ncommand = "claude -p"', "command has the wrong type"),
        ('name = "claude"\ntimeout_s = true', "timeout_s has the wrong type"),
        ('name = "openai"\nbase_url = "http://far.test/v1"', "https"),
        ('name = "claude"\ndefault_model = "x & calc"', "usable model name"),
        (f'name = "openai"\napi_key = "{KEY}"', "unknown setting api_key"),
        ("# " + "x" * 70_000, "too big"),
    ],
)
def test_a_broken_file_is_skipped_with_a_reason(tmp_path, text, reason):
    folder = tmp_path / "adapters"
    write(folder, "bad.toml", text)
    write(folder, "good.toml", 'name = "codex"\ndisplay_name = "My Codex"\n')
    found = registry.load(folder)
    assert [s.file for s in found.skipped] == ["bad.toml"]
    assert reason in found.skipped[0].reason
    assert KEY not in found.skipped[0].reason
    assert found.get("codex").display_name == "My Codex"
    assert len(found.profiles) == 5


def test_two_files_with_one_name(tmp_path):
    folder = tmp_path / "adapters"
    write(folder, "a.toml", 'name = "codex"\ndisplay_name = "A"\n')
    write(folder, "b.toml", 'name = "codex"\ndisplay_name = "B"\n')
    found = registry.load(folder)
    assert found.get("codex").display_name == "A"
    assert [(s.file, s.reason) for s in found.skipped] == [
        ("b.toml", "a.toml already sets up codex")
    ]


def test_another_address_does_not_inherit_the_files_own_variable(monkeypatch):
    monkeypatch.setenv("MY_KEY", KEY)
    mine = AdapterProfile(
        name="mine",
        display_name="Mine",
        kind="http",
        api_mode="chat_completions",
        env_vars=("MY_KEY",),
        base_url="https://one.test/v1",
        default_model="m",
    )
    assert mine.is_available()
    assert mine.with_choice(base_url="https://one.test/v2").is_available()
    assert not mine.with_choice(base_url="https://two.test/v1").is_available()


def test_is_available_never_raises(monkeypatch):
    profile = registry.load().get("claude")

    def broken(name):
        raise RuntimeError("no")

    monkeypatch.setattr("poecoach.ai.profile.find_command", broken)
    assert profile.is_available() is False
    assert "couldn't be checked" in profile.problem()


def install(folder, *names):
    for name in names:
        for suffix in ("", ".cmd"):  # like an npm shim: one file for sh, one for Windows
            path = folder / f"{name}{suffix}"
            path.write_text("")
            path.chmod(0o755)


def test_the_current_folder_is_never_searched(bin_dir, tmp_path, monkeypatch):
    planted = tmp_path / "planted"
    planted.mkdir()
    for name in ("claude.exe", "claude.cmd", "claude"):
        (planted / name).write_text("")
    monkeypatch.chdir(planted)
    monkeypatch.setenv("PATH", f"{bin_dir};.;")
    assert find_command("claude") is None
    assert find_command("./claude") is None
    install(bin_dir, "claude")
    assert find_command("claude").parent == bin_dir


# -- the choice ---------------------------------------------------------------------------


def test_none_with_an_explanation():
    found = resolve.resolve(registry.load())
    assert (found.profile, found.source) == (None, "none")
    assert "No AI is set up" in found.text


def test_order_pick_settings_environment_path(bin_dir, monkeypatch):
    reg, settings = registry.load(), {}
    install(bin_dir, "codex", "claude")
    found = resolve.resolve(reg, settings.get)
    assert (found.profile.name, found.source) == ("claude", "path")
    install(bin_dir, "opencode")
    assert resolve.resolve(reg, settings.get).profile.name == "opencode"

    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    found = resolve.resolve(reg, settings.get)
    assert (found.profile.name, found.source) == ("anthropic", "environment")
    assert KEY not in repr(found)

    settings["ai.adapter"] = "codex"
    settings["ai.models"] = {"codex": "some-model"}
    found = resolve.resolve(reg, settings.get)
    assert (found.profile.name, found.source) == ("codex", "settings")
    assert found.profile.default_model == "some-model"

    found = resolve.resolve(reg, settings.get, pick="claude")
    assert (found.profile.name, found.source) == ("claude", "pick")


def test_a_chosen_backend_is_never_swapped_for_another(bin_dir):
    install(bin_dir, "claude")
    settings = {"ai.adapter": "codex"}
    found = resolve.resolve(registry.load(), settings.get)
    assert (found.profile, found.source) == (None, "settings")
    assert "Codex isn't installed" in found.text
    assert resolve.resolve(registry.load(), settings.get, pick="gone").profile is None


def test_openai_environment(bin_dir, monkeypatch):
    install(bin_dir, "claude")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    assert resolve.resolve(registry.load()).profile.name == "claude"  # no model chosen yet
    settings = {"ai.models": {"openai": "some-model"}}
    found = resolve.resolve(registry.load(), settings.get)
    assert (found.profile.name, found.profile.base_url) == ("openai", OPENAI)
    # the key is OpenAI's: another address in the environment doesn't get it
    monkeypatch.setenv("OPENAI_BASE_URL", "https://other.test/v1")
    assert resolve.resolve(registry.load(), settings.get).profile.name == "claude"
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    found = resolve.resolve(registry.load(), settings.get)
    assert found.profile.base_url == "http://localhost:11434/v1"


def test_a_bad_saved_model_is_a_message_not_a_crash(bin_dir):
    install(bin_dir, "claude")
    settings = {"ai.adapter": "claude", "ai.models": {"claude": "x & calc"}}
    found = resolve.resolve(registry.load(), settings.get)
    assert found.profile is None and "usable model name" in found.text
