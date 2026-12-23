import dataclasses
import json
import os
import shutil
import sqlite3
import threading
import time
import types
from datetime import UTC, datetime
from pathlib import Path

import pytest
from stand_in import jane_skills

from poecoach import tools
from poecoach.calc.engine import EngineError
from poecoach.core import services as services_module
from poecoach.core.models import (
    BuildStats,
    Certainty,
    EngineState,
    EngineStatus,
    GuideRef,
    Lead,
    LiveState,
    Outcome,
    VerdictKind,
)
from poecoach.core.services import (
    CardResult,
    CardStatus,
    PairError,
    Services,
    SourceChoice,
)
from poecoach.ingest.pobcode import PobCodeError, encode_pob_code
from poecoach.ingest.pobxml import read_pob_xml
from poecoach.pricing.scout import Price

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
    pob = tmp_path / "PobBuilds"
    pob.mkdir()
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": ini,
        "buildplanner": bp,
        "engine_root": tmp_path / "engine",  # never the machine's real engine
        "pob_builds": pob,  # never the machine's real PoB2 saves
    }


@pytest.fixture
def svc(env):
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    s.tick()
    yield s
    s.close()


def test_default_services_see_no_pob_saves(tmp_path):
    # conftest points Documents at an empty folder and clears APPDATA
    s = Services(db_path=tmp_path / "coach.db", engine_root=tmp_path / "engine")
    try:
        assert s._pob_folder() is None
    finally:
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


def test_a_log_chosen_by_hand_is_read_at_once_and_after_a_restart(env, tmp_path):
    env = {**env, "client_log": None}
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    s.tick()
    assert not s.log_found and s.live_state().level is None
    log = tmp_path / "elsewhere" / "Client.txt"
    log.parent.mkdir()
    shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    s.set_client_log(log)
    assert s.log_found and s.tick() and s.live_state().level == 21
    assert s.live_state().deaths_session == 0  # what it already held is history
    _append(log, f"{LINE}: TestLich (Lich) is now level 22")
    assert s.tick() and s.live_state().level == 22
    with pytest.raises(ValueError, match="Can't read"):
        s.set_client_log(tmp_path / "gone.txt")
    assert s.log_found and s.get_setting("log.path") == str(log)
    s.close()
    again = Services(**env)
    try:
        assert again.log_found and again.live_state().level == 22
        again.set_client_log(None)  # back to finding it: there is none on this PC
        assert not again.log_found and again.live_state().level == 22  # what is known stays
    finally:
        again.close()


def test_a_log_chosen_while_one_is_being_found_is_kept(env, tmp_path, monkeypatch):
    s = Services(**{**env, "client_log": None})
    found, chosen = tmp_path / "found.txt", tmp_path / "chosen.txt"
    for log in (found, chosen):
        shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    read = services_module.Tailer.poll

    def poll(tailer):
        if tailer.path == found:  # the player is faster
            s.set_client_log(chosen)
        return read(tailer)

    monkeypatch.setattr(services_module.Tailer, "poll", poll)
    monkeypatch.setattr(services_module, "find_client_log", lambda **_: found)
    try:
        assert not s.find_client_log()
        assert s.log_path == chosen and s.get_setting("log.path") == str(chosen)
    finally:
        s.close()


def test_reading_a_chosen_log_leaves_the_window_free(env, tmp_path, monkeypatch):
    s = Services(**{**env, "client_log": None})
    log = tmp_path / "chosen.txt"
    shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    read, free = services_module.Tailer.poll, []

    def poll(tailer):
        t = threading.Thread(target=lambda: free.append(s.live_state()))
        t.start()
        t.join(5)
        return read(tailer)

    monkeypatch.setattr(services_module.Tailer, "poll", poll)
    try:
        s.set_client_log(log)
        assert len(free) == 1
    finally:
        s.close()


def test_a_log_the_game_makes_later_is_found_without_a_restart(env, tmp_path, monkeypatch):
    s = Services(**{**env, "client_log": None})
    try:
        assert not s.find_client_log() and s.log_path is None
        log = tmp_path / "game" / "Client.txt"
        log.parent.mkdir()
        shutil.copy(FIX / "clientlog" / "campaign.txt", log)
        monkeypatch.setattr("poecoach.core.services.find_client_log", lambda **_: log)
        assert s.find_client_log() and s.log_found and s.log_path == log
        assert not s.find_client_log(), "looked again with a log in use"
        assert s.get_setting("log.path") is None  # found, not chosen
    finally:
        s.close()


UNIQUE = """Item Class: Belts
Rarity: Unique
Headhunter
Heavy Belt
--------
Item Level: 80
--------
+40 to maximum Life
"""
CURRENCY = """Item Class: Stackable Currency
Rarity: Currency
Divine Orb
--------
Stack Size: 1/10
"""


def _stock(s: Services, league: str = "Standard") -> None:
    now = datetime.now(UTC)
    for category, key, ex in (("accessory", "headhunter", 38.0), ("currency", "divine orb", 212.0)):
        s._prices.cache.store(
            f"test:{category}", None, now, "poe2scout", league, category, [Price(key, ex, 40, now)]
        )
    s.set_price_league(league)


def test_what_an_item_is_worth_comes_with_its_card(svc):
    assert svc.evaluate_item_text(UNIQUE).verdict.worth is None  # nothing known yet
    _stock(svc)
    worth = svc.evaluate_item_text(UNIQUE).verdict.worth
    assert (worth.low, worth.confidence, worth.source) == (38.0, "high", "poe2scout")
    orb = svc.evaluate_item_text(CURRENCY)
    assert orb.status == "not_gear" and orb.worth.low == 212.0
    svc.set_setting("prices.enabled", False)
    assert svc.evaluate_item_text(UNIQUE).verdict.worth is None
    assert svc.evaluate_item_text(CURRENCY).worth is None


def test_the_worth_never_changes_the_answer(svc):
    plain = svc.evaluate_item_text(UNIQUE)
    _stock(svc)
    priced = svc.evaluate_item_text(UNIQUE)
    assert dataclasses.replace(priced.verdict, worth=None, created_at="") == dataclasses.replace(
        plain.verdict, created_at=""
    )


def test_prices_are_not_asked_for_when_off_or_closed(env):
    s = Services(**env)
    assert s.prices_due()  # never asked before
    s.set_setting("prices.enabled", False)
    assert not s.prices_due()
    s.set_setting("prices.enabled", True)
    s.close()
    assert not s.prices_due()
    assert "closed" in s.refresh_prices()  # one still running ends without the database


def test_a_chosen_league_is_kept(env):
    s = Services(**env)
    _stock(s, "Hardcore")
    s.close()
    s = Services(**env)
    try:
        assert s.price_leagues() == ((), "Hardcore")
        assert s.evaluate_item_text(UNIQUE).verdict.worth.low == 38.0
        assert "Hardcore" in s.trade_url(UNIQUE) and s.trade_url("no item") is None
    finally:
        s.close()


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
    first = Services(**env)
    first.create_pair("TestLich", activate=True)
    first.close()
    again = Services(**env)
    assert again.live_state().level == 21
    assert again.live_state().stage_label == "ACT 1"
    again.close()


def test_death_line_is_stored_as_one_event_with_its_character(svc, env):
    # One line is one (source, file_gen, file_offset) key, so it can only be one row.
    conn = sqlite3.connect(env["db_path"])
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT e.kind, c.name FROM log_events e JOIN characters c ON c.id = e.character_id "
            "WHERE e.kind = 'death'"
        ).fetchall()
    finally:
        conn.close()
    assert [(r["kind"], r["name"]) for r in rows] == [("death", "TestLich")]


def test_own_chat_rows_only_when_the_signal_character_changes(svc, env):
    _append(env["client_log"], *[LINE + "#TestLich: hi"] * 3)
    svc.tick()
    assert _count(env["db_path"], "kind = 'own_chat'") == 0  # the level line already said so
    _append(
        env["client_log"],
        "2026/01/02 12:00:00 ***** LOG FILE OPENING *****",
        *[LINE + "#TestLich: hi again"] * 3,
    )
    svc.tick()
    assert _count(env["db_path"], "kind = 'own_chat'") == 1  # first signal after a restart


def test_own_chat_after_a_restart_is_judged_against_the_stored_signal_character(env):
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/a.build"},'
        '{"character":"OtherOne","path":"file:C:/x/b.build"}]\n',
        encoding="utf-8",
    )
    Services(**env).close()  # the log's last signal is TestLich's level line
    again = Services(**env)
    try:
        _append(env["client_log"], LINE + "#TestLich: hi")
        again.tick()
        assert _count(env["db_path"], "kind = 'own_chat'") == 0  # seeded: same character
        _append(env["client_log"], LINE + "#OtherOne: hi")
        again.tick()
        assert _count(env["db_path"], "kind = 'own_chat'") == 1  # a different own character
    finally:
        again.close()


def test_ascendancy_is_stored_and_survives_a_rebuild(svc, env):
    conn = sqlite3.connect(env["db_path"])
    try:
        row = conn.execute(
            "SELECT class, ascendancy FROM characters WHERE name = 'TestLich'"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("Witch", "Lich")
    svc.close()
    again = Services(**env)
    try:
        s = again.live_state()
        assert (s.class_, s.ascendancy) == ("Lich", "Lich")
    finally:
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
    r = s.evaluate_item_text(_item("20"))
    assert (r.status, r.verdict.answer, r.verdict.stage_label) == (CardStatus.VERDICT, None, None)
    r = s.check_item(_item("20"), r)
    assert r.verdict.answer.findings[0].code == "no_build"
    s.close()


def test_item_statuses(svc):
    assert svc.last_card() is None
    r = svc.evaluate_item_text(_item("20"))
    assert isinstance(r, CardResult)
    assert r.status is CardStatus.VERDICT
    assert r.verdict is not None
    assert r.verdict.answer is None and r.verdict.kind is VerdictKind.UNKNOWN  # PoB comes next
    assert r.verdict.guide.status == "not_listed"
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


def test_a_card_carries_its_own_item_text_and_keeps_it_out_of_logs(svc):
    text = _item("20")
    fast = svc.evaluate_item_text(text)
    checked = svc.check_item(text, fast)
    assert fast.item_text == checked.item_text == text
    body = text.splitlines()[-1]  # a line only the raw copy has
    assert body not in repr(fast) + repr(checked)  # what a log line would show
    out = json.dumps(tools.evaluate_item(svc, text))  # the CLI's JSON
    assert "item_text" not in out and body not in out and '"basis"' not in out
    with pytest.raises(ValueError):  # a card without its text must never save anything
        svc.mark_equipped("Ring 1", " ")


def test_no_guide_still_reports_the_item(svc, env):
    env["config_ini"].write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    svc.tick()
    r = svc.evaluate_item_text(_item("20"))
    assert r.status is CardStatus.VERDICT and r.lines == ()
    assert (r.verdict.stage_label, r.verdict.guide) == (None, None)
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
    assert ev == [("rough", "unknown", None)] * 2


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


# -- My build (step 2.6) --------------------------------------------------------------

POB = FIX / "pob"
JANE = (POB / "jane_lich.xml").read_text(encoding="utf-8")
TITAN = (POB / "titan_2h.xml").read_text(encoding="utf-8")
LINK_MESSAGE = (
    "poe-coach doesn't open links. Open the page, copy its PoB code, and paste the code here."
)


def _save(folder: Path, name: str, text: str, age: float = 0) -> Path:
    p = folder / name
    p.write_text(text, encoding="utf-8")
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def _rows(db_path: Path, sql: str):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _settle(svc) -> None:
    svc.tick()
    svc.tick()


def _save_pair(svc, path: Path):
    return svc.set_pair_build(svc.pair_state().pair.id, SourceChoice("save", path=path))


def test_a_save_appearing_in_the_folder_is_never_loaded_by_itself(svc, env):
    _save(env["pob_builds"], "new.xml", JANE, age=1)
    _settle(svc)
    assert svc.live_state().gear is None
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM snapshots") == [(0,)]


def test_choosing_a_save_reads_it_once(svc, env):
    path = _save(env["pob_builds"], "new.xml", JANE)
    _save_pair(svc, path)
    assert svc.tick() is True
    gear = svc.live_state().gear
    assert (gear.source, gear.name, gear.level_at) == ("save", "new", 50)
    row = _rows(
        env["db_path"],
        "SELECT source, role, build_name, level, tree_version, sha256, origin_path FROM snapshots",
    )
    assert len(row) == 1 and row[0][:4] == ("import", "mine", "new", 50)
    assert row[0][4] and len(row[0][5]) == 64 and row[0][6].endswith("new.xml")


def test_same_content_saved_again_makes_no_new_row(svc, env):
    path = _save(env["pob_builds"], "a.xml", JANE)
    _save_pair(svc, path)
    _save(env["pob_builds"], "a.xml", JANE, age=-30)  # touched, not changed
    svc.tick()
    assert svc.pair_state().pair.build.state == "changed"
    assert svc.sync_my_build() == "unchanged"
    assert svc.pair_state().pair.build.state == "ok"
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM snapshots") == [(1,)]


def test_a_synced_save_hides_older_captures_and_changes_the_build(svc, env):
    path = _save(env["pob_builds"], "a.xml", JANE, age=100)
    _save_pair(svc, path)
    svc.mark_equipped("Ring 1", _item("01"))
    assert _item("01").strip() in svc.current_build_xml()
    _save(env["pob_builds"], "a.xml", TITAN)
    _settle(svc)
    assert _item("01").strip() in svc.current_build_xml()  # nothing until Sync
    assert svc.sync_my_build() == "updated"
    assert "Rune Loop" not in svc.current_build_xml()
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(1,)]


def test_a_newer_file_elsewhere_in_the_folder_changes_nothing(svc, env):
    path = _save(env["pob_builds"], "pin.xml", JANE, age=100)
    _save_pair(svc, path)
    _save(env["pob_builds"], "newer.xml", TITAN, age=-60)
    _settle(svc)
    assert svc.sync_my_build() == "unchanged"
    assert svc.live_state().gear.name == "pin"


def test_my_build_settings_defaults(svc):
    assert svc.get_setting("mybuild.folder") is None
    assert svc.get_setting("mybuild.mode") is None  # the pair replaced mode and file


def test_folder_setting_overrides_discovery_and_saves_are_listed(svc, env, tmp_path):
    other = tmp_path / "Elsewhere"
    other.mkdir()
    _save(env["pob_builds"], "here.xml", JANE)
    older = _save(other, "there.xml", TITAN, age=10)
    newer = _save(other, "there2.xml", JANE, age=1)
    assert [p.name for p in svc.list_my_build_saves()] == ["here.xml"]
    svc.set_setting("mybuild.folder", str(other))
    assert svc.list_my_build_saves() == [newer, older]


def test_a_save_outside_the_builds_folder_works(svc, env, tmp_path):
    folder = svc.my_build_folder()
    outside = tmp_path / "Downloads"
    outside.mkdir()
    _save_pair(svc, _save(outside, "a.xml", JANE))
    assert svc.my_build_folder() == folder  # still the automatic folder
    assert svc.tick() is True and svc.live_state().gear.name == "a"


def test_my_build_survives_a_restart(env):
    s = Services(**env)
    s.create_pair(
        "TestLich",
        build=SourceChoice("save", path=_save(env["pob_builds"], "a.xml", JANE)),
        activate=True,
    )
    s.close()
    s = Services(**env)
    assert s.live_state().gear.name == "a"
    s.close()


def test_paste_code_stores_a_code_snapshot(svc, env):
    ref = svc.paste_pob_code(encode_pob_code(JANE))
    assert (ref.source, ref.name, ref.level_at) == ("code", "Pasted code", 50)
    assert _rows(env["db_path"], "SELECT source, role, origin_path FROM snapshots") == [
        ("code", "mine", None)
    ]
    svc.tick()
    assert svc.live_state().gear == ref


def test_paste_code_refuses_links_junk_and_the_guide_role(svc):
    with pytest.raises(PobCodeError) as e:
        svc.paste_pob_code("https://pobb.in/abc")
    assert str(e.value) == LINK_MESSAGE
    with pytest.raises(PobCodeError):
        svc.paste_pob_code("   ")
    with pytest.raises(PobCodeError):
        svc.paste_pob_code("<PathOfBuilding></PathOfBuilding>")
    with pytest.raises(ValueError):
        svc.paste_pob_code(encode_pob_code(JANE), role="nobody")
    assert svc.live_state().gear is None


def test_a_pasted_code_stays_whatever_saves_appear(svc, env):
    svc.paste_pob_code(encode_pob_code(JANE))
    _save(env["pob_builds"], "fresh.xml", TITAN, age=-60)
    _settle(svc)
    assert svc.sync_my_build() == "none"
    assert svc.live_state().gear.source == "code"


def test_mark_equipped_validates_and_upserts(svc, env):
    svc.paste_pob_code(encode_pob_code(JANE))
    with pytest.raises(ValueError, match="Ring 9"):
        svc.mark_equipped("Ring 9", _item("01"))
    svc.mark_equipped("Ring 2", _item("01"))
    svc.mark_equipped("Ring 2", _item("20"))
    assert _rows(env["db_path"], "SELECT slot, raw FROM captured_gear") == [
        ("Ring 2", _item("20").strip())
    ]
    assert read_pob_xml(svc.current_build_xml()).slots["Ring 2"] == _item("20").strip()


def test_current_build_xml_without_a_build_is_none(svc):
    assert svc.current_build_xml() is None


def test_copying_a_worn_item_gives_a_worn_card(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 2", _item("01"))
    r = svc.evaluate_item_text(_item("01"))
    assert (r.status, r.worn_slot) == (CardStatus.WORN, "Ring 2")
    assert r.candidate_slots == ("Ring 1", "Ring 2") and r.verdict is None


def test_copying_a_changed_worn_item_asks_and_confirming_replaces_it(svc, env):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    edited = _item("20").replace("+55(40-60) to maximum Life", "+41(40-60) to maximum Life")
    r = svc.evaluate_item_text(edited)
    assert (r.status, r.worn_slot) == (CardStatus.WORN, "Ring 1")
    assert r.worn_conflict is not None and r.worn_conflict.slot == "Ring 1"
    assert r.lines == ("This looks like a changed version of your worn Ring 1. Replace?",)
    # Nothing changed until the user says yes, however often the item is copied.
    assert svc.evaluate_item_text(edited).worn_conflict is not None
    assert read_pob_xml(svc.current_build_xml()).slots["Ring 1"] == _item("20").strip()
    svc.confirm_worn_replacement("Ring 1", edited)
    assert read_pob_xml(svc.current_build_xml()).slots["Ring 1"] == edited.strip()
    again = svc.evaluate_item_text(edited)
    assert (again.status, again.worn_conflict) == (CardStatus.WORN, None)
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(1,)]
    with pytest.raises(ValueError, match="Ring 9"):
        svc.confirm_worn_replacement("Ring 9", edited)


def test_copying_a_new_ring_is_judged_and_offers_both_rings(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    r = svc.evaluate_item_text(_item("01"))
    assert r.status is CardStatus.VERDICT
    assert r.candidate_slots == ("Ring 1", "Ring 2")


def test_without_a_build_nothing_is_worn(svc):
    r = svc.evaluate_item_text(_item("01"))
    assert r.status != CardStatus.WORN and r.worn_slot is None


# -- step 2.9: guide from a PoB code, the engine and the decision table ---------------------


GUIDE_XML = (POB / "guide_two_sets.xml").read_text(encoding="utf-8")


def test_a_pasted_guide_is_stored_and_survives_a_restart(svc, env):
    ref = svc.paste_pob_code(encode_pob_code(GUIDE_XML), role="guide")
    assert ref.source == "code"
    assert svc.live_state().gear is None  # the guide is not My build
    assert _rows(env["db_path"], "SELECT role FROM snapshots") == [("guide",)]
    again = Services(**env)
    try:
        assert again._pasted_guide is not None
        assert [s.label for s in again._pasted_guide.stages] == ["Act 1-3", "Endgame"]
    finally:
        again.close()


def test_a_chosen_pasted_guide_wins_and_clearing_it_returns_to_the_build_file(svc):
    svc.paste_pob_code(encode_pob_code(GUIDE_XML), role="guide")
    fam, stage = svc._current_family_stage(svc.live_state())
    assert fam is svc._pasted_guide and stage.label in ("Act 1-3", "Endgame")
    svc.set_pair_guide(svc.pair_state().pair.id, None)
    fam, _stage = svc._current_family_stage(svc.live_state())
    assert fam.author != "" or fam.stages[0].label.startswith("ACT")  # TestLich's .build


def test_a_guide_code_without_item_sets_is_refused(svc):
    xml = GUIDE_XML.replace("<Items ", "<Nope ").replace("</Items>", "</Nope>")
    with pytest.raises(PobCodeError):
        svc.paste_pob_code(encode_pob_code(xml), role="guide")


def _refused(v):
    """The refusal code of a Can't tell that holds no number at all."""
    assert v.answer.outcome is Outcome.CANT_TELL and v.answer.certainty is None
    assert (v.dps_pct, v.ehp_pct, v.life, v.method.value) == (None, None, None, "rough")
    return v.answer.findings[0].code


def test_check_item_without_a_build_cant_tell_and_says_why(svc):
    fast = svc.evaluate_item_text(_item("20"))
    card = svc.check_item(_item("20"), fast)
    v = card.verdict
    assert _refused(v) == "no_build"
    assert v.kind is VerdictKind.UNKNOWN and v.reason.startswith("No gear known yet.")
    assert svc.last_card() is card
    assert svc.recent_cards()[0].verdict == v  # the fast card's row got the answer


def test_check_item_without_the_engine_cant_tell_and_says_why(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    fast = svc.evaluate_item_text(_item("01"))
    v = svc.check_item(_item("01"), fast).verdict
    assert _refused(v) == "no_engine"
    assert v.reason.startswith("Path of Building isn't installed")


def test_check_item_leaves_other_cards_alone(svc):
    worn = svc.evaluate_item_text(_item("20"))
    assert svc.check_item(_item("20"), worn) is not None
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    card = svc.evaluate_item_text(_item("20"))
    assert card.status is CardStatus.WORN and svc.check_item(_item("20"), card) is card
    assert card.lines == ("You're wearing this in Ring 1.",)


def test_a_slow_pob_check_does_not_block_the_services_lock(svc):
    """check_item runs off the UI thread and must not hold the services lock while PoB works."""
    svc.paste_pob_code(encode_pob_code(JANE))
    entered, release = threading.Event(), threading.Event()

    class SlowClient:
        def load(self, xml):
            entered.set()
            release.wait(10)
            raise EngineError("PoB worker timed out", "timeout")

        def close(self):
            release.set()

    svc._client = SlowClient()
    fast = svc.evaluate_item_text(_item("01"))
    out = {}
    worker = threading.Thread(target=lambda: out.update(card=svc.check_item(_item("01"), fast)))
    worker.start()
    assert entered.wait(10)
    started = time.monotonic()
    svc.live_state()
    svc.tick()
    svc.get_setting("card.trigger")
    assert time.monotonic() - started < 1  # the UI thread's calls were not queued behind PoB
    release.set()
    worker.join(10)
    assert _refused(out["card"].verdict) == "timeout"


def test_a_failed_load_is_retried_not_remembered(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    calls = []

    class Flaky:
        def load(self, xml):
            calls.append(1)
            raise EngineError("PoB worker is restarting; retry in 1s")

        def close(self):
            pass

    svc._client = Flaky()
    fast = svc.evaluate_item_text(_item("01"))
    svc.check_item(_item("01"), fast)
    svc.check_item(_item("01"), fast)
    assert len(calls) == 2


@pytest.mark.pob
def test_check_item_with_the_real_engine_gives_pob_numbers(env):
    from poecoach.engine.manager import EngineManager

    status = EngineManager().status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    s = Services(**{**env, "engine_root": None})
    try:
        s.create_pair("TestLich", activate=True)
        s.paste_pob_code(encode_pob_code(JANE))
        fast = s.evaluate_item_text(_item("01"))
        assert fast.status is CardStatus.VERDICT
        card = s.check_item(_item("01"), fast)
        v = card.verdict
        assert v is not None and v.method.value == "pob" and v.engine_version
        assert v.slot in ("Ring 1", "Ring 2")
        assert v.dps_pct is not None and v.ehp_pct is not None
        assert (v.dps_pct, v.ehp_pct) != (0, 0) or v.life  # a real swap moved something
        assert v.answer.outcome is not Outcome.CANT_TELL and v.answer.slot == v.slot
        assert v.answer.checks_done and v.main_skill
        from poecoach.calc.compare import compare

        assert s._client is not None
        both = compare(s._client, _item("01"), ("Ring 1", "Ring 2"))
        assert len(both) == 2
        (picked,) = [d for d in both if d.slot == v.slot]
        assert (v.dps_pct, v.ehp_pct) == (round(picked.dps_pct, 1), round(picked.ehp_pct, 1))
    finally:
        s.close()


def _eval_reply():
    elements = ("Fire", "Cold", "Lightning", "Chaos")
    side = {"dps": 100.0, "TotalEHP": 1000.0, "Life": 50, "EnergyShield": 0}
    for e in elements:
        side[f"{e}Resist"] = 75
        side[f"Missing{e}Resist"] = 0
    after = {**side, "dps": 110.0, "TotalEHP": 1050.0}
    return {
        "before": side,
        "after": after,
        "delta": {"dps": 10.0, "TotalEHP": 50.0, "Life": 0, "EnergyShield": 0},
    }


class _CountingClient:
    skills = jane_skills

    def __init__(self):
        self.loads = 0
        self.closed = False

    def load(self, xml):
        self.loads += 1
        return {}

    def eval_item(self, slot, text):
        return _eval_reply()

    def close(self):
        self.closed = True


def _checked(svc, n="01"):
    return svc.check_item(_item(n), svc.evaluate_item_text(_item(n)))


def _guide_says(monkeypatch, place):
    """`place(slots, name)` -> the guide's status of every unique the service looks up."""

    def fake(fam, stage, slots, name, level):
        return GuideRef(place(slots, name), slots[0], name, stage.label), False

    monkeypatch.setattr(services_module, "guide_place", fake)


@pytest.mark.parametrize("status", ["now", "not_listed"])
def test_a_rare_never_takes_a_worn_guide_picks_place_silently(svc, monkeypatch, status):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    svc.mark_equipped("Ring 2", _item("20").replace("Death Rush", "Thief's Torment"))
    svc._client = _CountingClient()  # +10% DPS, +5% EHP in either ring
    svc._live = dataclasses.replace(svc._live, level=90)  # no level gate in the way
    _guide_says(monkeypatch, lambda slots, name: status)
    v = _checked(svc).verdict
    assert (v.answer.outcome, v.slot, v.compared_to.slot) == (Outcome.BETTER, "Ring 1", "Ring 1")
    if status == "now":  # both rings hold one, so the guide's word leads
        assert (v.answer.lead, v.kind) == (Lead.GUIDE_KEEP, VerdictKind.SIDEGRADE)
        assert v.reason == "It would replace your guide pick Death Rush."
    else:
        assert (v.answer.lead, v.kind) == (Lead.BUILD, VerdictKind.UPGRADE)


def test_the_ring_that_holds_no_guide_pick_is_the_one_compared(svc, monkeypatch):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    svc._client = _CountingClient()
    svc._live = dataclasses.replace(svc._live, level=90)
    _guide_says(monkeypatch, lambda s, name: "now" if name == "Death Rush" else "not_listed")
    v = _checked(svc).verdict
    assert (v.slot, v.answer.lead) == ("Ring 2", Lead.BUILD)


def test_an_answer_does_not_need_a_guide(svc, env):
    """No guide, or none for this level: PoB still says better or worse."""
    env["config_ini"].write_text("[UI]\nactive_builds=[]\n", encoding="utf-8")
    svc.tick()
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    svc._live = dataclasses.replace(svc._live, level=90)
    v = _checked(svc).verdict
    assert (v.answer.outcome, v.stage_label, v.guide) == (Outcome.BETTER, None, None)


def test_a_new_level_ends_an_old_answer(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    card = _checked(svc)
    assert svc.last_card() is card
    svc._live = dataclasses.replace(svc._live, level=(svc._live.level or 1) + 1)
    assert svc.last_card() is None


def test_a_card_shown_again_is_the_last_card_again(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    first, second = _checked(svc), _checked(svc, "20")
    assert svc.last_card() is second
    assert svc.show_again(first) and svc.last_card() is first
    svc._live = dataclasses.replace(svc._live, level=(svc._live.level or 1) + 1)
    assert not svc.show_again(second) and svc.last_card() is None


@pytest.mark.parametrize("what", ["league", "prices off", "engine", "calibration"])
def test_a_card_ends_when_what_it_says_would_change(svc, monkeypatch, what):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    card = _checked(svc)
    svc.set_setting("ui.tab", 1)
    assert svc.last_card() is card  # not for just any setting
    if what == "league":
        svc.set_price_league("Standard")
    elif what == "prices off":
        svc.set_setting("prices.enabled", False)
    elif what == "engine":
        monkeypatch.setattr(svc, "_write_tree_layout", lambda: None)
        monkeypatch.setattr(svc, "_record_engine", lambda v: None)
        svc._engine_changed("v1", types.SimpleNamespace(active_version="v2"))
        assert svc.build_stats() is None  # PoB's old numbers for the build go too
    else:
        svc._stats = BuildStats()
        monkeypatch.setattr(svc, "refresh_build_stats", lambda: False)
        svc.calibrate({"life": 1})
    assert svc.last_card() is None and not svc.show_again(card)


def test_another_characters_check_is_named_and_never_sure(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    svc._live = dataclasses.replace(svc._live, level=90)
    svc._playing.current = "Someone"
    v = _checked(svc).verdict
    assert v.answer.outcome is Outcome.BETTER and v.answer.certainty is Certainty.LIKELY
    assert any("not the character you're playing" in w for w in v.warnings)


def test_the_build_is_loaded_once_for_repeated_checks(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = _CountingClient()
    assert _checked(svc).verdict.method.value == "pob"
    assert _checked(svc).verdict.method.value == "pob"
    assert client.loads == 1


def test_an_override_reloads_the_build(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = _CountingClient()
    _checked(svc)
    svc.mark_equipped("Ring 1", _item("20"))
    _checked(svc)
    assert client.loads == 2


def test_a_new_act_reloads_the_build(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = _CountingClient()
    svc._live = dataclasses.replace(svc._live, act=1)
    _checked(svc)
    svc._live = dataclasses.replace(svc._live, act=3)
    _checked(svc)
    assert client.loads == 2


def test_an_act_below_one_is_a_refusal_not_a_crash(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    svc._live = dataclasses.replace(svc._live, act=0)
    v = _checked(svc).verdict
    assert _refused(v) == "bad_build"


def test_the_check_stores_the_pob_numbers_in_the_fast_cards_row(svc, env):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    _checked(svc)
    rows = _rows(env["db_path"], "SELECT method, dps_pct, ehp_pct FROM evaluations")
    assert [tuple(r) for r in rows] == [("pob", pytest.approx(10.0), pytest.approx(5.0))]


def test_close_during_a_check_returns_without_touching_the_database(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    entered, release = threading.Event(), threading.Event()

    class Blocking(_CountingClient):
        def load(self, xml):
            entered.set()
            release.wait(10)
            raise EngineError("PoB worker was stopped")

        def close(self):
            release.set()

    svc._client = Blocking()
    fast = svc.evaluate_item_text(_item("01"))
    out = {}

    def run():
        try:
            out["card"] = svc.check_item(_item("01"), fast)
        except Exception as e:  # noqa: BLE001 - the test reports whatever escaped
            out["error"] = e

    worker = threading.Thread(target=run)
    worker.start()
    assert entered.wait(10)
    svc.close()
    worker.join(10)
    assert "error" not in out and out["card"] is fast


def test_a_client_created_while_closing_is_closed_not_leaked(svc, monkeypatch):
    svc.paste_pob_code(encode_pob_code(JANE))
    made = _CountingClient()

    def from_manager(manager, **kwargs):
        svc._closed = True  # close() ran while the worker was starting
        return made

    monkeypatch.setattr(svc._engine, "status", lambda: types.SimpleNamespace(state="ready"))
    monkeypatch.setattr("poecoach.core.services.EngineClient.from_manager", from_manager)
    fast = svc.evaluate_item_text(_item("01"))
    assert svc.check_item(_item("01"), fast) is fast
    assert made.closed and made.loads == 0


def test_close_between_the_pob_phase_and_the_final_lock_does_not_raise(svc, monkeypatch):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    # engine.status() runs right after the PoB phase, before the final lock: close() lands there.
    monkeypatch.setattr(
        svc._engine,
        "status",
        lambda: svc.close() or types.SimpleNamespace(state="ready", active_version="1"),
    )
    fast = svc.evaluate_item_text(_item("01"))
    assert svc.check_item(_item("01"), fast) is fast


def test_my_build_folder_is_the_folder_sync_reads(svc, env):
    assert svc.my_build_folder() == env["pob_builds"]
    assert svc.sync_my_build() == "none"  # an empty folder: nothing to read


# -- saved pairs: the app follows the chosen one only ---------------------------------------


READINGS = {"life": 1000, "es": 200, "mana": 300, "spirit": 100, "fire": 60}


def _two_own(env) -> None:
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/ACT 2 - [1.0] Fake '
        'Guide League.build"},{"character":"Other","path":"file:C:/x/a.build"}]\n',
        encoding="utf-8",
    )
    # TestLich's own line, so the zone shown now is known to be theirs
    _append(env["client_log"], f"{LINE}: TestLich (Lich) is now level 22")


def _other_plays(env) -> None:
    _append(
        env["client_log"],
        f"{LINE}: Other (Mercenary) is now level 3",
        f'{LINE}Generating level 1 area "G1_1" with seed 1',
        f"{LINE}: Other has been slain.",
    )


def _chosen(s) -> tuple:
    quests = [(q.key, q.value, q.source) for q in s.quest_rewards()]
    return s.live_state(), s.current_build_xml(), s.pair_state().pair.id, quests


def test_another_own_character_levelling_changes_nothing_for_the_chosen_pair(env):
    _two_own(env)
    s = Services(**env)
    s.create_pair("TestLich", build=SourceChoice("code", code=encode_pob_code(JANE)), activate=True)
    s.tick()
    before = _chosen(s)
    _other_plays(env)
    s.tick()
    assert _chosen(s) == before
    state = s.pair_state()
    assert (state.status, state.playing, state.playing_pair_ids) == ("other_character", "Other", ())
    s.close()
    again = Services(**env)
    try:
        assert _chosen(again) == before
        assert again.pair_state().status == "other_character"
    finally:
        again.close()


def test_every_game_write_is_refused_without_a_pair_or_on_another_character(env):
    _two_own(env)
    s = Services(**env)
    try:
        for code, message in [("no_pair", "Choose a pair"), ("other_character", "another")]:
            if code == "other_character":
                s.create_pair("TestLich", activate=True)
                _other_plays(env)
                s.tick()
            r = s.capture_item(_item("13"), slot="Helmet")
            assert (r.ok, r.reason_code) == (False, code)
            assert s.capture_begin() is None and s.get_setting("capture.active") is False
            for write in (s.mark_equipped, s.confirm_worn_replacement):
                with pytest.raises(PairError, match=message):
                    write("Helmet", _item("13"))
            with pytest.raises(EngineError, match=message):
                s.calibrate(READINGS)
            assert s.evaluate_item_text(_item("01")).status is not None
            assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(0,)]
        s.set_quest("questAct 1ClearfellBeira", "done")
        assert s.confirm_playing().status == "ok"
        s.mark_equipped("Helmet", _item("13"))
        _other_plays(env)  # the log names Other again
        _append(env["client_log"], f"{LINE}: Other (Mercenary) is now level 4")
        s.tick()
        assert s.pair_state().status == "other_character"
        with pytest.raises(PairError, match="another"):
            s.nothing_worn("Helmet")
        assert _rows(env["db_path"], "SELECT slot FROM captured_gear") == [("Helmet",)]
    finally:
        s.close()


def test_two_pairs_of_one_character_never_touch_each_others_captures(svc):
    first = svc.pair_state().pair
    svc.mark_equipped("Helmet", _item("13"))
    second = svc.create_pair(
        "TestLich", build=SourceChoice("code", code=encode_pob_code(JANE)), activate=True
    )
    assert second.name == "TestLich 2"
    assert {v.slot: v.source for v in svc.character_slots()}["Helmet"] == "pob"  # hidden
    svc.mark_equipped("Helmet", _item("13"))
    assert {v.slot: v.source for v in svc.character_slots()}["Helmet"] == "captured"
    svc.activate_pair(first.id)
    assert {v.slot: v.source for v in svc.character_slots()}["Helmet"] == "captured"
    svc.set_pair_build(second.id, None)
    svc.activate_pair(second.id)
    assert {v.slot: v.source for v in svc.character_slots()}["Helmet"] == "captured"


def test_a_pair_with_no_pob_build_still_has_gear_slots_guide_and_panel(svc):
    assert svc.pair_state().pair.build is None
    assert svc.capture_item(_item("13"), slot="Helmet").ok
    assert {v.slot: v.source for v in svc.character_slots()}["Helmet"] == "captured"
    assert svc.guide_view() is not None
    svc.refresh_page_data()
    assert svc.page_data().panel.stage


@pytest.mark.parametrize("during", ["check", "refresh", "calibrate"])
def test_switching_pairs_during_engine_work_stores_nothing(svc, env, during):
    first = svc.pair_state().pair
    other = svc.create_pair("TestLich")
    svc.paste_pob_code(encode_pob_code(JANE))

    def load(client, xml):
        svc.activate_pair(other.id)
        return {}, True

    def check(*args):
        svc.activate_pair(other.id)
        raise EngineError("stopped")

    fast = svc.evaluate_item_text(_item("01"))
    svc._client = types.SimpleNamespace(close=lambda: None, skills=jane_skills)
    svc._ensure_loaded = load
    if during == "check":
        svc._run_pob = check
        assert svc.check_item(_item("01"), fast) == fast
        assert svc.last_card() is None
    elif during == "refresh":
        assert svc.refresh_build_stats() is False
    else:
        with pytest.raises(EngineError, match="switched characters"):
            svc.calibrate(READINGS)
    assert svc.build_stats() is None and svc.build_stats_error() is None
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM calibrations") == [(0,)]
    svc.activate_pair(first.id)
    assert svc.build_stats() is None


def test_a_card_made_for_another_pair_is_returned_unchecked(svc):
    fast = svc.evaluate_item_text(_item("01"))
    svc.create_pair("TestLich", activate=True)
    assert svc.check_item(_item("01"), fast) is fast and svc.last_card() is None


def test_switching_and_the_page_do_not_wait_for_the_engine(svc):
    other = svc.create_pair("TestLich")
    done = []

    def work():
        svc.activate_pair(other.id)
        svc.refresh_page_data()
        done.append(True)

    with svc._engine_lock:
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(5)
    assert done


def test_pair_state_reads_no_files(svc, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("file IO")

    monkeypatch.setattr("poecoach.core.pairs.save_mtime", boom)
    assert svc.pair_state().status == "ok"


def test_deleting_the_active_pair_and_adding_it_again_brings_gear_and_quests_back(svc):
    beira = "questAct 1ClearfellBeira"
    svc.mark_equipped("Helmet", _item("13"))
    svc.set_quest(beira, "not_done")
    state = svc.delete_pair(svc.pair_state().pair.id)
    assert (state.status, svc.live_state().character) == ("none_saved", None)
    svc.create_pair("TestLich", activate=True)
    assert set(svc._captured()) == {"Helmet"}
    assert next(q for q in svc.quest_rewards() if q.key == beira).value == "not_done"


def test_the_save_state_follows_tick_for_changed_and_missing(svc, env):
    path = _save(env["pob_builds"], "a.xml", JANE)
    _save_pair(svc, path)
    assert svc.pair_state().pair.build.state == "ok"
    _save(env["pob_builds"], "a.xml", TITAN, age=-30)
    assert svc.tick() is True and svc.pair_state().pair.build.state == "changed"
    path.unlink()
    assert svc.tick() is True and svc.pair_state().pair.build.state == "missing"
    assert svc.sync_my_build() == "none"
    assert svc.live_state().gear.name == "a"  # the last import stays


def test_syncing_another_pair_does_not_activate_it(svc, env):
    active = svc.pair_state().pair.id
    path = _save(env["pob_builds"], "a.xml", JANE)
    other = svc.create_pair("TestLich", build=SourceChoice("save", path=path))
    _save(env["pob_builds"], "a.xml", TITAN, age=-30)
    assert svc.sync_my_build(other.id) == "updated"
    assert svc.pair_state().pair.id == active and svc.live_state().gear is None


def test_saving_both_sources_is_all_or_nothing(svc, env):
    pair = svc.pair_state().pair
    code = SourceChoice("code", code=encode_pob_code(JANE))
    with pytest.raises(PobCodeError):
        svc.set_pair_sources(pair.id, code, SourceChoice("code", code="junk"))
    with pytest.raises(PairError, match="save file"):
        svc.create_pair("New", build=SourceChoice("save", path=env["pob_builds"] / "no.xml"))
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM snapshots") == [(0,)]
    assert len(svc.list_pairs()) == 1 and svc.list_pairs()[0].build is None
    saved = svc.set_pair_sources(
        pair.id, code, SourceChoice("code", code=encode_pob_code(GUIDE_XML))
    )
    assert saved.build.kind == saved.guide.kind == "code"


def test_stored_codes_are_named_from_the_build(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    assert svc.pair_state().pair.build.label == "Lich Soul Extraction"
    assert [s.label for s in svc.list_build_sources() if s.kind == "code"] == [
        "Lich Soul Extraction"
    ]
    items = '<Items activeItemSet="1"><ItemSet id="1" title="Bossing"/></Items>'
    bare = f"<PathOfBuilding2>{items}</PathOfBuilding2>"
    assert services_module._code_label(bare) == "Bossing"
    assert services_module._code_label("<PathOfBuilding2/>") == "Pasted code"


def test_guide_files_are_named_by_guide_and_stage(svc):
    source = next(s for s in svc.list_guide_sources() if s.path.name.startswith("ACT 2"))
    pair = svc.set_pair_guide(svc.pair_state().pair.id, SourceChoice("planner", path=source.path))
    assert pair.guide.label == source.label and source.label.endswith("ACT 2")
    source.path.unlink()
    svc.tick()
    assert svc.pair_state().pair.guide.state == "missing" and svc.guide_view() is None


def test_an_upgraded_database_starts_with_no_pair_and_offers_what_it_had(tmp_path, monkeypatch):
    from poecoach.storage import db

    migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: migrations[:6])
    conn = db.open(tmp_path / "coach.db")
    assert db.migrate(conn) == 6
    monkeypatch.setattr(db, "_migrations", lambda: migrations)
    for i, name in enumerate(["A", "B", "C", "D", "E"]):
        conn.execute("INSERT INTO characters (name, own) VALUES (?, ?)", (name, int(i < 3)))
    for level in (50, 45, 75):
        conn.execute(
            "INSERT INTO snapshots (source, taken_at, xml, role, sha256, level) "
            "VALUES ('code', ?, ?, 'mine', ?, ?)",
            (f"2026-01-{level}", JANE, str(level), level),
        )
    conn.close()
    s = Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=tmp_path / "Client.txt",
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        pob_builds=tmp_path / "pob",
    )
    try:
        assert s.pair_state().status == "none_saved"
        assert len(s.detected_characters()) == 5
        assert [c.level for c in s.list_build_sources()] == [75, 45, 50]
    finally:
        s.close()


def _second_process_reads(env) -> None:
    Services(**env).close()  # what `poecoach status` does while the app is open


def test_a_second_process_reading_a_line_first_hides_nothing(env):
    _two_own(env)
    s = Services(**env)
    try:
        s.create_pair("TestLich", activate=True)
        s.tick()
        _other_plays(env)
        _second_process_reads(env)
        assert s.tick()
        state = s.pair_state()
        assert (state.status, state.playing) == ("other_character", "Other")
        assert s.capture_item(_item("13"), slot="Helmet").reason_code == "other_character"
        assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(0,)]
    finally:
        s.close()


def test_lines_are_counted_once_however_often_this_process_reads_them(env):
    s = Services(**env)
    try:
        s.create_pair("TestLich", activate=True)
        s.tick()
        start = s._tailer.offset
        _append(
            env["client_log"],
            f"{LINE}: TestLich (Lich) is now level 22",
            f"{LINE}: You have received 2 Passive Skill Points.",
            f"{LINE}: TestLich has been slain.",
        )
        _second_process_reads(env)
        points = s._replay._chars["TestLich"].points
        s.tick()
        assert s.live_state().deaths_session == 1
        assert s._replay._chars["TestLich"].points == points + 2
        for offset in (start, 0):  # a truncated file is read again, old lines included
            s._tailer.offset = offset
            s.tick()
            assert s.live_state().deaths_session == 1
            assert s._replay._chars["TestLich"].points == points + 2
    finally:
        s.close()


def test_a_line_already_folded_by_a_rebuild_is_not_fed_again(env):
    s = Services(**env)
    try:
        s.tick()
        _append(
            env["client_log"],
            f"{LINE}: TestLich (Lich) is now level 22",
            f"{LINE}: You have received 2 Passive Skill Points.",
            f"{LINE}: TestLich has been slain.",
        )
        _second_process_reads(env)
        s.create_pair("Typed", activate=True)  # a new own name rebuilds from the database
        points = s._replay._chars["TestLich"].points
        s.activate_pair(s.create_pair("TestLich").id)
        s.tick()
        assert s._replay._chars["TestLich"].points == points
        assert s.live_state().deaths_session == 1
    finally:
        s.close()


@pytest.mark.parametrize("pair_gen_of", ["mark_equipped", "confirm_worn_replacement"])
def test_a_card_made_for_another_pair_writes_nothing(env, pair_gen_of):
    s = Services(**env)
    try:
        first = s.create_pair("TestLich", activate=True)
        card = s.evaluate_item_text(_item("13"))
        s.create_pair("Typed", activate=True)
        write = getattr(s, pair_gen_of)
        with pytest.raises(PairError, match="Card was for another pair"):
            write("Helmet", _item("13"), card.pair_gen)
        assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(0,)]
        s.activate_pair(first.id)  # back again is still a later selection
        with pytest.raises(PairError, match="another pair"):
            write("Helmet", _item("13"), pair_gen=card.pair_gen)
        write("Helmet", _item("13"), s.evaluate_item_text(_item("13")).pair_gen)
        assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(1,)]
    finally:
        s.close()


def test_confirming_the_character_survives_a_restart_after_own_chat(env):
    _two_own(env)
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    _other_plays(env)
    s.tick()
    assert s.confirm_playing().status == "ok"
    _append(env["client_log"], f"{LINE}#TestLich: hi")
    s.tick()
    s.close()
    again = Services(**env)
    try:
        assert again.pair_state().status == "ok"
    finally:
        again.close()


def test_chat_from_the_last_signalled_character_still_counts_after_a_confirm(env):
    _two_own(env)
    s = Services(**env)
    try:
        s.create_pair("TestLich", activate=True)
        _other_plays(env)
        s.tick()
        s.confirm_playing()
        _append(env["client_log"], f"{LINE}#Other: back")
        s.tick()
        assert s.pair_state().status == "other_character"
    finally:
        s.close()


def test_set_quest_publishes_the_live_state_under_the_lock(svc, monkeypatch):
    held, compute = [], svc._compute_live

    def spy():
        held.append(svc._lock._is_owned())
        return compute()

    monkeypatch.setattr(svc, "_compute_live", spy)
    svc.set_quest("questAct 1ClearfellBeira", "done")
    assert held == [True]


def test_planner_files_are_read_outside_the_lock(svc, env, monkeypatch):
    held = []

    def spy(name):
        real = getattr(services_module, name)

        def wrapper(*args):
            held.append((name, svc._lock._is_owned()))
            return real(*args)

        monkeypatch.setattr(services_module, name, wrapper)

    spy("scan_folder")
    spy("save_mtime")
    build = next(env["buildplanner"].glob("*.build"))

    def touch() -> None:
        later = time.time_ns() + 10**9 * (len(held) + 1)
        os.utime(build, ns=(later, later))

    touch()
    assert svc.list_guide_sources()
    touch()
    svc.create_pair("TestLich", guide=SourceChoice("planner", path=build))
    touch()
    svc.tick()
    assert {name for name, _ in held} == {"scan_folder", "save_mtime"}
    assert [name for name, owned in held if owned] == []


def test_a_guide_scan_that_raced_a_pair_switch_is_dropped(svc, env, monkeypatch):
    other = svc.create_pair("Typed")
    before, scan = svc._families, services_module.scan_folder

    def switch_meanwhile(folder):
        out = scan(folder)
        svc.activate_pair(other.id)
        return out

    monkeypatch.setattr(services_module, "scan_folder", switch_meanwhile)
    next(env["buildplanner"].glob("*.build")).unlink()
    svc.tick()
    assert svc._families is before
    monkeypatch.setattr(services_module, "scan_folder", scan)
    svc.tick()  # the next one reads it again
    assert svc._families != before


def test_the_verdict_basis_moves_with_every_worn_gear_and_quest_write(svc):
    ring = _item("01")
    svc.evaluate_item_text(ring)
    seen = [svc.verdict_basis]
    for write in (
        lambda: svc.mark_equipped("Ring 1", ring),
        lambda: svc.confirm_worn_replacement("Ring 1", ring),
        lambda: svc.clear_captured("Ring 1"),
        lambda: svc.capture_item(_item("13"), slot="Helmet"),
        lambda: svc.set_quest(svc.quest_rewards()[0].key, "done"),
    ):
        write()
        assert svc.verdict_basis not in seen
        seen.append(svc.verdict_basis)


class _SetClient(_CountingClient):
    """The worker says which weapon set the main skill uses, and what a swap empties."""

    def __init__(self, weapon_set, **reply):
        super().__init__()
        self.weapon_set, self.reply, self.slots = weapon_set, reply, []

    def load(self, xml):
        self.loads += 1
        return {"weapon_set": self.weapon_set} if self.weapon_set else {}

    def eval_item(self, slot, text):
        self.slots.append(slot)
        return _eval_reply() | self.reply


def test_weapons_are_compared_and_saved_in_the_main_skills_weapon_set(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = _SetClient(2)
    card = _checked(svc, "08")  # a staff
    assert client.slots == ["Weapon 1 Swap"]
    assert card.verdict.slot == "Weapon 1 Swap"
    assert card.candidate_slots == ("Weapon 1 Swap",)  # what the card's buttons save to


def test_an_unknown_weapon_set_is_not_checked(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = _SetClient(None)
    v = _checked(svc, "08").verdict
    assert client.slots == [] and _refused(v) == "weapon_set"


def test_a_guide_pick_in_the_emptied_off_hand_is_said(svc, monkeypatch):
    svc.paste_pob_code(encode_pob_code(JANE))  # wears Threaded Light in Weapon 2
    svc._client = _SetClient(1, emptied=["Weapon 2"])
    svc._live = dataclasses.replace(svc._live, level=90)
    _guide_says(monkeypatch, lambda s, name: "now" if name == "Threaded Light" else "not_listed")
    v = _checked(svc, "08").verdict
    assert v.answer.replaces_guide == "Threaded Light"
    assert v.reason == "It would replace your guide pick Threaded Light."
    assert "Your Weapon 2 comes off." in v.warnings
