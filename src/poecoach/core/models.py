"""Shared contract models (architecture.md §3). JSON carries `"schema": "poecoach/1"`."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from enum import StrEnum
from typing import Any, Self

SCHEMA = "poecoach/1"


class VerdictKind(StrEnum):
    UPGRADE = "upgrade"
    SIDEGRADE = "sidegrade"
    FIX_RESISTS = "fix_resists"
    SKIP = "skip"
    UNKNOWN = "unknown"


class Method(StrEnum):
    ROUGH = "rough"
    POB = "pob"


class Confidence(StrEnum):
    HIGH = "high"
    LOW = "low"
    NONE = "none"


class Tier(StrEnum):
    VENDOR = "vendor"
    CHECK = "check"
    VALUABLE = "valuable"


class ActionSource(StrEnum):
    GUIDE = "guide"
    POB = "pob"
    HEURISTIC = "heuristic"


def _check_schema(data: dict[str, Any]) -> None:
    if "schema" not in data:
        raise ValueError(f"missing 'schema' key, expected {SCHEMA!r}")
    if data["schema"] != SCHEMA:
        raise ValueError(f"unsupported schema {data['schema']!r}, expected {SCHEMA!r}")


class _Model:
    """to_dict/from_dict/to_json/from_json for flat-or-nested dataclasses."""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"schema": SCHEMA}
        for f in fields(self):  # type: ignore[arg-type]
            out[f.name.rstrip("_")] = _encode(getattr(self, f.name))
        return out

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Self:
        return cls.from_dict(json.loads(text))  # type: ignore[attr-defined]


def _encode(value: Any) -> Any:
    if isinstance(value, _Model):
        return value.to_dict()
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        return {k: _encode(v) for k, v in value.items()}
    return value


@dataclass(frozen=True)
class PriceBand(_Model):
    low: float
    median: float
    count: int
    confidence: Confidence
    source: str
    as_of: str
    unit: str = "ex"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            low=data["low"],
            median=data["median"],
            count=data["count"],
            confidence=Confidence(data["confidence"]),
            source=data["source"],
            as_of=data["as_of"],
            unit=data.get("unit", "ex"),
        )


@dataclass(frozen=True)
class RareTier(_Model):
    tier: Tier
    confidence: Confidence
    reasons: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            tier=Tier(data["tier"]),
            confidence=Confidence(data["confidence"]),
            reasons=tuple(data.get("reasons", ())),
        )


@dataclass(frozen=True)
class Verdict(_Model):
    kind: VerdictKind
    method: Method
    slot: str | None = None
    dps_pct: float | None = None
    ehp_pct: float | None = None
    spirit: int | None = None
    res_deltas: dict[str, float] = field(default_factory=dict)
    reason: str = ""
    warnings: tuple[str, ...] = ()
    worth: PriceBand | RareTier | None = None
    trade_url: str | None = None
    stage_label: str | None = None
    engine_version: str | None = None
    created_at: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        worth = data.get("worth")
        if worth is not None:
            # PriceBand has "median"; RareTier has "tier".
            worth = PriceBand.from_dict(worth) if "median" in worth else RareTier.from_dict(worth)
        return cls(
            kind=VerdictKind(data["kind"]),
            method=Method(data["method"]),
            slot=data.get("slot"),
            dps_pct=data.get("dps_pct"),
            ehp_pct=data.get("ehp_pct"),
            spirit=data.get("spirit"),
            res_deltas=dict(data.get("res_deltas") or {}),
            reason=data.get("reason", ""),
            warnings=tuple(data.get("warnings", ())),
            worth=worth,
            trade_url=data.get("trade_url"),
            stage_label=data.get("stage_label"),
            engine_version=data.get("engine_version"),
            created_at=data.get("created_at"),
        )


class EngineStatus(StrEnum):
    OFF = "off"
    DOWNLOADING = "downloading"
    READY = "ready"
    ERROR = "error"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class EngineState(_Model):
    version: str | None = None
    status: EngineStatus = EngineStatus.UNKNOWN

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        try:
            status = EngineStatus(data.get("status", EngineStatus.UNKNOWN))
        except ValueError:
            status = EngineStatus.UNKNOWN
        return cls(version=data.get("version"), status=status)


@dataclass(frozen=True)
class LiveState(_Model):
    character: str | None = None
    class_: str | None = None  # JSON key: "class"
    level: int | None = None
    act: int | None = None
    zone: str | None = None
    stage_id: int | None = None
    snapshot_age_s: float | None = None
    deaths_session: int = 0
    engine: EngineState = field(default_factory=EngineState)
    stage_label: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            character=data.get("character"),
            class_=data.get("class"),
            level=data.get("level"),
            act=data.get("act"),
            zone=data.get("zone"),
            stage_id=data.get("stage_id"),
            snapshot_age_s=data.get("snapshot_age_s"),
            deaths_session=data.get("deaths_session", 0),
            engine=EngineState.from_dict(data["engine"]) if data.get("engine") else EngineState(),
            stage_label=data.get("stage_label"),
        )


@dataclass(frozen=True)
class NextAction(_Model):
    kind: str
    text: str
    source: ActionSource
    fact_ids: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            kind=data["kind"],
            text=data["text"],
            source=ActionSource(data["source"]),
            fact_ids=tuple(data.get("fact_ids", ())),
        )
