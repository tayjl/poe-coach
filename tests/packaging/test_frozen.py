"""The parts of the packaged app that a normal test run can check. packaging/smoke.py runs the rest
on a built folder."""

import re
import runpy
import struct
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from poecoach.calc.engine import EngineClient, worker_command
from poecoach.engine.manager import EngineManager
from poecoach.platform import autostart
from poecoach.ui import app as app_module
from poecoach.ui.art import ICON_SIZES

PACKAGING = Path(__file__).parents[2] / "packaging"


def test_the_worker_runs_as_a_module_in_development():
    client = EngineClient(Path("eng"), Path("user"))
    assert client._command == [
        *(sys.executable, "-m", "poecoach.calc.worker"),
        *("--engine", "eng", "--user", "user"),
    ]


@pytest.mark.parametrize("exe", ["poe-coach.exe", "poecoach.exe"])
def test_a_frozen_worker_is_the_console_exe(monkeypatch, tmp_path, exe):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / exe))
    assert worker_command() == [str(tmp_path / "poecoach.exe"), "--pob-worker"]


def test_the_console_exe_hands_that_argument_to_the_worker(monkeypatch):
    seen = []
    monkeypatch.setattr("poecoach.calc.worker.worker.main", lambda argv: seen.append(argv) or 7)
    argv = ["poecoach.exe", "--pob-worker", "--engine", "e", "--user", "u"]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(PACKAGING / "cli_entry.py"))
    assert e.value.code == 7 and seen == [["--engine", "e", "--user", "u"]]


@pytest.mark.pob
def test_the_worker_boots_where_windows_does_not_search_the_current_folder(tmp_path):
    """As in a PyInstaller exe: PoB then failed to load lua-utf8.dll and every check with it."""
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    code = (
        "import ctypes, sys; ctypes.windll.kernel32.SetDllDirectoryW(sys.argv.pop(1));"
        "from poecoach.calc.worker.worker import main; main()"
    )
    engine = str(manager.version_dir(status.active_version))
    client = EngineClient(
        command=[sys.executable, "-c", code, str(tmp_path)]
        + ["--engine", engine, "--user", str(tmp_path / "user")]
    )
    try:
        client._ensure_running()
        assert client.version["pob"]
    finally:
        client.close()


def test_the_icon_is_the_apps_star_at_every_size(qapp):
    data = runpy.run_path(str(PACKAGING / "make_icon.py"))["ico_bytes"]()
    assert struct.unpack_from("<HHH", data) == (0, 1, len(ICON_SIZES))
    end = 6 + 16 * len(ICON_SIZES)
    for i, px in enumerate(ICON_SIZES):
        w, h, *_, bits, size, at = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        assert (w, h, bits, at) == (px % 256, px % 256, 32, end)
        end = at + size
    assert end == len(data)


@pytest.mark.parametrize("argv, shown", [(["app"], True), (["app", "--tray"], False)])
def test_tray_argument_starts_without_a_window(monkeypatch, qtbot, argv, shown):
    from PySide6.QtWidgets import QWidget

    window = QWidget()
    qtbot.addWidget(window)
    shell = MagicMock(window=window, hotkeys=MagicMock())
    shell.start.side_effect = window.show
    qt = MagicMock()
    qt.return_value.exec.side_effect = lambda: int(window.isVisible())
    monkeypatch.setattr("poecoach.core.services.Services", MagicMock())
    monkeypatch.setattr(app_module.real_win32, "claim_instance", lambda *_a, **_kw: 0)
    monkeypatch.setattr(app_module, "start_log", lambda _folder: None)
    monkeypatch.setattr(app_module, "QApplication", qt)
    monkeypatch.setattr(app_module, "load_fonts", lambda: [])
    monkeypatch.setattr(app_module, "PoeCoachApp", lambda _services: shell)
    assert app_module.main(argv) == int(shown)
    qt.assert_called_once_with(["app"])  # Qt never sees the argument
    window.show()  # from the tray: a normal window again
    assert window.isVisible()
    assert not window.testAttribute(app_module.Qt.WidgetAttribute.WA_DontShowOnScreen)


def test_the_installer_writes_what_the_app_reads(monkeypatch):
    """`Start with Windows` ticked in Setup must show as on in the app."""
    script = (PACKAGING / "installer.iss").read_text(encoding="utf-8")
    assert f'#define RunKey "{autostart.RUN_KEY}"' in script
    [entry] = [line for line in script.splitlines() if line.startswith("Root: HKCU")]
    name, data = re.search(r'ValueName: "(.+?)"; ValueData: "(.+)"; Tasks', entry).groups()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Apps\poe-coach\poe-coach.exe")
    assert name == autostart.VALUE_NAME
    assert data.replace('""', '"').replace("{app}", r"C:\Apps\poe-coach") == autostart.command()
