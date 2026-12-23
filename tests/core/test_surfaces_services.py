"""Services for the surfaces (3.0): build stats, tree hooks, card history, display mode."""

import dataclasses
import json
import shutil
import threading
import types
from pathlib import Path

import pytest
from stand_in import jane_skills

from poecoach.calc.engine import EngineClient, EngineError
from poecoach.core.models import SCHEMA, BuildStats, CardHistoryRow, Method, StatDelta, VerdictKind
from poecoach.core.services import DEFAULT_SETTINGS, Services
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import resistance_penalty, set_resistance_penalty

FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")

_ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")


def _side(dps=100.0, ehp=1000.0, life=50, resist=75):
    side = {
        "dps": dps,
        "TotalEHP": ehp,
        "Life": life,
        "EnergyShield": 20,
        "Mana": 30,
        "Spirit": 100,
        "Str": 10,
        "Dex": 20,
        "Int": 30,
    }
    for e in _ELEMENTS:
        side[f"{e}Resist"] = resist
        side[f"Missing{e}Resist"] = 75 - resist
    return side


class Client:
    skills = jane_skills

    def __init__(self, fail=False):
        self.loads = 0
        self.fail = fail

    def load(self, xml):
        self.loads += 1
        if self.fail:
            raise EngineError("worker would not start")
        return {**_side(resist=60), "legacy_tree": 0, "showAverage": 0}

    def eval_nodes(self, add=(), remove=(), attribute=None):
        self.args = (tuple(add), tuple(remove), attribute)
        return {"before": _side(), "after": _side(dps=120.0, ehp=1100.0, life=80, resist=70)}

    def eval_item(self, slot, text):
        return {
            "before": _side(),
            "after": _side(dps=110.0, ehp=1050.0),
            "delta": {"dps": 10.0, "TotalEHP": 50.0, "Life": 0, "EnergyShield": 0},
        }

    def close(self):
        pass


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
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
    (env["pob_builds"]).mkdir()
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    s._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version="v1", state="ready"),
        root=env["engine_root"],
    )
    yield s
    s.close()


def test_no_gear_no_stats_and_no_error(svc):
    svc._client = Client()
    assert svc.build_stats() is None
    assert svc.refresh_build_stats() is False
    assert svc.build_stats() is None and svc.build_stats_error() is None


def test_refresh_fills_the_stats_and_tick_reports_it_once(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = Client()
    svc.tick()  # settle
    svc._live = dataclasses.replace(svc._live, act=3)  # the composed build carries act 3's penalty
    assert svc.refresh_build_stats() is True
    s = svc.build_stats()
    assert s is not None
    assert (s.life, s.es, s.mana, s.spirit, s.ehp, s.dps) == (50, 20, 30, 100, 1000.0, 100.0)
    assert (s.str_, s.dex, s.int_) == (10, 20, 30)
    assert s.res["fire"] == 60 and s.res_missing["chaos"] == 15
    assert s.res_penalty == -20 and s.engine_version == "v1" and s.snapshot is not None
    assert s.class_ and s.ascendancy and s.level and s.legacy_tree is False
    assert svc.tick() is True and svc.tick() is False
    svc._live = dataclasses.replace(svc._live, act=3)  # tick() recomputed it from the log
    assert svc.refresh_build_stats() is False  # same build, same numbers
    assert client.loads == 1


def test_a_verdict_check_fills_the_cache_too(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = Client()
    assert svc.build_stats() is None
    svc._run_pob(
        svc.current_build_xml(), "item", None, ("Helmet",), svc._pair_gen, svc._cleared_gen
    )
    assert svc.build_stats() is not None


def test_an_engine_failure_is_an_error_not_a_raise(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = Client(fail=True)
    assert svc.refresh_build_stats() is True
    assert svc.build_stats() is None and "would not start" in svc.build_stats_error()


def test_eval_nodes_loads_the_build_and_returns_a_delta(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = Client()
    d = svc.eval_nodes(add=(5, 6), attribute=(7, "Strength"))
    assert isinstance(d, StatDelta)
    assert (d.life, d.es, d.ehp) == (30, 0, 100.0)
    assert d.dps_pct == pytest.approx(20.0)
    assert d.res == {"fire": -5.0, "cold": -5.0, "lightning": -5.0, "chaos": -5.0}
    assert client.args == ((5, 6), (), (7, "Strength")) and client.loads == 1
    assert svc.build_stats() is not None
    svc.eval_nodes(remove=(5,))
    assert client.loads == 1  # the loaded build is reused


def test_a_build_without_a_penalty_config_gets_the_unknown_act_value(svc):
    assert resistance_penalty(JANE) is None  # the fixture carries no config
    svc._store_stats(JANE, {**_side(), "legacy_tree": 0}, svc._pair_gen, svc._cleared_gen)
    assert svc.build_stats().res_penalty == -60


def test_an_ehp_pob_has_no_number_for_is_unknown_never_zero(svc, monkeypatch):
    """The worker sends 0 for a missing or infinite one."""
    svc._store_stats(JANE, {**_side(ehp=0), "legacy_tree": 0}, svc._pair_gen, svc._cleared_gen)
    assert svc.build_stats().ehp is None and svc.build_stats().life == 50
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = Client()
    monkeypatch.setattr(
        client, "eval_nodes", lambda *a: {"before": _side(), "after": _side(dps=120.0, ehp=0)}
    )
    d = svc.eval_nodes(add=(5,))
    assert d.ehp is None and d.dps_pct == pytest.approx(20.0)


def test_eval_nodes_without_a_build_raises_engine_error(svc):
    svc._client = Client()
    with pytest.raises(EngineError, match="no gear"):
        svc.eval_nodes(add=(1,))


def test_a_verdict_after_a_tree_preview_is_the_same_as_before(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = client = Client()
    xml = svc.current_build_xml()
    before = svc._run_pob(xml, "item", None, ("Helmet",), svc._pair_gen, svc._cleared_gen)
    svc.eval_nodes(add=(5, 6))
    assert svc._run_pob(xml, "item", None, ("Helmet",), svc._pair_gen, svc._cleared_gen) == before
    assert client.loads == 1


class _OrderLock:
    """An RLock that records whether _engine_lock was held at each acquire."""

    def __init__(self, engine_lock):
        self._lock = threading.RLock()
        self._engine_lock = engine_lock
        self.taken_under_engine_lock = False

    def __enter__(self):
        self.taken_under_engine_lock |= self._engine_lock.locked()
        return self._lock.__enter__()

    def __exit__(self, *exc):
        return self._lock.__exit__(*exc)


@pytest.mark.parametrize("entry", ["run_pob", "refresh", "eval_nodes"])
def test_creating_the_client_never_takes_the_main_lock_under_the_engine_lock(
    svc, monkeypatch, entry
):
    # lock order is _lock, then _engine_lock: taking _lock inside _engine_lock can deadlock
    # against check_item, which holds _lock while it waits for _engine_lock
    svc.paste_pob_code(encode_pob_code(JANE))
    xml = svc.current_build_xml()
    order = _OrderLock(svc._engine_lock)
    svc._lock = order
    monkeypatch.setattr(EngineClient, "from_manager", classmethod(lambda cls, m, **kw: Client()))
    assert svc._client is None
    if entry == "run_pob":
        svc._run_pob(xml, "item", None, ("Helmet",), svc._pair_gen, svc._cleared_gen)
    elif entry == "refresh":
        svc.refresh_build_stats()
    else:
        svc.eval_nodes(add=(5,))
    assert svc._client is not None
    # (the cache write after the engine call is made once the lock is released)
    assert order.taken_under_engine_lock is False


def test_tree_layout_is_none_until_the_file_exists_then_cached(svc, env):
    from poecoach.tree.layout import layout_path

    assert svc.tree_layout() is None
    path = layout_path(env["engine_root"].parent / "data", "1_0")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert svc.tree_layout() is None  # unreadable: no crash


def test_game_display_mode_reads_the_config_ini(svc, env):
    assert svc.game_display_mode() is None
    shutil.copy(FIX / "config" / "display_windowed_fullscreen.ini", env["config_ini"])
    assert svc.game_display_mode() == "windowed_fullscreen"
    shutil.copy(FIX / "config" / "display_fullscreen.ini", env["config_ini"])
    assert svc.game_display_mode() == "fullscreen"


def test_recent_cards_newest_first_with_the_stored_numbers(svc, env):
    shutil.copy(FIX / "clientlog" / "campaign.txt", env["client_log"])
    shutil.copytree(FIX / "build", env["buildplanner"])
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    svc.tick()
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = Client()
    assert svc.recent_cards() == []
    items = sorted((FIX / "items").glob("0[12]_*.txt"))
    for p in items:
        text = p.read_text(encoding="utf-8")
        svc.check_item(text, svc.evaluate_item_text(text))
    rows = svc.recent_cards()
    assert 1 <= len(rows) <= len(items)
    assert [r.id for r in rows] == sorted((r.id for r in rows), reverse=True)
    r = rows[0]
    assert r.item_name and r.item_text and r.at and isinstance(r.kind, VerdictKind)
    assert len(svc.recent_cards(limit=1)) == 1 and svc.recent_cards(limit=0) == []


def test_stats_pob_did_not_report_stay_unknown_not_zero(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = Client()
    assert svc.refresh_build_stats() is True
    s = svc.build_stats()
    assert (s.max_hit, s.max_hit_unlimited, s.req) == ({}, (), {})
    assert (s.armour, s.evasion, s.block, s.phys_reduction) == (None, None, None, None)
    assert (s.avg_hit, s.hits_per_s, s.hit_chance) == (None, None, None)


def test_extra_stats_are_stored_and_unlimited_max_hit_is_listed(svc):
    class Extra(Client):
        def load(self, xml):
            return {
                **super().load(xml),
                "PhysicalMaximumHitTaken": 4981,
                "FireMaximumHitTaken": 0,
                "unlimited": ["ChaosMaximumHitTaken"],
                "Armour": 18246,
                "Evasion": 0,
                "EffectiveBlockChance": 28,
                "PhysicalDamageReduction": 65,
                "AverageHit": 11526.3,
                "HitRate": 1.24,
                "HitChance": 86,
                "ReqDex": 35,
            }

    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = Extra()
    assert svc.refresh_build_stats() is True
    s = svc.build_stats()
    assert s.max_hit == {"physical": 4981.0, "fire": 0.0}
    assert s.max_hit_unlimited == ("chaos",)
    assert (s.armour, s.evasion, s.block, s.phys_reduction) == (18246, 0, 28.0, 65.0)
    assert (s.avg_hit, s.hits_per_s, s.hit_chance, s.req) == (11526.3, 1.24, 86.0, {"dex": 35})


def _guided(svc, env):
    shutil.copy(FIX / "clientlog" / "campaign.txt", env["client_log"])
    shutil.copytree(FIX / "build", env["buildplanner"])
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    svc.tick()
    svc.paste_pob_code(encode_pob_code(JANE))
    svc._client = Client()
    return [p.read_text(encoding="utf-8") for p in sorted((FIX / "items").glob("0[12]_*.txt"))]


def _evaluations(svc):
    return svc._db.execute("SELECT * FROM evaluations ORDER BY id").fetchall()


def test_loot_shows_only_the_active_pairs_checks(svc, env):
    first, second = _guided(svc, env)
    pair_a = svc._pair["id"]
    svc.check_item(first, svc.evaluate_item_text(first))
    mine = svc.recent_cards()
    assert len(mine) == 1
    svc.create_pair("Other", activate=True)
    assert svc.recent_cards() == []
    svc.evaluate_item_text(second)
    svc.activate_pair(pair_a)
    assert svc.recent_cards() == mine


def test_a_pob_check_updates_the_fast_row_and_keeps_the_whole_verdict(svc, env):
    text = _guided(svc, env)[0]
    fast = svc.evaluate_item_text(text)
    assert fast.verdict is not None
    card = svc.check_item(text, fast)
    assert card.verdict.method is Method.POB
    (stored,) = _evaluations(svc)
    assert stored["character_id"] == svc._pair["character_id"]
    (row,) = svc.recent_cards()
    assert row.verdict == card.verdict and row.method is Method.POB
    assert (row.at, row.stage_label) == (card.verdict.created_at, card.verdict.stage_label)


def test_history_rows_carry_the_live_cards_candidate_slots(svc, env):
    text = _guided(svc, env)[0]
    card = svc.evaluate_item_text(text)
    (row,) = svc.recent_cards()
    assert card.candidate_slots and row.candidate_slots == card.candidate_slots
    assert type(row).from_json(row.to_json()) == row


def test_a_card_for_another_pair_is_not_stored_for_the_new_one(svc, env):
    text = _guided(svc, env)[0]
    fast = svc.evaluate_item_text(text)
    old = svc._pair["character_id"]
    svc.create_pair("Other", activate=True)
    assert svc.check_item(text, fast) is fast
    assert [r["character_id"] for r in _evaluations(svc)] == [old]


def test_loot_keeps_one_row_per_item_with_the_newest_check(svc, env):
    first, second = _guided(svc, env)
    svc.evaluate_item_text(first)
    svc.evaluate_item_text(second)
    svc._db.execute(
        "UPDATE evaluations SET verdict_json = "
        "json_set(verdict_json, '$.created_at', '2020-01-01T00:00:00+00:00')"
    )
    svc.evaluate_item_text(first)
    rows = svc.recent_cards()
    assert [r.item_text for r in rows] == [first, second]
    assert rows[0].at > rows[1].at
    assert len(_evaluations(svc)) == 3  # history is kept, only the list is deduplicated


def test_loot_hides_old_rows_without_a_character_and_needs_a_pair(svc, env):
    text = _guided(svc, env)[0]
    svc.evaluate_item_text(text)
    svc._db.execute("UPDATE evaluations SET character_id = NULL")
    assert svc.recent_cards() == []
    assert len(_evaluations(svc)) == 1
    svc.evaluate_item_text(text)
    svc.delete_pair(svc._pair["id"])
    assert svc.recent_cards() == []


@pytest.mark.parametrize(
    "broken", [None, "", "not json", "5", "[]", '{"schema": "poecoach/3"}', '{"schema": "x"}']
)
def test_loot_tolerates_a_missing_or_broken_stored_verdict(svc, env, broken):
    svc.evaluate_item_text(_guided(svc, env)[0])
    svc._db.execute("UPDATE evaluations SET verdict_json = ?", (broken,))
    (row,) = svc.recent_cards()
    assert row.verdict is None and row.stage_label is None and row.at


def test_claiming_the_old_placeholder_keeps_its_checks(svc, env):
    svc.evaluate_item_text(_guided(svc, env)[0])
    old = svc._db.execute("INSERT INTO characters (name) VALUES ('My character')").lastrowid
    svc._db.execute("UPDATE evaluations SET character_id = ?", (old,))
    svc.set_setting("pairs.claimed", False)
    svc._claim_placeholder(svc._pair["character_id"])
    assert len(svc.recent_cards()) == 1


def test_new_settings_have_defaults_and_defaults_are_not_shared(svc):
    assert svc.get_setting("overlay.hotkey") == "Ctrl+G"
    assert svc.get_setting("overlay.opacity") == "solid"
    assert svc.get_setting("overlay.geometry") is None
    assert [k for k in DEFAULT_SETTINGS if k.startswith("overlay.")] == [
        "overlay.opacity",
        "overlay.geometry",
        "overlay.hotkey",
        "overlay.view_hotkey",
        "overlay.strip",
        "overlay.text",
        "overlay.hint_shown",
    ]
    places = svc.get_setting("overlay.geometry", {})
    places["junk"] = 1
    assert DEFAULT_SETTINGS["overlay.geometry"] is None


@pytest.mark.parametrize(
    "key, old, now, chosen",
    [
        ("overlay.hotkey", None, "Ctrl+G", "F6"),
        ("overlay.opacity", 0.90, "solid", "see_through"),
    ],
)
def test_a_stored_old_overlay_default_reads_as_todays(svc, key, old, now, chosen):
    svc.set_setting(key, old)
    assert svc.get_setting(key) == now
    svc.set_setting(key, chosen)
    assert svc.get_setting(key) == chosen


def test_resistance_penalty_reads_the_config():
    assert resistance_penalty(set_resistance_penalty(JANE, -20)) == -20
    assert resistance_penalty(set_resistance_penalty(JANE, 0)) == 0


def test_surface_models_round_trip():
    stats = BuildStats(
        level=12,
        class_="Witch",
        ascendancy="Infernalist",
        tree_version="0_4",
        life=1,
        es=2,
        ehp=3.5,
        str_=4,
        res={"fire": 75.0},
        res_missing={"cold": 10.0},
        res_penalty=-20,
        computed_at="t",
    )
    d = stats.to_dict()
    assert d["schema"] == SCHEMA and d["class"] == "Witch" and d["str"] == 4
    assert BuildStats.from_dict(json.loads(json.dumps(d))) == stats
    row = CardHistoryRow(
        id=1, at="t", item_name="x", kind=list(VerdictKind)[0], method=Method.POB, dps_pct=1.0
    )
    assert row.to_dict()["schema"] == SCHEMA
    assert CardHistoryRow.from_dict(json.loads(json.dumps(row.to_dict()))) == row


@pytest.mark.pob
def test_build_stats_and_eval_nodes_with_the_real_engine(env):
    from poecoach.engine.manager import EngineManager

    status = EngineManager().status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    env["pob_builds"].mkdir()
    s = Services(**{**env, "engine_root": None})
    try:
        s.create_pair("TestLich", activate=True)
        s.paste_pob_code(encode_pob_code(JANE))
        s._live = dataclasses.replace(s._live, act=3)
        assert s.refresh_build_stats() is True, s.build_stats_error()
        st = s.build_stats()
        assert st is not None
        assert st.life > 0 and st.es > 0 and st.ehp > 0 and st.dps > 0
        assert st.res_penalty == -20 and st.engine_version and st.ascendancy == "Lich"
        assert set(st.res) == {"fire", "cold", "lightning", "chaos"}
        assert set(st.max_hit) == {"physical", "fire", "cold", "lightning", "chaos"}
        assert st.req == {"str": 15, "dex": 20, "int": 82} and st.armour == 53
        with pytest.raises(EngineError):  # a node that doesn't exist: the worker says no
            s.eval_nodes(add=(999999999,))
    finally:
        s.close()


def test_the_stage_pin_lives_on_the_pair_not_in_settings(svc):
    svc.set_stage_pin("Act 2")
    seen = []
    svc._db.set_trace_callback(seen.append)
    assert svc._stage_pin() == "Act 2"
    svc._guide_panel()
    svc._db.set_trace_callback(None)
    assert not any("guide." in q for q in seen)
    svc.set_stage_pin(True)  # a bool is not a pin
    assert svc._stage_pin() is None
