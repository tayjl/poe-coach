"""Quest rewards: the generator on a trimmed QuestRewards.lua, the data, validation, act auto-fill,
and quest_rewards/set_quest. The `-m pob` tests compare against the real engine."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from poecoach.calc.compose import quest_inputs_by_key
from poecoach.core.services import Services
from poecoach.guide import quests
from poecoach.guide.quests import QuestError
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import quest_inputs

ROOT = Path(__file__).parents[2]
FIX = ROOT / "tests" / "fixtures" / "pob"
spec = importlib.util.spec_from_file_location("gen_quests", ROOT / "scripts" / "gen_quests.py")
assert spec and spec.loader
gen_quests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen_quests)

BEIRA = "questAct 1ClearfellBeira"
CROWBELL = "questAct 1Hunting GroundsCrowbell"
MEDALLION = "questAct 2Valley of the TitansMedallion"
LINE = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "
JANE = (FIX / "jane_lich.xml").read_text(encoding="utf-8")


def test_generator_reads_stat_points_and_choice_entries():
    got = gen_quests.parse_quests((FIX / "QuestRewards_trimmed.lua").read_text(encoding="utf-8"))
    assert [(q["key"], q["kind"], q["use_config"]) for q in got] == [
        (BEIRA, "stat", True),
        (CROWBELL, "points", False),
        (MEDALLION, "choice", True),
    ]
    assert got[1]["quest_points"] == 2
    assert got[2]["options"][0] == "30% increased Charm Charges Gained\n\t+1 Charm Slot"


def test_the_data_has_29_entries_and_17_config_keys():
    allq = quests.quests()
    assert len(allq) == 29
    assert sum(q.kind == "stat" for q in allq) == 9
    assert sum(q.kind == "choice" for q in allq) == 8
    assert sum(q.kind == "points" for q in allq) == 12
    assert {q.key for q in allq if q.kind != "points"} == set(quest_inputs_by_key())


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("questAct 1ClearfelBeira", "done", "unknown_quest"),  # a typo PoB would ignore silently
        (CROWBELL, "done", "no_config_input"),
        (BEIRA, "true", "bad_quest_value"),
        (BEIRA, "None", "bad_quest_value"),
        (MEDALLION, "done", "bad_quest_value"),
        (MEDALLION, "something else", "bad_quest_value"),
    ],
)
def test_validate_rejects_with_a_stable_code(key, value, code):
    with pytest.raises(QuestError) as e:
        quests.validate(key, value)
    assert e.value.code == code


def test_validate_accepts_each_kind():
    assert quests.validate(BEIRA, "not_done") == "not_done"
    assert quests.validate(MEDALLION, "None") == "None"
    assert quests.validate(MEDALLION, quest_inputs_by_key()[MEDALLION].options[1])


def test_auto_done_is_the_stat_quests_of_finished_acts_only():
    assert quests.auto_done(None) == {} and quests.auto_done(1) == {}
    act1 = quests.auto_done(2)
    assert act1 and BEIRA in act1 and set(act1.values()) == {"done"}
    assert CROWBELL not in act1 and MEDALLION not in act1  # no point or choice quests
    assert all(q.act == 1 for q in quests.quests() if q.key in act1)


# -- services ----------------------------------------------------------------------------------


def _svc(tmp_path, *lines: str) -> Services:
    log = tmp_path / "Client.txt"
    log.write_text("".join(LINE + ln + "\n" for ln in lines), encoding="utf-8", newline="\n")
    return Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=log,
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        pob_builds=tmp_path / "pob",
    )


ACT2 = ('Generating level 21 area "G2_4_1" with seed 1', "[SCENE] Set Source [Keth]")


def _xml(s) -> str:
    xml = s.current_build_xml()
    assert xml is not None
    return xml


def _row(s, key):
    return next(r for r in s.quest_rewards() if r.key == key)


def test_quest_rewards_lists_all_29_with_open_choices(tmp_path):
    s = _svc(tmp_path)
    try:
        rows = s.quest_rewards()
        assert len(rows) == 29
        assert [r.key for r in rows] == [q.key for q in quests.quests()]
        assert (_row(s, MEDALLION).value, _row(s, MEDALLION).kind) == ("None", "choice")
        assert _row(s, MEDALLION).options and not _row(s, BEIRA).reached
        assert _row(s, CROWBELL).points == 2
    finally:
        s.close()


def test_reaching_act_2_fills_act_1_stat_rows_and_leaves_choices_open(tmp_path):
    s = _svc(tmp_path, *ACT2)
    try:
        assert s.live_state().act == 2
        s.set_quest(MEDALLION, "None")  # makes a row, so the character exists
        beira = _row(s, BEIRA)
        assert (beira.value, beira.source, beira.reached) == ("done", "auto", True)
        sources = s._db.execute(
            "SELECT quest_key, source FROM quest_choices WHERE source = 'auto'"
        ).fetchall()
        assert {r["quest_key"] for r in sources} == set(quests.auto_done(2))
        assert _row(s, CROWBELL).value == "done"  # the points quest of a finished act
        assert _row(s, MEDALLION).source == "user" and _row(s, MEDALLION).value == "None"
        assert _row(s, "questAct 3Venom CryptsVenom Draught").value == "None"  # still open
    finally:
        s.close()


def test_the_user_wins_over_auto(tmp_path):
    s = _svc(tmp_path, *ACT2)
    try:
        s.set_quest(BEIRA, "not_done")
        row = _row(s, BEIRA)
        assert (row.value, row.source) == ("not_done", "user")
        assert s._quest_inputs(s._quest_character())[BEIRA] is False
        s.set_quest(BEIRA, "done")  # changing the answer overwrites it
        assert _row(s, BEIRA).value == "done"
    finally:
        s.close()


def test_set_quest_rejects_bad_input_and_stores_nothing(tmp_path):
    s = _svc(tmp_path)
    try:
        for key, value, code in [
            ("nope", "done", "unknown_quest"),
            (CROWBELL, "done", "no_config_input"),
            (BEIRA, "yes", "bad_quest_value"),
        ]:
            with pytest.raises(QuestError) as e:
                s.set_quest(key, value)
            assert e.value.code == code
        assert s._db.execute("SELECT COUNT(*) FROM quest_choices").fetchone()[0] == 0
    finally:
        s.close()


def test_a_stored_value_that_is_not_valid_is_ignored(tmp_path):
    s = _svc(tmp_path)
    try:
        s.set_quest(MEDALLION, "None")
        cid = s._quest_character()
        s._db.execute(
            "INSERT INTO quest_choices VALUES (?, ?, 'garbage', 'user', 't')", (cid, BEIRA)
        )
        s._db.execute(
            "UPDATE quest_choices SET value = 'garbage' WHERE quest_key = ?", (MEDALLION,)
        )
        assert s._quest_inputs(cid) == {}
        assert _row(s, BEIRA).value == "done"  # PoB's default, not the garbage
    finally:
        s.close()


def test_a_pasted_builds_own_quest_config_is_not_overridden_by_auto(tmp_path):
    s = _svc(tmp_path, *ACT2)
    try:
        s.paste_pob_code(encode_pob_code(JANE))
        own = quest_inputs(JANE)
        assert own[BEIRA] is False  # the real save has the quests off
        row = _row(s, BEIRA)
        assert (row.value, row.source) == ("not_done", "pob")
        assert quest_inputs(_xml(s))[BEIRA] is False
        s.set_quest(BEIRA, "done")  # only the user changes it
        assert quest_inputs(_xml(s))[BEIRA] is True
    finally:
        s.close()


def _db_source(s, key):
    cid = s._quest_character()
    return s._db.execute(
        "SELECT source FROM quest_choices WHERE character_id = ? AND quest_key = ?", (cid, key)
    ).fetchone()["source"]


def _autofilled_then_pasted(tmp_path):
    """Act 2 with no snapshot (auto rows stored), then a build that sets BEIRA explicitly."""
    s = _svc(tmp_path, *ACT2)
    s.set_quest(MEDALLION, "None")  # makes a row, so the character exists
    assert _row(s, BEIRA).source == "auto"
    assert _db_source(s, BEIRA) == "auto"  # a stored auto row, not just the default
    s.paste_pob_code(encode_pob_code(JANE))
    return s


def test_a_later_paste_beats_a_stale_auto_row(tmp_path):
    s = _autofilled_then_pasted(tmp_path)
    try:
        assert _db_source(s, BEIRA) == "auto"  # the stale row is still stored
        row = _row(s, BEIRA)
        assert (row.value, row.source) == ("not_done", "pob")
        assert quest_inputs(_xml(s))[BEIRA] is False
    finally:
        s.close()


def test_a_user_row_still_beats_the_snapshot(tmp_path):
    s = _autofilled_then_pasted(tmp_path)
    try:
        s.set_quest(BEIRA, "done")
        row = _row(s, BEIRA)
        assert (row.value, row.source) == ("done", "user")
        assert quest_inputs(_xml(s))[BEIRA] is True
    finally:
        s.close()


def test_quest_answers_under_my_character_follow_the_rekey(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    (tmp_path / "Config.ini").write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/a.build"}]\n',
        encoding="utf-8",
    )
    s = Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=log,
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        pob_builds=tmp_path / "pob",
    )
    try:
        s.set_quest(BEIRA, "not_done")  # no character known yet: stored under 'My character'
        with log.open("a", encoding="utf-8", newline="\n") as f:
            f.write(LINE + ": TestLich (Lich) is now level 22\n")
        s.tick()
        s.tick()
        assert s.live_state().character == "TestLich"
        owners = s._db.execute(
            "SELECT c.name FROM quest_choices q JOIN characters c ON c.id = q.character_id "
            "WHERE q.quest_key = ?",
            (BEIRA,),
        ).fetchall()
        assert [r["name"] for r in owners] == ["TestLich"]
        row = _row(s, BEIRA)
        assert (row.value, row.source) == ("not_done", "user")
        assert s._quest_inputs(s._quest_character())[BEIRA] is False
    finally:
        s.close()
