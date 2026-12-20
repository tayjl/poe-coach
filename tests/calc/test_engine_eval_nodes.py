"""The worker `eval_nodes` op against the real PoB2 engine (`-m pob`)."""

import re
import time

import pytest
from perf_targets import HOVER_MAX_MS
from pobhelpers import FIXTURES

from poecoach.calc.engine import EngineError, _expected
from poecoach.tree.layout import build_layout, load_layout

pytestmark = pytest.mark.pob

XML = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
STAT_FIELDS = ("Life", "EnergyShield", "Mana", "Str", "Dex", "Int", "TotalEHP")


@pytest.fixture(scope="module")
def tree(pob_client, tmp_path_factory):
    """(adjacency, node info) of the real tree, via the layout file as the app reads it."""
    import json

    path = tmp_path_factory.mktemp("layout") / "tree.json"
    path.write_text(json.dumps(build_layout(pob_client.tree(), "test")), encoding="utf-8")
    layout = load_layout(path)
    adj: dict[int, set[int]] = {}
    for a, b, _ in layout.edges:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    return adj, layout.nodes


@pytest.fixture
def loaded(pob_client):
    pob_client.load(XML)
    return set(_expected(XML)["nodes"])


def neighbours(tree, allocated, want=lambda n: True):
    adj, nodes = tree
    found = {
        n
        for a in allocated
        for n in adj.get(a, ())
        if n not in allocated and not nodes[n].get("asc") and want(nodes[n])
    }
    return sorted(found)


def with_node(xml: str, node_id: int) -> str:
    return re.sub(r'(<Spec [^>]*?nodes=")', rf"\g<1>{node_id},", xml, count=1)


def test_eval_nodes_matches_a_full_reload_and_is_fast(pob_client, loaded, tree):
    node = next(n for n in neighbours(tree, loaded) if tree[1][n]["type"] == "Normal")
    pob_client.eval_nodes(add=[node])  # warm
    started = time.perf_counter()
    preview = pob_client.eval_nodes(add=[node])
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert elapsed_ms <= HOVER_MAX_MS

    before = pob_client.stats()
    reloaded = pob_client.load(with_node(XML, node))
    for key in STAT_FIELDS:
        assert preview["after"][key] == pytest.approx(reloaded[key], rel=1e-6, abs=1e-6), key
        assert preview["delta"][key] == pytest.approx(reloaded[key] - before[key], abs=1e-6), key


def test_a_notable_changes_the_numbers(pob_client, loaded, tree):
    notable = next(n for n in neighbours(tree, loaded) if tree[1][n]["type"] == "Notable")
    delta = pob_client.eval_nodes(add=[notable])["delta"]
    assert any(abs(delta[k]) > 0 for k in STAT_FIELDS)


def test_remove_an_allocated_leaf_node(pob_client, loaded, tree):
    adj, nodes = tree
    leaf = next(
        n
        for n in sorted(loaded)
        if n in nodes
        and nodes[n]["type"] == "Normal"
        and not nodes[n].get("asc")
        and not nodes[n].get("attr")
        and sum(1 for o in adj[n] if o in loaded) == 1
    )
    res = pob_client.eval_nodes(remove=[leaf])
    assert res["before"]["Life"] == pob_client.stats()["Life"]  # the loaded build is untouched
    assert pob_client.eval_nodes(remove=[leaf])["delta"] == res["delta"]


def test_a_path_of_two_connects_through_itself(pob_client, loaded, tree):
    adj, nodes = tree
    for first in neighbours(tree, loaded, lambda n: n["type"] == "Normal"):
        second = next(
            (
                n
                for n in sorted(adj[first])
                if n not in loaded
                and not (adj[n] & loaded)
                and not nodes[n].get("asc")
                and nodes[n]["type"] != "ClassStart"
            ),
            None,
        )
        if second is not None:
            break
    pob_client.eval_nodes(add=[first, second])  # connected through `first`: no error
    with pytest.raises(EngineError, match=f"not_connected: {second}"):
        pob_client.eval_nodes(add=[second])


def test_a_node_that_touches_nothing_is_not_connected(pob_client, loaded, tree):
    adj, nodes = tree
    near = set(neighbours(tree, loaded))
    far = next(
        n
        for n in sorted(nodes)
        if n not in loaded
        and n not in near
        and nodes[n]["type"] == "Normal"
        and not nodes[n].get("asc")
        and not (adj.get(n, set()) & loaded)
    )
    with pytest.raises(EngineError, match=f"not_connected: {far}"):
        pob_client.eval_nodes(add=[far])


def test_bad_requests_are_refused(pob_client, loaded):
    some = next(iter(loaded))
    for kwargs, why in (
        ({}, "needs add, remove or attribute"),
        ({"add": [999999999]}, "unknown_node"),
        ({"add": [some]}, "already_allocated"),
        ({"remove": [999999999]}, "not_allocated"),
    ):
        with pytest.raises(EngineError, match=why):
            pob_client.eval_nodes(**kwargs)


def test_attribute_choice_on_an_allocated_node_swaps_it(pob_client, loaded, tree):
    node = next(n for n in sorted(loaded) if tree[1].get(n, {}).get("attr"))
    after = {
        name: pob_client.eval_nodes(attribute=(node, name))["after"]
        for name in ("Strength", "Dexterity", "Intelligence")
    }
    assert len({(a["Str"], a["Dex"], a["Int"]) for a in after.values()}) == 3


def test_attribute_choice_gives_three_previews(pob_client, loaded, tree):
    node = next(n for n in neighbours(tree, loaded) if tree[1][n].get("attr"))
    deltas = {
        name: pob_client.eval_nodes(add=[node], attribute=(node, name))["delta"]
        for name in ("Strength", "Dexterity", "Intelligence")
    }
    # Each choice adds its own attribute and no other (the tooltip's three numbers).
    assert deltas["Strength"]["Str"] > 0 and deltas["Strength"]["Int"] == 0
    assert deltas["Dexterity"]["Dex"] > 0 and deltas["Dexterity"]["Str"] == 0
    assert deltas["Intelligence"]["Int"] > 0 and deltas["Intelligence"]["Dex"] == 0
    with pytest.raises(EngineError, match="unknown attribute"):
        pob_client.eval_nodes(add=[node], attribute=(node, "Luck"))
