"""Log replay: attribution, set semantics, and the budget it yields (synthetic tree)."""

from synthetic_tree import ATTRIBUTE, LICH_NODES, SOCKET, make_layout, reg

from poecoach.tree.replay import Replay, sid_index

LAYOUT = make_layout()


def _level(r, name="Jane", level=50):
    r.feed("level", {"character": name, "class": "Witch", "level": level, "ascendancy": "Lich"})


def _alloc(r, *sids, kind="passive_alloc"):
    for s in sids:
        r.feed(kind, {"id": s, "name": s})


def _chain(n):
    return [f"reg{i}" for i in range(1, n + 1)]


def _lich_shaped():
    """Level 50, 14 + 49 levels' worth of points: 63 regular nodes on 63 points, no pool."""
    r = Replay()
    r.feed("log_opened", {})
    _level(r)
    r.feed("points", {"points": 14, "weapon_set": False})
    _alloc(r, *_chain(63), *(f"AscendancyWitch3Notable{k}" for k in range(1, 5)))
    return r


def test_lich_shaped_log_has_63_regular_nodes_and_nothing_over():
    t = _lich_shaped().resolve("Jane", LAYOUT)
    assert (len(t.regular), len(t.ascendancy)) == (63, 4)
    b = t.budget
    assert (b.points_total, b.unspent, b.pool_used, b.over_budget, b.asc_used) == (63, 0, 0, 0, 4)
    assert t.log_unmatched == 0 and t.unknown == ()


def test_smith_shaped_log_pays_five_from_the_weapon_set_pool():
    r = _lich_shaped()
    r.feed("points", {"points": 5, "weapon_set": True})
    _alloc(r, *(f"reg{i}" for i in range(64, 69)))
    t = r.resolve("Jane", LAYOUT)
    assert len(t.regular) == 68
    assert (t.budget.pool_used, t.budget.ws_total, t.budget.over_budget) == (5, 5, 0)
    assert t.pool_nodes == tuple(reg(i) for i in range(64, 69))  # the last five allocated


def test_one_more_node_is_over_budget():
    r = _lich_shaped()
    r.feed("points", {"points": 5, "weapon_set": True})
    _alloc(r, *(f"reg{i}" for i in range(64, 70)))
    t = r.resolve("Jane", LAYOUT)
    assert (len(t.regular), t.budget.pool_used, t.budget.over_budget) == (69, 5, 1)


def test_an_alloc_after_log_opening_and_before_any_signal_is_unmatched():
    r = Replay()
    _level(r)
    r.feed("log_opened", {})
    _alloc(r, "reg1")  # a new game launch: whose character is it?
    assert r.unmatched == 1 and r.current is None
    _level(r)  # the next own signal re-attributes
    _alloc(r, "reg2")
    t = r.resolve("Jane", LAYOUT)
    assert (t.nodes, t.log_unmatched) == ((reg(2),), 1)


def _refund(r, *sids):
    _alloc(r, *sids, kind="passive_unalloc")


def _reopened(*names):
    """Characters with a whole log of reg1 to reg4, then a new start of the game."""
    r = Replay()
    for name in names:
        _level(r, name, 2)
        _alloc(r, *_chain(4))
    r.feed("log_opened", {})
    return r


def test_a_respec_right_after_a_start_counts_before_and_after_the_signal():
    r = _reopened("Jane")
    before = r.changes("Jane")
    _refund(r, "reg4", "reg3")
    _alloc(r, "attr1")
    want = (reg(1), reg(2), ATTRIBUTE)
    t = r.resolve("Jane", LAYOUT)  # nothing has named her yet
    assert (t.nodes, t.unclear, t.lost, t.refunds) == (want, (), 0, (reg(4), reg(3)))
    assert r.changes("Jane") == before + 3
    r.feed("death", {"character": "Jane"})
    t = r.resolve("Jane", LAYOUT)
    assert (t.nodes, t.unclear, t.lost, t.log_unmatched) == (want, (), 0, 0)


def test_a_signal_decides_between_two_with_the_same_passives():
    r = _reopened("Jane", "Bob")
    _refund(r, "reg4")
    before = r.changes("Bob")
    _level(r, "Jane", 3)
    assert r.resolve("Jane", LAYOUT).nodes == (reg(1), reg(2), reg(3))
    bob = r.resolve("Bob", LAYOUT)
    assert (len(bob.nodes), bob.lost) == (4, 1)  # it may have been his, then a switch to Jane
    assert r.changes("Bob") > before  # he showed three until then
    _level(r, "Bob", 3)
    _refund(r, "reg4")
    _alloc(r, "reg4")
    assert r.resolve("Bob", LAYOUT).lost == 0  # now the log shows it


def test_a_switch_of_character_after_the_changes_is_a_doubt_for_both():
    r = _reopened("Jane")
    _level(r, "Bob", 2)
    _alloc(r, "reg1")
    r.feed("log_opened", {})
    _refund(r, "reg4")  # only Jane has it
    _alloc(r, "reg2")
    _level(r, "Bob", 3)
    jane, bob = r.resolve("Jane", LAYOUT), r.resolve("Bob", LAYOUT)
    assert (len(jane.nodes), jane.lost, jane.unclear) == (4, 1, ())
    assert (bob.nodes, bob.lost, bob.unclear) == ((reg(1),), 0, (reg(2),))
    _alloc(r, "reg2")
    assert r.resolve("Bob", LAYOUT).unclear == ()


def test_each_start_of_the_game_is_judged_alone():
    r = _reopened("Jane")
    _alloc(r, "attr1")  # maybe another character's
    r.feed("log_opened", {})
    _refund(r, "reg4")
    for _ in range(2):  # before and after the signal
        t = r.resolve("Jane", LAYOUT)
        assert (t.nodes, t.unclear) == ((reg(1), reg(2), reg(3)), (ATTRIBUTE,))
        _level(r, "Jane", 3)
    assert t.log_unmatched == 1


def test_a_third_characters_signal_puts_a_card_out_of_date():
    r = _reopened("Jane")
    _refund(r, "reg4")
    before = r.changes("Jane")
    assert len(r.resolve("Jane", LAYOUT).nodes) == 3
    _level(r, "New", 2)
    assert len(r.resolve("Jane", LAYOUT).nodes) == 4 and r.changes("Jane") != before


def test_refunds_of_what_a_late_log_never_saw_taken():
    r = Replay()
    _level(r, "Jane", 30)
    r.feed("log_opened", {})
    _refund(r, "reg1", "reg2")
    for _ in range(2):
        assert r.resolve("Jane", LAYOUT).refunds == (reg(1), reg(2))
        r.feed("death", {"character": "Jane"})


def test_changes_that_fit_nobody_leave_a_doubt():
    r = _reopened("Jane")
    _refund(r, "reg4", "reg9")  # reg9 was never hers
    _alloc(r, "attr1")
    _level(r, "Jane", 3)
    t = r.resolve("Jane", LAYOUT)
    assert (len(t.nodes), t.lost, t.unclear, t.log_unmatched) == (4, 1, (ATTRIBUTE,), 3)
    r.feed("level", {"character": "Jane", "class": "Witch", "level": 9}, "2026/01/05 11:00:00")
    r.feed("level", {"character": "Jane", "class": "Witch", "level": 2}, "2026/01/06 10:00:00")
    t = r.resolve("Jane", LAYOUT)  # made anew
    assert (t.nodes, t.lost, t.unclear, t.refunds) == ((), 0, (), ())


def test_points_with_no_character_change_what_is_known():
    r = _reopened("Jane")
    before = r.changes("Jane")
    r.feed("points", {"points": 2, "weapon_set": False})
    assert not r.resolve("Jane", LAYOUT).complete and r.changes("Jane") > before


def test_allocs_before_any_character_is_known_are_unmatched():
    r = Replay()
    _alloc(r, "reg1")
    assert (r.unmatched, r.characters) == (1, ())


def test_unalloc_and_realloc_follow_log_order_as_a_set():
    r = Replay()
    _level(r)
    _alloc(r, "reg1", "reg2", "reg1")
    _alloc(r, "reg2", kind="passive_unalloc")
    _alloc(r, "reg2", "reg2")
    assert r.resolve("Jane", LAYOUT).nodes == (reg(1), reg(2))
    _alloc(r, "never_allocated", kind="passive_unalloc")  # harmless


def test_two_characters_keep_separate_trees_and_the_signal_switches_between_them():
    r = Replay()
    _level(r, "Jane")
    _alloc(r, "reg1")
    _level(r, "Bob", 10)
    _alloc(r, "reg2")
    r.feed("death", {"character": "Jane"})
    _alloc(r, "reg3")
    r.feed("own_chat", {"character": "Bob"})
    _alloc(r, "reg4")
    assert r.resolve("Jane", LAYOUT).nodes == (reg(1), reg(3))
    assert r.resolve("Bob", LAYOUT).nodes == (reg(2), reg(4))
    assert r.resolve("Nobody", LAYOUT) is None


def test_points_are_counted_per_character_and_split_by_pool():
    r = Replay()
    _level(r, "Jane", 10)
    r.feed("points", {"points": 2, "weapon_set": False})
    r.feed("points", {"points": 2, "weapon_set": True})
    _level(r, "Bob", 10)
    r.feed("points", {"points": 1, "weapon_set": False})
    j, b = r.resolve("Jane", LAYOUT), r.resolve("Bob", LAYOUT)
    assert (j.budget.points_total, j.budget.ws_total) == (11, 2)
    assert (b.budget.points_total, b.budget.ws_total) == (10, 0)


def test_level_only_goes_up():
    r = Replay()
    _level(r, level=30)
    _level(r, level=12)
    assert r.resolve("Jane", LAYOUT).level == 30


def test_unknown_ids_are_kept_aside_and_starts_cost_nothing():
    r = Replay()
    _level(r)
    _alloc(r, "witch_start", "AscendancyWitch3", "reg1", "from_a_newer_tree")
    t = r.resolve("Jane", LAYOUT)
    assert t.unknown == ("from_a_newer_tree",)
    assert (len(t.regular), len(t.ascendancy)) == (1, 0)  # the starts are free


def test_attribute_nodes_are_listed_and_ids_resolve_both_ways():
    r = Replay()
    _level(r)
    _alloc(r, "reg1", "reg2", "attr1", "jewel1", "AscendancyWitch3Notable1")
    t = r.resolve("Jane", LAYOUT, sid_index(LAYOUT))
    assert t.attribute_nodes == (ATTRIBUTE,)
    assert SOCKET in t.regular and LICH_NODES[0] in t.ascendancy


def test_no_level_yet_means_no_budget_not_a_wrong_one():
    r = Replay()
    r.feed("own_chat", {"character": "Jane"})
    _alloc(r, *_chain(5))
    b = r.resolve("Jane", LAYOUT).budget
    assert (b.points_total, b.unspent, b.over_budget, b.points_used) == (None, None, 0, 5)
