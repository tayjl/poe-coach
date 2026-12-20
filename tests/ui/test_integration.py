"""The real Services behind the real window, card and controller (only Win32 is faked)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from conftest import FakeHotkeys, FakeWin32  # also sets QT_QPA_PLATFORM=offscreen

from poecoach.core.models import EngineStatus
from poecoach.core.services import Services
from poecoach.ui.app import PoeCoachApp

FIX = Path(__file__).parents[1] / "fixtures"


@pytest.fixture
def real_services(tmp_path):
    log = tmp_path / "Client.txt"
    shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    guide = FIX / "build" / "ACT 2 - [1.0] Fake Guide League.build"
    ini = tmp_path / "poe2_production_Config.ini"
    ini.write_text(
        f'[UI]\nactive_builds=[{{"character":"TestLich","path":"file:{guide.as_posix()}"}}]\n',
        encoding="utf-8",
    )
    s = Services(
        db_path=tmp_path / "coach.db",
        client_log=log,
        config_ini=ini,
        buildplanner=FIX / "build",
        engine_root=tmp_path / "engine",  # never the machine's real engine
    )
    yield s
    s.close()


def test_real_services_drive_window_and_card(qtbot, real_services):
    app = PoeCoachApp(real_services, win32=FakeWin32(), hotkeys=FakeHotkeys())
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)

    app.tick()
    app._refresh()  # the start state is already current, so tick() reports no change
    now = app.window.now
    assert now.name.text() == "TestLich"
    assert now.sub.text() == "Lich · Level 21"
    assert now.values["Act"].text() == "Act 1"
    assert now.values["Guide stage"].text() == "ACT 1"
    assert real_services.live_state().engine.status == EngineStatus.OFF
    assert not now.engine_button.isHidden()  # exact numbers are off in Phase 1

    item = next((FIX / "items").glob("20_*.txt")).read_text(encoding="utf-8")
    app.controller.on_clipboard_changed(item)
    qtbot.waitUntil(lambda: app.card.verdict_label.text() == "◆ SIDEGRADE", timeout=3000)
    reason = real_services.last_card().verdict.reason
    assert reason == "Matches +60 to maximum Life from your guide."
    shown = app.card.reason_label.text()
    # long reasons are elided to two lines (font dependent) and the full text goes to the tooltip
    assert shown == reason or (shown.endswith("…") and app.card.reason_label.toolTip() == reason)
    assert shown.startswith("Matches +60 to maximum Life")
    stage = app.card.stage_label
    assert (stage.toolTip() or stage.text()).startswith("· ACT 1")
    app.card.close_card()
