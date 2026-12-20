"""Point budgets: the weapon-set pool arithmetic and PoB's act table (real build checks: the
`-m pob` tests in tests/calc/test_tree_budget_pob.py)."""

from poecoach.tree.budget import (
    budget,
    estimate_level,
    max_points,
    max_weapon_set_points,
    shared_weapon_set_points,
)


def test_main_budget_is_level_minus_one_plus_logged_points():
    b = budget(level=50, logged_points=14, logged_ws_points=0, regular_used=63, asc_used=4)
    assert (b.points_total, b.points_used, b.pool_used, b.unspent, b.over_budget) == (
        63,
        63,
        0,
        0,
        0,
    )
    assert b.asc_used == 4


def test_fewer_nodes_than_points_leaves_unspent():
    b = budget(50, 14, 0, 60)
    assert (b.unspent, b.points_used, b.over_budget) == (3, 60, 0)


def test_nodes_beyond_main_fall_into_the_weapon_set_pool():
    b = budget(level=60, logged_points=12, logged_ws_points=8, regular_used=76)  # main = 71
    assert (b.points_total, b.points_used, b.pool_used, b.ws_total) == (71, 71, 5, 8)
    assert (b.over_budget, b.unspent) == (0, 0)


def test_one_more_node_than_main_and_pool_is_over_budget():
    b = budget(level=60, logged_points=12, logged_ws_points=5, regular_used=77)
    assert (b.pool_used, b.over_budget) == (5, 1)


def test_over_budget_with_no_pool_at_all():
    b = budget(level=10, logged_points=0, logged_ws_points=0, regular_used=12)
    assert (b.points_total, b.points_used, b.pool_used, b.over_budget) == (9, 9, 0, 3)


def test_extra_points_raise_the_main_budget():
    assert budget(10, 0, 0, 11, extra=2).over_budget == 0


def test_no_level_means_no_total_and_nothing_over():
    b = budget(None, 5, 2, 40)
    assert (b.points_total, b.unspent, b.over_budget, b.points_used, b.ws_total) == (
        None,
        None,
        0,
        40,
        2,
    )


def test_level_one_has_no_free_points():
    assert budget(1, 0, 0, 0).points_total == 0


def test_weapon_set_quests_total_24_and_the_cap_is_123():
    assert max_weapon_set_points() == 24
    assert max_points() == 123 and max_points(extra=3) == 126


def test_shared_weapon_set_points_are_all_but_the_busiest_set():
    assert shared_weapon_set_points([8, 0]) == 0
    assert shared_weapon_set_points([8, 3]) == 3
    assert shared_weapon_set_points([4, 4, 2]) == 6
    assert shared_weapon_set_points([]) == 0


def test_estimate_level_follows_the_act_table():
    assert estimate_level(0) == (1, 1)  # no nodes: level 1, before act 1's area levels
    level, act = estimate_level(80)
    assert 1 < level < 100 and act >= 3
    assert estimate_level(500) == (100, 7)  # capped at 100, the last act
    assert estimate_level(63, shared=0) == (51, 5)  # real: the Lich fixture build
    assert estimate_level(119) == (96, 7)  # real: the Titan fixture build
