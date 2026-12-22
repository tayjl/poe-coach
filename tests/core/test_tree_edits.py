"""Tree edits in the services (design 8b): the app's database only, never PoB's save."""

import dataclasses
import types
from pathlib import Path

import pytest
from stand_in import jane_skills
from synthetic_tree import (
    ATTRIBUTE,
    CLASS_START,
    LICH_NODES,
    LICH_START,
    OTHER_CLASS_START,
    SOCKET,
    TITAN_START,
    make_layout,
    reg,
)

from poecoach.core import services as services_mod
from poecoach.core import treestore
from poecoach.core.models import BuildStats
from poecoach.core.services import PairError, Services, SourceChoice
from poecoach.engine.manager import EngineManager
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import read_spec
from poecoach.tree.graph import is_start

FIXTURES = Path(__file__).parents[1] / "fixtures" / "pob"
LAYOUT = make_layout()
BASE = (CLASS_START, reg(1), reg(2), LICH_START, LICH_NODES[0])
LINE = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "


def _xml(
    nodes=BASE,
    class_="Witch",
    class_id=1,
    asc="Lich",
    asc_id="Witch3",
    version="1_0",
    level=50,
    weapon_set=(),
) -> str:
    cid = "" if class_id is None else f' classInternalId="{class_id}"'
    ws = f'<WeaponSet1 nodes="{",".join(map(str, weapon_set))}"/>' if weapon_set else ""
    return (
        f'<PathOfBuilding2><Build level="{level}" className="{class_}" ascendClassName="{asc}" '
        f'targetVersion="0_1"/><Tree activeSpec="1"><Spec treeVersion="{version}"{cid} '
        f'ascendancyInternalId="{asc_id}" nodes="{",".join(map(str, nodes))}">{ws}</Spec>'
        "</Tree><Items/><Skills/></PathOfBuilding2>"
    )


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    (tmp_path / "PobBuilds").mkdir()
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": tmp_path / "Config.ini",
        "buildplanner": tmp_path / "BuildPlanner",
        "engine_root": tmp_path / "engine" / "pob",
        "pob_builds": tmp_path / "PobBuilds",
    }


def _open(env) -> Services:
    s = Services(**env)
    s._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version=None, state="ready"),
        root=env["engine_root"],
    )
    s.tree_layout = lambda: LAYOUT
    return s


@pytest.fixture
def svc(env):
    s = _open(env)
    s.create_pair("TestLich", activate=True)
    yield s
    s.close()


def _save(svc, env, **kw):
    """(Re)write the PoB save and import it, as the Sync button does."""
    path = env["pob_builds"] / "mine.xml"
    path.write_text(_xml(**kw), encoding="utf-8")
    if svc.pair_state().pair.build is None:
        svc.set_pair_build(svc.pair_state().pair.id, SourceChoice("save", path=path))
    else:
        assert svc.sync_my_build() == "updated"
    return path


def _paste(svc, **kw) -> None:
    svc.paste_pob_code(encode_pob_code(_xml(**kw)))


def _page(svc):
    svc.refresh_page_data()
    return svc.page_data().tree


def _engine_tree(svc) -> set[int]:
    return set(read_spec(svc.current_build_xml()).nodes)


def _rows(svc) -> int:
    return svc._db.execute("SELECT COUNT(*) FROM tree_revisions").fetchone()[0]


def _log(env, *lines: str) -> None:
    with env["client_log"].open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{LINE}{line}\n" for line in lines)


def _level(level: int) -> str:
    return f": TestLich (Lich) is now level {level}"  # a chat-style system line


def _alloc(sid: str) -> str:
    return f"Successfully allocated passive skill id: {sid}, name: {sid}"


def _store_directly(svc, **changes) -> None:
    """A stored edit that check_edit would never make (an engine update can cause one)."""
    ref, base, _ = svc._own_spec(svc._mine_xml())
    tree = dataclasses.replace(base, **changes)
    treestore.save_edit(svc._db, svc.pair_state().pair.id, ref, base, tree)


def test_edit_adds_the_route_cuts_off_and_chooses_attributes(svc, env):
    path = _save(svc, env)
    before = path.read_bytes()
    gen = svc.pair_gen
    r = svc.edit_tree(add=(reg(4), ATTRIBUTE), attributes={ATTRIBUTE: "int"}, pair_gen=gen)
    assert r.ok and set(r.added) == {reg(3), reg(4), ATTRIBUTE}
    spec = read_spec(svc.current_build_xml())
    assert set(spec.nodes) == {*BASE, reg(3), reg(4), ATTRIBUTE}
    assert spec.attributes["int"] == (ATTRIBUTE,)
    page = _page(svc)
    assert (page.source, page.can_undo, page.question) == ("edited", True, None)

    r = svc.edit_tree(remove=(reg(2),), pair_gen=gen)
    assert r.ok and set(r.removed) == {reg(2), reg(3), reg(4), ATTRIBUTE}
    assert _engine_tree(svc) == set(BASE) - {reg(2)}
    assert read_spec(svc.current_build_xml()).attributes["int"] == ()
    assert svc.pair_gen == gen  # open pages and a capture walk stay valid
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "kw, code",
    [
        ({"add": (99999,)}, "no_route"),
        ({"add": (TITAN_START,)}, "no_route"),
        ({"remove": (CLASS_START,)}, "not_editable"),
        ({"attributes": {reg(1): "str"}}, "not_editable"),
        ({"attributes": {ATTRIBUTE: "str"}}, "not_editable"),  # not allocated
        ({"add": (ATTRIBUTE,), "attributes": {ATTRIBUTE: "luck"}}, "not_editable"),
        ({"add": (reg(1),)}, "nothing"),
        ({}, "nothing"),
    ],
)
def test_a_refused_edit_writes_nothing(svc, env, kw, code):
    _save(svc, env)
    r = svc.edit_tree(**kw, pair_gen=svc.pair_gen)
    assert (r.ok, r.code) == (False, code)
    assert _rows(svc) == 0


def test_an_attribute_choice_alone_is_an_edit(svc, env):
    _save(svc, env, nodes=(*BASE, ATTRIBUTE))
    assert svc.edit_tree(attributes={ATTRIBUTE: "dex"}, pair_gen=svc.pair_gen).ok
    assert read_spec(svc.current_build_xml()).attributes["dex"] == (ATTRIBUTE,)
    r = svc.edit_tree(attributes={ATTRIBUTE: "dex"}, pair_gen=svc.pair_gen)
    assert r.code == "nothing"


@pytest.mark.parametrize(
    "build, layout",
    [
        (None, LAYOUT),
        ({}, None),
        ({"version": "0_5"}, LAYOUT),
        ({"class_id": None}, LAYOUT),
    ],
    ids=["no_build", "no_layout", "old_tree", "no_class_id"],
)
def test_read_only(svc, env, build, layout):
    if build is not None:
        _save(svc, env, **build)
    svc.tree_layout = lambda: layout
    gen = svc.pair_gen
    for r in (
        svc.edit_tree(add=(reg(4),), pair_gen=gen),
        svc.undo_tree(pair_gen=gen),
        svc.answer_tree(True, pair_gen=gen),
    ):
        assert (r.ok, r.code) == (False, "read_only")
    # "use PoB" is never read-only for a build with a source
    for r in (svc.reset_tree(pair_gen=gen), svc.answer_tree(False, pair_gen=gen)):
        assert (r.ok, r.code) == (False, "read_only" if build is None else "nothing")
    assert _rows(svc) == 0


def test_without_edits_the_tree_is_not_rewritten(svc, env, monkeypatch):
    _save(svc, env)
    calls = []
    real = services_mod.compose_xml
    monkeypatch.setattr(services_mod, "compose_xml", lambda **kw: calls.append(kw) or real(**kw))
    before = svc.current_build_xml()
    assert (calls[-1]["spec"], calls[-1]["valid_nodes"]) == (None, None)
    svc.edit_tree(add=(reg(4),), pair_gen=svc.pair_gen)
    assert svc.current_build_xml() != before
    svc.undo_tree(pair_gen=svc.pair_gen)
    assert svc.current_build_xml() == before


def test_a_pob_node_the_layout_lacks_refuses_edits_and_drops_nothing(svc, env):
    _save(svc, env, nodes=(*BASE, 99999))
    r = svc.edit_tree(add=(reg(3),), pair_gen=svc.pair_gen)
    assert (r.ok, r.code, _rows(svc)) == (False, "read_only", 0)
    assert _engine_tree(svc) == {*BASE, 99999}


def test_a_missing_linking_node_refuses_edits_and_drops_nothing(svc, env):
    nodes = {k: v for k, v in LAYOUT.nodes.items() if k != reg(2)}
    lacking = dataclasses.replace(LAYOUT, nodes=nodes)
    svc.tree_layout = lambda: lacking
    _save(svc, env, nodes=(*BASE, reg(3), reg(4)))
    r = svc.edit_tree(add=(SOCKET,), pair_gen=svc.pair_gen)
    assert (r.ok, r.code, _rows(svc)) == (False, "read_only", 0)
    assert _engine_tree(svc) == {*BASE, reg(3), reg(4)}


JEWEL = (
    '<Items><Item id="9">Rarity: UNIQUE\nFrom Nothing\nDiamond\nPassives in Radius of Test '
    "can be Allocated without being connected to your tree\n</Item></Items>"
)
HELD = (reg(20), reg(21))


def _with_jewel(path: Path, **kw) -> str:
    socket = f'<Sockets><Socket nodeId="{SOCKET}" itemId="9"/></Sockets></Spec>'
    xml = _xml(**kw).replace("<Items/>", JEWEL).replace("</Spec>", socket)
    path.write_text(xml, encoding="utf-8")
    return xml


def test_a_jewel_build_is_view_only_and_keeps_its_held_nodes(svc, env):
    path = _save(svc, env)
    _with_jewel(path, nodes=(*BASE, SOCKET, *HELD))
    assert svc.sync_my_build() == "updated"
    assert _page(svc).read_only == "free_nodes"
    r = svc.edit_tree(add=(reg(3),), pair_gen=svc.pair_gen)
    assert (r.ok, r.code, _rows(svc)) == (False, "read_only", 0)
    assert set(HELD) <= _engine_tree(svc)


def test_a_jewel_build_offers_only_use_pob(svc, env):
    path = _save(svc, env)
    svc.edit_tree(add=(reg(3),), pair_gen=svc.pair_gen)
    _with_jewel(path, nodes=(*BASE, SOCKET, *HELD))
    assert svc.sync_my_build() == "updated"
    _refused(svc, env)
    assert svc.answer_tree(False, pair_gen=svc.pair_gen).ok
    assert _page(svc).question is None
    assert set(HELD) <= _engine_tree(svc)


@pytest.mark.parametrize(
    "new, layout",
    [({"version": "0_5"}, LAYOUT), ({"class_id": None}, LAYOUT), ({}, None)],
    ids=["tree_version", "no_class_id", "no_layout"],
)
@pytest.mark.parametrize("reset", [False, True], ids=["answer", "reset"])
def test_use_pob_always_works(svc, env, new, layout, reset):
    _asked(svc, env, nodes=(*BASE, SOCKET), **new)
    svc.tree_layout = lambda: layout
    gen = svc.pair_gen
    r = svc.reset_tree(pair_gen=gen) if reset else svc.answer_tree(False, pair_gen=gen)
    assert r.ok, r.code
    assert _page(svc).question is None


@pytest.mark.parametrize(
    "new", [{"nodes": (*BASE, SOCKET)}, {"version": "0_5"}], ids=["changed", "replaced"]
)
def test_an_open_question_refuses_edit_and_undo(svc, env, new):
    _asked(svc, env, **new)
    if "version" in new:
        lay = dataclasses.replace(LAYOUT, tree_version="0_5")
        svc.tree_layout = lambda: lay
    for r in (
        svc.edit_tree(add=(ATTRIBUTE,), pair_gen=svc.pair_gen),
        svc.undo_tree(pair_gen=svc.pair_gen),
    ):
        assert (r.ok, r.code) == (False, "question")
    assert _rows(svc) == 1
    assert _page(svc).question


def test_edits_made_in_pob_too_are_never_asked_about_again(svc, env):
    _asked(svc, env, nodes=(*BASE, reg(3)))  # the same edit, made in PoB
    page = _page(svc)
    assert (page.question, page.source, page.can_undo) == (None, "pob", False)
    _save(svc, env, nodes=(*BASE, reg(3), SOCKET))  # only PoB changed since
    assert _page(svc).question is None
    assert _engine_tree(svc) == {*BASE, reg(3), SOCKET}


def test_undo_and_reset(svc, env):
    _save(svc, env)
    gen = svc.pair_gen
    assert svc.undo_tree(pair_gen=gen).code == "nothing"
    assert svc.reset_tree(pair_gen=gen).code == "nothing"
    svc.edit_tree(add=(reg(3),), pair_gen=gen)
    svc.edit_tree(add=(reg(4),), pair_gen=gen)
    assert svc.undo_tree(pair_gen=gen).removed == (reg(4),)
    assert svc.reset_tree(pair_gen=gen).removed == (reg(3),)
    assert _engine_tree(svc) == set(BASE)
    assert svc.undo_tree(pair_gen=gen).added == (reg(3),)  # a reset can be undone
    assert _engine_tree(svc) == {*BASE, reg(3)}


def test_a_stale_pair_gen_writes_nothing_after_a_switch(svc, env):
    _save(svc, env)
    old = svc.pair_gen
    svc.edit_tree(add=(reg(3),), pair_gen=old)
    svc.create_pair("Other", activate=True)
    for write in (
        lambda: svc.edit_tree(add=(reg(4),), pair_gen=old),
        lambda: svc.undo_tree(pair_gen=old),
        lambda: svc.reset_tree(pair_gen=old),
        lambda: svc.answer_tree(False, pair_gen=old),
        lambda: svc.eval_nodes(add=(reg(4),), pair_gen=old),
    ):
        with pytest.raises(PairError) as e:
            write()
        assert e.value.code == "stale_card"
    assert _rows(svc) == 1


def test_a_changed_save_keeps_edits_or_asks(svc, env):
    _save(svc, env)
    old = svc.pair_gen
    svc.edit_tree(add=(reg(3),), pair_gen=old)

    _save(svc, env, level=51)  # gear or level only
    with pytest.raises(PairError):
        svc.edit_tree(add=(reg(4),), pair_gen=old)
    assert _rows(svc) == 1
    assert _engine_tree(svc) == {*BASE, reg(3)}
    assert _page(svc).question is None

    _save(svc, env, nodes=(*BASE, SOCKET))  # the tree changed in PoB
    page = _page(svc)
    assert (page.question, page.source) == ("pob_changed", "pob")
    assert _engine_tree(svc) == {*BASE, SOCKET}


def _asked(svc, env, **new):
    _save(svc, env)
    svc.edit_tree(add=(reg(3),), pair_gen=svc.pair_gen)
    _save(svc, env, **new)


def test_keep_mine_and_undo_of_it(svc, env):
    _asked(svc, env, nodes=(*BASE, SOCKET))
    assert svc.answer_tree(True, pair_gen=svc.pair_gen).ok
    assert _engine_tree(svc) == {*BASE, reg(3)}
    assert _page(svc).question is None
    assert svc.undo_tree(pair_gen=svc.pair_gen).ok
    assert _page(svc).question == "pob_changed"
    assert svc.answer_tree(False, pair_gen=svc.pair_gen).ok
    assert (_engine_tree(svc), _page(svc).question) == ({*BASE, SOCKET}, None)
    assert svc.answer_tree(False, pair_gen=svc.pair_gen).code == "nothing"


@pytest.mark.parametrize(
    "new",
    [
        {"asc": "Titan", "asc_id": "Warrior1", "nodes": (CLASS_START, reg(1), TITAN_START)},
        {"asc": "", "asc_id": "", "nodes": (CLASS_START, reg(1))},
        {"version": "0_5"},
    ],
    ids=["ascendancy", "ascendancy_dropped", "tree_version"],
)
def test_keep_mine_is_refused_for_another_build(svc, env, new):
    _asked(svc, env, **new)
    _refused(svc, env)


def test_keep_mine_is_refused_for_another_class_without_ascendancy(svc, env):
    _save(svc, env, asc="", asc_id="", nodes=(CLASS_START, reg(1)))
    svc.edit_tree(add=(reg(3),), pair_gen=svc.pair_gen)
    _save(svc, env, class_="Warrior", class_id=2, asc="", asc_id="", nodes=(OTHER_CLASS_START,))
    _refused(svc, env)


@pytest.mark.parametrize(
    "stored",
    [
        {"nodes": (*BASE, reg(9))},
        {"weapon_sets": {1: (reg(9),), 2: ()}},
        # each set alone must connect: set 2 can't go through set 1's node
        {"weapon_sets": {1: (reg(3),), 2: (reg(4),)}},
    ],
    ids=["main", "weapon_set", "across_sets"],
)
def test_keep_mine_is_refused_for_an_unconnected_tree(svc, env, stored):
    _save(svc, env)
    _store_directly(svc, **stored)
    _save(svc, env, nodes=(*BASE, SOCKET))
    _refused(svc, env)


def test_keep_mine_allows_connected_weapon_sets(svc, env):
    _save(svc, env)
    _store_directly(svc, weapon_sets={1: (reg(3),), 2: (SOCKET,)})
    _save(svc, env, nodes=(*BASE, ATTRIBUTE))
    assert _page(svc).question == "pob_changed"
    assert svc.answer_tree(True, pair_gen=svc.pair_gen).ok


def _refused(svc, env) -> None:
    """Only "use PoB" answers; nothing is written by the refusal."""
    assert _page(svc).question == "pob_replaced"
    r = svc.answer_tree(True, pair_gen=svc.pair_gen)
    assert not r.ok and r.code in ("not_editable", "read_only")
    assert _rows(svc) == 1


def test_a_removed_log_node_stays_removed_and_log_only_stays_visible(svc, env):
    _save(svc, env)
    _log(env, _level(2), _level(3))
    _log(env, _alloc("reg1"), _alloc("reg2"), _alloc("reg3"))
    svc.tick()
    assert _page(svc).log_only == (reg(2) + 1,)  # reg3 (node 4): in the log, not in PoB
    ref, base, _ = svc._own_spec(svc._mine_xml())

    def seen():
        return treestore.read(svc._db, svc.pair_state().pair.id, ref, base).log_seen

    assert svc.edit_tree(add=(SOCKET,), pair_gen=svc.pair_gen).ok
    assert seen() == frozenset()  # never the whole log
    assert reg(3) in _page(svc).nodes
    assert svc.edit_tree(remove=(reg(2),), pair_gen=svc.pair_gen).ok
    assert seen() == {reg(2)}
    assert reg(2) not in _page(svc).nodes and reg(3) in _page(svc).nodes
    assert svc.edit_tree(add=(reg(2),), pair_gen=svc.pair_gen).ok
    assert seen() == frozenset()
    assert reg(2) in _page(svc).nodes


def test_an_edit_drops_results_computed_on_the_old_tree(svc, env, monkeypatch):
    _save(svc, env)
    svc._stats = BuildStats()
    gen = svc.pair_gen
    svc.edit_tree(add=(reg(3),), pair_gen=gen)
    assert svc.build_stats() is None and svc.tick()

    edited = []

    def load(client, xml):
        if not edited:  # a second load marks the main skill
            edited.append(True)
            assert svc.edit_tree(add=(reg(4),), pair_gen=gen).ok
        return {"Life": 1}, True

    client = types.SimpleNamespace(skills=jane_skills)
    monkeypatch.setattr(svc, "_engine_client", lambda idle: client)
    monkeypatch.setattr(svc, "_ensure_loaded", load)
    svc.refresh_build_stats()
    assert svc.build_stats() is None


def test_a_preview_of_the_old_tree_is_refused(svc, env, monkeypatch):
    _save(svc, env)

    def load(client, xml):
        svc.edit_tree(add=(reg(4),), pair_gen=svc.pair_gen)
        return {"Life": 1}, True

    row = {"group": 1, "saved": 1, "index": 1, "id": "Marked", "name": "Marked", "value": 1.0}
    client = types.SimpleNamespace(
        eval_nodes=lambda *a: {"before": {}, "after": {}},
        skills=lambda: {"skills": [row], "enemy": None},
    )
    monkeypatch.setattr(svc, "_engine_client", lambda idle: client)
    monkeypatch.setattr(svc, "_ensure_loaded", load)
    monkeypatch.setattr(services_mod, "_stat_delta", lambda res: None)
    with pytest.raises(services_mod.EngineError, match="changed"):
        svc.eval_nodes(add=(reg(3),), pair_gen=svc.pair_gen)
    assert svc.build_stats() is None


def test_a_compose_error_from_before_an_undo_is_not_stored(svc, env, monkeypatch):
    _save(svc, env)
    svc.edit_tree(add=(reg(3),), pair_gen=svc.pair_gen)

    def build():
        svc.undo_tree(pair_gen=svc.pair_gen)
        return None, "node 4 is not in tree 1_0", "unknown_node"

    monkeypatch.setattr(svc, "_build_for_engine", build)
    svc.refresh_build_stats()
    assert svc.build_stats_error() is None


def test_a_page_read_before_an_edit_is_not_published(svc, env, monkeypatch):
    _save(svc, env)
    real = svc._build_pages

    def build(gen):
        out = real(gen)
        svc.edit_tree(add=(reg(3),), pair_gen=gen)
        return out

    monkeypatch.setattr(svc, "_build_pages", build)
    assert svc.refresh_page_data() is False
    monkeypatch.setattr(svc, "_build_pages", real)
    assert reg(3) in _page(svc).nodes


def test_edits_survive_a_restart_and_hidden_old_gear_and_go_with_the_pair(env):
    s = _open(env)
    pair = s.create_pair("TestLich", activate=True)
    _paste(s)
    s.edit_tree(add=(reg(3),), pair_gen=s.pair_gen)
    s.close()
    s = _open(env)
    try:
        assert _engine_tree(s) == {*BASE, reg(3)}
        s.answer_remade(True)
        assert _engine_tree(s) == {*BASE, reg(3)}
        _paste(s, level=60)  # a new code with the same tree
        assert _engine_tree(s) == {*BASE, reg(3)}
        s.delete_pair(pair.id)
        assert _rows(s) == 0
    finally:
        s.close()


# -- with the real engine -------------------------------------------------------------------


@pytest.fixture
def real(env, tmp_path):
    """Services on the installed engine; worker user folder and layout file in temp folders."""
    from poecoach.calc.engine import EngineClient
    from poecoach.tree.layout import ensure_layout, load_layout

    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    s = Services(**env)
    s._engine = manager
    s._client = EngineClient(manager.version_dir(status.active_version), tmp_path / "user")
    layout = load_layout(ensure_layout(s._client, tmp_path / "layout", status.active_version))
    s.tree_layout = lambda: layout
    s.create_pair("TestLich", activate=True)
    jane = FIXTURES / "jane_lich.xml"
    yield s, layout, jane.read_text(encoding="utf-8")
    s.close()


def _stats(s) -> dict:
    return s._client.load(s.current_build_xml())


@pytest.mark.pob
def test_real_engine_edit_changes_stats_and_no_edit_leaves_them(real):
    s, layout, jane = real
    s.paste_pob_code(encode_pob_code(jane))
    before_xml, before = s.current_build_xml(), _stats(s)
    ref, base, _ = s._own_spec(s._mine_xml())
    sets = {n for ns in base.weapon_sets.values() for n in ns}
    notables = [n for n in base.nodes if layout.nodes[n]["type"] == "Notable" and n not in sets]
    for node in notables:
        r = s.edit_tree(remove=(node,), pair_gen=s.pair_gen)
        if r.ok:
            break
    assert r.ok
    assert s.refresh_build_stats()
    assert _stats(s) != before
    assert s.undo_tree(pair_gen=s.pair_gen).ok
    assert s.current_build_xml() == before_xml
    assert _stats(s) == before


@pytest.mark.pob
def test_real_engine_first_edit_on_a_converted_tree_starts_from_what_pob_keeps(real):
    s, layout, jane = real
    titan = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    s.paste_pob_code(encode_pob_code(titan))
    ref, base, _ = s._own_spec(s._mine_xml())
    saved = {*base.nodes, *(n for ns in base.weapon_sets.values() for n in ns)}
    graph = s._tree_graph(layout)
    kept = graph.connected(saved, "Warrior", "Titan")
    assert 0 < len(kept) < len(saved) - 50  # most of this tree hangs loose
    leaf = next(
        n
        for n in sorted(kept)
        if layout.nodes[n]["type"] == "Normal" and len(kept & set(graph.neighbours(n))) == 1
    )

    r = s.edit_tree(remove=(leaf,), pair_gen=s.pair_gen)
    assert r.ok, r.code
    assert leaf in r.removed and len(r.removed) < 5  # not the loose nodes
    stored = read_spec(s.current_build_xml())
    mine = {*stored.nodes, *(n for ns in stored.weapon_sets.values() for n in ns)}
    assert mine <= saved - {leaf}
    assert not graph.orphans(mine, "Warrior", "Titan") - {
        n for n in mine if is_start(layout.nodes[n])
    }
    back = s.undo_tree(pair_gen=s.pair_gen)
    assert back.ok and set(back.added) == set(r.removed)


@pytest.mark.pob
def test_real_engine_jewel_in_a_removed_socket_no_longer_counts(real):
    s, layout, jane = real
    graph = s._tree_graph(layout)
    spec = read_spec(jane)
    have = {*spec.nodes, *(n for ns in spec.weapon_sets.values() for n in ns)}
    main = set(spec.nodes)
    routes = (
        graph.path(main, n, "Witch", "Lich")
        for n, node in layout.nodes.items()
        if node["type"] == "Socket" and n not in have and not node.get("asc")
    )
    route = min((r for r in routes if r), key=len)
    socket = route[-1]
    jewel = '<Item id="999">\nRarity: RARE\nTest Spark\nSapphire\n+500 to maximum Life\n</Item>\n'
    with_jewel = jane.replace("<ItemSet ", jewel + "<ItemSet ", 1).replace(
        "<Sockets/>", f'<Sockets><Socket nodeId="{socket}" itemId="999"/></Sockets>'
    )
    assert with_jewel.count('id="999"') == 1 and f'nodeId="{socket}"' in with_jewel

    s.paste_pob_code(encode_pob_code(with_jewel))
    unallocated = _stats(s)["Life"]
    assert s.edit_tree(add=(socket,), pair_gen=s.pair_gen).ok
    socketed = _stats(s)["Life"]
    assert socketed > unallocated + 400  # the positive control: the jewel counts
    assert s.edit_tree(remove=(socket,), pair_gen=s.pair_gen).ok
    removed = _stats(s)["Life"]
    assert removed < socketed - 400


def test_undo_still_works_when_a_newer_save_brings_the_jewel(svc, env):
    path = _save(svc, env, nodes=(*BASE, SOCKET))
    for node in (reg(3), reg(4)):
        assert svc.edit_tree(add=(node,), pair_gen=svc.pair_gen).ok
    _with_jewel(path, nodes=(*BASE, SOCKET))
    assert svc.sync_my_build() == "updated"
    assert _page(svc).read_only == "free_nodes"
    assert _engine_tree(svc) == {*BASE, SOCKET, reg(3), reg(4)}  # the player's nodes stay
    r = svc.edit_tree(add=(ATTRIBUTE,), pair_gen=svc.pair_gen)
    assert (r.ok, r.code) == (False, "read_only")
    assert svc.undo_tree(pair_gen=svc.pair_gen).ok
    assert _engine_tree(svc) == {*BASE, SOCKET, reg(3)}


def test_undo_steps_back_out_of_an_edit_that_took_the_jewels_socket(svc, env):
    path = _save(svc, env)
    _with_jewel(path, nodes=BASE)
    assert svc.sync_my_build() == "updated"
    assert _page(svc).read_only is None  # the jewel waits in a socket that isn't taken
    before = _engine_tree(svc)
    assert svc.edit_tree(add=(SOCKET,), pair_gen=svc.pair_gen).ok
    assert _page(svc).read_only == "free_nodes"
    r = svc.edit_tree(remove=(SOCKET,), pair_gen=svc.pair_gen)
    assert (r.ok, r.code) == (False, "read_only")
    assert svc.undo_tree(pair_gen=svc.pair_gen).ok
    assert _engine_tree(svc) == before and _page(svc).read_only is None


def test_a_tree_edit_moves_the_verdict_basis(svc, env):
    _save(svc, env)
    before = svc.verdict_basis
    assert svc.edit_tree(add=(reg(4),), pair_gen=svc.pair_gen).ok
    assert svc.verdict_basis != before
