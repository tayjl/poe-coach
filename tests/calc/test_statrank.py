"""Best stats for a slot (decision-engine plan, step 8)."""

import pytest
from calc.pobhelpers import FIXTURES
from calc.test_swaps import _item, _with, _worn

from poecoach.calc.engine import EMPTY_SLOT, EngineError
from poecoach.calc.statrank import MAX_PROBES, rank_stats


def finish(steps):
    """(result, number of steps)."""
    count = 0
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            return stop.value, count
        count += 1


class Fake:
    """An engine whose every line is worth `gain(line)` % DPS."""

    def __init__(self, lines, gain, worn_moves=0.0):
        self.lines, self.gain, self.worn_moves, self.probes = lines, gain, worn_moves, []

    ehp = 1000

    def mod_groups(self, slot, level):
        return [{"group": str(i), "level": 1, "lines": [x]} for i, x in enumerate(self.lines)]

    def eval_item(self, slot, text):
        line = text.split("--------\n")[-1] if not text.endswith("--------") else None
        self.probes.append(line)
        zero = dict.fromkeys(
            ("TotalEHP", "Life", "EnergyShield")
            + tuple(f"{p}{e}Resist" for p in ("", "Missing")
                    for e in ("Fire", "Cold", "Lightning", "Chaos")), 0,
        )  # fmt: skip
        gain = self.worn_moves if line is None else self.gain(line)
        if isinstance(gain, Exception):
            raise gain
        side = zero | {"TotalEHP": self.ehp}
        res = {"before": side | {"dps": 100}, "after": side, "delta": dict(zero)}
        if gain is not None:
            res["delta"]["dps"] = gain
        return res


def test_five_best_first_and_nothing_that_does_not_count():
    gains = {"a": 4, "b": 50, "c": 2.9, "d": -10, "e": None, "f": 6, "g": 7, "h": 8, "i": 9}
    ranking, _ = finish(rank_stats(Fake(gains, gains.get), "Belt", "worn", 50, "levelling"))
    assert [g.lines for g in ranking.gains] == [("b",), ("i",), ("h",), ("g",), ("f",)]
    assert ranking.not_tried == 0


def test_the_cap_and_one_probe_per_step():
    lines = ["17% increased Rarity of Items found", *(f"+{n} to x" for n in range(60))]
    fake = Fake(lines, lambda line: 5)
    steps = rank_stats(fake, "Belt", "worn", 50, "levelling")
    next(steps)  # the list of mods
    for n in range(1, 4):
        next(steps)
        assert len(fake.probes) == n
    ranking, _ = finish(steps)
    assert len(fake.probes) == MAX_PROBES == 40
    assert ranking.not_tried == 60 - 39 and lines[0] not in fake.probes


def test_cannot_tell_without_a_stage_an_item_or_the_same_item():
    def rank(worn="worn", stage="endgame", **kw):
        fake = Fake(["x"], lambda line: 9, **kw)
        return finish(rank_stats(fake, "Belt", worn, 50, stage))[0], len(fake.probes)

    assert rank(stage=None) == rank(worn=" ") == (None, 0)
    # PoB wears something else than the text says: every number would be off
    assert rank(worn_moves=3.0) == rank(worn_moves=None) == (None, 1)


def test_no_ranking_without_ehp_and_no_line_without_a_number():
    fake = Fake(["x"], lambda line: 9)
    fake.ehp = 0
    assert finish(rank_stats(fake, "Belt", "worn", 50, "endgame"))[0] is None
    gains = {"a": EngineError("inf", "no_numbers"), "b": 9}
    ranking, _ = finish(rank_stats(Fake(gains, gains.get), "Belt", "worn", 50, "endgame"))
    assert [g.lines for g in ranking.gains] == [("b",)]


# -- the real engine ---------------------------------------------------------------------------


def real(client, fixture, slot, level, stage):
    xml = (FIXTURES / fixture).read_text(encoding="utf-8")
    client.load(xml)
    before = client.stats(recalc=True)
    ranking, steps = finish(rank_stats(client, slot, _worn(fixture)[slot], level, stage))
    assert client.stats(recalc=True) == before
    assert steps <= MAX_PROBES + 1 and ranking.not_tried == 0
    said = [(g.lines, round(g.dps_pct, 1), round(g.ehp_pct, 1)) for g in ranking.gains]
    print(f"\n{fixture} {slot} ({steps} calls): {said}")
    assert 0 < len(said) <= 5
    assert all(max(abs(g.dps_pct), abs(g.ehp_pct)) >= 3 for g in ranking.gains)
    return [" / ".join(g.lines) for g in ranking.gains]


@pytest.mark.pob
@pytest.mark.parametrize("slot", ["Ring 1", "Weapon 1", "Weapon 2", "Amulet", "Gloves"])
def test_janes_list_has_no_crit(pob_client, slot):
    """A damage-over-time build: crit does nothing for it."""
    lines = real(pob_client, "jane_lich.xml", slot, 50, "levelling")
    assert not [x for x in lines if "Critical" in x]


@pytest.mark.pob
@pytest.mark.parametrize("slot", ["Weapon 1", "Amulet", "Belt"])
def test_the_minion_list_has_minion_levels_near_the_top(pob_client, slot):
    lines = real(pob_client, "minion_skeletons.xml", slot, 100, "endgame")
    assert any("Level of all Minion Skills" in x for x in lines[:2])


@pytest.mark.pob
def test_mod_groups_are_the_slots_own_and_within_the_level(pob_client):
    pob_client.load((FIXTURES / "jane_lich.xml").read_text(encoding="utf-8"))
    high, low = pob_client.mod_groups("Ring 1", 50), pob_client.mod_groups("Ring 1", 10)
    assert all(g["level"] <= 50 for g in high) and all(g["level"] <= 10 for g in low)
    life = [[g["lines"] for g in groups if g["group"] == "IncreasedLife"] for groups in (high, low)]
    assert life[0] != life[1] and len(life[0]) == len(life[1]) == 1
    text = "\n".join(line for g in high for line in g["lines"])
    assert "Movement Speed" not in text and "(" not in text  # no boots mods, no open ranges
    assert "Movement Speed" in str(pob_client.mod_groups("Boots", 50))


@pytest.mark.pob
def test_a_slot_with_nothing_in_it(pob_client):
    xml = (FIXTURES / "minion_skeletons.xml").read_text(encoding="utf-8")
    pob_client.load(xml)  # PoB doesn't know the worn helmet
    with pytest.raises(EngineError) as e:
        pob_client.mod_groups("Helmet", 80)
    assert e.value.code == EMPTY_SLOT
    worn = _worn("minion_skeletons.xml")["Helmet"]
    assert finish(rank_stats(pob_client, "Helmet", worn, 100, "endgame"))[0] is None


@pytest.mark.pob
@pytest.mark.parametrize(("slot", "number"), [("Helmet", "14"), ("Belt", "18"), ("Ring 1", "01")])
def test_a_line_counts_on_a_copied_item_too(pob_client, slot, number):
    """Game copies, one ending in "Corrupted" and one with mod headers."""
    text = _item(number)
    pob_client.load(_with("jane_lich.xml", {slot: text}))
    ranking, _ = finish(rank_stats(pob_client, slot, text, 50, "levelling"))
    assert any("maximum Life" in line for g in ranking.gains for line in g.lines)
