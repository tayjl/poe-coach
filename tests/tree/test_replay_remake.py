"""A character remade under the same name starts over; an older or copied log does not."""

from synthetic_tree import make_layout, reg

from poecoach.tree.replay import Replay

LAYOUT = make_layout()


def _level(r, level, ts, name="Jane"):
    r.feed("level", {"character": name, "class": "Witch", "level": level}, ts=ts)


def _old_character():
    r = Replay()
    _level(r, 2, "2026-12-01T10:00:00")
    r.feed("passive_alloc", {"id": "reg1"})
    _level(r, 30, "2026-12-01T12:00:00")
    r.feed("points", {"points": 2, "weapon_set": False})
    r.feed("points", {"points": 4, "weapon_set": True})
    r.feed("passive_alloc", {"id": "reg2"})
    return r


def _state(r):
    t = r.resolve("Jane", LAYOUT)
    return t.nodes, t.level, t.budget.points_total, t.budget.ws_total


KEPT = ((reg(1), reg(2)), 30, 31, 4)


def test_a_level_drop_clears_nodes_and_points():
    r = _old_character()
    _level(r, 2, "2026-12-05T10:00:00")
    assert _state(r) == ((), 2, 1, 0)
    r.feed("passive_alloc", {"id": "reg3"})
    _level(r, 3, "2026-12-05T11:00:00")
    assert _state(r) == ((reg(3),), 3, 2, 0)


def test_a_drop_on_the_same_day_clears_too():
    r = _old_character()
    _level(r, 2, "2026-12-01T13:00:00")
    assert _state(r) == ((), 2, 1, 0)


def test_an_older_log_read_later_is_no_drop_and_moves_no_level():
    r = _old_character()
    _level(r, 8, "2026-11-20T10:00:00")
    _level(r, 60, "2026-11-21T10:00:00")
    assert _state(r) == KEPT


def test_a_copied_log_repeating_stored_lines_is_no_drop():
    r = _old_character()
    _level(r, 2, "2026-12-01T10:00:00")
    assert _state(r) == KEPT
    _level(r, 31, "2026-12-01T14:00:00")
    assert r.resolve("Jane", LAYOUT).nodes == (reg(1), reg(2))


def test_a_drop_leaves_other_characters_alone():
    r = _old_character()
    _level(r, 9, "2026-12-02T10:00:00", "Bob")
    r.feed("passive_alloc", {"id": "reg4"})
    _level(r, 2, "2026-12-05T10:00:00")
    assert r.resolve("Bob", LAYOUT).nodes == (reg(4),)


def test_without_a_time_nothing_is_cleared():
    r = _old_character()
    r.feed("level", {"character": "Jane", "class": "Witch", "level": 2})
    assert _state(r) == KEPT


def _points(r, ts, n=2):
    r.feed("points", {"points": n, "weapon_set": False}, ts=ts)


def test_points_with_no_known_character_make_every_log_incomplete():
    r = Replay()
    _level(r, 2, "2026-12-01T10:00:00", "Bob")
    _level(r, 2, "2026-12-01T10:05:00")
    r.feed("log_opened", {}, ts="2026-12-02T09:00:00")
    _points(r, "2026-12-02T09:10:00")  # a relog, before any level, death or chat line
    _level(r, 3, "2026-12-02T09:20:00")
    assert not r.resolve("Jane", LAYOUT).complete
    assert not r.resolve("Bob", LAYOUT).complete


def test_a_copied_log_counts_points_once():
    r = Replay()
    for _ in range(2):
        r.feed("log_opened", {}, ts="2026-12-01T09:00:00")
        _level(r, 2, "2026-12-01T10:00:00")
        _points(r, "2026-12-01T11:00:00")
    t = r.resolve("Jane", LAYOUT)
    assert (t.points, t.complete) == (2, True)


def test_a_repeated_signal_does_not_take_over_the_next_allocation():
    r = Replay()
    _level(r, 2, "2026-12-01T10:00:00")
    _level(r, 2, "2026-12-01T10:30:00", "Bob")
    _level(r, 2, "2026-12-01T10:00:00")  # copied line
    r.feed("passive_alloc", {"id": "reg1"}, ts="2026-12-01T11:00:00")
    assert r.resolve("Bob", LAYOUT).nodes == (reg(1),)


def test_an_older_log_adds_nothing_to_a_remade_character():
    r = _old_character()
    _level(r, 2, "2026-12-05T10:00:00")
    r.feed("log_opened", {}, ts="2026-11-20T09:00:00")
    _points(r, "2026-11-20T09:30:00")
    _level(r, 8, "2026-11-20T10:00:00")
    r.feed("passive_alloc", {"id": "reg3"}, ts="2026-11-20T11:00:00")
    _points(r, "2026-11-20T11:00:00", 4)
    t = r.resolve("Jane", LAYOUT)
    assert (t.nodes, t.points, t.level, t.complete) == ((), 0, 2, True)


def test_the_same_points_line_twice_in_one_second_makes_the_log_incomplete():
    r = Replay()
    _level(r, 2, "2026-12-01T10:00:00")
    _points(r, "2026-12-01T11:00:00")
    _points(r, "2026-12-01T11:00:00")  # a second grant, or the same line: it can't be told
    assert not r.resolve("Jane", LAYOUT).complete
