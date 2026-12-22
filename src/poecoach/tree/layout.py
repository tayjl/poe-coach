"""The passive tree's layout as one JSON file per tree version in the app data. No Qt.

The engine's worker `tree` op produces it once, at the end of an engine install or upgrade; from
then on the app only reads this file (never `tree.lua`, which takes about 1 s and 127 MB to
parse). Positions and edges are data from PoB2 (MIT) and GGG; no art is read or shipped.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

SCHEMA = "poecoach/tree-layout/3"
_STAMP = re.compile(rb'"engine":\s*"([^"]*)"')


class _TreeSource(Protocol):
    def tree(self, version: str = ...) -> dict[str, Any]: ...


@dataclass(frozen=True)
class TreeLayout:
    engine: str
    tree_version: str
    bounds: tuple[float, float, float, float]  # min_x, min_y, max_x, max_y
    groups: dict[int, tuple[float, float]]
    nodes: dict[int, dict[str, Any]]  # id -> {sid, name, x, y, type, stats?, locked?, choice?, ..}
    edges: tuple[tuple[int, int, int], ...]  # (low id, high id, orbit)
    # edge -> circle centre; draw the shorter arc. An edge not listed here is not an arc.
    arcs: dict[tuple[int, int], tuple[float, float]] = field(default_factory=dict)

    @property
    def socket_ids(self) -> tuple[int, ...]:
        """Jewel socket nodes, in id order."""
        return tuple(sorted(i for i, n in self.nodes.items() if n["type"] == "Socket"))


def layout_path(data_dir: Path, tree_version: str) -> Path:
    return data_dir / f"tree-{tree_version}.json"


def build_layout(tree: dict[str, Any], engine: str) -> dict[str, Any]:
    """The file's content from a worker `tree` reply. Art-only nodes (`OnlyImage`) and their
    edges are dropped, so nothing is drawn or hit-tested for them."""
    nodes = []
    for n in tree["nodes"]:
        if n["type"] == "OnlyImage":
            continue
        node = {k: n[k] for k in ("id", "sid", "name", "g", "o", "oi", "x", "y", "type") if k in n}
        if n.get("attr"):
            node["attr"] = 1
        if n.get("asc"):
            node["asc"] = n["asc"]
        if n.get("ascStart"):
            node["ascStart"] = 1
        if n.get("classStart") is not None:
            node["classStart"] = n["classStart"]
        if n.get("stats"):
            node["stats"] = n["stats"]
        if n.get("locked"):
            node["locked"] = 1
        if n.get("choice"):
            node["choice"] = 1
        if n.get("free"):
            node["free"] = 1
        nodes.append(node)
    kept = {n["id"] for n in nodes}
    return {  # `engine` first: the stamp is read from the first bytes of the file
        "schema": SCHEMA,
        "engine": engine,
        "treeVersion": tree["version"],
        "bounds": tree["bounds"],
        "groups": tree["groups"],
        "nodes": nodes,
        "edges": [e for e in tree["edges"] if e[0] in kept and e[1] in kept],
        "arcs": [a for a in tree["arcs"] if a[0] in kept and a[1] in kept],
    }


def layout_stamp(path: Path) -> str | None:
    """The engine tag the file was made from, or None if it is missing or unreadable."""
    try:
        with path.open("rb") as f:
            head = f.read(256)
    except OSError:
        return None
    m = _STAMP.search(head)
    return m.group(1).decode("utf-8", "replace") if m else None


def ensure_layout(source: _TreeSource, data_dir: Path, engine: str, version: str = "1_0") -> Path:
    """Write `tree-<version>.json` unless a readable one carries this engine's stamp. Atomic.
    Raises whatever `source.tree()` raises (EngineError) and OSError from the write."""
    path = layout_path(data_dir, version)
    if layout_stamp(path) == engine:
        # an old schema or a broken body carries the stamp too
        with contextlib.suppress(OSError, ValueError):
            load_layout(path)
            return path
    content = build_layout(source.tree(version), engine)
    data_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tree-", suffix=".tmp", dir=data_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(content, f, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def load_layout(path: Path) -> TreeLayout:
    """Read a layout file; ValueError if it is not one of ours."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["schema"] != SCHEMA:
            raise ValueError(f"unknown tree layout schema {data['schema']!r}")
        nodes = {n["id"]: n for n in data["nodes"]}
        edges = tuple((e[0], e[1], e[2]) for e in data["edges"])
        arcs = {(a, b): (x, y) for a, b, x, y in data["arcs"]}
        points = [(n["x"], n["y"]) for n in nodes.values()] + list(arcs.values())
        if not all(isinstance(v, int | float) for point in points for v in point):
            raise ValueError("not a tree layout file: a position is not a number")
        if not all(a in nodes and b in nodes for a, b, _ in edges):
            raise ValueError("not a tree layout file: an edge to a missing node")
        return TreeLayout(
            engine=data["engine"],
            tree_version=data["treeVersion"],
            bounds=tuple(data["bounds"]),
            groups={int(k): (v[0], v[1]) for k, v in data["groups"].items()},
            nodes=nodes,
            edges=edges,
            arcs=arcs,
        )
    except (KeyError, TypeError, IndexError, AttributeError, RecursionError) as e:
        raise ValueError(f"not a tree layout file: {e!r}") from e
