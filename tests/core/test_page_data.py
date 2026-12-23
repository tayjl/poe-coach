"""The page cache (page_data / refresh_page_data) and capture_item's pair guard."""

import dataclasses
import json
import shutil
import types
from collections import Counter
from pathlib import Path

import pytest
from stand_in import jane_skills

from poecoach.core import services
from poecoach.core.guidepanel import GuidePanel
from poecoach.core.models import BuildStats
from poecoach.core.services import (
    EngineError,
    LevelHistory,
    LevelPoint,
    NextStep,
    PageData,
    PairError,
    Services,
    SourceChoice,
    WornMatch,
)
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.tree.layout import ensure_layout

FIX = Path(__file__).parents[1] / "fixtures"
LINE = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "


def _item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    (tmp_path / "Config.ini").write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"},{"character":"Other","path":"file:C:/x/a.build"}]'
        "\n",
        encoding="utf-8",
    )
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": tmp_path / "Config.ini",
        "buildplanner": tmp_path / "BuildPlanner",
        "engine_root": tmp_path / "engine" / "pob",
        "pob_builds": tmp_path / "PobBuilds",
    }


@pytest.fixture
def svc(env):
    shutil.copytree(FIX / "build", env["buildplanner"])
    s = Services(**env)
    s._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version=None, state="ready"),
        root=env["engine_root"],
    )
    s.create_pair("TestLich", activate=True)
    yield s
    s.close()


def _log(env, *lines: str) -> None:
    with env["client_log"].open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(f"{LINE}: {line}\n" for line in lines)


def _level(name: str, level: int) -> str:
    return f"{name} (Lich) is now level {level}"


def _switch(svc) -> int:
    return svc.create_pair("Other", activate=True).id


def _gear_count(svc) -> int:
    return svc._db.execute("SELECT COUNT(*) FROM captured_gear").fetchone()[0]


def test_capture_for_a_pair_that_is_no_longer_active_writes_nothing(svc):
    old = svc.pair_state().pair.id
    new = _switch(svc)
    with pytest.raises(PairError) as e:
        svc.capture_item(_item("13"), slot="Helmet", pair_id=old)
    assert (e.value.code, str(e.value)) == ("stale_card", "Gear was for another pair")
    assert _gear_count(svc) == 0
    assert svc.capture_item(_item("13"), slot="Helmet", pair_id=new).ok
    assert _gear_count(svc) == 1


def test_capture_for_a_deleted_pair_is_stale(svc):
    old = svc.pair_state().pair.id
    svc.delete_pair(old)
    with pytest.raises(PairError, match="another pair"):
        svc.capture_item(_item("13"), slot="Helmet", pair_id=old)
    assert _gear_count(svc) == 0


def test_no_pair_has_empty_pages(svc):
    svc.delete_pair(svc.pair_state().pair.id)
    assert svc.refresh_page_data() is False
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen)


def test_refresh_fills_the_pages_and_reports_only_changes(svc, env):
    _log(env, _level("TestLich", 2), _level("TestLich", 3), "TestLich has been slain.")
    svc.tick()
    svc.evaluate_item_text(_item("01"))
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen)  # nothing read before a refresh
    assert svc.refresh_page_data() is True
    page = svc.page_data()
    assert [p.level for p in page.levels.points] == [2, 3]
    assert isinstance(page.levels.points[0], LevelPoint)
    assert len(page.levels.deaths) == 1 and page.levels.from_start
    assert page.quests == svc.quest_rewards()
    assert page.cards == tuple(svc.recent_cards()) and len(page.cards) == 1
    assert page.next_steps and all(isinstance(n, NextStep) for n in page.next_steps)
    assert svc.refresh_page_data() is False
    assert svc.page_data() is page


def test_guide_counts_add_up_over_worn_slots(svc, env):
    shutil.copy(FIX / "clientlog" / "campaign.txt", env["client_log"])
    svc.tick()
    svc.mark_equipped("Ring 1", _item("01"))
    svc.mark_equipped("Ring 2", _item("02"))
    svc.refresh_page_data()
    slots = svc.character_slots()
    hit = sum(len(v.mods_hit) for v in slots)
    total = hit + sum(len(v.mods_missing) for v in slots)
    assert total > 0
    assert (svc.page_data().guide_hit, svc.page_data().guide_total) == (hit, total)


def test_a_party_members_and_another_characters_history_never_appear(svc, env):
    _log(
        env,
        _level("TestLich", 5),
        _level("Stranger", 40),
        "Stranger has been slain.",
        _level("Other", 30),
        "Other has been slain.",
    )
    svc.tick()
    svc.refresh_page_data()
    levels = svc.page_data().levels
    assert [p.level for p in levels.points] == [5] and levels.deaths == ()


def test_a_pair_switch_empties_the_cache_at_once(svc, env):
    _log(env, _level("TestLich", 5))
    svc.tick()
    svc.refresh_page_data()
    assert svc.page_data() != PageData()
    _switch(svc)
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen)
    svc.refresh_page_data()
    assert svc.page_data().levels == LevelHistory()


def test_a_refresh_that_overlaps_a_switch_is_dropped(svc, env, monkeypatch):
    _log(env, _level("TestLich", 5))
    svc.tick()
    read = svc.recent_cards

    def switch_meanwhile():
        cards = read()
        _switch(svc)
        return cards

    monkeypatch.setattr(svc, "recent_cards", switch_meanwhile)
    assert svc.refresh_page_data() is False
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen)


def test_page_data_runs_no_sql(svc):
    svc.refresh_page_data()
    seen: list[str] = []
    svc._db.set_trace_callback(seen.append)
    svc.page_data()
    assert seen == []
    svc._db.set_trace_callback(None)


def test_a_new_card_makes_the_next_tick_true_exactly_once(svc, env):
    shutil.copy(FIX / "clientlog" / "campaign.txt", env["client_log"])
    svc.tick()
    assert svc.tick() is False
    assert svc.evaluate_item_text(_item("01")).verdict is not None
    assert svc.tick() is True
    assert svc.tick() is False


def test_close_during_a_refresh_is_quiet(svc, monkeypatch):
    read = svc.recent_cards

    def close_meanwhile():
        svc.close()
        return read()

    monkeypatch.setattr(svc, "recent_cards", close_meanwhile)
    assert svc.refresh_page_data() is False


def test_clear_captured_with_a_stale_generation_deletes_nothing(svc):
    old = svc.pair_gen
    _switch(svc)
    svc.mark_equipped("Helmet", _item("13"))
    with pytest.raises(PairError) as e:
        svc.clear_captured("Helmet", pair_gen=old)
    assert e.value.code == "stale_card"
    assert _gear_count(svc) == 1
    svc.clear_captured("Helmet", pair_gen=svc.pair_gen)
    assert _gear_count(svc) == 0


def test_page_generation_matches_its_rows_after_a_switch(svc, env):
    _log(env, _level("TestLich", 5))
    svc.tick()
    svc.refresh_page_data()
    old = svc.page_data()
    assert old.pair_gen == svc.pair_gen and old.levels.points
    _switch(svc)
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen)
    assert svc.pair_gen != old.pair_gen
    assert svc.refresh_page_data() is True
    assert svc.page_data().pair_gen == svc.pair_gen
    assert svc.page_data().levels == LevelHistory()


def test_a_new_generation_with_equal_rows_is_still_published(svc, monkeypatch):
    monkeypatch.setattr("poecoach.core.services.next_steps", lambda *a: ())
    monkeypatch.setattr(svc, "quest_rewards", lambda: ())
    svc.refresh_page_data()
    _switch(svc)
    assert svc.refresh_page_data() is True
    empty = dataclasses.replace(svc.page_data(), skills=None, tree=None)
    assert empty == PageData(pair_gen=svc.pair_gen)
    assert svc.refresh_page_data() is False


def test_page_generation_follows_a_build_change_of_the_same_pair(svc, env, tmp_path):
    svc.refresh_page_data()
    before, pair_id = svc.page_data().pair_gen, svc.pair_state().pair.id
    save = tmp_path / "mine.xml"
    shutil.copy(FIX / "pob" / "jane_lich.xml", save)
    svc.set_pair_build(pair_id, SourceChoice("save", path=save))
    assert svc.pair_state().pair.id == pair_id and svc.pair_gen != before
    assert svc.page_data().pair_gen == svc.pair_gen
    assert svc.refresh_page_data() is True
    assert svc.page_data().pair_gen == svc.pair_gen


def test_a_refresh_after_an_overlapping_switch_carries_the_new_generation(svc, monkeypatch):
    read, old = svc.recent_cards, svc.pair_gen

    def switch_meanwhile():
        cards = read()
        _switch(svc)
        return cards

    monkeypatch.setattr(svc, "recent_cards", switch_meanwhile)
    assert svc.refresh_page_data() is False
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen) and svc.pair_gen != old
    monkeypatch.setattr(svc, "recent_cards", read)
    assert svc.refresh_page_data() is True
    assert svc.page_data().pair_gen == svc.pair_gen


def _ring(implicit: int, explicit: int) -> str:
    return (
        "Item Class: Rings\nRarity: Rare\nRune Loop\nPrismatic Ring\n--------\n"
        "Item Level: 79\n--------\n"
        "{ Implicit Modifier }\n"
        f"+{implicit}% to Fire Resistance\n--------\n"
        '{ Suffix Modifier "of the Kiln" (Tier: 3) }\n'
        f"+{explicit}% to Fire Resistance\n"
    )


def test_worn_match_tells_exact_changed_and_new_apart(svc):
    worn = _ring(25, 15)
    assert svc.worn_match(worn).kind == "new"
    svc.mark_equipped("Ring 1", worn)
    slots = ("Ring 1", "Ring 2")
    assert svc.worn_match(worn) == WornMatch("exact", "Ring 1", slots)
    # the same total fire resistance, split differently
    assert svc.worn_match(_ring(27, 13)) == WornMatch("changed", "Ring 1", slots)
    assert svc.worn_match(_item("01").replace("Rune Loop", "Doom Loop")).kind == "new"


# -- the Skills and Tree pages ------------------------------------------------------------

JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
_GEM = "Metadata/Items/Gems/SkillGem"


class _TreeSource:
    """A worker `tree` reply: the Witch start, one of Jane's nodes and a notable beyond it."""

    def tree(self, version="1_0"):
        def node(i, sid, name, kind="Normal", **kw):
            return {"id": i, "sid": sid, "name": name, "type": kind, "x": i, "y": 0, **kw}

        return {
            "version": version,
            "nodes": [
                node(1, "start", "Witch", "ClassStart", classStart=["Witch"]),
                node(1755, "a", "Mine"),
                node(2, "b", "Big one", "Notable"),
            ],
            "edges": [[1, 1755, 0], [1755, 2, 0]],
            "arcs": [],
            "groups": {},
            "bounds": [0, 0, 1, 1],
        }


def _layout(env) -> None:
    ensure_layout(_TreeSource(), env["engine_root"].parent / "data", "v1")


def _guide(env, name: str, skill: str, passive: str, level: int | None = None) -> None:
    interval = {"level_interval": [level, 100]} if level else {}
    data = {
        "name": name,
        "link": "https://example.invalid/g",
        "ascendancy": "Witch3",
        "passives": [{"id": passive, **interval}],
        "skills": [{"id": _GEM + skill, **interval}],
        "inventory_slots": [],
    }
    (env["buildplanner"] / f"{name}.build").write_text(json.dumps(data), encoding="utf-8")


def _guided(svc, env, *guides) -> None:
    """Replace the fixture guide with `guides` and make TestLich's the first of them."""
    for path in env["buildplanner"].glob("*.build"):
        path.unlink()
    for g in guides:
        _guide(env, *g)
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/'
        + guides[0][0]
        + '.build"}]\n',
        encoding="utf-8",
    )
    svc.tick()


def _pages(svc):
    svc.refresh_page_data()
    page = svc.page_data()
    return page.skills, page.tree


def test_skills_and_tree_of_the_active_pair(svc, env):
    _layout(env)
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"))
    _log(env, _level("TestLich", 2), _level("TestLich", 12))
    svc.tick()
    svc.paste_pob_code(encode_pob_code(JANE))
    skills, tree = _pages(svc)
    assert skills.missing is None and skills.stage == "ACT 1" and skills.build_at
    assert [c.gem for c in skills.changes] == ["Spark"]
    assert (tree.source, tree.read_only, tree.nodes) == ("pob", None, frozenset({1755}))
    assert [r.target for r in tree.next] == ["Big one"]
    assert tree.build_at == skills.build_at and tree.can_undo is False
    graph = svc._graph[1]
    _pages(svc)
    assert svc._graph[1] is graph  # the path graph is built once per layout


def test_no_build_shows_the_guide_only(svc, env):
    _layout(env)
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"))
    skills, tree = _pages(svc)
    assert skills.missing == "no_build" and [r.state for r in skills.rows] == [None]
    assert (tree.source, tree.read_only, tree.used, tree.left) == ("none", "no_build", None, None)


def test_no_guide(svc, env):
    _layout(env)
    for path in env["buildplanner"].glob("*.build"):
        path.unlink()
    svc.tick()
    svc.paste_pob_code(encode_pob_code(JANE))
    skills, tree = _pages(svc)
    assert skills.missing == "no_guide" and skills.stage is None and skills.rows
    assert tree.guide_nodes == frozenset() and tree.next == ()


def test_no_stage_for_the_level(svc, env):
    _layout(env)
    _guided(svc, env, ("EARLY ENDGAME - g", "Spark", "b"))
    _log(env, _level("TestLich", 5))
    svc.tick()
    skills, tree = _pages(svc)
    assert skills.missing == "neither" and tree.next == ()
    assert svc.page_data().no_stage


def test_no_layout_and_no_engine(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    skills, tree = _pages(svc)
    assert skills.rows
    assert (tree.read_only, tree.used, tree.asc_used) == ("no_layout", None, None)


def test_a_save_without_an_internal_class_id_is_read_only(svc, env):
    _layout(env)
    xml = JANE.replace(' classInternalId="1"', "")
    assert xml != JANE
    svc.paste_pob_code(encode_pob_code(xml))
    assert _pages(svc)[1].read_only == "old_tree"


def test_a_pair_switch_never_shows_the_other_pairs_build(svc, env):
    _layout(env)
    svc.paste_pob_code(encode_pob_code(JANE))
    assert _pages(svc)[1].nodes
    _switch(svc)
    assert svc.page_data().skills is None and svc.page_data().tree is None
    skills, tree = _pages(svc)
    assert skills.rows == () and tree.nodes == frozenset() and tree.source == "none"


def test_a_switch_while_the_tree_is_built_publishes_nothing(svc, env, monkeypatch):
    _layout(env)
    svc.paste_pob_code(encode_pob_code(JANE))
    from poecoach.core import services as services_mod

    real = services_mod.tree_page

    def switch_meanwhile(*args, **kw):
        page = real(*args, **kw)
        _switch(svc)
        return page

    monkeypatch.setattr(services_mod, "tree_page", switch_meanwhile)
    assert svc.refresh_page_data() is False
    assert svc.page_data() == PageData(pair_gen=svc.pair_gen)


# -- the next stage: empty files, pins and past levels -------------------------------------


def test_an_empty_guide_file_is_not_the_next_stage(svc, env):
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"), ("ACT 3 - g", "Comet", "b"))
    (env["buildplanner"] / "ACT 2 - g.build").write_text(
        json.dumps({"name": "ACT 2 - g", "link": "https://example.invalid/g"}), encoding="utf-8"
    )
    svc.tick()
    _log(env, _level("TestLich", 2))
    svc.tick()
    cur, nxt = svc.guide_position()
    assert (cur.label, nxt.label) == ("ACT 1", "ACT 3")


def test_a_pin_stored_as_a_position_is_ignored(svc, env):
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"), ("ACT 2 - g", "Comet", "b"))
    svc.set_stage_pin(1)
    assert svc.guide_view().pinned is None
    assert svc.guide_position()[0].label == "ACT 1"
    svc.set_stage_pin("ACT 2")
    assert svc.guide_position()[0].label == "ACT 2"


def test_a_stage_set_by_hand_shows_everywhere_after_one_tick(svc, env):
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"), ("ACT 2 - g", "Comet", "b"))
    _log(env, _level("TestLich", 2))
    svc.tick()
    basis = svc.verdict_basis
    svc.evaluate_item_text("Item Class: Rings\nRarity: Normal\nRuby Ring\n--------\n")
    assert svc.last_card() is not None
    for label, by_hand in (("ACT 2", True), ("ACT 1", True), (None, False)):
        svc.set_stage_pin(label, pair_gen=svc.pair_gen)
        assert svc.last_card() is None and svc.verdict_basis != basis
        basis = svc.verdict_basis
        assert svc.tick()
        svc.refresh_page_data()
        stage = svc.page_data().panel.stage
        assert (stage.label, stage.by_hand) == (label or "ACT 1", by_hand)
        assert svc.live_state().stage_label == (label or "ACT 1")


def test_a_stage_menu_left_open_over_a_pair_switch_writes_nothing(svc, env):
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"), ("ACT 2 - g", "Comet", "b"))
    old = svc.pair_gen
    other = svc.create_pair("OtherOne", activate=True)
    with pytest.raises(PairError) as e:
        svc.set_stage_pin("ACT 2", pair_gen=old)
    assert e.value.code == "stale_card" and svc._pair["id"] == other.id
    assert svc._stage_pin() is None


def test_a_refresh_that_a_new_stage_overtook_is_dropped(svc, env, monkeypatch):
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"), ("ACT 2 - g", "Comet", "b"))
    svc.tick()
    real = svc.quest_rewards

    def slow():
        monkeypatch.setattr(svc, "quest_rewards", real)
        svc.set_stage_pin("ACT 2")
        return real()

    monkeypatch.setattr(svc, "quest_rewards", slow)
    before = svc.page_data()
    assert not svc.refresh_page_data() and svc.page_data() is before
    assert svc.refresh_page_data() and svc.page_data().panel.stage.label == "ACT 2"


@pytest.mark.parametrize(("level", "shown"), [(70, None), (58, None), (57, 58)])
def test_a_next_stage_floor_already_reached_has_no_from_level(svc, env, level, shown):
    _layout(env)
    _guided(svc, env, ("EARLY ENDGAME - g", "Spark", "a", 58), ("ENDGAME - g", "Comet", "b", 58))
    _log(env, _level("TestLich", level))
    svc.tick()
    svc.set_stage_pin("EARLY ENDGAME")
    svc.paste_pob_code(encode_pob_code(JANE))
    skills, tree = _pages(svc)
    assert [(c.stage, c.from_level) for c in skills.changes if c.stage] == [("ENDGAME", shown)]
    if level >= 58:  # below it the notable is held back
        assert [(r.stage, r.from_level) for r in tree.next] == [("ENDGAME", None)]


def test_a_unique_of_a_later_stage_never_names_a_past_level(svc, env):
    _guided(svc, env, ("EARLY ENDGAME - g", "Spark", "a", 58), ("ENDGAME - g", "Comet", "b", 58))
    path = env["buildplanner"] / "ENDGAME - g.build"
    data = json.loads(path.read_text(encoding="utf-8"))
    ring = {"inventory_id": "Ring1", "unique_name": "Death Rush"}
    data["inventory_slots"] = [{**ring, "level_interval": [58, 100]}]
    path.write_text(json.dumps(data), encoding="utf-8")
    _log(env, _level("TestLich", 70))
    svc.tick()
    svc.set_stage_pin("EARLY ENDGAME")
    worn = "Item Class: Rings\nRarity: Unique\nDeath Rush\nRuby Ring\n--------\nItem Level: 70\n"
    svc.mark_equipped("Ring 1", worn)
    guide = next(v for v in svc.character_slots() if v.slot == "Ring 1").guide
    assert (guide.status, guide.from_stage, guide.from_level) == ("later", "ENDGAME", None)


# -- leftovers ------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ["refresh", "eval"])
def test_a_load_running_while_old_gear_is_cleared_caches_no_stats(svc, monkeypatch, entry):
    def load(client, xml):
        svc.answer_remade(True)
        return {"Life": 1}, True

    monkeypatch.setattr(svc, "_build_for_engine", lambda: (JANE, None, None))
    monkeypatch.setattr(
        svc,
        "_engine_client",
        lambda idle: types.SimpleNamespace(
            eval_nodes=lambda *a: {"before": {}, "after": {}}, skills=jane_skills
        ),
    )
    monkeypatch.setattr(svc, "_ensure_loaded", load)
    monkeypatch.setattr("poecoach.core.services._stat_delta", lambda res: None)
    if entry == "refresh":
        svc.refresh_build_stats()
    else:  # a preview computed with the hidden gear is not handed out either
        with pytest.raises(EngineError, match="changed"):
            svc.eval_nodes(add=(1,))
    assert svc.build_stats() is None


def test_a_page_read_while_old_gear_is_cleared_is_not_published(svc, monkeypatch):
    real = svc._build_pages
    monkeypatch.setattr(svc, "_build_pages", lambda g: (real(g), svc.answer_remade(True))[0])
    assert svc.refresh_page_data() is False


def test_clearing_old_gear_drops_the_numbers_computed_with_it(svc):
    svc._stats = BuildStats()
    svc.answer_remade(True)
    assert svc.build_stats() is None
    svc._stats = kept = dataclasses.replace(BuildStats(), life=1)
    svc.answer_remade(False)
    assert svc.build_stats() is kept


@pytest.mark.parametrize("stats, dps", [({}, None), ({"dps": 0}, 0.0), ({"dps": 12.5}, 12.5)])
def test_a_dps_the_engine_does_not_give_stays_unknown(svc, env, stats, dps):
    xml = (Path(__file__).parents[1] / "fixtures" / "pob" / "jane_lich.xml").read_text("utf-8")
    svc._store_stats(xml, stats, svc._pair_gen, svc._cleared_gen)
    assert svc.build_stats().dps == dps


def test_a_no_stage_card_does_not_outlast_the_level_up(svc, env):
    _guided(svc, env, ("EARLY ENDGAME - g", "Spark", "b", 58))
    _log(env, _level("TestLich", 5))
    svc.tick()
    svc.evaluate_item_text(_item("01"))
    assert svc.last_card() is not None
    _log(env, _level("TestLich", 70))
    svc.tick()
    assert svc.last_card() is None


class _JewelTree(_TreeSource):
    """Plus a jewel socket, a node joined to nothing and one beyond it."""

    def tree(self, version="1_0"):
        reply = super().tree(version)
        for i, kind in ((3, "Socket"), (4, "Normal"), (5, "Notable")):
            reply["nodes"].append(
                {"id": i, "sid": f"n{i}", "name": f"n{i}", "type": kind, "x": i, "y": 0}
            )
        reply["edges"] += [[1, 3, 0], [4, 5, 0]]
        return reply


def test_a_from_nothing_save_keeps_its_nodes_and_routes_from_none_of_them(svc, env):
    ensure_layout(_JewelTree(), env["engine_root"].parent / "data", "v1")
    _guided(svc, env, ("ACT 1 - g", "Spark", "n5"))
    _log(env, _level("TestLich", 2), _level("TestLich", 12))
    svc.tick()
    xml = (
        '<PathOfBuilding2><Build targetVersion="0_1" level="12" className="Witch"/>'
        '<Tree activeSpec="1"><Spec classInternalId="1" ascendancyInternalId="" treeVersion="1_0" '
        'masteryEffects="" nodes="1,3,4"><Sockets><Socket nodeId="3" itemId="1"/></Sockets>'
        '</Spec></Tree><Items activeItemSet="1"><Item id="1">\nRarity: UNIQUE\nFrom Nothing\n'
        "Diamond\nRadius: Small\nImplicits: 0\nPassives in radius of Chaos Inoculation can be "
        'Allocated without being connected to your tree\n</Item><ItemSet id="1"/></Items>'
        "</PathOfBuilding2>"
    )
    svc.paste_pob_code(encode_pob_code(xml))
    tree = _pages(svc)[1]
    assert (tree.nodes, tree.dropped) == (frozenset({1, 3, 4}), 0)
    assert (tree.next, tree.unreached) == ((), 1)


# -- the guide panel ------------------------------------------------------------------------


def _two_guides(svc, env) -> None:
    """TestLich follows guide "g" (stage ACT 1); nothing of it may show for anyone else."""
    _guided(svc, env, ("ACT 1 - g", "Spark", "b"))
    _log(env, _level("TestLich", 7))
    svc.tick()


def test_the_panel_holds_the_guide_and_character_and_rebuilds_on_change(svc, env):
    _two_guides(svc, env)
    assert svc.refresh_page_data() is True
    panel = svc.page_data().panel
    assert (panel.status, panel.stage.label, panel.level, panel.last) == ("ok", "ACT 1", 7, None)
    assert [v.label for v in panel.stages] == ["ACT 1"] and panel.numbers == "no_build"
    assert panel.skills is svc.page_data().skills and panel.tree is svc.page_data().tree
    assert svc._client is None  # the panel never asks PoB

    _log(env, _level("TestLich", 8))
    svc.tick()
    assert svc.refresh_page_data() is True and svc.page_data().panel.level == 8

    svc.evaluate_item_text(_item("20"))
    assert svc.refresh_page_data() is True
    last = svc.page_data().panel.last
    assert (last.name, last.current) == ("Death Rush", True)


def test_no_pair_publishes_a_no_guide_panel(svc, env):
    _two_guides(svc, env)
    svc.refresh_page_data()
    svc.delete_pair(svc.pair_state().pair.id)
    assert svc.page_data().panel == GuidePanel("no_guide")
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert (panel.status, panel.stage, panel.skills, panel.tree, panel.last) == (
        "no_guide",
        None,
        None,
        None,
        None,
    )


@pytest.mark.parametrize("state_is_behind", [False, True])
def test_nothing_of_the_old_pair_reaches_the_panel_after_a_switch(
    svc, env, monkeypatch, state_is_behind
):
    _two_guides(svc, env)
    missing = env["buildplanner"] / "gone.build"
    missing.write_bytes((env["buildplanner"] / "ACT 1 - g.build").read_bytes())
    old = svc.pair_state().pair.id
    svc.set_pair_guide(old, SourceChoice("planner", path=missing))
    missing.unlink()
    svc.evaluate_item_text(_item("01"))
    svc.refresh_page_data()
    assert svc.page_data().panel.status == "guide_missing"
    assert svc.page_data().panel.guide_file == "gone.build"
    if state_is_behind:  # the switch is done, the cached PairState is not yet re-read
        monkeypatch.setattr(svc, "_refresh_pair_state", lambda: None)
    _switch(svc)
    assert svc.page_data().panel == GuidePanel("no_guide")  # not for one update
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert (panel.status, panel.guide_file, panel.stage, panel.gear, panel.last) == (
        "other_character",  # the log still shows TestLich
        None,
        None,
        (),
        None,
    )


def test_changing_the_guide_drops_the_old_panel_at_once(svc, env):
    _two_guides(svc, env)
    svc.refresh_page_data()
    assert svc.page_data().panel.stages
    other = env["buildplanner"] / "ACT 3 - h.build"
    _guide(env, "ACT 3 - h", "Comet", "b")
    data = json.loads(other.read_text(encoding="utf-8")) | {"link": "https://example.invalid/h"}
    other.write_text(json.dumps(data), encoding="utf-8")
    svc.tick()
    svc.set_pair_guide(svc.pair_state().pair.id, SourceChoice("planner", path=other))
    assert svc.page_data().panel == GuidePanel("no_guide")
    svc.refresh_page_data()
    assert [v.label for v in svc.page_data().panel.stages] == ["ACT 3"]


@pytest.mark.parametrize("saved", [1, 2])
def test_the_panel_stops_when_another_character_is_played(svc, env, saved):
    _two_guides(svc, env)
    ids = [svc.create_pair("Other", name=f"Other {n}").id for n in range(saved)]
    _log(env, _level("Other", 30))
    svc.tick()
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert (panel.status, panel.character, panel.playing) == (
        "other_character",
        "TestLich",
        "Other",
    )
    assert (panel.stage, panel.level, panel.steps, panel.gear) == (None, None, (), ())
    assert panel.switch_to == (ids[0] if saved == 1 else None)  # two saved: the user picks


def test_building_the_panel_never_starts_the_engine(svc):
    svc.refresh_page_data()
    svc._guide_panel()
    assert svc._client is None


def test_a_refresh_with_the_panel_stays_cheap(svc, monkeypatch):
    # counted, not timed: a busy PC must not fail it
    svc.mark_equipped("Helmet", _item("13"))
    svc.refresh_page_data()  # warm the parse cache
    calls = Counter()

    def counted(name, real):
        def run(*args, **kw):
            calls[name] += 1
            return real(*args, **kw)

        return run

    monkeypatch.setattr(services, "parse_item", counted("parse", services.parse_item))
    monkeypatch.setattr(services, "build_guide_panel", counted("panel", services.build_guide_panel))
    monkeypatch.setattr(services, "EngineClient", counted("engine", services.EngineClient))
    for _ in range(5):
        svc.refresh_page_data()
    assert calls == {"panel": 5}
