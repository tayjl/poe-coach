import json

import pytest

from poecoach.core.models import (
    SCHEMA,
    ActionSource,
    Confidence,
    EngineState,
    EngineStatus,
    LiveState,
    Method,
    NextAction,
    PriceBand,
    RareTier,
    Tier,
    Verdict,
    VerdictKind,
)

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
    data["schema"] = "poecoach/2"
    with pytest.raises(ValueError):
        RareTier.from_json(json.dumps(data))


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
