import shutil
import sqlite3
import threading
from pathlib import Path

import pytest

from poecoach.core.models import EngineState, EngineStatus, LiveState, VerdictKind
from poecoach.core.services import CardResult, CardStatus, Services
from poecoach.platform.paths import buildplanner_dir, config_ini_path, find_client_log

FIX = Path(__file__).parents[1] / "fixtures"
LINE = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "


@pytest.fixture
def env(tmp_path):
    """A private Client.txt, BuildPlanner folder and Config.ini made from the fixtures."""
    log = tmp_path / "Client.txt"
    shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    bp = tmp_path / "BuildPlanner"
    shutil.copytree(FIX / "build", bp)
    ini = tmp_path / "poe2_production_Config.ini"
    ini.write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": ini,
        "buildplanner": bp,
        "engine_root": tmp_path / "engine",  # never the machine's real engine
    }


@pytest.fixture
def svc(env):
    s = Services(**env)
    yield s
    s.close()


def _append(path: Path, *lines: str) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(line + "\n" for line in lines)


def _item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


def _count(db_path: Path, where: str = "1") -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM log_events WHERE {where}").fetchone()[0]
    finally:
        conn.close()


def test_start_state_comes_from_the_log_and_guide(svc):
    s = svc.live_state()
    assert isinstance(s, LiveState)
    assert (s.character, s.class_, s.level) == ("TestLich", "Lich", 21)
    assert s.zone == "Shoreline Hideout"
    assert s.act == 1  # the hideout keeps the act you came from
    assert s.stage_label == "ACT 1"
    assert s.stage_id is not None
    assert s.deaths_session == 0  # the fixture's own death is history, not this session


def test_tick_applies_new_events_and_counts_own_deaths_only(svc, env):
    assert svc.tick() is False
    _append(
        env["client_log"],
        LINE + ": OtherPlayer has been slain.",
        LINE + ": TestLich has been slain.",
        LINE + 'Generating level 21 area "G2_4_1" with seed 1',
        LINE + "[SCENE] Set Source [Keth]",
        LINE + ": TestLich (Lich) is now level 22",
    )
    assert svc.tick() is True
    s = svc.live_state()
    assert (s.level, s.act, s.zone, s.deaths_session) == (22, 2, "Keth", 1)
    assert s.stage_label == "ACT 2"
    assert svc.tick() is False


def test_guide_files_are_rescanned_when_they_change(svc, env):
    for f in env["buildplanner"].glob("*.build"):
        f.unlink()
    assert svc.tick() is True
    assert svc.live_state().stage_label is None
    shutil.copytree(FIX / "build", env["buildplanner"], dirs_exist_ok=True)
    assert svc.tick() is True
    assert svc.live_state().stage_label == "ACT 1"


def test_changed_roster_is_picked_up(svc, env):
    env["config_ini"].write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    assert svc.tick() is True
    assert svc.live_state().stage_label is None
    assert svc.live_state().character == "TestLich"


def test_guides_are_stored_in_the_database(svc, env):
    conn = sqlite3.connect(env["db_path"])
    stages = conn.execute("SELECT COUNT(*) FROM guide_stages").fetchone()[0]
    prio = conn.execute(
        "SELECT p.rank, p.text_raw, p.stat_key, p.weight FROM stage_slot_priorities p "
        "WHERE p.slot = 'Ring1' AND p.rank = 1 LIMIT 1"
    ).fetchone()
    conn.close()
    assert stages == 4
    assert prio == (1, "+60 to maximum Life", "stat_3299347043", 1.0)


def _stage_ids(db_path: Path) -> list[int]:
    conn = sqlite3.connect(db_path)
    try:
        return [r[0] for r in conn.execute("SELECT id FROM guide_stages ORDER BY id")]
    finally:
        conn.close()


def test_restart_keeps_guide_stage_ids(svc, env):
    before = _stage_ids(env["db_path"])
    sid = svc.live_state().stage_id
    other = Services(**env)
    try:
        assert other.live_state().stage_id == sid
    finally:
        other.close()
    assert _stage_ids(env["db_path"]) == before


def test_second_services_start_does_not_invalidate_the_first(svc, env):
    sid = svc.live_state().stage_id  # the app's cached key
    cli = Services(**env)
    cli.close()
    assert sid in _stage_ids(env["db_path"])
    assert svc.tick() is False
    assert svc.live_state().stage_id == sid


def test_changed_build_file_rewrites_guides(svc, env):
    def shas():
        conn = sqlite3.connect(env["db_path"])
        try:
            return {r[0] for r in conn.execute("SELECT sha256 FROM guides")}
        finally:
            conn.close()

    before = shas()
    f = next(env["buildplanner"].glob("*.build"))
    f.write_text(f.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    other = Services(**env)
    other.close()
    assert shas() != before
    assert len(_stage_ids(env["db_path"])) == 4


def test_events_are_stored_once_across_restarts_and_rereads(svc, env):
    total = _count(env["db_path"])
    assert total > 0
    assert _count(env["db_path"], "kind = 'death'") == 1
    svc.close()
    Services(**env).close()  # resumes from the stored cursor
    assert _count(env["db_path"]) == total
    conn = sqlite3.connect(env["db_path"])
    conn.execute("DELETE FROM settings WHERE key = 'log.cursor'")
    conn.close()
    Services(**env).close()  # re-reads the whole file; INSERT OR IGNORE keeps one copy
    assert _count(env["db_path"]) == total


def test_restart_keeps_the_state(env):
    Services(**env).close()
    again = Services(**env)
    assert again.live_state().level == 21
    assert again.live_state().stage_label == "ACT 1"
    again.close()


def test_rotated_log_adds_only_its_own_events(svc, env):
    before = _count(env["db_path"])
    env["client_log"].write_bytes(
        (LINE + "[INFO] fresh file\n" + LINE + ": TestLich (Lich) is now level 30\n").encode()
    )
    assert svc.tick() is True
    assert svc.live_state().level == 30
    assert _count(env["db_path"]) == before + 1
    assert svc.tick() is False
    assert _count(env["db_path"]) == before + 1


def test_missing_files_give_an_empty_state(tmp_path):
    s = Services(
        db_path=tmp_path / "c.db",
        client_log=tmp_path / "none.txt",
        config_ini=tmp_path / "none.ini",
        buildplanner=tmp_path / "none",
    )
    assert s.tick() is False
    assert s.live_state() == LiveState(engine=EngineState(status=EngineStatus.OFF))
    assert s.evaluate_item_text(_item("20")).status is CardStatus.NO_GUIDE
    s.close()


def test_item_statuses(svc):
    assert svc.last_card() is None
    r = svc.evaluate_item_text(_item("20"))
    assert isinstance(r, CardResult)
    assert r.status is CardStatus.VERDICT
    assert r.verdict is not None
    assert r.verdict.kind is VerdictKind.SIDEGRADE
    assert r.verdict.stage_label == "ACT 1"
    assert r.verdict.created_at
    assert (r.item_name, r.item_base, r.rarity) == ("Death Rush", "Emerald Ring", "Unique")
    assert svc.last_card() == r

    gem = svc.evaluate_item_text(_item("25"))
    assert (gem.status, gem.verdict, gem.rarity) == (CardStatus.NOT_GEAR, None, "Currency")
    assert gem.item_name
    assert svc.evaluate_item_text(_item("27")).status is CardStatus.NOT_GEAR
    chat = svc.evaluate_item_text(_item("29"))
    assert (chat.status, chat.item_name) == (CardStatus.NOT_ITEM, None)
    assert svc.evaluate_item_text("").status is CardStatus.NOT_ITEM
    assert svc.evaluate_item_text(_item("30")).status is CardStatus.UNREADABLE
    assert svc.last_card().status is CardStatus.UNREADABLE


def test_no_guide_still_reports_the_item(svc, env):
    env["config_ini"].write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    svc.tick()
    r = svc.evaluate_item_text(_item("20"))
    assert r.status is CardStatus.NO_GUIDE and r.verdict is None
    assert r.item_name and r.item_base and r.rarity == "Unique"


def test_evaluations_are_stored_once_per_item_and_per_call(svc, env):
    text = _item("20")
    svc.evaluate_item_text(text)
    svc.evaluate_item_text(text)
    conn = sqlite3.connect(env["db_path"])
    items = conn.execute("SELECT COUNT(*) FROM items_seen").fetchone()[0]
    ev = conn.execute("SELECT method, verdict, dps_pct FROM evaluations").fetchall()
    conn.close()
    assert items == 1
    assert ev == [("rough", "sidegrade", None)] * 2


def test_settings_round_trip_and_defaults(svc):
    assert svc.get_setting("card.trigger") == "copy"
    assert svc.get_setting("card.hotkey") is None
    assert svc.get_setting("card.esc_closes") is True
    assert svc.get_setting("ui.fullscreen_tip_shown") is False
    assert svc.get_setting("nope") is None
    assert svc.get_setting("nope", 5) == 5
    svc.set_setting("card.trigger", "hotkey")
    svc.set_setting("card.esc_closes", False)
    svc.set_setting("card.hotkey", "ctrl+shift+e")
    svc.set_setting("x.obj", {"a": [1, 2]})
    assert svc.get_setting("card.trigger") == "hotkey"
    assert svc.get_setting("card.esc_closes") is False
    assert svc.get_setting("card.hotkey") == "ctrl+shift+e"
    assert svc.get_setting("x.obj") == {"a": [1, 2]}


def test_settings_persist(env):
    s = Services(**env)
    s.set_setting("card.trigger", "hotkey")
    s.close()
    s = Services(**env)
    assert s.get_setting("card.trigger") == "hotkey"
    s.close()


@pytest.mark.skipif(
    not (find_client_log() and config_ini_path() and buildplanner_dir()),
    reason="no local PoE2 install",
)
def test_real_local_files(tmp_path):
    s = Services(db_path=tmp_path / "real.db")  # auto-detect
    s.tick()
    assert isinstance(s.live_state(), LiveState)
    s.close()


def test_evaluate_from_a_worker_thread_while_ticking(svc, env):
    errors: list[BaseException] = []
    results: list[CardResult] = []
    text = _item("20")

    def work() -> None:
        try:
            results.extend(svc.evaluate_item_text(text) for _ in range(30))
        except BaseException as e:  # noqa: BLE001 - surfaced by the assertion below
            errors.append(e)

    t = threading.Thread(target=work)
    t.start()
    while t.is_alive():
        _append(env["client_log"], LINE + ": TestLich has been slain.")
        svc.tick()
        svc.set_setting("x.n", 1)
    t.join()
    assert errors == []
    assert len(results) == 30 and all(r.status is CardStatus.VERDICT for r in results)
    assert svc.last_card() == results[-1]


def test_log_found_and_engine_off(svc, tmp_path):
    assert svc.log_found is True
    assert svc.live_state().engine == EngineState(version=None, status=EngineStatus.OFF)
    assert svc.live_state().engine.status == "off"
    missing = Services(db_path=tmp_path / "m.db", client_log=tmp_path / "none.txt")
    assert missing.log_found is False
    missing.close()
