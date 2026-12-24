"""Fake services facade and fake Win32 for the UI tests. No real hotkeys, no game, no sqlite."""

from __future__ import annotations

import os
import threading
import time
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint  # noqa: E402

from poecoach.core.models import (  # noqa: E402
    Answer,
    Certainty,
    EngineState,
    Finding,
    Lead,
    LiveState,
    Method,
    Outcome,
    SnapshotRef,
    Verdict,
    VerdictKind,
    WornConflict,
)
from poecoach.core.pairs import (  # noqa: E402
    DetectedCharacter,
    Pair,
    PairSource,
    PairState,
    SourceInfo,
)
from poecoach.core.services import AddedGuide, PageData, PairError, Setup  # noqa: E402
from poecoach.ui.card import VerdictCard  # noqa: E402


@dataclass
class CardResult:
    status: str
    verdict: Verdict | None = None
    item_name: str | None = None
    item_base: str | None = None
    rarity: str | None = None
    worn_slot: str | None = None
    worn_conflict: WornConflict | None = None
    candidate_slots: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()
    hand_stage: str | None = None
    fixable: bool = False
    worth: Any = None
    pair_gen: int = 0
    item_text: str = ""
    basis: tuple[Any, ...] = ()


KINDS = {"better": "upgrade", "worse": "skip", "not_yet": "later", "cant_tell": "unknown"}


def answer(outcome: str = "better", *findings: Finding, **kw: Any) -> Answer:
    kw.setdefault("certainty", None if outcome == "cant_tell" else Certainty.LIKELY)
    kw["lead"] = Lead(kw.get("lead", "build"))
    kw.setdefault("checks_done", True)
    return Answer(Outcome(outcome), findings=findings, **kw)


def verdict(outcome: str | None = "better", *findings: Finding, **kw: Any) -> Verdict:
    """What core's `decide` makes; `outcome` None: PoB hasn't answered yet."""
    about = {k: kw.pop(k) for k in ("lead", "then", "guide_says", "replaces_guide") if k in kw}
    if "guide_says" in about:
        about["guide"] = about.pop("guide_says")
    a = answer(outcome, *findings, slot=kw.get("slot"), **about) if outcome else None
    numbers = outcome not in (None, "cant_tell")
    kw.setdefault("method", Method.POB if numbers else Method.ROUGH)
    kw.setdefault("stage_label", "ACT 3")
    return Verdict(VerdictKind(KINDS.get(outcome or "cant_tell", "sidegrade")), answer=a, **kw)


def ok(
    outcome: str | None = "better",
    *findings: Finding,
    item: str = "Eagle Loop",
    slots: tuple[str, ...] = (),
    **kw: Any,
) -> CardResult:
    """A gear card with its answer."""
    made = verdict(outcome, *findings, **kw)
    return CardResult("verdict", made, item, "Ruby Ring", "RARE", candidate_slots=slots)


def fast(item: str = "Eagle Loop", **kw: Any) -> CardResult:
    """A gear card PoB hasn't answered yet."""
    return ok(None, item=item, **kw)


def bar(card: VerdictCard) -> str:
    """The word on the card's bar."""
    return (card.plain if card.panel.isHidden() else card.panel).word_label.text()


def item_name(card: VerdictCard) -> str:
    return card.panel.name_label.full_text()


def source(kind: str = "save", label: str = "Lich build", state: str = "ok", **kw: Any):
    """A pair's build or guide as the service returns it."""
    path = kw.pop("path", None if kind == "code" else Path(f"C:/pob/{label}.xml"))
    return PairSource(
        kind,
        label,
        path,
        kw.pop("snapshot_id", 1 if kind == "code" else None),
        kw.pop("level", None),
        kw.pop("at", None),
        state,
    )


def make_pair(
    pair_id: int = 1,
    character: str = "TestChar",
    *,
    active: bool = True,
    build: Any = None,
    guide: Any = None,
    class_: str = "Lich",
    level: int = 45,
) -> Pair:
    return Pair(pair_id, character, character, class_, level, active, build, guide)


@dataclass(frozen=True)
class FakeEngineStatus:
    state: str = "not_installed"
    active_version: str | None = None
    pinned_version: str = "v0.15.0"
    download_bytes: int = 5 * 1024 * 1024
    previous_version: str | None = None
    message: str = "Engine not installed. Download is 5 MiB."


class FakeServices:
    def engine_status(self) -> FakeEngineStatus:
        return FakeEngineStatus()

    def legacy_tree_status(self) -> str:
        return "unavailable"

    def record_legacy_tree_consent(self) -> None:
        pass

    def install_legacy_tree(self, progress=None, cancel=None) -> tuple[str, str | None]:
        return ("installed", None)

    def remove_legacy_tree(self) -> tuple[str, str | None]:
        return ("not_installed", None)

    def __init__(self) -> None:
        self.settings: dict[str, Any] = {}
        self.live = LiveState()
        self.changed = False
        self.default = ok(slot="Ring 1")
        self.results: dict[str, CardResult] = {}
        self.delay_s = 0.0
        self.hang = threading.Event()  # set() releases a hanging evaluation
        self.hanging = False
        self.evaluated: list[str] = []
        self.last: CardResult | None = None
        self.closed = False
        self.log_found = True
        self.log_path: Path | None = Path("C:/game/logs/Client.txt")
        self.log_error: Exception | None = None
        self.logs: list[Path | None] = []
        self.leagues: tuple[tuple[str, ...], str | None] = ((), None)
        self.checked: dict[int, CardResult] = {}  # id(fast card) -> the PoB-checked card
        self.finished: dict[int, CardResult] = {}  # id(checked card) -> with the later checks
        self.check_delay_s = 0.0
        self.checks: list[str] = []
        self.equipped: list[tuple[str, str]] = []
        self.pair_gens: list[int | None] = []
        self.replaced: list[tuple[str, str]] = []
        self.reports: list[tuple[str, str, str, int | None]] = []
        self.report_error: Exception | None = None
        self.verdict_basis: tuple[Any, ...] = ()  # core: moves when a verdict's basis does
        self.sync_result = "unchanged"
        self.saves: list[Path] = []
        self.paste_error: Exception | None = None
        self.pasted: list[tuple[str, str]] = []
        self.pairs: list[Pair] = [make_pair()]
        self.state = PairState("ok", self.pairs[0], None, ())
        self.detected: list[DetectedCharacter] = []
        self.build_sources: list[SourceInfo] = []
        self.guide_sources: list[SourceInfo] = []
        self.calls: list[tuple] = []  # pair writes, in order
        self.pair_error: Exception | None = None

    # -- the game log and prices ----------------------------------------------------------------
    def set_client_log(self, path) -> None:
        self.logs.append(path)
        if self.log_error:
            raise self.log_error
        self.settings["log.path"] = str(path) if path else None
        self.log_path, self.log_found = path or self.log_path, True

    def run_db(self, work: Any) -> Any:
        """The Ask page reads its chats when it is opened: an empty database here."""
        from poecoach.storage import db

        conn = db.open(":memory:")
        try:
            db.migrate(conn)
            return work(conn)
        finally:
            conn.close()

    def find_client_log(self, game: Path | None = None) -> bool:
        return False

    def price_leagues(self) -> tuple[tuple[str, ...], str | None]:
        return self.leagues

    def set_price_league(self, name: str | None) -> None:
        self.settings["prices.league"] = name

    def prices_due(self) -> bool:
        return False

    def weakest_due(self) -> bool:
        return False

    def trade_url(self, item_text: str) -> str | None:
        return "https://example.invalid/trade" if item_text else None

    # -- tracked pairs --------------------------------------------------------------------------
    def pair_state(self) -> PairState:
        return self.state

    def list_pairs(self) -> list[Pair]:
        return list(self.pairs)

    def detected_characters(self) -> list[DetectedCharacter]:
        return list(self.detected)

    def list_build_sources(self) -> list[SourceInfo]:
        return list(self.build_sources)

    def list_guide_sources(self) -> list[SourceInfo]:
        return list(self.guide_sources)

    # -- the guide picker --
    downloads: tuple[Any, ...] = ()
    guides: tuple[Any, ...] = ()
    described: Any = None  # what a dropped file holds; an exception is raised

    def guide_downloads(self) -> list[Any]:
        return list(self.downloads)

    def known_guides(self, pair_id=None) -> list[Any]:
        return list(self.guides)

    def describe_guide(self, files) -> Any:
        if isinstance(self.described, Exception):
            raise self.described
        return self.described

    def add_guide(self, files, *, replace=False, pair_id=None) -> Any:
        self._write("add_guide", tuple(files), replace, pair_id)
        return AddedGuide(Path("C:/bp/a.build"), "Fake Guide", 6, pair_id is not None)

    def set_pair_guide(self, pair_id, guide) -> Pair:
        self._write("set_pair_guide", pair_id, guide)
        return next(p for p in self.pairs if p.id == pair_id)

    def _write(self, *call: Any) -> None:
        self.calls.append(call)
        if self.pair_error:
            raise self.pair_error

    def create_pair(self, character, build=None, guide=None, name=None, activate=False) -> Pair:
        self._write("create_pair", character, build, guide, activate)
        pair = make_pair(len(self.pairs) + 1, character, active=activate)
        self.pairs.append(pair)
        if activate:
            self.state = PairState("ok", pair, None, ())
        return pair

    def set_pair_sources(self, pair_id, build, guide) -> Pair:
        self._write("set_pair_sources", pair_id, build, guide)
        return next(p for p in self.pairs if p.id == pair_id)

    def activate_pair(self, pair_id) -> PairState:
        self._write("activate_pair", pair_id)
        self.pairs = [replace(p, active=p.id == pair_id) for p in self.pairs]
        pair = next(p for p in self.pairs if p.active)
        self.state = PairState("ok", pair, None, ())
        return self.state

    def confirm_playing(self) -> None:
        self._write("confirm_playing")
        self.state = PairState("ok", self.state.pair, self.state.pair.character, ())

    def answer_remade(self, clear: bool, pair_gen: int | None = None) -> None:
        self._write("answer_remade", clear, pair_gen)
        if pair_gen is not None and pair_gen != getattr(self, "pair_gen", pair_gen):
            raise PairError("stale_card", "Page was for another pair")
        self.state = replace(self.state, remade=False)

    def delete_pair(self, pair_id) -> None:
        self._write("delete_pair", pair_id)
        self.pairs = [p for p in self.pairs if p.id != pair_id]

    def check_item(self, text: str, result: CardResult) -> CardResult:
        self.checks.append(text)
        if self.check_delay_s:
            time.sleep(self.check_delay_s)
        return self.checked.get(id(result), result)

    def finish_checks(self, card: CardResult) -> CardResult:
        return self.finished.get(id(card), card)

    # -- setup: nothing left to ask unless a test says so --
    asks: Setup = Setup("ready", has_build=True)
    gems: Any = None

    def setup_state(self) -> Setup:
        return self.asks

    def setup_done(self) -> None:
        self.calls.append(("setup_done",))

    def own_gems(self) -> Any:
        return self.gems

    def gems_to_add(self, support: bool) -> tuple[Any, ...]:
        return ()

    # -- page data: what refresh_page_data() finds (`fresh`) becomes the cached `page` --
    page: PageData = PageData()
    fresh: PageData | None = None
    page_refreshes = 0

    def page_data(self) -> PageData:
        return self.page

    def refresh_page_data(self) -> bool:
        self.page_refreshes += 1
        changed = self.fresh is not None and self.fresh != self.page
        if changed:
            self.page = self.fresh
        return changed

    # -- Character tab reads: empty by default (test_character.py fills them in) --
    def character_slots(self) -> list[Any]:
        return []

    def guide_view(self) -> Any:
        return None

    def pob_item_values(self, view: Any) -> dict | None:
        return {}  # PoB has run and has no numbers: tests of stats set their own

    def build_stats(self) -> Any:
        return None

    def build_stats_error(self) -> str | None:
        return None

    def refresh_build_stats(self) -> bool:
        return False

    def calibration_due(self) -> bool:
        return False

    def mark_calibration_nudged(self) -> None:
        pass

    def capture_begin(self) -> None:
        self.settings["capture.active"] = True

    def capture_end(self) -> None:
        self.settings["capture.active"] = False

    def mark_equipped(self, slot: str, item_text: str, pair_gen: int | None = None) -> None:
        self._refuse_empty(item_text)
        self.equipped.append((slot, item_text))
        self.pair_gens.append(pair_gen)

    def save_report(self, item_text, shown, said, note="", *, pair_gen) -> Path:
        self.reports.append((item_text, said, note, pair_gen))
        if self.report_error:
            raise self.report_error
        return Path("C:/Users/x/Downloads/poe-coach-report-1.txt")

    def confirm_worn_replacement(
        self,
        slot: str,
        item_text: str,
        pair_gen: int | None = None,
        basis: tuple[Any, ...] | None = None,
    ) -> None:
        self._refuse_empty(item_text)
        if basis is not None and basis != self.verdict_basis:  # as the real service does
            raise PairError("outdated_card", "Your build changed. Copy the item again.")
        self.replaced.append((slot, item_text))
        self.pair_gens.append(pair_gen)

    @staticmethod
    def _refuse_empty(item_text: str) -> None:  # as the real mark_equipped does
        if not item_text.strip():
            raise ValueError("No item text: copy the item again.")

    def sync_my_build(self, pair_id: int | None = None) -> str:
        if pair_id is not None:
            self.calls.append(("sync_my_build", pair_id))
        return self.sync_result

    def list_my_build_saves(self) -> list[Path]:
        return self.saves

    folder: Path | None = None

    def my_build_folder(self) -> Path | None:
        return self.folder

    def paste_pob_code(self, text: str, role: str = "mine") -> SnapshotRef:
        if self.paste_error:
            raise self.paste_error
        self.pasted.append((role, text))
        return SnapshotRef(source="code", name="Pasted", level_at=40)

    def tick(self) -> bool:
        changed, self.changed = self.changed, False
        return changed

    def live_state(self) -> LiveState:
        return self.live

    def evaluate_item_text(self, text: str) -> CardResult:
        self.evaluated.append(text)
        if self.hanging:
            self.hang.wait(10)
        elif self.delay_s:
            time.sleep(self.delay_s)
        found = self.results.get(text, self.default)
        result = replace(found, item_text=text, basis=self.verdict_basis)
        if id(found) in self.checked:  # keyed by the card as the test made it
            checked = self.checked[id(found)]
            shown = replace(checked, item_text=text, basis=result.basis)
            self.checked[id(result)] = shown
            if id(checked) in self.finished:
                late = self.finished[id(checked)]
                self.finished[id(shown)] = replace(late, item_text=text, basis=result.basis)
        self.last = result
        return result

    def game_display_mode(self) -> str | None:
        return None

    def last_card(self) -> CardResult | None:
        return self.last

    def show_again(self, card: CardResult) -> bool:
        if card.basis != self.verdict_basis:
            return False
        self.last = card
        return True

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self.settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        self.settings[key] = value

    def close(self) -> None:
        self.closed = True


class FakeWin32:
    def __init__(self) -> None:
        self.poe_foreground = True
        self.exclusive_fullscreen = False
        self.taken: set[tuple[int, int]] = set()  # (modifiers, vk) another app already owns
        self.registered: dict[int, tuple[int, int]] = {}

    exe: str | None = None  # the program in front

    def foreground_exe(self) -> str | None:
        return self.exe

    def exe_matches_poe(self, exe: str | None) -> bool:
        return bool(exe) and "PathOfExile" in exe

    def is_poe_foreground(self) -> bool:
        return self.poe_foreground

    def is_exclusive_fullscreen(self) -> bool:
        return self.exclusive_fullscreen

    def register_hotkey(self, hotkey_id: int, modifiers: int, vk: int) -> bool:
        if (modifiers, vk) in self.taken:
            return False
        self.registered[hotkey_id] = (modifiers, vk)
        return True

    def unregister_hotkey(self, hotkey_id: int) -> None:
        self.registered.pop(hotkey_id, None)


class FakeHotkeys:
    """Same shape as app.HotkeyHub, no Win32 behind it."""

    def __init__(self) -> None:
        self.callbacks: dict[int, Any] = {}
        self.chords: dict[int, tuple[int, int]] = {}
        self.fail = False

    def register(self, hotkey_id: int, modifiers: int, vk: int, callback: Any) -> bool:
        if self.fail:
            return False
        self.callbacks[hotkey_id] = callback
        self.chords[hotkey_id] = (modifiers, vk)
        return True

    def unregister(self, hotkey_id: int) -> None:
        self.callbacks.pop(hotkey_id, None)
        self.chords.pop(hotkey_id, None)

    def close(self) -> None:
        self.callbacks.clear()

    def press(self, hotkey_id: int) -> None:
        self.callbacks[hotkey_id]()


@dataclass
class Clock:
    now: float = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Cursor:
    pos: QPoint = field(default_factory=lambda: QPoint(400, 300))

    def __call__(self) -> QPoint:
        return QPoint(self.pos)


@pytest.fixture
def services() -> FakeServices:
    return FakeServices()


@pytest.fixture
def win32() -> FakeWin32:
    return FakeWin32()


@pytest.fixture
def hotkeys() -> FakeHotkeys:
    return FakeHotkeys()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def cursor() -> Cursor:
    return Cursor()


@pytest.fixture
def card(qtbot, services, hotkeys, clock, cursor) -> VerdictCard:
    c = VerdictCard(
        hotkeys=hotkeys,
        esc_closes=lambda: bool(services.get_setting("card.esc_closes", True)),
        cursor_pos=cursor,
        clock=clock,
    )
    qtbot.addWidget(c)
    return c


def engine(status: str = "ready", version: str | None = "0.9") -> EngineState:
    return EngineState(version=version, status=status)


@pytest.fixture(autouse=True)
def _bundled_fonts(qapp):
    """Load the bundled fonts so layout tests measure the faces the app really uses."""
    from poecoach.ui.theme import Role, font, load_fonts

    assert load_fonts() == []
    qapp.setFont(font(Role.BODY))  # as app.main() does; QSS no longer sets a font


@pytest.fixture(autouse=True)
def startup(monkeypatch) -> SimpleNamespace:
    """Start with Windows, away from this PC's registry."""
    from poecoach.platform import autostart

    fake = SimpleNamespace(on=False, error=None)

    def set_enabled(on: bool) -> str | None:
        fake.on = on and not fake.error
        return fake.error

    monkeypatch.setattr(autostart, "is_available", lambda: True)
    monkeypatch.setattr(autostart, "is_enabled", lambda: fake.on)
    monkeypatch.setattr(autostart, "set_enabled", set_enabled)
    return fake


@pytest.fixture(autouse=True)
def _no_leftover_windows(qapp):
    """A window a test leaves behind is styled again by every later setStyleSheet(): with hundreds
    of them the whole folder takes half an hour."""
    before = set(qapp.topLevelWidgets())
    yield
    for widget in qapp.topLevelWidgets():
        if widget not in before:
            widget.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # processEvents() leaves these waiting


@pytest.fixture(autouse=True)
def _unhook_clipboard(qapp):
    """A PoeCoachApp stays connected to the process-wide clipboard after its test's widgets are
    deleted, so a later copy would reach every earlier app. The real app has one per process."""
    yield
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # nothing was connected
        qapp.clipboard().dataChanged.disconnect()


@pytest.fixture(scope="session")
def titan_slots() -> list:
    """The ten main slots of tests/fixtures/pob/titan_2h.xml as `SlotView`s (source "pob")."""
    import xml.etree.ElementTree as ET

    from poecoach.core.models import SlotView
    from poecoach.ingest.itemtext import parse_item
    from poecoach.ingest.pobitem import normalise_pob_item
    from poecoach.ui.character import MAIN_SLOTS

    root = ET.parse(Path(__file__).parents[1] / "fixtures" / "pob" / "titan_2h.xml").getroot()
    items = {i.get("id"): i.text for i in root.iter("Item")}
    slots = []
    for s in root.iter("Slot"):
        name, item_id = s.get("name"), s.get("itemId")
        if item_id == "0" or name not in MAIN_SLOTS:
            continue
        # as Services.character_slots: PoB's own text, parsed from the rewritten one
        raw = items[item_id].strip()
        parsed = parse_item(normalise_pob_item(raw))
        slots.append(
            SlotView(
                slot=name,
                label=name,
                name=parsed.name or parsed.base,
                base=parsed.base,
                rarity=parsed.rarity,
                item_text=raw,
                source="pob",
            )
        )
    return slots
