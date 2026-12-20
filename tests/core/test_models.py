import json
from pathlib import Path

import pytest

from poecoach.core.models import (
    SCHEMA,
    ActionSource,
    Confidence,
    EngineState,
    EngineStatus,
    Estimate,
    GuideRef,
    LiveState,
    Method,
    NextAction,
    PriceBand,
    RareTier,
    SnapshotRef,
    Tier,
    UniqueFacts,
    Verdict,
    VerdictKind,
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
]  # fmt: skip


@pytest.mark.parametrize("model", MODELS)
def test_json_round_trip(model):
    text = model.to_json()
    assert json.loads(text)["schema"] == SCHEMA
    assert type(model).from_json(text) == model


def test_live_state_uses_class_key():
    assert json.loads(LiveState(class_="Witch").to_json())["class"] == "Witch"


def test_wrong_schema_rejected():
    data = json.loads(TIER.to_json())
    data["schema"] = "poecoach/3"
    with pytest.raises(ValueError):
        RareTier.from_json(json.dumps(data))


def test_schema_is_v2_and_v1_dicts_load():
    assert SCHEMA == "poecoach/2"
    data = json.loads(TIER.to_json())
    data["schema"] = "poecoach/1"
    assert RareTier.from_dict(data) == TIER


def test_stored_v1_verdict_loads_with_new_fields_defaulted():
    text = (Path(__file__).parents[1] / "fixtures" / "verdicts" / "verdict_v1.json").read_text()
    v = Verdict.from_json(text)
    assert (v.kind, v.slot, v.dps_pct, v.worth) == (VerdictKind.UPGRADE, "Helmet", 4.5, BAND_V1)
    assert v.lines == () and v.guide is None and v.snapshot is None and v.reason_code == ""
    assert json.loads(v.to_json())["schema"] == "poecoach/2"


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
