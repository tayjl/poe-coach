import pytest

from poecoach.core.mainskill import MainSkill, SkillDps, choose, listing


def skill(
    group, name, value=100.0, unit="per_s", supports=0, index=1, granted=False, triggered=False
):
    if isinstance(supports, int):
        supports = tuple(f"s{i}" for i in range(supports))
    return SkillDps(
        group,
        index,
        name,
        name,
        value=value,
        unit=unit if value else None,
        supports=supports,
        granted=granted,
        triggered=triggered,
    )


def stored(name, *supports):
    return {"id": name, "name": name, "supports": list(supports)}


def test_empty_list_is_none():
    assert choose([], None, None, None) == MainSkill("none")


def test_level_one_without_skills():
    # A new character: at most a default attack that PoB gives no number for.
    attack = skill(1, "Mace Strike", value=None, granted=True)
    assert choose([attack], (1, 1), 1, None) == MainSkill("none")


def test_zero_is_no_number():
    assert choose([skill(1, "Spark", value=0)], (1, 1), 1, None).state == "none"


def test_marked_gem_skill_wins_over_the_highest_number():
    main, big = skill(1, "Ice Shot", 10, supports=4), skill(2, "Snipe", 999, supports=1)
    result = choose([main, big], (1, 1), None, None)
    assert (result.state, result.main) == ("auto", main)
    assert result.options == (main, big)


def test_marked_by_group_and_index():
    first, second = skill(1, "A"), skill(1, "B", index=2)
    assert choose([first, second], (1, 2), None, None).main == second


def test_exception_asks_when_the_mark_is_pobs_guess():
    main = skill(1, "Arc", 10, supports=2)
    result = choose([main, skill(2, "Spark", 20, supports=2)], (1, 1), 1, None)
    assert (result.state, result.main) == ("ask", None)


def test_exception_counts_dot_and_per_s_as_one_kind():
    main = skill(1, "Arc", 10)
    assert choose([main, skill(2, "Vine", 20, "dot")], (1, 1), 1, None).state == "ask"


def test_exception_does_not_fire():
    main = skill(1, "Arc", 10, supports=2)
    for other, guess in (
        (skill(2, "Spark", 20, supports=2), 2),  # the mark is not PoB's guess
        (skill(2, "Spark", 20, supports=2), None),
        (skill(2, "Spark", 20, supports=1), 1),  # fewer supports
        (skill(2, "Spark", 10, supports=2), 1),  # not higher
        (skill(2, "Sunder", 20, "per_use", supports=2), 1),
        (skill(2, "Hound", 20, "per_minion", supports=2), 1),
        (skill(2, "Tree", 20, supports=2, granted=True), 1),
    ):
        result = choose([main, other], (1, 1), guess, None)
        assert (result.state, result.main) == ("auto", main), (other, guess)


def test_unmarkable_mark_asks():
    others = [skill(2, "Rapid Shot", 50), skill(3, "Glacial Bolt", 5)]
    for mark in (
        skill(1, "Tree buff", granted=True),
        skill(1, "Comet", triggered=True),
        skill(1, "Spectre", value=None),
    ):
        assert choose([mark, *others], (1, 1), None, None).state == "ask", mark
    assert choose(others, None, None, None).state == "ask"


def test_one_other_number_beside_an_unnumbered_mark_asks():
    for only in (skill(2, "Spark"), skill(2, "Mace Strike", granted=True)):
        result = choose([skill(1, "Spectre", value=None), only], (1, 1), 1, None)
        assert (result.state, result.main, result.options) == ("ask", None, (only,))


def test_one_number_without_a_mark_asks():
    assert choose([skill(1, "Spark")], None, None, None).state == "ask"


def test_fewest_extra_supports_break_a_tie():
    plain = skill(1, "Ice Shot", supports=("a",))
    more = skill(2, "Ice Shot", supports=("a", "b"))
    for want, expected in ((("a",), plain), (("a", "b"), more)):
        for listed in ([plain, more], [more, plain]):
            result = choose(listed, None, None, [stored("Ice Shot", *want)])
            assert (result.state, result.main) == ("chosen", expected), want


def test_identical_twins_with_equal_numbers_take_the_first_in_save_order():
    first = skill(1, "Ice Shot", supports=("a", "b"))
    twin = skill(3, "Ice Shot", supports=("b", "a"))
    result = choose([twin, first], None, None, [stored("Ice Shot", "a", "b")])
    assert (result.state, result.main) == ("chosen", first)


@pytest.mark.parametrize("other", [{"value": 99.0}, {"unit": "per_use"}, {"value": None}])
def test_identical_twins_with_different_numbers_are_missing(other):
    twins = [skill(1, "Ice Shot", supports=("a",)), skill(2, "Ice Shot", supports=("a",), **other)]
    assert choose(twins, None, None, [stored("Ice Shot", "a")]).state == "missing"


def test_only_triggered_number_is_not_chosen():
    result = choose([skill(1, "Comet", triggered=True)], (1, 1), 1, None)
    assert (result.state, result.main) == ("ask", None)


def test_options_order_ignores_value():
    tree = skill(1, "Tree", 900, supports=5, granted=True)
    low = skill(2, "Low", 1, supports=3)
    high = skill(3, "High", 800, "per_use", supports=1)
    later = skill(4, "Later", 999, supports=1)
    result = choose([later, tree, high, low], None, None, None)
    assert result.options == (low, high, later, tree)


def three_groups():
    return [
        skill(1, "Ice Shot", supports=("a",)),
        skill(2, "Ice Shot", supports=("a", "b", "c")),
        skill(3, "Ice Shot", supports=("d",)),
    ]


def test_three_groups_with_one_id_take_the_most_shared_supports():
    groups = three_groups()
    result = choose(groups, (1, 1), 1, [stored("Ice Shot", "a", "b")])
    assert (result.state, result.main) == ("chosen", groups[1])


def test_tied_supports_are_missing():
    for supports in (("z",), ()):
        result = choose(three_groups(), (1, 1), 1, [stored("Ice Shot", *supports)])
        assert (result.state, result.main, result.missing) == ("missing", None, "Ice Shot")
        assert len(result.options) == 3


def test_moved_group_keeps_the_choice():
    moved = skill(7, "Spark", supports=("a",))
    result = choose([skill(1, "Arc"), moved], (1, 1), None, [stored("Spark", "a")])
    assert (result.state, result.main) == ("chosen", moved)


def test_vanished_main_is_missing_and_keeps_no_extras():
    result = choose([skill(1, "Arc")], (1, 1), None, [stored("Spark"), stored("Arc")])
    assert (result.state, result.main, result.extras, result.missing) == (
        "missing",
        None,
        (),
        "Spark",
    )


def test_vanished_main_with_an_empty_list():
    assert choose([], None, None, [stored("Spark")]) == MainSkill("missing", missing="Spark")


def test_vanished_extra_is_dropped_and_named():
    main, extra = skill(1, "Spark"), skill(2, "Arc")
    result = choose([main, extra], None, None, [stored("Spark"), stored("Snipe"), stored("Arc")])
    assert (result.state, result.main, result.extras) == ("chosen", main, (extra,))
    assert result.missing == "Snipe"


def test_extra_never_repeats_the_main():
    left = skill(1, "Ice Shot", supports=("a",))
    result = choose([left], None, None, [stored("Ice Shot", "a"), stored("Ice Shot", "b")])
    assert (result.main, result.extras, result.missing) == (left, (), "Ice Shot")


def test_chosen_skill_without_a_number_stays_chosen():
    result = choose([skill(1, "Spark", value=0)], None, None, [stored("Spark")])
    assert (result.state, result.main.value, result.options) == ("chosen", None, ())


def test_empty_stored_choice_is_automatic():
    assert choose([skill(1, "Spark")], (1, 1), None, []).state == "auto"


def test_twins_with_other_numbers_break_the_tie_by_position():
    one, two = skill(1, "Arc", 10, supports=1), skill(2, "Arc", 20, supports=1)
    want = stored("Arc", "s0") | {"group": 2, "index": 1}
    assert choose([one, two], None, None, [want]).main == two
    assert choose([one, two], None, None, [stored("Arc", "s0")]).state == "missing"  # old row


def test_position_counts_only_with_the_same_supports():
    one, two = skill(1, "Arc", 10, supports=1), skill(2, "Arc", 20, supports=1)
    want = stored("Arc", "gone") | {"group": 2, "index": 1}
    assert choose([one, two], None, None, [want]).state == "missing"


def _save(*groups, main=1):
    body = "".join(
        "<Skill>"
        + "".join(f'<Gem skillId="{i}" gemId="{g}" nameSpec="{n}"/>' for i, g, n in gems)
        + "</Skill>"
        for gems in groups
    )
    build = f'<Build mainSocketGroup="{main}"/>'
    return f"<PathOfBuilding2>{build}<Skills>{body}</Skills></PathOfBuilding2>"


def _row(group, sid, name, **kw):
    return {"group": group, "index": 1, "id": sid, "name": name, "value": 5.0, "unit": "per_s"} | kw


ARC = ("ArcPlayer", "Gems/SkillGemArc", "Arc")
ADD = ("AddPlayer", "Gems/SupportGemAdd", "Add")


@pytest.mark.parametrize("name", ["", "Curse {0}", "Totem %s"])
def test_an_unreadable_name_falls_back_to_the_gem_then_the_id(name):
    rows = [_row(1, "ArcPlayer", name, saved=1), _row(1, "Unlisted", name, saved=1, index=2)]
    got = listing({"skills": rows}, _save([ARC]))
    assert [s.name for s in got.skills] == ["Arc", "Unlisted"]


def test_the_guess_is_the_first_group_with_the_most_gems():
    xml = _save([ARC], [ARC, ADD], [ARC, ADD])
    got = listing({"skills": [], "enemy": None}, xml)
    assert got.guess == 2
    assert listing({"skills": []}, _save()).guess == 1


def test_positions_are_the_saves_after_pob_drops_and_adds_groups():
    # PoB dropped the save's first group and appended one of its own
    rows = [_row(1, "ArcPlayer", "Arc", saved=2), _row(2, "GrantPlayer", "Grant")]
    got = listing({"skills": rows}, _save([ADD], [ARC, ADD], main=2))
    assert [(s.group, s.supports) for s in got.skills] == [
        (2, ("Gems/SupportGemAdd",)),
        (3, ()),
    ]
    assert got.engine_groups == {2: 1, 3: 2}
