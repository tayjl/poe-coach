"""Settings → My build: current build, Sync, save picker, pasted codes."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from conftest import FakeServices

from poecoach.core.models import LiveState, SnapshotRef
from poecoach.core.services import PobCodeError
from poecoach.ui.my_build import (
    NO_BUILD,
    NO_FOLDER,
    NO_SAVES,
    SYNC_MESSAGES,
    UNEXPECTED,
    WORKING,
    MyBuildPage,
)

LINK_ERROR = "poe-coach doesn't open links. Paste the PoB code itself."


@pytest.fixture
def page(qtbot, services: FakeServices) -> MyBuildPage:
    p = MyBuildPage(services)
    qtbot.addWidget(p)
    return p


def test_shows_no_build_hint_until_gear_exists(page):
    assert page.current.text() == NO_BUILD
    page.refresh(LiveState(gear=SnapshotRef(source="save", name="Witch", level_at=42)))
    assert page.current.text() == "Witch · Level 42 · from a PoB2 save"
    page.refresh(LiveState(gear=SnapshotRef(source="code", name="Pasted")))
    assert page.current.text() == "Pasted · from a pasted PoB code"


@pytest.mark.parametrize("result", ["updated", "unchanged"])
def test_sync_shows_a_short_message(qtbot, page, services, result):
    services.sync_result = result
    page.sync_button.click()
    qtbot.waitUntil(lambda: page.sync_message.text() == SYNC_MESSAGES[result], timeout=2000)
    assert page.sync_button.isEnabled()


def test_sync_with_no_save_says_which_folder_was_searched(qtbot, page, services):
    services.sync_result = "none"
    services.folder = Path("C:/Docs/Path of Building (PoE2)/Builds")
    page.sync_button.click()
    qtbot.waitUntil(lambda: page.sync_message.text().startswith(SYNC_MESSAGES["none"]))
    assert str(services.folder) in page.sync_message.text()
    assert page.sync_button.isEnabled()
    services.folder = None
    page.sync_button.click()
    qtbot.waitUntil(lambda: NO_FOLDER in page.sync_message.text(), timeout=2000)


def test_sync_refreshes_the_current_build(qtbot, page, services):
    services.live = LiveState(gear=SnapshotRef(source="save", name="New", level_at=7))
    page.sync_button.click()
    qtbot.waitUntil(lambda: page.current.text() == "New · Level 7 · from a PoB2 save", timeout=2000)


def test_sync_runs_off_the_ui_thread_and_disables_the_button_meanwhile(qtbot, page, services):
    release = threading.Event()
    seen: list[int] = []

    def slow_sync() -> str:
        seen.append(threading.get_ident())
        release.wait(5)
        return "updated"

    services.sync_my_build = slow_sync
    page.sync_button.click()
    assert not page.sync_button.isEnabled()
    assert page.sync_message.text() == WORKING
    release.set()
    qtbot.waitUntil(page.sync_button.isEnabled, timeout=2000)
    assert page.sync_message.text() == SYNC_MESSAGES["updated"]
    assert seen and seen[0] != threading.get_ident()


def test_sync_that_raises_shows_a_message_and_re_enables(qtbot, page, services):
    def boom() -> str:
        raise RuntimeError("db locked")

    services.sync_my_build = boom
    page.sync_button.click()
    qtbot.waitUntil(lambda: page.sync_message.text() == UNEXPECTED, timeout=2000)
    assert page.sync_button.isEnabled()


def test_picker_lists_saves_and_pins_the_chosen_file(qtbot, page, services):
    services.saves = [Path("C:/pob/b.xml"), Path("C:/pob/a.xml")]
    page.refresh_saves()
    qtbot.waitUntil(lambda: page.save_combo.count() == 2, timeout=2000)
    assert [page.save_combo.itemText(i) for i in range(2)] == ["b.xml", "a.xml"]
    assert not page.save_combo.isEnabled()  # newest is the default
    page.file_radio.setChecked(True)
    assert services.settings["mybuild.mode"] == "file" and page.save_combo.isEnabled()
    page.save_combo.setCurrentIndex(1)
    page.save_combo.activated.emit(1)
    assert services.settings["mybuild.file"] == str(Path("C:/pob/a.xml"))
    page.newest_radio.setChecked(True)
    assert services.settings["mybuild.mode"] == "newest"


def test_picker_remembers_the_pinned_file(qtbot, services):
    services.settings.update({"mybuild.mode": "file", "mybuild.file": str(Path("C:/pob/a.xml"))})
    services.saves = [Path("C:/pob/b.xml"), Path("C:/pob/a.xml")]
    p = MyBuildPage(services)
    qtbot.addWidget(p)
    assert p.file_radio.isChecked()
    qtbot.waitUntil(lambda: p.save_combo.currentText() == "a.xml", timeout=2000)


def test_no_saves_says_so(qtbot, page):
    qtbot.waitUntil(lambda: page.saves_message.text() == NO_SAVES, timeout=2000)


def test_folder_change_relists_saves_off_the_ui_thread(qtbot, page, services):
    qtbot.waitUntil(lambda: page.saves_message.text() == NO_SAVES, timeout=2000)
    threads: list[int] = []

    def listing() -> list[Path]:
        threads.append(threading.get_ident())
        return [Path("D:/Builds/x.xml")]

    services.list_my_build_saves = listing
    page.folder_edit.setText("D:/Builds")
    page.folder_edit.editingFinished.emit()
    qtbot.waitUntil(lambda: page.save_combo.count() == 1, timeout=2000)
    assert page.saves_message.text() == ""
    assert threads and threads[0] != threading.get_ident()


def test_folder_override_is_saved_and_cleared(page, services):
    page.folder_edit.setText("D:/Builds")
    page.folder_edit.editingFinished.emit()
    assert services.settings["mybuild.folder"] == "D:/Builds"
    page.folder_edit.setText("  ")
    page.folder_edit.editingFinished.emit()
    assert services.settings["mybuild.folder"] is None


def test_paste_my_build(qtbot, page, services):
    page.mine_box.setPlainText("eNrt...")
    page.mine_button.click()
    assert not page.mine_button.isEnabled()
    assert page.mine_message.text() == WORKING
    qtbot.waitUntil(page.mine_button.isEnabled, timeout=2000)
    assert services.pasted == [("mine", "eNrt...")]
    assert page.mine_message.text().startswith("✓ Using Pasted")
    assert page.current.text() == "Pasted · Level 40 · from a pasted PoB code"
    assert page.mine_box.toPlainText() == ""


def test_paste_guide_and_pin_toggle(qtbot, page, services):
    page.guide_box.setPlainText("eNrt...")
    page.guide_button.click()
    qtbot.waitUntil(lambda: page.guide_message.text().startswith("✓"), timeout=2000)
    assert services.pasted == [("guide", "eNrt...")]
    assert page.current.text() == "No build yet. Sync a PoB2 save or paste a PoB code."
    assert not page.pin_check.isChecked()
    page.pin_check.setChecked(True)
    assert services.settings["guide.pinned"] is True


@pytest.mark.parametrize("which", ["mine", "guide"])
@pytest.mark.parametrize("error", [PobCodeError(LINK_ERROR), ValueError(LINK_ERROR)])
def test_paste_error_is_shown_verbatim_and_keeps_the_text(qtbot, page, services, which, error):
    services.paste_error = error
    box, button, message = (
        (page.mine_box, page.mine_button, page.mine_message)
        if which == "mine"
        else (page.guide_box, page.guide_button, page.guide_message)
    )
    box.setPlainText("https://pobb.in/abc")
    button.click()
    qtbot.waitUntil(lambda: message.text() == f"✕ {LINK_ERROR}", timeout=2000)
    assert button.isEnabled()
    assert box.toPlainText() == "https://pobb.in/abc"


def test_unexpected_paste_failure_shows_a_generic_message(qtbot, page, services):
    services.paste_error = RuntimeError("boom")
    page.mine_box.setPlainText("x")
    page.mine_button.click()
    qtbot.waitUntil(lambda: page.mine_message.text() == UNEXPECTED, timeout=2000)
    assert page.mine_button.isEnabled()


def test_pin_state_is_read_from_settings(qtbot, services):
    services.settings["guide.pinned"] = True
    p = MyBuildPage(services)
    qtbot.addWidget(p)
    assert p.pin_check.isChecked()
