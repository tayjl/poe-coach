"""The real Services behind the real window, card and controller (only Win32 is faked)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from conftest import Clock, FakeHotkeys, FakeWin32  # also sets QT_QPA_PLATFORM=offscreen
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from poecoach.core.models import EngineStatus
from poecoach.core.services import Services
from poecoach.ui.app import CLICK_GUARD_MS, PoeCoachApp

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
    real_services.create_pair("TestLich", activate=True)  # nothing is followed until chosen
    app = PoeCoachApp(real_services, win32=FakeWin32(), hotkeys=FakeHotkeys())
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)

    app.tick()
    app._refresh()  # the start state is already current, so tick() reports no change
    view = app.window.character
    assert view.name.text() == "TestLich"
    assert view.sub.text() == "Lich · Level 21"
    assert view.stage.toolTip().startswith("Act 1")
    assert real_services.live_state().engine.status == EngineStatus.OFF
    assert not view.engine_button.isHidden()  # exact numbers are off in Phase 1

    item = next((FIX / "items").glob("20_*.txt")).read_text(encoding="utf-8")
    app.controller.on_clipboard_changed(item)
    qtbot.waitUntil(lambda: app.card.verdict_label.text() == "◆ Sidegrade", timeout=3000)
    reason = real_services.last_card().verdict.reason
    assert reason == "Matches +60 to maximum Life from your guide."
    shown = app.card.reason_label.text()
    # long reasons are elided to one line (font dependent) and the full text goes to the tooltip
    assert shown == reason or (shown.endswith("…") and app.card.reason_label.toolTip() == reason)
    assert shown.startswith("Matches +60 to maximum Life")
    stage = app.card.stage_label
    assert (stage.toolTip() or stage.text()).startswith("Act 1")
    app.card.close_card()


@pytest.mark.parametrize("noticed", [True, False])  # False: the click beats the UI's own check
def test_real_services_never_write_a_stale_card(qtbot, real_services, noticed):
    real_services.create_pair("TestLich", activate=True)
    other = real_services.create_pair("Other")
    app = PoeCoachApp(real_services, win32=FakeWin32(), hotkeys=FakeHotkeys())
    qtbot.addWidget(app.card)
    qtbot.addWidget(app.window)
    app.controller._clock = clock = Clock()
    item = next((FIX / "items").glob("20_*.txt")).read_text(encoding="utf-8")
    app.controller.on_clipboard_changed(item)
    qtbot.waitUntil(app.card.isVisible, timeout=3000)
    # the checked result reshapes the card, which guards its buttons: let both pass first
    assert QThreadPool.globalInstance().waitForDone(10_000)
    QApplication.processEvents()
    clock.now += CLICK_GUARD_MS

    real_services.activate_pair(other.id)
    real_services.tick()
    before = real_services._db.total_changes
    if noticed:
        app.controller.sync_pair()
        assert not app.card.isVisible()
    else:
        app.controller.equip("Ring 1")
        assert app.card.reason_label.text() == "Card was for another pair"
    assert real_services._db.total_changes == before
    app.card.close_card()
