"""The build composer (unit) and a composed bare Jane_Lich against the real engine (`-m pob`)."""

import re
import time
from xml.etree import ElementTree

import pytest
from composehelpers import BARE, jane_bare, jane_pieces
from perf_targets import JANE_LICH, JANE_LICH_REL_TOL, QUESTS, WARM_LOAD_MAX_S
from pobhelpers import FIXTURES

from poecoach.calc.compose import (
    ComposeError,
    compose_xml,
    quest_inputs_by_key,
    validate_penalty,
)
from poecoach.calc.engine import EngineError, load_mismatch
from poecoach.ingest.pobxml import SpecData, quest_inputs, read_pob_xml

JANE = (FIXTURES / "jane_lich.xml").read_text(encoding="utf-8")
NO_NODES = (FIXTURES / "bare_no_nodes.xml").read_text(encoding="utf-8")
ALL_KEYS = set(quest_inputs_by_key())


def _inputs(xml: str) -> dict[str, ElementTree.Element]:
    root = ElementTree.fromstring(xml)
    return {i.get("name"): i for i in root.iter("Input")}


# -- the quest list ----------------------------------------------------------------------------


def test_quest_keys_come_from_the_generated_data():
    q = quest_inputs_by_key()
    assert len(q) == QUESTS["config"]
    assert sum(1 for x in q.values() if x.kind == "stat") == QUESTS["stat"]
    assert sum(1 for x in q.values() if x.kind == "choice") == QUESTS["list"]
    assert "questAct 1ClearfellBeira" in q  # "quest" + Description + Area + Info
    assert "questAct 3Jiquani's MachinariumBlackjaw" in q  # the ' is escaped only in the XML


# -- every build carries all 17 quest inputs ---------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_xml": None, **jane_pieces()},
        {"base_xml": JANE},
        {"base_xml": JANE, "quests": {"questAct 1ClearfellBeira": True}},
    ],
    ids=["bare", "edited-snapshot", "edited-with-a-choice"],
)
def test_all_quest_inputs_are_written_in_every_build(kwargs):
    inputs = _inputs(compose_xml(**kwargs))
    assert ALL_KEYS <= set(inputs)
    for key, q in quest_inputs_by_key().items():
        assert ("boolean" if q.kind == "stat" else "string") in inputs[key].attrib


def test_apostrophe_quest_key_is_escaped_and_round_trips():
    xml = compose_xml(base_xml=JANE)
    assert "Jiquani&apos;s" in xml or "Jiquani&#x27;s" in xml or "Jiquani's" in xml
    assert "questAct 3Jiquani's MachinariumBlackjaw" in quest_inputs(xml)


# -- precedence (the rows the composer owns; see plan 1.3) -------------------------------------


def test_quest_given_beats_the_snapshot_beats_the_default():
    key_given, key_snapshot = "questAct 1ClearfellBeira", "questAct 1FreythornKing In The Mists"
    key_missing = "questAct 1Ogham ManorCandlemass"
    base = re.sub(rf'\s*<Input boolean="false" name="{key_missing}"/>', "", JANE)
    assert key_snapshot in quest_inputs(base) and key_missing not in quest_inputs(base)
    out = quest_inputs(compose_xml(base_xml=base, quests={key_given: True}))
    assert out[key_given] is True  # given wins over the save's false
    assert out[key_snapshot] is False  # the save's own value stays
    assert out[key_missing] is True  # PoB's default (stat quests taken), now explicit


def test_list_quest_defaults_to_nothing_and_takes_a_valid_option():
    key = "questAct 2Valley of the TitansMedallion"
    option = quest_inputs_by_key()[key].options[0]
    assert quest_inputs(compose_xml(base_xml=JANE))[key] == "None"
    assert quest_inputs(compose_xml(base_xml=JANE, quests={key: option}))[key] == option


def test_stale_snapshot_option_falls_back_to_default():
    from poecoach.ingest.pobxml import write_quest_inputs

    key = "questAct 2Valley of the TitansMedallion"
    stale = write_quest_inputs(JANE, {key: "an option from an older PoB"})
    assert quest_inputs(compose_xml(base_xml=stale))[key] == "None"


def test_gear_given_beats_the_snapshot():
    ring = "Rarity: RARE\nTest Loop\nPrismatic Ring\nItem Level: 80\n+10 to maximum Mana"
    out = read_pob_xml(compose_xml(base_xml=JANE, items={"Ring 2": ring}))
    assert out.slots["Ring 2"] == ring
    assert out.slots["Ring 1"] == read_pob_xml(JANE).slots["Ring 1"]


def test_tree_given_replaces_the_snapshot_tree_and_keeps_its_class_fields_complete():
    spec = SpecData(2, "Ranger1", "1_0", (11, 22, 33), {1: (11,)}, {"str": (22,)})
    out = ElementTree.fromstring(compose_xml(base_xml=JANE, spec=spec)).find("Tree/Spec")
    assert (out.get("classInternalId"), out.get("ascendancyInternalId")) == ("2", "Ranger1")
    assert out.get("nodes") == "11,22,33" and out.get("treeVersion") == "1_0"
    assert out.find("WeaponSet1").get("nodes") == "11"
    assert out.find("Overrides/AttributeOverride").get("strNodes") == "22"
    assert len(ElementTree.fromstring(compose_xml(base_xml=JANE)).findall("Tree/Spec")) == 1


def test_level_and_penalty_given_beat_the_snapshot_and_default():
    root = ElementTree.fromstring(compose_xml(base_xml=JANE, level=12, resistance_penalty=-20))
    assert root.find("Build").get("level") == "12"
    assert (
        _inputs(compose_xml(base_xml=JANE, resistance_penalty=-20))["resistancePenalty"].get(
            "number"
        )
        == "-20"
    )
    assert (
        _inputs(compose_xml(base_xml=JANE))["resistancePenalty"].get("number") == "-60"
    )  # Endgame
    assert ElementTree.fromstring(compose_xml(base_xml=JANE)).find("Build").get("level") == "50"


def test_base_without_target_version_gets_one():
    root = ElementTree.fromstring(compose_xml(base_xml=NO_NODES))
    assert root.find("Build").get("targetVersion") == "0_1"


# -- what PoB's own save carries that must reach the engine -------------------------------------

CUSTOM = (FIXTURES / "custom_mods.xml").read_text(encoding="utf-8")


def test_custom_mods_keep_their_line_breaks():
    out = compose_xml(base_xml=CUSTOM)
    assert 'string="+500 to maximum Life\n100% increased Spell Damage\n+200 to maximum Mana"' in out


def test_two_line_quest_options_of_the_snapshot_are_kept():
    keys = ("questAct 2Valley of the TitansMedallion", "questAct 4Eye of HinekoraTribal Medicine")
    titan = (FIXTURES / "titan_2h.xml").read_text(encoding="utf-8")
    out = quest_inputs(compose_xml(base_xml=titan))
    for key in keys:
        assert "\n\t" in out[key] and out[key] in quest_inputs_by_key()[key].options


def test_a_given_two_line_quest_option_is_written_raw():
    key = "questAct 2Valley of the TitansMedallion"
    option = next(o for o in quest_inputs_by_key()[key].options if "\n" in o)
    assert option in compose_xml(base_xml=JANE, quests={key: option})


def test_automatic_level_mode_is_switched_off_for_the_engine_only():
    assert 'characterLevelAutoMode="true"' in CUSTOM
    build = ElementTree.fromstring(compose_xml(base_xml=CUSTOM)).find("Build")
    assert (build.get("characterLevelAutoMode"), build.get("level")) == ("false", "75")
    # a build that says nothing about it is manual already: nothing added
    bare = ElementTree.fromstring(jane_bare()).find("Build")
    assert bare.get("characterLevelAutoMode") is None


def _actives(xml: str) -> list[str | None]:
    return [s.get("mainActiveSkill") for s in ElementTree.fromstring(xml).iter("Skill")]


def test_main_active_skill_is_written_on_the_main_group_only():
    before = _actives(JANE)
    out = compose_xml(base_xml=JANE, main_socket_group=2, main_active_skill=3)
    assert ElementTree.fromstring(out).find("Build").get("mainSocketGroup") == "2"
    assert _actives(out) == [before[0], "3", *before[2:]]
    # no group given: the build's own (Jane: 3)
    assert _actives(compose_xml(base_xml=JANE, main_active_skill=2))[2] == "2"


def test_main_active_skill_goes_on_given_skills():
    pieces = jane_pieces()
    out = compose_xml(**pieces, main_active_skill=2)
    assert _actives(out)[pieces["main_socket_group"] - 1] == "2"


def test_main_active_skill_of_a_group_the_save_does_not_list_changes_no_group():
    # PoB adds item-granted groups at load, so a position past the saved ones is legitimate
    out = compose_xml(base_xml=JANE, main_socket_group=99, main_active_skill=2)
    assert _actives(out) == _actives(JANE)


@pytest.mark.parametrize("bad", [0, -1, True, "2", 1.5])
def test_bad_main_active_skill_is_rejected(bad):
    with pytest.raises(ComposeError) as e:
        compose_xml(base_xml=JANE, main_active_skill=bad)
    assert e.value.code == "bad_main_skill"


@pytest.mark.pob
def test_custom_mods_count_in_the_engine(pob_client):
    with_mods = pob_client.load(compose_xml(base_xml=CUSTOM))
    without = pob_client.load(
        compose_xml(base_xml=re.sub(r'string="\+500[^"]*"', 'string=""', CUSTOM))
    )
    # PoB scales the flat +500 by the build's % increased Life
    assert with_mods["Life"] - without["Life"] >= 500
    assert with_mods["Mana"] - without["Mana"] >= 200
    assert with_mods["dps"] > without["dps"] * 1.5


# -- the bare minimum (S1) ---------------------------------------------------------------------


def test_bare_build_has_the_minimum_pieces():
    root = ElementTree.fromstring(jane_bare())
    build, spec = root.find("Build"), root.find("Tree/Spec")
    assert build.get("targetVersion") == "0_1" and build.get("level") == "50"
    assert build.get("mainSocketGroup") == "3"
    assert spec.get("classInternalId") == "1" and spec.get("treeVersion") == "1_0"
    assert spec.get("nodes") and spec.find("Overrides/AttributeOverride") is not None
    gems = list(root.iter("Gem"))
    assert gems and all(g.get("enableGlobal1") == g.get("enableGlobal2") == "true" for g in gems)
    assert len(read_pob_xml(ElementTree.tostring(root, encoding="unicode")).slots) == len(
        read_pob_xml(JANE).slots
    )


def test_bare_fixture_is_what_the_composer_writes():
    assert BARE.read_text(encoding="utf-8") == jane_bare()


def test_attribute_override_is_written_even_when_empty():
    pieces = {**jane_pieces(), "spec": SpecData(1, "Witch3", "1_0", (5, 6), {}, {})}
    attr = ElementTree.fromstring(compose_xml(**pieces)).find(
        "Tree/Spec/Overrides/AttributeOverride"
    )
    assert attr is not None and attr.get("strNodes") == ""


# -- bad input is rejected before anything is written ------------------------------------------


@pytest.mark.parametrize("bad", ["-20", "abc", True, 1.5, -25, 10, [0]])
def test_penalty_must_be_a_number_from_penalty_for_act(bad):
    with pytest.raises(ComposeError) as e:
        compose_xml(base_xml=JANE, resistance_penalty=bad)
    assert e.value.code == "bad_penalty"


@pytest.mark.parametrize("ok", [0, -10, -20, -30, -40, -50, -60])
def test_penalty_values_of_every_act_pass(ok):
    assert validate_penalty(ok) == ok


def test_unknown_quest_key_is_rejected():
    with pytest.raises(ComposeError) as e:
        compose_xml(base_xml=JANE, quests={"questAct 1ClearfelBeira": True})  # typo
    assert e.value.code == "unknown_quest"


def test_a_quest_without_a_config_input_is_rejected():
    with pytest.raises(ComposeError) as e:  # a weapon-set points quest: PoB has no input for it
        compose_xml(base_xml=JANE, quests={"questAct 1Hunting GroundsCrowbell": True})
    assert e.value.code == "unknown_quest"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("questAct 1ClearfellBeira", "yes"),
        ("questAct 1ClearfellBeira", None),
        ("questAct 2Valley of the TitansMedallion", "not an option"),
        ("questAct 2Valley of the TitansMedallion", True),
    ],
)
def test_bad_quest_value_is_rejected(key, value):
    with pytest.raises(ComposeError) as e:
        compose_xml(base_xml=JANE, quests={key: value})
    assert e.value.code == "bad_quest_value"


def test_stat_quest_takes_true_false_text():
    key = "questAct 1ClearfellBeira"
    assert quest_inputs(compose_xml(base_xml=JANE, quests={key: "true"}))[key] is True


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"level": 0}, "bad_level"),
        ({"level": 101}, "bad_level"),
        ({"items": {"Ring 9": "x"}}, "unknown_slot"),
        ({"spec": SpecData(1, "", "1_0", (1, 2))}, None),  # fine without a layout
        ({"spec": SpecData(1, "", "1_0", ())}, "no_nodes"),
        ({"spec": SpecData(1, "", "1_0", (1, 2)), "valid_nodes": {1}}, "unknown_node"),
        ({"spec": SpecData(1, "", "1_0", (1,), {1: (9,)}), "valid_nodes": {1}}, "unknown_node"),
    ],
)
def test_other_bad_input(kwargs, code):
    if code is None:
        compose_xml(base_xml=JANE, **kwargs)
        return
    with pytest.raises(ComposeError) as e:
        compose_xml(base_xml=JANE, **kwargs)
    assert e.value.code == code


def test_bare_build_needs_a_level_and_a_tree():
    with pytest.raises(ComposeError) as e:
        compose_xml(level=10)
    assert e.value.code == "incomplete"


def test_unreadable_base_is_a_compose_error():
    with pytest.raises(ComposeError) as e:
        compose_xml(base_xml="<nope")
    assert e.value.code == "bad_base"


# -- the post-load check (unit) ----------------------------------------------------------------

LOADED = {"loaded": {"class": 1, "ascendancy": "Witch3", "allocated": 0, "level": 50}}


def _loaded(xml: str, **change) -> dict:
    ids = ElementTree.fromstring(xml).find("Tree/Spec").get("nodes").split(",")
    return {"loaded": {**LOADED["loaded"], "allocated": len(ids), **change}}


def test_load_mismatch_passes_a_faithful_load():
    assert load_mismatch(JANE, _loaded(JANE)) is None


@pytest.mark.parametrize(
    "change", [{"class": 4}, {"ascendancy": ""}, {"level": 1}, {"allocated": 0}], ids=str
)
def test_load_mismatch_names_what_differs(change):
    assert load_mismatch(JANE, _loaded(JANE, **change))


def test_load_mismatch_rejects_a_build_without_target_version():
    # PoB takes a different load path then and can keep the previous build's state
    assert "targetVersion" in (load_mismatch(NO_NODES, _loaded(JANE)) or "")
    no_target = re.sub(r' targetVersion="[^"]*"', "", JANE)
    assert no_target != JANE
    assert "targetVersion" in (load_mismatch(no_target, _loaded(JANE)) or "")


def test_load_mismatch_skips_what_it_cannot_check():
    assert load_mismatch(JANE, {"Life": 1.0}) is None  # a worker that doesn't report
    assert load_mismatch("<nope", _loaded(JANE)) is None


# -- against the real engine -------------------------------------------------------------------


@pytest.mark.pob
def test_bare_jane_lich_reproduces_pob_numbers(pob_client):
    res = pob_client.load(BARE.read_text(encoding="utf-8"))
    tol = JANE_LICH_REL_TOL
    assert res["Life"] == pytest.approx(JANE_LICH["life"], rel=tol)
    assert res["EnergyShield"] == pytest.approx(JANE_LICH["es"], rel=tol)
    assert res["TotalEHP"] == pytest.approx(JANE_LICH["ehp"], rel=tol)
    assert res["dps"] == pytest.approx(JANE_LICH["dps"], rel=tol)
    assert res["loaded"]["class"] == 1 and res["loaded"]["ascendancy"] == "Witch3"


@pytest.mark.pob
def test_xml_without_nodes_is_a_load_mismatch(pob_client):
    pob_client.load(BARE.read_text(encoding="utf-8"))  # a previous good build is loaded
    with pytest.raises(EngineError, match="load_mismatch"):
        pob_client.load(NO_NODES)  # no targetVersion, no nodes
    no_nodes = re.sub(r'(<Spec[^>]*?) nodes="[^"]*"', r"\1", BARE.read_text(encoding="utf-8"))
    with pytest.raises(EngineError, match="class is 2"):
        pob_client.load(no_nodes)  # PoB loads a default Ranger
    pob_client.load(BARE.read_text(encoding="utf-8"))  # the worker is still fine


@pytest.mark.pob
def test_warm_load_of_a_composed_build_is_fast(pob_client):
    xml = BARE.read_text(encoding="utf-8")
    pob_client.load(xml)
    times = []
    for _ in range(3):
        started = time.perf_counter()
        pob_client.load(xml)
        times.append(time.perf_counter() - started)
    assert sorted(times)[1] <= WARM_LOAD_MAX_S


@pytest.mark.pob
def test_edited_snapshot_loads_and_matches_the_saved_numbers(pob_client):
    # A composed edit of the real save (all 17 quests off, Endgame penalty) is a faithful load too.
    off = {k: (False if q.kind == "stat" else "None") for k, q in quest_inputs_by_key().items()}
    res = pob_client.load(compose_xml(base_xml=JANE, quests=off))
    assert res["Life"] == pytest.approx(JANE_LICH["life"], rel=JANE_LICH_REL_TOL)


@pytest.mark.pob
def test_quest_keys_equal_the_engines_and_beira_is_ten_cold(pob_client):
    import importlib.util
    from pathlib import Path

    from poecoach.engine.manager import EngineManager

    root = Path(__file__).parents[2]
    spec = importlib.util.spec_from_file_location("gen_quests", root / "scripts" / "gen_quests.py")
    gen_quests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen_quests)
    mgr = EngineManager()
    lua = mgr.version_dir(mgr.status().active_version or "") / "Data" / "QuestRewards.lua"
    parsed = gen_quests.parse_quests(lua.read_text(encoding="utf-8"))
    engine = {q["key"] for q in parsed if q["use_config"]}
    assert engine == set(quest_inputs_by_key()) and len(engine) == 17

    beira = "questAct 1ClearfellBeira"
    off = {k: (False if q.kind == "stat" else "None") for k, q in quest_inputs_by_key().items()}
    cold = {
        b: pob_client.load(compose_xml(base_xml=JANE, quests={**off, beira: b}))["ColdResist"]
        for b in (True, False)
    }
    assert cold[True] - cold[False] == 10
