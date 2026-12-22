from poecoach.core.history import LevelHistory, LevelPoint, level_history


def _ts(n: int) -> str:
    return f"2026-12-22T10:{n:02d}:00"


def _level(n: int, level: object) -> tuple[str, str, dict]:
    return _ts(n), "level", {"character": "A", "class": "Witch", "level": level, "ascendancy": None}


def _death(n: int) -> tuple[str, str, dict]:
    return _ts(n), "death", {"character": "A"}


def _levels(history: LevelHistory) -> list[int]:
    return [p.level for p in history.points]


def test_normal_run():
    h = level_history([_level(1, 2), _death(2), _level(3, 3)])
    assert h == LevelHistory((LevelPoint(_ts(1), 2), LevelPoint(_ts(3), 3)), (_ts(2),), True)


def test_gap_in_levels_and_late_start():
    h = level_history([_level(1, 14), _level(2, 20)])
    assert _levels(h) == [14, 20]
    assert not h.from_start


def test_reused_name_keeps_only_after_the_last_drop():
    rows = [_level(1, 40), _level(2, 10), _level(3, 11), _level(4, 2), _level(5, 3)]
    h = level_history(rows)
    assert h.points == (LevelPoint(_ts(4), 2), LevelPoint(_ts(5), 3))
    assert h.from_start


def test_deaths_before_the_drop_are_removed():
    rows = [_death(1), _level(2, 30), _death(3), _level(4, 2), _death(5)]
    h = level_history(rows)
    assert h.deaths == (_ts(5),)
    assert _levels(h) == [2]


def test_repeated_level_keeps_the_first_time():
    h = level_history([_level(1, 2), _level(2, 2), _level(3, 3)])
    assert h.points == (LevelPoint(_ts(1), 2), LevelPoint(_ts(3), 3))


def test_deaths_with_no_levels():
    h = level_history([_death(1), _death(2)])
    assert h == LevelHistory(deaths=(_ts(1), _ts(2)))


def test_empty_input():
    assert level_history([]) == LevelHistory()


def test_malformed_payloads_are_skipped():
    rows = [
        (_ts(1), "level", {}),
        _level(2, None),
        _level(3, "5"),
        _level(4, True),
        (_ts(5), "level", None),
        (_ts(6), "death", ["A"]),
        _level(7, 2),
    ]
    assert level_history(rows) == LevelHistory((LevelPoint(_ts(7), 2),), (), True)
