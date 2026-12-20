"""The tree layout file: generated from the worker `tree` reply, read without `tree.lua`."""

import builtins
import json
import time
from pathlib import Path

import pytest

from poecoach.tree.layout import (
    SCHEMA,
    build_layout,
    ensure_layout,
    layout_path,
    layout_stamp,
    load_layout,
)

# A real `tree` op reply trimmed to 12 nodes: a jewel socket, an attribute node, an ascendancy
# notable, a class start, and one art-only node (OnlyImage) that must not reach the file.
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
    assert len(RAW["nodes"]) == 12 and len(ids) == 11 and ONLY_IMAGE not in ids
    assert all(ONLY_IMAGE not in e[:2] for e in out["edges"])
    assert len(out["edges"]) < len(RAW["edges"])  # at least one edge touched the art node
    assert all(e[0] in ids and e[1] in ids for e in out["edges"])


def test_build_layout_keeps_what_the_canvas_and_replay_need():
    nodes = {n["id"]: n for n in build_layout(RAW, "v9")["nodes"]}
    assert sum(1 for n in nodes.values() if n.get("attr")) == 1
    assert sum(1 for n in nodes.values() if n.get("asc")) == 1
    assert sum(1 for n in nodes.values() if n["type"] == "Socket") == 1
    assert sum(1 for n in nodes.values() if n.get("classStart") is not None) == 1
    node = nodes[SOCKET]
    assert {"sid", "name", "g", "o", "oi", "x", "y", "type"} <= node.keys()
    assert "c" not in node  # edges carry the connections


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
    assert len(layout.nodes) == 11 and layout.socket_ids == (SOCKET,)
    assert all(isinstance(g, int) for g in layout.groups) and len(layout.groups) == 4
    assert all(a < b for a, b, _ in layout.edges)
    assert len(layout.bounds) == 4


def test_load_layout_rejects_other_files(tmp_path):
    bad = tmp_path / "t.json"
    bad.write_text(json.dumps({"schema": "other/1"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_layout(bad)
    bad.write_text(json.dumps({"schema": SCHEMA}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_layout(bad)
