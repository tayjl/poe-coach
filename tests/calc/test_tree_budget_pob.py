"""F8 (PoB2 `Build.lua` EstimatePlayerProgress) on real builds against the real tree (`-m pob`)."""

from pathlib import Path

import pytest

from poecoach.ingest.pobxml import read_pob_xml, read_spec
from poecoach.tree.budget import (
    budget,
    estimate_level,
    max_points,
    shared_weapon_set_points,
)
from poecoach.tree.layout import TreeLayout, build_layout

pytestmark = pytest.mark.pob

POB = Path(__file__).parents[1] / "fixtures" / "pob"


@pytest.fixture(scope="module")
def layout(pob_client):
    raw = build_layout(pob_client.tree(), "test")
    nodes = {n["id"]: n for n in raw["nodes"]}
    edges = tuple((a, b, o) for a, b, o in raw["edges"])
    return TreeLayout("test", "1_0", tuple(raw["bounds"]), {}, nodes, edges)


def _counts(layout, name):
    xml = (POB / f"{name}.xml").read_text(encoding="utf-8")
    spec = read_spec(xml)
    assert spec is not None
    nodes = [layout.nodes[i] for i in spec.nodes if i in layout.nodes]
    regular = sum(1 for n in nodes if not n.get("asc") and n["type"] != "ClassStart")
    asc = sum(1 for n in nodes if n.get("asc") and not n.get("ascStart"))
    ws = [len(spec.weapon_sets.get(s, ())) for s in (1, 2)]
    return read_pob_xml(xml).level, regular, asc, ws


# (build, regular nodes, ascendancy nodes, weapon-set counts, PoB's estimated level, act)
CASES = [
    ("jane_lich", 63, 4, [8, 0], 51, 5),
    ("titan_2h", 119, 8, [0, 0], 96, 7),
    ("guide_two_sets", 63, 4, [8, 0], 51, 5),
]


@pytest.mark.parametrize(("name", "regular", "asc", "ws", "level", "act"), CASES)
def test_estimate_level_matches_pob_on_fixture_builds(layout, name, regular, asc, ws, level, act):
    _lvl, got_regular, got_asc, got_ws = _counts(layout, name)
    assert (got_regular, got_asc, got_ws) == (regular, asc, ws)
    assert estimate_level(regular, shared_weapon_set_points(ws)) == (level, act)


def test_max_points_is_99_plus_every_weapon_set_quest():
    assert max_points() == 123 and max_points(extra=2) == 125


def test_the_lich_shaped_budget_is_exact_on_the_real_build(layout):
    """Level 50, 14 logged points: 63 of 63, nothing unspent, nothing over."""
    level, regular, asc, _ws = _counts(layout, "jane_lich")
    b = budget(level, 14, 0, regular, asc)
    assert (b.points_total, b.points_used, b.unspent, b.over_budget) == (63, 63, 0, 0)
