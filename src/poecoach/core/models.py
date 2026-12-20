"""Shared contract models (architecture.md §3). JSON carries `"schema": "poecoach/2"`."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from enum import StrEnum
from typing import Any, Self

SCHEMA = "poecoach/2"
_READABLE_SCHEMAS = ("poecoach/1", SCHEMA)  # /1 rows and CLI output still load; only /2 is written


class VerdictKind(StrEnum):
    UPGRADE = "upgrade"
    SIDEGRADE = "sidegrade"
    FIX_RESISTS = "fix_resists"
    SKIP = "skip"
    UNKNOWN = "unknown"
    GUIDE_PICK = "guide_pick"
    LATER = "later"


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
    if data["schema"] not in _READABLE_SCHEMAS:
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


def _opt(cls: Any, data: dict[str, Any] | None) -> Any:
    return None if data is None else cls.from_dict(data)


@dataclass(frozen=True)
class WornRef(_Model):
    slot: str
    name: str
    rarity: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(slot=data["slot"], name=data["name"], rarity=data["rarity"])


@dataclass(frozen=True)
class GuideRef(_Model):
    status: str  # now | later | earlier | not_listed
    slot: str | None = None
    unique_name: str | None = None
    stage_label: str | None = None
    from_stage: str | None = None
    from_level: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            status=data["status"],
            slot=data.get("slot"),
            unique_name=data.get("unique_name"),
            stage_label=data.get("stage_label"),
            from_stage=data.get("from_stage"),
            from_level=data.get("from_level"),
        )


@dataclass(frozen=True)
class UniqueFacts(_Model):
    name: str
    req_level: int | None = None
    enabler: bool = False
    grants: tuple[str, ...] = ()
    keystones: tuple[str, ...] = ()
    used_by_build: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            name=data["name"],
            req_level=data.get("req_level"),
            enabler=data.get("enabler", False),
            grants=tuple(data.get("grants", ())),
            keystones=tuple(data.get("keystones", ())),
            used_by_build=data.get("used_by_build", False),
        )


@dataclass(frozen=True)
class Estimate(_Model):
    dps_pct: float | None = None
    ehp_pct: float | None = None
    basis: str = ""
    label: str = "estimate"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            dps_pct=data.get("dps_pct"),
            ehp_pct=data.get("ehp_pct"),
            basis=data.get("basis", ""),
            label=data.get("label", "estimate"),
        )


@dataclass(frozen=True)
class SnapshotRef(_Model):
    source: str  # save | code | clipboard
    name: str | None = None
    taken_at: str | None = None
    level_at: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            source=data["source"],
            name=data.get("name"),
            taken_at=data.get("taken_at"),
            level_at=data.get("level_at"),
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
    life: int | None = None
    es: int | None = None
    res_after: dict[str, float] = field(default_factory=dict)
    res_gaps: dict[str, float] = field(default_factory=dict)
    compared_to: WornRef | None = None
    guide: GuideRef | None = None
    unique: UniqueFacts | None = None
    estimate: Estimate | None = None
    snapshot: SnapshotRef | None = None
    legacy_tree: bool = False
    reason_code: str = ""
    lines: tuple[str, ...] = ()
    chips: tuple[str, ...] = ()  # badges for the card, max 3, in priority order (§1)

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
            life=data.get("life"),
            es=data.get("es"),
            res_after=dict(data.get("res_after") or {}),
            res_gaps=dict(data.get("res_gaps") or {}),
            compared_to=_opt(WornRef, data.get("compared_to")),
            guide=_opt(GuideRef, data.get("guide")),
            unique=_opt(UniqueFacts, data.get("unique")),
            estimate=_opt(Estimate, data.get("estimate")),
            snapshot=_opt(SnapshotRef, data.get("snapshot")),
            legacy_tree=data.get("legacy_tree", False),
            reason_code=data.get("reason_code", ""),
            lines=tuple(data.get("lines", ())),
            chips=tuple(data.get("chips", ())),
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
    gear: SnapshotRef | None = None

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
            gear=_opt(SnapshotRef, data.get("gear")),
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
