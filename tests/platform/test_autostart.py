"""Start with Windows, against a throwaway registry key: never the real Run key."""

import sys
import uuid

import pytest

if sys.platform != "win32":
    pytest.skip("Windows registry", allow_module_level=True)

import winreg

from poecoach.platform import autostart


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    """Both keys under one new test key, removed afterwards."""
    root = rf"Software\poe-coach-tests-{uuid.uuid4().hex}"
    run, approved = rf"{root}\Run", rf"{root}\Approved"
    monkeypatch.setattr(autostart, "RUN_KEY", run)
    monkeypatch.setattr(autostart, "APPROVED_KEY", approved)
    yield run, approved
    for key in (run, approved, root):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    """The installed app, in a folder with a space in its name."""
    folder = tmp_path / "My Apps"
    folder.mkdir()
    (folder / "poe-coach.exe").touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / "poe-coach.exe"))
    return folder


def _write(key: str, kind: int, value: object) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, "poe-coach", 0, kind, value)


def test_off_until_turned_on_and_off_again(frozen):
    assert autostart.is_available() and not autostart.is_enabled()
    assert autostart.set_enabled(True) is None and autostart.is_enabled()
    assert autostart._read(autostart.RUN_KEY) == f'"{frozen}\\poe-coach.exe" --tray'
    assert autostart.set_enabled(False) is None and not autostart.is_enabled()
    assert autostart.set_enabled(False) is None  # already off


def test_the_cli_exe_registers_the_app_not_itself(frozen, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(frozen / "poecoach.exe"))
    assert autostart.command() == f'"{frozen}\\poe-coach.exe" --tray'


def test_development_uses_pythonw():
    exe, rest = autostart.command()[1:].split('"', 1)
    assert exe.lower().endswith("pythonw.exe")
    assert rest == " -m poecoach.ui.app --tray"


def test_a_moved_exe_is_not_enabled_until_set_again(frozen, keys):
    _write(keys[0], winreg.REG_SZ, r'"C:\Old place\poe-coach.exe" --tray')
    assert not autostart.is_enabled()
    assert autostart.set_enabled(True) is None and autostart.is_enabled()


def test_the_case_of_the_path_does_not_matter(frozen, keys):
    _write(keys[0], winreg.REG_SZ, autostart.command().upper())
    assert autostart.is_enabled()


@pytest.mark.parametrize("flag, off", [(2, False), (3, True), (6, False), (7, True)])
def test_turned_off_in_task_manager_is_not_enabled(frozen, keys, flag, off):
    _write(keys[1], winreg.REG_BINARY, bytes([flag]) + bytes(11))
    assert autostart.set_enabled(True) == (autostart.TURNED_OFF if off else None)
    assert autostart.is_enabled() is not off


def test_a_refused_write_is_a_message(frozen, monkeypatch):
    def refuse(*_a, **_kw):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(autostart.winreg, "CreateKeyEx", refuse)
    message = "Could not change the Windows startup setting: Access is denied"
    assert autostart.set_enabled(True) == message == autostart.set_enabled(False)


def test_a_command_windows_would_not_run_is_refused(frozen, monkeypatch):
    monkeypatch.setattr(autostart, "MAX_COMMAND", 20)
    assert autostart.set_enabled(True) == autostart.TOO_LONG
    assert not autostart.is_enabled()


def test_without_the_exe_it_is_not_available(frozen):
    (frozen / "poe-coach.exe").unlink()
    assert not autostart.is_available() and not autostart.is_enabled()
    assert autostart.set_enabled(True) == autostart.NOT_HERE
