"""One resolved main skill behind every DPS number, item check and tree preview (plan §5, §6.4)."""

import re
import shutil
import sqlite3
import types
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path

import pytest

from poecoach.calc.engine import NO_DPS, EngineClient, EngineError
from poecoach.core import mainskill, services
from poecoach.core.services import PairError, Services, SourceChoice
from poecoach.engine.manager import EngineManager
from poecoach.ingest.buildfile import PriorityLine, Slot
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import read_skill_marks, write_build

FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")

MARKED = "SoulExtractionPlayer"  # the fixture's main group: three supports
RIVAL = "EssenceDrainPlayer"  # three supports too
SMALL = "DarkEffigyPlayer"  # two
NAMES = {MARKED: "Soul Extraction", RIVAL: "Essence Drain", SMALL: "Dark Effigy"}
AUTO = {MARKED: 100.0, SMALL: 900.0}
ASK = {MARKED: 100.0, RIVAL: 150.0, SMALL: 900.0}

_ELEMENTS = ("Fire", "Cold", "Lightning", "Chaos")


def _side(dps):
    side = {"TotalEHP": 1000.0, "Life": 50, "EnergyShield": 20, "Mana": 30, "Spirit": 100}
    side |= {"Str": 10, "Dex": 20, "Int": 30}
    for e in _ELEMENTS:
        side[f"{e}Resist"], side[f"Missing{e}Resist"] = 75, 0
    return side if dps is None else side | {"dps": dps}


class Engine:
    """Skills and numbers follow the loaded XML: a group is its first gem."""

    def touch(self):
        pass

    def __init__(self, values, unit="per_s"):
        self.values, self.unit = dict(values), unit
        self.loads = 0
        self.asked = []  # (group, index) extras of each item check
        self.hook = None
        self.lose = False

    def _ids(self):
        return [g[0].get("skillId") if g else None for g in read_skill_marks(self.xml).groups]

    def _marked(self):
        ids = self._ids()
        return ids[min(read_skill_marks(self.xml).main_group, len(ids)) - 1]

    def load(self, xml):
        self.loads += 1
        self.xml = xml
        value = self.values.get(self._marked())
        stats = _side(value) | {"legacy_tree": 0, "showAverage": 0}
        stats |= {"AverageHit": 5.0, "HitRate": 2.0, "HitChance": 90.0}
        return stats if value is None else stats | {"dps_unit": self.unit}

    def skills(self):
        rows = [
            {
                "group": n,
                "saved": n,
                "index": 1,
                "id": sid,
                "name": NAMES[sid],
                "value": self.values.get(sid),
                "unit": self.unit if self.values.get(sid) else None,
                "granted": False,
                "triggered": False,
            }
            for n, sid in enumerate(self._ids(), 1)
            if sid in NAMES
        ]
        return {"skills": rows, "enemy": "Pinnacle"}

    def eval_item(self, slot, text, extras=()):
        if self.hook:
            self.hook()
        value = self.values.get(self._marked())
        if value is None:
            raise EngineError(f"{NO_DPS} for the main skill with this change")
        self.asked.append(tuple(extras))
        if self.lose:  # as the worker: no dps after, none in the delta, the skill named
            return {
                "before": _side(value),
                "after": _side(None),
                "delta": {"TotalEHP": 0.0, "Life": 0, "EnergyShield": 0},
                "stops": [NAMES[self._marked()]],
                "extras": [{"group": g, "index": i, "dps_pct": 7.0} for g, i in extras],
            }
        return {
            "before": _side(value),
            "after": _side(value * 1.1),
            "delta": {"dps": value * 0.1, "TotalEHP": 0.0, "Life": 0, "EnergyShield": 0},
            "extras": [{"group": g, "index": i, "dps_pct": 7.0} for g, i in extras],
        }

    def eval_nodes(self, add=(), remove=(), attribute=None):
        value = self.values[self._marked()]
        return {"before": _side(value), "after": _side(value * 2)}

    def close(self):
        pass


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    bp = tmp_path / "BuildPlanner"
    shutil.copytree(FIX / "build", bp)
    ini = tmp_path / "Config.ini"
    ini.write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    (tmp_path / "PobBuilds").mkdir()
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": ini,
        "buildplanner": bp,
        "engine_root": tmp_path / "engine" / "pob",
        "pob_builds": tmp_path / "PobBuilds",
    }


def _open(env, engine=None):
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    s.tick()
    s._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version="v1", state="ready"),
        root=env["engine_root"],
    )
    s._layout_tried = "v1"
    s._client = engine
    return s


@pytest.fixture
def svc(env):
    s = _open(env, Engine(AUTO))
    s.paste_pob_code(encode_pob_code(JANE))
    yield s
    s.close()


def _item():
    return next((FIX / "items").glob("01_*.txt")).read_text(encoding="utf-8")


def _refused(card):
    assert card.verdict.answer.outcome.value == "cant_tell"
    return card.verdict.answer.findings[0].code


def _check(svc):
    fast = svc.evaluate_item_text(_item())
    return svc.check_item(_item(), fast)


def _main(svc):
    svc.refresh_build_stats()
    svc.refresh_page_data()
    return svc.page_data().main_skill


def _pick(svc, *ids):
    at = {s.id: (s.group, s.index) for s in _main(svc).options}
    svc.set_main_skill(tuple(at[i] for i in ids), pair_gen=svc.pair_gen)
    return _main(svc)


def _rows(svc):
    _main(svc)
    return svc.page_data().skills.rows


def _main_rows(svc):
    return [r.name for r in svc.page_data().skills.rows if r.main]


def _lose_number(svc, sid):
    """`sid` is left without a number, and the build is listed again."""
    del svc._client.values[sid]
    svc._loaded, svc._listing = None, {}  # as after the save changed
    svc._cleared_gen += 1
    svc._stats = None
    return _main(svc)


def _at(main, sid):
    return next((s.group, s.index) for s in (main.main, *main.extras, *main.options) if s.id == sid)


def _save(svc, env, xml):
    path = env["pob_builds"] / "mine.xml"
    path.write_text(xml, encoding="utf-8")
    build = svc.pair_state().pair.build
    if build is None or build.kind != "save":
        svc.set_pair_build(svc.pair_state().pair.id, SourceChoice("save", path=path))
    else:
        assert svc.sync_my_build() == "updated"
    svc.tick()


def _groups(change):
    """JANE with its <Skill> groups rearranged by `change`."""
    root = ET.fromstring(JANE)
    skill_set = root.find("Skills/SkillSet")
    groups = skill_set.findall("Skill")
    for g in groups:
        skill_set.remove(g)
    skill_set.extend(change(groups))
    return ET.tostring(root, encoding="unicode")


def _without(sid):
    return _groups(lambda gs: [g for g in gs if g.find("Gem").get("skillId") != sid])


def test_the_marked_skill_drives_every_number(svc):
    main = _main(svc)
    assert (main.state, main.main.id, main.enemy) == ("auto", MARKED, "Pinnacle")
    stats = svc.build_stats()
    assert (stats.dps, stats.dps_label) == (100.0, "DPS")
    card = _check(svc)
    assert card.verdict.method.value == "pob"
    assert card.verdict.dps_pct == pytest.approx(10.0)
    assert (card.verdict.main_skill, card.verdict.extra_dps) == (main.main.name, ())
    assert svc.eval_nodes(add=(5,)).dps_pct == pytest.approx(100.0)
    svc.refresh_page_data()
    assert _main_rows(svc) == ["Soul Extraction"]
    assert svc._client.loads == 1  # the mark is already the loaded one


def test_a_choice_drives_every_number_and_extras_stay_apart(svc):
    svc._client.values = {**AUTO, RIVAL: 40.0}
    main = _pick(svc, RIVAL, SMALL)
    assert (main.state, main.main.id) == ("chosen", RIVAL)
    assert [s.id for s in main.extras] == [SMALL]
    assert svc.build_stats().dps == 40.0  # never 940
    loads = svc._client.loads
    card = _check(svc)
    assert card.verdict.main_skill == "Essence Drain"
    assert card.verdict.extra_dps == (("Dark Effigy", 7.0),)
    assert svc._client.asked[-1] == ((main.extras[0].group, 1),)
    assert read_skill_marks(svc._client.xml).main_group == main.main.group
    assert svc.eval_nodes(add=(5,)).dps_pct == pytest.approx(100.0)
    assert svc._client.loads == loads  # no reload for a check or a preview
    svc.refresh_page_data()
    assert _main_rows(svc) == ["Essence Drain"]
    row = svc.recent_cards()[0]
    assert (row.main_skill, row.extra_dps) == ("Essence Drain", (("Dark Effigy", 7.0),))
    assert svc.page_data().cards[0].main_skill == "Essence Drain"


def test_a_row_without_a_pob_verdict_names_no_skill(svc):
    svc.evaluate_item_text(_item())
    row = svc.recent_cards()[0]
    assert (row.main_skill, row.extra_dps) == (None, ())


def test_no_picks_goes_back_to_automatic(svc):
    _pick(svc, SMALL)
    assert svc.build_stats().dps == 900.0
    assert _pick(svc).state == "auto"
    assert svc.build_stats().dps == 100.0


@pytest.mark.parametrize(
    ("values", "state", "why", "code"),
    [
        (ASK, "ask", "pick your main skill", "main_skill"),
        ({}, "none", "no damage skill found", "no_skill"),
    ],
)
def test_without_a_main_skill_dps_is_unknown_everywhere(svc, values, state, why, code):
    svc._client.values = dict(values)
    assert _main(svc).state == state
    stats = svc.build_stats()
    assert (stats.dps, stats.avg_hit, stats.hits_per_s, stats.hit_chance) == (None,) * 4
    assert stats.life == 50  # the defences don't depend on the skill
    assert _main_rows(svc) == []
    assert svc.page_data().skills.rows
    card = _check(svc)
    assert card.verdict.method.value != "pob" and card.verdict.dps_pct is None
    assert _refused(card) == code
    assert card.verdict.main_skill is None
    with pytest.raises(EngineError, match=why):
        svc.eval_nodes(add=(5,))


def test_an_item_that_loses_the_number_is_worse(svc):
    _main(svc)
    svc._client.lose = True
    card = _check(svc)
    v = card.verdict
    assert v.dps_pct is None and v.kind.value == "skip"
    assert v.answer.outcome.value == "worse" and v.reason == "Stops Soul Extraction."


def test_a_chosen_skill_without_a_number_is_unknown(svc):
    _pick(svc, SMALL)
    del svc._client.values[SMALL]
    svc._loaded, svc._listing = None, {}  # as after the save changed
    svc._cleared_gen += 1
    svc._stats = None
    main = _main(svc)
    assert (main.state, main.main.id) == ("chosen", SMALL)
    assert svc.build_stats().dps is None
    assert _refused(_check(svc)) == "no_dps"


def test_an_extra_without_a_number_survives_another_change(svc):
    svc._client.values = {**AUTO, RIVAL: 40.0}
    _pick(svc, RIVAL, SMALL)
    main = _lose_number(svc, SMALL)
    assert [(s.id, s.value) for s in main.extras] == [(SMALL, None)]
    svc.set_main_skill((_at(main, MARKED), _at(main, SMALL)), pair_gen=svc.pair_gen)
    main = _main(svc)
    assert (main.main.id, [s.id for s in main.extras]) == (MARKED, [SMALL])
    assert svc.build_stats().dps == 100.0


def test_a_main_skill_without_a_number_takes_an_extra(svc):
    _pick(svc, SMALL)
    main = _lose_number(svc, SMALL)
    svc.set_main_skill((_at(main, SMALL), _at(main, MARKED)), pair_gen=svc.pair_gen)
    main = _main(svc)
    assert (main.state, main.main.id, main.main.value) == ("chosen", SMALL, None)
    assert [s.id for s in main.extras] == [MARKED]
    assert svc.build_stats().dps is None


def test_only_the_options_and_the_present_choice_can_be_picked(svc):
    svc._client.values = {**AUTO, RIVAL: 40.0}
    _pick(svc, SMALL)
    main = _lose_number(svc, SMALL)
    held, a, b = (_at(main, sid) for sid in (SMALL, MARKED, RIVAL))
    for bad in (((99, 1),), (held, (held[0], 2)), (held, held), (held, a, b, (99, 1))):
        with pytest.raises(ValueError):
            svc.set_main_skill(bad, pair_gen=svc.pair_gen)
    # one without a number that nobody chose stays out
    svc.set_main_skill((a,), pair_gen=svc.pair_gen)
    main = _main(svc)
    with pytest.raises(ValueError):
        svc.set_main_skill((a, held), pair_gen=svc.pair_gen)


@pytest.mark.parametrize("values", [ASK, AUTO])
def test_no_row_moves_when_the_main_skill_changes(svc, values):
    svc._client.values = dict(values)
    _main(svc)

    def names():
        return [r.name for r in svc.page_data().skills.rows]

    before = names()
    _pick(svc, SMALL)
    assert names() == before and _main_rows(svc) == ["Dark Effigy"]


def test_no_row_moves_when_the_chosen_skill_is_gone(env):
    svc = _open(env, Engine(AUTO))
    try:
        _save(svc, env, _without(SMALL))
        before = [r.name for r in _rows(svc)]
        _save(svc, env, JANE)
        _pick(svc, SMALL)
        _save(svc, env, _without(SMALL))
        assert _main(svc).state == "missing"
        assert [r.name for r in _rows(svc)] == before
    finally:
        svc.close()


@pytest.mark.parametrize(
    ("unit", "label"),
    [("per_s", "DPS"), ("dot", "DoT DPS"), ("per_use", "Per use"), ("per_minion", "Per minion")],
)
def test_the_dps_label_follows_the_unit(svc, unit, label):
    svc._client.unit = unit
    svc.refresh_build_stats()
    assert svc.build_stats().dps_label == label


def test_switching_clears_the_numbers_and_the_card_but_not_the_pair(svc):
    main = _main(svc)
    _check(svc)
    gen = svc.pair_gen
    svc.tick()
    at = next((s.group, s.index) for s in main.options if s.id == SMALL)
    svc.set_main_skill((at,), pair_gen=gen)
    assert svc.pair_gen == gen
    assert svc.build_stats() is None and svc.last_card() is None
    assert svc.tick() is True


def test_an_old_page_writes_nothing(svc):
    main = _main(svc)
    at = next((s.group, s.index) for s in main.options if s.id == SMALL)
    with pytest.raises(PairError) as e:
        svc.set_main_skill((at,), pair_gen=svc.pair_gen - 1)
    assert e.value.code == "stale_card"
    for bad in (((99, 1),), (at, at)):
        with pytest.raises(ValueError):
            svc.set_main_skill(bad, pair_gen=svc.pair_gen)
    assert _main(svc).state == "auto"


def test_a_switch_during_a_check_stores_nothing(svc):
    main = _main(svc)
    at = next((s.group, s.index) for s in main.options if s.id == SMALL)
    svc._client.hook = lambda: svc.set_main_skill((at,), pair_gen=svc.pair_gen)
    fast = svc.evaluate_item_text(_item())
    assert svc.check_item(_item(), fast) is fast
    assert svc.build_stats() is None
    assert svc.recent_cards()[0].main_skill is None


def test_a_newer_save_keeps_a_moved_skill_and_reports_a_vanished_one(env):
    svc = _open(env, Engine(AUTO))
    try:
        _save(svc, env, JANE)
        was = _pick(svc, SMALL).main.group

        _save(svc, env, _groups(lambda gs: gs[::-1]))
        main = _main(svc)
        assert (main.state, main.main.id) == ("chosen", SMALL) and main.main.group != was
        assert svc.build_stats().dps == 900.0

        _save(svc, env, _without(SMALL))
        main = _main(svc)
        assert (main.state, main.missing) == ("missing", "Dark Effigy")
        assert svc.build_stats().dps is None and _main_rows(svc) == []
        assert _refused(_check(svc)) == "main_skill_gone"

        _save(svc, env, JANE)  # the choice was kept
        assert _main(svc).main.id == SMALL
    finally:
        svc.close()


def test_two_pairs_with_the_same_save_choose_apart(env):
    svc = _open(env, Engine(AUTO))
    try:
        _save(svc, env, JANE)
        first = svc.pair_state().pair.id
        _pick(svc, SMALL)
        svc.create_pair("Other", activate=True)
        svc.tick()
        _save(svc, env, JANE)
        assert _main(svc).state == "auto"
        svc.activate_pair(first)
        assert _main(svc).main.id == SMALL
    finally:
        svc.close()


def test_a_choice_stays_with_its_pasted_build(svc):
    _pick(svc, SMALL)
    svc.paste_pob_code(encode_pob_code(JANE.replace('level="50"', 'level="51"')))
    assert _main(svc).state == "auto"
    svc.paste_pob_code(encode_pob_code(JANE))
    assert _main(svc).main.id == SMALL


def _marked(group=None, skill=None):
    xml = JANE
    if group is not None:
        xml = re.sub(r'mainSocketGroup="[^"]*"', f'mainSocketGroup="{group}"', xml)
    if skill is not None:
        xml = re.sub(r'mainActiveSkill="[^"]*"', f'mainActiveSkill="{skill}"', xml)
    return xml


@pytest.mark.parametrize("bad", ["\u00b2", "9" * 5000])
@pytest.mark.parametrize("which", ["group", "skill"])
def test_an_unreadable_mark_never_stops_the_app_opening(env, bad, which):
    svc = _open(env, Engine(AUTO))
    svc.paste_pob_code(encode_pob_code(_marked(**{which: bad})))
    svc.close()
    again = Services(**env)
    try:
        again.tick()
        assert again.pair_state().pair.build.kind == "code"
    finally:
        again.close()


def test_a_label_that_cannot_be_read_is_just_a_pasted_code(monkeypatch):
    def broken(*_):
        raise ValueError("no")

    monkeypatch.setattr(services, "_main_skill", broken)
    assert services._code_label(JANE) == "Pasted code"


@pytest.mark.parametrize("mark", ["0", "-1", "-999"])
def test_a_mark_below_one_is_the_first(svc, mark):
    svc.paste_pob_code(encode_pob_code(_marked(group=mark, skill=mark)))
    assert _main(svc).state in ("auto", "ask")


def test_an_item_check_that_loaded_a_new_build_leaves_no_old_numbers(svc):
    _main(svc)
    load, skills = svc._client.load, svc._client.skills
    svc._client.load = lambda x: load(x) | {"Life": 111}
    key = next(q.key for q in services.quests_mod.quests() if q.kind == "stat")
    svc.set_quest(key, "done", svc.pair_gen)  # another build to load

    def broken():
        raise EngineError("timeout")

    svc._client.skills = broken
    _check(svc)
    svc._client.skills = skills
    svc.refresh_build_stats()
    assert svc.build_stats().life == 111


def test_a_late_result_for_an_older_build_is_dropped(svc):
    key = next(q.key for q in services.quests_mod.quests() if q.kind == "stat")
    real, load, late = svc._store_stats, svc._client.load, []
    svc._client.load = lambda x: load(x) | {"Life": 111 if late else 50}
    svc.set_quest(key, "done", svc.pair_gen)

    def store(*args):
        if not late:  # the answer changes and is computed before the check's result lands
            late.append(1)
            svc.set_quest(key, "not_done", svc.pair_gen)
            svc.refresh_build_stats()
        return real(*args)

    svc._store_stats = store
    _check(svc)
    assert svc.build_stats().life == 111


def test_line_endings_and_trailing_space_keep_the_choice(svc):
    _pick(svc, SMALL)
    plain = JANE.replace("\r\n", "\n")
    for same in (plain.replace("\n", "\r\n"), plain.replace("\n", "  \n") + "\n\n"):
        svc.paste_pob_code(encode_pob_code(same))
        assert _main(svc).main.id == SMALL


def _level(value):
    return re.sub(r'(<Build [^>]*?\blevel=)"[^"]*"', rf'\1"{value}"', JANE, count=1)


@pytest.mark.parametrize("how", ["paste", "save"])
@pytest.mark.parametrize("level", ["9" * 20, "101", "0", "-3"])
def test_a_level_outside_1_to_100_is_unknown(env, how, level):
    assert _level(level) != JANE
    svc = _open(env, Engine(AUTO))
    try:
        if how == "paste":
            svc.paste_pob_code(encode_pob_code(_level(level)))
        else:
            _save(svc, env, _level(level))
        with sqlite3.connect(env["db_path"]) as db:
            stored = db.execute("SELECT level FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
        assert stored == (None,)
        assert svc.pair_state().pair.build.level is None
        svc.refresh_build_stats()
        assert svc.build_stats().level == svc.live_state().level
        assert svc.build_stats().level != 0
    finally:
        svc.close()


class _AfterFailure:
    """The engine lock; `then` runs once, after a failure has released it."""

    def __init__(self, lock, then):
        self.lock, self.then = lock, then

    def __enter__(self):
        self.lock.acquire()

    def __exit__(self, kind, *_):
        self.lock.release()
        if kind and self.then:
            then, self.then = self.then, None
            then()


@pytest.mark.parametrize("newer", [True, False])
def test_a_late_failure_only_clears_the_numbers_of_its_own_build(svc, newer):
    key = next(q.key for q in services.quests_mod.quests() if q.kind == "stat")
    load, skills = svc._client.load, svc._client.skills
    svc._client.load = lambda x: load(x) | {"Life": 50}
    _main(svc)
    svc._listing = {}  # listed again, and that fails

    def broken():
        raise EngineError("timeout")

    def newer_build():
        svc._client.skills = skills
        svc._client.load = lambda x: load(x) | {"Life": 111}
        svc.set_quest(key, "done", svc.pair_gen)
        svc.refresh_build_stats()

    svc._client.skills = broken
    if newer:
        svc._engine_lock = _AfterFailure(svc._engine_lock, newer_build)
    svc.refresh_build_stats()
    if newer:
        assert svc.build_stats().life == 111 and svc.build_stats_error() is None
    else:
        assert svc.build_stats() is None and svc.build_stats_error() == "timeout"


# --- the real engine ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pob(tmp_path_factory):
    manager = EngineManager()
    status = manager.status()
    if status.state not in ("ready", "update_available") or not status.active_version:
        pytest.skip(f"PoB engine not installed (state: {status.state})")
    user = tmp_path_factory.mktemp("mainskill-engine")
    client = EngineClient(manager.version_dir(status.active_version), user)
    yield client
    client.close()


@pytest.mark.pob
@pytest.mark.parametrize(
    ("fixture", "unit_label"),
    [("titan_2h.xml", None), ("minion_skeletons.xml", "Per minion")],
)
def test_pob_picking_a_second_skill_gives_its_listed_number(env, pob, fixture, unit_label):
    svc = _open(env, pob)
    try:
        svc.paste_pob_code(encode_pob_code((FIX / "pob" / fixture).read_text(encoding="utf-8")))
        main = _main(svc)
        first = main.main or main.options[0]
        second = next(
            s
            for s in main.options
            if s != first
            and abs(s.value - first.value) > 1
            and (unit_label is None or s.unit == "per_minion")
        )
        svc.set_main_skill(((second.group, second.index),), pair_gen=svc.pair_gen)
        svc.refresh_build_stats()
        stats = svc.build_stats()
        assert stats.dps == pytest.approx(second.value, rel=1e-3)
        if unit_label:
            assert stats.dps_label == unit_label
    finally:
        svc._client = None  # the module's worker stays up
        svc.close()


@pytest.mark.pob
@pytest.mark.parametrize(
    "xml",
    [
        # a saved item-granted group PoB drops: everything after it shifts
        (FIX / "pob" / "guide_two_sets.xml").read_text(encoding="utf-8"),
        (FIX / "pob" / "minion_skeletons.xml").read_text(encoding="utf-8"),
    ],
)
def test_pob_every_listed_position_marks_its_own_skill(pob, xml):
    pob.load(xml)
    found = mainskill.listing(pob.skills(), xml)
    numbers = [s for s in found.skills if s.value]
    assert numbers
    for s in numbers:
        marked = write_build(xml, main_socket_group=s.group, main_active_skill=s.index)
        assert pob.load(marked).get("dps") == pytest.approx(s.value, rel=1e-3), s.name


@pytest.mark.pob
@pytest.mark.parametrize(
    "marks", [{"group": "0"}, {"group": "-999"}, {"skill": "0"}, {"skill": "-3"}]
)
def test_pob_a_mark_below_one_still_computes(env, pob, marks):
    svc = _open(env, pob)
    try:
        svc.paste_pob_code(encode_pob_code(_marked(**marks)))
        svc.refresh_build_stats()
        assert svc.build_stats_error() is None and svc.build_stats() is not None
    finally:
        svc._client = None
        svc.close()


@pytest.mark.pob
def test_pob_an_internal_error_is_one_short_line(pob):
    with pytest.raises(EngineError) as e:
        pob.load((FIX / "pob" / "guide_stage_sets.xml").read_text(encoding="utf-8"))
    assert str(e.value) == "PoB could not calculate this build"


def test_the_verdict_basis_moves_with_the_main_skill_and_the_build(svc, env):
    before = svc.verdict_basis
    _check(svc)
    _main(svc)
    assert svc.verdict_basis == before  # checking and reading move nothing
    _pick(svc, SMALL)
    picked = svc.verdict_basis
    assert picked != before
    _save(svc, env, JANE)
    assert svc.verdict_basis != picked


def test_a_check_that_the_worn_gear_moved_under_is_not_shown_as_current(svc, monkeypatch):
    fast = svc.evaluate_item_text(_item())
    run = svc._run_pob

    def run_then_wear(*args):
        out = run(*args)
        svc.mark_equipped("Ring 1", _item())
        return out

    monkeypatch.setattr(svc, "_run_pob", run_then_wear)
    assert svc.check_item(_item(), fast) is fast
    assert svc.last_card() is None


def test_gear_written_during_a_stats_refresh_keeps_its_result(svc, monkeypatch):
    svc._stats = None
    load = svc._load_main

    def load_then_wear(*args):
        out = load(*args)
        svc.mark_equipped("Ring 1", _item())
        return out

    monkeypatch.setattr(svc, "_load_main", load_then_wear)
    svc.refresh_build_stats()
    assert svc.build_stats() is not None


# -- the act, the quest auto-fill and the card's basis -------------------------------------------


def _walk(env, svc, n):
    """The log takes TestLich into act `n` and confirms it with a level line."""
    stamp = f"2026/01/01 12:00:0{n} {90000 + n}"
    with open(env["client_log"], "a", encoding="utf-8", newline="") as f:
        for line in (
            f'2caa05ff [DEBUG Client 111] Generating level 30 area "G{n}_1" with seed 5',
            "775ae813 [INFO Client 111] [SCENE] Set Source [Somewhere]",
            f"3ef23181 [INFO Client 111] : TestLich (Lich) is now level {20 + n}",
        ):
            f.write(f"{stamp} {line}\r\n")
    svc.tick()


def _no_quests(svc):
    """A PoB build that names no quests, so the auto-fill has something to write."""
    xml = re.sub(r'<Input [^>]*name="quest[^>]*/>', "", JANE)
    svc.paste_pob_code(encode_pob_code(xml))


def _autos(svc):
    rows = svc._db.execute("SELECT count(*) FROM quest_choices WHERE source = 'auto'")
    return rows.fetchone()[0]


@pytest.mark.parametrize("after", ["start", "new act", "pair switch"])
def test_the_first_check_is_not_outdated_by_its_own_quest_autofill(svc, env, after):
    _no_quests(svc)
    _walk(env, svc, 2)
    if after == "pair switch":
        first = svc.pair_state().pair.id
        svc.create_pair("Other", activate=True)
        svc.activate_pair(first)
    # as before the first tick: the act is known, nothing is filled in for it
    svc._playing._tracks["TestLich"].confirmed_act = 3 if after == "new act" else 2
    svc._autofilled = None
    svc._drop_old_character(svc._character_id(), 22)  # removes the auto rows, nothing else
    assert _autos(svc) == 0
    card = _check(svc)
    assert card.verdict.method.value == "pob" and card.basis == svc.verdict_basis
    assert svc.last_card() is card and _autos(svc) > 0


def test_tick_fills_quests_once_per_act_and_then_does_no_work(svc, env, monkeypatch):
    _no_quests(svc)
    _walk(env, svc, 2)
    filled = _autos(svc)
    assert filled > 0
    before = svc.verdict_basis
    _walk(env, svc, 3)
    assert _autos(svc) > filled and svc.verdict_basis != before
    calls, queries = [], []
    monkeypatch.setattr(svc, "_autofill_quests", lambda *a: calls.append(a))
    monkeypatch.setattr(svc, "_mine_xml", lambda: calls.append("xml"))
    svc._db.set_trace_callback(queries.append)
    before = svc.verdict_basis
    svc.tick()
    svc._db.set_trace_callback(None)
    assert calls == [] and not [q for q in queries if "quest" in q]
    assert svc.verdict_basis == before


def test_a_new_act_outdates_a_running_check_and_the_last_card(svc, env, monkeypatch):
    _walk(env, svc, 2)
    card = _check(svc)
    run = svc._run_pob

    def run_then_walk(*args):
        out = run(*args)
        _walk(env, svc, 3)
        return out

    monkeypatch.setattr(svc, "_run_pob", run_then_walk)
    fast = svc.evaluate_item_text(_item())
    assert svc.check_item(_item(), fast) is fast
    assert fast.basis != svc.verdict_basis and card.basis != svc.verdict_basis
    assert svc.last_card() is None


def test_replace_from_a_card_the_gear_moved_past_writes_nothing(svc):
    ring = next((FIX / "items").glob("20_*.txt")).read_text(encoding="utf-8")
    newer = ring.replace("to maximum Life", "to maximum Mana")
    assert newer != ring
    old = svc.evaluate_item_text(ring)
    svc.mark_equipped("Ring 1", newer)  # Loot, meanwhile
    assert svc.last_card() is None
    with pytest.raises(PairError) as refused:
        svc.confirm_worn_replacement("Ring 1", ring, pair_gen=old.pair_gen, basis=old.basis)
    assert refused.value.code == "outdated_card"
    assert svc._worn_items()["Ring 1"].strip() == newer.strip()
    fresh = _check(svc)  # a normal Replace straight after a check
    svc.confirm_worn_replacement("Ring 1", ring, pair_gen=fresh.pair_gen, basis=fresh.basis)
    assert svc._worn_items()["Ring 1"].strip() == ring.strip()


def test_pob_gear_has_its_base_and_no_false_missing_mods(svc, monkeypatch):
    """PoB's own item text has no "--------": read as it is, it has no base and no mods."""
    raw = "Rarity: RARE\nBeast Coil\nHeavy Belt\nItem Level: 80\nImplicits: 0\n+139 to maximum Life"
    row = Slot("Belt", priorities=(PriorityLine(1, "+60 to maximum Life"),))
    monkeypatch.setattr(svc, "_pob_slots", lambda: {"Belt": raw})
    monkeypatch.setattr(svc, "_guide_slot", lambda *a: row)
    view = next(v for v in svc.character_slots() if v.slot == "Belt")
    assert (view.name, view.base, view.item_text) == ("Beast Coil", "Heavy Belt", raw)
    assert (view.mods_hit, view.mods_missing) == (("+60 to maximum Life",), ())


def test_a_load_without_numbers_for_an_item_is_not_still_waiting(svc):
    """PoB has no entry for a base it does not know: that is an answer, not "not yet"."""
    gear = [v for v in svc.character_slots() if v.source == "pob" and v.item_text]
    assert gear and all(svc.pob_item_values(v) is None for v in gear)
    load = svc._client.load
    svc._client.load = lambda x: load(x) | {"items": []}  # an empty Lua table
    svc.refresh_build_stats()
    assert [svc.pob_item_values(v) for v in gear] == [{}] * len(gear)


def test_pob_item_values_are_tied_to_the_item_and_the_pair(svc):
    def gear():
        return [v for v in svc.character_slots() if v.source == "pob" and v.item_text]

    view = gear()[0]
    assert svc.pob_item_values(view) is None  # nothing computed yet
    load = svc._client.load
    svc._client.load = lambda x: load(x) | {"items": {v.slot: {"level": 5} for v in gear()}}
    svc.refresh_build_stats()
    assert all(svc.pob_item_values(v) == {"level": 5} for v in gear())
    other = replace(view, item_text=view.item_text + "\n+1 to maximum Life")
    assert svc.pob_item_values(other) is None  # another item, old values
    svc._pair_gen += 1  # another pair or character
    assert svc.pob_item_values(view) is None
