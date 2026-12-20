from __future__ import annotations

import pytest
from conftest import FakeEngineStatus, engine
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from poecoach.core.models import LiveState
from poecoach.ui.character import NOT_SEEN
from poecoach.ui.main_window import MainWindow
from poecoach.ui.tray import STILL_RUNNING


@pytest.fixture
def window(qtbot, services):
    w = MainWindow(services)
    qtbot.addWidget(w)
    return w


def full_state(**kw):
    base = {
        "character": "TestChar",
        "class_": "Lich",
        "level": 45,
        "act": 3,
        "zone": "Aggorat",
        "deaths_session": 2,
        "engine": engine("unknown", None),
    }
    base.update(kw)
    return LiveState(**base)


def test_window_basics(window):
    assert window.windowTitle() == "poe-coach"
    assert (window.width(), window.height()) == (1180, 760)
    assert (window.minimumWidth(), window.minimumHeight()) == (960, 640)
    names = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    assert names == ["Character", "Tree", "Guide", "Items", "Settings"]


def test_placeholder_tabs_text(window):
    expected = {
        "Guide": "Your guide's next steps will show here in a later version.",
        "Items": "Items you copy will show here in a later version.",
        "Prices": "Prices will show here in a later version.",
        "Ask": "Ask about your build here in a later version. AI is optional.",
    }
    for i in range(window.tabs.count()):
        name = window.tabs.tabText(i)
        if name in expected:
            texts = [lab.text() for lab in window.tabs.widget(i).findChildren(QLabel)]
            assert texts == [expected[name]]


def test_character_header_renders_live_state(window):
    window.refresh(full_state(stage_label="ACT 3"))
    view = window.character
    assert view.name.text() == "TestChar"
    assert view.sub.text() == "Lich · Level 45"
    assert {k: v.text() for k, v in view.facts.items()} == {
        "Act": "Act 3",
        "Zone": "Aggorat",
        "Deaths": "Deaths this session: 2",
    }
    assert view.stage.text() == "ACT 3"


def test_missing_values_show_not_seen_yet_in_muted(window):
    window.refresh(full_state(act=None, zone=None, class_=None, level=None))
    view = window.character
    assert view.facts["Act"].text() == NOT_SEEN
    assert view.facts["Zone"].text() == NOT_SEEN
    assert view.stage.isHidden()  # no stage_label
    assert view.facts["Zone"].property("role") == "muted"
    assert view.facts["Deaths"].property("role") == "lg"
    assert view.sub.text() == NOT_SEEN


def test_engine_off_message_and_button(window):
    window.refresh(full_state())
    assert window.character.engine_text.text() == (
        "◆ Exact numbers are off. Go to Settings → Engine to download."
    )
    assert window.character.engine_button.isVisibleTo(window.character)
    assert window.character.engine_button.text() == "Open Engine settings"


def test_engine_on_message(window, services):
    services.engine_status = lambda: FakeEngineStatus("ready", "0.9.1")
    window.refresh(full_state())
    assert window.character.engine_text.text() == "✓ Exact numbers on · Path of Building 2 0.9.1"
    assert not window.character.engine_button.isVisibleTo(window.character)


def test_engine_button_jumps_to_engine_settings(window, qtbot):
    window.show()
    window.refresh(full_state())
    window.character.engine_button.click()
    assert window.tabs.currentWidget() is window.settings
    assert window.settings.sections.currentRow() == 1


def test_waiting_empty_state(window):
    window.refresh(LiveState())
    assert window.character.stack.currentIndex() == 1
    assert window.character.empty_title.text() == "Waiting for Path of Exile 2"
    assert window.character.empty_body.text() == (
        "Play a character and poe-coach picks it up from the game log. Nothing to set up."
    )


def test_log_not_found_empty_state(window):
    window.refresh(full_state(), log_found=False)
    assert window.character.empty_title.text() == "Can't find the game log"
    assert window.character.empty_body.text() == (
        "poe-coach looks for Client.txt in your Steam or standalone Path of Exile 2 folder. "
        "Start the game once, then restart poe-coach."
    )


def test_deaths_update_on_event_and_focus_stays(window, qtbot):
    window.show()
    window.settings.sections.setFocus()
    window.refresh(full_state(deaths_session=2))
    focus = window.focusWidget()
    window.refresh(full_state(deaths_session=3))
    assert window.character.facts["Deaths"].text() == "Deaths this session: 3"
    assert window.focusWidget() is focus


def test_close_hides_to_tray_and_hints_once(window, services, qtbot):
    window.show()
    hints = []
    window.first_hidden_to_tray.connect(lambda: hints.append(STILL_RUNNING))
    window.close()
    assert not window.isVisible()
    window.show()
    window.close()
    assert hints == ["poe-coach is still running. Right-click the tray icon to quit."]


def test_arrow_keys_move_between_tabs(window, qtbot):
    window.show()
    window.tabs.tabBar().setFocus()
    qtbot.keyClick(window.tabs.tabBar(), Qt.Key.Key_Right)
    assert window.tabs.currentIndex() == 1
    qtbot.keyClick(window.tabs.tabBar(), Qt.Key.Key_Left)
    assert window.tabs.currentIndex() == 0


def test_now_tab_shows_the_current_build_and_follows_changes(window):
    from poecoach.core.models import SnapshotRef

    window.refresh(full_state())  # a build is not required
    assert window.character.build.text() == "No build yet. Sync a PoB2 save or paste a PoB code."
    ref = SnapshotRef(source="code", name="Pasted code", level_at=45)
    window.refresh(full_state(gear=ref))
    assert window.character.build.text() == "Pasted code · Level 45 · from a pasted PoB code"
    window.refresh(LiveState(gear=ref))  # also while no character is seen yet
    assert window.character.build.text() == "Pasted code · Level 45 · from a pasted PoB code"
    window.refresh(full_state(gear=SnapshotRef(source="save", name="Witch", level_at=46)))
    assert window.character.build.text() == "Witch · Level 46 · from a PoB2 save"


def test_prices_and_ask_tabs_are_gone_and_tree_is_a_placeholder(window):
    names = [window.tabs.tabText(i) for i in range(window.tabs.count())]
    assert "Prices" not in names and "Ask" not in names
    tree = window.tabs.widget(names.index("Tree"))
    assert [lab.text() for lab in tree.findChildren(QLabel)] == [
        "Your passive tree will show here in a later version."
    ]


def test_geometry_is_saved_on_close_and_restored(qtbot, services):
    first = MainWindow(services)
    qtbot.addWidget(first)
    first.show()
    first.resize(1000, 700)
    first.close()
    saved = services.settings["ui.main_geometry"]
    assert isinstance(saved, str) and saved
    second = MainWindow(services)
    qtbot.addWidget(second)
    assert second.height() == 700  # restored, not the 760 default


def test_bad_saved_geometry_keeps_the_default_size(qtbot, services):
    services.settings["ui.main_geometry"] = "not base64 geometry"
    w = MainWindow(services)
    qtbot.addWidget(w)
    assert (w.width(), w.height()) == (1180, 760)


def test_tabs_and_tree_placeholder_have_accessible_names(window):
    bar = window.tabs.tabBar()
    names = [bar.accessibleTabName(i) for i in range(window.tabs.count())]
    assert names == [window.tabs.tabText(i) for i in range(window.tabs.count())]
    assert "Tree" in names
    tree_label = window.tabs.widget(names.index("Tree")).findChild(QLabel)
    assert tree_label.accessibleName().startswith("Tree")
