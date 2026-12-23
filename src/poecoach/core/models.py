"""Shared contract models (architecture.md §3). JSON carries `"schema": "poecoach/5"`."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from enum import StrEnum
from typing import Any, Self

SCHEMA = "poecoach/5"
# /1 to /4 rows and CLI output still load (their verdicts have no answer); only /5 is written
_READABLE_SCHEMAS = ("poecoach/1", "poecoach/2", "poecoach/3", "poecoach/4", SCHEMA)


class VerdictKind(StrEnum):
    UPGRADE = "upgrade"
    SIDEGRADE = "sidegrade"
    FIX_RESISTS = "fix_resists"
    SKIP = "skip"
    UNKNOWN = "unknown"
    GUIDE_PICK = "guide_pick"
    LATER = "later"


class Method(StrEnum):
    ROUGH = "rough"  # no PoB numbers; a verdict without an answer was a guess (before /5)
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
    if isinstance(value, (set, frozenset)):
        return sorted(_encode(v) for v in value)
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


class Outcome(StrEnum):
    BETTER = "better"
    WORSE = "worse"
    SAME = "same"
    TRADE_OFF = "trade_off"
    NOT_YET = "not_yet"
    CANT_TELL = "cant_tell"


class Certainty(StrEnum):
    SURE = "sure"
    LIKELY = "likely"


class Lead(StrEnum):
    BUILD = "build"
    GUIDE_PICK = "guide_pick"
    GUIDE_KEEP = "guide_keep"  # keep the worn guide pick


@dataclass(frozen=True)
class Finding(_Model):
    code: str
    role: str  # gate | weighed | note | refuse
    subject: str | None = None
    before: float | None = None  # None = unknown, never 0
    after: float | None = None
    need: float | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            code=data["code"],
            role=data["role"],
            subject=data.get("subject"),
            before=data.get("before"),
            after=data.get("after"),
            need=data.get("need"),
        )


@dataclass(frozen=True)
class Answer(_Model):
    outcome: Outcome  # always the build's answer, whoever leads
    lead: Lead = Lead.BUILD
    certainty: Certainty | None = None  # None only for cant_tell
    slot: str | None = None
    then: Outcome | None = None  # for not_yet: the answer once fixed
    findings: tuple[Finding, ...] = ()  # most important first; [0] is the reason on the card
    move_pct: float | None = None
    guide: str | None = None  # now | later | earlier | not_listed
    replaces_guide: str | None = None  # the worn guide pick this would replace
    checks_done: bool = False  # certainty checks finished

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        certainty, then = data.get("certainty"), data.get("then")
        return cls(
            outcome=Outcome(data["outcome"]),
            lead=Lead(data.get("lead", Lead.BUILD)),
            certainty=Certainty(certainty) if certainty else None,
            slot=data.get("slot"),
            then=Outcome(then) if then else None,
            findings=_tuple_of(Finding, data.get("findings")),
            move_pct=data.get("move_pct"),
            guide=data.get("guide"),
            replaces_guide=data.get("replaces_guide"),
            checks_done=data.get("checks_done", False),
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
    res_gaps_before: dict[str, int] = field(default_factory=dict)  # pts under real cap pre-swap
    compared_to: WornRef | None = None
    guide: GuideRef | None = None
    unique: UniqueFacts | None = None
    estimate: Estimate | None = None
    snapshot: SnapshotRef | None = None
    legacy_tree: bool = False
    reason_code: str = ""
    lines: tuple[str, ...] = ()
    chips: tuple[str, ...] = ()  # badges for the card, max 3, in priority order (§1)
    main_skill: str | None = None  # the skill dps_pct is about
    extra_dps: tuple[tuple[str, float | None], ...] = ()  # (skill, dps_pct)
    # The decision engine's answer; `kind` is derived from it. None = PoB is still checking, or a
    # verdict from before /5.
    answer: Answer | None = None
    guide_match: tuple[int, int] | None = None  # (has, wants): the guide's mods on a rare or magic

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
            res_gaps_before=dict(data.get("res_gaps_before") or {}),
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
            main_skill=data.get("main_skill"),
            extra_dps=tuple((name, pct) for name, pct in data.get("extra_dps", ())),
            answer=_opt(Answer, data.get("answer")),
            guide_match=tuple(match) if (match := data.get("guide_match")) else None,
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
    ascendancy: str | None = None  # class_ shows it once ascended; this is the bare name

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            character=data.get("character"),
            ascendancy=data.get("ascendancy"),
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


# --- independence models (plan §2): build state, capture, quests, calibration, tree ---


def _tuple_of(cls: Any, items: Any) -> tuple[Any, ...]:
    return tuple(cls.from_dict(i) for i in items or ())


def _int_keys(data: Any) -> dict[int, Any]:
    """JSON object keys are strings; node-id maps come back as `dict[int, ...]`."""
    return {int(k): v for k, v in (data or {}).items()}


@dataclass(frozen=True)
class NumberSource(_Model):
    quality: str  # exact | close | rough
    tree: str = ""
    gear: str = ""
    skills: str = ""
    text: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            quality=data["quality"],
            tree=data.get("tree", ""),
            gear=data.get("gear", ""),
            skills=data.get("skills", ""),
            text=data.get("text", ""),
        )


@dataclass(frozen=True)
class TreeSummary(_Model):
    source: str  # pob | editor | log | guide | none
    label: str = ""
    nodes: int = 0
    points_total: int | None = None
    points_used: int = 0
    unspent: int | None = None
    ws_total: int = 0
    ws_used: int = 0
    asc_used: int = 0
    unknown_attributes: int = 0
    unknown_weapon_sets: int = 0
    over_budget: int = 0
    log_unmatched: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            source=data["source"],
            label=data.get("label", ""),
            nodes=data.get("nodes", 0),
            points_total=data.get("points_total"),
            points_used=data.get("points_used", 0),
            unspent=data.get("unspent"),
            ws_total=data.get("ws_total", 0),
            ws_used=data.get("ws_used", 0),
            asc_used=data.get("asc_used", 0),
            unknown_attributes=data.get("unknown_attributes", 0),
            unknown_weapon_sets=data.get("unknown_weapon_sets", 0),
            over_budget=data.get("over_budget", 0),
            log_unmatched=data.get("log_unmatched", 0),
        )


@dataclass(frozen=True)
class SlotSource(_Model):
    slot: str
    label: str
    source: str  # captured | pob | unknown
    at: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(slot=data["slot"], label=data["label"], source=data["source"], at=data.get("at"))


@dataclass(frozen=True)
class QuestSummary(_Model):
    done: int = 0
    total: int = 0
    choices_open: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            done=data.get("done", 0),
            total=data.get("total", 0),
            choices_open=data.get("choices_open", 0),
        )


@dataclass(frozen=True)
class BuildState(_Model):
    character: str | None = None
    class_: str | None = None  # JSON key: "class"
    ascendancy: str | None = None
    level: int | None = None
    act: int | None = None
    tree: TreeSummary = field(default_factory=lambda: TreeSummary(source="none"))
    slots: tuple[SlotSource, ...] = ()
    skills_source: str = "none"  # pob | guide | none
    quests: QuestSummary = field(default_factory=QuestSummary)
    quality: str = "rough"  # exact | close | rough
    label: str = ""
    xml_sha: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            character=data.get("character"),
            class_=data.get("class"),
            ascendancy=data.get("ascendancy"),
            level=data.get("level"),
            act=data.get("act"),
            tree=TreeSummary.from_dict(data["tree"]) if data.get("tree") else TreeSummary("none"),
            slots=_tuple_of(SlotSource, data.get("slots")),
            skills_source=data.get("skills_source", "none"),
            quests=QuestSummary.from_dict(data["quests"]) if data.get("quests") else QuestSummary(),
            quality=data.get("quality", "rough"),
            label=data.get("label", ""),
            xml_sha=data.get("xml_sha"),
        )


@dataclass(frozen=True)
class QuestRow(_Model):
    key: str
    act: int
    area: str
    label: str
    kind: str  # stat | choice | points
    value: str  # done | not_done | <option>
    options: tuple[str, ...] = ()
    source: str = "auto"  # auto | user | pob
    reached: bool = False
    points: int = 0
    info: str = ""  # the quest's name
    reward: str = ""  # stat text; a choice: the picked option, else all options joined with " or "

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            key=data["key"],
            act=data["act"],
            area=data["area"],
            label=data["label"],
            kind=data["kind"],
            value=data["value"],
            options=tuple(data.get("options", ())),
            source=data.get("source", "auto"),
            reached=data.get("reached", False),
            points=data.get("points", 0),
            info=data.get("info", ""),
            reward=data.get("reward", ""),
        )


@dataclass(frozen=True)
class CaptureSlot(_Model):
    slot: str
    label: str
    state: str  # needed | captured | from_pob | skipped
    item_name: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            slot=data["slot"],
            label=data["label"],
            state=data["state"],
            item_name=data.get("item_name"),
        )


@dataclass(frozen=True)
class CaptureResult(_Model):
    ok: bool
    slot: str | None = None
    reason_code: str = ""
    message: str = ""
    next: CaptureSlot | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            ok=data["ok"],
            slot=data.get("slot"),
            reason_code=data.get("reason_code", ""),
            message=data.get("message", ""),
            next=_opt(CaptureSlot, data.get("next")),
        )


@dataclass(frozen=True)
class WornConflict(_Model):
    slot: str
    worn_name: str
    text: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(slot=data["slot"], worn_name=data["worn_name"], text=data["text"])


@dataclass(frozen=True)
class CalRow(_Model):
    stat: str
    label: str
    game: float
    app: float
    diff: float
    ok: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            stat=data["stat"],
            label=data["label"],
            game=data["game"],
            app=data["app"],
            diff=data["diff"],
            ok=data["ok"],
        )


@dataclass(frozen=True)
class CalCause(_Model):
    code: str
    text: str
    action: str | None = None  # open_quests | open_tree | capture:<slot>

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(code=data["code"], text=data["text"], action=data.get("action"))


@dataclass(frozen=True)
class CalibrationResult(_Model):
    rows: tuple[CalRow, ...] = ()
    causes: tuple[CalCause, ...] = ()
    attributes_fixed: int = 0
    ok: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            rows=_tuple_of(CalRow, data.get("rows")),
            causes=_tuple_of(CalCause, data.get("causes")),
            attributes_fixed=data.get("attributes_fixed", 0),
            ok=data.get("ok", True),
        )


@dataclass(frozen=True)
class StatDelta(_Model):
    life: int = 0
    es: int = 0
    ehp: float | None = None  # None: PoB has no usable number
    dps_pct: float = 0.0
    res: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            life=data.get("life", 0),
            es=data.get("es", 0),
            ehp=data.get("ehp"),
            dps_pct=data.get("dps_pct", 0.0),
            res=dict(data.get("res") or {}),
        )


@dataclass(frozen=True)
class AttributeDelta(_Model):
    """A free Attribute node: one preview per option. JSON keys: str, dex, int."""

    str_: StatDelta | None = None
    dex: StatDelta | None = None
    int_: StatDelta | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            str_=_opt(StatDelta, data.get("str")),
            dex=_opt(StatDelta, data.get("dex")),
            int_=_opt(StatDelta, data.get("int")),
        )


@dataclass(frozen=True)
class TreeNode(_Model):
    id: int
    sid: str
    name: str
    kind: str  # small|notable|keystone|jewel|attribute|asc_start|asc_small|asc_notable|class_start
    x: float
    y: float
    stats: tuple[str, ...] = ()
    ascendancy: str | None = None
    options: tuple[str, ...] = ()
    class_start: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            id=data["id"],
            sid=data["sid"],
            name=data["name"],
            kind=data["kind"],
            x=data["x"],
            y=data["y"],
            stats=tuple(data.get("stats", ())),
            ascendancy=data.get("ascendancy"),
            options=tuple(data.get("options", ())),
            class_start=tuple(data.get("class_start", ())),
        )


@dataclass(frozen=True)
class TreeEdge(_Model):
    a: int
    b: int
    orbit: int = 0  # != 0: arc around the group centre

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(a=data["a"], b=data["b"], orbit=data.get("orbit", 0))


@dataclass(frozen=True)
class TreeClass(_Model):
    name: str
    internal_id: int
    start_node: int
    ascendancies: tuple[tuple[str, str], ...] = ()  # (internalId, name)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            name=data["name"],
            internal_id=data["internal_id"],
            start_node=data["start_node"],
            ascendancies=tuple((a, b) for a, b in data.get("ascendancies", ())),
        )


@dataclass(frozen=True)
class TreeLayout(_Model):
    version: str
    bounds: tuple[float, float, float, float]
    nodes: tuple[TreeNode, ...] = ()
    edges: tuple[TreeEdge, ...] = ()
    classes: tuple[TreeClass, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        lo_x, lo_y, hi_x, hi_y = data["bounds"]
        return cls(
            version=data["version"],
            bounds=(lo_x, lo_y, hi_x, hi_y),
            nodes=_tuple_of(TreeNode, data.get("nodes")),
            edges=_tuple_of(TreeEdge, data.get("edges")),
            classes=_tuple_of(TreeClass, data.get("classes")),
        )


@dataclass(frozen=True)
class TreeState(_Model):
    source: str
    revision: int | None = None
    class_: str | None = None  # JSON key: "class"
    ascendancy: str | None = None
    nodes: frozenset[int] = frozenset()
    weapon_sets: dict[int, int] = field(default_factory=dict)  # node -> 1|2|0 (pool)
    attributes: dict[int, str] = field(default_factory=dict)  # node -> str|dex|int
    jewels: dict[int, str] = field(default_factory=dict)  # socket node -> captured slot
    budget: TreeSummary = field(default_factory=lambda: TreeSummary(source="none"))
    guide_nodes: frozenset[int] = frozenset()
    guide_next: tuple[int, ...] = ()
    dirty: bool = False
    home: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    note: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        lo_x, lo_y, hi_x, hi_y = data.get("home", (0.0, 0.0, 0.0, 0.0))
        return cls(
            source=data["source"],
            revision=data.get("revision"),
            class_=data.get("class"),
            ascendancy=data.get("ascendancy"),
            nodes=frozenset(data.get("nodes", ())),
            weapon_sets=_int_keys(data.get("weapon_sets")),
            attributes=_int_keys(data.get("attributes")),
            jewels=_int_keys(data.get("jewels")),
            budget=TreeSummary.from_dict(data["budget"])
            if data.get("budget")
            else TreeSummary("none"),
            guide_nodes=frozenset(data.get("guide_nodes", ())),
            guide_next=tuple(data.get("guide_next", ())),
            dirty=data.get("dirty", False),
            home=(lo_x, lo_y, hi_x, hi_y),
            note=data.get("note"),
        )


@dataclass(frozen=True)
class TreeEdit(_Model):
    ok: bool
    state: TreeState
    added: tuple[int, ...] = ()
    removed: tuple[int, ...] = ()
    message: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            ok=data["ok"],
            state=TreeState.from_dict(data["state"]),
            added=tuple(data.get("added", ())),
            removed=tuple(data.get("removed", ())),
            message=data.get("message", ""),
        )


@dataclass(frozen=True)
class TreeRevisionRow(_Model):
    revision: int
    source: str  # pob | editor | log | guide
    created_at: str
    nodes: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            revision=data["revision"],
            source=data["source"],
            created_at=data["created_at"],
            nodes=data.get("nodes", 0),
        )


# --- surfaces models (surfaces spec §1.6): stats panel (G1) and card history (G6) ---


@dataclass(frozen=True)
class BuildStats(_Model):
    """The loaded build's headline numbers. JSON keys: class, str, dex, int."""

    level: int | None = None
    class_: str | None = None
    ascendancy: str | None = None
    tree_version: str | None = None
    legacy_tree: bool = False
    life: int = 0
    es: int = 0
    mana: int = 0
    spirit: int = 0
    ehp: float | None = None  # None: PoB has no usable number
    dps: float | None = None  # None: unknown
    dps_label: str = "DPS"
    str_: int = 0
    dex: int = 0
    int_: int = 0
    res: dict[str, float] = field(default_factory=dict)  # element -> current resist (capped)
    res_missing: dict[str, float] = field(default_factory=dict)  # element -> points under cap
    res_penalty: int = 0  # the act's resistance penalty, already applied to `res`
    engine_version: str | None = None
    snapshot: SnapshotRef | None = None
    computed_at: str = ""
    # From here on None or a missing key means "PoB did not report it", never 0.
    max_hit: dict[str, float] = field(default_factory=dict)  # physical|fire|cold|lightning|chaos
    max_hit_unlimited: tuple[str, ...] = ()  # types PoB reports as infinite
    armour: int | None = None
    evasion: int | None = None
    block: float | None = None  # percent
    phys_reduction: float | None = None  # percent
    avg_hit: float | None = None
    hits_per_s: float | None = None
    hit_chance: float | None = None  # percent
    req: dict[str, int] = field(default_factory=dict)  # str|dex|int; absent = none reported

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            level=data.get("level"),
            class_=data.get("class"),
            ascendancy=data.get("ascendancy"),
            tree_version=data.get("tree_version"),
            legacy_tree=data.get("legacy_tree", False),
            life=data.get("life", 0),
            es=data.get("es", 0),
            mana=data.get("mana", 0),
            spirit=data.get("spirit", 0),
            ehp=data.get("ehp"),
            dps=data.get("dps"),
            dps_label=data.get("dps_label", "DPS"),
            str_=data.get("str", 0),
            dex=data.get("dex", 0),
            int_=data.get("int", 0),
            res=dict(data.get("res") or {}),
            res_missing=dict(data.get("res_missing") or {}),
            res_penalty=data.get("res_penalty", 0),
            engine_version=data.get("engine_version"),
            snapshot=_opt(SnapshotRef, data.get("snapshot")),
            computed_at=data.get("computed_at", ""),
            max_hit=dict(data.get("max_hit") or {}),
            max_hit_unlimited=tuple(data.get("max_hit_unlimited") or ()),
            armour=data.get("armour"),
            evasion=data.get("evasion"),
            block=data.get("block"),
            phys_reduction=data.get("phys_reduction"),
            avg_hit=data.get("avg_hit"),
            hits_per_s=data.get("hits_per_s"),
            hit_chance=data.get("hit_chance"),
            req=dict(data.get("req") or {}),
        )


@dataclass(frozen=True)
class CardHistoryRow(_Model):
    id: int
    at: str  # when it was checked; when first seen for a row without a stored verdict
    item_name: str
    kind: VerdictKind
    method: Method
    item_text: str = ""
    rarity: str | None = None
    slot: str | None = None
    dps_pct: float | None = None
    ehp_pct: float | None = None
    stage_label: str | None = None
    verdict: Verdict | None = None  # the whole stored verdict; None for a row without one
    candidate_slots: tuple[str, ...] = ()  # PoB slots the item could go in, from its text
    main_skill: str | None = None  # as on the stored verdict
    extra_dps: tuple[tuple[str, float | None], ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            id=data["id"],
            at=data["at"],
            item_name=data["item_name"],
            kind=VerdictKind(data["kind"]),
            method=Method(data["method"]),
            item_text=data.get("item_text", ""),
            rarity=data.get("rarity"),
            slot=data.get("slot"),
            dps_pct=data.get("dps_pct"),
            ehp_pct=data.get("ehp_pct"),
            stage_label=data.get("stage_label"),
            verdict=_opt(Verdict, data.get("verdict")),
            candidate_slots=tuple(data.get("candidate_slots", ())),
            main_skill=data.get("main_skill"),
            extra_dps=tuple((name, pct) for name, pct in data.get("extra_dps", ())),
        )


# --- surfaces models (surfaces spec §1.6): character slots (G2), guide view (G4), overlay (G5) ---


@dataclass(frozen=True)
class SlotView(_Model):
    slot: str  # PoB slot name, e.g. "Ring 1"
    label: str
    weapon_set: int | None = None  # 1, 2, 3 for the weapon slots, else None
    name: str | None = None  # None: nothing known for this slot
    base: str | None = None
    rarity: str | None = None
    item_text: str | None = None
    source: str = "unknown"  # captured | pob | unknown
    at: str | None = None  # when that item was captured / when the PoB build was read
    guide: GuideRef | None = None  # where the guide puts this unique (unique items only)
    mods_hit: tuple[str, ...] = ()  # the guide's top mods for this slot that the item has
    mods_missing: tuple[str, ...] = ()  # ... and the ones it lacks

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            slot=data["slot"],
            label=data["label"],
            weapon_set=data.get("weapon_set"),
            name=data.get("name"),
            base=data.get("base"),
            rarity=data.get("rarity"),
            item_text=data.get("item_text"),
            source=data.get("source", "unknown"),
            at=data.get("at"),
            guide=_opt(GuideRef, data.get("guide")),
            mods_hit=tuple(data.get("mods_hit", ())),
            mods_missing=tuple(data.get("mods_missing", ())),
        )


@dataclass(frozen=True)
class GuideTarget(_Model):
    slot: str  # PoB slot name
    label: str
    unique_name: str | None = None
    item_name: str | None = None  # the guide's base type, for a rare target
    priorities: tuple[str, ...] = ()  # every mod the guide lists, in rank order
    from_level: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            slot=data["slot"],
            label=data["label"],
            unique_name=data.get("unique_name"),
            item_name=data.get("item_name"),
            priorities=tuple(data.get("priorities", ())),
            from_level=data.get("from_level"),
        )


@dataclass(frozen=True)
class GuideSkill(_Model):
    name: str
    supports: tuple[str, ...] = ()
    from_level: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            name=data["name"],
            supports=tuple(data.get("supports", ())),
            from_level=data.get("from_level"),
        )


@dataclass(frozen=True)
class StageView(_Model):
    ordinal: int
    label: str
    lvl_min: int
    lvl_max: int
    act_from: int | None = None
    act_to: int | None = None
    variant: str | None = None
    targets: tuple[GuideTarget, ...] = ()
    skills: tuple[GuideSkill, ...] = ()
    passives: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            ordinal=data["ordinal"],
            label=data["label"],
            lvl_min=data["lvl_min"],
            lvl_max=data["lvl_max"],
            act_from=data.get("act_from"),
            act_to=data.get("act_to"),
            variant=data.get("variant"),
            targets=_tuple_of(GuideTarget, data.get("targets")),
            skills=_tuple_of(GuideSkill, data.get("skills")),
            passives=data.get("passives", 0),
        )


@dataclass(frozen=True)
class GuideView(_Model):
    family: str
    author: str = ""
    link: str | None = None
    current: int | None = None  # ordinal of the stage the character is at
    pinned: int | str | None = None  # ordinal or label of the pinned stage
    stages: tuple[StageView, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        _check_schema(data)
        return cls(
            family=data["family"],
            author=data.get("author", ""),
            link=data.get("link"),
            current=data.get("current"),
            pinned=data.get("pinned"),
            stages=_tuple_of(StageView, data.get("stages")),
        )
