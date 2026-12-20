"""The one API the UI, CLI and AI layers use (architecture.md §3). No Qt.

The UI calls ``tick()`` from a 1 s timer and ``evaluate_item_text()`` (from a worker thread)
when an item is copied; every public method takes one lock, so both are safe together.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import logging
import os
import sqlite3
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

from poecoach.calc.compare import SlotDelta, best, candidate_slots, compare
from poecoach.calc.compose import ComposeError, compose_xml, quest_inputs_by_key
from poecoach.calc.engine import EngineClient, EngineError
from poecoach.calc.heuristic import is_gear
from poecoach.calc.slots import ITEM_SLOT_BUILD_IDS, POB_GEAR_SLOTS, POB_TO_BUILD, pob_slot
from poecoach.core.models import (
    BuildStats,
    CalibrationResult,
    CaptureResult,
    CaptureSlot,
    CardHistoryRow,
    DigestLine,
    EngineState,
    GuideRef,
    GuideSkill,
    GuideTarget,
    GuideView,
    LiveState,
    Method,
    OverlayDigest,
    QuestRow,
    SlotView,
    SnapshotRef,
    StageView,
    StatDelta,
    UniqueFacts,
    Verdict,
    VerdictKind,
    WornConflict,
)
from poecoach.core.models import EngineStatus as EngineLiveStatus
from poecoach.engine.manager import (
    EngineManager,
    EngineStatus,
    LegacyTreeCancelled,
    LegacyTreeError,
)
from poecoach.guide import quests as quests_mod
from poecoach.guide.lines import check_priorities, gem_name, look_for, top_priorities
from poecoach.guide.lookup import guide_status, slot_kind
from poecoach.guide.pobguide import choose_guide, pob_guide_family
from poecoach.guide.stages import MAX_LEVEL, Family, Stage, group_families, pick_stage
from poecoach.ingest import clientlog
from poecoach.ingest.buildfile import Slot, scan_folder
from poecoach.ingest.clientlog import Tailer
from poecoach.ingest.configini import read_active_builds, read_display_mode
from poecoach.ingest.gearsource import GearXml, PobCodeSource, list_saves
from poecoach.ingest.itemtext import ParsedItem, parse_item, priority_stat_keys
from poecoach.ingest.pobcode import PobCodeError
from poecoach.ingest.pobsaves import FILE, NEWEST, SaveWatcher
from poecoach.ingest.pobxml import (
    SpecData,
    penalty_for_act,
    quest_inputs,
    read_pob_xml,
    read_spec,
    resistance_penalty,
)
from poecoach.platform.paths import (
    buildplanner_dir,
    config_ini_path,
    find_client_log,
    pob2_builds_dir,
)
from poecoach.storage import db
from poecoach.tree.layout import TreeLayout, ensure_layout, layout_path, load_layout
from poecoach.tree.replay import Replay, ReplayedTree, sid_index
from poecoach.verdict import calibrate as calibrate_mod
from poecoach.verdict.decide import decide
from poecoach.verdict.explain import worn_line
from poecoach.verdict.score import score_item
from poecoach.verdict.uniques import is_used_by, to_facts, unique_facts
from poecoach.verdict.worn import item_hash, match_worn, worn_conflict, worn_ref

# On the first run (or after a long gap) only this much of the end of Client.txt is read;
# the whole file can be hundreds of MB and tick() runs on the UI thread.
BACKFILL_BYTES = 4 * 1024 * 1024

DEFAULT_SETTINGS: dict[str, Any] = {
    "card.trigger": "copy",
    "card.hotkey": None,
    "card.esc_closes": True,
    "ui.fullscreen_tip_shown": False,
    "mybuild.mode": "newest",  # newest | file
    "mybuild.file": None,  # the pinned save when mode is "file"
    "mybuild.folder": None,  # overrides finding the PoB2 Builds folder
    "guide.pinned": False,  # True: a pasted guide beats the character's .build files
    "guide.pob_snapshot_id": None,  # snapshots.id of the pasted guide code (role 'guide')
    "engine.idle_timeout_s": 600,  # the PoB worker exits this long after the last op/log line
    "overlay.enabled": False,
    "overlay.visible": False,
    "overlay.collapsed": False,
    "overlay.locked": False,
    "overlay.opacity": 0.90,
    "overlay.geometry": None,  # {screen_name, x_rel, y_rel, dpr}
    "overlay.sections": ["now", "next", "resists", "card"],
    "overlay.card_mode": "update",  # update | off
    "overlay.auto_hide": True,  # hide when neither PoE2 nor poe-coach is in front
    "overlay.hotkey": None,  # None = off
    "ui.main_geometry": None,
    "guide.stage_pin": None,  # a stage's ordinal or label: compare against it, not the level's
    "calibration.nudged_session": None,  # the session that was last asked to calibrate
}

_CURSOR_KEY = "log.cursor"
_GUIDE_SIG_KEY = "guides.signature"
_LEGACY_CONSENT = "legacy_tree_0_5"
_LEGACY_MESSAGES = {
    "hash": "The download didn't match the expected file, so nothing was installed.",
    "busy": "Another engine download is running. Try again when it finishes.",
    "disk": "Not enough disk space.",
    "network": "Couldn't reach GitHub. Check your connection and try again.",
    "range": "GitHub didn't answer the way we expected, so nothing was installed. Try again later.",
    "locked": "Close any open build and try again.",
    "fs": "Couldn't write the file. Check disk space and folder permissions.",
    "consent": "Confirm the warning first.",
    "unavailable": "Install the PoB engine first.",
}
_LEGACY_FALLBACK = "The legacy tree couldn't be changed. Try again."


def _legacy_message(e: LegacyTreeError) -> str:
    return _LEGACY_MESSAGES.get(e.kind, _LEGACY_FALLBACK)


log = logging.getLogger(__name__)

_SIGNAL_KINDS = ("level", "death", "own_chat", "log_opened")  # who-is-playing evidence
# Every stored kind the passive replay folds (tree/replay.py).
_REPLAY_KINDS = (*_SIGNAL_KINDS, "passive_alloc", "passive_unalloc", "points")


class CardStatus(StrEnum):
    VERDICT = "verdict"
    NOT_ITEM = "not_item"
    UNREADABLE = "unreadable"
    NOT_GEAR = "not_gear"
    NO_GUIDE = "no_guide"
    WORN = "worn"


@dataclass(frozen=True)
class CardResult:
    status: CardStatus
    verdict: Verdict | None = None
    item_name: str | None = None
    item_base: str | None = None
    rarity: str | None = None
    worn_slot: str | None = None  # PoB slot of the copied item when status is WORN
    worn_conflict: WornConflict | None = None  # WORN from a changed copy: ask, then confirm
    candidate_slots: tuple[str, ...] = ()  # PoB slots the item could go in ("I'm wearing this")
    lines: tuple[str, ...] = ()  # WORN: the one line to show ("You're wearing this in Ring 2.")


_MY_CHARACTER = "My character"  # owner of captured gear until the log names the real character
_CAPTURE_ORDER = (
    "Weapon 1",
    "Weapon 2",
    "Helmet",
    "Body Armour",
    "Gloves",
    "Boots",
    "Amulet",
    "Ring 1",
    "Ring 2",
    "Belt",
    "Weapon 1 Swap",
    "Weapon 2 Swap",
)
_LABELS = {
    "Weapon 1": "Weapon set 1: main hand",
    "Weapon 2": "Weapon set 1: off hand",
    "Weapon 1 Swap": "Weapon set 2: main hand",
    "Weapon 2 Swap": "Weapon set 2: off hand",
    "Weapon 1 Set 3": "Weapon set 3: main hand",
    "Weapon 2 Set 3": "Weapon set 3: off hand",
}
_WEAPON_SET = {
    "Weapon 1": 1,
    "Weapon 2": 1,
    "Weapon 1 Swap": 2,
    "Weapon 2 Swap": 2,
    "Weapon 1 Set 3": 3,
    "Weapon 2 Set 3": 3,
}
# Character view order: the capture slots always, then the others (Ring 3, charms, flasks,
# weapon set 3) only when something is known for them.
_SLOT_ORDER = (*_CAPTURE_ORDER, *(s for s in POB_GEAR_SLOTS if s not in _CAPTURE_ORDER))
_DIGEST_NOW = 4
_DIGEST_NEXT = 3
_NOUN = {  # ParsedItem.slot -> "That's ..."
    "ring": "a ring",
    "amulet": "an amulet",
    "belt": "a belt",
    "helmet": "a helmet",
    "body": "a body armour",
    "gloves": "a pair of gloves",
    "boots": "a pair of boots",
    "weapon": "a weapon",
    "offhand": "an off-hand item",
}


def _label(slot: str) -> str:
    return _LABELS.get(slot, slot)


def _clean_pin(pin: Any) -> int | str | None:
    return pin if isinstance(pin, (int, str)) and not isinstance(pin, bool) else None


_ELEMENTS = ("fire", "cold", "lightning", "chaos")


def _stat_delta(res: dict[str, Any]) -> StatDelta:
    """An engine before/after reply as the model the UI shows."""
    before, after = res["before"], res["after"]
    dps = before["dps"]
    return StatDelta(
        life=int(after["Life"] - before["Life"]),
        es=int(after["EnergyShield"] - before["EnergyShield"]),
        ehp=float(after["TotalEHP"] - before["TotalEHP"]),
        dps_pct=(after["dps"] - dps) / dps * 100 if dps else 0.0,
        res={
            e: float(after[f"{e.title()}Resist"] - before[f"{e.title()}Resist"]) for e in _ELEMENTS
        },
    )


def _check_capture_slot(slot: str) -> None:
    if slot not in POB_GEAR_SLOTS and not slot.startswith("Jewel:"):
        raise ValueError(f"Unknown capture slot: {slot}")


def _jewel_no(slot: str) -> int:
    tail = slot.removeprefix("Jewel:")
    return int(tail) if tail.isdigit() else 0


@lru_cache(maxsize=64)
def _parsed(raw: str) -> ParsedItem | None:
    """parse_item for gear read on every refresh (the overlay's 1 s tick): same text, same item."""
    item = parse_item(raw)
    return item if isinstance(item, ParsedItem) else None


def _item_name(raw: str) -> str | None:
    item = _parsed(raw)
    return (item.name or item.base) if item else None


def _sig(path: Path | None) -> tuple[int, int] | None:
    try:
        st = path.stat() if path else None
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size) if st else None


def _same_file(a: Path, b: Path) -> bool:
    # active_builds can point at another copy of the folder (other PC, OneDrive), so the
    # file name is accepted when the full path differs.
    return os.path.normcase(str(a)) == os.path.normcase(str(b)) or a.name.lower() == b.name.lower()


def _event_record(ev: clientlog.Event) -> tuple[str, dict[str, Any]] | None:
    """(kind, payload) as stored in log_events; the payload is all the state fold needs."""
    match ev:
        case clientlog.LevelEvent():
            return "level", {
                "character": ev.character,
                "class": ev.char_class,
                "level": ev.level,
                "ascendancy": ev.ascendancy,
            }
        case clientlog.DeathEvent():
            return "death", {"character": ev.character}
        case clientlog.OwnChat():
            return "own_chat", {"character": ev.character}
        case clientlog.LogOpened():
            return "log_opened", {}
        case clientlog.ZoneEvent():
            return "zone", {
                "area_id": ev.area_id,
                "area_level": ev.area_level,
                "zone_name": ev.zone_name,
                "act": ev.act,
                "kind": ev.kind,
            }
        case clientlog.PassiveAllocEvent():
            return (
                "passive_alloc" if ev.allocated else "passive_unalloc",
                {"id": ev.passive_id, "name": ev.name},
            )
        case clientlog.PointsGrantedEvent():
            return "points", {"points": ev.points, "weapon_set": ev.weapon_set}
    return None


class Services:
    def __init__(
        self,
        db_path: str | Path | None = None,
        client_log: str | Path | None = None,
        config_ini: str | Path | None = None,
        buildplanner: str | Path | None = None,
        engine_root: str | Path | None = None,
        pob_builds: str | Path | None = None,
    ) -> None:
        self._lock = threading.RLock()  # the UI calls in from a worker thread and the UI thread
        self._db = db.open(db_path if db_path is not None else db.default_db_path())
        db.migrate(self._db)
        self._engine = EngineManager(Path(engine_root) if engine_root else None)
        self._config_ini = Path(config_ini) if config_ini else config_ini_path()
        self._buildplanner = Path(buildplanner) if buildplanner else buildplanner_dir()
        log = Path(client_log) if client_log else find_client_log()

        self._roster: dict[str, Path] = {}
        self._config_sig: tuple[int, int] | None = None
        self._families: list[Family] = []
        self._guide_sig: tuple | None = None
        self._stage_ids: dict[str, int] = {}
        self._last_card: CardResult | None = None
        self._last_card_at: str | None = None
        self._deaths = 0
        self._char: dict[str, Any] = {}  # character, class, level, zone, act
        self._live = LiveState()
        self._pob_builds = Path(pob_builds) if pob_builds else None
        self._saves = SaveWatcher()
        self._mine: dict[str, Any] | None = None  # newest 'mine' snapshot row (without the xml)
        self._worn_cache: tuple[int, dict[str, str]] | None = None
        self._capture_skipped: set[str] = set()
        self._pasted_guide: Family | None = None
        # The engine: one client, owned here, created on the first PoB check. _engine_lock
        # serialises load/compare; lock order is _lock, then _engine_lock, never the reverse
        # (nothing takes _lock while holding _engine_lock), and a slow PoB
        # call cannot stall tick() or live_state() on the UI thread.
        self._engine_lock = threading.Lock()
        self._client: EngineClient | None = None
        self._loaded: tuple[str, bool] | None = None  # (sha of the loaded xml, legacy_tree)
        self._loaded_stats: dict[str, Any] = {}  # what client.load() returned for `_loaded`
        self._stats: BuildStats | None = None  # G1 cache, filled by the engine loads
        self._stats_error: str | None = None
        self._stats_landed = False  # a new result arrived since the last tick()
        self._layout: tuple[tuple[int, int] | None, TreeLayout] | None = None  # (file sig, layout)
        self._sids: tuple[TreeLayout, dict[str, int]] | None = None  # string id index of _layout
        self._replay = Replay()  # passive allocations from the log, folded event by event
        self._closed = False
        self._gear_rekeyed = False  # 'My character' gear moves to a roster character once a session
        self._started = False
        self._session = uuid.uuid4().hex  # "once a session" rules (calibration_due)

        self._tailer: Tailer | None = None
        self._cursor: dict[str, Any] = {}
        self._refresh_config()
        self._refresh_guides()
        self._load_pasted_guide()
        self._tailer = self._make_tailer(log) if log else None
        self._signal_char = self._last_signal_char()
        self._poll(session=False)
        self._fold_stored_events()
        self._started = True
        if self._char.get("character") in self._roster:
            self._rekey_once(self._char["character"])
        self._load_mine()
        self._live = self._compute_live()

    # -- public API ---------------------------------------------------------------------

    @property
    def log_found(self) -> bool:
        return self._tailer is not None and self._tailer.path.exists()

    def tick(self) -> bool:
        """Poll the log, pick up changed guide/config files. True if the LiveState changed."""
        with self._lock:
            self._refresh_config()
            self._refresh_guides()
            self._refresh_my_build()
            self._poll(session=True)
            new = self._compute_live()
            changed = new != self._live or self._stats_landed
            self._stats_landed = False
            self._live = new
            return changed

    def live_state(self) -> LiveState:
        with self._lock:
            return self._live

    def guide_position(self) -> tuple[Stage, Stage | None] | None:
        """(current stage, next base stage or None) of the active character's guide; read-only."""
        with self._lock:
            found = self._current_family_stage(self._live)
        if found is None:
            return None
        fam, cur = found
        return cur, self._next_stage(fam, cur)

    @staticmethod
    def _next_stage(fam: Family, cur: Stage) -> Stage | None:
        return next((s for s in fam.stages if s.variant is None and s.rank > cur.rank), None)

    def character_slots(self) -> list[SlotView]:
        """One row per worn slot (G2), no engine. The capture slots are always listed; the
        others (Ring 3, charms, flasks, weapon set 3) only when an item is known. Per slot the
        newer source wins (plan §1.3): a PoB import counts as newest by the time it was imported
        (its `taken_at`, not the save's mtime), so it deletes the captured rows for the slots it
        supplies; a captured row left is therefore newer than the build's item in its slot."""
        with self._lock:
            captured = self._captured_rows()
            pob = self._pob_slots()
            pob_at = self._mine["taken_at"] if self._mine else None
            found = self._current_family_stage(self._live)
            level = self._live.level
            rows: list[SlotView] = []
            for slot in _SLOT_ORDER:
                if slot in captured:
                    (raw, at), source = captured[slot], "captured"
                elif slot in pob:
                    raw, at, source = pob[slot], pob_at, "pob"
                elif slot in _CAPTURE_ORDER:
                    rows.append(SlotView(slot, _label(slot), _WEAPON_SET.get(slot)))
                    continue
                else:
                    continue
                item = _parsed(raw)
                guide: GuideRef | None = None
                hit: list[str] = []
                missing: list[str] = []
                if item is not None and found is not None:
                    fam, stage = found
                    build_id = POB_TO_BUILD[slot]
                    if item.rarity.upper() == "UNIQUE":
                        guide = guide_status(fam, stage, build_id, item.name, level)
                    elif not item.unidentified and (gs := self._guide_slot(stage, build_id)):
                        hit, missing = check_priorities(gs, item)
                rows.append(
                    SlotView(
                        slot=slot,
                        label=_label(slot),
                        weapon_set=_WEAPON_SET.get(slot),
                        name=(item.name or item.base) if item else None,
                        base=item.base if item else None,
                        rarity=item.rarity if item else None,
                        item_text=raw,
                        source=source,
                        at=at,
                        guide=guide,
                        mods_hit=tuple(hit),
                        mods_missing=tuple(missing),
                    )
                )
            return rows

    @staticmethod
    def _guide_slot(stage: Stage, build_id: str) -> Slot | None:
        return next((s for s in stage.build.slots if s.slot == build_id), None)

    def guide_view(self) -> GuideView | None:
        """The character's whole guide for the Guide tab (G4), or None without one."""
        with self._lock:
            found = self._current_family_stage(self._live)
            if found is None:
                return None
            fam, cur = found
            who = self._live.ascendancy or self._live.class_
            return GuideView(
                family=f"{who} guide" if who else "Guide",
                author=fam.author,
                link=(fam.stages[0].build.link or None) if fam.stages else None,
                current=cur.ordinal,
                pinned=self._stage_pin(),
                stages=tuple(self._stage_view(s) for s in fam.stages),
            )

    def _stage_pin(self) -> int | str | None:
        return _clean_pin(self.get_setting("guide.stage_pin"))

    @staticmethod
    def _stage_view(stage: Stage) -> StageView:
        b = stage.build
        return StageView(
            ordinal=stage.ordinal,
            label=stage.label,
            lvl_min=stage.lvl_min,
            lvl_max=stage.lvl_max,
            act_from=stage.act_from,
            act_to=stage.act_to,
            variant=stage.variant,
            targets=tuple(
                GuideTarget(
                    slot=(pob := pob_slot(s.slot) or s.slot),
                    label=_label(pob),
                    unique_name=s.unique_name,
                    item_name=s.item_name,
                    priorities=tuple(p.text_raw for p in top_priorities(s)),
                    from_level=s.level_interval[0] if s.level_interval else None,
                )
                for s in b.slots
            ),
            skills=tuple(
                GuideSkill(
                    name=gem_name(k.id),
                    supports=tuple(gem_name(g) for g in k.supports),
                    from_level=k.level_interval[0] if k.level_interval else None,
                )
                for k in b.skills
            ),
            passives=len(b.passives),
        )

    def overlay_digest(self) -> OverlayDigest:
        """What the overlay shows (G5). Cheap enough for a 1 s tick: no engine, no file or
        network access, no writes. It takes the lock for a few dict walks, one SELECT on the
        captured gear and (cached) item parses; it shares `look_for` with `guide next`."""
        with self._lock:
            live, stats, card = self._live, self._stats, self._last_card
            gaps = {e: v for e, v in stats.res_missing.items() if v > 0} if stats else {}
            digest = OverlayDigest(
                level=live.level,
                act=live.act,
                zone=live.zone,
                deaths=live.deaths_session,
                res_gaps=gaps,
                res_capped=tuple(e for e in _ELEMENTS if e not in gaps) if stats else (),
                res_penalty=stats.res_penalty if stats else None,
                last_card_name=(card.item_name or card.item_base) if card else None,
                last_card_kind=card.verdict.kind if card and card.verdict else None,
                last_card_at=self._last_card_at if card else None,
            )
            found = self._current_family_stage(live)
            if found is None:
                return digest
            fam, cur = found
            nxt = self._next_stage(fam, cur)
            worn = self._worn_items()
            span = f"{cur.lvl_min}+" if cur.lvl_max >= MAX_LEVEL else f"{cur.lvl_min}–{cur.lvl_max}"
            return dataclasses.replace(
                digest,
                stage=cur.label,
                stage_levels=span,
                now=self._digest_now(cur, worn, live.level),
                next_stage=nxt.label if nxt else None,
                next_from_level=nxt.lvl_min if nxt else None,
                next=self._digest_next(cur, nxt, worn) if nxt else (),
            )

    @staticmethod
    def _wears_unique(worn: dict[str, str], guide_slot: Slot) -> bool:
        kind, name = slot_kind(guide_slot.slot), (guide_slot.unique_name or "").casefold()
        return any(
            slot_kind(POB_TO_BUILD.get(s, "")) == kind
            and (_item_name(raw) or "").casefold() == name
            for s, raw in worn.items()
        )

    def _digest_now(
        self, cur: Stage, worn: dict[str, str], level: int | None
    ) -> tuple[DigestLine, ...]:
        """What the stage asks for in each slot that the worn gear doesn't already give."""
        out: list[DigestLine] = []
        for gs in cur.build.slots:
            slot = pob_slot(gs.slot)
            if slot is None:
                continue
            if len(out) == _DIGEST_NOW:
                break
            if gs.level_interval and level is not None:
                if not gs.level_interval[0] <= level <= gs.level_interval[1]:
                    continue
            label = _label(slot)
            if gs.unique_name:
                if not self._wears_unique(worn, gs):
                    out.append(DigestLine("unique_now", f"Get {gs.unique_name} for {label}", "now"))
                continue
            item = _parsed(worn[slot]) if slot in worn else None
            if item is None:
                text = look_for(gs, label)
            elif item.unidentified or item.rarity.upper() == "UNIQUE":
                continue  # nothing readable to compare, or the player chose a unique here
            else:
                missing = check_priorities(gs, item)[1]
                text = f"{label}: " + "; ".join(missing) if missing else None
            if text:
                out.append(DigestLine("rare_mods", text, "rare"))
        return tuple(out)

    def _digest_next(self, cur: Stage, nxt: Stage, worn: dict[str, str]) -> tuple[DigestLine, ...]:
        """New uniques (that aren't worn) and new skills of the next stage."""
        out: list[DigestLine] = []
        listed = {
            (slot_kind(s.slot), s.unique_name.casefold()) for s in cur.build.slots if s.unique_name
        }
        for gs in nxt.build.slots:
            slot = pob_slot(gs.slot)
            if slot is None or not gs.unique_name:
                continue
            if (slot_kind(gs.slot), gs.unique_name.casefold()) in listed:
                continue  # the current stage already asks for it
            if not self._wears_unique(worn, gs):
                start = gs.level_interval[0] if gs.level_interval else nxt.lvl_min
                out.append(
                    DigestLine("unique_later", f"{gs.unique_name} in {_label(slot)}", f"Lv {start}")
                )
        have = {k.id for k in cur.build.skills}
        for k in nxt.build.skills:
            if k.id not in have:
                start = k.level_interval[0] if k.level_interval else nxt.lvl_min
                out.append(DigestLine("skill", f"Add {gem_name(k.id)}", f"Lv {start}"))
        return tuple(out[:_DIGEST_NEXT])

    def last_card(self) -> CardResult | None:
        with self._lock:
            return self._last_card

    def evaluate_item_text(self, text: str) -> CardResult:
        """The fast card (no engine): the guide rows of the decision table, else the rough
        verdict. Call check_item next for the PoB-checked card."""
        with self._lock:
            self._last_card = result = self._evaluate(text)
            self._last_card_at = datetime.now(UTC).isoformat(timespec="seconds")
            return result

    def check_item(self, text: str, result: CardResult) -> CardResult:
        """Upgrade a VERDICT card from `evaluate_item_text(text)` with PoB's numbers (verdict-
        engine §2). Blocking (loads the build into the engine on the first call and whenever the
        build, an override or the act changed): call it off the UI thread, as the card does for
        evaluate_item_text. It never holds the services lock while PoB works, so tick() and
        live_state() stay instant. Any engine or build problem gives the Rough verdict with a
        'PoB check unavailable: ...' warning, never an exception."""
        item = parse_item(text)
        if result.status is not CardStatus.VERDICT or not isinstance(item, ParsedItem):
            return result
        if item.unidentified:
            return result
        with self._lock:
            found = self._current_family_stage(self._live)
            if found is None:
                return result
            xml, unavailable, _code = self._build_for_engine()
            # Taken now so the final card names the item the numbers were computed against.
            worn = self._worn_items()
            snapshot = self._gear_ref(self._mine) if self._mine else None
        slots = candidate_slots(item.item_class) or result.candidate_slots[:1]
        delta: SlotDelta | None = None
        legacy = False
        if unavailable is None and not slots:
            unavailable = "this kind of item isn't compared in PoB yet."
        if unavailable is None:
            assert xml is not None
            try:
                delta, legacy = self._run_pob(xml, text, slots)
            except EngineError as e:
                unavailable = str(e)
            except (KeyError, TypeError, ValueError) as e:  # a reply we don't understand
                log.warning("unexpected PoB reply: %r", e)
                unavailable = "PoB gave an answer poe-coach can't read."
        engine_version = self._engine.status().active_version if delta is not None else None
        with self._lock:
            # Checked under the lock: close() takes it to shut the database, so it can't slip in
            # between this check and the writes below.
            if self._closed:  # close() ran during the check: the database is gone
                return result
            found = self._current_family_stage(self._live) or found
            verdict = self._judge(item, *found, delta, unavailable, legacy, worn, snapshot)
            if delta is not None:
                verdict = dataclasses.replace(verdict, engine_version=engine_version)
            card = dataclasses.replace(result, verdict=verdict)
            # The PoB numbers replace the fast card's row; a Rough fallback changes nothing stored.
            self._remember(text, item, verdict, update=delta is not None)
            if self._last_card is result:  # a newer copy may have replaced it meanwhile
                self._last_card = card
            return card

    def _build_for_engine(self) -> tuple[str | None, str | None, str | None]:
        """(xml for the engine, None, None) or (None, why not, a stable code to branch on: a
        ComposeError's own code, "no_build" or "bad_pob_code"). Call with the lock held."""
        try:
            xml = self.current_build_xml()
        except ComposeError as e:
            return None, str(e), e.code
        except (PobCodeError, ValueError) as e:
            return None, str(e), "bad_pob_code"
        if xml is None:
            return (
                None,
                "no gear synced yet. Import your character in Path of Building 2, "
                "or paste a PoB code (Settings → My build).",
                "no_build",
            )
        return xml, None, None

    def _engine_client(self, idle_timeout: float) -> EngineClient:
        """Call with _engine_lock held; `idle_timeout` was read before taking it, because the
        lock order is always _lock, then _engine_lock."""
        if self._closed:
            raise EngineError("PoB engine is closed")
        if self._client is None:
            if self._engine.status().state == "not_installed":
                raise EngineError("Path of Building isn't installed (Settings → Engine).")
            self._client = EngineClient.from_manager(self._engine, idle_timeout=idle_timeout)
            if self._closed:  # close() ran meanwhile and saw no client to stop
                self._client.close()
                raise EngineError("PoB engine is closed")
        return self._client

    def _run_pob(self, xml: str, text: str, slots: tuple[str, ...]) -> tuple[SlotDelta, bool]:
        """Load `xml` if it is not the loaded build, then compare `text` in `slots`; the best slot
        and whether the build is on the legacy tree. Raises EngineError."""
        fresh: dict[str, Any] | None = None
        idle = float(self.get_setting("engine.idle_timeout_s"))
        try:
            with self._engine_lock:
                client = self._engine_client(idle)
                stats, is_fresh = self._ensure_loaded(client, xml)
                fresh = stats if is_fresh else None
                picked = best(compare(client, text, slots))
                assert picked is not None  # slots is not empty
                assert self._loaded is not None
                return picked, self._loaded[1]
        finally:
            if fresh is not None:  # outside _engine_lock: _lock is never taken while it is held
                self._store_stats(xml, fresh)

    def _ensure_loaded(self, client: EngineClient, xml: str) -> tuple[dict[str, Any], bool]:
        """(stats of the loaded build, True if this call loaded it). Call with _engine_lock held."""
        key = hashlib.sha256(xml.encode("utf-8")).hexdigest()
        if self._loaded is not None and self._loaded[0] == key:
            return self._loaded_stats, False
        self._loaded = None
        stats = client.load(xml)
        self._loaded_stats = stats
        self._loaded = (key, bool(stats.get("legacy_tree")))
        return stats, True

    def _store_stats(self, xml: str, stats: dict[str, Any]) -> None:
        """Turn a load's raw stats into the G1 cache; the next tick() reports it."""
        status = self._engine.status()
        with self._lock:
            if self._closed:
                return
            try:
                build = read_pob_xml(xml)
                penalty = resistance_penalty(xml)
            except PobCodeError:
                return
            live = self._live
            res = {e: float(stats.get(f"{e.title()}Resist", 0)) for e in _ELEMENTS}
            missing = {e: float(stats.get(f"Missing{e.title()}Resist", 0)) for e in _ELEMENTS}
            self._stats = BuildStats(
                level=build.level or live.level,
                class_=build.class_name or live.class_,
                ascendancy=build.ascendancy or live.ascendancy,
                tree_version=build.tree_version,
                legacy_tree=bool(stats.get("legacy_tree")),
                life=int(stats.get("Life", 0)),
                es=int(stats.get("EnergyShield", 0)),
                mana=int(stats.get("Mana", 0)),
                spirit=int(stats.get("Spirit", 0)),
                ehp=float(stats.get("TotalEHP", 0)),
                dps=float(stats.get("dps", 0)),
                dps_label="DoT DPS" if stats.get("showAverage") else "DPS",
                str_=int(stats.get("Str", 0)),
                dex=int(stats.get("Dex", 0)),
                int_=int(stats.get("Int", 0)),
                res=res,
                res_missing={e: v for e, v in missing.items() if v > 0},
                # no config in the XML: PoB's own default, as the compose step assumes
                res_penalty=penalty if penalty is not None else penalty_for_act(None),
                engine_version=status.active_version,
                snapshot=self._gear_ref(self._mine) if self._mine else None,
                computed_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            self._stats_error = None
            self._stats_landed = True

    def build_stats(self) -> BuildStats | None:
        """The loaded build's numbers (G1); cache only, never blocks. None before the first
        result, and with no gear or no engine. The check_item loads fill it too."""
        with self._lock:
            return self._stats

    def build_stats_error(self) -> str | None:
        """Why the last `refresh_build_stats` could not compute (engine or compose error); None
        when it worked or there is simply nothing to compute from."""
        with self._lock:
            return self._stats_error

    def refresh_build_stats(self) -> bool:
        """Compute the numbers of the current build now. Blocking (loads the build into the
        engine when it isn't the loaded one): call it off the UI thread. True if the cache
        changed; the next tick() reports it too. Never raises for engine problems."""
        with self._lock:
            before = (self._stats, self._stats_error)
            xml, why, code = self._build_for_engine()
        if xml is None:
            with self._lock:
                self._stats, self._stats_error = None, (None if code == "no_build" else why)
                return self._note_stats(before)
        idle = float(self.get_setting("engine.idle_timeout_s"))
        try:
            with self._engine_lock:
                stats, is_fresh = self._ensure_loaded(self._engine_client(idle), xml)
            with self._lock:
                empty = self._stats is None
            if is_fresh or empty:
                self._store_stats(xml, stats)
        except EngineError as e:
            with self._lock:
                self._stats, self._stats_error = None, str(e)
        with self._lock:
            return self._note_stats(before)

    def _note_stats(self, before: tuple[BuildStats | None, str | None]) -> bool:
        changed = (self._stats, self._stats_error) != before
        self._stats_landed = self._stats_landed or changed
        return changed

    def eval_nodes(
        self,
        add: tuple[int, ...] = (),
        remove: tuple[int, ...] = (),
        attribute: tuple[int, str] | None = None,
    ) -> StatDelta:
        """What the current build would gain or lose with passive nodes added or removed
        (I9; the Tree tab's readout), without changing the tree. Blocking: off the UI thread.
        Loads the build first when needed. Raises EngineError (also for a build that can't be
        composed, with the reason as the message; `not_connected: <id>` for a bad path)."""
        with self._lock:
            xml, why, _code = self._build_for_engine()
        if xml is None:
            raise EngineError(why or "no build to preview")
        fresh: dict[str, Any] | None = None
        idle = float(self.get_setting("engine.idle_timeout_s"))
        try:
            with self._engine_lock:
                client = self._engine_client(idle)
                stats, is_fresh = self._ensure_loaded(client, xml)
                fresh = stats if is_fresh else None
                res = client.eval_nodes(add, remove, attribute)
        finally:
            if fresh is not None:
                self._store_stats(xml, fresh)
        return _stat_delta(res)

    def tree_layout(self) -> TreeLayout | None:
        """The passive tree's layout (I9) from the file written at engine install, or None
        when it isn't there or isn't readable ('engine needed'). Cheap: re-read only when the
        file changes."""
        path = layout_path(self._engine.root.parent / "data", "1_0")
        sig = _sig(path)
        with self._lock:
            if self._layout is not None and self._layout[0] == sig:
                return self._layout[1]
        if sig is None:
            return None
        try:
            layout = load_layout(path)
        except (OSError, ValueError) as e:
            log.warning("tree layout unreadable: %s", e)
            return None
        with self._lock:
            self._layout = (sig, layout)
        return layout

    def game_display_mode(self) -> str | None:
        """'fullscreen' | 'windowed_fullscreen' | 'windowed' from the PoE2 Config.ini (G7), or
        None when the file or the setting isn't there. Read-only; reads the file each call."""
        return read_display_mode(self._config_ini)

    def recent_cards(self, limit: int = 50) -> list[CardHistoryRow]:
        """The last `limit` checked items, newest first (G6). One row per evaluation; `at` is
        when the item was first seen."""
        with self._lock:
            rows = self._db.execute(
                "SELECT e.id, e.slot, e.method, e.dps_pct, e.ehp_pct, e.verdict, "
                "i.raw, i.parsed_json, i.ts FROM evaluations e JOIN items_seen i "
                "ON i.id = e.item_id ORDER BY e.id DESC LIMIT ?",
                (max(0, limit),),
            ).fetchall()
        out: list[CardHistoryRow] = []
        for r in rows:
            try:
                parsed = json.loads(r["parsed_json"] or "{}")
                kind, method = VerdictKind(r["verdict"]), Method(r["method"])
            except ValueError:  # a row from a newer or older version: skip, don't crash
                continue
            out.append(
                CardHistoryRow(
                    id=r["id"],
                    at=r["ts"],
                    item_name=parsed.get("name") or parsed.get("base") or "Unknown item",
                    kind=kind,
                    method=method,
                    item_text=r["raw"],
                    rarity=parsed.get("rarity"),
                    slot=r["slot"],
                    dps_pct=r["dps_pct"],
                    ehp_pct=r["ehp_pct"],
                )
            )
        return out

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._db.execute("SELECT json FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return json.loads(row["json"])
        return default if default is not None else copy.deepcopy(DEFAULT_SETTINGS.get(key))

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET json = excluded.json",
                (key, json.dumps(value)),
            )
            if key == "guide.stage_pin":
                self._live = self._compute_live()

    def engine_status(self) -> EngineStatus:
        """Fast, no network."""
        return self._engine.status()

    def install_engine(
        self,
        progress: Callable[[int, int], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> EngineStatus:
        """Download and activate the pinned engine. Blocking: call it off the UI thread."""
        before = self._engine.status().active_version
        status = self._engine.install(progress, cancel)
        if status.active_version != before:
            self._record_engine(status.active_version)
            self._write_tree_layout()
        return status

    def rollback_engine(self) -> EngineStatus:
        before = self._engine.status().active_version
        status = self._engine.rollback()
        if status.active_version != before:
            self._record_engine(status.active_version)
            self._write_tree_layout()
        return status

    def _write_tree_layout(self) -> None:
        """Last step of an install or rollback: (re)write the tree layout file if its stamp
        differs from the active engine's. Never raises; without it the Tree tab shows 'engine
        needed' and the next install retries. A short-lived worker (the live client, if any,
        points at the old engine folder) so no more than one worker runs at a time. It clears
        `_loaded`, so the first verdict after an install does a cold reload of the build."""
        status = self._engine.status()
        if status.active_version is None:
            return
        with self._engine_lock:
            old, self._client, self._loaded = self._client, None, None
            if old is not None:
                old.close()
            if self._closed:
                return
            client = None
            try:
                client = EngineClient.from_manager(self._engine)
                ensure_layout(client, self._engine.root.parent / "data", status.active_version)
            except (EngineError, OSError, ValueError) as e:
                log.warning("tree layout not written: %s", e)
            finally:
                if client is not None:
                    client.close()

    def legacy_tree_status(self) -> str:
        """'installed' | 'not_installed' | 'unavailable'. Fast, no network."""
        return self._engine.legacy_tree_status()

    def record_legacy_tree_consent(self) -> None:
        """Call when the user confirms the warning; install_legacy_tree refuses without it."""
        with self._lock:
            self._db.execute(
                "INSERT INTO consents (key, granted, updated_at) VALUES (?, 1, ?) "
                "ON CONFLICT(key) DO UPDATE SET granted = 1, updated_at = excluded.updated_at",
                (_LEGACY_CONSENT, datetime.now(UTC).isoformat(timespec="seconds")),
            )

    def install_legacy_tree(
        self,
        progress: Callable[[int, int], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> tuple[str, str | None]:
        """Blocking: call it off the UI thread. Returns (status, message); message is None on
        success or cancel, else plain words for the user. Never raises for expected failures."""
        with self._lock:
            row = self._db.execute(
                "SELECT granted FROM consents WHERE key = ?", (_LEGACY_CONSENT,)
            ).fetchone()
        if row is None or not row["granted"]:
            return self._engine.legacy_tree_status(), _LEGACY_MESSAGES["consent"]
        try:
            self._engine.install_legacy_tree(progress, cancel)
        except LegacyTreeCancelled:
            return self._engine.legacy_tree_status(), None
        except LegacyTreeError as e:
            log.warning("legacy tree install failed (%s): %s", e.kind, e)
            return self._engine.legacy_tree_status(), _legacy_message(e)
        return self._engine.legacy_tree_status(), None

    def remove_legacy_tree(self) -> tuple[str, str | None]:
        try:
            return self._engine.remove_legacy_tree(), None
        except LegacyTreeError as e:
            log.warning("legacy tree removal failed (%s): %s", e.kind, e)
            return self._engine.legacy_tree_status(), _legacy_message(e)

    def _record_engine(self, active: str | None) -> None:
        # The hashes are the current pin's. That is right for an install (only the pinned version
        # is ever installed); a rollback finds its row already written by the earlier install,
        # so the ON CONFLICT branch leaves those hashes alone.
        pin = self._engine.pin
        try:
            with self._lock:
                self._db.execute("UPDATE engine_installs SET active = 0")
                if active is None:
                    return
                self._db.execute(
                    "INSERT INTO engine_installs (version, path, sha256, runtime_sha256, "
                    "installed_at, active) VALUES (?, ?, ?, ?, ?, 1) ON CONFLICT(version) "
                    "DO UPDATE SET path = excluded.path, active = 1",
                    (
                        active,
                        str(self._engine.version_dir(active)),
                        pin.sha256,
                        pin.dll_sha256,
                        datetime.now(UTC).isoformat(timespec="seconds"),
                    ),
                )
        except sqlite3.ProgrammingError:
            pass  # an install finished after close() during quit: the disk state is what counts

    def close(self) -> None:
        self._closed = True
        client = self._client
        if client is not None:  # first, and without _lock: it unblocks a running PoB check
            client.close()
        with self._lock:
            self._db.close()

    # -- config and guides --------------------------------------------------------------

    def _refresh_config(self) -> None:
        sig = _sig(self._config_ini)
        if sig == self._config_sig:
            return
        self._config_sig = sig
        self._roster = read_active_builds(self._config_ini)
        if self._tailer:
            self._tailer.own_characters = self._own_names()

    def _own_names(self) -> set[str]:
        """Who the Tailer treats as the user's own: the roster, plus characters already stored
        (the roster can miss an alt). Empty with no roster: the Tailer then reports any
        character's level line, so a new character is never missed."""
        if not self._roster:
            return set()
        known = self._db.execute("SELECT name FROM characters WHERE own = 1")
        return {*self._roster, *(r["name"] for r in known)}

    def _refresh_guides(self) -> None:
        folder = self._buildplanner
        try:
            files = sorted(folder.glob("*.build")) if folder else []
        except OSError:
            files = []
        sig = tuple((p.name, *(_sig(p) or ())) for p in files)
        if sig == self._guide_sig:
            return
        self._guide_sig = sig
        builds, _errors = scan_folder(folder) if folder else ([], [])
        self._families = group_families(builds)
        self._store_guides()

    def _store_guides(self) -> None:
        # Rewriting regenerates guide_stages ids, which other running Services (the app while
        # the CLI starts) hold as cache keys; so rewrite only when the guide content changed.
        sig = hashlib.sha256(
            json.dumps(
                sorted(
                    (f.key, str(s.build.path), s.build.sha256)
                    for f in self._families
                    for s in f.stages
                )
            ).encode()
        ).hexdigest()
        c = self._db
        c.execute(
            "BEGIN IMMEDIATE"
        )  # the check and the rewrite must not interleave with another process
        try:
            row = c.execute("SELECT json FROM settings WHERE key = ?", (_GUIDE_SIG_KEY,)).fetchone()
            if row is not None and json.loads(row["json"]) == sig:
                self._stage_ids = {
                    r["path"]: r["id"]
                    for r in c.execute(
                        "SELECT s.id, g.path FROM guide_stages s JOIN guides g ON g.id = s.guide_id"
                    )
                }
                c.execute("COMMIT")
                return
            self._stage_ids = {}
            c.execute("DELETE FROM guides")  # stages, slots and priorities cascade
            for fam in self._families:
                for st in fam.stages:
                    b = st.build
                    gid = c.execute(
                        "INSERT INTO guides (family, path, sha256, author, link) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (fam.key, str(b.path), b.sha256, b.author, b.link),
                    ).lastrowid
                    sid = c.execute(
                        "INSERT INTO guide_stages "
                        "(guide_id, ordinal, label, act_from, act_to, lvl_min, lvl_max) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (gid, st.ordinal, st.label, st.act_from, st.act_to, st.lvl_min, st.lvl_max),
                    ).lastrowid
                    self._stage_ids[str(b.path)] = sid
                    self._store_slots(sid, st)
            c.execute(
                "INSERT INTO settings (key, json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET json = excluded.json",
                (_GUIDE_SIG_KEY, json.dumps(sig)),
            )
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    def _store_slots(self, stage_row: int, stage: Stage) -> None:
        for slot in stage.build.slots:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO stage_slots (stage_id, slot) VALUES (?, ?)",
                (stage_row, slot.slot),
            )
            if not cur.rowcount:
                continue
            for line in slot.priorities:
                keys = priority_stat_keys(line.text_raw)
                self._db.execute(
                    "INSERT OR IGNORE INTO stage_slot_priorities "
                    "(stage_slot_id, slot, rank, text_raw, stat_key, weight) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        cur.lastrowid,
                        slot.slot,
                        line.rank,
                        line.text_raw,
                        keys[0] if keys else None,
                        1 / max(line.rank, 1),
                    ),
                )

    def _current_stage(self, live: LiveState) -> Stage | None:
        found = self._current_family_stage(live)
        return found[1] if found else None

    def _current_family_stage(self, live: LiveState) -> tuple[Family, Stage] | None:
        path = self._roster.get(live.character or "")
        files = []
        if path is not None:
            for fam in self._families:
                if any(_same_file(s.build.path, path) for s in fam.stages):
                    files = [s.build for s in fam.stages]
                    break
        # A .build guide wins; a pasted one fills in when there is none, or when it is pinned.
        pinned, pin = self._guide_pins()
        fam = choose_guide(files, self._pasted_guide, pinned)
        if fam is None:
            return None
        stage = pick_stage(fam, live.act, live.level, pin)
        return (fam, stage) if stage else None

    def _guide_pins(self) -> tuple[bool, int | str | None]:
        """`guide.pinned` (is it True) and `guide.stage_pin`, read with one SELECT: this runs on
        every overlay tick."""
        keys = ("guide.pinned", "guide.stage_pin")
        with self._lock:
            rows = self._db.execute(
                "SELECT key, json FROM settings WHERE key IN (?, ?)", keys
            ).fetchall()
        stored = {r["key"]: json.loads(r["json"]) for r in rows}
        pinned, pin = (stored.get(k, DEFAULT_SETTINGS.get(k)) for k in keys)
        return pinned is True, _clean_pin(pin)

    # -- Client.txt ---------------------------------------------------------------------

    def _make_tailer(self, log: Path) -> Tailer:
        cursor = self.get_setting(_CURSOR_KEY) or {}
        sig = _sig(log)
        offset = max(int(cursor.get("offset", 0)), (sig[1] if sig else 0) - BACKFILL_BYTES, 0)
        return Tailer(log, offset, self._own_names(), cursor.get("file_gen"))

    def _poll(self, session: bool) -> None:
        t = self._tailer
        if t is None:
            return
        events = t.poll()
        if t.offset != self._cursor.get("offset") and (client := self._client) is not None:
            client.touch()  # any new Client.txt bytes keep a running engine alive
        gen = t.file_gen or ""
        for ev, offset in zip(events, t.event_offsets, strict=True):
            rec = _event_record(ev)
            if rec is None:
                continue
            kind, payload = rec
            if kind == "own_chat" and payload["character"] == self._signal_char:
                continue  # chat is thousands of lines; only a change of character is a signal
            if self._store_event(ev.ts, kind, payload, gen, offset):
                self._apply(kind, payload, session)
                if kind in _SIGNAL_KINDS:
                    self._signal_char = payload.get("character")
        cursor = {"offset": t.offset, "file_gen": t.file_gen}
        if cursor != self._cursor:
            self._cursor = cursor
            self.set_setting(_CURSOR_KEY, cursor)

    def _store_event(
        self, ts: datetime, kind: str, payload: dict[str, Any], gen: str, offset: int
    ) -> bool:
        """INSERT OR IGNORE; True if the event was new."""
        name = payload.get("character")
        char_id = None
        if name:
            if kind == "level":
                # Own only when a roster filtered the Tailer; without one a party member passes.
                self._db.execute(
                    "INSERT INTO characters (name, class, ascendancy, level, last_seen, own) "
                    "VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET own = MAX(own, excluded.own), "
                    "class = excluded.class, "
                    "ascendancy = COALESCE(excluded.ascendancy, ascendancy), "
                    "level = MAX(COALESCE(level, 0), excluded.level), "
                    "last_seen = excluded.last_seen",
                    (
                        name,
                        payload["class"],
                        payload.get("ascendancy"),
                        payload["level"],
                        ts.isoformat(),
                        1 if self._roster else 0,
                    ),
                )
            row = self._db.execute("SELECT id FROM characters WHERE name = ?", (name,)).fetchone()
            char_id = row["id"] if row else None
            if kind == "level" and self._started and name in self._roster:
                self._rekey_once(name)
        cur = self._db.execute(
            "INSERT OR IGNORE INTO log_events "
            "(ts, character_id, kind, payload, source, file_gen, file_offset) "
            "VALUES (?, ?, ?, ?, 'Client.txt', ?, ?)",
            (ts.isoformat(), char_id, kind, json.dumps(payload, sort_keys=True), gen, offset),
        )
        return cur.rowcount == 1

    def _rekey_once(self, name: str) -> None:
        """At most once per session: startup (active character in the roster) or the first
        roster level line after it, so later level lines never move the gear again."""
        if self._gear_rekeyed:
            return
        self._gear_rekeyed = True
        row = self._db.execute("SELECT id FROM characters WHERE name = ?", (name,)).fetchone()
        if row is not None:
            self._rekey_captured_gear(row["id"])

    def _rekey_captured_gear(self, char_id: int) -> None:
        """Gear captured before the log named the character sits under 'My character': move it
        to the real one (its own rows win a slot clash) and drop the placeholder once nothing
        else uses it. Only called for the user's own characters, never a party member."""
        db = self._db
        mine = db.execute("SELECT id FROM characters WHERE name = ?", (_MY_CHARACTER,)).fetchone()
        if mine is None or mine["id"] == char_id:
            return
        db.execute("BEGIN IMMEDIATE")
        try:
            db.execute(
                "UPDATE OR IGNORE captured_gear SET character_id = ? WHERE character_id = ?",
                (char_id, mine["id"]),
            )
            db.execute("DELETE FROM captured_gear WHERE character_id = ?", (mine["id"],))
            # Quest answers follow: the real character's user row wins a clash, but the
            # user's placeholder answer beats the real character's auto row.
            db.execute(
                "DELETE FROM quest_choices WHERE character_id = ? AND source = 'auto' "
                "AND quest_key IN (SELECT quest_key FROM quest_choices "
                "WHERE character_id = ? AND source = 'user')",
                (char_id, mine["id"]),
            )
            db.execute(
                "UPDATE OR IGNORE quest_choices SET character_id = ? WHERE character_id = ?",
                (char_id, mine["id"]),
            )
            db.execute("DELETE FROM quest_choices WHERE character_id = ?", (mine["id"],))
            used = " OR ".join(
                f"EXISTS (SELECT 1 FROM {t} WHERE character_id = c.id)"
                for t in (
                    "snapshots",
                    "log_events",
                    "tree_revisions",
                    "quest_choices",
                    "calibrations",
                )
            )
            db.execute(
                f"DELETE FROM characters AS c WHERE c.id = ? AND NOT ({used})", (mine["id"],)
            )
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    def _last_signal_char(self) -> str | None:
        row = self._db.execute(
            "SELECT kind, payload FROM log_events WHERE kind IN "
            "('level', 'death', 'own_chat', 'log_opened') ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None or row["kind"] == "log_opened":
            return None
        return json.loads(row["payload"]).get("character")

    def _fold_stored_events(self) -> None:
        marks = ",".join("?" * len(_REPLAY_KINDS))
        rows = self._db.execute(
            f"SELECT kind, payload FROM log_events WHERE kind IN ('zone', {marks}) ORDER BY ts, id",
            _REPLAY_KINDS,
        ).fetchall()
        own = self._own_names()
        for row in rows:
            payload = json.loads(row["payload"])
            # Lines stored before a roster existed may be a party member's: they must not
            # move the current character.
            if own and payload.get("character") not in (None, *own):
                continue
            self._apply(row["kind"], payload, session=False)
            if row["kind"] in _REPLAY_KINDS:
                self._replay.feed(row["kind"], payload)

    def _apply(self, kind: str, p: dict[str, Any], session: bool) -> None:
        s = self._char
        if session and kind in _REPLAY_KINDS:  # live events; start-up folds from the database
            self._replay.feed(kind, p)
        if kind == "level":
            # LiveState.class_ keeps showing the ascendancy once ascended, as before.
            s.update(character=p["character"], cls=p.get("ascendancy") or p["class"])
            s.update(level=p["level"], ascendancy=p.get("ascendancy"))
        elif kind == "zone":
            s["zone"] = p["zone_name"]
            if p["act"] is not None:
                s["act"] = p["act"]
            elif p["kind"] != "hideout":  # a hideout trip keeps the act you were in
                s["act"] = None
        elif kind == "death" and session:
            self._deaths += 1

    def _compute_live(self) -> LiveState:
        s = self._char
        base = LiveState(
            character=s.get("character"),
            class_=s.get("cls"),
            ascendancy=s.get("ascendancy"),
            level=s.get("level"),
            act=s.get("act"),
            zone=s.get("zone"),
            deaths_session=self._deaths,
            gear=self._gear_ref(self._mine) if self._mine else None,
            engine=EngineState(
                version=None, status=EngineLiveStatus.OFF
            ),  # no PoB engine in Phase 1
        )
        stage = self._current_stage(base)
        if stage is None:
            return base
        return dataclasses.replace(
            base, stage_id=self._stage_ids.get(str(stage.build.path)), stage_label=stage.label
        )

    # -- my build (PoB2 saves, pasted code, Ctrl+C overrides) -----------------------------

    def sync_my_build(self) -> str:
        """Re-read the followed save now. 'updated' | 'unchanged' | 'none' (no readable save)."""
        with self._lock:
            return self._refresh_my_build(force=True)

    def paste_pob_code(self, text: str, role: str = "mine") -> SnapshotRef:
        """Store a pasted PoB code (or XML) as My build, or as the guide (role 'guide': its item
        sets become the stages). Raises PobCodeError (str(e) is for the user) for links, PoE1
        builds and anything that isn't a PoB2 code."""
        if role not in ("mine", "guide"):
            raise ValueError(f"Unknown role: {role}")
        gear = PobCodeSource(text).fetch()
        if gear is None:
            raise PobCodeError("Paste a PoB code first.")
        if role == "guide":
            family = pob_guide_family(gear.xml)
            if family is None:
                raise PobCodeError("That PoB build has no item sets to use as a guide.")
            with self._lock:
                return self._store_guide(gear, family)
        with self._lock:
            self._store_mine(gear, "code", None, None)
            assert self._mine is not None
            return self._gear_ref(self._mine)

    def _store_guide(self, gear: GearXml, family: Family) -> SnapshotRef:
        build = read_pob_xml(gear.xml)
        row = self._db.execute(
            "SELECT id, taken_at FROM snapshots WHERE role = 'guide' AND sha256 = ?",
            (gear.sha256,),
        ).fetchone()
        taken = row["taken_at"] if row else datetime.now(UTC).isoformat(timespec="seconds")
        if row is None:
            sid = self._db.execute(
                "INSERT INTO snapshots (source, taken_at, xml, role, sha256, build_name, level, "
                "tree_version) VALUES ('code', ?, ?, 'guide', ?, ?, ?, ?)",
                (taken, gear.xml, gear.sha256, "Pasted guide", build.level, build.tree_version),
            ).lastrowid
        else:
            sid = row["id"]
        self.set_setting("guide.pob_snapshot_id", sid)
        self._pasted_guide = family
        self._live = self._compute_live()
        return SnapshotRef(source="code", name="Pasted guide", taken_at=taken, level_at=build.level)

    def _load_pasted_guide(self) -> None:
        sid = self.get_setting("guide.pob_snapshot_id")
        row = (
            self._db.execute(
                "SELECT xml FROM snapshots WHERE id = ? AND role = 'guide'", (sid,)
            ).fetchone()
            if sid is not None
            else None
        )
        try:
            self._pasted_guide = pob_guide_family(row["xml"]) if row and row["xml"] else None
        except PobCodeError:
            self._pasted_guide = None

    def mark_equipped(self, slot: str, item_text: str) -> None:
        """Record that `item_text` is worn in PoB slot `slot`. Needs no PoB build."""
        if slot not in POB_GEAR_SLOTS:
            raise ValueError(f"Unknown PoB slot: {slot}")
        with self._lock:
            self._set_captured(slot, item_text)

    def confirm_worn_replacement(self, slot: str, item_text: str) -> None:
        """The user said yes to a CardResult.worn_conflict: `item_text` replaces what `slot` has."""
        self.mark_equipped(slot, item_text)

    # -- worn-gear capture (Ctrl+C into captured_gear; plan §2) --------------------------

    def capture_plan(self) -> tuple[CaptureSlot, ...]:
        with self._lock:
            return self._plan()

    def capture_begin(self) -> CaptureSlot | None:
        """Turn capture mode on and name the first slot still needed."""
        with self._lock:
            self._capture_skipped.clear()
            self.set_setting("capture.active", True)
            return self._next_needed()

    def capture_end(self) -> None:
        self.set_setting("capture.active", False)

    def capture_skip(self, slot: str) -> CaptureSlot | None:
        _check_capture_slot(slot)
        with self._lock:
            self._capture_skipped.add(slot)
            return self._next_needed()

    def clear_captured(self, slot: str) -> None:
        _check_capture_slot(slot)
        with self._lock:
            cid = self._character_id(create=False)
            if cid is not None:
                self._db.execute(
                    "DELETE FROM captured_gear WHERE character_id = ? AND slot = ?", (cid, slot)
                )
            self._capture_skipped.discard(slot)

    def capture_item(self, text: str, slot: str | None = None) -> CaptureResult:
        """Store a copied item as worn. `slot` None = the first slot still needed. Never raises
        for bad text: the reason_code says what to tell the user."""
        if slot is not None:
            _check_capture_slot(slot)
        item = parse_item(text)
        with self._lock:
            if not isinstance(item, ParsedItem):
                return self._refuse("not_item", "That isn't an item. Copy it in game with Ctrl+C.")
            item_class = (item.item_class or "").lower()
            if item.rarity.lower() == "gem" or "gem" in item_class:
                # A Ctrl+C on a socketed support copies its parent skill: never ask to unsocket.
                return self._refuse(
                    "gem_later",
                    "Gems aren't captured yet. Your skills come from your PoB code or guide.",
                )
            if item_class.startswith("jewel"):
                return self._capture_jewel(text, slot)
            cands = tuple(
                s
                for b in ITEM_SLOT_BUILD_IDS.get(item.slot or "", ())
                if (s := pob_slot(b)) is not None
            )
            if not cands:
                return self._refuse("not_gear", "That doesn't go in a worn slot.")
            worn = self._worn_items()
            wanted = slot or (n.slot if (n := self._next_needed()) else None)
            if wanted is not None and wanted not in cands:
                return self._refuse(
                    "wrong_slot",
                    f"That's {_NOUN[item.slot or '']}. Copy your {_label(wanted)}.",
                    wanted,
                )
            target = wanted or next((s for s in cands if s not in worn), cands[0])
            if item.slot == "ring":
                twin = match_worn(text, worn)
                if twin.kind == "exact" and twin.slot not in (None, target):
                    return self._refuse(
                        "duplicate", f"Already have that ring as {twin.slot}.", target
                    )
            self._set_captured(target, text)
            return self._captured_result(target, f"Captured your {_label(target)}.")

    def _capture_jewel(self, text: str, slot: str | None) -> CaptureResult:
        if slot is not None and not slot.startswith("Jewel:"):
            return self._refuse("wrong_slot", f"That's a jewel. Copy your {_label(slot)}.", slot)
        if slot is None:
            free = self._free_jewel_sockets()
            if len(free) == 1:
                slot = f"Jewel:{free[0]}"
            else:
                used = set(self._captured(all_slots=True))
                n = next(i for i in range(1, 1000) if f"Jewel:{i}" not in used)
                self._set_captured(f"Jewel:{n}", text)
                return self._captured_result(
                    f"Jewel:{n}", "Pick its socket in the tree.", "jewel_unassigned"
                )
        self._set_captured(slot, text)
        return self._captured_result(slot, "Captured your jewel.", "jewel_assigned")

    def _free_jewel_sockets(self) -> list[int]:
        """Allocated jewel sockets with no jewel captured for them yet, in id order."""
        layout = self.tree_layout()
        if layout is None:
            return []
        with self._lock:
            allocated = self._allocated_nodes(layout)[0]
            taken = {
                int(s.split(":", 1)[1])
                for s in self._captured(all_slots=True)
                if s.startswith("Jewel:") and s.split(":", 1)[1].isdigit()
            }
        return [i for i in layout.socket_ids if i in allocated and i not in taken]

    def _log_tree(self, layout: TreeLayout) -> ReplayedTree | None:
        """The current character's tree as the Client.txt replay sees it."""
        name = self._char.get("character")
        if not name:
            return None
        if self._sids is None or self._sids[0] is not layout:
            self._sids = (layout, sid_index(layout))
        return self._replay.resolve(name, layout, self._sids[1])

    def _allocated_nodes(
        self, layout: TreeLayout
    ) -> tuple[frozenset[int], SpecData | None, ReplayedTree | None]:
        """(allocated node ids, my PoB build's tree if any, the log replay if any): the PoB
        tree with the log's allocations on top. A refund in the log never removes a PoB node
        (the log is a hint; I11 takes over with stored revisions). Call under `_lock`."""
        xml = self._mine_xml()
        try:
            spec = read_spec(xml) if xml else None
        except PobCodeError:
            spec = None
        replayed = self._log_tree(layout)
        nodes = set(spec.nodes) if spec else set()
        if replayed:
            nodes.update(replayed.nodes)
        return frozenset(nodes & layout.nodes.keys()), spec, replayed

    def _tree_context(self) -> dict[str, Any]:
        """The tree facts calibration can use, as `calibrate.Context` fields. Attribute nodes
        whose choice isn't known are counted whenever a tree exists. The budget figures come
        only from a log-only tree: with a PoB build as the base, the log's points and its
        allocations cover different spans, so they would mislead. Call under `_lock`."""
        layout = self.tree_layout()
        if layout is None:
            return {}
        nodes, spec, replayed = self._allocated_nodes(layout)
        chosen = {n for ns in (spec.attributes.values() if spec else ()) for n in ns}
        # The engine computes from the PoB XML only, so with a spec, log-only nodes don't count.
        counted = nodes & set(spec.nodes) if spec else nodes
        ctx: dict[str, Any] = {
            "unknown_attributes": sum(
                1 for i in counted if layout.nodes[i].get("attr") and i not in chosen
            )
        }
        # Unreachable in production until the tree editor (I11) supplies a tree without PoB:
        # calibrate stops on 'incomplete' without a PoB snapshot.
        if spec is None and replayed is not None and replayed.budget.points_total is not None:
            ctx.update(
                unspent=replayed.budget.unspent,
                over_budget=replayed.budget.over_budget,
                unknown_weapon_sets=len(replayed.pool_nodes),
            )
        return ctx

    def _refuse(self, code: str, message: str, slot: str | None = None) -> CaptureResult:
        return CaptureResult(
            ok=False, slot=slot, reason_code=code, message=message, next=self._next_needed()
        )

    def _captured_result(self, slot: str, message: str, code: str = "captured") -> CaptureResult:
        return CaptureResult(
            ok=True, slot=slot, reason_code=code, message=message, next=self._next_needed()
        )

    def _plan(self) -> tuple[CaptureSlot, ...]:
        captured = self._captured(all_slots=True)
        pob = self._pob_slots()
        rows: list[CaptureSlot] = []
        for slot in _CAPTURE_ORDER:
            if slot in captured:
                state, raw = "captured", captured[slot]
            elif slot in pob:
                state, raw = "from_pob", pob[slot]
            else:
                state, raw = ("skipped" if slot in self._capture_skipped else "needed"), None
            rows.append(CaptureSlot(slot, _label(slot), state, _item_name(raw) if raw else None))
        jewels = sorted((s for s in captured if s.startswith("Jewel:")), key=_jewel_no)
        rows += [CaptureSlot(s, "Jewel", "captured", _item_name(captured[s])) for s in jewels]
        return tuple(rows)

    def _next_needed(self) -> CaptureSlot | None:
        return next((p for p in self._plan() if p.state == "needed"), None)

    def _character_id(self, create: bool) -> int | None:
        """The character the capture belongs to: the one in the log, else one row named
        'My character' (re-keyed when a level line names the real one)."""
        # No roster: gear is global, and a level line may be a party member's. The same holds
        # for a logged name the roster doesn't list.
        c = self._char.get("character")
        name = c if c in self._roster else _MY_CHARACTER
        sql = "SELECT id FROM characters WHERE name = ?"
        row = self._db.execute(sql, (name,)).fetchone()
        if row is None and create:
            self._db.execute("INSERT OR IGNORE INTO characters (name) VALUES (?)", (name,))
            row = self._db.execute(sql, (name,)).fetchone()
        return row["id"] if row else None

    def _captured(self, all_slots: bool = False) -> dict[str, str]:
        """slot -> raw text of this character's captured gear (jewels only if `all_slots`)."""
        cid = self._character_id(create=False)
        if cid is None:
            return {}
        rows = self._db.execute(
            "SELECT slot, raw FROM captured_gear WHERE character_id = ?", (cid,)
        )
        return {r["slot"]: r["raw"] for r in rows if all_slots or r["slot"] in POB_GEAR_SLOTS}

    def _captured_rows(self) -> dict[str, tuple[str, str]]:
        """slot -> (raw text, captured at) of this character's worn-slot captures."""
        cid = self._character_id(create=False)
        if cid is None:
            return {}
        rows = self._db.execute(
            "SELECT slot, raw, ts FROM captured_gear WHERE character_id = ?", (cid,)
        )
        return {r["slot"]: (r["raw"], r["ts"]) for r in rows if r["slot"] in POB_GEAR_SLOTS}

    def list_my_build_saves(self) -> list[Path]:
        """The saves the picker offers, newest first."""
        with self._lock:
            folder = self._pob_folder()
        return list_saves(folder) if folder is not None else []

    def my_build_folder(self) -> Path | None:
        """The PoB2 Builds folder Sync reads, or None if none exists."""
        with self._lock:
            return self._pob_folder()

    def current_build_xml(self) -> str | None:
        """The XML the engine loads (step 2.9), or None: my build's snapshot with the captured
        gear on top, all 17 quest inputs written (this character's choices, else the
        snapshot's own, else PoB's defaults) and the resistance penalty for the current act.
        With no snapshot it composes from the captured gear alone; until a tree exists (I10)
        that raises ComposeError("incomplete"). None = nothing to compose from.
        Raises ComposeError (a ValueError) when that composition is invalid."""
        with self._lock:
            captured = self._captured()
            row = None
            if self._mine is not None:
                row = self._db.execute(
                    "SELECT xml, character_id FROM snapshots WHERE id = ?", (self._mine["id"],)
                ).fetchone()
            if row is None and not captured:
                return None
            cid = self._quest_character()
            quests = self._quest_inputs(cid, row["xml"] if row else None)
            act = self._live.act
            level = self._live.level
        return compose_xml(
            base_xml=row["xml"] if row else None,
            level=None if row else level,
            items=captured,
            quests=quests,
            resistance_penalty=penalty_for_act(act),
        )

    def _quest_inputs(
        self, character_id: int | None, base_xml: str | None = None
    ) -> dict[str, object]:
        """The stored quest choices as composer inputs: a stat quest 'done'/'not_done' -> bool,
        a list quest -> its option text. Keys the data no longer has and values that are not
        valid for the quest are skipped (the composer then keeps the snapshot's own value)."""
        if character_id is None:
            return {}
        self._autofill_quests(character_id, base_xml)  # a write inside a read path, on purpose
        explicit = quest_inputs(base_xml) if base_xml else {}
        known = quest_inputs_by_key()
        out: dict[str, object] = {}
        for r in self._db.execute(
            "SELECT quest_key, value, source FROM quest_choices WHERE character_id = ?",
            (character_id,),
        ):
            q = known.get(r["quest_key"])
            if q is None or (r["source"] == "auto" and q.key in explicit):
                continue
            if q.kind == "stat":
                if r["value"] in (quests_mod.DONE, quests_mod.NOT_DONE):
                    out[q.key] = r["value"] == quests_mod.DONE
            elif r["value"] == quests_mod.NO_CHOICE or r["value"] in q.options:
                out[q.key] = r["value"]
        return out

    def _autofill_quests(self, character_id: int, base_xml: str | None) -> None:
        """Stat quests of the acts finished (the log's act) become `auto`/done unless the user
        or this character's own PoB build already says something: a pasted build's explicit
        quest config is never overridden. Choices are never filled."""
        explicit = quest_inputs(base_xml) if base_xml else {}
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        for key in quests_mod.auto_done(self._live.act):
            if key not in explicit:
                self._db.execute(
                    "INSERT OR IGNORE INTO quest_choices "
                    "(character_id, quest_key, value, source, updated_at) "
                    "VALUES (?, ?, ?, 'auto', ?)",
                    (character_id, key, quests_mod.DONE, stamp),
                )

    def quest_rewards(self) -> tuple[QuestRow, ...]:
        """All 29 quest rows in the engine's order. `value` is what the build uses: this
        character's stored choice, else the snapshot's own config (source `pob`), else PoB's
        default (stat done, list nothing; source `auto`, `reached` says whether the log has
        reached the act). Point quests are `done` once their act is past and cannot be set."""
        with self._lock:
            base = self._mine_xml()
            cid = self._quest_character()
            if cid is not None:
                self._autofill_quests(cid, base)
            stored = {
                r["quest_key"]: (r["value"], r["source"])
                for r in self._db.execute(
                    "SELECT quest_key, value, source FROM quest_choices WHERE character_id = ?",
                    (cid,),
                )
            }
            pob = quest_inputs(base) if base else {}
            act = self._live.act
        rows = []
        for q in quests_mod.quests():
            value, source = quests_mod.NOT_DONE, "auto"
            if q.kind == "points":
                value = quests_mod.DONE if q.act < (act or 0) else quests_mod.NOT_DONE
            elif (
                q.key in stored
                and self._valid_stored(q, stored[q.key][0])
                and not (stored[q.key][1] == "auto" and q.key in pob)
            ):
                value, source = stored[q.key]
            elif q.key in pob:
                raw = pob[q.key]
                source = "pob"
                value = (
                    (quests_mod.DONE if raw else quests_mod.NOT_DONE)
                    if q.kind == "stat"
                    else (str(raw) or quests_mod.NO_CHOICE)
                )
            else:
                value = quests_mod.DONE if q.kind == "stat" else quests_mod.NO_CHOICE
            rows.append(
                QuestRow(
                    key=q.key,
                    act=q.act,
                    area=q.area,
                    label=q.label,
                    kind=q.kind,
                    value=value,
                    options=q.options,
                    source=source,
                    reached=quests_mod.reached(q, act),
                    points=q.points,
                )
            )
        return tuple(rows)

    @staticmethod
    def _valid_stored(q: quests_mod.Quest, value: str) -> bool:
        try:
            quests_mod.validate(q.key, value)
        except quests_mod.QuestError:
            return False
        return True

    def set_quest(self, key: str, value: str) -> None:
        """Store the user's answer for one quest (value: done | not_done | an option text).
        Raises QuestError (a ValueError) with code unknown_quest, no_config_input or
        bad_quest_value."""
        quests_mod.validate(key, value)
        with self._lock:
            cid = self._quest_character(create=True)
            self._db.execute(
                "INSERT INTO quest_choices (character_id, quest_key, value, source, updated_at) "
                "VALUES (?, ?, ?, 'user', ?) ON CONFLICT(character_id, quest_key) DO UPDATE SET "
                "value = excluded.value, source = 'user', updated_at = excluded.updated_at",
                (cid, key, value, datetime.now(UTC).isoformat(timespec="seconds")),
            )
        self._live = self._compute_live()

    # -- calibration (I6) ---------------------------------------------------------------

    def calibration_fields(self) -> tuple[str, ...]:
        return calibrate_mod.FIELDS

    def calibrate(self, readings: dict[str, float]) -> CalibrationResult:
        """Compare numbers read off the game's character panel (the user types them in; keys
        from `calibration_fields()`) with the app's, and name the likely causes. Blocking: it
        loads the build when it isn't the loaded one, so call it off the UI thread. The result
        is stored for `last_calibration`. Raises ValueError for a bad reading and EngineError
        when the app has no numbers to compare (no build, or no engine)."""
        clean = calibrate_mod.clean_readings(readings)
        self.refresh_build_stats()  # takes the engine lock itself: never call under _lock
        with self._lock:
            stats = self._stats
            if stats is None:
                raise EngineError(self._stats_error or "The app has no numbers to compare yet.")
            app = {
                "life": stats.life,
                "es": stats.es,
                "mana": stats.mana,
                "spirit": stats.spirit,
                "str": stats.str_,
                "dex": stats.dex,
                "int": stats.int_,
                **stats.res,
            }
            # unknown_attributes and the budget come from the tree (log replay and my PoB build).
            ctx = calibrate_mod.Context(
                quests=self.quest_rewards(),
                unknown_slots=tuple(
                    (p.slot, p.label)
                    for p in self._plan()
                    if p.state in ("needed", "skipped") and _WEAPON_SET.get(p.slot, 1) == 1
                ),
                **self._tree_context(),
            )
            result = calibrate_mod.calibrate(clean, app, ctx)
            try:
                xml = self.current_build_xml() or ""
            except (ComposeError, PobCodeError, ValueError):
                xml = ""
            cid = self._character_id(create=True)
            self._db.execute(
                "INSERT INTO calibrations (character_id, ts, level, readings, computed, "
                "build_sha, result) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    cid,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    self._live.level,
                    json.dumps(clean),
                    json.dumps(app),
                    hashlib.sha256(xml.encode("utf-8")).hexdigest(),
                    result.to_json(),
                ),
            )
            return result

    def last_calibration(self) -> CalibrationResult | None:
        """The newest stored result for this character, or None."""
        with self._lock:
            cid = self._character_id(create=False)
            row = (
                self._db.execute(
                    "SELECT result FROM calibrations WHERE character_id = ? "
                    "AND result IS NOT NULL ORDER BY id DESC LIMIT 1",
                    (cid,),
                ).fetchone()
                if cid is not None
                else None
            )
        return CalibrationResult.from_json(row["result"]) if row else None

    def calibration_due(self) -> bool:
        """Should the app offer a calibration now? A pure read, safe to ask again and again:
        True once numbers exist and it was never offered (and not already calibrated clean);
        after that only in a later session and only when the last result had a cause. It stays
        True until the caller that actually showed the offer calls `mark_calibration_nudged()`."""
        last = self.last_calibration()
        with self._lock:
            if self._stats is None:
                return False
            nudged = self.get_setting("calibration.nudged_session")
            if nudged == self._session:
                return False
            if nudged is None:
                return last is None or bool(last.causes)
            return bool(last and last.causes)

    def mark_calibration_nudged(self) -> None:
        """Record that this session was offered a calibration: `calibration_due()` is False
        for the rest of it."""
        with self._lock:
            self.set_setting("calibration.nudged_session", self._session)

    def _mine_xml(self) -> str | None:
        if self._mine is None:
            return None
        row = self._db.execute(
            "SELECT xml FROM snapshots WHERE id = ?", (self._mine["id"],)
        ).fetchone()
        return row["xml"] if row else None

    def _quest_character(self, create: bool = False) -> int | None:
        """The character whose quests these are: my build's, else the logged one."""
        if self._mine is not None:
            row = self._db.execute(
                "SELECT character_id FROM snapshots WHERE id = ?", (self._mine["id"],)
            ).fetchone()
            if row and row["character_id"] is not None:
                return row["character_id"]
        return self._character_id(create=create)

    def _pob_folder(self) -> Path | None:
        folder = self.get_setting("mybuild.folder")
        return pob2_builds_dir(Path(folder) if folder else self._pob_builds)

    def _refresh_my_build(self, force: bool = False) -> str:
        mode = self.get_setting("mybuild.mode")
        chosen = self.get_setting("mybuild.file")
        read = self._saves.poll(
            self._pob_folder(),
            FILE if mode == FILE else NEWEST,
            Path(chosen) if chosen else None,
            force,
        )
        if read is None:
            return "none" if force else "unchanged"
        mine = self._mine
        if not force and mine is not None and mine["source"] == "code":
            # A pasted code stays until a save newer than the paste appears.
            taken = datetime.fromisoformat(mine["taken_at"]).timestamp()
            if read.mtime_ns / 1e9 <= taken:
                return "unchanged"
        changed = self._store_mine(read.gear, "import", read.gear.origin, read.mtime_ns)
        return "updated" if changed else "unchanged"

    def _store_mine(
        self, gear: GearXml, source: str, origin_path: str | None, mtime_ns: int | None
    ) -> bool:
        """Insert a snapshot unless it is the same XML as the current one. True if stored."""
        if self._mine is not None and self._mine["sha256"] == gear.sha256:
            return False
        try:
            build = read_pob_xml(gear.xml)
        except PobCodeError as e:
            log.warning("unreadable PoB build %s: %s", gear.origin, e)
            return False
        name = Path(origin_path).stem if origin_path else "Pasted code"
        taken = datetime.now(UTC).isoformat(timespec="seconds")
        c = self._db
        c.execute("BEGIN IMMEDIATE")
        try:
            c.execute(
                "INSERT INTO snapshots (source, taken_at, xml, role, origin_path, origin_mtime_ns, "
                "sha256, build_name, level, tree_version) "
                "VALUES (?, ?, ?, 'mine', ?, ?, ?, ?, ?, ?)",
                (
                    source,
                    taken,
                    gear.xml,
                    origin_path,
                    mtime_ns,
                    gear.sha256,
                    name,
                    build.level,
                    build.tree_version,
                ),
            )
            # An import is newest by import time (taken_at = now, whatever the save's own mtime):
            # the paste is newer than every captured item, so it wins the slots it supplies
            # (plan §1.3, per slot); a slot it leaves empty and the jewels keep their capture.
            cid = self._character_id(create=False)
            if cid is not None and build.slots:
                marks = ",".join("?" * len(build.slots))
                c.execute(
                    f"DELETE FROM captured_gear WHERE character_id = ? AND slot IN ({marks})",
                    (cid, *build.slots),
                )
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise
        self._load_mine()
        return True

    def _load_mine(self) -> None:
        row = self._db.execute(
            "SELECT id, sha256, source, taken_at, build_name, level FROM snapshots "
            "WHERE role = 'mine' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        self._mine = dict(row) if row else None
        self._worn_cache = None

    @staticmethod
    def _gear_ref(mine: dict[str, Any]) -> SnapshotRef:
        return SnapshotRef(
            source="code" if mine["source"] == "code" else "save",
            name=mine["build_name"],
            taken_at=mine["taken_at"],
            level_at=mine["level"],
        )

    def _set_captured(self, slot: str, item_text: str) -> None:
        cid = self._character_id(create=True)
        self._db.execute(
            "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(character_id, slot) DO UPDATE SET "
            "raw = excluded.raw, item_hash = excluded.item_hash, ts = excluded.ts",
            (
                cid,
                slot,
                item_text.strip(),
                item_hash(item_text),
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )

    def _pob_slots(self) -> dict[str, str]:
        """PoB slot -> raw item text of My build's snapshot alone."""
        if self._mine is None:
            return {}
        sid = self._mine["id"]
        if self._worn_cache is None or self._worn_cache[0] != sid:
            row = self._db.execute("SELECT xml FROM snapshots WHERE id = ?", (sid,)).fetchone()
            try:
                slots = read_pob_xml(row["xml"]).slots if row and row["xml"] else {}
            except PobCodeError:
                slots = {}
            self._worn_cache = (sid, slots)
        return self._worn_cache[1]

    def _worn_items(self) -> dict[str, str]:
        """PoB slot -> raw item text: My build's snapshot, with the captured gear on top."""
        return {**self._pob_slots(), **self._captured()}

    # -- items --------------------------------------------------------------------------

    def _evaluate(self, text: str) -> CardResult:
        item = parse_item(text)
        if not isinstance(item, ParsedItem):
            starts_like_item = text.lstrip().startswith(("Item Class:", "Rarity:"))
            return CardResult(CardStatus.UNREADABLE if starts_like_item else CardStatus.NOT_ITEM)
        fields: dict[str, Any] = {
            "item_name": item.name,
            "item_base": item.base,
            "rarity": item.rarity,
        }
        if not is_gear(item):
            self._remember(text, item, None)
            return CardResult(CardStatus.NOT_GEAR, **fields)
        worn = match_worn(text, self._worn_items())
        fields["candidate_slots"] = worn.candidate_slots
        if worn.kind != "new":
            self._remember(text, item, None)
            # Same item, other mods: never replace silently (plan §6); the card asks first and
            # confirm_worn_replacement() does it.
            conflict = worn_conflict(text, self._worn_items()) if worn.kind == "changed" else None
            return CardResult(
                CardStatus.WORN,
                worn_slot=worn.slot,
                lines=(conflict.text if conflict else worn_line(worn.slot, False),),
                worn_conflict=conflict,
                **fields,
            )
        found = self._current_family_stage(self._live)
        if found is None:
            self._remember(text, item, None)
            return CardResult(CardStatus.NO_GUIDE, **fields)
        verdict = self._judge(item, *found)
        self._remember(text, item, verdict)
        return CardResult(CardStatus.VERDICT, verdict, **fields)

    def _judge(
        self,
        item: ParsedItem,
        fam: Family,
        stage: Stage,
        delta: SlotDelta | None = None,
        unavailable: str | None = None,
        legacy_tree: bool = False,
        worn: dict[str, str] | None = None,
        snapshot: SnapshotRef | None = None,
    ) -> Verdict:
        """Gather the inputs of the decision table (cheap, no engine) and apply it. Call with the
        lock held."""
        level = self._live.level
        rough = dataclasses.replace(
            score_item(item, stage, level),
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        guide: GuideRef | None = None
        unique: UniqueFacts | None = None
        build_ids = ITEM_SLOT_BUILD_IDS.get(item.slot or "")
        if item.rarity.upper() == "UNIQUE" and build_ids:
            guide = guide_status(fam, stage, build_ids[0], item.name, level)
            if (record := unique_facts(item.name)) is not None:
                unique = to_facts(record, is_used_by(record, self._build_gem_texts(stage)))
        compared = None
        if worn is None:
            worn = self._worn_items()
        if snapshot is None and self._mine:
            snapshot = self._gear_ref(self._mine)
        if delta is not None and (raw := worn.get(delta.slot)):
            compared = worn_ref(delta.slot, raw)
        return decide(
            item,
            rough,
            guide=guide,
            unique=unique,
            delta=delta,
            level=level,
            legacy_tree=legacy_tree,
            compared=compared,
            snapshot=snapshot,
            unavailable=unavailable,
        )

    def _build_gem_texts(self, stage: Stage) -> list[str]:
        """Gem names/ids of My build plus the guide's skill ids: what 'used by your build' means."""
        texts = [s.id for s in stage.build.skills]
        if self._mine is not None:
            row = self._db.execute(
                "SELECT xml FROM snapshots WHERE id = ?", (self._mine["id"],)
            ).fetchone()
            try:
                gems = read_pob_xml(row["xml"]).gems if row and row["xml"] else ()
            except PobCodeError:
                gems = ()
            texts += [t for g in gems if g.enabled for t in (g.name, g.gem_id)]
        return texts

    def _remember(
        self, text: str, item: ParsedItem, verdict: Verdict | None, update: bool = False
    ) -> None:
        digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        self._db.execute(
            "INSERT OR IGNORE INTO items_seen (hash, raw, parsed_json, ts) VALUES (?, ?, ?, ?)",
            (digest, text, json.dumps(dataclasses.asdict(item)), now),
        )
        if verdict is None:
            return
        item_id = self._db.execute(
            "SELECT id FROM items_seen WHERE hash = ?", (digest,)
        ).fetchone()["id"]
        row = (
            verdict.slot,
            verdict.method.value,
            verdict.dps_pct,
            verdict.ehp_pct,
            json.dumps(verdict.res_deltas),
            verdict.kind.value,
            verdict.reason,
        )
        if update:  # the checked card takes over this item's newest row (the fast card's)
            cur = self._db.execute(
                "UPDATE evaluations SET slot = ?, method = ?, dps_pct = ?, ehp_pct = ?, "
                "res_json = ?, verdict = ?, reason = ? WHERE id = "
                "(SELECT MAX(id) FROM evaluations WHERE item_id = ?)",
                (*row, item_id),
            )
            if cur.rowcount:
                return
        self._db.execute(
            "INSERT INTO evaluations (item_id, slot, method, dps_pct, ehp_pct, res_json, "
            "verdict, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (item_id, *row),
        )


__all__ = ["CardResult", "CardStatus", "Services"]
