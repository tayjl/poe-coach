"""The item card's contents: one "better or worse?" answer (item-card spec §2-§7).

A plain widget fed with an `AnswerView`. Every row has a fixed place, so nothing moves when the
checked answer replaces the quick one; the detail opens below the footer. The window around it
(flags, placement, timers, service calls) belongs to the host.
"""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPolygonF,
    QShowEvent,
)
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QToolButton, QWidget

from poecoach.core.models import (
    Answer,
    Certainty,
    Finding,
    Lead,
    Outcome,
    PriceBand,
    RareTier,
)
from poecoach.core.services import NO_STAGE
from poecoach.ui.ornament import dashed_path, ring_path
from poecoach.ui.prices import worth_saying, worth_text
from poecoach.ui.theme import (
    BAD,
    BLOCK,
    BLOCK_HI,
    BLOCK_TOP,
    BONE,
    BONE_2,
    BONE_3,
    EMBER,
    GOOD,
    IRON,
    IRON_DIM,
    PIT,
    QSS,
    R_MAGIC,
    R_NORMAL,
    R_RARE,
    R_UNIQUE,
    WARN,
    Role,
    apply_font,
    font,
)
from poecoach.ui.widgets import DASH, SET_BY_YOU, ElidedLabel, MarkLabel, stage_name

WIDTH, REST_HEIGHT, EDGE = 300, 180, 2
X, RIGHT = 14, 286  # the content column
ROOM = RIGHT - X
CLICK_GUARD_MS = 500  # as ui/app.py: that click meant what was there before
DETAIL_LINES, DETAIL_LINE = 6, 20

# (fill, ink, border). A guide-led bar is plain stone with the star: green, red and amber are
# kept for the build's own answer (owner's open question; change it here).
GUIDE_BAR = (BLOCK_TOP, BONE, None)
HOLLOW_BAR = (BLOCK_TOP, BONE, IRON)
NEUTRAL_BAR = (IRON, PIT, None)

# outcome -> (mark, word, bar, colour of the word as text on BLOCK)
ANSWERS = {
    Outcome.BETTER: ("▲", "Better", (GOOD, PIT, None), GOOD),
    Outcome.WORSE: ("▼", "Worse", (BAD, PIT, None), BAD),
    Outcome.TRADE_OFF: ("◆", "Trade-off", (WARN, PIT, None), WARN),
    Outcome.SAME: ("=", "About the same", NEUTRAL_BAR, BONE_2),
    Outcome.NOT_YET: ("⏳", "Not yet", (WARN, PIT, None), WARN),
    Outcome.CANT_TELL: ("?", "Can't tell", HOLLOW_BAR, BONE_2),
}
GUIDE_WORDS = {Lead.GUIDE_PICK: "★ Guide pick", Lead.GUIDE_KEEP: "★ Keep your guide pick"}
CHECKING = "Checking…"
NO_GUIDE = "No guide"
NO_GUIDE_INFO = "Load a build in the game's Build Planner to see what your guide says about items."
NO_STAGE_INFO = "Your guide has no stage for your level yet."
COPY_AGAIN = "Copy the item again"
OTHER_BUILD = "This was for another build"

# refusal code (verdict/explain.py REFUSALS has them all) -> (the one fix, why the numbers are
# dashes). Other codes get the last pair.
REFUSALS = {
    "unidentified": ("Identify it first", "No numbers for an unidentified item"),
    "no_build": ("Finish setup first", "poe-coach doesn't know your gear yet"),
    "bad_build": ("PoB can't load your build", "Path of Building can't load your build"),
    "tree_version": ("Tree not in PoB", "Path of Building lacks your tree version"),
    "legacy_tree": ("Add the 0.5 tree in Settings", "Your build is on the old 0.5 tree"),
    "main_skill": ("Pick a main skill", "No main skill is picked"),
    "main_skill_gone": ("Pick a main skill", "Your main skill is gone from your build"),
    "no_skill": ("No damage skill found", "Path of Building found no damage skill in your build"),
    "no_dps": ("No DPS number", "Path of Building has no DPS number for {}"),
    "no_engine": ("Install PoB in Settings", "Path of Building isn't installed"),
    "no_numbers": ("No PoB numbers", "Path of Building gave no numbers"),
    "timeout": ("PoB too slow, copy it again", "Path of Building took too long"),
    "crashed": ("PoB stopped, copy it again", "Path of Building stopped during the check"),
    "weapon_set": ("Weapon set not known", "It isn't known which one your main skill uses"),
    "needs_one_hander": ("Needs a one-hander", "You wear a two-handed weapon"),
    "needs_bow": ("Needs a bow", "Quivers only go with a bow"),
    "illegal_slot": ("Not with your weapon", "It can't be held with your main hand"),
    "unknown_base": ("Base not in PoB", "Path of Building doesn't know this base"),
    "worn_unknown": ("Worn item not in PoB", "Path of Building doesn't know what you wear there"),
    "not_compared": ("Not compared yet", "This kind of item isn't compared yet"),
    "unread": ("PoB can't read a line", "{}"),
    "grants": ("No number for {}", "Path of Building gives {} no number"),
    "stage": ("Level not known yet", "The answer depends on your level"),
    "other_set": ("In your other weapon set", "Only your active weapon set is compared"),
    "not_copied": ("Copy your worn gear first", "Not seen yet: {}"),
    "passives": ("Import your build", "It depends on passives the log doesn't show"),
}
# refusal code -> (the button that fixes it, where it leads: PoeCoachApp._go). A code that isn't
# here has nothing to click: the item, or PoB, is what it is. Setup never asks for the weapon sets
# it doesn't know of: their slots are copied one by one ("capture:<slot>").
FIXES = {
    "no_build": ("Finish setup", "setup"),
    "not_copied": ("Copy your gear", "setup"),
    "bad_build": ("Choose another build", "build"),
    "passives": ("Import your build", "build"),
    "legacy_tree": ("Add the 0.5 tree", "engine"),
    "no_engine": ("Install PoB", "engine"),
    "main_skill": ("Pick a main skill", "skill"),
    "main_skill_gone": ("Pick a main skill", "skill"),
    "no_dps": ("Pick another skill", "skill"),
    "stage": ("Check the game log", "log"),
    "timeout": ("Try again", "again"),
    "crashed": ("Try again", "again"),
    "no_numbers": ("Try again", "again"),
}
HANDS = {
    "Weapon 1": "main hand",
    "Weapon 2": "off hand",
    "Weapon 1 Swap": "main hand of set 2",
    "Weapon 2 Swap": "off hand of set 2",
    "Weapon 1 Set 3": "main hand of set 3",
    "Weapon 2 Set 3": "off hand of set 3",
}
OTHER_SETS = tuple(slot for slot in HANDS if slot not in ("Weapon 1", "Weapon 2"))
FIX_ASK = "What would make this work?"
FIX_LOOKING = "Trying it with your recent items"
FIX_NONE = "Nothing you copied lately makes it work"
UNKNOWN_REFUSAL = ("Can't check this item", "No numbers")

SIDE_LOSSES = {
    "mana": "Less mana",
    "mana_regen": "Less mana regen",
    "life_regen": "Less life regen",
    "es_recharge": "Less ES recharge",
    "leech": "Less leech",
    "stun_threshold": "Lower stun threshold",
    "max_hit_physical": "Lower max physical hit",
    "max_hit_fire": "Lower max fire hit",
    "max_hit_cold": "Lower max cold hit",
    "max_hit_lightning": "Lower max lightning hit",
    "max_hit_chaos": "Lower max chaos hit",
    "mana_cost": "Skills cost more mana",
    "minion_limit": "Fewer minions",
}
CONDITIONS = ("condition", "worn_condition")  # on the new item, on the worn one
UNCHECKED = {
    "level": "level",
    "attributes": "attributes",
    "spirit": "Spirit",
    "resists": "resistances",
    "movement": "movement",
    "side_numbers": "other numbers",
    "extra_skills": "extra skills",
    "unread": "unread lines",
    "conditions": "conditions",
    "sockets": "sockets",
    "quality": "quality",
    "grants": "granted skills",
    "gear_age": "gear age",
    "calibration": "calibration",
    "stage": "stage",
}
# Without a PoB build, what nobody has seen in the game: (one of them, more, is it counted?)
GUESSED = {
    "gems": ("gems", "gems", False),
    "passives": ("passive", "passives", True),
    "attributes": ("attribute pick", "attribute picks", True),
}
LEFT_OUT = {
    "unplaced": ("passive", "passives", True),
    "jewels": ("jewels", "jewels", False),
    "gear": ("other weapon set", "other weapon set", False),
}
WOULD_BE = {"better": "Better", "worse": "Worse", "trade_off": "Trade-off", "same": "Same"}
GATE_ORDER = ("level", "attribute", "attribute_at_least", "spirit")
# What a guide-led card must show, in this order; with `replaces_guide`, unread lines and the
# unchecked facts that could stop the player from wearing it.
MUST_SHOW = (
    "skill_stops",
    "falls_back",
    "resist_below_need",
    "other_character",
    *GATE_ORDER,
    "attribute_check",
    "grants_lost",
    "comes_off",
    "ignored",
)
MUST_CHECK = ("level", "attributes", "spirit", "stage")
RARITY = {"normal": R_NORMAL, "magic": R_MAGIC, "rare": R_RARE, "unique": R_UNIQUE}
SHORT_SLOT = {"Body Armour": "Body"}  # the one slot name too wide for its cell


# The app font has none of these, and Windows takes them from an emoji or CJK font, in that font's
# own colours: each is painted as filled shapes in the text colour. Unit square.
SHAPES = {
    "★": (
        ((0.5, 0), (0.62, 0.36), (1, 0.36), (0.69, 0.6), (0.81, 0.98),
         (0.5, 0.75), (0.19, 0.98), (0.31, 0.6), (0, 0.36), (0.38, 0.36)),
    ),
    "⏳": (((0.08, 0), (0.92, 0), (0.5, 0.55)), ((0.5, 0.45), (0.92, 1), (0.08, 1))),
    "⚠": (  # the "!" is cut out of the triangle
        ((0.5, 0), (1.05, 1), (-0.05, 1)),
        ((0.42, 0.33), (0.58, 0.33), (0.58, 0.68), (0.42, 0.68)),
        ((0.42, 0.76), (0.58, 0.76), (0.58, 0.91), (0.42, 0.91)),
    ),
    "⋯": tuple(
        ((x, 0.45), (x + 0.22, 0.45), (x + 0.22, 0.67), (x, 0.67)) for x in (0, 0.39, 0.78)
    ),
}  # fmt: skip
_MARK = re.compile(f"([{''.join(SHAPES)}])")


class _Marked:
    """Paints SHAPES in the space their characters take, so text, width and spoken name stay.
    A wrapping label only gets a leading one."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        text, wrap = self.text(), self.wordWrap()
        if not (_MARK.match(text) if wrap else _MARK.search(text)):
            super().paintEvent(event)
            return
        p = QPainter(self)
        self.drawFrame(p)
        rect, fm = self.contentsRect(), self.fontMetrics()
        colour = self.palette().color(self.foregroundRole())
        top = rect.top() + (0 if wrap else (rect.height() - fm.height()) // 2)
        p.setPen(colour)
        x = rect.left()
        for part in (text[0], text[1:]) if wrap else _MARK.split(text):
            advance = fm.horizontalAdvance(part)
            if part in SHAPES:
                side = min(fm.capHeight(), advance)
                y = top + fm.ascent() - side
                path = QPainterPath()  # odd-even fill: an inner shape is a hole
                for shape in SHAPES[part]:
                    points = [QPointF(x + a * side, y + b * side) for a, b in shape]
                    path.addPolygon(QPolygonF(points))
                    path.closeSubpath()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.fillPath(path, colour)
            elif wrap:
                flags = self.alignment().value | Qt.TextFlag.TextWordWrap.value
                p.drawText(rect.adjusted(x - rect.left(), 0, 0, 0), flags, part)
            elif part:
                p.drawText(x, top + fm.ascent(), part)
            x += advance


class ShapeLabel(_Marked, MarkLabel):
    pass


class _Elided(_Marked, ElidedLabel):
    pass


@dataclass(frozen=True)
class AnswerView:
    """What to draw. `None` means "not known": it is left out or dashed, never guessed."""

    name: str
    rarity: str = ""  # Normal | Magic | Rare | Unique
    answer: Answer | None = None  # None: no numbers yet
    item_key: str = ""  # tells two items with one name apart (the copied text)
    dps_pct: float | None = None
    ehp_pct: float | None = None
    life: int | None = None
    es: int | None = None
    compared_to: str | None = None  # "Eagle Loop (Rare)"
    stage: str | None = None  # None: no guide, or
    no_stage: bool = False  # a guide with nothing for the character now
    set_by_hand: bool | None = None
    main_skill: str | None = None
    guide_matches: tuple[int, int] | None = None  # rares and magic: (hits, total)
    worth: PriceBand | RareTier | None = None
    fixable: bool = False  # another item could turn the answer: offer to look for it
    guide: str | None = None  # uniques: now | later | earlier | not_listed
    guide_stage: str | None = None  # when a later or earlier guide unique is worn: "Act 4"
    pending: bool = False
    outdated: bool = False
    not_saved: bool = False
    worn_slot: str | None = None  # the copy is what is worn there
    save_slots: tuple[str, ...] = ()
    replace_slot: str | None = None  # a changed copy of this slot's worn item


@dataclass(frozen=True)
class _Line:
    key: str
    text: str
    colour: str = BONE_2


def whole(x: float) -> int:
    """Half away from zero: −8.5 reads −9."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def pct_text(x: float) -> str:
    n = whole(x)
    if n > 999:
        return ">999%"
    return f"{'+' if n > 0 else '−' if n < 0 else ''}{abs(n)}%"


def _word(outcome: Outcome) -> str:
    mark, word, *_ = ANSWERS[outcome]
    return f"{mark} {word}"


def certainty_word(view: AnswerView) -> str:
    """Empty for no answer and for "Can't tell". "Sure" only once the checks are done."""
    a = view.answer
    if a is None or a.outcome is Outcome.CANT_TELL:
        return ""
    if view.pending:
        return CHECKING
    return "Sure" if a.certainty is Certainty.SURE and a.checks_done else "Likely"


def _refusal(a: Answer) -> Finding | None:
    return next((f for f in a.findings if f.role == "refuse"), None)


def _unseen(f: Finding) -> str:
    """The worn gear nobody has copied: "Helmet and 3 more"."""
    more = f" and {f.after - 1:.0f} more" if f.after and f.after > 1 else ""
    return f"{HANDS.get(f.subject, f.subject)}{more}"


def _refusal_text(a: Answer, which: int) -> str:
    f = _refusal(a)
    words = REFUSALS.get(f.code if f else "", UNKNOWN_REFUSAL)[which]
    if "{}" not in words:
        return words
    if f.code == "not_copied":
        return words.format(_unseen(f))
    return words.format(f.subject) if f.subject else UNKNOWN_REFUSAL[which]


def can_be_fixed(a: Answer) -> bool:
    """No numbers for the build, for a reason the player can do something about."""
    f = _refusal(a)
    return f is not None and f.code in FIXES


def fix_of(view: AnswerView) -> tuple[str, str] | None:
    """The FIXES entry for a card that can't tell, if it has one."""
    a = view.answer
    if a is None or a.outcome is not Outcome.CANT_TELL or a.lead is not Lead.BUILD:
        return None
    f = _refusal(a)
    if f is None or view.outdated or view.not_saved or view.worn_slot:
        return None
    if f.code == "not_copied" and f.subject in OTHER_SETS:
        return FIXES[f.code][0], f"capture:{f.subject}"
    return FIXES.get(f.code)


def _gates(findings: list[Finding]) -> str:
    found = sorted((f for f in findings if f.code in GATE_ORDER), key=_gate_rank)
    parts = []
    for f in found:
        if f.code == "level":
            far = " · not for a while" if f.subject == "far" else ""
            parts.append(f"Needs level {f.need:.0f}{far}" if f.need is not None else "Level short")
        else:
            what = "Spirit" if f.code == "spirit" else str(f.subject)
            least = "+" if f.code == "attribute_at_least" else ""
            known = f.after is not None
            parts.append(f"{f.after:.0f}{least} {what}" if known else f"{what} short")
    # "short" is said once; "Needs level 60" already says it for the rest
    if parts and found[0].code != "level" and not parts[-1].endswith("short"):
        parts[-1] += " short"
    return " · ".join(parts)


def _gate_rank(f: Finding) -> int:
    return GATE_ORDER.index(f.code)


def _key(f: Finding) -> str:
    return f"{f.code}:{f.subject}"


def _when(name: str) -> str:
    """PoB's name for a condition: "KilledRecently" -> "if killed recently"."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace(":", " ").lower()
    return f"on {words}" if words.startswith(("low ", "full ")) else f"if {words}"


def _only_counts(found: Sequence[Finding]) -> str:
    """All conditions in one line: one mod alone can name nine of them ("Affected by Ailments")."""
    phrases = [_when(str(f.subject)) for f in found]
    ifs = [p.removeprefix("if ") for p in phrases if p.startswith("if ")]
    parts = [p for p in phrases if not p.startswith("if ")]
    if ifs:
        *most, last = ifs
        parts.append("if " + (f"{', '.join(most)} or {last}" if most else last))
    whose = "Yours only" if found[0].code == "worn_condition" else "Only"  # `found` is of one code
    return f"{whose} counts {' or '.join(parts)}"


def _assumed(findings: Sequence[Finding], like: Finding) -> tuple[str, list[Finding]]:
    """The assumptions of the same kind as `like` in one line, and which findings it says:
    "Guessed: gems, 14 passives"."""
    kinds, head = (GUESSED, "Guessed") if like.subject in GUESSED else (LEFT_OUT, "Left out")
    found = {f.subject: f for f in findings if f.code == "assumed"}
    names, said = [], []
    for key, (one, more, counted) in kinds.items():
        if (f := found.get(key)) is not None:
            n = f"{f.after:.0f} " if counted and f.after else ""
            names.append(f"{n}{one if f.after == 1 else more}")
            said.append(f)
    return f"{head}: {', '.join(names)}" if names else "", said


def _say(f: Finding) -> str:
    """One finding in the card's words; empty for one that has none."""
    match f.code:
        case "skill_stops":
            return f"⚠ Stops {f.subject}"
        case "falls_back":
            return f"⚠ {f.subject} falls back to weapon set {f.after:.0f}" if f.after else ""
        case "resist_below_need" | "resist_drop":
            if f.after is None or f.need is None:
                return ""
            warn = "⚠ " if f.code == "resist_below_need" else ""
            return f"{warn}{str(f.subject).capitalize()} {f.after:.0f} / {f.need:.0f}%"
        case "resist_fixed":
            return f"Fixes {f.subject}"
        case "mana" | "side_loss":
            return SIDE_LOSSES.get(str(f.subject), "")
        case "extra_skill":
            return f"{f.subject} {pct_text(f.after)} DPS" if f.after is not None else ""
        case "condition" | "worn_condition":
            return _only_counts([f])
        case "condition_better" | "condition_worse" | "condition_trade_off" | "condition_same":
            return f"{WOULD_BE[f.code.removeprefix('condition_')]} {_when(str(f.subject))}"
        case "runes_better" | "runes_trade_off" | "runes_same":
            what = str(f.subject).replace("_", " and ")
            return f"{WOULD_BE[f.code.removeprefix('runes_')]} with the same {what}"
        case "unread":
            return f"PoB doesn't count: {f.subject}"
        case "close_call":
            return "Close call"
        case "old_gear":
            return f"Your gear is from level {f.before:.0f}" if f.before is not None else ""
        case "runes":
            # the engine only knows the sockets or quality differ, not that the answer improves
            return "Empty rune sockets" if f.subject == "empty_sockets" else "Lower quality"
        case "corrupted":
            return "Can't be improved"
        case "assumed":
            return _assumed([f], f)[0]
        case "calibration":
            return "PoB and the game disagree"
        case "grants":
            return f"Grants {f.subject}"
        case "grants_lost":
            return f"Loses {f.subject}"
        case "attribute_check":
            return f"Check your {f.subject}"
        case "comes_off":
            return f"{f.subject} comes off"
        case "ignored":
            return f"Not counted: your saved {f.subject}"
        case "other_character":
            return f"Compared for {f.subject}"
        case "old_tree":
            return "On the old 0.5 tree"
        case "level" | "attribute" | "attribute_at_least" | "spirit":
            return _gates([f])
    return ""


def _unchecked(findings: tuple[Finding, ...], only: tuple[str, ...] = ()) -> str:
    subjects = [str(f.subject) for f in findings if f.code == "unchecked"]
    names = [UNCHECKED.get(s, s) for s in subjects if not only or s in only]
    return f"Not checked: {', '.join(dict.fromkeys(names))}" if names else ""


def warnings_of(a: Answer) -> list[_Line]:
    """Everything a guide-led card must show, in the spec's order."""
    out = [
        _Line(_key(f), f"⚠ {_say(f).removeprefix('⚠ ')}", WARN)
        for code in MUST_SHOW
        for f in a.findings
        if f.code == code and _say(f)
    ]
    if a.replaces_guide:
        out.append(_Line("replaces", f"⚠ Replaces {a.replaces_guide}", WARN))
    out += [_Line(_key(f), f"⚠ {_say(f)}", WARN) for f in a.findings if f.code == "unread"]
    if text := _unchecked(a.findings, MUST_CHECK):
        out.append(_Line("unchecked", f"⚠ {text}", WARN))
    return out


def fix_text(pair: Any) -> str:
    """A pair of items found by the search: only ever "if you still have it"."""
    if pair is None:
        return FIX_NONE
    numbers = f"{pct_text(pair.dps_pct)} DPS · {pct_text(pair.ehp_pct)} EHP"
    return f"{_word(Outcome.BETTER)} if you still have {pair.partner}: {numbers}"


def notes_of(view: AnswerView) -> list[str]:
    """Row B, then every finding in the card's words: what the Loot page lists."""
    a = view.answer
    texts = [row_b(view)[0]]
    if a is not None:
        if a.outcome is Outcome.CANT_TELL and a.lead is Lead.BUILD:
            texts.insert(0, _refusal_text(a, 0))
        for f in a.findings:
            if f.code in CONDITIONS:  # said once, for all of them
                texts.append(_only_counts([g for g in a.findings if g.code == f.code]))
            elif f.code == "assumed":
                texts.append(_assumed(a.findings, f)[0])
            elif f.role != "refuse":
                texts.append(_say(f).removeprefix("⚠ "))
        texts.append(_unchecked(a.findings))
    return [t for t in dict.fromkeys(texts) if t]


def _fit_warnings(a: Answer) -> tuple[str, list[_Line]]:
    """Row A of a guide-led card: whole warnings only, and the ones that go below it instead."""
    warns = warnings_of(a)
    # one ⚠ for the unread lines, whatever their number; the lines are in the detail
    texts = ["⚠ PoB doesn't count a line" if w.key.startswith("unread:") else w.text for w in warns]
    fm = QFontMetrics(font(Role.STATUS))
    whole = " · ".join(dict.fromkeys(texts))
    if fm.horizontalAdvance(whole) <= ROOM:
        return whole, []
    # once the panel is open an unread line shows there in its own words, so row A stops before it
    most = next((i for i, w in enumerate(warns) if w.key.startswith("unread:")), len(warns))
    for n in range(most, 0, -1):
        text = " · ".join([*texts[:n], f"+{len(warns) - n} below"])
        if fm.horizontalAdvance(text) <= ROOM:
            return text, warns[n:]
    return "⚠ Warnings below", warns


def row_a(a: Answer) -> tuple[str, str, set[str]]:
    """(text, colour, the finding keys it says)."""
    if a.lead is not Lead.BUILD:
        return _fit_warnings(a)[0], WARN, {w.key for w in warnings_of(a)}
    if a.outcome is Outcome.CANT_TELL:
        return _refusal_text(a, 0), BONE, set()
    if a.outcome is Outcome.NOT_YET:
        gates = [f for f in a.findings if f.role == "gate" and f.code in GATE_ORDER]
        return _gates(gates), BONE, {_key(f) for f in gates}
    for first in a.findings:
        if first.code in ("weighed", "unchecked") or first.role in ("weighed", "refuse"):
            continue
        same = [f for f in a.findings if f.code == first.code and _say(f)]
        if not same:
            continue
        if first.code == "assumed":
            text, same = _assumed(same, first)
            return text, BONE_2, {_key(f) for f in same}
        if first.code == "unread":
            return "PoB doesn't count a line", BONE_2, set()  # the line itself is in the detail
        if first.code in CONDITIONS:
            if len(same) > 2:  # the detail says when
                whose = "Some of your mods" if first.code == "worn_condition" else "Some mods"
                return f"{whose} don't always count", BONE_2, set()
            return _only_counts(same), BONE_2, {_key(f) for f in same}
        shown = same[:2]
        text = " · ".join(_say(f) for f in shown)
        if first.code in ("skill_stops", "falls_back", "resist_below_need"):
            text = "⚠ " + text.replace("⚠ ", "")
            return text, WARN, {_key(f) for f in shown}
        return text, BONE_2, {_key(f) for f in shown}
    return "", BONE, set()


def row_b(view: AnswerView) -> tuple[str, str]:
    a = view.answer
    hits = ""
    if view.guide_matches:
        hits = "★ Guide: matches {} of {}".format(*view.guide_matches)
    stage = view.guide_stage and stage_name(view.guide_stage)
    waits = {
        "later": f"★ Guide: from {stage}, keep it" if stage else "★ Guide: for later, keep it",
        "earlier": f"★ Guide: replaced after {stage}" if stage else "★ Guide: already replaced",
    }
    if a is None:  # what the guide says is known before the numbers are
        early = {"now": "★ Guide pick", "not_listed": "★ Guide: not listed", **waits}
        return hits or early.get(view.guide, ""), BONE_2
    if a.lead is not Lead.BUILD:
        word = certainty_word(view)
        if a.outcome is Outcome.CANT_TELL:
            word = _refusal_text(a, 0) + (f" · {CHECKING}" if view.pending else "")
        text = f"Build: {_word(a.outcome)}" + (f" · {word}" if word else "")
        return text, ANSWERS[a.outcome][3]
    wanted = a.guide == "now"
    if a.outcome is Outcome.NOT_YET and wanted:
        text = "★ Guide pick once you can use it"
    elif a.replaces_guide and wanted:
        text = "★ Both are guide picks"
    elif a.replaces_guide:
        text = f"★ You wear guide pick {a.replaces_guide}"
    elif a.guide in waits:
        text = waits[a.guide]
    elif hits:
        text = hits
    elif a.guide == "not_listed":
        text = "★ Guide: not listed"
    elif a.outcome is Outcome.NOT_YET and a.then:
        return f"Then {_word(a.then)}", ANSWERS[a.then][3]
    else:
        text = ""
    return text, BONE_2


def detail_lines(view: AnswerView, said: set[str], then_shown: bool) -> list[_Line]:
    """What Pin adds, without what the rows already say."""
    a = view.answer
    if a is None:
        return []
    out = []
    if a.then and not then_shown:
        out.append(_Line("then", f"Then {_word(a.then)}", ANSWERS[a.then][3]))
    if a.slot and view.compared_to:
        out.append(_Line("compared", f"vs your {a.slot}: {view.compared_to}"))
    if (text := worth_text(view.worth)[0]) and (row_a(a)[0] or not worth_saying(view.worth)):
        out.append(_Line("worth", text))
    if a.outcome is not Outcome.CANT_TELL:
        if a.move_pct is not None and whole(a.move_pct):
            out.append(_Line("move", f"Move speed {pct_text(a.move_pct)}"))
        for key, value, word in (("life", view.life, "life"), ("es", view.es, "ES")):
            if value:
                out.append(_Line(key, f"{'+' if value > 0 else '−'}{abs(value)} {word}"))
    conditions = {
        code: [f for f in a.findings if f.code == code and _key(f) not in said]
        for code in CONDITIONS
    }
    for f in a.findings:
        if f.role in ("weighed", "refuse") or f.code == "unchecked" or _key(f) in said:
            continue
        if f.code in CONDITIONS:
            if f is conditions[f.code][0]:
                out.append(_Line(f"{f.code}s", _only_counts(conditions[f.code])))
        elif f.code == "assumed":
            text, same = _assumed(a.findings, f)
            if same and f is next(g for g in a.findings if g in same):  # a line for each kind
                out.append(_Line(_key(f), text))
        elif text := _say(f):
            out.append(_Line(_key(f), text))
    if "unchecked" not in said and (text := _unchecked(a.findings)):
        out.append(_Line("unchecked", text))
    return out


def _is_warning(line: _Line) -> bool:
    return line.colour == WARN and line.text.startswith("⚠")


class _Cell(QWidget):
    """One fixed place in the numbers row: parts of (text, colour, role), 4 px apart."""

    GAP = 4

    def __init__(self, parent: QWidget, x: int, width: int, right: bool = False) -> None:
        super().__init__(parent)
        self.setGeometry(x, 64, width, 22)
        self._parts: tuple[tuple[str, str, Role], ...] = ()
        self._right = right

    def set(self, parts: tuple[tuple[str, str, Role], ...], tip: str = "") -> None:
        self.setToolTip(tip)
        if parts != self._parts:
            self._parts = parts
            self.setAccessibleName(self.text())
            if not tip and self.needed() > self.width():
                self.setToolTip(self.text())
            self.update()

    def text(self) -> str:
        return " ".join(text for text, *_ in self._parts)

    def needed(self) -> int:
        widths = [QFontMetrics(font(role)).horizontalAdvance(t) for t, _, role in self._parts]
        return sum(widths) + self.GAP * max(len(widths) - 1, 0)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        x = max(self.width() - self.needed(), 0) if self._right else 0
        baseline = 17
        for text, colour, role in self._parts:
            p.setFont(font(role))
            p.setPen(QColor(colour))
            shown = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, self.width() - x)
            p.drawText(x, baseline, shown)
            x += p.fontMetrics().horizontalAdvance(shown) + self.GAP
        p.end()


def paint_edge(p: QPainter, r: QRectF, waiting: bool) -> None:
    """The card's edge: solid IRON, or dashed EMBER while a capture awaits a copy."""
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(EMBER if waiting else IRON))
    p.drawPath(dashed_path(r, EDGE) if waiting else ring_path(r, 0, 0, EDGE))


def _ink(label: QLabel, colour: str) -> None:
    sheet = f"QLabel {{ color: {colour}; background: transparent; }}"
    if label.styleSheet() != sheet:  # re-applying a sheet repaints
        label.setStyleSheet(sheet)


def _put(label: ElidedLabel, text: str, colour: str, tip: str = "") -> None:
    _ink(label, colour)
    if label.full_text() != text:
        label.setToolTip("")
        label.setText(text)
    if tip:
        label.setToolTip(tip)


class AnswerPanel(QWidget):
    equip_requested = Signal(str)  # a PoB slot: "I'm wearing this"
    replace_requested = Signal(str)  # a PoB slot: "Replace" a changed worn item
    pin_toggled = Signal(bool)
    close_requested = Signal()
    detail_changed = Signal(bool)  # the height changed: is the detail open now
    fix_requested = Signal()  # "What would make this work?"
    go_requested = Signal(str)  # the button of a "Can't tell": where it leads (FIXES)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        clock: Callable[[], float] = lambda: time.monotonic() * 1000,
    ) -> None:
        super().__init__(parent)
        self._clock = clock
        self._changed_at = -1e9
        self._seen: tuple[Any, ...] | None = None  # (item, what the save row holds)
        self._order: list[str] = []  # detail keys as first shown for this item
        self._edge = "normal"
        self._bar_style: tuple[str, str, str | None] | None = None
        self.view: AnswerView | None = None
        self.setFixedSize(WIDTH, REST_HEIGHT)
        self.setStyleSheet(QSS)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # NoFocus is left out of the tab order

        self.frame = QFrame(self)  # "card": the theme's tool button rules apply inside it
        self.frame.setObjectName("card")
        self.frame.setFixedWidth(WIDTH)

        self.name_label = self._label(Role.BODY, QRect(X, EDGE, 196 - X, 26))
        self.pin_button = QToolButton(self.frame)
        self.pin_button.setObjectName("pin")
        apply_font(self.pin_button, Role.SMALL)
        self.pin_button.setCheckable(True)
        self.pin_button.setText("Pin")
        self.pin_button.setToolTip("Keep open and show detail")
        self.pin_button.setAccessibleName("Keep card open")
        self.pin_button.setGeometry(204, 3, 56, 24)
        self.pin_button.toggled.connect(self._on_pin)
        self.close_button = QToolButton(self.frame)
        self.close_button.setObjectName("close")
        apply_font(self.close_button, Role.SMALL)
        self.close_button.setText("×")
        self.close_button.setAccessibleName("Close card")
        self.close_button.setGeometry(264, 3, 28, 24)
        self.close_button.clicked.connect(lambda _=False: self.close_requested.emit())

        self.bar = QFrame(self.frame)
        self.bar.setObjectName("answerbar")
        self.bar.setGeometry(EDGE, 28, WIDTH - 2 * EDGE, 32)
        self.word_label = ShapeLabel(self.bar)
        apply_font(self.word_label, Role.HEADING)
        self.certainty_label = QLabel(self.bar)
        apply_font(self.certainty_label, Role.STATUS)

        self.dps_cell = _Cell(self.frame, X, 96)  # 95 px is "▲ >999% EHP"
        self.ehp_cell = _Cell(self.frame, 110, 96)
        self.slot_cell = _Cell(self.frame, 206, RIGHT - 206, right=True)
        self.row_a_label = self._label(Role.STATUS, QRect(X, 86, ROOM, 20))
        self.row_b_label = self._label(Role.STATUS, QRect(X, 106, ROOM, 20))

        self.go_button = QPushButton(self.frame)  # in the numbers' place: there are none
        self.go_button.setProperty("compact", True)
        apply_font(self.go_button, Role.BUTTON)
        self.go_button.hide()
        self.go_button.clicked.connect(self._on_go)

        self.save_buttons: list[QPushButton] = []
        self._save_words: QLabel | None = None

        self.stage_label = QLabel(self.frame)
        apply_font(self.stage_label, Role.SMALL)
        _ink(self.stage_label, BONE_3)
        self.tag_label = QLabel(self.frame)
        self.tag_label.setObjectName("method")
        apply_font(self.tag_label, Role.SMALL)

        self.detail_labels: list[QLabel] = []
        self._fix = ""  # what the search found, once asked
        self.fix_button = QPushButton(FIX_ASK, self.frame)
        self.fix_button.setProperty("compact", True)
        apply_font(self.fix_button, Role.BUTTON)
        self.fix_button.setToolTip("Tries it together with items you copied in the last 7 days")
        self.fix_button.hide()
        self.fix_button.clicked.connect(self._on_fix)

    def _label(self, role: Role, at: QRect) -> ElidedLabel:
        label = _Elided()
        label.setParent(self.frame)
        apply_font(label, role)
        label.setGeometry(at)
        return label

    # -- input ------------------------------------------------------------------------------------

    @property
    def pinned(self) -> bool:
        return self.pin_button.isChecked()

    def guard_clicks(self) -> None:
        """For the host too: call it when it moves the card under the pointer."""
        self._changed_at = self._clock()

    def set_edge(self, state: str) -> None:
        """ "waiting" (a capture awaits a copy): dashed EMBER, else solid IRON."""
        if state != self._edge:
            self._edge = state
            self.update()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not event.spontaneous():
            # else Qt gives Pin the focus, ring and all, as the window opens; Tab still moves on
            self.setFocus()

    def _on_pin(self, checked: bool) -> None:
        self.pin_button.setText("Pinned" if checked else "Pin")
        self.guard_clicks()
        if self.view is not None:
            self._show_detail(self.view)
        self.pin_toggled.emit(checked)

    def _on_fix(self) -> None:
        if self._clock() - self._changed_at >= CLICK_GUARD_MS:
            self.show_fix(FIX_LOOKING)
            self.fix_requested.emit()

    def _on_go(self) -> None:
        fix = fix_of(self.view) if self.view else None
        if fix and self._clock() - self._changed_at >= CLICK_GUARD_MS:
            self.go_requested.emit(fix[1])

    def show_fix(self, text: str) -> None:
        """What the search says, in place of its button."""
        self._fix = text
        if self.view is not None:
            self._show_detail(self.view)

    def _save(self, signal: Any, slot: str) -> None:
        if self._clock() - self._changed_at >= CLICK_GUARD_MS:
            signal.emit(slot)

    # -- content ----------------------------------------------------------------------------------

    def set_view(self, view: AnswerView) -> None:
        item = (view.item_key or view.name, view.rarity)
        buttons = (view.save_slots, view.replace_slot, view.outdated or view.not_saved)
        if not self.isVisible():
            self._changed_at = -1e9  # newly opened: clickable at once
        elif self._seen is not None and self._seen != (item, buttons):
            self.guard_clicks()
        if self._seen is None or self._seen[0] != item:
            self._order = []
        if view != self.view:
            self._fix = ""
        rebuild = self._seen is None or self._seen[1] != buttons
        self._seen = (item, buttons)
        self.view = view

        _put(self.name_label, view.name, RARITY.get(view.rarity.lower(), BONE))
        self._show_bar(view)
        self._show_numbers(view)
        self._show_rows(view)
        if rebuild:
            self._build_save(view)
        self._show_footer(view)
        self._show_detail(view)
        self._describe(view)

    def _show_bar(self, view: AnswerView) -> None:
        a, certainty, tip = view.answer, "", ""
        if view.outdated:
            word, style = "? Not checked", HOLLOW_BAR
        elif view.not_saved:
            word, style = "? Not saved", HOLLOW_BAR
        elif view.worn_slot and view.replace_slot:
            word, style = "? Changed worn item", NEUTRAL_BAR
        elif view.worn_slot:
            word, style = "✓ You're wearing this", NEUTRAL_BAR
        elif a is None:
            word, style = "⋯ Checking", NEUTRAL_BAR
        elif a.lead is not Lead.BUILD:
            word, style = GUIDE_WORDS[a.lead], GUIDE_BAR
        else:
            word, style = _word(a.outcome), ANSWERS[a.outcome][2]
            certainty = certainty_word(view)
            if a.then and a.outcome is Outcome.NOT_YET:
                tip = f"Then {_word(a.then)}"
        self.bar.setToolTip(tip)
        why = [_assumed(a.findings, f)[0] for f in a.findings if f.code == "assumed"] if a else []
        self.certainty_label.setToolTip("\n".join(dict.fromkeys(filter(None, why))))
        fill, ink, border = style
        if style != self._bar_style:
            self._bar_style = style
            edge = f"1px solid {border}" if border else "none"
            self.bar.setStyleSheet(
                f"QFrame#answerbar {{ background: {fill}; border: {edge}; }}"
            )  # fmt: skip
        _ink(self.word_label, ink)
        _ink(self.certainty_label, ink)
        if self.word_label.text() != word:
            self.word_label.setText(word)
        self.word_label.ensurePolished()
        left = X - EDGE
        width = self.word_label.sizeHint().width()
        self.word_label.setGeometry(left, 0, width, 32)
        self.certainty_label.setGeometry(left + width, 0, RIGHT - EDGE - left - width, 32)
        text = f" · {certainty}" if certainty else ""
        if self.certainty_label.text() != text:
            self.certainty_label.setText(text)

    def _show_numbers(self, view: AnswerView) -> None:
        a = view.answer
        worn = view.worn_slot if not view.outdated else None
        if worn or (a is None and not view.outdated):
            self.dps_cell.set(())
            self.ehp_cell.set(())
            where = ((f"in {SHORT_SLOT.get(worn, worn)}", BONE_2, Role.SMALL),) if worn else ()
            self.slot_cell.set(where, f"Worn in your {worn}" if worn else "")
            return
        for cell, value, label in (
            (self.dps_cell, view.dps_pct, "DPS"),
            (self.ehp_cell, view.ehp_pct, "EHP"),
        ):
            tip = ""
            if view.outdated:
                value, tip = None, "Your build changed"
            elif a.outcome is Outcome.CANT_TELL:
                value, tip = None, _refusal_text(a, 1)
            elif value is None:
                stops = next((f for f in a.findings if f.code == "skill_stops"), None)
                if _refusal(a):
                    tip = _refusal_text(a, 1)
                elif stops and label == "DPS":
                    tip = f"{stops.subject} has no number with this item"
                else:
                    tip = f"Path of Building gave no {label} number"
            elif a.outcome is Outcome.NOT_YET:
                tip = "Once you can use it"
            unit = (label, BONE_2, Role.STATUS)
            if value is None:
                parts = ((DASH, BONE_3, Role.VALUE), unit)
            elif not whole(value):
                parts = (("0%", BONE_2, Role.VALUE), unit)
            else:
                glyph = ("▲", GOOD) if value > 0 else ("▼", BAD)
                parts = ((*glyph, Role.STATUS), (pct_text(value), BONE, Role.VALUE), unit)
            cell.set(parts, tip)
        slot = a.slot if a and not view.outdated else None
        compared = view.compared_to
        tip = f"Compared with your {slot}: {compared}" if slot and compared else ""
        short = SHORT_SLOT.get(slot, slot)
        self.slot_cell.set(((f"vs {short}", BONE_2, Role.SMALL),) if slot else (), tip)
        if slot and not tip and short != slot:
            self.slot_cell.setToolTip(f"vs {slot}")
        fix = fix_of(view)
        for cell in (self.dps_cell, self.ehp_cell):
            cell.setVisible(fix is None)
        self.go_button.setVisible(fix is not None)
        if fix:
            self.go_button.setText(fix[0])
            self.go_button.ensurePolished()
            self.go_button.setGeometry(X, 62, self.go_button.sizeHint().width() + 2, 24)

    def _show_rows(self, view: AnswerView) -> None:
        a = view.answer
        if view.outdated:
            first, second = ("Your build changed", BONE), (COPY_AGAIN, BONE_2)
        elif view.not_saved:
            first, second = (OTHER_BUILD, BONE), (COPY_AGAIN, BONE_2)
        elif view.worn_slot and view.replace_slot:
            # "Replace" only changes what poe-coach has on record for the slot
            first, second = (f"Update your saved {view.replace_slot}?", BONE), ("", BONE)
        elif view.worn_slot:
            first = second = ("", BONE)
        else:
            first = row_a(a)[:2] if a else ("", BONE)
            if fix_of(view):  # the button says what to do, so this says why
                first = (_refusal_text(a, 1), BONE_2)
            if a and not first[0] and worth_saying(view.worth):
                first = (worth_text(view.worth)[0], BONE_2)
            second = row_b(view)
        _put(self.row_a_label, *first)
        _put(self.row_b_label, *second)

    def _build_save(self, view: AnswerView) -> None:
        for w in [*self.save_buttons, *([self._save_words] if self._save_words else [])]:
            w.hide()
            w.deleteLater()
        self.save_buttons, self._save_words = [], None
        x = X

        def button(text: str, spoken: str, tip: str, signal: Any, slot: str) -> None:
            nonlocal x
            b = QPushButton(text, self.frame)
            b.setProperty("compact", True)  # the theme's 24 px button
            apply_font(b, Role.BUTTON)
            b.setAccessibleName(spoken)
            disabled = view.outdated or view.not_saved
            b.setDisabled(disabled)
            b.setToolTip(COPY_AGAIN if disabled else tip)
            b.clicked.connect(lambda _=False: self._save(signal, slot))
            b.ensurePolished()
            width = b.sizeHint().width() + 2  # room for the 2 px focus ring
            b.setGeometry(x, 130, width, 24)
            x += width + 6
            b.show()
            self.save_buttons.append(b)

        def words(text: str) -> None:
            nonlocal x
            label = QLabel(text, self.frame)
            apply_font(label, Role.STATUS)
            _ink(label, BONE_2)
            label.ensurePolished()
            width = label.sizeHint().width()
            label.setGeometry(x, 130, width, 24)
            x += width + 6
            label.show()
            self._save_words = label

        # "or in" means the other slot: the one being replaced already has its button
        slots = tuple(s for s in view.save_slots if s != view.replace_slot)
        if view.replace_slot:
            slot = view.replace_slot
            tip = f"Use this copy as your worn {slot}"
            button("Replace", "Replace", tip, self.replace_requested, slot)
            if slots:
                words("or in")
        elif len(slots) > 1:
            words("Wearing it in")
        for slot in slots:
            alone = len(slots) == 1 and not view.replace_slot
            button(
                "I'm wearing this" if alone else slot,
                "I'm wearing this" if alone else f"Wearing it in {slot}",
                f"Tell poe-coach this item is in your {slot}",
                self.equip_requested,
                slot,
            )
        chain = [self, self.go_button, *self.save_buttons, self.pin_button, self.close_button]
        for before, after in zip(chain, chain[1:], strict=False):
            QWidget.setTabOrder(before, after)

    def _footer(self, view: AnswerView) -> tuple[str, str]:
        """(stage, tag) in full."""
        if view.outdated or view.worn_slot:
            return "", ""
        if not view.name:  # nothing is known of the copy yet
            return "", CHECKING
        stage = stage_name(view.stage) if view.stage else NO_STAGE if view.no_stage else NO_GUIDE
        if view.set_by_hand:
            stage = SET_BY_YOU + stage
        a = view.answer
        if a is None:
            tag = CHECKING
        elif a.outcome is Outcome.CANT_TELL or _refusal(a):
            tag = ""
        else:
            tag = f"PoB · {view.main_skill}" if view.main_skill else "PoB"
        return stage, tag

    def _show_footer(self, view: AnswerView) -> None:
        full_stage, full_tag = self._footer(view)
        fm = self.stage_label.fontMetrics()
        self.tag_label.ensurePolished()
        tag_fm = self.tag_label.fontMetrics()
        chrome = 0
        if full_tag:
            self.tag_label.setText(full_tag)
            chrome = self.tag_label.sizeHint().width() - tag_fm.horizontalAdvance(full_tag)
        gap = 6 if full_tag else 0

        def over(stage: str, tag: str) -> bool:
            wide = tag_fm.horizontalAdvance(tag) + chrome if tag else 0
            return fm.horizontalAdvance(stage) + gap + wide > ROOM

        stage, tag = full_stage, full_tag
        skill = view.main_skill
        if over(stage, tag) and skill and tag == f"PoB · {skill}":
            tag = skill
        if over(stage, tag):
            prefix = SET_BY_YOU if view.set_by_hand and stage else ""
            used = tag_fm.horizontalAdvance(tag) + chrome + gap if tag else 0
            room = max(90, ROOM - used - fm.horizontalAdvance(prefix))
            name = stage[len(prefix) :]
            stage = prefix + fm.elidedText(name, Qt.TextElideMode.ElideRight, room)
        if tag:
            room = ROOM - fm.horizontalAdvance(stage) - gap - chrome
            tag = tag_fm.elidedText(tag, Qt.TextElideMode.ElideRight, room)
        self.stage_label.setText(stage)
        self.stage_label.setGeometry(X, 156, fm.horizontalAdvance(stage) + 1, 22)
        if not view.stage and full_stage:
            self.stage_label.setToolTip(NO_STAGE_INFO if view.no_stage else NO_GUIDE_INFO)
        else:
            self.stage_label.setToolTip(full_stage if stage != full_stage else "")
        self.tag_label.setText(tag)
        self.tag_label.setVisible(bool(tag))
        width = self.tag_label.sizeHint().width()
        self.tag_label.setGeometry(RIGHT - width, 158, width, 18)
        if skill and full_tag.startswith("PoB"):
            self.tag_label.setToolTip(f"Checked with Path of Building for {skill}")
        else:
            self.tag_label.setToolTip("")

    def _detail(self, view: AnswerView) -> list[_Line]:
        a = view.answer
        if a is None or view.outdated or view.worn_slot:
            return []
        text, _, said = row_a(a)
        warns: list[_Line] = []
        if a.lead is not Lead.BUILD:
            warns = _fit_warnings(a)[1]  # opens by itself: never left behind Pin
            if not warns:  # row A only counts unread lines; Pin shows which
                said = {k for k in said if not k.startswith("unread:")}
        rest = []
        if self.pinned:
            then_shown = a.lead is Lead.BUILD and row_b(view)[0].startswith("Then ")
            rest = detail_lines(view, said, then_shown)
        # A line already on screen for this item keeps its place; new ones go underneath.
        lines = {line.key: line for line in (*warns, *rest)}
        order = [k for k in self._order if k in lines]
        order += [k for k in lines if k not in order]
        self._order = order
        return [lines[k] for k in order]

    def _show_detail(self, view: AnswerView) -> None:
        lines = self._detail(view)
        fm = QFontMetrics(font(Role.STATUS))

        def tall(line: _Line) -> int:  # visual lines: a long one wraps, it is never cut
            rect = fm.boundingRect(
                QRect(0, 0, ROOM, 10_000), int(Qt.TextFlag.TextWordWrap), line.text
            )
            return max(1, round(rect.height() / fm.lineSpacing()))

        # warnings are never dropped; the rest share what is left of the six lines
        if sum(map(tall, lines)) > DETAIL_LINES:
            left = DETAIL_LINES - 1 - sum(tall(n) for n in lines if _is_warning(n))
            kept, dropped = [], 0
            for line in lines:
                if _is_warning(line):
                    kept.append(line)
                elif tall(line) <= left and not dropped:
                    left -= tall(line)
                    kept.append(line)
                else:
                    dropped += 1
            if dropped:
                kept.append(_Line("more", f"+{dropped} more in Loot"))
            lines = kept
        ask = self.pinned and view.fixable and not (view.outdated or view.not_saved)
        if ask and self._fix:
            lines = [*lines, _Line("fix", self._fix)]

        while len(self.detail_labels) < len(lines):
            label = ShapeLabel(self.frame)
            apply_font(label, Role.STATUS)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.detail_labels.append(label)
        y = 185
        for i, label in enumerate(self.detail_labels):
            if i >= len(lines):
                label.hide()
                continue
            _ink(label, lines[i].colour)
            if label.text() != lines[i].text:
                label.setText(lines[i].text)
            height = tall(lines[i]) * DETAIL_LINE
            label.setGeometry(X, y, ROOM, height)
            label.show()
            y += height
        ask = ask and not self._fix
        self.fix_button.setVisible(ask)
        if ask:
            self.fix_button.setGeometry(X, y + 4, self.fix_button.sizeHint().width(), 24)
            y += 32
        opened = bool(lines) or ask
        height = y + 10 if opened else REST_HEIGHT
        was = self.height()
        if height != was:
            self.setFixedHeight(height)
            self.update()
            self.detail_changed.emit(opened)
        self.frame.setFixedHeight(height)

    def shown_detail(self) -> list[str]:
        return [n.text() for n in self.detail_labels if not n.isHidden()]

    def _describe(self, view: AnswerView) -> None:
        """Name, rarity, answer, slot, numbers, rows, stage, skill; marks are not read."""

        def plain(text: str) -> str:
            for mark in ("▲ ", "▼ ", "◆ ", "= ", "⏳ ", "★ ", "✓ ", "? ", "⋯ "):
                text = text.replace(mark, "")
            return text.replace("⚠", "Warning:")

        a = view.answer
        parts = [view.name, view.rarity, self.word_label.text()]
        parts.append(self.certainty_label.text().removeprefix(" · "))
        where = self.slot_cell.text()
        for name, short in SHORT_SLOT.items():  # read out in full
            where = where.replace(f" {short}", f" {name}")
        parts.append(where)
        for cell, label in ((self.dps_cell, "DPS"), (self.ehp_cell, "EHP")):
            text = cell.text()
            if DASH in text:
                text = f"{label} unknown"
            parts.append(text)
        row = self.row_a_label.full_text()
        if row and a is not None and a.lead is not Lead.BUILD:
            row = " · ".join(w.text for w in warnings_of(a))  # read out, "below" says nothing
        parts += [row, self.row_b_label.full_text()]
        parts.append(self._footer(view)[0])
        if a is not None and view.main_skill:
            parts.append(view.main_skill)
        self.setAccessibleName("Item verdict")
        self.setAccessibleDescription(
            ". ".join(plain(p).rstrip(".") for p in parts if p) + "."
        )  # fmt: skip

    # -- painting ---------------------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BLOCK))
        p.fillRect(QRect(EDGE, EDGE, WIDTH - 2 * EDGE, 26), QColor(BLOCK_HI))
        p.fillRect(QRect(EDGE, 156, WIDTH - 2 * EDGE, 22), QColor(BLOCK_HI))
        if self.height() > REST_HEIGHT:
            p.fillRect(QRect(X, 178, ROOM, 1), QColor(IRON_DIM))
        paint_edge(p, QRectF(self.rect()), self._edge == "waiting")
        p.end()
