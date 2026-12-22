"""Switching the active pair changes Character, Progress and Loot together: the real Services on
a temporary database behind the real window, with only the PoB engine faked."""

from __future__ import annotations

import shutil
import threading
import types
from pathlib import Path

import pytest
from conftest import FakeEngineStatus  # also sets QT_QPA_PLATFORM=offscreen
from PySide6.QtCore import QThreadPool

from poecoach.core.services import PageData, Services
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import read_skill_marks
from poecoach.ui.main_window import MainWindow

FIX = Path(__file__).parents[1] / "fixtures"
FIRST, SECOND = "TestLich", "TestTitan"
SIDE = {
    "dps": 100.0, "TotalEHP": 1000.0, "Life": 4321, "EnergyShield": 20, "Mana": 30,
    "Spirit": 100, "Str": 10, "Dex": 20, "Int": 30,
}  # fmt: skip


class Engine:
    """The worker client: the same numbers for whatever build is loaded."""

    def load(self, xml):
        self.xml = xml
        return {**SIDE, "legacy_tree": 0, "showAverage": 0}

    def skills(self):
        marks = read_skill_marks(self.xml)
        group = marks.main_group
        row = {"group": group, "saved": group, "index": marks.active[group - 1]}
        skill = {"id": "Marked", "name": "Marked", "value": 100.0}
        return {"skills": [row | skill], "enemy": None}

    def eval_item(self, slot, text):
        delta = {"dps": 10.0, "TotalEHP": 50.0, "Life": 0, "EnergyShield": 0}
        return {"before": dict(SIDE), "after": dict(SIDE), "delta": delta}

    def touch(self):
        pass

    def close(self):
        pass


def item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


def play(log: Path, name: str, zone: str, levels: range, deaths: int) -> None:
    head = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] : "
    # without a zone the act is unknown, no reward counts as reached and both characters read 0
    enter = "2026/01/02 11:00:00 9000 2caa1679 [DEBUG Client 111] Generating level 30 area "
    lines = [f'{enter}"{zone}" with seed 1']
    lines += [f"{head}{name} (Lich) is now level {n}" for n in levels]
    lines += [f"{head}{name} has been slain."] * deaths
    with log.open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{line}\n" for line in lines)


@pytest.fixture
def world(tmp_path):
    """Two saved pairs, each with its own levels, gear, quest answer and checked item."""
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    shutil.copytree(FIX / "build", tmp_path / "BuildPlanner")
    # deaths only count for the game's own characters (a death line has no class)
    guide = "file:C:/Elsewhere/BuildPlanner/ACT 2 - [1.0] Fake Guide League.build"
    roster = ",".join(f'{{"character":"{n}","path":"{guide}"}}' for n in (FIRST, SECOND))
    (tmp_path / "Config.ini").write_text(f"[UI]\nactive_builds=[{roster}]\n", encoding="utf-8")
    s = Services(
        db_path=tmp_path / "coach.db",
        client_log=log,
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "BuildPlanner",
        engine_root=tmp_path / "engine" / "pob",  # never the machine's real engine
        pob_builds=tmp_path / "PobBuilds",
    )
    s._engine = types.SimpleNamespace(
        status=lambda: FakeEngineStatus("ready", "0.9.1"),
        legacy_tree_status=lambda: "unavailable",
        root=tmp_path / "engine" / "pob",
    )
    s._client = Engine()
    # no layout for a fake engine: the first page refresh would try to write one and drop the
    # fake client, so numbers computed after it were lost
    s._layout_tried = "0.9.1"

    quest = next(q for q in s.quest_rewards() if q.kind == "stat")

    play(log, SECOND, "G3_1", range(30, 33), deaths=2)
    s.tick()
    second = s.create_pair(SECOND, activate=True)
    s.mark_equipped("Helmet", item("13"))
    s.evaluate_item_text(item("02"))

    play(log, FIRST, "G2_1", range(2, 4), deaths=1)
    s.tick()
    first = s.create_pair(FIRST, activate=True)
    # a stored build, so the engine has numbers for the first pair only
    s.paste_pob_code(encode_pob_code((FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")))
    s.mark_equipped("Ring 1", item("01"))
    s.set_quest(quest.key, "not_done")
    s.evaluate_item_text(item("20"))
    s.tick()
    yield types.SimpleNamespace(s=s, first=first.id, second=second.id, quest=quest)
    QThreadPool.globalInstance().waitForDone(5000)
    s.close()


def tab(window, name: str):
    return {window.tabs.tabText(i): window.tabs.widget(i) for i in range(window.tabs.count())}[name]


def shown(window) -> dict:
    """What the three pages say about the character, read from their widgets and data."""
    character = window.character
    progress, loot = tab(window, "Progress"), tab(window, "Loot")
    worn = {c.slot: c.view.name for c in character.doll.cells.values() if c.view.name}
    act = next(t for t in progress.tiles if t.act == shown.act)
    return {
        "quest": next((q.value, q.source) for q in progress.data.quests if q.key == shown.key),
        "name": character.name.text(),
        "level": character.sub.text(),
        "worn": worn,
        "life": character.stats.pools.cells["life"].value,
        "act_count": act.count.text(),
        "levels": [p.level for p in progress.data.levels.points],
        "deaths": len(progress.data.levels.deaths),
        "plot": progress.level.plot.accessibleName(),
        "cards": [r.item_name for r in loot.list.view.rows],
        "in_card": loot.row.item_name if loot.row else None,
    }


def idle(qtbot, window) -> None:
    qtbot.waitUntil(lambda: not window._page_running and not window.character._computing)


@pytest.mark.parametrize("stale_refresh", [False, True])
def test_switching_the_pair_changes_all_three_pages(qtbot, world, monkeypatch, stale_refresh):
    s = world.s
    shown.act, shown.key = world.quest.act, world.quest.key
    window = MainWindow(s)
    qtbot.addWidget(window)
    window.show()
    window.refresh(s.live_state())
    window.request_page_refresh()
    idle(qtbot, window)
    qtbot.waitUntil(lambda: len(window.character._pair_list) == 2)

    before = shown(window)
    assert before["name"] == FIRST and before["level"].endswith("Level 3")
    # the first pair's stored build plus the captured ring
    assert {"Weapon 1", "Body Armour", "Ring 1"} <= before["worn"].keys()
    assert before["levels"] == [2, 3] and before["deaths"] == 1
    assert len(before["cards"]) == 1 and before["in_card"] == before["cards"][0]
    assert before["life"] == "4,321"
    assert before["quest"] == ("not_done", "user")

    release, entered, results = threading.Event(), threading.Event(), []
    if stale_refresh:  # a refresh that has read the first pair's rows and not yet stored them
        read, refresh = s.recent_cards, s.refresh_page_data

        def held():
            cards = read()
            if not entered.is_set():
                entered.set()
                assert release.wait(10)
            return cards

        def recorded():
            results.append(refresh())
            return results[-1]

        monkeypatch.setattr(s, "recent_cards", held)
        monkeypatch.setattr(s, "refresh_page_data", recorded)
        window.request_page_refresh()
        qtbot.waitUntil(entered.is_set)

    # the real route: the name plate's menu
    window.character.plate.click()
    action = next(a for a in window.character.pair_menu.actions() if a.data() == world.second)
    action.trigger()
    window.character.pair_menu.close()
    qtbot.waitUntil(lambda: window.character.name.text() == SECOND)

    if stale_refresh:
        # still held: the first character's rows are already gone from Progress and Loot
        for name in ("Progress", "Loot"):
            assert tab(window, name).data == PageData(pair_gen=s.pair_gen)
        release.set()
    idle(qtbot, window)
    qtbot.waitUntil(lambda: s.page_data().levels.points != ())
    idle(qtbot, window)
    if stale_refresh:
        assert results[:2] == [False, True]  # the old pair's result dropped, then the new read

    after = shown(window)
    assert after["name"] == SECOND and after["level"].endswith("Level 32")
    assert after["worn"].keys() == {"Helmet"}  # only what was copied for this pair
    assert after["worn"]["Helmet"] not in before["worn"].values()
    assert after["life"] == "–"  # no build for this pair: never the first one's numbers
    assert after["quest"] == ("done", "auto")  # the default, not the first pair's answer
    assert after["act_count"] != before["act_count"]
    assert after["levels"] == [30, 31, 32] and after["deaths"] == 2
    assert after["plot"].startswith("Level 30 ") and after["plot"].endswith("2 deaths")
    assert len(after["cards"]) == 1 and after["in_card"] == after["cards"][0]
    assert after["cards"] != before["cards"]
    assert tab(window, "Progress").data == tab(window, "Loot").data == s.page_data()
