"""Calibration through Services (I6): numbers, storage, and when to nudge."""

import types
from pathlib import Path

import pytest
from stand_in import jane_skills

from poecoach.calc.engine import EngineError
from poecoach.core.models import CalibrationResult
from poecoach.core.services import PairError, Services
from poecoach.core.setup import STEPS
from poecoach.ingest.pobcode import encode_pob_code

FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
BEIRA = "questAct 1ClearfellBeira"


class Client:
    """An engine whose build has Life 1000, 60 in every resist."""

    skills = jane_skills

    def load(self, xml):
        side = {"Life": 1000, "EnergyShield": 200, "Mana": 300, "Spirit": 100}
        side |= {"Str": 50, "Dex": 80, "Int": 120, "TotalEHP": 1.0, "dps": 1.0}
        for e in ("Fire", "Cold", "Lightning", "Chaos"):
            side[f"{e}Resist"] = 60
        return side | {"legacy_tree": 0, "showAverage": 0}

    def close(self):
        pass


READ = {"life": 1000, "es": 200, "mana": 300, "spirit": 100, "fire": 60, "cold": 60}
READ |= {"lightning": 60, "chaos": 60, "str": 50, "dex": 80, "int": 120}


def _make(tmp_path):
    (tmp_path / "pob").mkdir(exist_ok=True)
    s = Services(
        db_path=tmp_path / "coach.db",
        client_log=tmp_path / "Client.txt",
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        engine_root=tmp_path / "engine" / "pob",
        pob_builds=tmp_path / "pob",
    )
    s._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version="v1", state="ready"),
        root=tmp_path / "engine" / "pob",
    )
    s._client = Client()
    if not s.list_pairs():
        s.create_pair("TestLich", activate=True)
    return s


@pytest.fixture
def svc(tmp_path):
    (tmp_path / "Client.txt").write_text("", encoding="utf-8")
    s = _make(tmp_path)
    s.paste_pob_code(encode_pob_code(JANE))
    yield s
    s.close()


def test_fields_match_the_plan(svc):
    assert svc.calibration_fields() == (
        "life",
        "es",
        "mana",
        "spirit",
        "fire",
        "cold",
        "lightning",
        "chaos",
        "str",
        "dex",
        "int",
    )


def test_calibrate_with_matching_numbers_is_ok_and_stored(svc):
    r = svc.calibrate(READ)
    assert r.ok and r.causes == ()
    assert svc.last_calibration() == r
    row = svc._db.execute("SELECT * FROM calibrations").fetchone()
    assert row["level"] == svc._live.level and len(row["build_sha"]) == 64
    assert '"life": 1000' in row["readings"] and '"life": 1000' in row["computed"]


def test_a_beira_gap_names_the_quest_and_last_calibration_returns_it(svc):
    svc.set_quest(BEIRA, "not_done")
    r = svc.calibrate({**READ, "cold": 70})
    assert not r.ok and [c.code for c in r.causes] == ["missing_quest"]
    assert "Beira" in r.causes[0].text and r.causes[0].action == "open_quests"
    assert isinstance(svc.last_calibration(), CalibrationResult)
    assert svc.last_calibration() == r
    assert svc.calibrate(READ).ok and svc.last_calibration().ok  # the newest one wins


def test_the_numbers_a_player_agrees_with_are_a_calibration(svc):
    assert svc.panel_numbers() == {} and svc.setup_state().step == "guide"
    svc.setup_later("guide")
    assert svc.setup_state().step == "check"
    svc.refresh_build_stats()
    shown = {k: v for k, v in svc.panel_numbers().items() if k in ("life", "fire")}
    assert shown == {"life": 1000, "fire": 60}
    with pytest.raises(PairError):  # it was about another character
        svc.numbers_match(shown, pair_gen=svc.page_data().pair_gen - 1)
    with pytest.raises(PairError):  # they moved while the player looked
        svc.numbers_match(shown | {"life": 900})
    assert svc.last_calibration() is None
    svc.numbers_match(shown, pair_gen=svc.page_data().pair_gen)
    assert svc.last_calibration().ok and svc.setup_state().step == "ready"


def test_numbers_of_an_older_build_can_not_be_agreed_with(svc):
    svc.refresh_build_stats()
    shown = svc.panel_numbers()
    svc.set_quest(BEIRA, "done")  # the build is another one, and not worked out yet
    with pytest.raises(PairError):
        svc.numbers_match(shown)
    assert svc.last_calibration() is None


def test_the_check_put_off_in_setup_is_not_offered_again_at_once(svc):
    svc.refresh_build_stats()
    assert svc.calibration_due()
    svc.setup_later("guide")
    svc.setup_later("check")
    assert svc.setup_state().step == "ready" and not svc.calibration_due()


def test_a_setup_finished_before_there_was_a_check_stays_finished(svc):
    svc._put_off_steps(lambda had: set(STEPS) - {"check"})
    asks = svc.setup_state()
    assert asks.step == "ready" and asks.done and asks.later >= {"check"}


def test_a_bad_reading_raises_and_stores_nothing(svc):
    for bad in ({"life": -1}, {"mana": "9"}, {"gold": 1}, {}):
        with pytest.raises(ValueError):
            svc.calibrate(bad)
    assert svc._db.execute("SELECT COUNT(*) FROM calibrations").fetchone()[0] == 0


def test_no_build_means_engine_error_and_none_last(tmp_path):
    (tmp_path / "Client.txt").write_text("", encoding="utf-8")
    s = _make(tmp_path)
    try:
        with pytest.raises(EngineError):
            s.calibrate(READ)
        assert s.last_calibration() is None
    finally:
        s.close()


def test_due_is_false_without_numbers(tmp_path):
    (tmp_path / "Client.txt").write_text("", encoding="utf-8")
    s = _make(tmp_path)
    try:
        assert s.calibration_due() is False
        assert s.get_setting("calibration.nudged_session") is None
    finally:
        s.close()


def test_due_stays_true_until_marked_then_false_for_the_session(svc):
    svc.refresh_build_stats()
    assert svc.calibration_due() is True
    assert svc.calibration_due() is True  # a pure read: re-asking loses nothing
    assert svc.get_setting("calibration.nudged_session") is None
    svc.mark_calibration_nudged()
    assert svc.calibration_due() is False
    assert svc.get_setting("calibration.nudged_session") == svc._session


def test_next_session_is_due_only_if_the_last_result_had_a_cause(tmp_path):
    (tmp_path / "Client.txt").write_text("", encoding="utf-8")
    first = _make(tmp_path)
    first.paste_pob_code(encode_pob_code(JANE))
    first.refresh_build_stats()
    first.set_quest(BEIRA, "not_done")
    assert first.calibration_due() is True
    first.mark_calibration_nudged()
    first.calibrate({**READ, "cold": 70})  # a result with a cause
    first.close()

    second = _make(tmp_path)
    second.refresh_build_stats()
    assert second.calibration_due() is True  # new session, last result had a cause
    assert second.calibration_due() is True
    second.mark_calibration_nudged()
    assert second.calibration_due() is False
    second.calibrate(READ)  # now clean
    second.close()

    third = _make(tmp_path)
    third.refresh_build_stats()
    assert third.calibration_due() is False  # last result clean
    third.close()


def test_a_session_nudged_before_any_calibration_stays_quiet_next_time(tmp_path):
    (tmp_path / "Client.txt").write_text("", encoding="utf-8")
    first = _make(tmp_path)
    first.paste_pob_code(encode_pob_code(JANE))
    first.refresh_build_stats()
    assert first.calibration_due() is True
    first.mark_calibration_nudged()
    first.close()
    second = _make(tmp_path)
    second.refresh_build_stats()
    assert second.calibration_due() is False  # never calibrated: no result with a cause
    second.close()


def test_calibrating_clean_before_the_first_nudge_skips_it(svc):
    svc.refresh_build_stats()
    svc.calibrate(READ)
    assert svc.calibration_due() is False


def test_equal_diffs_on_all_resists_is_act_penalty_through_services(svc):
    r = svc.calibrate({**READ, "fire": 70, "cold": 70, "lightning": 70, "chaos": 70})
    assert [c.code for c in r.causes] == ["act_penalty"]


def test_attribute_split_is_not_wired_yet(svc):
    # services never sets Context.unknown_attributes until I10/I11, so a +5 gap stays a gap
    r = svc.calibrate({**READ, "str": 55})
    assert not r.ok and not r.attributes_fixed
