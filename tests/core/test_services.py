import dataclasses
import os
import shutil
import sqlite3
import threading
import time
import types
from pathlib import Path

import pytest

from poecoach.calc.engine import EngineError
from poecoach.core.models import EngineState, EngineStatus, LiveState, VerdictKind
from poecoach.core.services import CardResult, CardStatus, Services
from poecoach.ingest.pobcode import PobCodeError, encode_pob_code
from poecoach.ingest.pobxml import read_pob_xml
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


def test_tick_picks_up_the_newest_save_on_the_second_tick(svc, env):
    _save(env["pob_builds"], "old.xml", TITAN, age=100)
    _save(env["pob_builds"], "new.xml", JANE, age=1)
    assert svc.live_state().gear is None
    svc.tick()
    assert svc.live_state().gear is None  # settling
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
    _save(env["pob_builds"], "a.xml", JANE)
    _settle(svc)
    _save(env["pob_builds"], "a.xml", JANE, age=-30)  # touched, not changed
    _settle(svc)
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM snapshots") == [(1,)]


def test_a_newer_save_clears_overrides_and_changes_the_build(svc, env):
    _save(env["pob_builds"], "a.xml", JANE, age=100)
    _settle(svc)
    svc.mark_equipped("Ring 1", _item("01"))
    assert _item("01").strip() in svc.current_build_xml()
    _save(env["pob_builds"], "b.xml", TITAN)
    _settle(svc)
    assert svc.live_state().gear.name == "b"
    assert _rows(env["db_path"], "SELECT COUNT(*) FROM captured_gear") == [(0,)]
    assert "Rune Loop" not in svc.current_build_xml()


def test_pinned_file_mode_ignores_a_newer_save(svc, env):
    pinned = _save(env["pob_builds"], "pin.xml", JANE, age=100)
    _save(env["pob_builds"], "newer.xml", TITAN, age=1)
    svc.set_setting("mybuild.mode", "file")
    svc.set_setting("mybuild.file", str(pinned))
    _settle(svc)
    assert svc.live_state().gear.name == "pin"
    assert svc.get_setting("mybuild.mode") == "file"


def test_my_build_settings_defaults(svc):
    assert svc.get_setting("mybuild.mode") == "newest"
    assert svc.get_setting("mybuild.file") is None
    assert svc.get_setting("mybuild.folder") is None


def test_folder_setting_overrides_discovery_and_saves_are_listed(svc, env, tmp_path):
    other = tmp_path / "Elsewhere"
    other.mkdir()
    _save(env["pob_builds"], "here.xml", JANE)
    older = _save(other, "there.xml", TITAN, age=10)
    newer = _save(other, "there2.xml", JANE, age=1)
    assert [p.name for p in svc.list_my_build_saves()] == ["here.xml"]
    svc.set_setting("mybuild.folder", str(other))
    assert svc.list_my_build_saves() == [newer, older]


def test_sync_reads_now_without_waiting_for_the_settle(svc, env):
    assert svc.sync_my_build() == "none"
    _save(env["pob_builds"], "a.xml", JANE)
    assert svc.sync_my_build() == "updated"
    assert svc.live_state().gear is None  # the next tick reports the change
    assert svc.tick() is True and svc.live_state().gear.name == "a"
    assert svc.sync_my_build() == "unchanged"


def test_my_build_survives_a_restart(env):
    s = Services(**env)
    _save(env["pob_builds"], "a.xml", JANE)
    s.sync_my_build()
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


def test_a_pasted_code_stays_until_a_newer_save_appears(svc, env):
    _save(env["pob_builds"], "old.xml", TITAN, age=3600)
    svc.paste_pob_code(encode_pob_code(JANE))
    _settle(svc)
    assert svc.live_state().gear.source == "code"
    _save(env["pob_builds"], "fresh.xml", TITAN, age=-60)
    _settle(svc)
    assert svc.live_state().gear.name == "fresh"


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
    assert r.status in (CardStatus.VERDICT, CardStatus.NO_GUIDE)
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


def test_the_build_file_wins_over_a_pasted_guide_unless_pinned(svc):
    svc.paste_pob_code(encode_pob_code(GUIDE_XML), role="guide")
    live = svc.live_state()
    fam, _stage = svc._current_family_stage(live)
    assert fam is not svc._pasted_guide  # TestLich has an ACT .build guide
    svc.set_setting("guide.pinned", True)
    fam, stage = svc._current_family_stage(live)
    assert fam is svc._pasted_guide and stage.label in ("Act 1-3", "Endgame")


def test_a_guide_code_without_item_sets_is_refused(svc):
    xml = GUIDE_XML.replace("<Items ", "<Nope ").replace("</Items>", "</Nope>")
    with pytest.raises(PobCodeError):
        svc.paste_pob_code(encode_pob_code(xml), role="guide")


def test_check_item_without_a_build_is_rough_with_a_reason(svc):
    fast = svc.evaluate_item_text(_item("20"))
    card = svc.check_item(_item("20"), fast)
    v = card.verdict
    assert v is not None and v.method.value == "rough" and "Rough" in v.chips
    assert v.warnings[-1].startswith("PoB check unavailable: no gear synced yet.")
    assert svc.last_card() is card


def test_check_item_without_the_engine_is_rough_with_a_reason(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.mark_equipped("Ring 1", _item("20"))
    fast = svc.evaluate_item_text(_item("01"))
    v = svc.check_item(_item("01"), fast).verdict
    assert v is not None and v.method.value == "rough"
    assert "PoB check unavailable: Path of Building isn't installed" in v.warnings[-1]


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
            raise EngineError("PoB worker timed out")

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
    assert out["card"].verdict.warnings[-1] == "PoB check unavailable: PoB worker timed out"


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
        s.paste_pob_code(encode_pob_code(JANE))
        fast = s.evaluate_item_text(_item("01"))
        assert fast.status is CardStatus.VERDICT
        card = s.check_item(_item("01"), fast)
        v = card.verdict
        assert v is not None and v.method.value == "pob" and v.engine_version
        assert v.slot in ("Ring 1", "Ring 2")
        assert v.dps_pct is not None and v.ehp_pct is not None
        assert v.lines[1].startswith("DPS ")
        assert (v.dps_pct, v.ehp_pct) != (0, 0) or v.life  # a real swap moved something
        from poecoach.calc.compare import best, compare

        assert s._client is not None
        both = compare(s._client, _item("01"), ("Ring 1", "Ring 2"))
        assert len(both) == 2
        assert v.slot == best(both).slot  # type: ignore[union-attr]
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


def test_an_act_below_one_is_an_unavailable_check_not_a_crash(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = _CountingClient()
    svc._live = dataclasses.replace(svc._live, act=0)
    v = _checked(svc).verdict
    assert v.method.value == "rough" and "act must be 1 or more" in v.warnings[-1]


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
