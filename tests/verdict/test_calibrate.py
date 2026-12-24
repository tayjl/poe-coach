"""Calibration rules (I6): pure, no engine."""

import pytest

from poecoach.core.models import CalibrationResult, QuestRow
from poecoach.guide import quests as quests_mod
from poecoach.verdict.calibrate import FIELDS, Context, calibrate, clean_readings, solve_attributes

APP = {
    "life": 1000,
    "es": 200,
    "mana": 300,
    "spirit": 100,
    "fire": 60,
    "cold": 60,
    "lightning": 60,
    "chaos": 40,
    "str": 50,
    "dex": 80,
    "int": 120,
}


def _quests(**values):
    """All stat quests as rows; `values` maps a quest's info text (spaces as _) to its value."""
    rows = []
    for q in quests_mod.quests():
        info = q.label.split(": ", 1)[1].split(" (")[0].replace(" ", "_")
        rows.append(
            QuestRow(
                q.key,
                q.act,
                q.area,
                q.label,
                q.kind,
                values.get(info, "done" if q.kind == "stat" else "None"),
                q.options,
            )
        )
    return tuple(rows)


def _game(**over):
    return {**APP, **over}


def _codes(r):
    return [c.code for c in r.causes]


def test_matching_numbers_are_ok_with_no_causes():
    r = calibrate(_game(), APP)
    assert r.ok and r.causes == () and r.attributes_fixed == 0
    assert [x.stat for x in r.rows] == list(FIELDS)


def test_only_the_stats_given_get_a_row_and_diff_is_app_minus_game():
    r = calibrate({"life": 1020.0}, APP)
    (row,) = r.rows
    assert (row.stat, row.label, row.game, row.app, row.diff, row.ok) == (
        "life",
        "Life",
        1020.0,
        1000,
        -20.0,
        False,
    )
    assert not r.ok


@pytest.mark.parametrize(
    ("game_life", "ok"), [(1002, True), (1010, True), (1012, False), (2020, False), (50, False)]
)
def test_tolerance_is_two_or_one_percent(game_life, ok):
    assert calibrate({"life": game_life}, {"life": 1000}).rows[0].ok is ok
    assert calibrate({"life": 5000}, {"life": 4951}).rows[0].ok  # 1% of 5000 is 50


def test_a_minus_10_cold_names_the_beira_quest():
    r = calibrate(_game(cold=70), APP, Context(quests=_quests(Beira="not_done")))
    assert _codes(r) == ["missing_quest"]
    cause = r.causes[0]
    assert "Beira" in cause.text and "Cold Resistance" in cause.text
    assert cause.action == "open_quests"


def test_a_done_quest_the_game_lacks_is_named_when_the_app_is_higher():
    r = calibrate(_game(cold=50), APP, Context(quests=_quests()))
    assert _codes(r) == ["missing_quest"] and "Beira" in r.causes[0].text
    assert "really done" in r.causes[0].text


def test_a_quest_is_not_blamed_when_the_app_already_counts_it():
    # app is short by 10 cold but Beira is already done: nothing to name
    r = calibrate(_game(cold=70), APP, Context(quests=_quests()))
    assert r.causes == () and not r.ok


def test_spirit_30_and_life_20_name_their_quests():
    r = calibrate(
        _game(spirit=130, life=1020),
        APP,
        Context(quests=_quests(Candlemass="not_done", King_In_The_Mists="not_done")),
    )
    assert _codes(r) == ["missing_quest", "missing_quest"]
    texts = " ".join(c.text for c in r.causes)
    assert "King In The Mists" in texts and "Candlemass" in texts


def test_equal_diffs_on_all_resists_is_act_penalty_not_quests():
    quests = _quests(Beira="not_done")
    r = calibrate(_game(fire=70, cold=70, lightning=70, chaos=50), APP, Context(quests=quests))
    assert _codes(r) == ["act_penalty"]
    assert r.causes[0].action is None
    # the same -10 on three of four resists is a quest/other question, not the penalty
    r = calibrate(_game(fire=70, cold=70, lightning=70), APP, Context(quests=quests))
    assert "act_penalty" not in _codes(r)


def test_an_uncapped_resist_reading_matches_the_capped_app_value():
    app = {**APP, "fire": 75}
    r = calibrate(_game(fire=90), app)  # game shows 90, cap 75, app 75: ok, no cause
    row = next(x for x in r.rows if x.stat == "fire")
    assert row.ok and row.diff == 0 and r.ok and r.causes == ()


def test_unknown_slot_with_life_off_points_at_capture():
    ctx = Context(unknown_slots=(("Helmet", "Helmet"), ("Boots", "Boots")))
    r = calibrate(_game(life=1100), APP, ctx)
    assert _codes(r) == ["capture_slot"] and r.causes[0].action == "capture:Helmet"
    assert calibrate(_game(fire=50), APP, ctx).causes == ()  # a resist is not life/ES


def test_unspent_points_only_when_the_app_is_short():
    assert _codes(calibrate(_game(life=1100), APP, Context(unspent=3))) == ["unspent_points"]
    assert calibrate(_game(life=900), APP, Context(unspent=3)).causes == ()
    assert calibrate(_game(life=1100), APP, Context(unspent=0)).causes == ()


def test_over_budget_or_unknown_weapon_sets_say_check_the_tree():
    r = calibrate(_game(mana=400), APP, Context(over_budget=1))
    assert _codes(r) == ["check_tree"] and r.causes[0].action == "open_tree"
    assert _codes(calibrate(_game(mana=400), APP, Context(unknown_weapon_sets=2))) == ["check_tree"]
    assert calibrate(_game(), APP, Context(over_budget=1)).causes == ()  # nothing is off


def test_at_most_three_causes_in_rank_order():
    ctx = Context(
        quests=_quests(Candlemass="not_done"),
        unknown_slots=(("Helmet", "Helmet"),),
        unspent=2,
        over_budget=1,
    )
    r = calibrate(_game(life=1020), APP, ctx)
    assert _codes(r) == ["missing_quest", "capture_slot", "unspent_points"]


def test_the_attribute_split_is_solved_from_three_unknown_nodes():
    # the app put all 3 on Dex; the game shows +10 Str and +5 Int, and 15 less Dex
    game = _game(str=60, int=125, dex=65)
    assert solve_attributes(game, APP, 3) == {"str": 2, "int": 1}
    r = calibrate(game, APP, Context(unknown_attributes=3))
    assert r.attributes_fixed == 3 and r.ok
    assert {x.stat: x.diff for x in r.rows if x.stat in ("str", "dex", "int")} == {
        "str": 0,
        "dex": 0,
        "int": 0,
    }


def test_the_attribute_split_is_capped_by_the_unknown_nodes_and_needs_multiples_of_5():
    assert solve_attributes(_game(str=60, int=125), APP, 2) == {"str": 2}
    assert solve_attributes(_game(str=53), APP, 3) == {}
    assert solve_attributes(_game(str=60), APP, 0) == {}
    r = calibrate(_game(str=60), APP, Context(unknown_attributes=0))
    assert r.attributes_fixed == 0 and not r.ok  # no unknown node: not explained


def test_result_round_trips_through_json():
    r = calibrate(_game(cold=70), APP, Context(quests=_quests(Beira="not_done")))
    assert CalibrationResult.from_json(r.to_json()) == r


def test_clean_readings_validates_the_boundary():
    assert clean_readings({"life": 100, "cold": 75.5}) == {"life": 100.0, "cold": 75.5}
    assert clean_readings({"fire": -30}) == {"fire": -30.0}  # what the game shows in late acts
    for bad in ({"luck": 1}, {"life": "100"}, {"life": True}, {"life": -1}, {"life": float("nan")}):
        with pytest.raises(ValueError):
            clean_readings(bad)
    with pytest.raises(ValueError, match="no readings"):
        clean_readings({})
