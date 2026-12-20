"""The worker `tree` op against the real PoB2 engine (`-m pob`)."""

import time

import pytest
from perf_targets import TREE, TREE_OP_MAX_S

from poecoach.calc.engine import EngineError

pytestmark = pytest.mark.pob


def test_tree_layout_counts_and_speed(pob_client):
    pob_client.tree()  # boots the worker (2-3 s) so the timing below is the op alone
    started = time.perf_counter()
    tree = pob_client.tree()
    elapsed = time.perf_counter() - started

    assert elapsed <= TREE_OP_MAX_S
    assert len(tree["nodes"]) == TREE["nodes"]
    assert len(tree["edges"]) == TREE["edges"]
    assert sum(1 for n in tree["nodes"] if n["type"] == "OnlyImage") == TREE["only_image"]
    assert sum(1 for e in tree["edges"] if e[2] != 0) == TREE["arcs"]
    assert tree["version"] == "1_0"
    assert tree["image_opens"] == 0  # the op itself never opens TreeData art
    xs = [n["x"] for n in tree["nodes"]]
    assert tree["bounds"][0] <= min(xs) and max(xs) <= tree["bounds"][2]


def test_tree_rejects_a_bad_version(pob_client):
    with pytest.raises(EngineError, match="bad tree version"):
        pob_client.tree("../x")
