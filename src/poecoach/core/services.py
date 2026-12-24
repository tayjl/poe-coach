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
import re
import sqlite3
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

from poecoach import __version__
from poecoach.calc.compare import candidate_slots, compare, evaluate, nodes_gain
from poecoach.calc.compose import ComposeError, compose_xml, quest_inputs_by_key
from poecoach.calc.engine import ILLEGAL_SLOT, EngineClient, EngineError
from poecoach.calc.heuristic import is_gear
from poecoach.calc.pairs_search import ItemPair, Partner, find_pair, offered
from poecoach.calc.slots import ITEM_SLOT_BUILD_IDS, POB_GEAR_SLOTS, POB_TO_BUILD, pob_slot
from poecoach.calc.statrank import Ranking, rank_stats
from poecoach.core import gemstore, mainskill, mainstore, ownstore, pairs, report, treestore
from poecoach.core.guidepanel import GuidePanel, UniqueHint, WeakSlot, build_guide_panel
from poecoach.core.history import LevelHistory, LevelPoint, level_history
from poecoach.core.mainskill import MainSkill, SkillDps
from poecoach.core.models import (
    BuildStats,
    CalibrationResult,
    CaptureResult,
    CaptureSlot,
    CardHistoryRow,
    EngineState,
    GuideRef,
    GuideSkill,
    GuideTarget,
    GuideView,
    LiveState,
    Method,
    Outcome,
    PriceBand,
    QuestRow,
    RareTier,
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
from poecoach.core.next_steps import NextStep, next_steps
from poecoach.core.ownbuild import (
    OwnBuild,
    OwnGems,
    gem_level,
    gems_now,
    levelled,
    own_build,
    without_guess,
)
from poecoach.core.pairs import (
    DetectedCharacter,
    Pair,
    PairError,
    PairSource,
    PairState,
    SourceChoice,
    SourceInfo,
)
from poecoach.core.playing import Playing
from poecoach.core.questions import (
    Question,
    Reward,
    rewards_here,
    stage_question,
    worn_question,
)
from poecoach.core.setup import BODY_SLOTS, STEPS, Setup, likeliest, next_step
from poecoach.core.setup import SLOTS as SETUP_SLOTS
from poecoach.core.skillspage import SkillChange, SkillsPage, gem_edit, skills_page
from poecoach.core.treepage import (
    TreeEditResult,
    TreePage,
    may_keep_unconnected,
    pob_drops,
    tree_page,
)
from poecoach.engine.manager import (
    EngineManager,
    EngineStatus,
    LegacyTreeCancelled,
    LegacyTreeError,
)
from poecoach.guide import download
from poecoach.guide import quests as quests_mod
from poecoach.guide.download import AddedGuide, GuideDownload
from poecoach.guide.lines import check_priorities, gem_name, is_skill_gem, priorities
from poecoach.guide.lines import gems as gem_table
from poecoach.guide.lookup import guide_place, guide_status
from poecoach.guide.pobguide import choose_guide, pob_guide_family
from poecoach.guide.stages import (
    Family,
    Stage,
    group_families,
    next_stage,
    pick_stage,
    pinned_stage,
)
from poecoach.ingest import clientlog
from poecoach.ingest.buildfile import Slot, scan_folder
from poecoach.ingest.clientlog import Tailer
from poecoach.ingest.configini import read_active_builds, read_display_mode
from poecoach.ingest.gearsource import GearXml, PobCodeSource, list_saves
from poecoach.ingest.itemtext import ParsedItem, is_foreign, parse_item, priority_stat_keys
from poecoach.ingest.pobcode import PobCodeError
from poecoach.ingest.pobitem import normalise_pob_item
from poecoach.ingest.pobsaves import file_date, read_save, save_mtime
from poecoach.ingest.pobxml import (
    PobGem,
    PobSkill,
    SpecData,
    active_spec,
    edit_groups,
    parse_root,
    penalty_for_act,
    quest_inputs,
    read_pob_xml,
    read_skills,
    read_spec,
    resistance_penalty,
    write_build,
    write_gem_edits,
)
from poecoach.platform import paths as folders
from poecoach.platform.paths import (
    buildplanner_dir,
    buildplanner_home,
    config_ini_path,
    find_client_log,
    pob2_builds_dir,
)
from poecoach.pricing.service import PriceService
from poecoach.pricing.tradelink import search_url, unique_url
from poecoach.storage import db
from poecoach.storage.db import BackupError
from poecoach.tree.edit import check_edit
from poecoach.tree.graph import TreeGraph, is_start
from poecoach.tree.layout import TreeLayout, ensure_layout, layout_path, load_layout
from poecoach.tree.replay import Replay, ReplayedTree, sid_index
from poecoach.verdict import calibrate as calibrate_mod
from poecoach.verdict.answer import net_score
from poecoach.verdict.certainty import second_pass
from poecoach.verdict.decide import Character, Check, Guide, decide, play_stage
from poecoach.verdict.explain import worn_line
from poecoach.verdict.score import guide_match
from poecoach.verdict.uniques import is_used_by, to_facts, unique_facts
from poecoach.verdict.worn import WornMatch, item_hash, match_worn, worn_conflict, worn_ref

T = TypeVar("T")

# On the first run (or after a long gap) only this much of the end of Client.txt is read;
# the whole file can be hundreds of MB and tick() runs on the UI thread.
BACKFILL_BYTES = 4 * 1024 * 1024
PARTNER_DAYS, PARTNERS_MAX = timedelta(days=7), 6  # what_would_work: the items tried beside it

DEFAULT_SETTINGS: dict[str, Any] = {
    "card.trigger": "copy",
    "card.hotkey": None,
    "card.esc_closes": True,
    "ui.fullscreen_tip_shown": False,
    "mybuild.folder": None,  # overrides finding the PoB2 Builds folder
    "engine.idle_timeout_s": 600,  # the PoB worker exits this long after the last op/log line
    "overlay.opacity": "solid",  # solid | see_through
    "overlay.geometry": None,  # {screen key: [x, y] from its corner}
    "overlay.hotkey": "Ctrl+G",
    "overlay.view_hotkey": None,  # the panel's next view, for keyboard-only use
    "overlay.strip": False,  # the next steps always on screen
    "overlay.text": "auto",  # auto | normal | large
    "overlay.hint_shown": False,  # the one-time "press the hotkey" hint
    "log.path": None,  # overrides finding the game's Client.txt
    "prices.enabled": True,
    "prices.league": None,  # None: the current league
    "ui.main_geometry": None,
    "ui.native_title_bar": True,  # until S7b (frameless) lands; it flips this default to False
    "calibration.nudged_session": None,  # the session that was last asked to calibrate
    "setup.engine_asked": False,  # setup started the engine's download by itself, once
    "questions.enabled": True,  # short questions, in towns and hideouts only
}

# defaults of an earlier design: a database that stored one gets today's default
_OLD_DEFAULTS = {"overlay.hotkey": None, "overlay.opacity": 0.90}

_DPS_LABELS = {"per_s": "DPS", "dot": "DoT DPS", "per_use": "Per use", "per_minion": "Per minion"}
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

NO_STAGE = "No stage for your level"  # a guide is chosen, but has nothing for the character now
_SIGNAL_KINDS = ("level", "death", "own_chat", "log_opened")  # who-is-playing evidence
# Every stored kind the passive replay folds (tree/replay.py).
_REPLAY_KINDS = (*_SIGNAL_KINDS, "passive_alloc", "passive_unalloc", "points")


class CardStatus(StrEnum):
    VERDICT = "verdict"
    NOT_ITEM = "not_item"
    UNREADABLE = "unreadable"
    NOT_GEAR = "not_gear"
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
    # WORN: the one line to show ("You're wearing this in Ring 2."). VERDICT: NO_STAGE when a
    # guide is chosen that has nothing for the character now.
    lines: tuple[str, ...] = ()
    hand_stage: str | None = None  # the guide stage the player set by hand, if that one counts
    worth: PriceBand | None = None  # NOT_GEAR: currency and gems, each (gear: Verdict.worth)
    pair_gen: int = 0  # which pair selection made it: check_item drops a stale card
    # the copied text, for "I'm wearing this": kept in memory only, never in JSON or logs
    item_text: str = field(default="", repr=False)
    # Services.verdict_basis when it was made: also memory only
    basis: tuple[Any, ...] = field(default=(), repr=False, compare=False)
    # what check_item judged it from, for finish_checks and what_would_work: also memory only
    judged: tuple[Any, ...] = field(default=(), repr=False, compare=False)

    @property
    def fixable(self) -> bool:
        """Could another item turn the answer? Then what_would_work() is worth asking."""
        answer = self.verdict.answer if self.verdict else None
        return answer is not None and offered(answer)


@dataclass(frozen=True)
class PageData:
    """What the Character, Progress and Loot pages show, for the active pair only."""

    next_steps: tuple[NextStep, ...] = ()
    levels: LevelHistory = LevelHistory()
    quests: tuple[QuestRow, ...] = ()
    guide_hit: int = 0  # guide mods on worn items
    guide_total: int = 0  # hit + missing; 0 = no guide, hide it
    cards: tuple[CardHistoryRow, ...] = ()
    pair_gen: int = 0  # the Services.pair_gen these rows belong to: writes hand it back
    no_stage: bool = False  # a guide is chosen, but no stage of it fits the character
    skills: SkillsPage | None = None  # None until refreshed
    tree: TreePage | None = None
    main_skill: MainSkill | None = None  # None = not computed yet
    panel: GuidePanel = GuidePanel("no_guide")  # never None: that would keep the old one up


_KEEP: Any = object()  # "leave this source as it is"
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
# Worn by every build, so a comparison without one of them is about another character
_ONE_HANDS_TWO_HANDERS = "passive_keystone_giants_blood"
TWO_HANDED_CLASSES = frozenset(
    {
        "Two Hand Maces",
        "Two Hand Swords",
        "Two Hand Axes",
        "Quarterstaves",
        "Talismans",
        "Traps",
        "Fishing Rods",
        "Staves",
        "Crossbows",
        "Bows",
    }
)
# Last word of a base name -> item class, for items with no "Item Class:" line (PoB items).
# Whole-word match on the last word, so "Crossbow" is never read as "Bow".
_CLASS_BY_LAST_WORD = {
    "wand": "Wands",
    "staff": "Staves",
    "quarterstaff": "Quarterstaves",
    "crossbow": "Crossbows",
    "bow": "Bows",
    "sceptre": "Sceptres",
    "focus": "Foci",
    "quiver": "Quivers",
    "buckler": "Bucklers",
    "shield": "Shields",
    "spear": "Spears",
    "dagger": "Daggers",
    "mace": "One Hand Maces",
    "club": "One Hand Maces",
    "hammer": "One Hand Maces",
    # Two-hand base words, from PoB2 v0.26.0 Data/Bases (mace/sword/axe.lua) where the base
    # type is Two Hand Mace/Sword/Axe. Left out on purpose: "sword" and "blade" (both one- and
    # two-hand bases end in them) and "axe" (every base ending in it is one-hand).
    "maul": "Two Hand Maces",
    "greathammer": "Two Hand Maces",
    "greatclub": "Two Hand Maces",
    "greatmace": "Two Hand Maces",
    "sledge": "Two Hand Maces",
    "greatsword": "Two Hand Swords",
    "longsword": "Two Hand Swords",
    "claymore": "Two Hand Swords",
    "flamberge": "Two Hand Swords",
    "montante": "Two Hand Swords",
    "khanda": "Two Hand Swords",
    "greataxe": "Two Hand Axes",
    "halberd": "Two Hand Axes",
    "glaive": "Two Hand Axes",
}
# Two-hand sword bases whose last word is the generic "sword"/"blade" (PoB2 v0.26.0 sword.lua).
# Checked before the last-word table; a leading Runeforged/Runemastered prefix is ignored.
# One-hand bases with generic words stay unclassified (None) on purpose.
_TWO_HAND_SWORD_BASES = frozenset(
    {
        "bastard sword",
        "ritual sword",
        "arced blade",
        "saw blade",
        "chieftain sword",
        "lithe blade",
        "ancestral sword",
        "tyrant blade",
        "covetous blade",
        "cursed blade",
        "primordial blade",
        "keyblade",
        "energy blade two handed",
    }
)
_BASE_PREFIXES = ("runeforged ", "runemastered ")
_MAIN_HAND = {1: "Weapon 1", 2: "Weapon 1 Swap", 3: "Weapon 1 Set 3"}
_OFF_HAND = {1: "Weapon 2", 2: "Weapon 2 Swap", 3: "Weapon 2 Set 3"}


def item_class(view: SlotView) -> str | None:
    """The item's class: the captured text's "Item Class:" line, else a keyword on its base."""
    for line in (view.item_text or "").splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "item class" and value.strip():
            return value.strip()
    base = " ".join((view.base or "").lower().split())
    for prefix in _BASE_PREFIXES:
        base = base.removeprefix(prefix)
    if base in _TWO_HAND_SWORD_BASES:
        return "Two Hand Swords"
    words = (view.base or "").split()
    return _CLASS_BY_LAST_WORD.get(words[-1].lower()) if words else None


def is_two_handed(view: SlotView) -> bool:
    return item_class(view) in TWO_HANDED_CLASSES


def ghost_off_hand(views: Sequence[SlotView], weapon_set: int) -> bool:
    """True when the set's main hand is two-handed (a bow excepted: its off hand is the
    quiver) and the set's off hand is empty, so the page can draw a ghost slot."""
    by_slot = {v.slot: v for v in views}
    main = by_slot.get(_MAIN_HAND.get(weapon_set, ""))
    if main is None or not is_two_handed(main) or item_class(main) == "Bows":
        return False
    off = by_slot.get(_OFF_HAND[weapon_set])
    return off is None or (off.name is None and off.base is None)


# Character view order: the capture slots always, then the others (Ring 3, charms, flasks,
# weapon set 3) only when something is known for them.
_SLOT_ORDER = (*_CAPTURE_ORDER, *(s for s in POB_GEAR_SLOTS if s not in _CAPTURE_ORDER))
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
_DAMAGE_TYPES = ("physical", *_ELEMENTS)
_REQ_KEYS = {"str": "ReqStr", "dex": "ReqDex", "int": "ReqInt"}


def _stat_delta(res: dict[str, Any]) -> StatDelta:
    """An engine before/after reply as the model the UI shows."""
    before, after = res["before"], res["after"]
    dps, ehp = before["dps"], (before["TotalEHP"], after["TotalEHP"])
    return StatDelta(
        life=int(after["Life"] - before["Life"]),
        es=int(after["EnergyShield"] - before["EnergyShield"]),
        ehp=float(ehp[1] - ehp[0]) if all(ehp) else None,  # 0 = the worker had no number
        dps_pct=(after["dps"] - dps) / dps * 100 if dps else 0.0,
        res={
            e: float(after[f"{e.title()}Resist"] - before[f"{e.title()}Resist"]) for e in _ELEMENTS
        },
    )


def _no_dps(main: MainSkill | None) -> EngineError | None:
    """Why the resolved main skill gives no DPS, in the words the user sees; None when it
    does, or when nothing was resolved."""
    if main is None:
        return None
    if main.state == "ask":
        return EngineError("pick your main skill", "main_skill")
    if main.state == "missing":
        return EngineError("your main skill is gone, pick another", "main_skill_gone")
    if main.state == "none":
        return EngineError("no damage skill found", "no_skill")
    if main.main.value is None:
        return EngineError("PoB has no DPS number for your main skill", "no_dps")
    return None


def _assumed(own: OwnBuild, missing: Collection[str], jewels: bool) -> dict[str, int]:
    """What an answer rests on that nobody saw in the game (explain.ASSUMED), and how many."""
    a = own.assumed
    said = {
        "passives": a.passives,
        "attributes": a.attributes,
        "unplaced": a.unplaced,
        "gems": a.gems,
        # the set in use must be copied; the other one matters to a tree with passives for it
        "gear": any(missing & set(candidate_slots("Wands", n)) for n in own.spec.weapon_sets),
        "jewels": jewels,
    }
    return {name: int(n) for name, n in said.items() if n}


# On a copied gem: "12 Levels from Gem" when gear adds to it, else "Level: 12"
_GEM_OWN_LEVELS = re.compile(r"^(\d+) Levels? from Gem", re.MULTILINE)
_GEM_LEVEL = re.compile(r"^Level: (\d+)", re.MULTILINE)
# Engine errors about the engine itself, not about the build it was given
_BROKEN = frozenset({"timeout", "crashed", "no_engine"})


def _refusal_code(e: EngineError) -> str:
    """`e` as a refusal the card can explain."""
    if e.code == ILLEGAL_SLOT:  # the words are headless.lua's own
        for words, code in (("one-hand", "needs_one_hander"), ("a bow", "needs_bow")):
            if words in str(e):
                return code
    return e.code or "no_numbers"


def _hand_ids(build_id: str) -> tuple[str, ...]:
    """`build_id`, or for a hand both hands of its weapon set: a guide may list a one-hander
    under either."""
    kind = build_id.rstrip("0123456789")
    number = build_id[len(kind) :]
    hands = (f"Weapon{number}", f"Offhand{number}")
    return hands if kind in ("Weapon", "Offhand") else (build_id,)


def _guide_ids(item: ParsedItem, slots: Sequence[str]) -> tuple[str, ...]:
    """The `.build` ids `item` could be listed under: in the PoB `slots` that were compared, else
    in any weapon set (no number)."""
    if slots:
        return tuple(POB_TO_BUILD[s] for s in slots if s in POB_TO_BUILD)
    ids = [POB_TO_BUILD[s] for s in candidate_slots(item.item_class)]
    ids = ids or ITEM_SLOT_BUILD_IDS.get(item.slot or "", ())[:1]
    return tuple(i.rstrip("0123456789") for i in ids)


def _check_capture_slot(slot: str) -> None:
    if slot not in POB_GEAR_SLOTS and not slot.startswith("Jewel:"):
        raise ValueError(f"Unknown capture slot: {slot}")


def _known_level(level: int | None) -> int | None:
    """A level out of pasted or saved XML; one the game can't have is unknown."""
    return level if level is not None and 1 <= level <= 100 else None


def _sha(xml: str) -> str:
    return hashlib.sha256(xml.encode("utf-8")).hexdigest()


def _jewel_no(slot: str) -> int:
    tail = slot.removeprefix("Jewel:")
    return int(tail) if tail.isdigit() else 0


def _has_class_id(xml: str) -> bool:
    """A save from before classInternalId can be shown, but not edited."""
    spec = active_spec(parse_root(xml).find("Tree"))
    return spec is None or spec.get("classInternalId") is not None


def _tree_class(xml: str, tree: SpecData) -> tuple[str, str | None]:
    """(class, ascendancy) names of the PoB build that `tree` belongs to."""
    build = read_pob_xml(xml)
    return build.class_name, build.ascendancy if tree.ascendancy_internal_id else None


def _tree_nodes(tree: SpecData) -> set[int]:
    return {*tree.nodes, *(n for ns in tree.weapon_sets.values() for n in ns)}


def _without(tree: SpecData, drop: set[int]) -> SpecData:
    return dataclasses.replace(
        tree,
        nodes=tuple(n for n in tree.nodes if n not in drop),
        weapon_sets={
            s: tuple(n for n in ns if n not in drop) for s, ns in tree.weapon_sets.items()
        },
    )


def _can_keep(graph: TreeGraph | None, xml: str, base: SpecData, mine: SpecData) -> bool:
    """Do the stored edits `mine` still make a whole tree on the new PoB tree `base`?"""
    if graph is None or not _has_class_id(xml):
        return False
    if (mine.ascendancy_internal_id, mine.tree_version) != (
        base.ascendancy_internal_id,
        base.tree_version,
    ):
        return False
    class_, ascendancy = _tree_class(xml, base)
    nodes = _tree_nodes(mine)
    if not graph.roots(class_, None) or nodes - graph.nodes.keys():
        return False
    if may_keep_unconnected(graph, nodes | _tree_nodes(base), xml):
        return False  # view only: what hangs together can't be judged
    starts = {n for n in nodes if is_start(graph.nodes[n])}
    if starts - graph.roots(class_, ascendancy):
        return False
    sets = [set(mine.weapon_sets.get(s, ())) for s in (1, 2)]
    main = nodes - sets[0] - sets[1]
    return not any(
        graph.orphans(main | extra, class_, ascendancy) - starts for extra in (set(), *sets)
    )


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


def _code_label(xml: str) -> str:
    """A stored PoB code's name: ascendancy and main skill, else the item set's title."""
    try:
        root = parse_root(xml)
        return _root_label(root) or "Pasted code"
    except (PobCodeError, ValueError):
        return "Pasted code"


def _root_label(root: Any) -> str | None:
    build = root.find("Build")
    attrs = build.attrib if build is not None else {}
    who = attrs.get("ascendClassName") or attrs.get("className") or ""
    if who == "None":
        who = attrs.get("className", "")
    skill = _main_skill(root, attrs.get("mainSocketGroup"))
    if skill:
        return f"{who} {skill}".strip()
    items = root.find("Items")
    for item_set in items.findall("ItemSet") if items is not None else ():
        if item_set.get("id") == items.get("activeItemSet") and item_set.get("title"):
            title = item_set.get("title", "").strip()
            if title and title != "Default":
                return title
    return None


def _mark(value: str | None) -> int | None:
    """A 1-based mark from pasted XML; None for anything int() could choke on."""
    return int(value) if re.fullmatch(r"[0-9]{1,4}", value or "") else None


def _main_skill(root: Any, group: str | None) -> str | None:
    skills = root.find("Skills")
    number = _mark(group)
    if skills is None or number is None:
        return None
    sets = skills.findall("SkillSet")
    active = skills.get("activeSkillSet")
    scope = next((s for s in sets if s.get("id") == active), sets[0] if sets else skills)
    groups = scope.findall("Skill")
    if not 0 < number <= len(groups):
        return None
    main = groups[number - 1]
    gems = [
        g.get("nameSpec")
        for g in main.findall("Gem")
        if g.get("nameSpec") and "SupportGem" not in (g.get("gemId") or "")
    ]
    if not gems:
        return None
    n = _mark(main.get("mainActiveSkill")) or 1
    return gems[n - 1] if n <= len(gems) else gems[0]


def _stored_pin(row: dict[str, Any]) -> str | None:
    """A label only: a number is a position, and the order of stages has changed."""
    pin = json.loads(row["stage_pin"]) if row["stage_pin"] else None
    return pin if isinstance(pin, str) else None


def _ahead(start: int | None, level: int | None) -> int | None:
    """A from-level of the next stage: None once reached, never a past level."""
    return start if start is None or level is None or start > level else None


def _future_ref(ref: GuideRef, level: int | None) -> GuideRef:
    return dataclasses.replace(ref, from_level=_ahead(ref.from_level, level))


def _same_path(a: str | None, b: Path) -> bool:
    return a is not None and os.path.normcase(a) == os.path.normcase(str(b))


@dataclass(frozen=True)
class KnownGuide:
    """A guide in the game's folder, or a pasted one."""

    title: str
    author: str
    stages: int | None  # None: a pasted code isn't opened to list it
    at: str  # ISO: file or import time
    choice: SourceChoice
    used: bool  # the pair asked about follows it


@dataclass(frozen=True)
class _Source:
    """A SourceChoice read and checked before any write."""

    kind: str | None = None
    path: Path | None = None
    snapshot_id: int | None = None
    gear: GearXml | None = None  # a new snapshot to store
    mtime_ns: int | None = None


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


# `decide`'s arguments
_Inputs = tuple[ParsedItem, Character, Guide, UniqueFacts | None, Check | None]
REPORTABLE = 50  # answers kept with what they were worked out from, as many as the list shows


@dataclass(frozen=True)
class _GemDone:
    """The last gem step the player called done, to take back while they are still there."""

    name: str
    gen: int  # pair_gen
    place: Any  # Playing.place then
    build: int | None  # the snapshot it counts on, or None:
    groups: tuple[tuple[PobGem, ...], ...] = ()  # without a PoB build, the gems before it


@dataclass(frozen=True)
class _Answered:
    verdict: Verdict
    inputs: _Inputs | None  # None = not known any more
    builds: tuple[str, ...]  # the XML, and the one without the guide's passives if there was one
    main: SkillDps | None  # the skill the builds must be marked with to give the same numbers


def _own_gems_after(
    held: Sequence[Sequence[PobGem]], change: SkillChange
) -> tuple[tuple[PobGem, ...], ...]:
    """The player's own gems once `change` is done. A skill they had switched off is in now, but
    not its supports. PairError when the gems aren't those the change was made for."""
    on = [i for i, g in enumerate(held) if g and g[0].enabled]  # what the Skills page counts in
    if change.kind == "add_skill":
        name = change.gem.casefold()
        off = next((i for i, g in enumerate(held) if g and g[0].name.casefold() == name), None)
        if off is not None:
            group = (
                dataclasses.replace(held[off][0], enabled=True),
                *(dataclasses.replace(g, enabled=False) for g in held[off][1:]),
            )
            return (*held[:off], group, *held[off + 1 :])
    elif change.group is not None and change.group < len(on):
        change = dataclasses.replace(change, group=on[change.group])
    edit = gem_edit(held, change, None)  # no level: as high as the character can use
    if edit is None:
        raise PairError("stale_card", "Your gems changed. Look again.")
    return edit_groups(held, (edit,))


def _one(call: Callable[..., Any], *args: Any, **how: Any) -> Generator[None, None, Any]:
    """One PoB call as the work of _pob_steps."""
    result = call(*args, **how)
    yield
    return result


def _plain_rare(item: ParsedItem, lines: Sequence[str]) -> str:
    """A rare on `item`'s base: its implicits and `lines`."""
    text = ["Rarity: Rare", "New Item", item.base, "--------"]
    text += [f"Item Level: {item.item_level or 1}", "--------"]
    if item.implicits:
        text += [*(f"{m.text} (implicit)" for m in item.implicits), "--------"]
    return "\n".join([*text, *lines])


def _gist(verdict: Verdict) -> tuple[Any, ...]:
    return verdict.answer and verdict.answer.outcome, verdict.slot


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
        path = db_path if db_path is not None else db.default_db_path()
        self._db = db.open(path)
        db.migrate(self._db)
        self._kept_guides = Path(path).parent / "replaced-guides"
        self._prices = PriceService(lambda: db.open(path), league=self.get_setting("prices.league"))
        self._engine = EngineManager(Path(engine_root) if engine_root else None)
        self._config_ini = Path(config_ini) if config_ini else config_ini_path()
        self._buildplanner = Path(buildplanner) if buildplanner else buildplanner_dir()
        own_log = self.get_setting("log.path")
        log = Path(client_log or own_log) if client_log or own_log else find_client_log()

        self._roster: dict[str, Path] = {}
        self._config_sig: tuple[int, int] | None = None
        self._families: list[Family] = []
        self._guide_sig: tuple | None = None
        self._stage_ids: dict[str, int] = {}
        self._last_card: CardResult | None = None
        self._answers: dict[tuple[int | None, str], _Answered] = {}  # by character and item text
        self._deaths: Counter[str] = Counter()  # this session, per character
        self._playing = Playing()  # who the log shows, fed own characters' events only
        self._gem_done: _GemDone | None = None
        self._pair: dict[str, Any] | None = None  # the active pair's row (the user's choice)
        self._pair_gen = 0  # bumped on every change of pair or source
        self._cleared_gen = 0  # bumped by a tree edit or hidden old gear: running results drop
        # Bumped by worn-gear and quest writes. Apart from _cleared_gen: those must not throw
        # away a running stats or page refresh.
        self._gear_gen = 0
        self._notes_gen = 0  # bumped by a calibration and by the price settings: only cards drop
        self._autofilled: tuple[Any, ...] | None = None  # what the quests were last filled for
        self._pair_state = PairState("none_saved", None, None, ())
        self._state_seq = self._stored_seq = 0
        self._code_labels: dict[int, str] = {}  # snapshot id -> label; snapshots never change
        self._live = LiveState()
        self._pob_builds = Path(pob_builds) if pob_builds else None
        self._mine: dict[str, Any] | None = None  # the active pair's snapshot (without the xml)
        self._own: tuple[TreeLayout, tuple[Any, ...], OwnBuild | None] | None = None
        self._worn_cache: tuple[int, dict[str, str]] | None = None
        self._capture_skipped: set[str] = set()
        self._pasted_guide: Family | None = None
        # The engine: one client, owned here, created on the first PoB check. _engine_lock
        # serialises load/compare; lock order is _lock, then _engine_lock, never the reverse
        # (nothing takes _lock while holding _engine_lock), and a slow PoB
        # call cannot stall tick() or live_state() on the UI thread.
        self._engine_lock = threading.Lock()
        self._client: EngineClient | None = None
        self._rankings: dict[tuple[Any, ...], Ranking] = {}  # best_stats, of one build only
        self._weakest: tuple[Any, WeakSlot | None] = (None, None)  # and what it was worked out for
        # what passives add: the build it is for, then nodes -> score
        self._node_gains: tuple[Any, dict[tuple[int, ...], float]] = (None, {})
        self._loaded: tuple[str, bool] | None = None  # (sha of the loaded xml, legacy_tree)
        self._loaded_stats: dict[str, Any] = {}  # what client.load() returned for `_loaded`
        # sha of the newest composed build and of the one `_stats` is about
        self._want_sha: str | None = None
        self._stats_sha: str | None = None
        # (pair_gen, slot -> (item text, PoB's own numbers for it)) of the last load: in memory only
        self._item_values: tuple[int, dict[str, tuple[str, dict]]] = (0, {})
        self._stats: BuildStats | None = None  # G1 cache, filled by the engine loads
        self._stats_error: str | None = None
        # (sha of the composed xml, its skills): written under _engine_lock
        self._listing: dict[str, mainskill.Listing] = {}  # by build, the last two
        # (pair_gen, cleared_gen, the resolved main skill): see _main_now()
        self._main: tuple[int, int, MainSkill] | None = None
        self._stats_landed = False  # a new result arrived since the last tick()
        self._page = PageData()  # filled by refresh_page_data()
        self._page_published: int | None = None  # pair_gen of the last refreshed page
        # One refresh at a time, so an older read never lands last. Lock order: before _lock.
        self._refresh_lock = threading.Lock()
        self._guide_files = threading.Lock()  # held while guide files are written; before _lock
        self._layout: tuple[tuple[int, int] | None, TreeLayout] | None = None  # (file sig, layout)
        self._sids: tuple[TreeLayout, dict[str, int]] | None = None  # string id index of _layout
        self._replay = Replay()  # passive allocations from the log, folded event by event
        self._graph: tuple[TreeLayout, TreeGraph] | None = None  # path graph of _layout
        self._layout_tried: str | None = None  # engine version ensure_tree_layout ran for
        self._closed = False
        self._session = uuid.uuid4().hex  # "once a session" rules (calibration_due)

        self._tailer: Tailer | None = None
        self._cursor: dict[str, Any] = {}
        # log_events ids: a line counts once, whichever process stored it first
        self._seen: set[int] = set()  # read by this process
        self._folded_id = 0  # newest one already in _playing and _replay
        self._refresh_config()
        self._refresh_guides()
        self._load_pair()
        cursor = self.get_setting(_CURSOR_KEY) or {}
        self._tailer = self._make_tailer(log, cursor) if log else None
        self._signal_char = self._last_signal_char()
        self._poll(session=False)
        self._fold_stored_events()
        self._start_id = self._folded_id  # later deaths happened in this session
        self._live = self._compute_live()
        self._refresh_pair_state()

    # -- public API ---------------------------------------------------------------------

    @property
    def log_found(self) -> bool:
        return self._tailer is not None and self._tailer.path.exists()

    @property
    def log_path(self) -> Path | None:
        return self._tailer.path if self._tailer else None

    def tick(self) -> bool:
        """Poll the log, pick up changed guide/config files and re-stat the active pair's files.
        True if the LiveState or the PairState changed. Never imports a save."""
        gen = self._pair_gen
        scan = self._scan_guides()
        with self._lock:
            self._refresh_config()
            self._apply_guides(scan, gen)
            place = self._playing.place
            self._poll(session=True)
            new = self._compute_live()
            # the questions and rewards go by the place, also before the log names anyone
            moved = place is not self._playing.place
            changed = new != self._live or self._stats_landed or moved
            self._stats_landed = False
            self._live = new
            self._autofill_due()
            before = self._pair_state
        self._refresh_pair_state()
        return changed or self._pair_state != before

    def live_state(self) -> LiveState:
        with self._lock:
            return self._live

    def run_db(self, work: Callable[[sqlite3.Connection], T]) -> T:
        """`work` on the app's own connection, one caller at a time. For tables core knows
        nothing about, such as the saved AI chats. Keep it short: tick() waits for it."""
        with self._lock:
            return work(self._db)

    # -- saved pairs (docs/design/tracked-pairs.md) --------------------------------------

    def pair_state(self) -> PairState:
        """Cached by tick() and by every pair write; no file IO."""
        with self._lock:
            return self._pair_state

    def list_pairs(self) -> list[Pair]:
        """Every pair by name. Stats their files: call it off the UI thread."""
        with self._lock:
            rows = pairs.pair_rows(self._db)
        return [self._labelled(pairs.to_pair(r)) for r in rows]

    def create_pair(
        self,
        character: str,
        build: SourceChoice | None = None,
        guide: SourceChoice | None = None,
        name: str | None = None,
        activate: bool = False,
    ) -> Pair:
        """A new saved pair; `character` may be typed. Nothing is stored if anything fails.
        Reads files: off the UI thread. Raises PairError or PobCodeError."""
        with self._lock:
            typed = character.strip()
            character = next((n for n in self._roster if n.casefold() == typed.casefold()), typed)
        new_build = self._read_source(build, "mine") if build else _Source()
        new_guide = self._read_source(guide, "guide") if guide else _Source()
        with self._lock:
            own = self._own_names()
            with pairs.transaction(self._db):
                pair_id = pairs.create_pair(self._db, character, name)
                if build:
                    pairs.set_build(self._db, pair_id, *self._build_columns(new_build))
                if guide:
                    pairs.set_guide(self._db, pair_id, *self._guide_columns(new_guide))
                if activate:
                    pairs.activate_pair(self._db, pair_id)
            if self._own_names() != own:
                self._rebuild_tracking()
            if activate:
                self._load_pair(switched=True)
        self._refresh_pair_state()
        return self._pair_object(pair_id)

    def rename_pair(self, pair_id: int, name: str) -> Pair:
        with self._lock:
            pairs.rename_pair(self._db, pair_id, name)
            self._reload_row()
        self._refresh_pair_state()
        return self._pair_object(pair_id)

    def set_pair_build(self, pair_id: int, build: SourceChoice | None) -> Pair:
        """None = captured gear only. The same source again is a no-op (Sync re-reads a save).
        Reads files: off the UI thread."""
        return self._save_sources(pair_id, build=build)

    def set_pair_guide(self, pair_id: int, guide: SourceChoice | None) -> Pair:
        """`code` or `planner`; None = the game's own .build. A change clears the stage pin."""
        return self._save_sources(pair_id, guide=guide)

    def set_pair_sources(
        self, pair_id: int, build: SourceChoice | None, guide: SourceChoice | None
    ) -> Pair:
        """Both sources in one transaction: if either fails, neither is stored."""
        return self._save_sources(pair_id, build=build, guide=guide)

    def set_stage_pin(self, pin: int | str | None, *, pair_gen: int | None = None) -> None:
        """Compare against this stage of the active pair's guide (its label); None follows the
        character. `pair_gen` is the page's: PairError("stale_card") and nothing written if the
        pair or guide changed since."""
        with self._lock:
            if pair_gen is not None and pair_gen != self._pair_gen:
                raise PairError("stale_card", "Stage was for another pair")
            pairs.set_stage_pin(self._db, _clean_pin(pin))
            self._reload_row()
            self._live = self._compute_live()
            self._last_card = None  # judged for the other stage
            self._stats_landed = True  # the next tick() reports the change
        self._refresh_pair_state()

    def activate_pair(self, pair_id: int) -> PairState:
        """The user's choice of what to follow. No file IO under the lock, no engine."""
        with self._lock:
            if self._pair is None or self._pair["id"] != pair_id:
                pairs.activate_pair(self._db, pair_id)
                self._load_pair(switched=True)
        self._refresh_pair_state()
        return self.pair_state()

    def confirm_playing(self) -> PairState:
        """The user says "I'm on the chosen character": holds until the log names another."""
        with self._lock:
            if self._pair is not None:
                self._playing.assume(self._pair["character"])
                self._live = self._compute_live()
                self._stats_landed = True
        self._refresh_pair_state()
        return self.pair_state()

    def delete_pair(self, pair_id: int) -> PairState:
        """Only the pair goes. Deleting the active one leaves nothing active."""
        with self._lock:
            active = self._pair is not None and self._pair["id"] == pair_id
            pairs.delete_pair(self._db, pair_id)
            if active:
                self._load_pair(switched=True)
        self._refresh_pair_state()
        return self.pair_state()

    def detected_characters(self) -> list[DetectedCharacter]:
        with self._lock:
            return pairs.detected_characters(self._db, self._roster, self._playing.current)

    def list_build_sources(self) -> list[SourceInfo]:
        """Saves (newest first), stored pasted codes, .build files. Off the UI thread."""
        out = []
        for path in self.list_my_build_saves():
            if (mtime := save_mtime(path)) is None:
                continue  # gone since the listing
            at = file_date(mtime / 1e9)
            out.append(SourceInfo("save", path.stem, path, None, None, at))
        return out + self._code_sources("mine") + self._planner_sources()

    def list_guide_sources(self) -> list[SourceInfo]:
        """Stored guide codes, then .build files. Off the UI thread."""
        return self._code_sources("guide") + self._planner_sources()

    def known_guides(self, pair_id: int | None = None) -> list[KnownGuide]:
        """The guides the app can already read, one row each: the one `pair_id` follows first,
        then the newest. Off the UI thread."""
        files = {s.path: s for s in self._planner_sources()}
        codes = self._code_sources("guide")
        with self._lock:
            row = pairs.pair_row(self._db, pair_id) if pair_id is not None else None
            by_code = row["guide_snapshot_id"] if row and row["guide_kind"] == "code" else None
            file = self._guide_file(row) if row else None
            used = self._planner_family(file) if file is not None else None
            out = [
                KnownGuide(
                    download.guide_title(f),
                    f.author,
                    download.stage_count(f),
                    max(files[s.build.path].at or "" for s in f.stages),
                    SourceChoice("planner", path=f.stages[0].build.path),
                    used is not None and f.key == used[0].key,
                )
                for f in self._families
                if all(s.build.path in files for s in f.stages)
            ]
        for c in codes:
            choice = SourceChoice("code", snapshot_id=c.snapshot_id)
            used_code = c.snapshot_id == by_code
            out.append(KnownGuide(c.label, "", None, c.at or "", choice, used_code))
        out.sort(key=lambda g: g.at, reverse=True)
        return sorted(out, key=lambda g: not g.used)

    def guide_downloads(self) -> list[GuideDownload]:
        """Guides waiting in the Downloads folder, newest first. Off the UI thread."""
        return download.find_downloads(folders.downloads_dir(), self._buildplanner)

    def describe_guide(self, files: Sequence[Path]) -> GuideDownload:
        """What the player dropped or picked. Off the UI thread. Raises PairError."""
        try:
            return download.describe(files, self._buildplanner)
        except download.GuideFileError as e:
            raise PairError("bad_guide", str(e)) from e

    def add_guide(
        self, files: Sequence[Path], *, replace: bool = False, pair_id: int | None = None
    ) -> AddedGuide:
        """Put a downloaded guide in the game's BuildPlanner folder, and let `pair_id` follow it.
        An older copy of it goes only with `replace`: PairError("guide_there") otherwise. Its
        files are kept in the app's folder, and a stage set by hand stays. Off the UI thread."""
        folder = self._buildplanner or buildplanner_home()
        if folder is None:
            raise PairError(
                "no_game_folder", "Can't find the game's folder. Start Path of Exile 2 once first."
            )
        stamp = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
        with self._guide_files:  # two adds at once would undo each other; close() waits for it
            if self._closed:
                raise PairError("closed", "poe-coach is closing.")
            try:
                content = download.read_guide_files(files)
                main = download.main_family(content)
                todo = download.plan(content, folder, download.is_whole(files))
                if todo.old and not replace:
                    raise PairError("guide_there", "You have an older copy of this guide.")
                with self._lock:  # decided on the files as they are now
                    follows = pair_id is not None and self._follows(pair_id, todo.there)
                    moved = self._pairs_on(todo.old)
                at = download.newest(files)
                download.place(content, folder, todo, self._kept_guides / stamp, at)
            except download.GuideFileError as e:
                raise PairError("bad_guide", str(e)) from e
            self._buildplanner = folder
            gen = self._pair_gen
            scan = self._scan_guides()
            with self._lock:
                families = scan[1] if scan else self._families
                with pairs.transaction(self._db):
                    for id_, side, stored, name in moved:
                        if not stored.exists():
                            pairs.follow_file(self._db, id_, side, folder / name)
                self._reload_row()
                self._apply_guides(scan, gen)
            first = folder / todo.names[main.stages[0].build.path.name]
            found = self._planner_family(first, families)
            family = found[0] if found else main
            path = family.stages[0].build.path if found else first
            if pair_id is not None and not follows:
                self.set_pair_guide(pair_id, SourceChoice("planner", path=path))
        self._refresh_pair_state()
        title = download.guide_title(family)
        return AddedGuide(path, title, download.stage_count(family), pair_id is not None)

    def _guide_file(self, row: Any) -> Path | None:
        """The `.build` that gives pair `row` its guide: the one chosen, or while none is, its
        build's or the one selected in the game. Call with the lock held."""
        if row["guide_kind"] is not None:
            return Path(row["guide_path"]) if row["guide_kind"] == "planner" else None
        if row["build_kind"] == "planner":
            return Path(row["build_path"])
        return self._roster.get(row["character"])

    def _pairs_on(self, files: Mapping[Path, str]) -> list[tuple[int, str, Path, str]]:
        """(pair, "guide" | "build", the file, what `files` has for it) for every pair that uses
        one of `files`. Call with the lock held."""
        out = []
        for row in pairs.pair_rows(self._db):
            used = {"guide": self._guide_file(row)}
            if row["build_kind"] == "planner":
                used["build"] = Path(row["build_path"])
                if row["guide_kind"] is None:
                    del used["guide"]  # it follows the build
            for side, path in used.items():
                found = self._planner_family(path) if path is not None else None
                used_file = found[1].build.path if found else None
                for file, instead in files.items():
                    if used_file is not None and _same_path(str(used_file), file):
                        out.append((row["id"], side, used_file, instead))
        return out

    def _follows(self, pair_id: int, guide: Family | None) -> bool:
        """Call with the lock held."""
        path = self._guide_file(pairs.pair_row(self._db, pair_id))
        found = self._planner_family(path) if path is not None else None
        if found is None or guide is None:
            return False
        return any(_same_path(str(s.build.path), found[1].build.path) for s in guide.stages)

    def _code_sources(self, role: str) -> list[SourceInfo]:
        with self._lock:
            return [
                dataclasses.replace(s, label=self._label_of_code(s.snapshot_id))
                for s in pairs.stored_codes(self._db, role)
            ]

    def _planner_sources(self) -> list[SourceInfo]:
        gen = self._pair_gen
        scan = self._scan_guides()
        with self._lock:
            self._apply_guides(scan, gen)
            paths = [s.build.path for f in self._families for s in f.stages]
            labels = {p: self._planner_label(p) for p in paths}
        out = []
        for path, label in labels.items():
            if (mtime := save_mtime(path)) is None:
                continue
            at = file_date(mtime / 1e9)
            out.append(SourceInfo("planner", label or path.stem, path, None, None, at))
        return out

    def _label_of_code(self, snapshot_id: int) -> str:
        """Call with the lock held."""
        if snapshot_id not in self._code_labels:
            row = self._db.execute(
                "SELECT xml FROM snapshots WHERE id = ?", (snapshot_id,)
            ).fetchone()
            self._code_labels[snapshot_id] = (
                _code_label(row["xml"]) if row and row["xml"] else "Pasted code"
            )
        return self._code_labels[snapshot_id]

    def _planner_family(
        self, path: Path, families: list[Family] | None = None
    ) -> tuple[Family, Stage] | None:
        """The scanned guide family holding this .build, matched by full path, then name."""
        families = self._families if families is None else families
        stages = [(f, s) for f in families for s in f.stages]
        for fam, stage in stages:
            if _same_path(str(stage.build.path), path):
                return fam, stage
        return next(((f, s) for f, s in stages if _same_file(s.build.path, path)), None)

    def _planner_label(self, path: Path) -> str | None:
        found = self._planner_family(path)
        if found is None:
            return None
        fam, stage = found
        title = stage.build.name.removeprefix(stage.label).lstrip(" -:|")
        if title == stage.build.name:  # the stage isn't a prefix of the name
            return stage.build.name or None
        return f"{title or fam.author or 'Guide'} · {stage.label}"

    def _labelled_source(self, source: PairSource | None) -> PairSource | None:
        """Call with the lock held."""
        if source is None:
            return None
        if source.kind == "code":
            return dataclasses.replace(source, label=self._label_of_code(source.snapshot_id))
        if source.kind == "planner" and (label := self._planner_label(source.path)):
            return dataclasses.replace(source, label=label)
        return source

    def _labelled(self, pair: Pair) -> Pair:
        with self._lock:
            return dataclasses.replace(
                pair,
                build=self._labelled_source(pair.build),
                guide=self._labelled_source(pair.guide),
            )

    def _pair_object(self, pair_id: int) -> Pair:
        with self._lock:
            row = pairs.pair_row(self._db, pair_id)
        return self._labelled(pairs.to_pair(row))

    def _refresh_pair_state(self) -> None:
        """Re-read the pairs and stat the active one's files (outside the lock)."""
        with self._lock:
            if self._closed:
                return
            rows = pairs.pair_rows(self._db)
            playing = self._playing.current
            remade = self._remade()
            self._state_seq += 1
            seq = self._state_seq
        state = dataclasses.replace(pairs.pair_state(rows, playing), remade=remade)
        with self._lock:
            if seq < self._stored_seq or self._closed:  # a newer refresh already landed
                return
            if state.pair is not None:
                state = dataclasses.replace(state, pair=self._labelled(state.pair))
            self._pair_state, self._stored_seq = state, seq

    def _remade(self) -> bool:
        """Is there something of the old character left to ask about? Call with the lock held."""
        cid = self._character_id()
        if cid is None:
            return False
        if self._db.execute(
            "SELECT 1 FROM evaluations WHERE character_id = ? AND stale = 1", (cid,)
        ).fetchone():
            return True
        if ownstore.has_stale(self._db, cid):
            return True
        old = self._db.execute(
            "SELECT slot FROM captured_gear WHERE character_id = ? AND stale = 1", (cid,)
        ).fetchall()
        return bool(old) and not self._visible_captures().keys().isdisjoint(r["slot"] for r in old)

    def answer_remade(self, clear: bool, pair_gen: int | None = None) -> None:
        """The answer to PairState.remade. `clear` hides the old character's captured gear and
        item checks (nothing is deleted), else they stay. `pair_gen` as for clear_captured."""
        with self._lock:
            with pairs.transaction(self._db):
                if pair_gen is not None and pair_gen != self._pair_gen:
                    raise PairError("stale_card", "Page was for another pair")
                cid = self._character_id()
                if cid is None:
                    return
                for table in ("captured_gear", "evaluations"):
                    self._db.execute(
                        f"UPDATE {table} SET stale = ? WHERE character_id = ? AND stale = 1",
                        (2 if clear else 0, cid),
                    )
                ownstore.settle_stale(self._db, cid, keep=not clear)
            if self._mine is None and self._own_build() is not None:
                self._gear_gen += 1  # until now the old gear counted as not copied
            if clear:
                self._capture_skipped.clear()
                self.setup_again()
                # not _pair_gen: that would refuse open pages and a capture walk
                self._cleared_gen += 1
                self._stats = self._stats_error = None  # computed with the hidden gear
                self._last_card = None
            self._stats_landed = True  # the next tick() reports the change
        self._refresh_pair_state()

    def _reload_row(self) -> None:
        row = pairs.active_row(self._db)
        self._pair = dict(row) if row else None

    def _load_pair(self, *, switched: bool = False, keep_capture: bool = False) -> None:
        """Load what the active pair names. DB only: callers hold the lock."""
        self._reload_row()
        sid = self._pair["build_snapshot_id"] if self._pair else None
        row = (
            self._db.execute(
                "SELECT id, sha256, source, taken_at, build_name, level FROM snapshots "
                "WHERE id = ?",
                (sid,),
            ).fetchone()
            if sid is not None
            else None
        )
        self._mine = dict(row) if row else None
        self._worn_cache = None
        self._load_pasted_guide()
        if self._pair:
            self._claim_placeholder(self._pair["character_id"])
        if not switched:
            return
        self._pair_gen += 1
        self._stats = self._stats_error = None
        self._page = PageData(pair_gen=self._pair_gen)
        self._last_card = None
        if not keep_capture:
            self._capture_skipped.clear()
            self.set_setting("capture.active", False)
        self._live = self._compute_live()
        self._stats_landed = True  # the next tick() reports the change

    def _mismatch(self) -> bool:
        """The log shows a character other than the chosen one."""
        current = self._playing.current
        return self._pair is not None and current not in (None, self._pair["character"])

    def _record_refusal(self) -> PairError | None:
        """Why nothing from the game may be recorded now. Call with the lock held."""
        if self._pair is None:
            return PairError("no_pair", "Choose a pair first.")
        if self._mismatch():
            return PairError("other_character", "You're on another character.")
        return None

    def _read_source(self, choice: SourceChoice, role: str) -> _Source:
        """Read and check a choice before anything is written. `role` is mine | guide."""
        bad = PairError("bad_source", "Choose a file or paste a code.")
        kinds = ("save", "code", "planner") if role == "mine" else ("code", "planner")
        given = [x for x in (choice.path, choice.code, choice.snapshot_id) if x is not None]
        if choice.kind not in kinds or len(given) != 1:
            raise bad
        if choice.kind == "save":
            if choice.path is None:
                raise bad
            path = Path(choice.path)
            read = read_save(path)
            unreadable = PairError("unreadable_save", "Can't read that save file.")
            if read is None:
                raise unreadable
            try:
                read_pob_xml(read.gear.xml)
            except PobCodeError as e:
                raise unreadable from e
            return _Source("save", path, None, read.gear, read.mtime_ns)
        if choice.kind == "planner":
            if choice.path is None:
                raise bad
            path = Path(choice.path)
            gen = self._pair_gen
            scan = self._scan_guides()
            there = save_mtime(path) is not None
            with self._lock:
                self._apply_guides(scan, gen)
                # a dropped scan is still what the folder held when the user chose
                if not there or self._planner_family(path, scan[1] if scan else None) is None:
                    raise bad
            return _Source("planner", path)
        if choice.snapshot_id is not None:
            with self._lock:
                row = self._db.execute(
                    "SELECT 1 FROM snapshots WHERE id = ? AND role = ? AND source = 'code'",
                    (choice.snapshot_id, role),
                ).fetchone()
            if row is None:
                raise bad
            return _Source("code", snapshot_id=choice.snapshot_id)
        if choice.code is None:
            raise bad
        gear = PobCodeSource(choice.code).fetch()
        if gear is None:
            raise PobCodeError("Paste a PoB code first.")
        read_pob_xml(gear.xml)
        if role == "guide" and pob_guide_family(gear.xml) is None:
            raise PobCodeError("That PoB build has no item sets to use as a guide.")
        return _Source("code", gear=gear)

    def _same_source(self, row: Any, role: str, choice: SourceChoice | None) -> bool:
        """True when the pair already has this choice. Call with the lock held."""
        prefix = "build" if role == "mine" else "guide"
        kind = row[f"{prefix}_kind"]
        if choice is None or choice.kind != kind:
            return choice is None and kind is None
        if kind in ("save", "planner"):
            return choice.path is not None and _same_path(row[f"{prefix}_path"], Path(choice.path))
        sid = row[f"{prefix}_snapshot_id"]
        if choice.snapshot_id is not None:
            return choice.snapshot_id == sid
        try:
            gear = PobCodeSource(choice.code or "").fetch()
        except PobCodeError:
            return False
        stored = self._db.execute("SELECT sha256 FROM snapshots WHERE id = ?", (sid,)).fetchone()
        return gear is not None and stored is not None and stored["sha256"] == gear.sha256

    def _save_sources(self, pair_id: int, build: Any = _KEEP, guide: Any = _KEEP) -> Pair:
        with self._lock:
            row = pairs.pair_row(self._db, pair_id)
            if build is not _KEEP and self._same_source(row, "mine", build):
                build = _KEEP
            if guide is not _KEEP and self._same_source(row, "guide", guide):
                guide = _KEEP
        new_build = self._read_source(build, "mine") if build not in (_KEEP, None) else _Source()
        new_guide = self._read_source(guide, "guide") if guide not in (_KEEP, None) else _Source()
        if build is _KEEP and guide is _KEEP:
            return self._pair_object(pair_id)
        with self._lock:
            with pairs.transaction(self._db):
                pairs.pair_row(self._db, pair_id)
                if build is not _KEEP:
                    pairs.set_build(self._db, pair_id, *self._build_columns(new_build))
                if guide is not _KEEP:
                    pairs.set_guide(self._db, pair_id, *self._guide_columns(new_guide))
            self._apply_source_change(pair_id)
        self._refresh_pair_state()
        return self._pair_object(pair_id)

    def _apply_source_change(self, pair_id: int) -> None:
        if self._pair is not None and self._pair["id"] == pair_id:
            self._load_pair(switched=True, keep_capture=True)

    def _build_columns(self, src: _Source) -> tuple:
        """set_build's (kind, path, snapshot_id, mtime_ns), storing a new import first."""
        sid = src.snapshot_id
        if src.gear is not None:
            sid = self._insert_snapshot(src.gear, "mine", src.path, src.mtime_ns)
        return src.kind, src.path, sid, src.mtime_ns

    def _guide_columns(self, src: _Source) -> tuple:
        """set_guide's (kind, path, snapshot_id). A guide code is stored once per XML."""
        sid = src.snapshot_id
        if src.gear is not None:
            row = self._db.execute(
                "SELECT id FROM snapshots WHERE role = 'guide' AND sha256 = ?", (src.gear.sha256,)
            ).fetchone()
            sid = row["id"] if row else self._insert_snapshot(src.gear, "guide", None, None)
        return src.kind, src.path, sid

    def _insert_snapshot(
        self, gear: GearXml, role: str, path: Path | None, mtime_ns: int | None
    ) -> int:
        build = read_pob_xml(gear.xml)
        if role == "guide":
            name = "Pasted guide"
        else:
            name = path.stem if path else "Pasted code"
        return self._db.execute(
            "INSERT INTO snapshots (source, taken_at, xml, role, origin_path, origin_mtime_ns, "
            "sha256, build_name, level, tree_version, seq) "
            f"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {pairs.NEXT_SEQ})",
            (
                "import" if path else "code",
                datetime.now(UTC).isoformat(timespec="seconds"),
                gear.xml,
                role,
                str(path) if path else None,
                mtime_ns,
                gear.sha256,
                name,
                _known_level(build.level),
                build.tree_version,
            ),
        ).lastrowid

    def guide_position(self) -> tuple[Stage, Stage | None] | None:
        """(current stage, next base stage or None) of the active character's guide; read-only."""
        with self._lock:
            found = self._current_family_stage(self._live)
        if found is None:
            return None
        fam, cur = found
        return cur, next_stage(fam, cur)

    def character_slots(self) -> list[SlotView]:
        """One row per worn slot (G2), no engine. The capture slots are always listed; the
        others (Ring 3, charms, flasks, weapon set 3) only when an item is known. Per slot the
        newer source wins: an import hides (never deletes) the older captures of the slots it
        supplies."""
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
                item = _shown(raw)  # PoB's own text has no base or mods until rewritten
                guide: GuideRef | None = None
                hit: list[str] = []
                missing: list[str] = []
                if item is not None and found is not None:
                    fam, stage = found
                    build_id = POB_TO_BUILD[slot]
                    if item.rarity.upper() == "UNIQUE":
                        ref = guide_status(fam, stage, build_id, item.name, level)
                        guide = _future_ref(ref, level)
                    elif not item.unidentified and (gs := self._guide_slot(stage, build_id, level)):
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
    def _guide_slot(stage: Stage, build_id: str, level: int | None) -> Slot | None:
        """The guide's row for this slot at this level; None if no row covers it."""
        return next(
            (
                s
                for s in stage.build.slots
                if s.slot == build_id
                and (
                    level is None
                    or not s.level_interval
                    or s.level_interval[0] <= level <= s.level_interval[1]
                )
            ),
            None,
        )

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

    def _stage_pin(self) -> str | None:
        return _stored_pin(self._pair) if self._pair else None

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
                    priorities=tuple(p.text_raw for p in priorities(s)),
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

    def last_card(self) -> CardResult | None:
        with self._lock:
            card = self._last_card
            if card and card.basis != self.verdict_basis:  # its verdict is out of date
                return None
            return card

    def evaluate_item_text(self, text: str) -> CardResult:
        """The fast card, without PoB: what the item is and what the guide says. A gear card has
        no answer yet (`verdict.answer` None): call check_item next."""
        with self._lock:
            self._autofill_due()  # a copy can come before the tick that would do it
            result = dataclasses.replace(
                self._evaluate(text),
                pair_gen=self._pair_gen,
                item_text=text,
                basis=self.verdict_basis,
            )
            self._last_card = result
            return result

    def check_item(self, text: str, result: CardResult) -> CardResult:
        """The answer for a VERDICT card from `evaluate_item_text(text)`, from PoB's numbers
        (decision-engine plan §1). Blocking (loads the build into the engine on the first call
        and whenever the build, an override or the act changed): call it off the UI thread, as the
        card does for evaluate_item_text. It never holds the services lock while PoB works, so
        tick() and live_state() stay instant. Any engine or build problem gives "Can't tell" with
        the reason, never an exception."""
        item = parse_item(text)
        if result.status is not CardStatus.VERDICT or not isinstance(item, ParsedItem):
            return result
        if result.verdict is None or result.verdict.answer is not None:  # answered without PoB
            return result
        with self._lock:
            gen, cleared = self._pair_gen, self._cleared_gen
            if result.pair_gen != gen:  # made for another pair or build
                return result
            xml, why, code = self._build_for_engine()
            own = self._own_build()
            missing = self._not_copied(own)
            # without the guide's passives, if there are any: both must agree on better or worse
            logged = self._compose(logged_only=True) if xml and own and own.logged else None
            jewels = own is not None and self._has_sockets(own)
            # Taken now so the final card names the item the numbers were computed against.
            worn = self._worn_items()
            snapshot = self._gear_ref(self._mine) if self._mine else None
        slots: tuple[str, ...] = ()
        if xml is None:  # "incomplete": copied gear, but no tree or level to put it on
            no_build = code in ("no_build", "incomplete")
            check = Check(refusal="no_build" if no_build else "bad_build")
        elif unseen := tuple(s for s in BODY_SLOTS if s in missing):
            hands = candidate_slots("Wands", 1)
            check = Check(
                refusal="not_copied", unseen=(*(s for s in hands if s in missing), *unseen)
            )
        elif own is not None and own.too_little:
            check = Check(refusal="passives")
        else:
            try:
                asked = (text, item.item_class, result.candidate_slots[:1], gen, cleared)
                seen = None
                if logged:  # first, so that the engine keeps the build the page shows
                    try:
                        seen, _ = self._run_pob(logged, *asked)
                    except EngineError as e:
                        if e.code in _BROKEN:
                            raise
                        log.info("no numbers for the passives in the log alone: %s", e)
                        seen = Check(refusal="passives")
                check, slots = self._run_pob(xml, *asked)
                version = self._engine.status().active_version
                check = dataclasses.replace(check, engine_version=version, logged=seen)
                if own is not None:
                    weapon_set = check.deltas[0].weapon_set if check.deltas else None
                    hands = candidate_slots("Wands", weapon_set or 1)
                    unseen = tuple(s for s in dict.fromkeys((*hands, *slots)) if s in missing)
                    check = dataclasses.replace(
                        check,
                        refusal="not_copied" if unseen else None,
                        unseen=unseen,
                        assumed=_assumed(own, missing, jewels),
                    )
            except EngineError as e:
                why, check = str(e), Check(refusal=_refusal_code(e))
            except (KeyError, TypeError, ValueError) as e:  # a reply we don't understand
                why, check = f"unexpected PoB reply: {e!r}", Check(refusal="no_numbers")
        if check.refusal:
            log.info("no numbers for a copied item (%s): %s", check.refusal, why)
        with self._lock:
            # Checked under the lock: close() takes it to shut the database, so it can't slip in
            # between this check and the writes below.
            # close() ran during the check (the database is gone), or the user switched
            # or cleared the old gear it was compared with
            if self._closed or result.basis != self.verdict_basis:
                if self._last_card is result:  # nor may Show last card call it current
                    self._last_card = None
                return result
            inputs = self._inputs(item, check, slots, worn, snapshot)
            verdict = self._judge(inputs)
            judged = (item, check, slots, worn, snapshot, xml)
            card = dataclasses.replace(result, verdict=verdict, judged=judged)
            self._keep_answer(text, verdict, inputs, tuple(b for b in (xml, logged) if b))
            # A weapon's buttons must save into the set that was compared.
            if slots and slots[0].startswith("Weapon "):
                card = dataclasses.replace(card, candidate_slots=slots)
            self._remember(text, item, verdict, update=True)  # the fast card's row gets the answer
            if self._last_card is result:  # a newer copy may have replaced it meanwhile
                self._last_card = card
            return card

    def show_again(self, card: CardResult) -> bool:
        """The UI shows a card it kept: that is the last card now, as after a fresh copy. False,
        and nothing changed, when what it was judged against has changed since."""
        with self._lock:
            if self._closed or card.basis != self.verdict_basis:
                return False
            self._last_card = card
            return True

    def _is_current(self, card: CardResult) -> bool:
        return not self._closed and self._last_card is card and card.basis == self.verdict_basis

    def finish_checks(self, card: CardResult) -> CardResult:
        """The certainty checks for the card check_item returned (`answer.checks_done` False): the
        same answer, with what would change it. Blocking, off the UI thread; at most 4 PoB calls.
        A new copy or a changed build ends it, and `card` comes back as it was."""
        if not card.judged or card.verdict.answer.checks_done:
            return card
        item, check, slots, worn, snapshot, xml = card.judged
        text, first = card.item_text, card.verdict.answer
        try:
            done = self._pob_steps(
                xml,
                lambda client: second_pass(client, text, item, check, first, worn),
                lambda: self._is_current(card),
            )
        except (EngineError, KeyError, TypeError, ValueError) as e:
            log.info("certainty checks stopped: %s", e)
            done = dataclasses.replace(check, rechecks=())
        with self._lock:
            if done is None or not self._is_current(card):
                return card
            inputs = self._inputs(item, done, slots, worn, snapshot)
            verdict = self._judge(inputs)
            judged = (item, done, slots, worn, snapshot, xml)
            final = dataclasses.replace(card, verdict=verdict, judged=judged)
            self._keep_answer(text, verdict, inputs)
            self._remember(text, item, verdict, update=True)
            self._last_card = final
            return final

    def _partners(self, card: CardResult) -> tuple[Partner, ...]:
        """Items copied lately that weren't worse than what is worn, newest first."""
        since = datetime.now(UTC) - PARTNER_DAYS
        weapon_set = self._loaded_stats.get("weapon_set")  # only that set is compared
        with self._lock:
            missing = self._not_copied(self._own_build())
        found = []
        for row in self.recent_cards():
            answer = row.verdict.answer if row.verdict else None
            if answer is None or answer.outcome in (Outcome.WORSE, Outcome.CANT_TELL):
                continue
            if row.item_text == card.item_text or datetime.fromisoformat(row.at) < since:
                continue
            item = parse_item(row.item_text)
            slots = isinstance(item, ParsedItem) and candidate_slots(item.item_class, weapon_set)
            slots = slots or row.candidate_slots[:1]  # as _run_pob
            if slots := tuple(s for s in slots if s not in missing):
                found.append(Partner(row.item_name or "that item", row.item_text, slots))
        return tuple(found[:PARTNERS_MAX])

    def what_would_work(
        self, card: CardResult, partners: tuple[Partner, ...] | None = None
    ) -> ItemPair | None:
        """The first recently copied item (or of `partners`) that makes this card's item Better, or
        None. PairError when `card` is no longer the last one, or its build changed. Blocking, off
        the UI thread; at most 24 PoB calls."""
        outdated = PairError("outdated_card", "Copy the item again.")
        if not card.judged:
            raise outdated
        item, check, slots, worn, snapshot, xml = card.judged
        partners = self._partners(card) if partners is None else partners
        also = tuple(slot for p in partners for slot in p.slots)
        with self._lock:
            if xml is None or not self._is_current(card):
                raise outdated
            _, who, guide, _, _ = self._inputs(item, check, slots, worn, snapshot, also)
        try:
            found = self._pob_steps(
                xml,
                lambda client: find_pair(
                    client, card.item_text, item, card.verdict.answer, partners, who, guide, check
                ),
                lambda: self._is_current(card),
            )
        except (EngineError, KeyError, TypeError) as e:
            log.info("pair search stopped: %s", e)
            raise PairError("no_numbers", "Path of Building gave no numbers.") from e
        if found is None and not self._is_current(card):  # ended, not searched to the end
            raise outdated
        return found

    def best_stats(self, slot: str, keep_going: Callable[[], bool]) -> Ranking | None:
        """The stats that would help most in `slot`; None = can't tell, or `keep_going` said no.
        Blocking, off the UI thread; a copied item waits for one PoB call at most."""
        with self._lock:
            basis, stored = self.verdict_basis, self._stored_main()
            xml, _why, _code = self._build_for_engine()
            text, level = self._worn_items().get(slot), self._live.level
            stage = play_stage(self._live.act, level)
            unsure = self._half_known()
        if xml is None or not text or level is None or unsure:
            return None
        build = (_sha(xml), json.dumps(stored), self._engine.status().active_version)
        key = (build, slot, text, level, stage)
        ranking = self._rankings.get(key)
        if ranking is None:
            try:
                ranking = self._pob_steps(
                    xml,
                    lambda client: rank_stats(client, slot, text, level, stage),
                    lambda: not self._closed and basis == self.verdict_basis and keep_going(),
                )
            except (EngineError, KeyError, TypeError, ValueError) as e:
                log.info("no stat ranking: %s", e)
                return None
            if ranking is None:
                return None
            kept = {k: v for k, v in self._rankings.items() if k[0] == build}
            self._rankings = {**kept, key: ranking}
        return ranking if basis == self.verdict_basis else None

    def _half_known(self) -> bool:
        """Too much of the character is a guess to say what a stat or a passive is worth to it.
        Call with the lock held."""
        own = self._own_build()
        return own is not None and (
            own.assumed.passives > 0
            or own.too_little
            or not self._not_copied(own).isdisjoint(BODY_SLOTS)
        )

    def _weakest_key(self) -> tuple[Any, ...] | None:
        """What the weakest slot rests on; None while there are no numbers to work it out from."""
        if self._stats is None or self._stats_error or self._mismatch():
            return None
        return self.verdict_basis

    def weakest_due(self) -> bool:
        """Would weakest_slot() work something out now? Only in a town or hideout: it is the most
        PoB does at once, and the game has the PC to itself in a fight. Cheap."""
        with self._lock:
            key = self._weakest_key()
            return key is not None and self._playing.in_town and key != self._weakest[0]

    def weakest_slot(self) -> WeakSlot | None:
        """The worn slot a rare would help most: its base with the three stats that do most for
        this character. No uniques: what they do isn't all in the numbers. Shown on the pages from
        the next refresh_page_data(). Blocking, about 2 s of PoB; ends early out of town."""
        with self._lock:
            key = self._weakest_key()
            xml, _why, _code = self._build_for_engine()
            stage = play_stage(self._live.act, self._live.level)
            worn, unsure = self._worn_items(), self._half_known()
            if key is None or xml is None or stage is None:
                self._weakest = (key, None)
                return None

        def keep_going() -> bool:
            return not self._closed and self._playing.in_town and key == self._weakest_key()

        best, most = None, 0.0
        for slot in () if unsure else SETUP_SLOTS:
            item = _shown(worn[slot]) if worn.get(slot) else None
            if item is None or not item.base or item.rarity.upper() == "UNIQUE":
                continue
            ranking = self.best_stats(slot, keep_going)
            if not keep_going():
                return None
            if ranking is None or not ranking.gains:
                continue
            mods = [g.lines for g in ranking.gains[:3]]  # three fit whatever kind they are
            text = _plain_rare(item, [line for lines in mods for line in lines])
            try:
                d = self._pob_steps(
                    xml,
                    # with the worn item's runes and quality, as the player could
                    lambda client, slot=slot, text=text: _one(
                        evaluate, client, slot, text, match_worn=True
                    ),
                    keep_going,
                )
            except (EngineError, KeyError, TypeError, ValueError) as e:
                log.info("no upgrade tried for %s: %s", slot, e)
                continue
            if not keep_going():
                return None
            if d is None or None in (d.dps_pct, d.ehp_pct) or d.falls_back is not None:
                continue
            score = net_score(stage, d.dps_pct, d.ehp_pct, d.movement_pct)
            if score > most:
                stats = tuple(" / ".join(lines) for lines in mods)
                best = WeakSlot(slot, _label(slot), d.dps_pct, d.ehp_pct, stats)
                most = score
        with self._lock:
            self._weakest = (key, best)
        return best

    def _node_gain(self) -> Callable[[tuple[int, ...]], float | None] | None:
        """What taking passives on top would add to the build whose numbers are on screen, as a
        score; None without such numbers. It asks PoB once per build and set of nodes."""
        with self._lock:
            xml, _why, _code = self._build_for_engine()
            stage = play_stage(self._live.act, self._live.level)
            if xml is None or stage is None or self._stats is None or self._stats_sha != _sha(xml):
                return None
            if self._mismatch() or self._half_known():
                return None
            key = (_sha(xml), json.dumps(self._stored_main()), stage)
            key = (*key, self._engine.status().active_version)
            basis = self.verdict_basis
            if self._node_gains[0] != key:
                self._node_gains = (key, {})
            known = self._node_gains[1]

        def gain(nodes: tuple[int, ...]) -> float | None:
            if not nodes:
                return 0.0
            if nodes not in known:
                try:
                    got = self._pob_steps(
                        xml,
                        lambda client: _one(nodes_gain, client, nodes),
                        lambda: not self._closed and basis == self.verdict_basis,
                    )
                except (EngineError, KeyError, TypeError, ValueError) as e:
                    log.info("passives not weighed: %s", e)
                    return None
                if got is None:
                    return None
                known[nodes] = net_score(stage, *got, None)
            return known[nodes]

        return gain

    def _pob_steps(
        self,
        xml: str,
        work: Callable[[EngineClient], Generator[None, None, Any]],
        keep_going: Callable[[], bool],
    ) -> Any:
        """Run `work(client)`, a generator of one PoB call per step, on the build `xml`; None when
        `keep_going` ended it. The engine is free for others between two steps."""
        idle = float(self.get_setting("engine.idle_timeout_s"))
        with self._lock:
            stored, gen, cleared = self._stored_main(), self._pair_gen, self._cleared_gen
        client = steps = None
        while keep_going():
            fresh = None
            try:
                with self._engine_lock:
                    now = self._engine_client(idle)
                    if client is not None and now is not client:  # the engine was updated
                        return None
                    stats, is_fresh, main, _extras = self._load_main(now, xml, stored)
                    fresh = (stats, main) if is_fresh else None
                    if why := _no_dps(main):
                        raise why
                    client, steps = now, steps or work(now)
                    try:
                        next(steps)
                    except StopIteration as done:
                        return done.value
            finally:
                if fresh is not None:  # as in _run_pob
                    self._store_stats(xml, fresh[0], gen, cleared, fresh[1])
            time.sleep(0.001)  # a lock let go and taken again at once would starve a waiting copy
        return None

    def _build_for_engine(self) -> tuple[str | None, str | None, str | None]:
        """(xml for the engine, None, None) or (None, why not, a stable code to branch on: a
        ComposeError's own code, "no_build" or "bad_build"). Call with the lock held."""
        try:
            xml = self.current_build_xml()
        except ComposeError as e:
            return None, str(e), e.code
        except (PobCodeError, ValueError) as e:
            return None, str(e), "bad_build"
        if xml is None:
            return (
                None,
                "no gear known yet. Finish setup on the Character tab, "
                "or paste a PoB code (Settings → Pairs).",
                "no_build",
            )
        self._want_sha = _sha(xml)
        return xml, None, None

    def _engine_client(self, idle_timeout: float) -> EngineClient:
        """Call with _engine_lock held; `idle_timeout` was read before taking it, because the
        lock order is always _lock, then _engine_lock."""
        if self._closed:
            raise EngineError("PoB engine is closed", "no_engine")
        if self._client is None:
            if self._engine.status().state == "not_installed":
                raise EngineError(
                    "Path of Building isn't installed (Settings → Engine).", "no_engine"
                )
            self._client = EngineClient.from_manager(self._engine, idle_timeout=idle_timeout)
            if self._closed:  # close() ran meanwhile and saw no client to stop
                self._client.close()
                raise EngineError("PoB engine is closed", "no_engine")
        return self._client

    def _run_pob(
        self,
        xml: str,
        text: str,
        item_class: str | None,
        fallback: tuple[str, ...],
        gen: int,
        cleared: int,
    ) -> tuple[Check, tuple[str, ...]]:
        """Load `xml` with the main skill if that is not the loaded build, then compare `text` in
        its slots (weapons: the main skill's weapon set; `fallback` for a class not modelled):
        the swap per slot, and the slots tried. Raises EngineError, also when there is no main
        skill or no weapon set to compare."""
        fresh: tuple[dict[str, Any], MainSkill | None] | None = None
        idle = float(self.get_setting("engine.idle_timeout_s"))
        with self._lock:
            stored = self._stored_main()
        try:
            with self._engine_lock:
                client = self._engine_client(idle)
                stats, is_fresh, main, extras = self._load_main(client, xml, stored)
                fresh = (stats, main) if is_fresh else None
                if why := _no_dps(main):
                    raise why
                weapon_set = self._loaded_stats.get("weapon_set")
                slots = candidate_slots(item_class, weapon_set or 1) or fallback
                if not slots:
                    raise EngineError("this kind of item isn't compared yet", "not_compared")
                if weapon_set not in (1, 2, 3) and slots[0].startswith("Weapon "):
                    raise EngineError("the main skill's weapon set isn't known", "weapon_set")
                deltas = tuple(compare(client, text, slots, extras))
                assert self._loaded is not None
                names = [s.name for s in main.extras] if main else []
                return Check(
                    deltas,
                    main.main.name if main and main.main else None,
                    tuple((n, *at) for n, at in zip(names, extras, strict=True)),
                    old_tree=self._loaded[1],
                ), slots
        finally:
            if fresh is not None:  # outside _engine_lock: _lock is never taken while it is held
                self._store_stats(xml, fresh[0], gen, cleared, fresh[1])

    def _load_main(
        self, client: EngineClient, xml: str, stored: list[dict] | None
    ) -> tuple[dict[str, Any], bool, MainSkill | None, tuple[tuple[int, int], ...]]:
        """Leave the engine holding `xml` with the resolved main skill marked: (its stats, True
        if this call loaded anything, the main skill, the extras as the engine counts them).
        Call with _engine_lock held."""
        was = self._loaded
        key = _sha(xml)
        found = self._listing.pop(key, None)
        if found is None:
            self._ensure_loaded(client, xml)
            found = mainskill.listing(client.skills(), xml)
        self._listing = {**dict([*self._listing.items()][-1:]), key: found}
        main = found.choose(stored)
        target = xml
        if main.main is not None and (main.main.group, main.main.index) != found.mark:
            target = write_build(
                xml, main_socket_group=main.main.group, main_active_skill=main.main.index
            )
        stats, _ = self._ensure_loaded(client, target)
        extras = tuple((found.engine_groups[s.group], s.index) for s in main.extras)
        return stats, self._loaded is not was, main, extras

    def _ensure_loaded(self, client: EngineClient, xml: str) -> tuple[dict[str, Any], bool]:
        """(stats of the loaded build, True if this call loaded it). Call with _engine_lock held."""
        key = _sha(xml)
        if self._loaded is not None and self._loaded[0] == key:
            return self._loaded_stats, False
        self._loaded = None
        stats = client.load(xml)
        self._loaded_stats = stats
        self._loaded = (key, bool(stats.get("legacy_tree")))
        return stats, True

    def _store_stats(
        self,
        xml: str,
        stats: dict[str, Any],
        gen: int,
        cleared: int,
        main: MainSkill | None = None,
    ) -> None:
        """Turn a load's raw stats into the G1 cache; the next tick() reports it. Dropped if
        the pair changed since `gen`, or old gear was hidden since `cleared`."""
        status = self._engine.status()
        with self._lock:
            if self._closed or gen != self._pair_gen or cleared != self._cleared_gen:
                return
            key = _sha(xml)
            if self._want_sha not in (None, key):  # a newer build was composed meanwhile
                return
            try:
                build = read_pob_xml(xml)
                penalty = resistance_penalty(xml)
            except PobCodeError:
                return
            live = self._live
            res = {e: float(stats.get(f"{e.title()}Resist", 0)) for e in _ELEMENTS}
            missing = {e: float(stats.get(f"Missing{e.title()}Resist", 0)) for e in _ELEMENTS}
            # The extra keys are absent when PoB has no number: keep them unknown, never 0.
            max_hit_keys = {t: f"{t.title()}MaximumHitTaken" for t in _DAMAGE_TYPES}
            unlimited = stats.get("unlimited") or ()

            def known(key: str, cast: Callable[[Any], Any] = float) -> Any:
                return cast(stats[key]) if key in stats else None

            # without a usable main skill, the hit numbers are about some other skill
            unknown = _no_dps(main) is not None
            label = _DPS_LABELS.get(stats.get("dps_unit"), "DPS")

            self._stats = BuildStats(
                level=_known_level(build.level) or live.level,
                class_=build.class_name or live.class_,
                ascendancy=build.ascendancy or live.ascendancy,
                tree_version=build.tree_version,
                legacy_tree=bool(stats.get("legacy_tree")),
                life=int(stats.get("Life", 0)),
                es=int(stats.get("EnergyShield", 0)),
                mana=int(stats.get("Mana", 0)),
                spirit=int(stats.get("Spirit", 0)),
                ehp=float(stats.get("TotalEHP") or 0) or None,  # 0 = the worker had no number
                dps=None if unknown else known("dps"),
                dps_label=label,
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
                max_hit={t: float(stats[k]) for t, k in max_hit_keys.items() if k in stats},
                max_hit_unlimited=tuple(t for t, k in max_hit_keys.items() if k in unlimited),
                armour=known("Armour", int),
                evasion=known("Evasion", int),
                block=known("EffectiveBlockChance"),
                phys_reduction=known("PhysicalDamageReduction"),
                avg_hit=None if unknown else known("AverageHit"),
                hits_per_s=None if unknown else known("HitRate"),
                hit_chance=None if unknown else known("HitChance"),
                req={a: int(stats[k]) for a, k in _REQ_KEYS.items() if k in stats},
            )
            values = stats.get("items") or {}
            self._item_values = (
                gen,
                # An item PoB gave nothing for gets {}: answered, not still waiting.
                # (An empty Lua table arrives as [], hence "or {}".)
                {s: (text, values.get(s) or {}) for s, text in build.slots.items()},
            )
            self._main = (gen, cleared, main) if main is not None else None
            self._stats_sha = key
            self._stats_error = None
            self._stats_landed = True

    # -- main skill -----------------------------------------------------------------------

    @property
    def verdict_basis(self) -> tuple[Any, ...]:
        """Changes when what a card is judged against does: pair or source, old gear, tree,
        main skill, worn gear, quests, build, act, level, guide stage, who is being played,
        engine version, calibration, price settings. A card made under another value is out of
        date. Lock-free, so the UI thread can read it."""
        mine, live, row = self._mine, self._live, self._pair
        return (
            self._pair_gen,
            self._cleared_gen,
            self._gear_gen,
            self._notes_gen,
            # without a PoB build the numbers rest on the passives in the log
            mine["id"] if mine else ("log", self._replay.changes(row["character"]) if row else 0),
            live.act,  # sets PoB's resistance penalty
            live.level,  # "Not yet, level 60" ends at level 60
            live.stage_id,
            row["stage_pin"] if row else None,
            self._mismatch(),
        )

    def set_main_skill(self, picks: tuple[tuple[int, int], ...], *, pair_gen: int) -> None:
        """Choose the pair's main skill: `picks` are (group, index) of
        page_data().main_skill.options, or of its present main or extras (which may have no
        number), the first the main skill, then up to two extras; () goes back to automatic.
        No engine work: refresh_build_stats() then has the new numbers.
        PairError("stale_card") and nothing written if `pair_gen`, the page's, is old or the page
        has no skill list yet; ValueError for any other pick."""
        with self._lock:
            with pairs.transaction(self._db):
                if pair_gen != self._pair_gen:
                    raise PairError("stale_card", "Skill was for another pair")
                if self._pair is None:
                    raise PairError("no_pair", "Choose a pair first.")
                if not picks:
                    mainstore.clear(self._db, self._pair["id"])
                else:
                    shown, ref = self._page.main_skill, self._main_ref()
                    if shown is None or ref is None:
                        raise PairError("stale_card", "Skill list is out of date")
                    held = (shown.main, *shown.extras)
                    options = {(s.group, s.index): s for s in (*shown.options, *held) if s}
                    if len(set(picks)) != len(picks) or not set(picks) <= options.keys():
                        raise ValueError(f"not a choice of listed skills: {picks}")
                    mainstore.save(self._db, self._pair["id"], ref, [options[p] for p in picks])
            # as for hidden old gear: not _pair_gen, so open pages and a capture walk stay valid
            self._cleared_gen += 1
            self._stats = self._stats_error = None
            self._last_card = None
            self._stats_landed = True  # the next tick() reports the change

    def _main_ref(self) -> str | None:
        """Which build a stored choice is for. Unlike a tree edit's ref, a pasted code is told
        apart by its content. Call with the lock held."""
        ref = treestore.build_ref(self._pair["build_kind"], self._pair["build_path"])
        if ref == "code":
            xml = self._mine_xml()
            if xml is None:
                return None
            text = "\n".join(line.rstrip() for line in xml.splitlines()).rstrip()
            return f"code:{_sha(text)[:16]}"
        return ref or ("own" if self._mine is None else None)

    def _stored_main(self) -> list[dict] | None:
        """Call with the lock held."""
        if self._closed or self._pair is None:
            return None
        return mainstore.read(self._db, self._pair["id"], self._main_ref())

    def _main_now(self) -> MainSkill | None:
        """The resolved main skill, unless the pair, the gear or the choice moved on since.
        Call with the lock held."""
        if self._main is None or self._main[:2] != (self._pair_gen, self._cleared_gen):
            return None
        return self._main[2]

    def build_stats(self) -> BuildStats | None:
        """The loaded build's numbers (G1); cache only, never blocks. None before the first
        result, and with no gear or no engine. The check_item loads fill it too."""
        with self._lock:
            return self._stats

    def pob_item_values(self, view: SlotView) -> dict | None:
        """PoB's own numbers for the item in `view`, or None until a load has them. Tied to the
        item's text, so another item in the slot never gets them. Lock-free."""
        gen, held = self._item_values
        text, values = held.get(view.slot, (None, None))
        return values if gen == self._pair_gen and text == view.item_text else None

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
            gen, cleared = self._pair_gen, self._cleared_gen
            before = (self._stats, self._stats_error)
            xml, why, code = self._build_for_engine()
            stored = self._stored_main()
        if xml is None:
            with self._lock:
                if (gen, cleared) != (self._pair_gen, self._cleared_gen):
                    return False
                none = code in ("no_build", "incomplete")  # nothing to compute from
                self._stats, self._stats_error = None, (None if none else why)
                self._main = None
                return self._note_stats(before)
        idle = float(self.get_setting("engine.idle_timeout_s"))
        try:
            with self._engine_lock:
                client = self._engine_client(idle)
                stats, is_fresh, main, _extras = self._load_main(client, xml, stored)
            with self._lock:
                outdated = self._stats is None or self._stats_sha != _sha(xml)
            if is_fresh or outdated:
                self._store_stats(xml, stats, gen, cleared, main)
        except EngineError as e:
            with self._lock:
                # not if a newer build was composed meanwhile: these numbers may be its own
                same = (gen, cleared) == (self._pair_gen, self._cleared_gen)
                if same and self._want_sha == _sha(xml):
                    self._stats, self._stats_error = None, str(e)
                    self._main = None
        with self._lock:
            return gen == self._pair_gen and self._note_stats(before)

    def _note_stats(self, before: tuple[BuildStats | None, str | None]) -> bool:
        changed = (self._stats, self._stats_error) != before
        self._stats_landed = self._stats_landed or changed
        return changed

    def eval_nodes(
        self,
        add: tuple[int, ...] = (),
        remove: tuple[int, ...] = (),
        attribute: tuple[int, str] | None = None,
        pair_gen: int | None = None,
    ) -> StatDelta:
        """What the current build would gain or lose with passive nodes added or removed
        (I9; the Tree tab's readout), without changing the tree. Blocking: off the UI thread.
        Loads the build first when needed. Raises EngineError (also for a build that can't be
        composed, with the reason as the message; `not_connected: <id>` for a bad path; without a
        main skill, e.g. "pick your main skill"; and when the tree changed or old gear was hidden
        meanwhile). PairError("stale_card") if `pair_gen`, the page's, is old."""
        with self._lock:
            self._check_tree_gen(pair_gen)
            gen, cleared = self._pair_gen, self._cleared_gen
            xml, why, _code = self._build_for_engine()
            stored = self._stored_main()
        if xml is None:
            raise EngineError(why or "no build to preview")
        fresh: tuple[dict[str, Any], MainSkill | None] | None = None
        idle = float(self.get_setting("engine.idle_timeout_s"))
        try:
            with self._engine_lock:
                client = self._engine_client(idle)
                stats, is_fresh, main, _extras = self._load_main(client, xml, stored)
                fresh = (stats, main) if is_fresh else None
                if refused := _no_dps(main):
                    raise refused
                res = client.eval_nodes(add, remove, attribute)
        finally:
            if fresh is not None:
                self._store_stats(xml, fresh[0], gen, cleared, fresh[1])
        with self._lock:
            self._check_tree_gen(pair_gen)
            if (gen, cleared) != (self._pair_gen, self._cleared_gen):
                raise EngineError("The build changed. Try again.")
        return _stat_delta(res)

    # -- tree edits (the app's database only: PoB's save is never written) ----------------

    def edit_tree(
        self,
        add: tuple[int, ...] = (),
        remove: tuple[int, ...] = (),
        attributes: Mapping[int, str] | None = None,
        *,
        pair_gen: int,
    ) -> TreeEditResult:
        """Remove `remove` (and what that cuts off), then take `add` with the route to each, and
        set attribute choices ("str" | "dex" | "int"). All or nothing. `pair_gen` is the page's
        PageData.pair_gen: PairError("stale_card") and nothing written if it is old. No engine
        work, but it may read the tree layout; refresh_build_stats() then has the new numbers."""
        layout = self.tree_layout()
        graph = self._tree_graph(layout)

        def change(ref: str, base: SpecData, choice: treestore.TreeChoice, xml: str) -> str | None:
            if choice.question:
                return "question"  # an edit would answer it without being asked
            have = _tree_nodes(choice.spec)
            # view only: nothing may be dropped on the strength of a tree that can't be judged
            if have - layout.nodes.keys() or may_keep_unconnected(graph, have, xml):
                return "read_only"
            # start from what PoB shows, not from everything it saved
            if not choice.edited:
                shown = _without(choice.spec, pob_drops(layout, graph, choice.spec, None, xml))
                choice = dataclasses.replace(choice, spec=shown)
            mine = choice.spec
            sets = {n: s for s, ns in sorted(mine.weapon_sets.items()) for n in ns}
            have = _tree_nodes(mine)
            class_, ascendancy = _tree_class(xml, mine)
            check = check_edit(graph, have, add, remove, class_, ascendancy, sets.items())
            if not check.ok and check.code != "nothing":
                return check.code
            nodes = (have | set(check.added)) - set(check.removed)
            old = {n: a for a, ns in mine.attributes.items() for n in ns}
            chosen = {n: a for n, a in old.items() if n in nodes}
            for n, a in (attributes or {}).items():
                free = n in nodes and n not in sets and layout.nodes.get(n, {}).get("attr")
                if a not in ("str", "dex", "int") or not free:
                    return "not_editable"
                chosen[n] = a
            if not check.ok and all(old.get(n) == a for n, a in chosen.items()):
                return "nothing"
            if not nodes:
                return "not_editable"  # PoB loads a tree with no node as a Ranger
            tree = dataclasses.replace(
                mine,
                nodes=tuple(sorted((set(mine.nodes) | set(check.added)) - set(check.removed))),
                attributes={
                    a: tuple(sorted(n for n, v in chosen.items() if v == a))
                    for a in ("str", "dex", "int")
                },
            )
            replayed = self._log_tree(layout)
            logged = set(replayed.nodes) if replayed else set()
            # only what the log shows now and the user removed: the rest stays visible
            seen = (choice.log_seen & logged) | (set(check.removed) & logged)
            treestore.save_edit(
                self._db, self._pair["id"], ref, base, tree, seen - set(check.added)
            )
            return None

        return self._write_tree(pair_gen, change)

    def undo_tree(self, *, pair_gen: int) -> TreeEditResult:
        """Take back the last tree write. `pair_gen` as for edit_tree."""

        def change(ref: str, base: SpecData, choice: treestore.TreeChoice, xml: str) -> str | None:
            if choice.question:
                return "question"
            return None if treestore.undo(self._db, self._pair["id"], ref, base) else "nothing"

        return self._write_tree(pair_gen, change)

    def reset_tree(self, *, pair_gen: int) -> TreeEditResult:
        """Back to the PoB tree; undo_tree() brings the edits back. `pair_gen` as for edit_tree."""

        def change(ref: str, base: SpecData, choice: treestore.TreeChoice, xml: str) -> str | None:
            return None if treestore.use_pob(self._db, self._pair["id"], ref, base) else "nothing"

        return self._write_tree(pair_gen, change, use_pob=True)

    def answer_tree(self, keep_mine: bool, *, pair_gen: int) -> TreeEditResult:
        """The answer to TreePage.question, when the PoB tree changed under the edits: keep them
        or use PoB's. Keeping is refused ("not_editable") when they no longer fit the new tree
        (question "pob_replaced"). `pair_gen` as for edit_tree."""
        graph = self._tree_graph(self.tree_layout())  # before the lock: it may read a file

        def change(ref: str, base: SpecData, choice: treestore.TreeChoice, xml: str) -> str | None:
            if choice.question is None:
                return "nothing"
            pair_id = self._pair["id"]
            if not keep_mine:
                treestore.use_pob(self._db, pair_id, ref, base)
            elif not _can_keep(graph, xml, base, treestore.stored(self._db, pair_id, ref, base)):
                return "not_editable"
            else:
                treestore.keep_mine(self._db, pair_id, ref, base)
            return None

        return self._write_tree(pair_gen, change, use_pob=not keep_mine)

    def _check_tree_gen(self, pair_gen: int | None) -> None:
        if pair_gen is not None and pair_gen != self._pair_gen:
            raise PairError("stale_card", "Tree was for another pair")

    def _write_tree(
        self,
        pair_gen: int,
        change: Callable[[str, SpecData, treestore.TreeChoice, str], str | None],
        *,
        use_pob: bool = False,
    ) -> TreeEditResult:
        """Run one tree write: `change` returns None, or why it wrote nothing. Going back to
        PoB's tree (`use_pob`) needs no layout, version or class: it must always work."""
        layout = self.tree_layout()
        graph = self._tree_graph(layout)
        with self._lock:
            with pairs.transaction(self._db):
                self._check_tree_gen(pair_gen)
                xml = self._mine_xml()
                own = self._own_spec(xml)
                if (
                    own is None
                    or own[0] is None
                    or not use_pob
                    and (
                        layout is None
                        or own[1].tree_version != layout.tree_version
                        or not _has_class_id(xml)
                    )
                ):
                    return TreeEditResult(False, code="read_only")
                ref, base, choice = own
                if code := change(ref, base, choice, xml):
                    return TreeEditResult(False, code=code)
                after = treestore.read(self._db, self._pair["id"], ref, base)
            # like hidden old gear: not _pair_gen, so open pages and a capture walk stay valid
            self._cleared_gen += 1
            self._stats = self._stats_error = None
            card = self._last_card
            if card and card.verdict and card.verdict.method.value == "pob":
                self._last_card = None
            self._stats_landed = True  # the next tick() reports the change

        def shown(choice: treestore.TreeChoice) -> set[int]:
            tree = choice.spec
            if choice.edited or graph is None:
                return _tree_nodes(tree)
            return _tree_nodes(tree) - pob_drops(layout, graph, tree, None, xml)

        old, new = shown(choice), shown(after)
        return TreeEditResult(True, tuple(sorted(new - old)), tuple(sorted(old - new)))

    def _own_spec(
        self, xml: str | None
    ) -> tuple[str | None, SpecData, treestore.TreeChoice] | None:
        """(build ref, the PoB tree in `xml`, what counts: it or the stored edits), or None
        without a PoB tree. Every reader of my tree goes through here. Call under `_lock`."""
        try:
            base = read_spec(xml) if xml else None
        except PobCodeError as e:
            log.warning("stored PoB build unreadable: %s", e)
            return None
        if base is None:
            return None
        ref = treestore.build_ref(self._pair["build_kind"], self._pair["build_path"])
        if ref is None:  # no source to keep edits for: PoB's tree counts, and it is read-only
            return None, base, treestore.TreeChoice(base)
        return ref, base, treestore.read(self._db, self._pair["id"], ref, base)

    def _tree_graph(self, layout: TreeLayout | None) -> TreeGraph | None:
        if layout is None:
            return None
        cached = self._graph
        if cached is None or cached[0] is not layout:
            cached = self._graph = (layout, TreeGraph(layout))  # a race only builds it twice
        return cached[1]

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

    def _keep_answer(
        self, text: str, verdict: Verdict, inputs: _Inputs, builds: tuple[str, ...] = ()
    ) -> None:
        """For `save_report`: the build and the guide's stage may be others by then. Without
        `builds` they are those of the item's answer so far. Call with the lock held."""
        key = (self._character_id(), text.strip())
        old = self._answers.pop(key, None)
        main = self._main_now()
        main = main.main if main and inputs[4] else None
        if main is not None and main.name != inputs[4].main_skill:
            main = None
        if not builds and old is not None:
            builds, main = old.builds, old.main
        for other in self._answers.values():  # a build is large, and most answers share one
            if other.builds == builds:
                builds = other.builds
                break
        self._answers[key] = _Answered(verdict, inputs, builds, main)
        while len(self._answers) > REPORTABLE:
            del self._answers[next(iter(self._answers))]

    def save_report(
        self, item_text: str, shown: Verdict, said: str, note: str = "", *, pair_gen: int
    ) -> Path:
        """The player says that `shown`, the answer for this item, is wrong: a new file in Downloads
        with all it was worked out from, without names (core/report.py). Nothing is sent.
        `pair_gen` is the page's: PairError("stale_card") if it is old. Blocking: off the UI
        thread. OSError when nothing could be written."""
        with self._lock:
            if pair_gen != self._pair_gen:
                raise PairError("stale_card", "That item was checked for another character.")
            kept = self._answers.get((self._character_id(), item_text.strip()))
            # the later checks may have come in since; another answer is about another build
            if kept is None or _gist(kept.verdict) != _gist(shown):
                xml, _why, _code = self._build_for_engine()
                main = self._main_now()
                builds = (xml,) if xml else ()
                kept = _Answered(shown, None, builds, main.main if main else None)
            names = (self._pair["character"] if self._pair else None, self._live.character)
        builds = kept.builds
        if kept.main is not None:
            group, index = kept.main.group, kept.main.index
            builds = tuple(
                write_build(b, main_socket_group=group, main_active_skill=index) for b in builds
            )
        text = report.report_text(
            version=__version__,
            said=said,
            note=note,
            item_text=item_text,
            verdict=kept.verdict,
            inputs=kept.inputs,
            builds=builds,
            names=names,
        )
        downloads = folders.downloads_dir()
        if downloads is None or not downloads.is_dir():
            downloads = self._kept_guides.parent / "reports"
        return report.save(text, downloads)

    def recent_cards(self, limit: int = 50) -> list[CardHistoryRow]:
        """The active pair's last `limit` checked items, newest first (G6). One row per item,
        its newest check; empty with no active pair. Checks stored without a character (made
        before that was recorded) are not shown."""
        with self._lock:
            cid = self._character_id()
            if cid is None:
                return []
            rows = self._db.execute(
                "SELECT e.id, e.slot, e.method, e.dps_pct, e.ehp_pct, e.verdict, "
                "e.verdict_json, i.raw, i.parsed_json, i.ts FROM evaluations e "
                "JOIN items_seen i ON i.id = e.item_id WHERE e.id IN "
                "(SELECT MAX(id) FROM evaluations WHERE character_id = ? AND stale < 2 "
                "GROUP BY item_id) "
                "ORDER BY e.id DESC LIMIT ?",
                (cid, max(0, limit)),
            ).fetchall()
        out: list[CardHistoryRow] = []
        for r in rows:
            try:
                parsed = json.loads(r["parsed_json"] or "{}")
                kind, method = VerdictKind(r["verdict"]), Method(r["method"])
            except ValueError:  # a row from a newer or older version: skip, don't crash
                continue
            try:
                verdict = Verdict.from_json(r["verdict_json"]) if r["verdict_json"] else None
            except (AttributeError, KeyError, TypeError, ValueError):
                verdict = None  # unreadable: the columns still describe the check
            out.append(
                CardHistoryRow(
                    id=r["id"],
                    at=(verdict.created_at if verdict else None) or r["ts"],
                    item_name=parsed.get("name") or parsed.get("base") or "Unknown item",
                    kind=kind,
                    method=method,
                    item_text=r["raw"],
                    rarity=parsed.get("rarity"),
                    slot=r["slot"],
                    dps_pct=r["dps_pct"],
                    ehp_pct=r["ehp_pct"],
                    stage_label=verdict.stage_label if verdict else None,
                    main_skill=verdict.main_skill if verdict else None,
                    extra_dps=verdict.extra_dps if verdict else (),
                    verdict=verdict,
                    # by the text alone, as on the live card: worn items don't change them
                    candidate_slots=match_worn(r["raw"], {}).candidate_slots,
                )
            )
        return out

    def page_data(self) -> PageData:
        """The cached page data; never reads anything. Empty until refresh_page_data()."""
        with self._lock:
            return self._page

    def refresh_page_data(self) -> bool:
        """Re-read what the pages show: call it off the UI thread, after tick() returned True,
        set_quest() or a capture. True if the cache changed. A result that overlaps a pair
        switch is dropped. The first call after an engine install may also write the tree
        layout (ensure_tree_layout)."""
        self.ensure_tree_layout()
        with self._refresh_lock:
            return self._refresh_page_data()

    def _refresh_page_data(self) -> bool:
        with self._lock:
            gen, cleared, stage = self._pair_gen, self._cleared_gen, self._stage_now()
            if self._closed:
                return False
            if self._pair is None:
                page = PageData(pair_gen=gen, panel=self._guide_panel())
                changed, self._page = page != self._page, page
                return changed
            name = self._pair["character"]
        try:
            stats = self.build_stats()
            slots = self.character_slots()
            quests = self.quest_rewards()
            cards = tuple(self.recent_cards())
            with self._lock:
                events = self._db.execute(
                    "SELECT ts, kind, payload FROM log_events WHERE kind IN ('level', 'death') "
                    "AND json_extract(payload, '$.character') = ? ORDER BY substr(ts, 1, 10), id",
                    (name,),
                ).fetchall()
            with self._lock:
                main = self._main_now()
            skills, tree = self._build_pages(gen)
            panel = self._guide_panel(stats, slots, cards, skills, tree)
            panel = dataclasses.replace(
                panel, ask=self._question(panel, slots, cards), rewards=self._rewards_here()
            )
            with self._lock:
                if self._weakest[1] is not None and self._weakest[0] == self._weakest_key():
                    panel = dataclasses.replace(panel, weakest=self._weakest[1])
        except sqlite3.ProgrammingError:
            if self._closed:  # close() ran during the refresh
                return False
            raise
        hit = sum(len(v.mods_hit) for v in slots)
        no_stage = self.no_stage()
        page = PageData(
            next_steps=next_steps(stats, slots, quests, panel.weakest),
            levels=level_history((r["ts"], r["kind"], json.loads(r["payload"])) for r in events),
            quests=quests,
            guide_hit=hit,
            guide_total=hit + sum(len(v.mods_missing) for v in slots),
            cards=cards,
            pair_gen=gen,
            no_stage=no_stage,
            skills=skills,
            tree=tree,
            main_skill=main,
            panel=panel,
        )
        with self._lock:
            # after a tree edit, hidden old gear or a new stage these rows are old: the next
            # refresh has them
            now = (self._pair_gen, self._cleared_gen, self._stage_now())
            if self._closed or (gen, cleared, stage) != now:
                return False
            # A switch leaves an empty page under the new generation: equal rows still have to
            # be announced once, or the UI never picks that generation up.
            if page == self._page and gen == self._page_published:
                return False
            self._page, self._page_published = page, gen
            return True

    def _stage_now(self) -> tuple[Any, ...]:
        """What picks the guide stage: the player's own choice, else the live state's."""
        return (self._pair["stage_pin"] if self._pair else None, self._live.stage_id)

    def _guide_panel(
        self,
        stats: BuildStats | None = None,
        slots: Sequence[SlotView] = (),
        cards: Sequence[CardHistoryRow] = (),
        skills: SkillsPage | None = None,
        tree: TreePage | None = None,
    ) -> GuidePanel:
        """The guide overlay's model, from what the refresh has already read."""
        with self._lock:
            live = self._live
            row = dict(self._pair) if self._pair else None
            fam = self._current_family()
            found = self._current_family_stage(live)
            mismatch, playing = self._mismatch(), self._playing.current
            undo = self._gem_undo()
            saved = (
                [r["id"] for r in pairs.pair_rows(self._db) if r["character"] == playing]
                if mismatch
                else []
            )
        card = self.last_card()
        return build_guide_panel(
            mismatch=mismatch,
            playing=playing if mismatch else None,
            switch_to=saved[0] if len(saved) == 1 else None,
            # not pair_state(): just after a switch it can still name the old pair or guide
            pair=pairs.to_pair(row) if row else None,
            family=fam,
            stage=found[1] if found else None,
            next_stage=next_stage(*found) if found else None,
            pin=_stored_pin(row) if row else None,
            stages=tuple(map(self._stage_view, fam.stages)) if fam else (),
            who=live.ascendancy or live.class_,
            level=live.level,
            act=live.act,
            log_found=self.log_found,
            slots=slots,
            items={v.slot: i for v in slots if v.item_text and (i := _shown(v.item_text))},
            has_build=self._mine is not None,
            own_gear=self._own_gear_known(),
            engine_state=self.engine_status().state,
            stats_error=self.build_stats_error(),
            stats=stats,
            skills=skills,
            tree=tree,
            # a magic or normal item has no name of its own
            last_card_name=(card.item_name or card.item_base) if card else None,
            last_verdict=card.verdict if card else None,
            last_item=_shown(card.item_text) if card else None,
            cards=cards,
            undo=undo,
            hints=self._unique_hints(fam) if fam else None,
        )

    def _unique_hints(self, fam: Family) -> dict[str, UniqueHint]:
        priced = self.get_setting("prices.enabled")
        out = {}
        for name in {s.unique_name for st in fam.stages for s in st.build.slots if s.unique_name}:
            facts = unique_facts(name)
            price = self._prices.unique_worth(name) if priced else None
            if facts is not None:
                out[name] = UniqueHint(facts.req_level, price, facts.drops, facts.gone)
            elif price is not None:
                out[name] = UniqueHint(price=price)
        return out

    # -- questions in town, and what a zone has ------------------------------------------

    def _question(
        self, panel: GuidePanel, slots: Sequence[SlotView], cards: Sequence[CardHistoryRow]
    ) -> Question | None:
        """The one short question for now, or None: only in a town or hideout."""
        with self._lock:
            if (
                self._pair is None
                or self._mismatch()
                or self._remade()  # what is known is the old character's
                or not self._playing.in_town
                or not self.get_setting("questions.enabled")
            ):
                return None
            asked, gen = self._asked(), self._pair_gen
        found = worn_question(cards, slots, asked["worn"], datetime.now(UTC))
        if found is None and panel.stage is not None and panel.stage.next_by_hand:
            views = {v.label: v for v in panel.stages}
            now, after = views.get(panel.stage.label), views.get(panel.stage.next_by_hand)
            found = stage_question(now, after, slots, cards, asked["stage"])
        return dataclasses.replace(found, gen=gen) if found else None

    def _asked(self) -> dict[str, dict[str, int]]:
        """The active character's answered questions: kind -> what it was about -> its mark. Call
        with the lock held."""
        held = (self.get_setting("questions.asked") or {}).get(str(self._pair["character_id"]), {})
        return {kind: held.get(kind, {}) for kind in ("worn", "stage")}

    def answer_question(self, question: Question, yes: bool) -> None:
        """The player's answer to PageData.panel.ask. It isn't asked again; a yes puts the item on
        or moves on to the stage. PairError("stale_card") and nothing written if the pair or a
        source changed since."""
        if yes and question.kind == "stage":
            self.set_stage_pin(question.name, pair_gen=question.gen)
        with self._lock:
            if self._pair is None or question.gen != self._pair_gen:
                raise PairError("stale_card", "Question was for another pair")
            if yes and question.kind == "worn":
                self.mark_equipped(question.key, question.text, pair_gen=question.gen)
            asked = self._asked()
            asked[question.kind] = asked[question.kind] | {question.key: question.mark}
            every = self.get_setting("questions.asked") or {}
            every[str(self._pair["character_id"])] = asked
            self.set_setting("questions.asked", every)
            self._stats_landed = True  # the next tick() reports the change

    def _rewards_here(self) -> tuple[Reward, ...]:
        """The quest rewards of the zone the player is in that nobody has called done yet."""
        with self._lock:
            place = self._playing.place
            if self._pair is None or self._mismatch() or place is None:
                return ()
            cid = self._pair["character_id"]
            had = {
                r["quest_key"]
                for r in self._db.execute(
                    "SELECT quest_key FROM quest_choices WHERE character_id = ? "
                    "AND value NOT IN (?, ?)",
                    (cid, quests_mod.NOT_DONE, quests_mod.NO_CHOICE),
                )
            }
            had |= set((self.get_setting("rewards.had") or {}).get(str(cid), ()))
            base = self._mine_xml()
            known = quest_inputs(base) if base else {}
            had |= {k for k, v in known.items() if v and v != quests_mod.NO_CHOICE}
            act = self._playing.track(self._pair["character"]).confirmed_act
            had |= {q.key for q in quests_mod.quests() if act is not None and q.act < act}
        return rewards_here(place, quests_mod.quests(), had)

    def got_reward(self, key: str, pair_gen: int | None = None) -> None:
        """The player has the reward `key`: it counts and isn't shown again. PoB has no input for
        weapon set points, and which of several was picked is asked on the Progress page: both are
        only kept as had. `pair_gen` as for clear_captured."""
        quest = next((q for q in quests_mod.quests() if q.key == key), None)
        if quest is None:
            raise ValueError(f"Unknown quest: {key}")
        with self._lock:
            if self._pair is None or (pair_gen is not None and pair_gen != self._pair_gen):
                raise PairError("stale_card", "Page was for another pair")
            if quest.kind == "stat":
                self.set_quest(key, quests_mod.DONE, pair_gen)
            else:
                every, cid = self.get_setting("rewards.had") or {}, str(self._pair["character_id"])
                every[cid] = sorted({*every.get(cid, ()), key})
                self.set_setting("rewards.had", every)
            self._stats_landed = True  # the next tick() reports the change

    # -- gems the player socketed --------------------------------------------------------

    def gem_done(self, change: SkillChange, pair_gen: int | None = None) -> None:
        """The player did `change`, a gem step of the page: the build has it from now on, for a
        PoB build until a newer save. PairError("stale_card") and nothing written if the pair
        changed since, or the gems did."""
        with self._lock:
            if self._pair is None or (pair_gen is not None and pair_gen != self._pair_gen):
                raise PairError("stale_card", "Page was for another pair")
            if refusal := self._record_refusal():
                raise refusal
            cid, place = self._pair["character_id"], self._playing.place
            level = self._live.level
            if self._mine is not None:
                xml = self._build_xml()
                groups = [s.gems for s in read_skills(xml)] if xml else []
                edit = gem_edit(groups, change, gem_level(level or self._mine["level"] or 1))
                if edit is None:
                    raise PairError("stale_card", "Your gems changed. Look again.")
                gemstore.add(self._db, self._pair["id"], self._mine["id"], edit)
                done = _GemDone(change.gem, self._pair_gen, place, self._mine["id"])
            else:
                held, confirmed = ownstore.gems(self._db, cid)
                if not confirmed:
                    raise PairError("not_ready", "Say which gems you have first.")
                ownstore.save_gems(self._db, cid, _own_gems_after(held, change), confirmed=True)
                done = _GemDone(change.gem, self._pair_gen, place, None, held)
            self._gem_done = done
            self._gems_changed()

    def undo_gem(self, pair_gen: int | None = None) -> bool:
        """Take the last gem_done() back. For a PoB build also after a restart, one by one. False
        when there is none."""
        with self._lock:
            if self._pair is None or (pair_gen is not None and pair_gen != self._pair_gen):
                raise PairError("stale_card", "Page was for another pair")
            done = self._gem_done
            if self._mine is not None:
                undone = gemstore.undo(self._db, self._pair["id"], self._mine["id"])
            elif done is not None and done.gen == self._pair_gen and done.build is None:
                cid = self._pair["character_id"]
                ownstore.save_gems(self._db, cid, done.groups, confirmed=True)
                undone = True
            else:
                undone = False
            self._gem_done = None
            if undone:
                self._gems_changed()
            return undone

    def _gems_changed(self) -> None:
        """The numbers and answers so far were for other gems. Call with the lock held."""
        self._gear_gen += 1
        self._cleared_gen += 1  # as for a tree edit: open pages and a gear walk stay valid
        self._stats = self._stats_error = None
        self._last_card = None
        self._stats_landed = True  # the next tick() reports the change

    def _gem_undo(self) -> str:
        """The gem that was just called done, until the player goes somewhere else. Call with the
        lock held."""
        done = self._gem_done
        here = done is not None and done.gen == self._pair_gen and done.place is self._playing.place
        return done.name if here else ""

    def _gems_added(self) -> tuple[str, ...]:
        """The gems that undo_gem() takes back, the last one last. Call with the lock held."""
        if self._mine is not None:
            edits = gemstore.read(self._db, self._pair["id"], self._mine["id"])
            return tuple(e.gem.name for e in edits)
        done = self._gem_done
        return (done.name,) if done and done.gen == self._pair_gen and done.build is None else ()

    def _build_pages(self, gen: int) -> tuple[SkillsPage | None, TreePage | None]:
        """The Skills and Tree pages of pair `gen`: inputs read under the lock, the work done
        outside it. (None, None) if the pair is gone."""
        layout = self.tree_layout()
        with self._lock:
            main = self._main_now()
            if self._pair is None or gen != self._pair_gen:
                return None, None
            xml = self._build_xml()
            added = self._gems_added()
            build_at = self._mine["taken_at"] if self._mine else None
            own = self._own_skills()
            found = self._current_family_stage(self._live)
            stage = found[1] if found else None
            nxt = next_stage(*found) if found else None
            level = self._live.level
            class_, ascendancy = self._class_now()
            replayed = self._log_tree(layout) if layout else None
            ref, base, choice = self._own_spec(xml) or (None, None, None)
            stored = None
            if choice and choice.question:
                stored = treestore.stored(self._db, self._pair["id"], ref, base)

        mine = None
        no_class_id = False
        if xml:
            try:
                mine = read_skills(xml)
                no_class_id = not _has_class_id(xml)
            except PobCodeError as e:
                log.warning("stored PoB build unreadable: %s", e)

        if xml is None:
            mine = own
        if mine is not None and main is not None:  # the resolved choice, not the save's mark
            group = main.main.group if main.main else None
            mine = tuple(dataclasses.replace(g, main=n == group) for n, g in enumerate(mine, 1))
        skills = skills_page(mine, stage, nxt, level, build_at)
        skills = dataclasses.replace(
            skills,
            changes=tuple(
                dataclasses.replace(c, from_level=_ahead(c.from_level, level)) if c.stage else c
                for c in skills.changes
            ),
            added=added,
        )
        graph = self._tree_graph(layout)
        question = choice.question if choice else None
        if stored is not None and not _can_keep(graph, xml, base, stored):
            question = "pob_replaced"  # only "use PoB" can answer it
        tree = tree_page(
            layout,
            choice.spec if choice else None,
            "edited" if choice and choice.edited else "pob",
            replayed,
            stage,
            nxt,
            level,
            class_,
            ascendancy,
            log_seen=choice.log_seen if choice else (),
            build_at=build_at,
            can_undo=choice.can_undo if choice else False,
            question=question,
            graph=graph,
            xml=xml or "",
            gain=self._node_gain(),
        )
        runs = tuple(
            dataclasses.replace(r, from_level=_ahead(r.from_level, level)) if r.stage else r
            for r in tree.next
        )
        read_only = tree.read_only or ("old_tree" if no_class_id else None)
        return skills, dataclasses.replace(tree, next=runs, read_only=read_only)

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._db.execute("SELECT json FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None:
            value = json.loads(row["json"])
            if key not in _OLD_DEFAULTS or value != _OLD_DEFAULTS[key]:
                return value
        return default if default is not None else copy.deepcopy(DEFAULT_SETTINGS.get(key))

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET json = excluded.json",
                (key, json.dumps(value)),
            )
            if key in ("prices.enabled", "prices.league"):
                self._notes_gen += 1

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
        return self._engine_changed(before, self._engine.install(progress, cancel))

    def rollback_engine(self) -> EngineStatus:
        before = self._engine.status().active_version
        return self._engine_changed(before, self._engine.rollback())

    def _engine_changed(self, before: str | None, status: EngineStatus) -> EngineStatus:
        if status.active_version == before:
            return status
        with self._lock:  # another PoB can give other numbers: none of the old ones stay
            self._cleared_gen += 1
            self._stats = self._stats_error = None
            self._last_card = None
            self._stats_landed = True  # the next tick() reports the change
        self._record_engine(status.active_version)
        self._write_tree_layout()
        return status

    def ensure_tree_layout(self) -> bool:
        """Write the tree layout file when the active engine has none, or an old one (engines
        installed before the file existed). Blocking (about 2 s): off the UI thread. True if
        written. Tried once per engine version and run, so a failure is not repeated."""
        version = self._engine.status().active_version
        if version is None or self._closed:
            return False
        with self._lock:
            if version == self._layout_tried:
                return False
        layout = self.tree_layout()
        if layout is not None and layout.engine == version:
            return False
        with self._lock:
            if version == self._layout_tried:
                return False
            self._layout_tried = version
        return self._write_tree_layout()

    def _write_tree_layout(self) -> bool:
        """Last step of an install or rollback: (re)write the tree layout file if its stamp
        differs from the active engine's. Never raises; without it the Tree tab shows 'engine
        needed' and the next install retries. A short-lived worker (the live client, if any,
        points at the old engine folder) so no more than one worker runs at a time. It clears
        `_loaded`, so the first verdict after an install does a cold reload of the build."""
        status = self._engine.status()
        if status.active_version is None:
            return False
        with self._engine_lock:
            old, self._client, self._loaded = self._client, None, None
            self._listing = {}
            if old is not None:
                old.close()
            if self._closed:
                return False
            client = None
            try:
                client = EngineClient.from_manager(self._engine)
                ensure_layout(client, self._engine.root.parent / "data", status.active_version)
                return True
            # anything: this also runs inside a page refresh, which must not die with it
            except Exception as e:
                log.warning("tree layout not written: %s", e)
                return False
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
        # a guide being written is finished first, database included; it takes milliseconds
        written = self._guide_files.acquire(timeout=10)
        try:
            with self._lock:
                self._db.close()
        finally:
            if written:
                self._guide_files.release()
        self._prices.cache.close()

    # -- config and guides --------------------------------------------------------------

    def _refresh_config(self) -> None:
        sig = _sig(self._config_ini)
        if sig == self._config_sig:
            return
        self._config_sig = sig
        self._roster = read_active_builds(self._config_ini)
        if self._tailer:
            self._tailer.own_characters = self._own_names()
            self._tailer.any_level = not self._roster

    def _own_names(self) -> set[str]:
        """The user's own characters: the roster, plus those stored as own (the roster can miss
        an alt, and saving a pair marks its character). Only these move who is playing."""
        known = self._db.execute("SELECT name FROM characters WHERE own = 1")
        return {*self._roster, *(r["name"] for r in known)} - {pairs.PLACEHOLDER}

    def _refresh_guides(self) -> None:
        self._apply_guides(self._scan_guides(), self._pair_gen)

    def _scan_guides(self) -> tuple[tuple, list[Family]] | None:
        """(signature, families) if the guide folder changed. All file IO: needs no lock."""
        if self._buildplanner is None:  # the game makes it when it is first needed
            self._buildplanner = buildplanner_dir()
        folder = self._buildplanner
        try:
            files = sorted(folder.glob("*.build")) if folder else []
        except OSError:
            files = []
        sig = tuple((p.name, *(_sig(p) or ())) for p in files)
        if sig == self._guide_sig:
            return None
        builds, _errors = scan_folder(folder) if folder else ([], [])
        return sig, group_families(builds)

    def _apply_guides(self, scan: tuple[tuple, list[Family]] | None, gen: int) -> None:
        """Call with the lock held. A scan that raced a pair switch is dropped (read again
        next time)."""
        if scan is None or gen != self._pair_gen:
            return
        before = self._current_family()
        self._guide_sig, self._families = scan
        self._store_guides()
        if self._current_family() != before:  # stage ids can be the same ones again
            self._notes_gen += 1
            self._live = self._compute_live()
            self._last_card = None  # judged by the older files
            self._stats_landed = True  # the next tick() reports the change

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
        """The active pair's guide and the stage to compare against."""
        fam = self._current_family()
        if fam is None:
            return None
        stage = pick_stage(fam, live.act, live.level, _stored_pin(self._pair))
        return (fam, stage) if stage else None

    def no_stage(self) -> bool:
        """True when a guide is chosen but none of its stages fits the character now."""
        with self._lock:
            return (
                self._current_family() is not None
                and self._current_family_stage(self._live) is None
            )

    def _current_family(self) -> Family | None:
        """The active pair's guide (tracked-pairs.md §4.4). Call with the lock held."""
        row = self._pair
        if row is None:
            return None
        if row["guide_kind"] == "planner":
            found = self._planner_family(Path(row["guide_path"]))
            fam = found[0] if found else None  # a missing file never falls back silently
        else:
            files = []
            if row["guide_kind"] is None:
                if row["build_kind"] == "planner":
                    path = Path(row["build_path"])
                else:
                    path = self._roster.get(row["character"])
                if path is not None and (found := self._planner_family(path)):
                    files = [s.build for s in found[0].stages]
            # A .build guide wins; a pasted one fills in when there is none, or when chosen.
            fam = choose_guide(files, self._pasted_guide, row["guide_kind"] == "code")
        return fam

    # -- Client.txt ---------------------------------------------------------------------

    def _make_tailer(self, log: Path, cursor: dict[str, Any]) -> Tailer:
        sig = _sig(log)
        offset = max(int(cursor.get("offset", 0)), (sig[1] if sig else 0) - BACKFILL_BYTES, 0)
        return Tailer(
            log, offset, self._own_names(), cursor.get("file_gen"), any_level=not self._roster
        )

    def set_client_log(self, path: str | Path | None) -> None:
        """Read this Client.txt from now on; None finds it again. Reads up to BACKFILL_BYTES:
        call it off the UI thread. ValueError, and nothing changed, if it can't be read."""
        log = Path(path) if path else find_client_log()
        if path:
            try:
                with log.open("rb"):
                    pass
            except OSError as e:
                raise ValueError(f"Can't read that file: {e.strerror or e}") from e
        self._read_log(log, str(log) if path else None)

    def _read_log(self, log: Path | None, chosen: str | None, only_first: bool = False) -> bool:
        """Switch to `log`. `only_first`: not if there is one by now (the player chose it)."""
        with self._lock:
            tailer = self._make_tailer(log, {}) if log else None  # its end, not the old offset
        events = tailer.poll() if tailer else []  # megabytes: not under the lock tick() needs
        with self._lock:
            if self._closed or only_first and self._tailer is not None:
                return False
            with pairs.transaction(self._db):
                self.set_setting("log.path", chosen)
                self._cursor = {}
                self.set_setting(_CURSOR_KEY, {})
                if tailer:
                    self._take_events(tailer, events, session=False)
            self._tailer = tailer
            self._rebuild_tracking()
            self._stats_landed = True  # the next tick() reports the change
        self._refresh_pair_state()
        return True

    def find_client_log(self, game: Path | None = None) -> bool:
        """Without a log yet, look for it again: the game may have been started since. `game` is
        the running game's program, whose folder has it wherever it is installed. Off the UI
        thread, as set_client_log()."""
        if self._closed:
            return False
        if self._config_ini is None:  # made by the game's first start, too
            self._config_ini = config_ini_path()
        if self._tailer is not None or (log := find_client_log(game=game)) is None:
            return False
        return self._read_log(log, None, only_first=True)

    def _poll(self, session: bool) -> None:
        t = self._tailer
        if t is None:
            return
        events = t.poll()
        if t.offset != self._cursor.get("offset") and (client := self._client) is not None:
            client.touch()  # any new Client.txt bytes keep a running engine alive
        if session or not events:
            self._take_events(t, events, session)
        else:  # the backlog at start: one commit, not one per line
            with pairs.transaction(self._db):
                self._take_events(t, events, session)

    def _take_events(self, t: Tailer, events: list[Any], session: bool) -> None:
        """Store what `t` just read. Call with the lock held."""
        gen = t.file_gen or ""
        own = self._own_names()
        for ev, offset in zip(events, t.event_offsets, strict=True):
            rec = _event_record(ev)
            if rec is None:
                continue
            kind, payload = rec
            name = payload.get("character")
            # Chat is thousands of lines; only a change of character is a signal. The user's
            # "I'm on it" moves who is playing without a line, so both must agree.
            if (
                kind == "own_chat"
                and name == self._signal_char
                and self._playing.current in (None, name)
            ):
                continue
            event_id, new = self._store_event(ev.ts, kind, payload, gen, offset)
            unseen = event_id not in self._seen
            self._seen.add(event_id)
            # Another process (`poecoach status`) may have stored the line first: it still counts
            # here. Start-up folds from the database instead.
            if session and unseen:
                if event_id > self._folded_id:
                    self._feed(kind, payload, own, ev.ts.isoformat())
                    new = True
                if kind == "death" and name in own and event_id > self._start_id:
                    self._deaths[name] += 1
            # a party member's level line never counts as who was last signalled
            if new and kind in _SIGNAL_KINDS and (name is None or name in own):
                self._signal_char = name
        cursor = {"offset": t.offset, "file_gen": t.file_gen}
        if cursor != self._cursor:
            self._cursor = cursor
            self.set_setting(_CURSOR_KEY, cursor)

    def _store_event(
        self, ts: datetime, kind: str, payload: dict[str, Any], gen: str, offset: int
    ) -> tuple[int, bool]:
        """INSERT OR IGNORE; the event's row id, and True if this call added it."""
        name = payload.get("character")
        char_id = last = None
        if name:
            if kind == "level":
                last = self._db.execute(
                    "SELECT substr(ts, 1, 10) AS day, json_extract(payload, '$.level') AS level "
                    "FROM log_events WHERE kind = 'level' "
                    "AND json_extract(payload, '$.character') = ? "
                    "ORDER BY day DESC, id DESC LIMIT 1",
                    (name,),
                ).fetchone()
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
        record = (ts.isoformat(), json.dumps(payload, sort_keys=True))
        with pairs.transaction(self._db):  # the line and what it marks land together
            cur = self._db.execute(
                "INSERT OR IGNORE INTO log_events "
                "(ts, character_id, kind, payload, source, file_gen, file_offset) "
                "VALUES (?, ?, ?, ?, 'Client.txt', ?, ?)",
                (record[0], char_id, kind, record[1], gen, offset),
            )
            # A lower level on a later line: the name was reused (as in level_history).
            # An older log read later is no drop.
            if (
                cur.rowcount == 1
                and last
                and payload["level"] < last["level"]
                and ts.date().isoformat() >= last["day"]
                # nor is a copied or replaced log repeating a line already stored
                and not self._db.execute(
                    "SELECT 1 FROM log_events "
                    "WHERE kind = 'level' AND ts = ? AND payload = ? AND id <> ?",
                    (*record, cur.lastrowid),
                ).fetchone()
            ):
                self._drop_old_character(char_id, payload["level"])
        if cur.rowcount == 1:
            return cur.lastrowid, True
        row = self._db.execute(
            "SELECT id FROM log_events "
            "WHERE source = 'Client.txt' AND file_gen = ? AND file_offset = ?",
            (gen, offset),
        ).fetchone()
        return row["id"], False

    def _drop_old_character(self, char_id: int, level: int) -> None:
        """The name was reused. What is stored now is the old character's: the user is asked
        about its gear and checks (answer_remade); what comes later is the new one's."""
        # a choice of the user's stays: it may be a plan; nothing is taken yet
        self._db.execute(
            "DELETE FROM quest_choices WHERE character_id = ? AND (source = 'auto' OR value = ?)",
            (char_id, quests_mod.DONE),
        )
        self._autofilled = self._gem_done = None
        self._db.execute("UPDATE characters SET level = ? WHERE id = ?", (level, char_id))
        for table in ("captured_gear", "evaluations"):
            self._db.execute(
                f"UPDATE {table} SET stale = 1 WHERE character_id = ? AND stale = 0", (char_id,)
            )
        ownstore.set_stale(self._db, char_id)
        for key in ("rewards.had", "questions.asked"):
            told = self.get_setting(key) or {}
            if told.pop(str(char_id), None):
                self.set_setting(key, told)

    def _claim_placeholder(self, char_id: int) -> None:
        """Gear, quest answers and calibrations the old app kept under 'My character' go to the
        first character the user chooses, once. Its own rows win a clash; the losers stay under
        the placeholder."""
        db = self._db
        mine = db.execute(
            "SELECT id FROM characters WHERE name = ?", (pairs.PLACEHOLDER,)
        ).fetchone()
        if mine is None or mine["id"] == char_id:
            return
        with pairs.transaction(db):
            if self.get_setting("pairs.claimed"):
                return
            db.execute(
                "UPDATE OR IGNORE captured_gear SET character_id = ? WHERE character_id = ?",
                (char_id, mine["id"]),
            )
            # The user's placeholder answer beats the real character's auto row.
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
            for table in ("calibrations", "evaluations"):
                db.execute(
                    f"UPDATE {table} SET character_id = ? WHERE character_id = ?",
                    (char_id, mine["id"]),
                )
            used = " OR ".join(
                f"EXISTS (SELECT 1 FROM {t} WHERE character_id = c.id)"
                for t in (
                    "snapshots",
                    "log_events",
                    "tree_revisions",
                    "captured_gear",
                    "quest_choices",
                    "calibrations",
                )
            )
            sql = f"DELETE FROM characters AS c WHERE c.id = ? AND NOT ({used})"
            db.execute(sql, (mine["id"],))
            self.set_setting("pairs.claimed", True)

    def _last_signal_char(self) -> str | None:
        own = self._own_names()
        for row in self._db.execute(
            "SELECT kind, payload FROM log_events WHERE kind IN "
            "('level', 'death', 'own_chat', 'log_opened') ORDER BY id DESC"
        ):
            if row["kind"] == "log_opened":
                return None
            if (name := json.loads(row["payload"]).get("character")) in own:
                return name
        return None

    def _fold_stored_events(self) -> None:
        marks = ",".join("?" * len(_REPLAY_KINDS))
        last = self._db.execute("SELECT MAX(id) FROM log_events").fetchone()[0] or 0
        rows = self._db.execute(
            f"SELECT ts, kind, payload FROM log_events WHERE kind IN ('zone', {marks}) "
            # By day, then as read: the autumn clock change repeats an hour, and an older
            # log read later gets higher ids.
            "AND id <= ? ORDER BY substr(ts, 1, 10), id",
            (*_REPLAY_KINDS, last),
        ).fetchall()
        self._folded_id = last
        own = self._own_names()
        for row in rows:
            self._feed(row["kind"], json.loads(row["payload"]), own, row["ts"])

    def _rebuild_tracking(self) -> None:
        """A character became the user's own: its stored events now count."""
        if self._tailer:
            self._tailer.own_characters = self._own_names()
        self._playing, self._replay = Playing(), Replay()
        self._fold_stored_events()
        self._signal_char = self._last_signal_char()
        self._live = self._compute_live()

    def _feed(self, kind: str, p: dict[str, Any], own: set[str], ts: str) -> None:
        # Stored lines may be a party member's: they must not move anyone.
        if (name := p.get("character")) is not None and name not in own:
            return
        self._playing.feed(kind, p)
        self._replay.feed(kind, p, ts)

    def _compute_live(self) -> LiveState:
        """The chosen character's state, never "whoever the log named last"."""
        engine = EngineState(version=None, status=EngineLiveStatus.OFF)  # no PoB engine in Phase 1
        row = self._pair
        if row is None:
            return LiveState(engine=engine)
        name = row["character"]
        t = self._playing.track(name)
        if t.level is None:  # no level line yet: what the characters table knows
            t.class_, t.ascendancy, t.level = row["class"], row["ascendancy"], row["level"]
        base = LiveState(
            character=name,
            # LiveState.class_ keeps showing the ascendancy once ascended, as before.
            class_=t.ascendancy or t.class_,
            ascendancy=t.ascendancy,
            level=t.level,
            act=t.act,
            zone=t.zone,
            deaths_session=self._deaths[name],
            gear=self._gear_ref(self._mine) if self._mine else None,
            engine=engine,
        )
        stage = self._current_stage(base)
        if stage is None:
            return base
        return dataclasses.replace(
            base, stage_id=self._stage_ids.get(str(stage.build.path)), stage_label=stage.label
        )

    # -- my build (PoB2 saves, pasted code, Ctrl+C overrides) -----------------------------

    def sync_my_build(self, pair_id: int | None = None) -> str:
        """Import the save of a pair (None = the active one); it is not activated.
        'updated' | 'unchanged' | 'none' (no save pair, or an unreadable file)."""
        with self._lock:
            if pair_id is None:
                if self._pair is None:
                    return "none"
                pair_id = self._pair["id"]
            row = pairs.pair_row(self._db, pair_id)
        if row["build_kind"] != "save":
            return "none"
        path = Path(row["build_path"])
        read = read_save(path)
        if read is None:
            return "none"
        try:
            read_pob_xml(read.gear.xml)
        except PobCodeError as e:
            log.warning("unreadable PoB build %s: %s", path, e)
            return "none"
        with self._lock:
            with pairs.transaction(self._db):
                now = pairs.pair_row(self._db, pair_id)
                if now["build_kind"] != "save" or now["build_path"] != row["build_path"]:
                    return "none"  # the source changed while the file was read
                sid = now["build_snapshot_id"]
                old = self._db.execute(
                    "SELECT sha256 FROM snapshots WHERE id = ?", (sid,)
                ).fetchone()
                changed = old is None or old["sha256"] != read.gear.sha256
                if changed:
                    sid = self._insert_snapshot(read.gear, "mine", path, read.mtime_ns)
                pairs.set_build(self._db, pair_id, "save", path, sid, read.mtime_ns)
            if changed:
                self._apply_source_change(pair_id)
        self._refresh_pair_state()
        return "updated" if changed else "unchanged"

    def paste_pob_code(self, text: str, role: str = "mine") -> SnapshotRef:
        """Store a pasted PoB code (or XML) as the active pair's build, or as its guide (role
        'guide': its item sets become the stages). Raises PobCodeError (str(e) is for the user)
        for links, PoE1 builds and anything that isn't a PoB2 code, and PairError with no pair."""
        if role not in ("mine", "guide"):
            raise ValueError(f"Unknown role: {role}")
        choice = SourceChoice("code", code=text)
        if not text.strip():
            raise PobCodeError("Paste a PoB code first.")
        self._read_source(choice, role)  # a bad code is reported before a missing pair
        with self._lock:
            if self._pair is None:
                raise PairError("no_pair", "Choose a pair first.")
            pair_id = self._pair["id"]
        if role == "mine":
            self._save_sources(pair_id, build=choice)
            with self._lock:
                assert self._mine is not None
                return self._gear_ref(self._mine)
        self._save_sources(pair_id, guide=choice)
        with self._lock:
            row = self._db.execute(
                "SELECT taken_at, level FROM snapshots WHERE id = ?",
                (self._pair["guide_snapshot_id"],),
            ).fetchone()
        return SnapshotRef(
            source="code", name="Pasted guide", taken_at=row["taken_at"], level_at=row["level"]
        )

    def _load_pasted_guide(self) -> None:
        sid = self._pair["guide_snapshot_id"] if self._pair else None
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

    def mark_equipped(self, slot: str, item_text: str, pair_gen: int | None = None) -> None:
        """Record that `item_text` is worn in PoB slot `slot`. Needs no PoB build.
        `pair_gen` is the card's CardResult.pair_gen: a card for another pair writes nothing."""
        if slot not in POB_GEAR_SLOTS:
            raise ValueError(f"Unknown PoB slot: {slot}")
        if not item_text.strip():
            raise ValueError("No item text: copy the item again.")
        with self._lock:
            if pair_gen is not None and pair_gen != self._pair_gen:
                raise PairError("stale_card", "Card was for another pair")
            if refusal := self._record_refusal():
                raise refusal
            self._set_captured(slot, item_text)

    def confirm_worn_replacement(
        self,
        slot: str,
        item_text: str,
        pair_gen: int | None = None,
        basis: tuple[Any, ...] | None = None,
    ) -> None:
        """The user said yes to a CardResult.worn_conflict: `item_text` replaces what `slot` has.
        With the card's `basis`, nothing is written if it has moved: what the card asked about
        may no longer be what's worn."""
        with self._lock:  # compare and write in one hold
            same_pair = pair_gen is None or pair_gen == self._pair_gen  # else: stale_card
            if same_pair and basis is not None and basis != self.verdict_basis:
                raise PairError("outdated_card", "Your build changed. Copy the item again.")
            self.mark_equipped(slot, item_text, pair_gen)

    def worn_match(self, item_text: str) -> WornMatch:
        """How `item_text` relates to what's worn, by the rule the overlay card uses."""
        with self._lock:
            return match_worn(item_text, self._worn_items())

    # -- worn-gear capture (Ctrl+C into captured_gear; plan §2) --------------------------

    def capture_plan(self) -> tuple[CaptureSlot, ...]:
        with self._lock:
            return self._plan()

    def capture_begin(self) -> CaptureSlot | None:
        """Turn capture mode on and name the first slot still needed."""
        with self._lock:
            if self._record_refusal():
                self.set_setting("capture.active", False)
                return None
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

    def nothing_worn(self, slot: str, pair_gen: int | None = None) -> CaptureSlot | None:
        """The player wears nothing in `slot`: kept until an item is captured there. A skipped
        slot only means "not now", so nothing is compared with it as if it were empty."""
        _check_capture_slot(slot)
        with self._lock:
            if refusal := self._record_refusal():  # before anything is taken away
                raise refusal
            self.clear_captured(slot, pair_gen)
            if (cid := self._character_id()) is not None:
                ownstore.save_empty_slots(
                    self._db, cid, {*ownstore.empty_slots(self._db, cid), slot}
                )
            return self._next_needed()

    def clear_captured(self, slot: str, pair_gen: int | None = None) -> None:
        """Forget the captured item in `slot`. `pair_gen` is the page's PageData.pair_gen:
        PairError("stale_card") and nothing deleted if another pair is active by now."""
        _check_capture_slot(slot)
        with self._lock:
            if pair_gen is not None and pair_gen != self._pair_gen:
                raise PairError("stale_card", "Page was for another pair")
            cid = self._character_id()
            if cid is not None:
                self._db.execute(
                    "DELETE FROM captured_gear WHERE character_id = ? AND slot = ? AND stale < 2",
                    (cid, slot),
                )
                self._forget_empty(cid, slot)
                self._gear_gen += 1
            self._capture_skipped.discard(slot)

    def _forget_empty(self, character_id: int, slot: str) -> None:
        empty = ownstore.empty_slots(self._db, character_id)
        if slot in empty:
            ownstore.save_empty_slots(self._db, character_id, empty - {slot})

    @property
    def pair_gen(self) -> int:
        """Changes with every switch of pair or source. Read it when a walk or a page starts
        and hand it back with the write."""
        return self._pair_gen

    def capture_item(
        self,
        text: str,
        slot: str | None = None,
        pair_id: int | None = None,
        pair_gen: int | None = None,
    ) -> CaptureResult:
        """Store a copied item as worn. `slot` None = the first slot still needed. Never raises
        for bad text: the reason_code says what to tell the user. `pair_id` is the pair the
        walk was started for: PairError("stale_card") and nothing written if it isn't active.
        `pair_gen` does the same for the selection, since a deleted pair's id is reused."""
        if slot is not None:
            _check_capture_slot(slot)
        item = parse_item(text)
        with self._lock:
            if (pair_id is not None and (self._pair is None or self._pair["id"] != pair_id)) or (
                pair_gen is not None and pair_gen != self._pair_gen
            ):
                raise PairError("stale_card", "Gear was for another pair")
            cands = self._worn_slots_for(text, item, slot)
            if isinstance(cands, CaptureResult):
                return cands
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

    def _worn_slots_for(
        self, text: str, item: Any, slot: str | None
    ) -> tuple[str, ...] | CaptureResult:
        """The slots `item` can be worn in, or what came of it when it isn't worn gear. Call with
        the lock held."""
        if refusal := self._record_refusal():
            return CaptureResult(ok=False, reason_code=refusal.code, message=str(refusal))
        if not isinstance(item, ParsedItem):
            if is_foreign(text):
                return self._refuse("not_english", "Set the game to English to read its items.")
            return self._refuse("not_item", "That isn't an item. Copy it in game with Ctrl+C.")
        item_class = (item.item_class or "").lower()
        if item.rarity.lower() == "gem" or "gem" in item_class:
            return self._capture_gem(text, item)
        if item_class.startswith("jewel"):
            return self._capture_jewel(text, slot)
        ids = ITEM_SLOT_BUILD_IDS.get(item.slot or "", ())
        cands = {s: None for b in ids if (s := pob_slot(b)) is not None}
        if item.slot == "weapon":  # a one-hander goes in the off hand too
            cands |= {s: None for n in (1, 2, 3) for s in candidate_slots(item.item_class, n)}
        return tuple(cands) or self._refuse("not_gear", "That doesn't go in a worn slot.")

    def capture_worn(
        self, text: str, pair_gen: int | None = None, *, twin: bool = False
    ) -> CaptureResult:
        """A copy made during setup, where the player goes through what they wear in any order. It
        goes in the first slot for it that nobody has said anything about and never replaces an
        item, so an item copied to look at can't take a known one's place. `twin`: the player
        does wear two of the same. `pair_gen` as for clear_captured."""
        item = parse_item(text)
        with self._lock:
            if pair_gen is not None and pair_gen != self._pair_gen:
                raise PairError("stale_card", "Gear was for another pair")
            cands = self._worn_slots_for(text, item, None)
            if isinstance(cands, CaptureResult):
                return cands
            free = [s.slot for s in self._setup_slots() if s.state == "needed"]
            slot = next((s for s in free if s in cands), None)
            if not twin and match_worn(text, self._worn_items()).kind == "exact":
                return self._refuse("duplicate", "You copied that one already.", slot)
            if slot is None:
                return self._refuse(
                    "no_open_slot", "Nothing is missing there. Click a slot to change it."
                )
            self._set_captured(slot, text)
            return self._captured_result(slot, f"Got {item.name or item.base}.")

    def _capture_jewel(self, text: str, slot: str | None) -> CaptureResult:
        if slot is not None and not slot.startswith("Jewel:"):
            return self._refuse("wrong_slot", f"That's a jewel. Copy your {_label(slot)}.", slot)
        if slot is None:
            free = self._free_jewel_sockets()
            if len(free) == 1:
                slot = f"Jewel:{free[0]}"
            else:
                # hidden rows too: a new jewel must not overwrite a cleared one
                used = {
                    r["slot"]
                    for r in self._db.execute(
                        "SELECT slot FROM captured_gear WHERE character_id = ?",
                        (self._character_id(),),
                    )
                }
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

    def _class_now(self) -> tuple[str | None, str | None]:
        """(class, ascendancy) of the chosen character. LiveState.class_ shows the ascendancy, so
        the base class comes from the log."""
        track = self._playing.track(self._pair["character"])
        if track.level is None:
            return self._pair["class"], self._pair["ascendancy"]
        return track.class_, track.ascendancy

    def _own_build(self) -> OwnBuild | None:
        """The chosen character without a PoB build, or None when there is one or too little is
        known. Call with the lock held."""
        if self._pair is None or self._mine is not None:
            return None
        layout = self.tree_layout()
        if layout is None:
            return None
        found = self._current_family_stage(self._live)
        stage = found[1] if found else None
        class_, ascendancy = self._class_now()
        cid = self._pair["character_id"]
        log_tree = self._log_tree(layout)
        gems, confirmed = ownstore.gems(self._db, cid)
        attributes = ownstore.attributes(self._db, cid, _attribute_refunds(layout, log_tree))
        known = (log_tree, stage, self._live.level, class_, ascendancy, gems, confirmed, attributes)
        if self._own is None or self._own[0] is not layout or self._own[1] != known:
            build = own_build(
                layout,
                self._tree_graph(layout),
                class_=class_,
                ascendancy=ascendancy,
                level=self._live.level,
                replayed=log_tree,
                stage=stage,
                skills=gems,
                confirmed=confirmed,
                attributes=attributes,
            )
            self._own = (layout, known, build)
        return self._own[2]

    def _own_skills(self) -> tuple[PobSkill, ...] | None:
        """The gems the player confirmed, as the socket groups of a build; None before that, and
        with a PoB build, which has them. Call with the lock held."""
        if self._pair is None or self._mine is not None:
            return None
        gems, confirmed = ownstore.gems(self._db, self._pair["character_id"])
        if not confirmed:
            return None
        level = self._live.level
        groups = levelled(gems, level) if level is not None else gems
        return tuple(PobSkill(tuple(g), False, True) for g in groups if g and g[0].enabled)

    def _own_gear_known(self) -> bool:
        """Has the player told in setup what the character wears, and its gems?"""
        with self._lock:
            return self._own_skills() is not None and all(
                s.state != "needed" for s in self._setup_slots()
            )

    def own_gems(self) -> OwnGems | None:
        """The gems a character without a PoB build is judged with, for the player to correct;
        None when there is a PoB build (it has them) or nothing to start from."""
        with self._lock:
            if self._pair is None or self._mine is not None:
                return None
            held, confirmed = ownstore.gems(self._db, self._pair["character_id"])
            found = self._current_family_stage(self._live)
            level = self._live.level or 1
            groups = gems_now(found[1] if found else None, level, held, confirmed)
            return OwnGems(groups, confirmed, gem_level(level)) if groups or confirmed else None

    @staticmethod
    def gems_to_add(support: bool) -> tuple[PobGem, ...]:
        """Every skill or support gem there is, by name, for the player to add to theirs."""
        found = {
            name: PobGem(name, f"Metadata/Items/Gems/{key}", 1 if support else None, True, 0)
            for key, (name, type_, _) in gem_table().items()
            if (type_ == "Support" if support else key.startswith("SkillGem"))
        }
        return tuple(sorted(found.values(), key=lambda g: g.name))

    def set_own_gems(
        self, groups: Sequence[Sequence[PobGem]] | None, pair_gen: int | None = None
    ) -> None:
        """The gems the player says they have, a skill first in each group; a skill switched off
        stays listed and doesn't count. None = the guide's again. `pair_gen` as for
        clear_captured."""
        with self._lock:
            self._check_own(pair_gen)
            ownstore.save_gems(
                self._db, self._pair["character_id"], groups or (), confirmed=groups is not None
            )
            self._gem_done = None  # taking it back would undo this too
            self._gear_gen += 1

    def set_attributes(self, readings: Mapping[str, float], pair_gen: int | None = None) -> bool:
        """Str, Dex and Int as the game shows them, with all worn gear copied: which attribute the
        Attribute passives give follows from the difference. False, and nothing kept, when no
        choice explains it. PairError("not_ready") without current numbers. No engine work."""
        game = {a: readings[a] for a in ownstore.ATTRIBUTES}
        calibrate_mod.clean_readings(game)
        with self._lock:
            self._check_own(pair_gen)
            own, stats = self._own_build(), self._stats
            xml, _why, _code = self._build_for_engine()
            if own is None or stats is None or xml is None or self._stats_sha != _sha(xml):
                raise PairError("not_ready", "Your numbers aren't ready yet.")
            if not self._not_copied(own).isdisjoint((*BODY_SLOTS, *candidate_slots("Wands", 1))):
                raise PairError("not_ready", "Copy all the gear you wear first.")
            app = {"str": stats.str_, "dex": stats.dex, "int": stats.int_}
            guessed = {a: len(ns) for a, ns in own.spec.attributes.items()}
            counts = calibrate_mod.attribute_counts(game, app, guessed)
            if counts is None:
                return False
            layout = self.tree_layout()
            refunds = _attribute_refunds(layout, self._log_tree(layout))
            ownstore.save_attributes(self._db, self._pair["character_id"], counts, refunds)
            self._gear_gen += 1
            return True

    def _check_own(self, pair_gen: int | None) -> None:
        """PairError when what the player says can't be kept. Call with the lock held."""
        if pair_gen is not None and pair_gen != self._pair_gen:
            raise PairError("stale_card", "Page was for another pair")
        if self._pair is None:
            raise PairError("no_pair", "Choose a pair first.")
        if self._mine is not None:
            raise PairError("has_build", "Your PoB build has these already.")
        if refusal := self._record_refusal():
            raise refusal

    def _capture_gem(self, text: str, item: ParsedItem) -> CaptureResult:
        """A copied skill gem: its level and quality go to the player's gems. A Ctrl+C on a
        socketed support copies its parent skill, so supports are ticked, never copied."""
        if self._mine is not None:
            return self._refuse("gem_from_pob", "Your gems come from your PoB build.")
        if not is_skill_gem(item.name):
            return self._refuse("not_skill", "Copy the skill gem itself. Tick supports in the app.")
        own = _GEM_OWN_LEVELS.search(text) or _GEM_LEVEL.search(text)
        level, quality = int(own[1]) if own else None, item.quality or 0
        self._check_own(None)
        cid, name = self._pair["character_id"], item.name.lower()
        held, confirmed = ownstore.gems(self._db, cid)
        at = next((i for i, g in enumerate(held) if g[0].name.lower() == name), len(held))
        old = held[at] if at < len(held) else (PobGem(item.name, "", None, True),)
        gem = dataclasses.replace(old[0], level=level, quality=quality, enabled=True)
        # one copied gem says nothing about the others
        groups = (*held[:at], (gem, *old[1:]), *held[at + 1 :])
        ownstore.save_gems(self._db, cid, groups, confirmed)
        self._gem_done = None  # taking it back would undo this too
        self._gear_gen += 1
        said = f"{item.name}, level {level}." if level else f"{item.name}."
        return CaptureResult(True, None, "gem", said, self._next_needed())

    def _not_copied(self, own: OwnBuild | None) -> frozenset[str]:
        """Without a PoB build (`own`): the slots nobody has said anything about. Call with the
        lock held."""
        if own is None or self._mine is not None:
            return frozenset()
        cid = self._character_id()
        old = {  # worn before the character was remade, and nobody has said it still is
            r["slot"]
            for r in self._db.execute(
                "SELECT slot FROM captured_gear WHERE character_id = ? AND stale > 0", (cid,)
            )
        }
        worn = {s: raw for s, raw in self._captured().items() if s not in old}
        empty = ownstore.empty_slots(self._db, cid)
        out = {s for s in POB_GEAR_SLOTS if s not in worn and s not in empty}
        for n in (1, 2, 3):
            main, off = candidate_slots("Wands", n)
            if off in out and self._fills_both_hands(worn.get(main), own):
                out.discard(off)
        return frozenset(out)

    def _fills_both_hands(self, raw: str | None, own: OwnBuild | None) -> bool:
        """Does this main hand leave no room for more? Not a bow, nor with the passive that makes
        one hand enough."""
        held = parse_item(raw) if raw else None
        class_ = held.item_class if isinstance(held, ParsedItem) else None
        if class_ not in TWO_HANDED_CLASSES or class_ == "Bows":
            return False
        nodes = self.tree_layout().nodes if own is not None else {}
        taken = own.spec.nodes if own is not None else ()
        return not any(nodes[n].get("sid") == _ONE_HANDS_TWO_HANDERS for n in taken)

    # -- setup: what is still to ask -----------------------------------------------------

    def setup_state(self) -> Setup:
        """What to ask next about the active pair, or whom to follow without one. Reads only the
        engine's own small files and, once, the tree layout."""
        with self._lock:
            gen = self._pair_gen
            if self._pair is None:
                found = pairs.detected_characters(self._db, self._roster, self._playing.current)
                return Setup("who", characters=likeliest(found), gen=gen)
            later = frozenset(self._put_off().get(str(self._pair["character_id"]), ()))
            if later.issuperset(STEPS[:-1]):  # finished before there was a "check"
                later |= {"check"}
            needs, family = set(), self._current_family()
            if family is None and self._pair["guide_kind"] is None:
                needs.add("guide")  # a chosen guide whose file is gone is said elsewhere
            if self._engine.status().state not in ("ready", "update_available"):
                needs.add("engine")
            slots, worn = (), self._mine is not None
            if self._mine is None:
                slots = self._setup_slots()
                if any(s.state == "needed" for s in slots):
                    needs.add("gear")
                if not ownstore.gems(self._db, self._pair["character_id"])[1]:
                    needs.add("gems")
                own = self._own_build()
                # the numbers say nothing while some gear isn't known, or without any, and there
                # are none without a level and a tree
                worn = "gear" not in needs and any(s.state == "captured" for s in slots)
                worn = worn and own is not None
                if worn and own.assumed.attributes:
                    needs.add("attributes")
            # guessed attributes would make life differ by themselves
            if worn and not needs & {"engine", "attributes"} and self.last_calibration() is None:
                needs.add("check")
            return Setup(
                next_step(needs, later),
                slots=slots,
                later=later & needs,
                guide=download.guide_title(family) if family is not None else "",
                has_build=self._mine is not None,
                who=self._pair["character"],
                gen=gen,
                done=later.issuperset(STEPS),
            )

    def setup_later(self, step: str) -> None:
        """The player puts `step` off: it isn't asked again before setup_again()."""
        if step not in STEPS:
            raise ValueError(f"Unknown setup step: {step}")
        self._put_off_steps(lambda had: {*had, step})
        if step == "check":  # the page's own offer to compare would ask the same again
            self.mark_calibration_nudged()

    def setup_again(self) -> None:
        """Ask the active character's put-off steps again."""
        self._put_off_steps(lambda had: set())

    def setup_done(self) -> None:
        """Nothing is left to ask. What opens up later (one more Attribute passive, a cleared slot)
        waits until the player wants it: setup never comes back over the page by itself."""
        self._put_off_steps(lambda had: set(STEPS))

    def _put_off(self) -> dict[str, list[str]]:
        """character id -> the setup steps the player put off."""
        return self.get_setting("setup.later") or {}

    def _put_off_steps(self, change: Callable[[set[str]], set[str]]) -> None:
        with self._lock:
            if self._pair is None:
                raise PairError("no_pair", "Choose a pair first.")
            held, cid = self._put_off(), str(self._pair["character_id"])
            steps = change(set(held.pop(cid, ())))
            self.set_setting("setup.later", held | ({cid: sorted(steps)} if steps else {}))

    def _setup_slots(self) -> tuple[CaptureSlot, ...]:
        """The ten slots every answer rests on, with what is known of each: a skipped one is still
        needed. Call with the lock held."""
        cid = self._character_id()
        empty = ownstore.empty_slots(self._db, cid) if cid is not None else frozenset()
        hands = candidate_slots("Wands", 1)
        out = []
        for row in self._plan():
            if row.slot not in (*hands, *BODY_SLOTS):
                continue
            if row.state == "skipped" and row.slot not in empty:
                row = dataclasses.replace(row, state="needed")
            if row.slot == hands[1] and row.state == "needed":
                if self._fills_both_hands(self._captured().get(hands[0]), self._own_build()):
                    continue
            out.append(row)
        return tuple(out)

    def _has_sockets(self, own: OwnBuild) -> bool:
        """Does the tree have jewel sockets? What is in them isn't in the numbers."""
        layout = self.tree_layout()
        return layout is not None and not set(layout.socket_ids).isdisjoint(own.spec.nodes)

    def _log_tree(self, layout: TreeLayout) -> ReplayedTree | None:
        """The chosen character's tree as the Client.txt replay sees it."""
        if self._pair is None:
            return None
        name = self._pair["character"]
        if self._sids is None or self._sids[0] is not layout:
            self._sids = (layout, sid_index(layout))
        return self._replay.resolve(name, layout, self._sids[1])

    def _allocated_nodes(
        self, layout: TreeLayout
    ) -> tuple[frozenset[int], SpecData | None, ReplayedTree | None]:
        """(allocated node ids, my tree if any, the log replay if any): the PoB tree or the
        stored edits, with the log's allocations on top. A refund in the log never removes a
        node of that tree (the log is a hint). Call under `_lock`."""
        own = self._own_spec(self._mine_xml())
        spec = own[2].spec if own else None
        replayed = self._log_tree(layout)
        nodes = set(spec.nodes) if spec else set()
        if replayed:
            nodes.update(set(replayed.nodes) - (own[2].log_seen if own else set()))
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
        cid = self._character_id()
        passed = self._capture_skipped | (ownstore.empty_slots(self._db, cid) if cid else set())
        rows: list[CaptureSlot] = []
        for slot in _CAPTURE_ORDER:
            if slot in captured:
                state, raw = "captured", captured[slot]
            elif slot in pob:
                state, raw = "from_pob", pob[slot]
            else:
                state, raw = ("skipped" if slot in passed else "needed"), None
            rows.append(CaptureSlot(slot, _label(slot), state, _item_name(raw) if raw else None))
        jewels = sorted((s for s in captured if s.startswith("Jewel:")), key=_jewel_no)
        rows += [CaptureSlot(s, "Jewel", "captured", _item_name(captured[s])) for s in jewels]
        return tuple(rows)

    def _next_needed(self) -> CaptureSlot | None:
        return next((p for p in self._plan() if p.state == "needed"), None)

    def _character_id(self) -> int | None:
        """The chosen character, or None with no active pair."""
        return self._pair["character_id"] if self._pair else None

    def _visible_captures(self) -> dict[str, tuple[str, str]]:
        cid = self._character_id()
        if cid is None:
            return {}
        sid = self._mine["id"] if self._mine else None
        return pairs.visible_captures(self._db, cid, sid, self._pob_slots())

    def _captured(self, all_slots: bool = False) -> dict[str, str]:
        """slot -> raw text of this character's captured gear (jewels only if `all_slots`)."""
        rows = self._visible_captures()
        return {s: raw for s, (raw, _) in rows.items() if all_slots or s in POB_GEAR_SLOTS}

    def _captured_rows(self) -> dict[str, tuple[str, str]]:
        """slot -> (raw text, captured at) of this character's worn-slot captures."""
        return {s: v for s, v in self._visible_captures().items() if s in POB_GEAR_SLOTS}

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
        """The XML the engine loads (step 2.9), or None: my build's snapshot with the tree edits
        and the captured gear on top, all 17 quest inputs written (this character's choices,
        else the snapshot's own, else PoB's defaults) and the current act's resistance penalty.
        With no snapshot: what the log, the guide and the captured gear say (core/ownbuild.py),
        ComposeError("incomplete") when that is gear alone. None = nothing to compose from.
        Raises ComposeError (a ValueError) when that composition is invalid."""
        return self._compose()

    def _compose(self, logged_only: bool = False) -> str | None:
        """`current_build_xml`; `logged_only` leaves out the passives only the guide knows of."""
        with self._lock:
            captured = self._captured()
            row = None
            if self._mine is not None:
                row = self._db.execute(
                    "SELECT xml, character_id FROM snapshots WHERE id = ?", (self._mine["id"],)
                ).fetchone()
            mine = self._own_build() if row is None else None
            if row is None and mine is None and not captured:
                return None
            if mine is not None and logged_only:
                mine = without_guess(mine)
            cid = self._character_id()
            quests = self._quest_inputs(cid, row["xml"] if row else None)
            act = self._live.act
            level = self._live.level
            own = self._own_spec(row["xml"]) if row else None
            base = self._build_xml() if row else None
        # without edits the tree is not rewritten: the XML stays as it was
        edited = own[2].spec if own and own[2].edited else None
        layout = self.tree_layout() if edited else None
        if layout is not None and layout.tree_version != edited.tree_version:
            layout = None  # another tree's ids can't vouch for these
        return compose_xml(
            base_xml=base,
            level=None if row else level,
            spec=mine.spec if mine else edited,
            skills=mine.skills if mine else None,
            # PoB's own nodes stay valid: one the layout lacks must not stop every number
            valid_nodes=layout.nodes.keys() | _tree_nodes(own[1]) if layout else None,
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

    def _autofill_due(self) -> None:
        """The quest auto-fill, ahead of the compose that would otherwise do it in the middle of
        a check and outdate that very check. No database work until the character, its confirmed
        act or the build changes. Call with the lock held."""
        if self._pair is None:
            return
        due = (
            self._character_id(),
            self._playing.track(self._pair["character"]).confirmed_act,
            self._mine["id"] if self._mine else None,
        )
        if due != self._autofilled:
            self._autofill_quests(due[0], self._mine_xml())
            self._autofilled = due

    def _autofill_quests(self, character_id: int, base_xml: str | None) -> None:
        """Stat quests of the acts finished (the act at the chosen character's last own signal)
        become `auto`/done unless the user or this character's own PoB build already says
        something: a pasted build's explicit quest config is never overridden. Choices are never
        filled."""
        explicit = quest_inputs(base_xml) if base_xml else {}
        stamp = datetime.now(UTC).isoformat(timespec="seconds")
        act = self._playing.track(self._pair["character"]).confirmed_act
        for key in quests_mod.auto_done(act):
            if key not in explicit:
                added = self._db.execute(
                    "INSERT OR IGNORE INTO quest_choices "
                    "(character_id, quest_key, value, source, updated_at) "
                    "VALUES (?, ?, ?, 'auto', ?)",
                    (character_id, key, quests_mod.DONE, stamp),
                )
                self._gear_gen += added.rowcount

    def quest_rewards(self) -> tuple[QuestRow, ...]:
        """All 29 quest rows in the engine's order. `value` is what the build uses: this
        character's stored choice, else the snapshot's own config (source `pob`), else PoB's
        default (stat done, list nothing; source `auto`, `reached` says whether the log has
        reached the act). Point quests are `done` once their act is past and cannot be set."""
        with self._lock:
            base = self._mine_xml()
            cid = self._character_id()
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
            if act is None and self._pair and self._playing.track(self._pair["character"]).endgame:
                # Maps have no act, but the campaign is behind: every quest is reached.
                act = max(q.act for q in quests_mod.quests()) + 1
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
                    info=q.info,
                    reward=q.stat or (value if value in q.options else " or ".join(q.options)),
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

    def set_quest(self, key: str, value: str, pair_gen: int | None = None) -> None:
        """Store the user's answer for one quest (value: done | not_done | an option text).
        Raises QuestError (a ValueError) with code unknown_quest, no_config_input or
        bad_quest_value. `pair_gen` is the page's `Services.pair_gen`: PairError("stale_card")
        and nothing written if the pair changed since."""
        quests_mod.validate(key, value)
        with self._lock:
            if pair_gen is not None and pair_gen != self._pair_gen:
                raise PairError("stale_card", "Answer was for another pair")
            cid = self._character_id()
            if cid is None:
                raise PairError("no_pair", "Choose a pair first.")
            self._gear_gen += 1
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

    def panel_numbers(self) -> dict[str, float]:
        """What the app has for the numbers on the game's character panel; empty without any."""
        with self._lock:
            stats = self._stats
            if stats is None:
                return {}
            return {
                "life": stats.life,
                "es": stats.es,
                "mana": stats.mana,
                "spirit": stats.spirit,
                "str": stats.str_,
                "dex": stats.dex,
                "int": stats.int_,
                **stats.res,
            }

    def numbers_match(self, shown: Mapping[str, float], pair_gen: int | None = None) -> None:
        """The player says the game shows the same as `shown`, which came from panel_numbers().
        PairError when those aren't the character's numbers any more. No engine work."""
        clean = calibrate_mod.clean_readings(shown)
        with self._lock:
            if pair_gen is not None and pair_gen != self._pair_gen:
                raise PairError("stale_card", "Page was for another pair")
            if refusal := self._record_refusal():
                raise refusal
            app, (xml, _why, _code) = self.panel_numbers(), self._build_for_engine()
            if xml is None or self._stats_sha != _sha(xml) or clean.items() - app.items():
                raise PairError("not_ready", "Your numbers just changed. Look again.")
            self._keep_calibration(clean, app, calibrate_mod.calibrate(clean, app))

    def calibrate(self, readings: dict[str, float]) -> CalibrationResult:
        """Compare numbers read off the game's character panel (the user types them in; keys
        from `calibration_fields()`) with the app's, and name the likely causes. Blocking: it
        loads the build when it isn't the loaded one, so call it off the UI thread. The result
        is stored for `last_calibration`. Raises ValueError for a bad reading and EngineError
        when the app has no numbers to compare (no build, or no engine)."""
        clean = calibrate_mod.clean_readings(readings)
        with self._lock:
            if refusal := self._record_refusal():
                raise EngineError(str(refusal))
            gen = self._pair_gen
        self.refresh_build_stats()  # takes the engine lock itself: never call under _lock
        with self._lock:
            if gen != self._pair_gen:
                raise EngineError("You switched characters. Try again.")
            if refusal := self._record_refusal():
                raise EngineError(str(refusal))
            app = self.panel_numbers()
            if not app:
                raise EngineError(self._stats_error or "The app has no numbers to compare yet.")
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
            self._keep_calibration(clean, app, result)
            return result

    def _keep_calibration(
        self, read: dict[str, float], app: dict[str, float], result: CalibrationResult
    ) -> None:
        """Call with the lock held."""
        try:
            xml = self.current_build_xml() or ""
        except (ComposeError, PobCodeError, ValueError):
            xml = ""
        self._db.execute(
            "INSERT INTO calibrations (character_id, ts, level, readings, computed, "
            "build_sha, result) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                self._character_id(),
                datetime.now(UTC).isoformat(timespec="seconds"),
                self._live.level,
                json.dumps(read),
                json.dumps(app),
                hashlib.sha256(xml.encode("utf-8")).hexdigest(),
                result.to_json(),
            ),
        )
        self._notes_gen += 1  # a mismatch belongs on every card

    def last_calibration(self) -> CalibrationResult | None:
        """The newest stored result for this character, or None."""
        with self._lock:
            cid = self._character_id()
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

    def _build_xml(self) -> str | None:
        """`_mine_xml` with the gems the player socketed since. Call with the lock held."""
        xml = self._mine_xml()
        edits = gemstore.read(self._db, self._pair["id"], self._mine["id"]) if xml else ()
        return write_gem_edits(xml, edits) if edits else xml

    def _pob_folder(self) -> Path | None:
        folder = self.get_setting("mybuild.folder")
        return pob2_builds_dir(Path(folder) if folder else self._pob_builds)

    @staticmethod
    def _gear_ref(mine: dict[str, Any]) -> SnapshotRef:
        return SnapshotRef(
            source="code" if mine["source"] == "code" else "save",
            name=mine["build_name"],
            taken_at=mine["taken_at"],
            level_at=mine["level"],
        )

    def _set_captured(self, slot: str, item_text: str) -> None:
        self._gear_gen += 1
        cid = self._character_id()
        self._db.execute(
            "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts, seq) "
            f"VALUES (?, ?, ?, ?, ?, {pairs.NEXT_SEQ}) "
            "ON CONFLICT(character_id, slot) DO UPDATE SET raw = excluded.raw, "
            "item_hash = excluded.item_hash, ts = excluded.ts, seq = excluded.seq, stale = 0",
            (
                cid,
                slot,
                item_text.strip(),
                item_hash(item_text),
                datetime.now(UTC).isoformat(timespec="seconds"),
            ),
        )
        self._forget_empty(cid, slot)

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

    # -- prices -------------------------------------------------------------------------

    def _worth(self, item: ParsedItem) -> PriceBand | RareTier | None:
        return self._prices.worth(item) if self.get_setting("prices.enabled") else None

    def prices_due(self) -> bool:
        """Would refresh_prices() ask the source for something now? Cheap, no network."""
        if self._closed or not self.get_setting("prices.enabled"):
            return False
        return self._prices.refresh_due()

    def refresh_prices(self) -> str | None:
        """Fetch the bulk prices that are due (each at most hourly). Blocking: off the UI thread.
        Returns why it stopped early; the prices already stored stay in use."""
        return self._prices.refresh().error

    def price_leagues(self) -> tuple[tuple[str, ...], str | None]:
        """(names to choose from, empty before the first refresh; the one in use)."""
        return self._prices.leagues, self._prices.league

    def set_price_league(self, name: str | None) -> None:
        """None follows the current league."""
        self._prices.league = name
        self.set_setting("prices.league", name)  # after the prices: cards made before it drop

    def trade_url(self, item_text: str) -> str | None:
        """The trade site's search for items like this one, for the player's own browser."""
        item = parse_item(item_text)
        return search_url(item, self._prices.league) if isinstance(item, ParsedItem) else None

    def unique_trade_url(self, name: str) -> str | None:
        """The same for a unique by its name; None for one the app doesn't know."""
        facts = unique_facts(name)
        return unique_url(name, facts.base, self._prices.league) if facts else None

    # -- items --------------------------------------------------------------------------

    def _evaluate(self, text: str) -> CardResult:
        item = parse_item(text)
        if not isinstance(item, ParsedItem):
            item_like = text.lstrip().startswith(("Item Class:", "Rarity:")) or is_foreign(text)
            return CardResult(CardStatus.UNREADABLE if item_like else CardStatus.NOT_ITEM)
        fields: dict[str, Any] = {
            "item_name": item.name,
            "item_base": item.base,
            "rarity": item.rarity,
        }
        if not is_gear(item):
            self._remember(text, item, None)
            return CardResult(CardStatus.NOT_GEAR, worth=self._worth(item), **fields)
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
        found = self._guide_stage()
        inputs = self._inputs(item)
        verdict = self._judge(inputs)
        self._remember(text, item, verdict)
        if verdict.answer is not None:  # answered without PoB
            self._keep_answer(text, verdict, inputs)
        no_stage = found is None and self._current_family() is not None
        return CardResult(
            CardStatus.VERDICT,
            verdict,
            lines=(NO_STAGE,) if no_stage else (),
            hand_stage=found[1].label if found and self._stage_by_hand(found[0]) else None,
            **fields,
        )

    def _stage_by_hand(self, fam: Family) -> bool:
        """Did the player set the guide's stage? Call with the lock held."""
        pin = _stored_pin(self._pair)
        return pin is not None and pinned_stage(fam, pin) is not None

    def _guide_stage(self) -> tuple[Family, Stage] | None:
        """`_current_family_stage`, without the guess `pick_stage` makes when nothing is known of
        the character. Call with the lock held."""
        found = self._current_family_stage(self._live)
        if found is None:
            return None
        known = self._live.level is not None or self._live.act is not None
        return found if known or self._stage_by_hand(found[0]) else None

    def _judge(self, inputs: _Inputs) -> Verdict:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        return dataclasses.replace(decide(*inputs), created_at=now, worth=self._worth(inputs[0]))

    def _inputs(
        self,
        item: ParsedItem,
        check: Check | None = None,
        slots: tuple[str, ...] = (),
        worn: dict[str, str] | None = None,
        snapshot: SnapshotRef | None = None,
        also: tuple[str, ...] = (),
    ) -> _Inputs:
        """`decide`'s arguments (cheap, no engine). `check` is PoB's side of it, for the PoB `slots`
        it compared; `worn` and `snapshot` what it compared with. `also`: more slots whose guide
        picks matter. Call with the lock held."""
        found, level = self._guide_stage(), self._live.level
        is_unique = item.rarity.upper() == "UNIQUE"
        guide, unique, picks = Guide(), None, {}
        if is_unique and (record := unique_facts(item.name)) is not None:
            texts = self._build_gem_texts(found[1] if found else None)
            unique = to_facts(record, is_used_by(record, texts))
        if found is not None:
            fam, stage = found
            guide = Guide(stage.label, match=guide_match(item, stage))
            if is_unique:
                ref, other_set = guide_place(fam, stage, _guide_ids(item, slots), item.name, level)
                guide = dataclasses.replace(
                    guide, ref=_future_ref(ref, level), other_set=other_set and bool(slots)
                )
        if worn is None:
            worn = self._worn_items()
        if check is not None and found is not None:
            compared = {s for d in check.deltas for s in (d.slot, *d.emptied) if s not in d.ignored}
            for slot in compared | set(also):
                ref = worn_ref(slot, worn[slot]) if worn.get(slot) else None
                if ref is None or ref.rarity != "unique":
                    continue
                ids = _hand_ids(POB_TO_BUILD.get(slot, slot))
                if guide_place(fam, stage, ids, ref.name, level)[0].status == "now":
                    picks[slot] = ref.name
        calibrated = self.last_calibration()
        who = Character(
            stage=play_stage(self._live.act, level),
            level=level,
            worn=worn,
            guide_picks=picks,
            snapshot=snapshot or (self._gear_ref(self._mine) if self._mine else None),
            calibration_mismatch=None if calibrated is None else not calibrated.ok,
            other_character=self._pair["character"] if self._mismatch() else None,
        )
        return item, who, guide, unique, check

    def _build_gem_texts(self, stage: Stage | None) -> list[str]:
        """Gem names/ids of My build plus the guide's skill ids: what 'used by your build' means."""
        texts = [s.id for s in stage.build.skills] if stage else []
        if self._mine is not None:
            xml = self._build_xml()
            try:
                gems = read_pob_xml(xml).gems if xml else ()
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
        self._stats_landed = True  # the next tick() reports the new card
        item_id = self._db.execute(
            "SELECT id FROM items_seen WHERE hash = ?", (digest,)
        ).fetchone()["id"]
        # The pair behind the card: check_item drops the card if pair_gen moved, under this lock.
        cid = self._character_id()
        row = (
            verdict.slot,
            verdict.method.value,
            verdict.dps_pct,
            verdict.ehp_pct,
            json.dumps(verdict.res_deltas),
            verdict.kind.value,
            verdict.reason,
            cid,
            verdict.to_json(),
        )
        if update:  # the checked card takes over this item's newest row (the fast card's)
            cur = self._db.execute(
                "UPDATE evaluations SET slot = ?, method = ?, dps_pct = ?, ehp_pct = ?, "
                "res_json = ?, verdict = ?, reason = ?, character_id = ?, verdict_json = ? "
                "WHERE id = (SELECT MAX(id) FROM evaluations "
                "WHERE item_id = ? AND character_id IS ?)",
                (*row, item_id, cid),
            )
            if cur.rowcount:
                return
        self._db.execute(
            "INSERT INTO evaluations (item_id, slot, method, dps_pct, ehp_pct, res_json, "
            "verdict, reason, character_id, verdict_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (item_id, *row),
        )


__all__ = [
    "AddedGuide",
    "BackupError",
    "CardResult",
    "CardStatus",
    "DetectedCharacter",
    "GuideDownload",
    "KnownGuide",
    "LevelHistory",
    "LevelPoint",
    "MainSkill",
    "NO_STAGE",
    "NextStep",
    "PageData",
    "Pair",
    "PairError",
    "PairSource",
    "PairState",
    "Services",
    "SkillDps",
    "SourceChoice",
    "SourceInfo",
    "WornMatch",
]

from poecoach.core.glance import Chip, Glance, ItemStats, glance  # noqa: E402,F401  (S5c item glance for the UI)
from poecoach.core.glance import item_stats as _item_stats  # noqa: E402

__all__ += [
    "Chip",
    "Glance",
    "ItemStats",
    "glance",
    "item_glance",
    "item_glance_text",
    "item_stats",
]


@lru_cache(maxsize=256)
def _glance_of(item_text: str) -> Glance | None:
    item = _shown(item_text)
    return glance(item) if item else None


def _attribute_refunds(layout: TreeLayout, log_tree: ReplayedTree | None) -> int:
    """How often the log shows an Attribute passive refunded: what it gives is asked anew."""
    return sum(1 for n in log_tree.refunds if layout.nodes[n].get("attr")) if log_tree else 0


def _shown(item_text: str) -> ParsedItem | None:
    """The item as the tip reads it: PoB's own text has no "--------" and needs rewriting first.
    For display and the guide's mod list only: matching and verdicts read the text as it is."""
    return _parsed(item_text if "--------" in item_text else normalise_pob_item(item_text))


def item_glance_text(item_text: str) -> Glance | None:
    """The S5c glance of an item's text (cached); None if it is empty or not a readable item."""
    return _glance_of(item_text) if item_text else None


def item_glance(view: SlotView) -> Glance | None:
    """The glance of a slot's item; None without a readable item."""
    return item_glance_text(view.item_text or "")


def item_stats(view: SlotView, pob: Mapping | None = None) -> ItemStats | None:
    """The numbers of a slot's item (`pob` from `Services.pob_item_values`); None without one."""
    text = view.item_text or ""
    item = _shown(text) if text else None
    if item is None:
        return None
    return _item_stats(item, text, pob, view.slot if view.source == "pob" else None)
