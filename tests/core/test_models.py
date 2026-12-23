import json
from pathlib import Path

import pytest

from poecoach.core.models import (
    SCHEMA,
    ActionSource,
    Answer,
    AttributeDelta,
    BuildState,
    BuildStats,
    CalCause,
    CalibrationResult,
    CalRow,
    CaptureResult,
    CaptureSlot,
    CardHistoryRow,
    Certainty,
    Confidence,
    EngineState,
    EngineStatus,
    Estimate,
    Finding,
    GuideRef,
    LiveState,
    Method,
    NextAction,
    NumberSource,
    Outcome,
    PriceBand,
    QuestRow,
    QuestSummary,
    RareTier,
    SlotSource,
    SnapshotRef,
    StatDelta,
    Tier,
    TreeClass,
    TreeEdge,
    TreeEdit,
    TreeLayout,
    TreeNode,
    TreeRevisionRow,
    TreeState,
    TreeSummary,
    UniqueFacts,
    Verdict,
    VerdictKind,
    WornConflict,
    WornRef,
)

BAND_V1 = PriceBand(
    low=1.5, median=3.0, count=12, confidence=Confidence.HIGH, source="poe2scout",
    as_of="2026-12-01T00:00:00Z",
)  # fmt: skip

BAND = PriceBand(
    low=1.5,
    median=3.0,
    count=12,
    confidence=Confidence.HIGH,
    source="poe2scout",
    as_of="2026-01-01T00:00:00Z",
)
TIER = RareTier(tier=Tier.CHECK, confidence=Confidence.LOW, reasons=("t1 life", "t2 res"))

_TREE_SUMMARY = TreeSummary(
    source="log", label="Your tree", nodes=63, points_total=63, points_used=63, unspent=0,
    ws_total=12, ws_used=5, asc_used=4, unknown_attributes=2, unknown_weapon_sets=1,
    over_budget=0, log_unmatched=1,
)  # fmt: skip
_CAP_SLOT = CaptureSlot(slot="Ring 2", label="Ring 2 (right)", state="needed")
_DELTA = StatDelta(life=42, es=0, ehp=3.5, dps_pct=3.0, res={"cold": -10.0})
_STATE = TreeState(
    source="editor", revision=7, class_="Witch", ascendancy="Witch3",
    nodes=frozenset({30, 5, 12}), weapon_sets={12: 1, 30: 0}, attributes={5: "str"},
    jewels={99: "Jewel:1"}, budget=_TREE_SUMMARY, guide_nodes=frozenset({5, 8}),
    guide_next=(8, 9), dirty=True, home=(-1.5, 2.0, 100.0, 200.5), note="3 passives added",
)  # fmt: skip

INDEPENDENCE_MODELS = [
    NumberSource(quality="exact", tree="Your tree", gear="Captured", skills="PoB skills", text="t"),
    NumberSource(quality="rough"),
    _TREE_SUMMARY,
    TreeSummary(source="none"),
    SlotSource(slot="Helmet", label="Captured", source="captured", at="t"),
    SlotSource(slot="Belt", label="Unknown", source="unknown"),
    QuestSummary(done=9, total=17, choices_open=2),
    BuildState(),
    BuildState(
        character="Jane", class_="Witch", ascendancy="Lich", level=50, act=3, tree=_TREE_SUMMARY,
        slots=(SlotSource("Helmet", "Captured", "captured", "t"),), skills_source="pob",
        quests=QuestSummary(1, 2, 3), quality="close", label="Your tree", xml_sha="ab",
    ),
    QuestRow(
        key="questAct 1ClearfellBeira", act=1, area="Clearfell", label="Beira", kind="stat",
        value="done", source="user", reached=True, points=0,
    ),
    QuestRow(
        key="k", act=2, area="Valley", label="Charm", kind="choice", value="Charm duration",
        options=("Charm charges", "Charm duration"),
    ),
    _CAP_SLOT,
    CaptureSlot(slot="Helmet", label="Helmet", state="captured", item_name="Grim Visor"),
    CaptureResult(ok=True, slot="Helmet", next=_CAP_SLOT),
    CaptureResult(ok=False, reason_code="wrong_slot", message="That's a ring."),
    WornConflict(slot="Helmet", worn_name="Grim Visor", text="raw"),
    CalRow(stat="cold", label="Cold res", game=65.0, app=75.0, diff=10.0, ok=False),
    CalCause(code="missing_quest", text="Clearfell: Beira", action="open_quests"),
    CalCause(code="act_penalty", text="x"),
    CalibrationResult(),
    CalibrationResult(
        rows=(CalRow("life", "Life", 1120.0, 1120.0, 0.0, True),),
        causes=(CalCause("check_tree", "t", "open_tree"),), attributes_fixed=3, ok=False,
    ),
    _DELTA,
    StatDelta(),
    AttributeDelta(),
    AttributeDelta(str_=_DELTA, dex=None, int_=StatDelta(es=8)),
    TreeNode(id=5, sid="intelligence35_", name="Attribute", kind="attribute", x=1.5, y=-2.0,
             stats=("+5 Int",), ascendancy=None, options=("Str", "Dex", "Int")),
    TreeNode(id=6, sid="s", name="Start", kind="class_start", x=0.0, y=0.0, class_start=("Witch",)),
    TreeEdge(a=1, b=2),
    TreeEdge(a=1, b=2, orbit=-3),
    TreeClass(name="Witch", internal_id=3, start_node=54447,
              ascendancies=(("Witch1", "Infernalist"), ("Witch3", "Lich"))),
    TreeLayout(
        version="1_0", bounds=(-10.0, -20.0, 10.0, 20.0),
        nodes=(TreeNode(id=1, sid="a", name="A", kind="small", x=0.0, y=1.0),),
        edges=(TreeEdge(1, 2, 1),),
        classes=(TreeClass("Witch", 3, 1, (("Witch3", "Lich"),)),),
    ),
    _STATE,
    TreeState(source="guide"),
    TreeEdit(ok=True, state=_STATE, added=(1, 2), removed=(3,), message="m"),
    TreeEdit(ok=False, state=TreeState(source="none"), message="not connected"),
    TreeRevisionRow(revision=7, source="pob", created_at="t", nodes=63),
]  # fmt: skip

MODELS = [
    BAND,
    TIER,
    RareTier(tier=Tier.VENDOR, confidence=Confidence.NONE),
    Verdict(kind=VerdictKind.UNKNOWN, method=Method.ROUGH),
    Verdict(
        kind=VerdictKind.UPGRADE, method=Method.POB, slot="Helmet", dps_pct=4.5, ehp_pct=-1.0,
        spirit=10, res_deltas={"fire": 12.0, "cold": -5.0}, reason="more dps", warnings=("w1",),
        worth=BAND, trade_url="https://x", stage_label="Act 2", engine_version="2.5",
        created_at="t",
    ),
    Verdict(kind=VerdictKind.FIX_RESISTS, method=Method.POB, worth=TIER),
    Verdict(
        kind=VerdictKind.GUIDE_PICK, method=Method.POB, life=900, es=0,
        res_after={"fire": 75.0, "chaos": -20.0}, res_gaps={"chaos": 95.0},
        res_gaps_before={"fire": 12, "chaos": 0},
        compared_to=WornRef(slot="Ring 1", name="Gold Ring", rarity="Rare"),
        guide=GuideRef(
            status="later", slot="Amulet", unique_name="Stellar Amulet", stage_label="ACT 3",
            from_stage="ACT 3", from_level=24,
        ),
        unique=UniqueFacts(
            name="Fox Ring", req_level=20, enabler=True, grants=("Skill",),
            keystones=("Ghost Dance",), used_by_build=True,
        ),
        estimate=Estimate(dps_pct=5.0, ehp_pct=None, basis="top 3 mods"),
        snapshot=SnapshotRef(source="save", name="Jane", taken_at="t", level_at=30),
        legacy_tree=True, reason_code="guide_now", lines=("a", "b"),
    ),
    Verdict(kind=VerdictKind.LATER, method=Method.ROUGH, guide=GuideRef(status="not_listed")),
    WornRef(slot="Helmet", name="Hat", rarity="Magic"),
    GuideRef(status="now"),
    UniqueFacts(name="U"),
    Estimate(),
    SnapshotRef(source="clipboard"),
    LiveState(gear=SnapshotRef(source="code", name="x", taken_at="t", level_at=3)),
    LiveState(),
    LiveState(
        character="Bob", class_="Witch", level=12, act=2, zone="Clearfell", stage_id=3,
        snapshot_age_s=5.5, deaths_session=2,
        engine=EngineState(version="2.5", status=EngineStatus.READY), stage_label="ACT 2",
    ),
    NextAction(kind="gear", text="Swap helm", source=ActionSource.POB, fact_ids=("a", "b")),
    NextAction(kind="x", text="y", source=ActionSource.GUIDE),
    *INDEPENDENCE_MODELS,
]  # fmt: skip


@pytest.mark.parametrize("model", MODELS)
def test_json_round_trip(model):
    text = model.to_json()
    assert json.loads(text)["schema"] == SCHEMA
    assert type(model).from_json(text) == model


def test_live_state_uses_class_key():
    assert json.loads(LiveState(class_="Witch").to_json())["class"] == "Witch"


def test_live_state_ascendancy_round_trips_and_defaults_to_none():
    assert LiveState.from_json(LiveState(ascendancy="Lich").to_json()).ascendancy == "Lich"
    old = {"schema": "poecoach/1", "character": "Bob", "class": "Witch"}
    assert LiveState.from_dict(old).ascendancy is None


def test_wrong_schema_rejected():
    data = json.loads(TIER.to_json())
    data["schema"] = "poecoach/6"
    with pytest.raises(ValueError):
        RareTier.from_json(json.dumps(data))


@pytest.mark.parametrize("old", ["poecoach/1", "poecoach/2", "poecoach/3", "poecoach/4"])
def test_schema_is_v5_and_older_dicts_load(old):
    assert SCHEMA == "poecoach/5"
    data = json.loads(TIER.to_json())
    data["schema"] = old
    assert RareTier.from_dict(data) == TIER
    stats = BuildStats.from_dict({"schema": old, "life": 5})
    assert (stats.armour, stats.avg_hit, stats.max_hit, stats.req) == (None, None, {}, {})
    row = CardHistoryRow.from_dict(
        {"schema": old, "id": 1, "at": "t", "item_name": "x", "kind": "skip", "method": "rough"}
    )
    assert row.verdict is None
    verdict = Verdict.from_dict({"schema": old, "kind": "skip", "method": "pob"})
    assert (verdict.main_skill, verdict.extra_dps) == (None, ())
    assert (verdict.answer, verdict.guide_match) == (None, None)
    assert BuildStats.from_dict({"schema": old, "dps": 12.5}).dps == 12.5


def test_a_verdict_carries_its_answer():
    a = Answer(
        Outcome.NOT_YET,
        certainty=Certainty.LIKELY,
        slot="Belt",
        then=Outcome.BETTER,
        findings=(Finding("level", "gate", before=50, need=60),),
        checks_done=True,
    )
    v = Verdict(VerdictKind.LATER, Method.POB, answer=a, guide_match=(2, 3))
    assert Verdict.from_json(v.to_json()) == v
    assert v.to_dict()["answer"]["outcome"] == "not_yet"


def test_unknown_dps_is_null_never_zero():
    assert BuildStats().dps is None
    assert BuildStats.from_dict({"schema": SCHEMA}).dps is None
    text = BuildStats(dps=None, dps_label="Per use").to_json()
    assert json.loads(text)["dps"] is None
    back = BuildStats.from_json(text)
    assert (back.dps, back.dps_label) == (None, "Per use")


def test_main_skill_and_extra_dps_round_trip():
    verdict = Verdict(
        kind=VerdictKind.SKIP,
        method=Method.POB,
        main_skill="Ice Shot",
        extra_dps=(("Snipe", -3.0), ("Spark", None), ("Arc", 0.0)),
    )
    data = json.loads(verdict.to_json())
    assert data["main_skill"] == "Ice Shot"
    assert data["extra_dps"] == [["Snipe", -3.0], ["Spark", None], ["Arc", 0.0]]
    assert Verdict.from_json(verdict.to_json()) == verdict


def test_extra_stats_and_the_stored_verdict_round_trip():
    stats = BuildStats(
        max_hit={"fire": 100.0},
        max_hit_unlimited=("chaos",),
        armour=0,
        evasion=12,
        block=27.5,
        phys_reduction=65.0,
        avg_hit=10.5,
        hits_per_s=1.2,
        hit_chance=86.0,
        req={"dex": 35},
    )
    row = CardHistoryRow(
        id=1,
        at="t",
        item_name="x",
        kind=VerdictKind.SKIP,
        method=Method.ROUGH,
        verdict=Verdict(kind=VerdictKind.SKIP, method=Method.ROUGH, chips=("a",)),
    )
    for model in (stats, row):
        assert json.loads(model.to_json())["schema"] == SCHEMA
        assert type(model).from_json(model.to_json()) == model


def test_stored_v1_verdict_loads_with_new_fields_defaulted():
    text = (Path(__file__).parents[1] / "fixtures" / "verdicts" / "verdict_v1.json").read_text()
    v = Verdict.from_json(text)
    assert (v.kind, v.slot, v.dps_pct, v.worth) == (VerdictKind.UPGRADE, "Helmet", 4.5, BAND_V1)
    assert v.lines == () and v.guide is None and v.snapshot is None and v.reason_code == ""
    assert json.loads(v.to_json())["schema"] == SCHEMA


def test_new_kinds_values():
    assert (VerdictKind.GUIDE_PICK.value, VerdictKind.LATER.value) == ("guide_pick", "later")


def test_frozen():
    with pytest.raises(AttributeError):
        BAND.low = 0  # type: ignore[misc]


@pytest.mark.parametrize("model", MODELS)
def test_missing_schema_rejected(model):
    data = json.loads(model.to_json())
    del data["schema"]
    with pytest.raises(ValueError, match="schema"):
        type(model).from_json(json.dumps(data))


def test_engine_state_status_coerces_and_defaults_to_unknown():
    assert EngineState().status is EngineStatus.UNKNOWN
    bogus = EngineState.from_dict({"schema": SCHEMA, "status": "bogus"})
    assert bogus.status is EngineStatus.UNKNOWN
    assert EngineState.from_dict({"schema": SCHEMA}).status is EngineStatus.UNKNOWN
    assert EngineState.from_dict({"schema": SCHEMA, "status": "ready"}).status is EngineStatus.READY


@pytest.mark.parametrize("model", INDEPENDENCE_MODELS)
def test_independence_models_round_trip_via_dict_with_schema(model):
    data = model.to_dict()
    assert data["schema"] == SCHEMA
    assert type(model).from_dict(json.loads(json.dumps(data))) == model


def test_independence_json_keys():
    assert json.loads(BuildState(class_="Witch").to_json())["class"] == "Witch"
    assert json.loads(_STATE.to_json())["class"] == "Witch"
    delta = json.loads(AttributeDelta(str_=_DELTA).to_json())
    assert set(delta) == {"schema", "str", "dex", "int"} and delta["str"]["life"] == 42


def test_tree_state_sets_sorted_and_int_keys_restored():
    data = json.loads(_STATE.to_json())
    assert data["nodes"] == [5, 12, 30]
    assert data["weapon_sets"] == {"12": 1, "30": 0}  # JSON object keys are strings
    back = TreeState.from_json(_STATE.to_json())
    assert back.weapon_sets == {12: 1, 30: 0} and back.nodes == frozenset({5, 12, 30})
    assert back.home == (-1.5, 2.0, 100.0, 200.5)
