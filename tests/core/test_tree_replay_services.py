"""Services: the passive replay folds the stored log, the roster keeps known characters, and
the tree facts reach jewel capture and calibration."""

import shutil
from pathlib import Path

import pytest
from synthetic_tree import ATTRIBUTE, SOCKET, make_layout, reg

from poecoach.core.services import Services
from poecoach.ingest.pobxml import SpecData

FIX = Path(__file__).parents[1] / "fixtures"
LAYOUT = make_layout()


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    shutil.copy(FIX / "clientlog" / "replay.txt", log)
    ini = tmp_path / "poe2_production_Config.ini"
    ini.write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/y.build"}]\n',
        encoding="utf-8",
    )
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": ini,
        "buildplanner": tmp_path / "BuildPlanner",
        "engine_root": tmp_path / "engine",
        "pob_builds": tmp_path / "PobBuilds",
    }


def _follow(env) -> Services:
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    return s


def _tree(s: Services, name="TestLich"):
    return s._replay.resolve(name, LAYOUT)


def test_replay_fixture_drops_the_alloc_before_the_first_signal(env):
    s = Services(**env)
    try:
        assert s._replay.unmatched == 1  # life12, after LOG FILE OPENING and before any signal
        assert s._replay.current == "TestLich"
        t = s._replay.resolve("TestLich", LAYOUT)
        assert t.log_unmatched == 1
        assert t.unknown == (
            "AscendancyWitch3Notable6_0",
            "passive_keystone_unwavering_stance_",
            "intelligence35_",  # unallocated, then allocated again: last in log order
        )
        assert (t.budget.points_total, t.budget.ws_total) == (22, 2)  # level 21, +2 and +2 granted
    finally:
        s.close()


def test_a_restart_folds_the_same_state_from_the_database(env):
    Services(**env).close()
    again = Services(**env)  # reads nothing new: the replay comes from stored events
    try:
        assert again._replay.unmatched == 1
        assert again._replay.resolve("TestLich", LAYOUT).budget.points_total == 22
    finally:
        again.close()


def test_unalloc_is_folded_after_a_restart(env):
    with open(env["client_log"], "a", encoding="utf-8", newline="\n") as f:
        f.write(
            "2026/01/01 09:02:00 1700 f4ab5b1d [INFO Client 111] Successfully unallocated "
            "passive skill id: intelligence35_, name: Intelligence\n"
        )
    Services(**env).close()
    again = Services(**env)
    try:
        assert "intelligence35_" not in again._replay._chars["TestLich"].nodes
    finally:
        again.close()


def test_stored_characters_stay_own_when_the_roster_lacks_them(env):
    Services(**env).close()
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"Someone","path":"file:C:/x/y.build"}]\n',
        encoding="utf-8",
    )
    s = Services(**env)
    try:
        assert s._tailer.own_characters == {"Someone", "TestLich"}
    finally:
        s.close()


def test_free_jewel_sockets_are_the_allocated_ones_without_a_jewel(env, monkeypatch):
    s = _follow(env)
    try:
        monkeypatch.setattr(s, "tree_layout", lambda: LAYOUT)
        assert s._free_jewel_sockets() == []  # nothing allocated yet
        for sid in ("reg1", "jewel1", "attr1"):
            s._replay.feed("passive_alloc", {"id": sid, "name": sid})
        assert s._free_jewel_sockets() == [SOCKET]
        s._set_captured(f"Jewel:{SOCKET}", "x")
        assert s._free_jewel_sockets() == []
    finally:
        s.close()


def test_tree_context_counts_attribute_nodes_and_log_budget(env, monkeypatch):
    s = _follow(env)
    try:
        monkeypatch.setattr(s, "tree_layout", lambda: LAYOUT)
        for sid in ("reg1", "reg2", "attr1"):
            s._replay.feed("passive_alloc", {"id": sid, "name": sid})
        ctx = s._tree_context()
        assert ctx["unknown_attributes"] == 1
        assert (ctx["unspent"], ctx["over_budget"], ctx["unknown_weapon_sets"]) == (19, 0, 0)
    finally:
        s.close()
    assert ATTRIBUTE and reg(1)  # the ids the context above relies on exist


def test_no_layout_means_no_tree_context(env):
    s = Services(**env)  # no engine: no layout file
    try:
        assert s._tree_context() == {}
        assert s._free_jewel_sockets() == []
    finally:
        s.close()


def test_a_party_member_stays_out_of_the_own_names_once_a_roster_exists(env):
    env["config_ini"].write_text("[UI]\n", encoding="utf-8")  # no roster yet
    with open(env["client_log"], "a", encoding="utf-8", newline="\n") as f:
        f.write(
            "2026/01/01 09:05:00 2000 3ef23181 [INFO Client 111] : "
            "PartyPal (Mercenary) is now level 9\n"
        )
    Services(**env).close()
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/y.build"}]\n',
        encoding="utf-8",
    )
    s = Services(**env)
    try:
        assert "PartyPal" not in s._own_names()
        assert s._replay.current == "TestLich"  # the stored party line is not folded
        assert s._playing.current == "TestLich"
    finally:
        s.close()


def test_log_only_attribute_nodes_do_not_count_against_a_pob_spec(env, monkeypatch):
    s = _follow(env)
    try:
        monkeypatch.setattr(s, "tree_layout", lambda: LAYOUT)
        monkeypatch.setattr(s, "_mine_xml", lambda: "<xml/>")
        spec = SpecData(1, "", "1_0", (reg(1), reg(2)))
        monkeypatch.setattr("poecoach.core.services.read_spec", lambda _xml: spec)
        s._replay.feed("passive_alloc", {"id": "attr1", "name": "attr1"})
        assert s._tree_context()["unknown_attributes"] == 0
        spec = SpecData(1, "", "1_0", (reg(1), reg(2), ATTRIBUTE))
        assert s._tree_context()["unknown_attributes"] == 1
    finally:
        s.close()
