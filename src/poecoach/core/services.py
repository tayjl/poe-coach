"""The one API the UI, CLI and AI layers use (architecture.md §3). No Qt.

The UI calls ``tick()`` from a 1 s timer and ``evaluate_item_text()`` (from a worker thread)
when an item is copied; every public method takes one lock, so both are safe together.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from poecoach.calc.heuristic import is_gear
from poecoach.core.models import EngineState, LiveState, Verdict
from poecoach.core.models import EngineStatus as EngineLiveStatus
from poecoach.engine.manager import (
    EngineManager,
    EngineStatus,
    LegacyTreeCancelled,
    LegacyTreeError,
)
from poecoach.guide.stages import Family, Stage, group_families, pick_stage
from poecoach.ingest import clientlog
from poecoach.ingest.buildfile import scan_folder
from poecoach.ingest.clientlog import Tailer
from poecoach.ingest.configini import read_active_builds
from poecoach.ingest.itemtext import ParsedItem, parse_item, priority_stat_keys
from poecoach.platform.paths import buildplanner_dir, config_ini_path, find_client_log
from poecoach.storage import db
from poecoach.verdict.score import score_item

# On the first run (or after a long gap) only this much of the end of Client.txt is read;
# the whole file can be hundreds of MB and tick() runs on the UI thread.
BACKFILL_BYTES = 4 * 1024 * 1024

DEFAULT_SETTINGS: dict[str, Any] = {
    "card.trigger": "copy",
    "card.hotkey": None,
    "card.esc_closes": True,
    "ui.fullscreen_tip_shown": False,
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


class CardStatus(StrEnum):
    VERDICT = "verdict"
    NOT_ITEM = "not_item"
    UNREADABLE = "unreadable"
    NOT_GEAR = "not_gear"
    NO_GUIDE = "no_guide"


@dataclass(frozen=True)
class CardResult:
    status: CardStatus
    verdict: Verdict | None = None
    item_name: str | None = None
    item_base: str | None = None
    rarity: str | None = None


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
            return "level", {"character": ev.character, "class": ev.char_class, "level": ev.level}
        case clientlog.DeathEvent():
            return "death", {"character": ev.character}
        case clientlog.ZoneEvent():
            return "zone", {
                "area_id": ev.area_id,
                "area_level": ev.area_level,
                "zone_name": ev.zone_name,
                "act": ev.act,
                "kind": ev.kind,
            }
        case clientlog.PassiveAllocEvent():
            return "passive_alloc", {"id": ev.passive_id, "name": ev.name}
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
        self._deaths = 0
        self._char: dict[str, Any] = {}  # character, class, level, zone, act
        self._live = LiveState()

        self._tailer: Tailer | None = None
        self._cursor: dict[str, Any] = {}
        self._refresh_config()
        self._refresh_guides()
        self._tailer = self._make_tailer(log) if log else None
        self._poll(session=False)
        self._fold_stored_events()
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
            self._poll(session=True)
            new = self._compute_live()
            changed = new != self._live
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
        nxt = next((s for s in fam.stages if s.variant is None and s.rank > cur.rank), None)
        return cur, nxt

    def last_card(self) -> CardResult | None:
        with self._lock:
            return self._last_card

    def evaluate_item_text(self, text: str) -> CardResult:
        with self._lock:
            self._last_card = result = self._evaluate(text)
            return result

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._db.execute("SELECT json FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return json.loads(row["json"])
        return default if default is not None else DEFAULT_SETTINGS.get(key)

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET json = excluded.json",
                (key, json.dumps(value)),
            )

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
        return status

    def rollback_engine(self) -> EngineStatus:
        before = self._engine.status().active_version
        status = self._engine.rollback()
        if status.active_version != before:
            self._record_engine(status.active_version)
        return status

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
            self._tailer.own_characters = set(self._roster)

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
        if path is None:
            return None
        for fam in self._families:
            if any(_same_file(s.build.path, path) for s in fam.stages):
                stage = pick_stage(fam, live.act, live.level)
                return (fam, stage) if stage else None
        return None

    # -- Client.txt ---------------------------------------------------------------------

    def _make_tailer(self, log: Path) -> Tailer:
        cursor = self.get_setting(_CURSOR_KEY) or {}
        sig = _sig(log)
        offset = max(int(cursor.get("offset", 0)), (sig[1] if sig else 0) - BACKFILL_BYTES, 0)
        return Tailer(log, offset, self._roster, cursor.get("file_gen"))

    def _poll(self, session: bool) -> None:
        t = self._tailer
        if t is None:
            return
        events = t.poll()
        gen = t.file_gen or ""
        for ev, offset in zip(events, t.event_offsets, strict=True):
            rec = _event_record(ev)
            if rec is None:
                continue
            kind, payload = rec
            if self._store_event(ev.ts, kind, payload, gen, offset):
                self._apply(kind, payload, session)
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
                self._db.execute(
                    "INSERT INTO characters (name, class, level, last_seen) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET class = excluded.class, "
                    "level = MAX(COALESCE(level, 0), excluded.level), "
                    "last_seen = excluded.last_seen",
                    (name, payload["class"], payload["level"], ts.isoformat()),
                )
            row = self._db.execute("SELECT id FROM characters WHERE name = ?", (name,)).fetchone()
            char_id = row["id"] if row else None
        cur = self._db.execute(
            "INSERT OR IGNORE INTO log_events "
            "(ts, character_id, kind, payload, source, file_gen, file_offset) "
            "VALUES (?, ?, ?, ?, 'Client.txt', ?, ?)",
            (ts.isoformat(), char_id, kind, json.dumps(payload, sort_keys=True), gen, offset),
        )
        return cur.rowcount == 1

    def _fold_stored_events(self) -> None:
        rows = self._db.execute(
            "SELECT kind, payload FROM log_events WHERE kind IN ('level', 'zone') ORDER BY ts, id"
        ).fetchall()
        for row in rows:
            self._apply(row["kind"], json.loads(row["payload"]), session=False)

    def _apply(self, kind: str, p: dict[str, Any], session: bool) -> None:
        s = self._char
        if kind == "level":
            s.update(character=p["character"], cls=p["class"], level=p["level"])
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
            level=s.get("level"),
            act=s.get("act"),
            zone=s.get("zone"),
            deaths_session=self._deaths,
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

    # -- items --------------------------------------------------------------------------

    def _evaluate(self, text: str) -> CardResult:
        item = parse_item(text)
        if not isinstance(item, ParsedItem):
            starts_like_item = text.lstrip().startswith(("Item Class:", "Rarity:"))
            return CardResult(CardStatus.UNREADABLE if starts_like_item else CardStatus.NOT_ITEM)
        fields = {"item_name": item.name, "item_base": item.base, "rarity": item.rarity}
        if not is_gear(item):
            self._remember(text, item, None)
            return CardResult(CardStatus.NOT_GEAR, **fields)
        stage = self._current_stage(self._live)
        if stage is None:
            self._remember(text, item, None)
            return CardResult(CardStatus.NO_GUIDE, **fields)
        verdict = dataclasses.replace(
            score_item(item, stage, self._live.level),
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        self._remember(text, item, verdict)
        return CardResult(CardStatus.VERDICT, verdict, **fields)

    def _remember(self, text: str, item: ParsedItem, verdict: Verdict | None) -> None:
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
        self._db.execute(
            "INSERT INTO evaluations (item_id, slot, method, dps_pct, ehp_pct, res_json, "
            "verdict, reason) VALUES (?, ?, ?, NULL, NULL, ?, ?, ?)",
            (
                item_id,
                verdict.slot,
                verdict.method.value,
                json.dumps(verdict.res_deltas),
                verdict.kind.value,
                verdict.reason,
            ),
        )


__all__ = ["CardResult", "CardStatus", "Services"]
