"""Lines that count for 0 because of something PoB's Configuration has switched off: the item facts
must name it, or the card would show a bare 0 %. And a line that can't help the build at all is a
true 0 % and must not be blamed on a condition."""

import re

import pytest
from calc.pobhelpers import FIXTURES
from calc.test_second_pass import JANE, Counting, ring

from poecoach.calc.compare import compare, evaluate
from poecoach.calc.engine import NO_SWITCH, EngineError

pytestmark = pytest.mark.pob

RING = "Ring 1"
WITHERED = "multiplierWitheredStackCount"


@pytest.fixture
def jane(pob_client):
    """A caster of damage over time: no hits, no attacks, no minions, no charges."""
    pob_client.load(JANE)
    return pob_client


def ticked(option: str, value: str = 'boolean="true"') -> str:
    return re.sub(r"(<ConfigSet [^>]*>)", rf'\1<Input name="{option}" {value}/>', JANE, count=1)


# line, what it waits for, the Configuration input that makes PoB count it
SHAPES = [
    # an enemy condition PoB shows always, so it isn't listed under the condition's name
    ("against Chilled Enemies", "Enemy:Chilled", "conditionEnemyChilled", None),
    ("against Shocked Enemies", "Enemy:Shocked", "conditionEnemyShocked", None),
    # the same for the player's own
    ("while Shapeshifted", "Shapeshifted", "conditionShapeshifted", None),
    ("if you've used a Warcry Recently", "UsedWarcryRecently", "conditionUsedWarcryRecently", None),
    # a buff with another name in the tab
    ("while you have Arcane Surge", "ArcaneSurge", "buffArcaneSurge", None),
    # a tag that names the player as the actor
    ("while you are stationary", "Stationary", "conditionStationary", 'number="5"'),
    # counts of 0
    ("per Endurance Charge", "EnduranceCharge", "useEnduranceCharges", None),
    ("per Withered Debuff on Enemy", "Enemy:WitheredStack", WITHERED, 'number="5"'),
    # thresholds on a stat and on a count
    ("while you have an Endurance Charge", "EnduranceCharge", "useEnduranceCharges", None),
    ("while you have an Ally in your Presence", "NearbyAlly", "multiplierNearbyAlly", 'number="1"'),
]  # fmt: skip


@pytest.mark.parametrize(("text", "name", "option", "value"), SHAPES)
def test_what_a_line_waits_for_is_named(pob_client, text, name, option, value):
    line = ring(f"40% increased Damage {text}")

    def more_than_nothing():
        with_line, without = (evaluate(pob_client, RING, x) for x in (line, ring("+1 to Strength")))
        return with_line, with_line.dps_pct - without.dps_pct

    pob_client.load(JANE)
    d, gain = more_than_nothing()
    assert (gain, d.new_conditions, d.new_unread) == (0, (name,), ())
    # with the input in the save PoB counts it, and nothing is named any more
    pob_client.load(ticked(option, value or 'boolean="true"'))
    d, gain = more_than_nothing()
    assert gain > 1 and d.new_conditions == ()


def test_the_worn_items_lines_are_named_too(jane):
    from poecoach.calc.compose import apply_overrides

    line = ring("40% increased Damage against Chilled Enemies")
    jane.load(apply_overrides(JANE, {RING: line}))
    assert evaluate(jane, RING, ring("+1 to Strength")).worn_conditions == ("Enemy:Chilled",)


def test_distance_and_rage_on_a_skill_that_hits(pob_client):
    pob_client.load((FIXTURES / "titan_2h.xml").read_text(encoding="utf-8"))
    d = evaluate(
        pob_client,
        RING,
        ring(
            "Projectiles deal 25% increased Damage with Hits against Enemies further than 6m",
            "20% increased Damage while you have at least 31 Rage",
        ),
    )
    assert set(d.new_conditions) == {"enemyDistance", "Rage"}


def test_chilled_enemies_is_what_ticking_it_in_pob_gives(jane):
    text = ring("40% increased Damage against Chilled Enemies")
    fast = jane.eval_item(RING, text, conditions=["Enemy:Chilled"])
    jane.load(ticked("conditionEnemyChilled"))
    slow = jane.eval_item(RING, text)
    assert fast["delta"]["dps"] > 0
    assert (fast["before"], fast["after"]) == (slow["before"], slow["after"])


def test_a_count_has_no_switch(jane):
    """How many charges or stacks? Only the player knows."""
    text = ring("10% increased Damage per Endurance Charge")
    with pytest.raises(EngineError) as e:
        jane.eval_item(RING, text, conditions=["EnduranceCharge"])
    assert e.value.code == NO_SWITCH


@pytest.mark.parametrize(
    "line",
    [
        "40% increased Attack Damage while on Low Life",
        "40% increased Melee Damage while on Low Life",
        "40% increased Damage with Hits against Chilled Enemies",
        "40% increased Attack Damage per Endurance Charge",
        "Minions deal 40% increased Damage while you are on Low Life",
    ],
)
def test_a_line_the_main_skill_cannot_use_waits_for_nothing(jane, line):
    assert evaluate(jane, RING, ring(line)).new_conditions == ()


def test_a_minion_line_is_named_for_a_minion_skill(pob_client):
    pob_client.load((FIXTURES / "minion_skeletons.xml").read_text(encoding="utf-8"))
    text = ring("Minions deal 40% increased Damage while you are on Low Life")
    assert evaluate(pob_client, RING, text).new_conditions == ("LowLife",)


def test_a_line_another_shown_skill_can_use_is_named(jane):
    skills = jane.skills()["skills"]
    hits = next(r for r in skills if r["name"] == "Essence Drain")
    text = ring("40% increased Damage with Hits against Chilled Enemies")
    d = evaluate(jane, RING, text, extras=[(hits["group"], hits["index"])])
    assert d.new_conditions == ("Enemy:Chilled",)


@pytest.mark.parametrize(
    "line",
    [
        "40% increased Damage while Dual Wielding",
        "40% increased Damage while you have at least 500 Strength",
        "40% increased Damage while Unarmed",
        "40% increased Damage while you have no Power Charges",
        "40% increased Damage if you haven't been Hit Recently",
    ],
)
def test_what_pob_works_out_itself_is_no_condition(jane, line):
    assert evaluate(jane, RING, ring(line)).new_conditions == ()


@pytest.mark.parametrize(
    "line",
    [
        "Enemies you Curse have -8% to Chaos Resistance",  # and she does curse them
        "40% increased Damage while you have a Bestial Minion",
    ],
)
def test_a_line_pob_never_counts_is_named_as_such(jane, line):
    """PoB reads it, but nothing in PoB makes it true: a 0 % that no switch can lift."""
    from poecoach.calc.compose import apply_overrides

    d, without = (evaluate(jane, RING, ring(x)) for x in (line, "+1 to Strength"))
    assert (d.dps_pct, d.new_unread, d.new_conditions) == (without.dps_pct, (line,), ())
    jane.load(apply_overrides(JANE, {RING: ring(line)}))
    assert evaluate(jane, RING, ring("+1 to Strength")).worn_unread == (line,)


def test_a_line_pob_never_counts_is_not_named_where_no_skill_could_use_it(jane):
    line = "Adds 11 to 21 Physical Damage to Attacks while you have a Bestial Minion"
    assert evaluate(jane, RING, ring(line)).new_unread == ()  # she has no attacks


def test_a_line_about_an_actor_and_no_condition_is_counted(jane):
    """PoB ties it to the player and nothing else, and does use it."""
    line = "Charms applied to you have 20% increased Effect"
    d = evaluate(jane, RING, ring(line))
    assert (d.new_unread, d.new_conditions) == ((), ())


def test_naming_them_costs_no_call(jane):
    counting = Counting(jane)
    compare(counting, ring("40% increased Damage against Chilled Enemies"), ["Ring 1", "Ring 2"])
    assert counting.calls == 2
