"""Regressions from the data-layer review: maps, guide rows, refreshes, reused names, a cleared
log, pair guards and the clock change."""

import json
import shutil
import threading
import types
from pathlib import Path

import pytest

from poecoach.calc.engine import EngineError
from poecoach.core import ownstore
from poecoach.core.services import CardStatus, PairError, Services

FIX = Path(__file__).parents[1] / "fixtures"
TS = "2026/01/02 11:00:00"


def _item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    builds = [
        {"character": n, "path": "file:C:/x/BuildPlanner/ACT 2 - [1.0] Fake Guide League.build"}
        for n in ("TestLich", "Other")
    ]
    (tmp_path / "Config.ini").write_text(
        f"[UI]\nactive_builds={json.dumps(builds)}\n", encoding="utf-8"
    )
    shutil.copytree(FIX / "build", tmp_path / "BuildPlanner")
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": tmp_path / "Config.ini",
        "buildplanner": tmp_path / "BuildPlanner",
        "engine_root": tmp_path / "engine" / "pob",
        "pob_builds": tmp_path / "PobBuilds",
    }


def _services(env) -> Services:
    s = Services(**env)
    s._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version="v1", state="ready"),
        root=env["engine_root"],
    )
    return s


@pytest.fixture
def svc(env):
    s = _services(env)
    s.create_pair("TestLich", activate=True)
    yield s
    s.close()


def _log(env, *messages: str, ts: str = TS) -> None:
    with env["client_log"].open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{ts} 9000 3ef23181 [INFO Client 111] {m}\n" for m in messages)


def _level(env, level: int, ts: str = TS, cls: str = "Witch") -> None:
    _log(env, f": TestLich ({cls}) is now level {level}", ts=ts)


def _zone(env, area: str, ts: str = TS) -> None:
    _log(env, f'Generating level 10 area "{area}" with seed 1', "[SCENE] Set Source [x]", ts=ts)


def _key(svc) -> str:
    return next(q.key for q in svc.quest_rewards() if q.kind == "stat")


def _value(rows, key: str) -> str:
    return next(q.value for q in rows if q.key == key)


def _quest_summary(svc) -> tuple[int, int, bool]:
    svc.tick()
    svc.refresh_page_data()
    page = svc.page_data()
    return (
        sum(q.reached for q in page.quests),
        sum(q.kind == "points" and q.value == "done" for q in page.quests),
        any(n.kind == "quests" for n in page.next_steps),
    )


# -- quest advice in maps ---------------------------------------------------------------


def test_quest_advice_stays_in_maps_their_hideout_and_after_a_restart(env, svc):
    _zone(env, "G4_1")
    _level(env, 50)
    reached, done, step = _quest_summary(svc)
    assert reached and done and step

    _zone(env, "MapAzmerianRanges")
    _level(env, 66)
    in_maps = _quest_summary(svc)
    assert in_maps[0] >= reached and in_maps[1] >= done and in_maps[2]
    assert svc.live_state().act is None  # the resist penalty still reads this as endgame

    _zone(env, "MapHideoutFelled")
    assert _quest_summary(svc) == in_maps

    svc.close()
    again = _services(env)
    assert _quest_summary(again) == in_maps
    again.close()


def test_an_unknown_zone_is_not_treated_as_endgame(env, svc):
    _zone(env, "Conquerors_1")
    _level(env, 20)
    assert _quest_summary(svc)[:2] == (0, 0)


# -- guide row by level -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("level", "asked"),
    [(10, "Cast Speed"), (20, "maximum Life"), (15, "maximum Life"), (50, None)],
)
def test_a_slot_is_judged_by_the_guide_row_of_its_level(env, svc, level, asked):
    path = next(env["buildplanner"].glob("ACT 2*"))
    data = json.loads(path.read_text(encoding="utf-8"))
    early = next(x for x in data["inventory_slots"] if x["inventory_id"] == "Weapon1")
    early["additional_text"] = "Fake Wand\n1. 9% increased Cast Speed"
    early["level_interval"] = [1, 14]
    data["inventory_slots"].append(
        dict(early, level_interval=[15, 40], additional_text="Fake Wand\n1. +999 to maximum Life")
    )
    path.write_text(json.dumps(data), encoding="utf-8")
    _zone(env, "G2_1")
    _level(env, level)
    svc.tick()
    svc.mark_equipped("Weapon 1", _item("06"))

    view = next(v for v in svc.character_slots() if v.slot == "Weapon 1")
    mods = " ".join(view.mods_hit + view.mods_missing)
    assert (asked in mods) if asked else mods == ""


# -- overlapping refreshes --------------------------------------------------------------


def test_an_older_refresh_cannot_overwrite_a_newer_one(svc, monkeypatch):
    key = _key(svc)
    read = svc.recent_cards
    newer: list[threading.Thread] = []

    def answer_meanwhile():
        if not newer:
            newer.append(
                threading.Thread(
                    target=lambda: (svc.set_quest(key, "not_done"), svc.refresh_page_data())
                )
            )
            newer[0].start()
            newer[0].join(0.5)  # it must wait for this one
        return read()

    monkeypatch.setattr(svc, "recent_cards", answer_meanwhile)
    svc.refresh_page_data()
    newer[0].join(5)
    assert not newer[0].is_alive()
    assert _value(svc.page_data().quests, key) == "not_done"


def test_close_is_prompt_while_one_refresh_runs_and_another_waits(svc, monkeypatch):
    read = svc.recent_cards
    inside, release = threading.Event(), threading.Event()

    def slow():
        inside.set()
        release.wait(5)
        return read()

    monkeypatch.setattr(svc, "recent_cards", slow)
    results: list[bool] = []
    jobs = [threading.Thread(target=lambda: results.append(svc.refresh_page_data()))]
    jobs.append(threading.Thread(target=jobs[0]._target))
    jobs[0].start()
    assert inside.wait(5)
    jobs[1].start()
    closer = threading.Thread(target=svc.close)
    closer.start()
    closer.join(2)
    assert not closer.is_alive()
    release.set()
    for job in jobs:
        job.join(5)
    assert results == [False, False]


# -- a reused character name ------------------------------------------------------------


def _stored(svc) -> tuple[list[tuple[str, str]], int]:
    quests = svc._db.execute("SELECT quest_key, source FROM quest_choices").fetchall()
    level = svc._db.execute("SELECT level FROM characters WHERE name = 'TestLich'").fetchone()[0]
    return [tuple(r) for r in quests], level


def test_a_reused_name_drops_the_old_auto_quests_and_level(env, svc):
    _zone(env, "G3_1")
    _level(env, 40)
    svc.tick()
    key = _key(svc)
    svc.set_quest(key, "not_done")
    svc.mark_equipped("Helmet", _item("13"))
    svc.quest_rewards()
    assert len(_stored(svc)[0]) > 1

    _zone(env, "G1_1", ts="2026/01/05 10:00:00")
    _level(env, 2, ts="2026/01/05 10:00:00", cls="Warrior")
    svc.tick()
    assert _stored(svc) == ([(key, "user")], 2)
    assert svc._db.execute("SELECT COUNT(*) FROM captured_gear").fetchone()[0] == 1  # kept


def test_an_older_log_read_later_is_not_a_reused_name(env, svc):
    _zone(env, "G3_1", ts="2026/03/01 10:00:00")
    _level(env, 40, ts="2026/03/01 10:00:00")
    svc.tick()
    svc.quest_rewards()
    before = _stored(svc)
    env["client_log"].write_text("", encoding="utf-8")
    _level(env, 12, ts="2026/01/01 10:00:00")
    _level(env, 13, ts="2026/01/01 10:05:00")
    svc.tick()
    assert _stored(svc) == before


# -- a remade character: ask before clearing --------------------------------------------

LATER = "2026/01/05 10:00:00"


def _check(svc, n: str) -> str:
    """Check an item; the name it has in the card history."""
    assert svc.evaluate_item_text(_item(n)).status is CardStatus.VERDICT
    return svc.recent_cards()[0].item_name


def _old_character(env, svc) -> str:
    _level(env, 40)
    svc.tick()
    svc.mark_equipped("Helmet", _item("13"))
    return _check(svc, "01")


def _remake(env, svc, level: int = 2, ts: str = LATER) -> None:
    _level(env, level, ts=ts, cls="Warrior")
    svc.tick()


def _kept(svc) -> tuple[set[str], list[str]]:
    """(captured slots, checked items) as the pages see them."""
    slots = {p.slot for p in svc.capture_plan() if p.state == "captured"}
    return slots, [c.item_name for c in svc.recent_cards()]


def _rows(svc) -> tuple[int, int]:
    return tuple(
        svc._db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("captured_gear", "evaluations")
    )


def test_a_remade_character_is_asked_about_and_nothing_goes_unanswered(env, svc):
    old = _old_character(env, svc)
    assert not svc.pair_state().remade
    _level(env, 2, ts=LATER, cls="Warrior")
    assert svc.tick()
    assert svc.pair_state().remade
    assert _kept(svc) == ({"Helmet"}, [old])


@pytest.mark.parametrize("clear", [True, False])
def test_the_answer_covers_only_what_predates_the_drop_and_survives_a_restart(env, svc, clear):
    old = _old_character(env, svc)
    _remake(env, svc)
    svc.mark_equipped("Boots", _item("13"))
    new = _check(svc, "02")
    assert new != old
    svc.tick()
    before = _rows(svc)

    svc.answer_remade(clear, pair_gen=svc.pair_gen)

    want = ({"Boots"}, [new]) if clear else ({"Helmet", "Boots"}, [new, old])
    assert not svc.pair_state().remade
    assert svc.tick()  # Character and Loot redraw
    assert _kept(svc) == want
    assert ("Helmet" in svc._worn_items()) is not clear
    svc.refresh_page_data()
    assert [c.item_name for c in svc.page_data().cards] == want[1]
    assert _rows(svc) == before  # hidden, not deleted
    svc.close()
    again = _services(env)
    try:
        assert not again.pair_state().remade
        assert _kept(again) == want
    finally:
        again.close()


@pytest.mark.parametrize("clear", [True, False])
def test_what_was_said_about_the_old_character_waits_for_the_answer(env, svc, clear):
    _level(env, 40)
    svc.tick()
    cid = svc._character_id()
    svc.nothing_worn("Belt")
    ownstore.save_attributes(svc._db, cid, {"int": 3}, 0)
    _remake(env, svc)
    assert svc.pair_state().remade  # also with nothing captured and nothing checked
    assert ownstore.empty_slots(svc._db, cid) == set()
    assert ownstore.attributes(svc._db, cid, 0) is None
    svc.answer_remade(clear)
    assert not svc.pair_state().remade
    assert ownstore.empty_slots(svc._db, cid) == (set() if clear else {"Belt"})
    assert ownstore.attributes(svc._db, cid, 0) == (
        None if clear else {"str": 0, "dex": 0, "int": 3}
    )


def test_an_unanswered_question_survives_a_restart(env, svc):
    _old_character(env, svc)
    _remake(env, svc)
    svc.close()
    again = _services(env)
    try:
        assert again.pair_state().remade
    finally:
        again.close()


def test_a_drop_read_at_start_is_asked_about(env, svc):
    _old_character(env, svc)
    svc.close()
    _level(env, 2, ts=LATER, cls="Warrior")
    again = _services(env)
    try:
        assert again.pair_state().remade
    finally:
        again.close()


def test_a_replaced_log_repeating_old_lines_does_not_ask(env, svc):
    _level(env, 2, ts="2026/01/02 09:00:00")
    _old_character(env, svc)
    lines = env["client_log"].read_text(encoding="utf-8")
    env["client_log"].write_text("", encoding="utf-8")
    svc.tick()
    env["client_log"].write_text(lines, encoding="utf-8", newline="\n")
    svc.tick()
    assert not svc.pair_state().remade


def test_an_older_log_does_not_ask(env, svc):
    _old_character(env, svc)
    env["client_log"].write_text("", encoding="utf-8")
    _level(env, 12, ts="2026/01/01 10:00:00")
    svc.tick()
    assert not svc.pair_state().remade


def test_nothing_to_clear_does_not_ask(env, svc):
    _level(env, 40)
    svc.tick()
    _remake(env, svc)
    assert not svc.pair_state().remade
    svc.mark_equipped("Helmet", _item("13"))  # the new character's
    svc.tick()
    assert not svc.pair_state().remade


def test_another_characters_question_waits_for_its_pair(env, svc):
    mine = svc.pair_state().pair.id
    _old_character(env, svc)
    other = svc.create_pair("Other", activate=True).id
    _remake(env, svc)
    assert not svc.pair_state().remade
    assert svc.activate_pair(mine).remade
    assert not svc.activate_pair(other).remade


def test_a_stale_answer_writes_nothing(env, svc):
    old = _old_character(env, svc)
    _remake(env, svc)
    with pytest.raises(PairError) as e:
        svc.answer_remade(True, pair_gen=svc.pair_gen - 1)
    assert e.value.code == "stale_card"
    svc.tick()
    assert svc.pair_state().remade
    assert _kept(svc) == ({"Helmet"}, [old])


def test_a_second_remake_asks_again(env, svc):
    _old_character(env, svc)
    _remake(env, svc)
    svc.answer_remade(False)
    _remake(env, svc, level=30, ts="2026/01/06 10:00:00")
    assert not svc.pair_state().remade  # a level up
    _remake(env, svc, ts="2026/01/07 10:00:00")
    assert svc.pair_state().remade
    svc.answer_remade(True)
    assert _kept(svc) == (set(), [])


@pytest.mark.parametrize("clear", [True, False])
def test_clearing_forgets_the_last_card_even_one_made_after_the_remake(env, svc, clear):
    _old_character(env, svc)
    _remake(env, svc)
    _check(svc, "02")  # judged while the old gear still counted
    card = svc.last_card()
    svc.answer_remade(clear)
    assert svc.last_card() is (None if clear else card)


@pytest.mark.parametrize("clear", [True, False])
def test_a_check_running_while_the_old_gear_is_cleared_is_dropped(env, svc, monkeypatch, clear):
    _old_character(env, svc)
    _remake(env, svc)
    text = _item("02")
    fast = svc.evaluate_item_text(text)
    saved = svc._db.execute("SELECT * FROM evaluations ORDER BY id").fetchall()

    def answer_meanwhile(*_):
        svc.answer_remade(clear)
        raise EngineError("unavailable")

    monkeypatch.setattr(svc, "_build_for_engine", lambda: ("<x/>", None, None))
    monkeypatch.setattr(svc, "_run_pob", answer_meanwhile)
    card = svc.check_item(text, fast)
    now = svc._db.execute("SELECT * FROM evaluations ORDER BY id").fetchall()
    if clear:
        assert card is fast and svc.last_card() is None
        assert [r["verdict_json"] for r in now] == [r["verdict_json"] for r in saved]
    else:
        assert card is not fast and svc.last_card() is card
        assert len(now) == len(saved)  # the quick card's own row got the answer
        assert now[-1]["verdict_json"] != saved[-1]["verdict_json"]


# -- a remade character: the passive tree from the log -----------------------------------


def _passives(env, ts: str = TS) -> None:
    _log(
        env,
        "Successfully allocated passive skill id: melee17, name: Melee Damage",
        ": You have received 2 Passive Skill Points.",
        ": You have received 2 Weapon Set Passive Skill Points.",
        ts=ts,
    )


def _tree(svc) -> tuple[list[str], int, int]:
    char = svc._replay._chars["TestLich"]
    return list(char.nodes), char.points, char.ws_points


def _restarted_tree(env) -> tuple[list[str], int, int]:
    again = _services(env)
    try:
        return _tree(again)
    finally:
        again.close()


def test_a_remake_clears_the_old_passives_live_and_after_a_restart(env, svc):
    _level(env, 40)
    _passives(env)
    svc.tick()
    assert _tree(svc) == (["melee17"], 2, 2)
    _remake(env, svc)
    assert _tree(svc) == ([], 0, 0)
    svc.close()
    assert _restarted_tree(env) == ([], 0, 0)


@pytest.mark.parametrize(
    "lines",
    [
        [(12, "2026/01/01 10:00:00"), (13, "2026/01/01 10:05:00")],  # an older log read later
        [(2, "2026/01/02 09:00:00")],  # a line already stored
    ],
)
def test_old_or_repeated_level_lines_keep_the_passives(env, svc, lines):
    _level(env, 2, ts="2026/01/02 09:00:00")
    _level(env, 40)
    _passives(env)
    svc.tick()
    env["client_log"].write_text("", encoding="utf-8")
    svc.tick()
    for level, ts in lines:
        _level(env, level, ts=ts)
    svc.tick()
    assert _tree(svc) == (["melee17"], 2, 2)
    svc.close()
    assert _restarted_tree(env) == (["melee17"], 2, 2)


def test_a_new_jewel_does_not_overwrite_a_cleared_one(env, svc):
    jewel = "Item Class: Jewels\nRarity: Rare\nOld Spark\nEmerald\n--------\nItem Level: 40\n"
    _level(env, 40)
    svc.tick()
    assert svc.capture_item(jewel).slot == "Jewel:1"
    _remake(env, svc)
    svc.answer_remade(True)
    assert svc.capture_item(jewel).slot == "Jewel:2"
    assert _rows(svc)[0] == 2


# -- a log cleared in place -------------------------------------------------------------


def test_levels_after_an_in_place_clear_are_stored(env, svc):
    head = f"\n{TS} ***** LOG FILE OPENING *****\n"
    env["client_log"].write_text(head, encoding="utf-8", newline="\n")
    _level(env, 5)
    svc.tick()
    env["client_log"].write_text(head, encoding="utf-8", newline="\n")
    svc.tick()
    _level(env, 6)
    svc.tick()
    assert svc.live_state().level == 6


# -- pair guards ------------------------------------------------------------------------


def test_a_capture_for_a_reused_pair_id_is_stale(svc):
    old = svc.create_pair("Other", activate=True).id
    gen = svc.pair_gen
    svc.delete_pair(old)
    new = svc.create_pair("Third", activate=True).id
    assert new == old  # SQLite hands the id out again
    with pytest.raises(PairError) as e:
        svc.capture_item(_item("13"), slot="Helmet", pair_id=old, pair_gen=gen)
    assert e.value.code == "stale_card"
    assert svc._db.execute("SELECT COUNT(*) FROM captured_gear").fetchone()[0] == 0
    assert svc.capture_item(_item("13"), slot="Helmet", pair_id=new, pair_gen=svc.pair_gen).ok


def test_a_quest_answer_for_another_pair_is_stale(svc):
    key, gen = _key(svc), svc.pair_gen
    svc.create_pair("Other", activate=True)
    with pytest.raises(PairError) as e:
        svc.set_quest(key, "not_done", pair_gen=gen)
    assert e.value.code == "stale_card"
    assert not svc._db.execute("SELECT 1 FROM quest_choices WHERE source = 'user'").fetchone()
    svc.set_quest(key, "not_done", pair_gen=svc.pair_gen)
    assert _value(svc.quest_rewards(), key) == "not_done"


# -- the autumn clock change ------------------------------------------------------------


def test_the_repeated_hour_keeps_log_order_live_and_after_a_restart(env, svc):
    _level(env, 20, ts="2026/10/24 20:00:00")
    _level(env, 21, ts="2026/10/25 01:50:00")
    _level(env, 22, ts="2026/10/25 01:10:00")  # clocks went back at 02:00
    svc.tick()
    svc.refresh_page_data()
    assert [p.level for p in svc.page_data().levels.points] == [20, 21, 22]
    svc.close()
    again = _services(env)
    assert again.live_state().level == 22
    again.close()


def test_an_older_log_read_later_does_not_become_the_current_level(env, svc):
    _level(env, 40, ts="2026/03/01 10:00:00")
    svc.tick()
    env["client_log"].write_text("", encoding="utf-8")
    _level(env, 12, ts="2026/01/01 10:00:00")
    svc.tick()
    svc.close()
    again = _services(env)
    assert again.live_state().level == 40
    again.close()
