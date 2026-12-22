import pytest

from poecoach.core.models import BuildStats, QuestRow, SlotView
from poecoach.core.next_steps import next_steps


def stats(**kw) -> BuildStats:
    return BuildStats(**{"str_": 50, "dex": 50, "int_": 50, **kw})


def quest(kind="stat", value="not_done", reached=True, key="q") -> QuestRow:
    return QuestRow(key, 1, "Area", f"Area: {key}", kind, value, reached=reached)


def slot(name="Gloves", hit=0, missing=0, **kw) -> SlotView:
    return SlotView(
        slot=name,
        label=name,
        mods_hit=tuple(f"h{i}" for i in range(hit)),
        mods_missing=tuple(f"m{i}" for i in range(missing)),
        **{"source": "captured", "rarity": "RARE", **kw},
    )


def one(*args):
    (step,) = next_steps(*args)
    return step.kind, step.count, step.label, step.target


# --- attribute ---


def test_attribute_short_shows_the_largest_gap():
    s = stats(req={"str": 51, "dex": 52})
    assert one(s, [], []) == ("attribute", "2", "dex short", "stat:dex")


@pytest.mark.parametrize("req", [{}, {"dex": 50}, {"dex": 10}])
def test_attribute_met_or_not_required_is_skipped(req):
    assert next_steps(stats(req=req), [], []) == ()


@pytest.mark.parametrize(
    ("req", "label"),
    [({"int": 55, "dex": 55, "str": 55}, "str short"), ({"int": 55, "dex": 55}, "dex short")],
)
def test_attribute_tie(req, label):
    assert next_steps(stats(req=req), [], [])[0].label == label


# --- resist ---


def test_resist_shows_the_largest_gap():
    s = stats(res_missing={"fire": 5, "cold": 12.0})
    assert one(s, [], []) == ("resist", "−12%", "cold resist", "stat:cold")


@pytest.mark.parametrize("missing", [{}, {"fire": 0}, {"chaos": 60}])
def test_resist_capped_or_only_chaos_is_skipped(missing):
    assert next_steps(stats(res_missing=missing), [], []) == ()


def test_resist_one_point_and_tie():
    s = stats(res_missing={"lightning": 1, "cold": 1, "fire": 1})
    assert one(s, [], []) == ("resist", "−1%", "fire resist", "stat:fire")


# --- quests ---


def test_quest_rewards_counts_untaken_stat_and_choice():
    rows = [quest(), quest("choice", "None"), quest("stat", "done"), quest("choice", "+5%")]
    assert one(None, [], rows) == ("quests", "2", "quest rewards", "tab:progress")
    assert next_steps(None, [], rows)[0].tooltip.startswith("Not marked as taken")


@pytest.mark.parametrize(
    "row",
    [quest(reached=False), quest("points"), quest("stat", "done"), quest("choice", "+5%")],
)
def test_quest_rewards_skips(row):
    assert next_steps(None, [], [row]) == ()


# --- guide stats ---


def test_guide_stats_most_missing_then_fewest_hit_then_slot_order():
    most = [slot("Helmet", missing=1), slot("Gloves", missing=2)]
    assert one(None, most, []) == ("guide_stats", "0/2", "guide stats", "slot:Gloves")
    fewest = [slot("Helmet", hit=2, missing=2), slot("Gloves", hit=1, missing=2)]
    assert one(None, fewest, [])[1::2] == ("1/3", "slot:Gloves")
    order = [slot("Helmet", missing=1), slot("Gloves", missing=1)]
    assert one(None, order, [])[3] == "slot:Helmet"


@pytest.mark.parametrize(
    "view",
    [
        slot(hit=2),  # nothing missing
        slot(),  # no guide, or no readable guide mods
        slot(missing=2, rarity="UNIQUE"),
        slot("Weapon 1 Swap", missing=2, weapon_set=2),
        slot("Weapon 1 Set 3", missing=2, weapon_set=3),
    ],
)
def test_guide_stats_skips(view):
    assert next_steps(None, [view], []) == ()


def test_guide_stats_counts_the_main_weapon():
    assert one(None, [slot("Weapon 1", missing=1, weapon_set=1)], [])[3] == "slot:Weapon 1"


# --- gear not read ---


def test_unread_counts_non_weapon_slots():
    views = [
        slot("Weapon 2", source="unknown", weapon_set=1),
        slot("Helmet", source="unknown"),
        slot("Gloves", source="pob"),
        slot("Boots", source="unknown"),
    ]
    assert one(None, views, []) == ("unread", "2", "slots not read", "slot:Helmet")


def test_unread_skips_read_and_weapon_slots():
    views = [slot(), slot("Weapon 1 Swap", source="unknown", weapon_set=2)]
    assert next_steps(None, views, []) == ()


# --- together ---

ALL_SLOTS = [slot(missing=2), slot("Helmet", source="unknown")]
ALL_STATS = stats(req={"dex": 52}, res_missing={"fire": 12})


def test_fixed_order_and_limit_of_three():
    steps = next_steps(ALL_STATS, ALL_SLOTS, [quest()])
    assert [s.kind for s in steps] == ["attribute", "resist", "quests"]


def test_no_stats_drops_the_first_two_rules():
    steps = next_steps(None, ALL_SLOTS, [quest()])
    assert [s.kind for s in steps] == ["quests", "guide_stats", "unread"]


def test_no_guide_drops_guide_stats():
    steps = next_steps(None, [slot(), slot("Helmet", source="unknown")], [quest()])
    assert [s.kind for s in steps] == ["quests", "unread"]


def test_nothing_to_do():
    assert next_steps(None, [], []) == ()
    assert next_steps(stats(), [slot()], [quest("stat", "done")]) == ()


def test_labels_are_three_words_or_fewer():
    steps = next_steps(ALL_STATS, [], []) + next_steps(None, ALL_SLOTS, [quest()])
    assert len(steps) == 5
    assert all(len(s.label.split()) <= 3 for s in steps)
