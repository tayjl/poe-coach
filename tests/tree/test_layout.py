"""The tree layout file: generated from the worker `tree` reply, read without `tree.lua`."""

import builtins
import json
import time
from pathlib import Path

import pytest

from poecoach.tree.layout import (
    SCHEMA,
    TreeLayout,
    build_layout,
    ensure_layout,
    layout_path,
    layout_stamp,
    load_layout,
)

# A real `tree` op reply trimmed to 14 nodes: a jewel socket, an attribute node, an ascendancy
# notable, a class start, a locked node, a multiple-choice node, and one art-only node (OnlyImage)
# that must not reach the file.
RAW = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "tree" / "tree_op_trimmed.json").read_text(
        encoding="utf-8"
    )
)
ONLY_IMAGE = next(n["id"] for n in RAW["nodes"] if n["type"] == "OnlyImage")
SOCKET = next(n["id"] for n in RAW["nodes"] if n["type"] == "Socket")


class FakeSource:
    def __init__(self):
        self.calls = []

    def tree(self, version="1_0"):
        self.calls.append(version)
        return RAW


def test_build_layout_drops_art_only_nodes_and_their_edges():
    out = build_layout(RAW, "v9")
    ids = {n["id"] for n in out["nodes"]}
    assert out["schema"] == SCHEMA and out["engine"] == "v9" and out["treeVersion"] == "1_0"
    assert len(RAW["nodes"]) == 14 and len(ids) == 13 and ONLY_IMAGE not in ids
    assert all(ONLY_IMAGE not in e[:2] for e in out["edges"])
    assert len(out["edges"]) < len(RAW["edges"])  # at least one edge touched the art node
    assert all(e[0] in ids and e[1] in ids for e in out["edges"])


def test_build_layout_keeps_what_the_canvas_and_replay_need():
    nodes = {n["id"]: n for n in build_layout(RAW, "v9")["nodes"]}
    assert sum(1 for n in nodes.values() if n.get("attr")) == 1
    assert sum(1 for n in nodes.values() if n.get("asc")) == 2
    assert sum(1 for n in nodes.values() if n["type"] == "Socket") == 1
    assert sum(1 for n in nodes.values() if n.get("classStart") is not None) == 1
    node = nodes[SOCKET]
    assert {"sid", "name", "g", "o", "oi", "x", "y", "type"} <= node.keys()
    assert "c" not in node  # edges carry the connections


def test_stat_texts_and_marks_reach_the_loaded_layout(tmp_path):
    nodes = load_layout(ensure_layout(FakeSource(), tmp_path, "v1")).nodes
    assert nodes[479]["locked"] == 1 and "choice" not in nodes[479]
    assert nodes[37]["choice"] == 1 and "locked" not in nodes[37]
    assert len(nodes[37]["stats"]) == 3 and all(isinstance(s, str) for s in nodes[37]["stats"])
    assert "locked" not in nodes[SOCKET] and "choice" not in nodes[SOCKET]
    start = next(n for n in nodes.values() if n["type"] == "ClassStart")
    assert "stats" not in start  # no text: the key is left out


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"[]",
        b"\xff\xfe",
        b'{"schema":"poecoach/tree-layout/1","engine":"v1","treeVersion":"1_0",'
        b'"bounds":[0,0,1,1],"groups":{},"nodes":[],"edges":[]}',
        b'{"schema":"poecoach/tree-layout/2","engine":"v1","treeVersion":"1_0",'
        b'"bounds":[0,0,1,1],"groups":{},"nodes":[],"edges":[]}',
        b'{"schema":"poecoach/tree-layout/3","engine":"v1","nodes":[',
        b'{"schema":"poecoach/tree-layout/3","engine":"v1","treeVersion":"1_0",'
        b'"bounds":[0,0,1,1],"groups":[],"nodes":[],"edges":[]}',
    ],
    ids=["empty", "list", "binary", "old-schema", "schema-2", "truncated", "wrong-shape"],
)
def test_an_old_or_broken_file_is_no_layout_until_rewritten(tmp_path, content):
    path = layout_path(tmp_path, "1_0")
    path.write_bytes(content)
    with pytest.raises(ValueError):
        load_layout(path)
    src = FakeSource()
    ensure_layout(src, tmp_path, "v1")
    assert src.calls == ["1_0"] and load_layout(path).engine == "v1"


def test_arc_centres_reach_the_loaded_layout_and_other_edges_have_none(tmp_path):
    ids = [n["id"] for n in RAW["nodes"] if n["type"] != "OnlyImage"][:3]
    a, b, c = sorted(ids)

    class Curved:
        def tree(self, version="1_0"):
            return {**RAW, "edges": [[a, b, 0], [b, c, 2147483647]], "arcs": [[a, b, 1.5, -2.0]]}

    layout = load_layout(ensure_layout(Curved(), tmp_path, "v1"))
    assert layout.edges == ((a, b, 0), (b, c, 2147483647))
    assert layout.arcs == {(a, b): (1.5, -2.0)}
    assert TreeLayout("v1", "1_0", (0, 0, 0, 0), {}, {}, ()).arcs == {}


def test_ensure_layout_writes_once_and_rewrites_when_the_stamp_differs(tmp_path):
    src = FakeSource()
    path = ensure_layout(src, tmp_path, "v1")
    assert path == layout_path(tmp_path, "1_0") == tmp_path / "tree-1_0.json"
    assert layout_stamp(path) == "v1" and src.calls == ["1_0"]

    ensure_layout(src, tmp_path, "v1")
    assert src.calls == ["1_0"]  # same stamp: the worker is not even asked

    ensure_layout(src, tmp_path, "v2")
    assert src.calls == ["1_0", "1_0"] and layout_stamp(path) == "v2"
    assert [p.name for p in tmp_path.iterdir()] == ["tree-1_0.json"]  # no temp file left


def test_a_failed_write_keeps_the_old_file(tmp_path):
    ensure_layout(FakeSource(), tmp_path, "v1")

    class Broken:
        def tree(self, version="1_0"):
            raise OSError("worker gone")

    with pytest.raises(OSError):
        ensure_layout(Broken(), tmp_path, "v2")
    assert layout_stamp(layout_path(tmp_path, "1_0")) == "v1"


def test_layout_stamp_of_a_missing_or_foreign_file(tmp_path):
    assert layout_stamp(tmp_path / "nope.json") is None
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    assert layout_stamp(tmp_path / "x.json") is None


def test_load_layout_is_fast_and_never_opens_tree_lua(tmp_path, monkeypatch):
    path = ensure_layout(FakeSource(), tmp_path, "v1")
    opened: list[str] = []
    real_open = builtins.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    started = time.perf_counter()
    layout = load_layout(path)
    elapsed = time.perf_counter() - started
    monkeypatch.undo()

    assert elapsed <= 0.1
    assert not any(p.endswith("tree.lua") for p in opened)
    assert layout.engine == "v1" and layout.tree_version == "1_0"
    assert len(layout.nodes) == 13 and layout.socket_ids == (SOCKET,)
    assert all(isinstance(g, int) for g in layout.groups) and len(layout.groups) == 6
    assert all(a < b for a, b, _ in layout.edges)
    assert len(layout.bounds) == 4


def test_a_reply_without_arcs_is_never_cached(tmp_path):
    class NoArcs:
        def tree(self, version="1_0"):
            return {k: v for k, v in RAW.items() if k != "arcs"}

    with pytest.raises(KeyError):
        ensure_layout(NoArcs(), tmp_path, "v1")
    assert list(tmp_path.iterdir()) == []


_NODES = [{"id": 1, "type": "Normal", "x": 0, "y": 0}, {"id": 2, "type": "Normal", "x": 1, "y": 1}]


@pytest.mark.parametrize(
    "broken",
    [
        {"arcs": [[1, 2, None, None]]},
        {"arcs": [[1, 2, 0.5, "b"]]},
        {"nodes": [_NODES[0], {"id": 2, "type": "Normal", "y": 1}]},
        {"nodes": [_NODES[0], {"id": 2, "type": "Normal", "x": 1}]},
        {"nodes": [_NODES[0], {"id": 2, "type": "Normal", "x": None, "y": 1}]},
        {"edges": [[1, 9, 0]]},
        {"edges": [[9, 2, 0]]},
    ],
)
def test_load_layout_refuses_what_the_canvas_cannot_draw(tmp_path, broken):
    good = {
        "schema": SCHEMA,
        "engine": "v1",
        "treeVersion": "1_0",
        "bounds": [0, 0, 1, 1],
        "groups": {},
        "nodes": _NODES,
        "edges": [[1, 2, 3]],
        "arcs": [[1, 2, 0.5, 0]],
    }
    path = tmp_path / "t.json"
    path.write_text(json.dumps(good), encoding="utf-8")
    assert load_layout(path).arcs == {(1, 2): (0.5, 0)}
    path.write_text(json.dumps(good | broken), encoding="utf-8")
    with pytest.raises(ValueError):
        load_layout(path)


def test_very_deep_json_is_a_broken_file_and_is_rewritten(tmp_path):
    path = layout_path(tmp_path, "1_0")
    path.write_text('{"engine":"v1","schema":' + "[" * 200_000, encoding="utf-8")
    with pytest.raises(ValueError):
        load_layout(path)
    ensure_layout(FakeSource(), tmp_path, "v1")
    assert load_layout(path).engine == "v1"


def test_load_layout_rejects_other_files(tmp_path):
    bad = tmp_path / "t.json"
    bad.write_text(json.dumps({"schema": "other/1"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_layout(bad)
    bad.write_text(json.dumps({"schema": SCHEMA}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_layout(bad)
