"""A small synthetic passive tree for the tree and replay tests (the real layout is 2 MB and
needs the engine). Shapes follow the layout file: a class start, a chain of regular nodes, a
jewel socket, a free Attribute node and two ascendancies, one with a start node."""

from poecoach.tree.layout import TreeLayout

CLASS_START = 1
SOCKET = 1000
ATTRIBUTE = 1001
LICH_START = 2000
LICH_NODES = (2001, 2002, 2003, 2004)
TITAN_START = 3000
TITAN_NODE = 3001
OTHER_CLASS_START = 5000
CHAIN = 70  # regular nodes 2 .. 71 (sid reg1 .. reg70), a straight line off the class start


def reg(i: int) -> int:
    """Node id of the i-th regular node (1-based)."""
    return i + 1


def _node(i: int, sid: str, type_: str = "Normal", **extra) -> dict:
    return {
        "id": i,
        "sid": sid,
        "name": sid,
        "g": 1,
        "o": 0,
        "oi": 0,
        "x": 0.0,
        "y": 0.0,
        "type": type_,
        **extra,
    }


def make_layout() -> TreeLayout:
    nodes = [
        _node(CLASS_START, "witch_start", "ClassStart", classStart=["Witch"]),
        _node(OTHER_CLASS_START, "warrior_start", "ClassStart", classStart=["Warrior"]),
        _node(SOCKET, "jewel1", "Socket"),
        _node(ATTRIBUTE, "attr1", attr=1),
        _node(LICH_START, "AscendancyWitch3", "AscendClassStart", asc="Lich", ascStart=1),
        _node(TITAN_START, "AscendancyWarrior1", "AscendClassStart", asc="Titan", ascStart=1),
        _node(TITAN_NODE, "AscendancyWarrior1Notable1", "Notable", asc="Titan"),
    ]
    nodes += [_node(reg(i), f"reg{i}") for i in range(1, CHAIN + 1)]
    nodes += [
        _node(n, f"AscendancyWitch3Notable{k}", "Notable", asc="Lich")
        for k, n in enumerate(LICH_NODES, 1)
    ]
    edges = [(CLASS_START, reg(1), 0)]
    edges += [(reg(i), reg(i + 1), 0) for i in range(1, CHAIN)]
    edges += [(reg(1), SOCKET, 0), (reg(2), ATTRIBUTE, 0)]
    edges += [(LICH_START, LICH_NODES[0], 0)]
    edges += [(a, b, 0) for a, b in zip(LICH_NODES, LICH_NODES[1:], strict=False)]
    edges += [(TITAN_START, TITAN_NODE, 0)]
    # a shortcut through another class's start, and a main-tree link into an ascendancy:
    # neither may ever be used
    edges += [
        (reg(1), OTHER_CLASS_START, 0),
        (OTHER_CLASS_START, reg(5), 0),
        (reg(3), LICH_NODES[1], 0),
    ]
    return TreeLayout(
        engine="test",
        tree_version="1_0",
        bounds=(0.0, 0.0, 1.0, 1.0),
        groups={},
        nodes={n["id"]: n for n in nodes},
        edges=tuple((min(a, b), max(a, b), o) for a, b, o in edges),
    )
