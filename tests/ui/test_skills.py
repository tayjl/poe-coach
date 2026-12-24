from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import product
from pathlib import Path

import pytest
from conftest import engine, make_pair
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget
from words import visible_words

from poecoach.core.mainskill import MainSkill, SkillDps
from poecoach.core.models import LiveState
from poecoach.core.pairs import PairError, PairState
from poecoach.core.services import PageData, SkillsPage
from poecoach.core.skillspage import GemRow, SkillChange, SkillRow, skills_page
from poecoach.guide.pobguide import pob_guide_family
from poecoach.guide.stages import Stage
from poecoach.ingest.buildfile import BuildFile, Skill
from poecoach.ingest.pobxml import PobGem, PobSkill, read_skills
from poecoach.ui import skills
from poecoach.ui.character import BlockHead
from poecoach.ui.main_window import MainWindow
from poecoach.ui.picker import SkillMenu
from poecoach.ui.skilllist import Pip
from poecoach.ui.theme import BONE, BONE_2, IRON, IRON_DIM, WARN
from poecoach.ui.widgets import DASH, ElidedLabel

SIZES = [(1180, 760), (960, 640)]
RULE = QColor(IRON_DIM)
LONG = "Greater Multiple Projectiles II"


def have(name: str, **kw) -> GemRow:
    return GemRow(name, "match", **kw)


def add(name: str) -> GemRow:
    return GemRow(name, "missing")


SLAM = SkillRow(
    "Earthshatter",
    "partial",
    (
        have("Brutality III"),
        have("Heft"),
        GemRow("Fist of War II", "upgrade", replaces="Fist of War I"),
        add("Momentum"),
        GemRow("Ruthless", "extra"),
    ),
    level=20,
    quality=20,
    main=True,
)
ROWS = (
    SLAM,
    SkillRow("Leap Slam", "match", (have("Faster Attacks II"),), level=18),
    SkillRow("Herald of Ash", "missing", (add("Clarity"), add(LONG))),
    SkillRow("Ancestral Warrior Totem", "later", (GemRow("Splinter", None),), from_level=80),
    SkillRow("Rolling Slam", "extra", (GemRow("Heft", "extra"),), level=9),
)
CHANGES = (
    SkillChange("upgrade_support", "Earthshatter", "Fist of War II", replaces="Fist of War I"),
    SkillChange("add_support", "Earthshatter", "Momentum"),
    SkillChange("add_skill", "Herald of Ash", "Herald of Ash"),
    SkillChange("add_support", "Leap Slam", "Elemental Armament III", stage="EARLY ENDGAME"),
)


def page_of(**kw) -> SkillsPage:
    kw = {
        "rows": ROWS,
        "changes": CHANGES,
        "stage": "ACT 4",
        "next_stage": "EARLY ENDGAME",
        "build_at": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
    } | kw
    return SkillsPage(**kw)


def paired(services, data, gen: int = 0, pair_id: int = 1, level: int | None = 62) -> None:
    pair = make_pair(pair_id, class_="Titan", level=level)
    services.state = PairState("ok", pair, None, ())
    services.pairs = [pair]
    services.live = LiveState(character=pair.character, level=level, engine=engine("unknown", None))
    services.page = PageData(skills=data, pair_gen=gen)


@pytest.fixture
def make(qtbot, services):
    """The page inside the real window, so frame and styles are the app's."""

    def _make(data: SkillsPage | None = None, size=SIZES[0], **kw):
        if data is not None:
            paired(services, data, **kw)
        window = MainWindow(services)
        qtbot.addWidget(window)
        window.resize(*size)
        window.show()
        page = window.findChild(skills.SkillsPage)
        window.tabs.setCurrentWidget(window.tabs.widget(1))
        QApplication.processEvents()
        return page

    return _make


def texts(page: QWidget) -> list[str]:
    """Everything the page says: labels, buttons, tooltips and accessible names."""
    out = []
    for w in (page, *page.findChildren(QWidget)):
        out += [w.toolTip(), w.accessibleName(), w.accessibleDescription()]
        if isinstance(w, QLabel | QAbstractButton):
            out.append(w.full_text() if isinstance(w, ElidedLabel) else w.text())
    return [t for t in out if t]


def numbers(page) -> tuple[str, str]:
    return page.counts.dps.value, page.counts.ehp.value


def shown_changes(page) -> list[str]:
    return [b.gem.full_text() for b in page.changes if b.isVisible()]


# -- states (spec 2.3) ---------------------------------------------------------------------------


def test_rest(make):
    page = make(page_of())
    assert numbers(page) == ("3", "1")
    assert page.counts.dps.colour == WARN
    assert shown_changes(page) == [c.gem for c in CHANGES]
    assert page.changes[2].where.full_text() == "New skill"
    assert page.group.isVisible() and page.group_name.full_text() == "Early endgame"
    assert page.group.y() < page.changes[3].y() and page.group.y() > page.changes[2].y()
    assert page.list.open_index() is None  # every row closed, the main skill too
    assert [r.data.name for r in page.list.rows] == [r.name for r in ROWS]
    # a skill needing a change never wears a "fine" mark
    assert page.list.rows[0].state_pip.kind == "half"
    assert page.list.rows[1].state_pip is None
    assert [p.kind for p in page.list.rows[0].pips] == ["full", "full", "half", "hollow", "extra"]
    assert page.list.rows[2].state_pip.kind == "hollow"
    assert page.list.rows[3].level.text() == DASH
    assert page.head.aside.full_text() == "PoB · 3 days ago"
    assert page.stage.full_text() == "Act 4" and page.guide_button.text() == "Change guide"
    assert page.list.rows[0].head.accessibleName() == (
        "Earthshatter, main skill, level 20, 5 supports, 1 to add, 1 to upgrade"
    )
    assert page.list.rows[0].pips[3].accessibleName() == "Momentum, to add"


def test_nothing_to_change(make):
    row = SkillRow("Earthshatter", "match", (have("Heft"),), level=20, main=True)
    page = make(page_of(rows=(row,), changes=()))
    assert numbers(page) == ("0", "0")
    assert page.counts.dps.colour == BONE
    assert page.next_note.text() == "Matches the guide"
    assert not shown_changes(page) and not page.group.isVisible()


def test_uncomparable_gems_are_a_dash_not_a_match(make):
    row = SkillRow("Earthshatter", "partial", (GemRow("Heft", None),), level=20)
    page = make(page_of(rows=(row,), changes=(), next_stage=None))
    assert numbers(page) == (DASH, DASH)
    assert page.next_note.text() == DASH


def test_no_guide(make):
    rows = (SkillRow("Earthshatter", None, (GemRow("Heft", None),)),)  # level unknown
    page = make(page_of(rows=rows, changes=(), stage=None, next_stage=None, missing="no_guide"))
    assert numbers(page) == (DASH, DASH)
    assert page.next_note.text() == "No guide chosen"
    assert page.stage.full_text() == DASH and page.guide_button.text() == "Choose guide"
    assert page.list.rows[0].state_pip is None
    assert [p.kind for p in page.list.rows[0].pips] == ["full"]


def test_no_build_shows_the_guide(make):
    rows = (SkillRow("Earthshatter", None, (GemRow("Heft", None),), main=True),)
    page = make(page_of(rows=rows, changes=(), build_at=None, missing="no_build"))
    assert numbers(page) == (DASH, DASH)
    assert page.next_note.text() == "No gems read yet\nSee the Character tab"
    assert "in setup" in page.next_note.toolTip()
    row = page.list.rows[0]
    assert (row.state_pip.kind, row.pips[0].kind, row.level.text()) == ("hollow", "hollow", DASH)
    assert page.head.aside.full_text() == "Guide" and not shown_changes(page)


def test_neither(make):
    page = make(SkillsPage(missing="neither"))
    assert page.message.isVisible() and not page.list.isVisible()
    assert page.msg_title.text() == "No skills yet"
    assert page.msg_body.text() == "See the Character tab"
    assert numbers(page) == (DASH, DASH) and not page.next_note.isVisible()


@pytest.mark.parametrize(
    ("status", "title", "button"),
    [("none_saved", "No character yet", True), ("none_active", "Choose a pair", False)],
)
def test_no_pair(make, services, status, title, button):
    services.state = PairState(status, None, None, ())
    services.page = PageData(skills=page_of())  # never shown without a pair
    page = make()
    assert page.plate.name.full_text() == title
    assert page.msg_title.text() == title and page.add_button.isVisible() is button
    assert numbers(page) == (DASH, DASH)
    assert not page.list.rows and not shown_changes(page)


def test_not_read_yet_is_a_dash(make, services):
    paired(services, page_of())
    services.page = PageData()
    page = make()
    assert numbers(page) == (DASH, DASH) and page.stage.full_text() == DASH
    assert not page.list.rows and not page.next_note.isVisible()


def test_engine_off_changes_nothing(make):
    assert numbers(make(page_of())) == ("3", "1")  # the fake engine is not installed


def test_unknown_gem_name_and_disabled_group(make):
    row = SkillRow("Metadata/Gems/Odd", "extra", level=None, enabled=False)
    page = make(page_of(rows=(row,), changes=()))
    shown = page.list.rows[0]
    assert shown.name.full_text() == "Metadata/Gems/Odd"
    assert shown.name.toolTip() == "Turned off in PoB" and shown.level.text() == DASH


def test_later_supports_are_not_to_change_yet(make):
    rows = (SkillRow("Earthshatter", "partial", (add("Heft"),), level=20),)
    changes = (SkillChange("add_support", "Earthshatter", "Heft", from_level=90),)
    page = make(page_of(rows=rows, changes=changes, next_stage=None))
    assert page.counts.dps.value == "0" and not shown_changes(page)


def test_more_than_five_changes(make):
    changes = tuple(SkillChange("add_support", "Earthshatter", f"Gem {i}") for i in range(8))
    page = make(page_of(changes=changes))
    assert len(shown_changes(page)) == 5
    assert page.next_head.aside.full_text() == "5 of 8"


def test_nothing_asks_to_remove(make):
    page = make(page_of())
    for i in range(len(page.list.rows)):
        page.list.show_row(i)
        assert not [t for t in texts(page) if "remove" in t.lower()]


# -- words, sizes --------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_word_budget_at_rest(make, size):
    page = make(page_of(), size)
    found = visible_words(page)
    assert len(found) <= 80, found


def _clipped_and_overlapping(page: QWidget) -> list[str]:
    bad = []
    for w in (page, *page.findChildren(QWidget)):
        if not w.isVisible():
            continue
        if isinstance(w, ElidedLabel) and w.text() != w.full_text():
            bad.append(f"elided: {w.full_text()}")
        elif isinstance(w, QLabel) and w.text():
            fm = w.fontMetrics()
            need = fm.horizontalAdvance(w.text())
            if not w.wordWrap() and (w.width() + 2 < need or w.height() + 2 < fm.height()):
                bad.append(f"cut: {w.text()} {w.size()} needs {need}x{fm.height()}")
        if isinstance(w, BlockHead) or w.objectName().startswith("qt_"):
            continue  # its gouge shares cells by design
        kids = [
            c for c in w.children() if isinstance(c, QWidget) and c.isVisible() and not c.isWindow()
        ]
        inside = w.rect()
        for i, a in enumerate(kids):
            # the scrolled body is taller than its viewport on purpose
            if a.objectName() != "skillrows" and not inside.contains(a.geometry()):
                bad.append(f"outside: {a} {a.geometry()} in {inside}")
            bad += [
                f"overlap: {a} {a.geometry()} / {b} {b.geometry()}"
                for b in kids[i + 1 :]
                if a.geometry().intersects(b.geometry())
            ]
    return bad


def many(n: int, supports: int, word: str) -> SkillsPage:
    rows = tuple(
        SkillRow(
            word,
            "partial",
            tuple(add(word) if i % 2 else have(word) for i in range(supports)),
            level=20,
            quality=20,
            main=k == 0,
        )
        for k in range(n)
    )
    changes = tuple(SkillChange("add_support", word, word) for _ in range(5))
    changes += (SkillChange("add_support", word, word, stage="EARLY ENDGAME"),)
    return page_of(rows=rows, changes=changes)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [3, 17])
@pytest.mark.parametrize("supports", [5, 7])
@pytest.mark.parametrize("name", ["Heft", LONG])
def test_nothing_cut_or_overlapping(make, size, count, supports, name):
    page = make(many(count, supports, name), size)
    assert page.window().size().toTuple() == size
    assert not _clipped_and_overlapping(page)
    bar = page.list.verticalScrollBar()
    assert bar.maximum() == 0  # all closed, 17 rows fit
    for i in (0, count - 1):
        page.list.show_row(i)
        QApplication.processEvents()
        assert not _clipped_and_overlapping(page)
    row = page.list.rows[-1]
    assert bar.value() <= row.y() and row.y() + row.height() <= (
        bar.value() + page.list.viewport().height()
    )


def test_five_changes_fit_the_compact_column(make):
    page = make(page_of(), SIZES[1])
    assert not _clipped_and_overlapping(page)
    assert page.side.width() == 356


# -- keyboard and clicks -------------------------------------------------------------------------


def test_keyboard_only(make, qtbot):
    page = make(page_of())
    win = page.window()
    page.plate.setFocus()
    order = []
    for _ in range(8):
        win.focusNextPrevChild(True)
        order.append(QApplication.focusWidget())
    head = page.list.rows[0].head
    steps = [w for b in page.changes[:3] for w in (b, b.done_button)]  # not the next stage's
    assert order == [*steps, page.guide_button, head]
    key = Qt.Key
    qtbot.keyClick(head, key.Key_Down)
    second = page.list.rows[1].head
    assert QApplication.focusWidget() is second
    assert second.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert head.focusPolicy() == Qt.FocusPolicy.ClickFocus
    for opener in (key.Key_Return, key.Key_Space, key.Key_Right):
        qtbot.keyClick(second, opener)
        assert page.list.open_index() == 1
        qtbot.keyClick(second, key.Key_Left)
        assert page.list.open_index() is None
    qtbot.keyClick(second, key.Key_Return)
    qtbot.keyClick(second, key.Key_Escape)
    assert page.list.open_index() is None
    qtbot.keyClick(second, key.Key_End)
    assert QApplication.focusWidget() is page.list.rows[-1].head
    qtbot.keyClick(page.list.rows[-1].head, key.Key_Home)
    assert QApplication.focusWidget() is head
    page.changes[0].setFocus()
    qtbot.keyClick(page.changes[0], key.Key_Return)
    assert page.list.open_index() == 0


def test_clicks(make, qtbot):
    page = make(page_of())
    asked = []
    page.choose_guide.connect(lambda: asked.append(1))
    left = Qt.MouseButton.LeftButton
    qtbot.mouseClick(page.changes[2], left)
    assert page.list.open_index() == 2
    qtbot.mouseClick(page.changes[3], left)  # the next stage's: nothing to open
    assert page.list.open_index() == 2
    qtbot.mouseClick(page.changes[0], left)  # one row open at a time
    assert page.list.open_index() == 0
    assert [r.open for r in page.list.rows].count(True) == 1
    qtbot.mouseClick(page.list.rows[0].head, left)
    assert page.list.open_index() is None
    qtbot.mouseClick(page.guide_button, left)
    assert asked == [1]


# -- data changes --------------------------------------------------------------------------------


def test_a_pair_switch_never_shows_old_data(make, services):
    page = make(page_of())
    page.list.show_row(1)
    paired(services, None, gen=1, pair_id=2)
    page.refresh()
    QApplication.processEvents()
    assert not page.list.rows and not shown_changes(page)
    assert numbers(page) == (DASH, DASH) and page.stage.full_text() == DASH
    assert not page.head.aside.isVisible()
    assert not [w for w in visible_text(page) if "Earthshatter" in w or "Herald" in w]
    paired(services, page_of(), gen=1, pair_id=2)
    page.refresh()
    assert page.list.open_index() is None  # nothing carried over


def visible_text(page: QWidget) -> list[str]:
    return [
        w.full_text() if isinstance(w, ElidedLabel) else w.text()
        for w in page.findChildren(QLabel)
        if w.isVisible()
    ]


def test_same_pair_keeps_the_open_row(make, services):
    page = make(page_of())
    page.list.show_row(1)
    services.page = replace(services.page, skills=page_of(rows=(*ROWS[:2],)))
    page.refresh()
    assert page.list.open_index() == 1


# -- the real core's output ----------------------------------------------------------------------

SPARK, COMET, NOVA = "SkillGemSpark", "SkillGemComet", "SkillGemIceNova"
MULTI1, MULTI2 = "SupportGemScattershot", "SupportGemScattershotTwo"
TEMPO2 = "SupportGemMartialTempoTwo"


def gem(tail: str = "", name: str = "") -> PobGem:
    return PobGem(name, f"Metadata/Items/Gems/{tail}" if tail else "", 5, True, None)


def group(*gems, main: bool = False) -> PobSkill:
    return PobSkill(tuple(gem(g) if isinstance(g, str) else g for g in gems), main, True)


def skill(tail: str, *supports: str, start: int | None = None) -> Skill:
    ids = tuple(f"Metadata/Items/Gems/{s}" for s in supports)
    return Skill(f"Metadata/Items/Gems/{tail}", (start, 100) if start else None, ids)


def stage(*entries: Skill, label: str = "Act 1") -> Stage:
    build = BuildFile(Path("x.build"), "", label, "", "", "", skills=entries)
    return Stage(0, label, 1, 1, 1, 100, build)


def real(mine, cur, nxt=None, level: int | None = 20) -> SkillsPage:
    return skills_page(mine, cur, nxt, level, datetime.now(UTC).isoformat())


def amber(pip) -> bool:
    return pip is not None and pip.colour == WARN


def chip_pips(row) -> list[Pip]:
    return [chip.findChild(Pip) for chip in row.chips]


def test_level_unknown_is_never_in_use(make):
    later = stage(skill(COMET, MULTI1, start=30))
    page = make(real((), later, level=None), level=None)
    row = page.list.rows[0]
    for pip in (row.state_pip, *row.pips, *chip_pips(row)):
        assert (pip.kind, pip.colour) == ("hollow", IRON)
        assert pip.accessibleName().endswith("not known")
    assert "not known" in row.head.accessibleName()
    assert numbers(page)[0] == DASH


def test_a_skill_that_cannot_be_compared_has_no_full_supports(make):
    mine = (group(gem(name="Spark"), MULTI1, main=True),)
    page = make(real(mine, stage(skill(SPARK, TEMPO2)), level=20), level=20)
    row = page.list.rows[0]
    assert (row.state_pip.kind, row.state_pip.colour) == ("hollow", IRON)
    assert [(p.kind, p.colour) for p in row.pips] == [("hollow", IRON)]


def test_a_skill_i_have_that_the_guide_starts_later_is_grey(make):
    data = real((group(COMET),), stage(skill(COMET, MULTI1, start=30)), level=20)
    page = make(data, level=20)
    row = page.list.rows[0]
    assert numbers(page)[0] == "0" and page.next_note.text() == "Matches the guide"
    assert row.state_pip is None
    assert [(p.kind, p.colour) for p in row.pips] == [("hollow", IRON)]
    assert row.pips[0].accessibleName().endswith("from level 30")
    assert "to add" not in row.head.accessibleName().replace("0 to add", "")


def test_a_later_skill_is_zero_to_change_not_a_dash(make):
    data = real((), stage(skill(COMET, MULTI1, start=30)), level=20)
    page = make(data, level=20)
    assert numbers(page)[0] == "0" and page.next_note.text() == "Matches the guide"
    row = page.list.rows[0]
    assert row.level.text() == DASH and row.since.text() == "From 30"
    assert "level 30" in row.head.accessibleName()
    assert "level not known" not in row.head.accessibleName()


def test_next_stage_changes_lead_nowhere_and_say_so(make, qtbot):
    later = stage(skill(SPARK, MULTI1), skill(COMET), label="Act 2")
    data = real((group(SPARK),), stage(skill(SPARK)), later, level=20)
    page = make(data, level=20)
    buttons = [b for b in page.changes if b.isVisible()]
    assert len(buttons) == 2
    for button in buttons:
        assert button.focusPolicy() == Qt.FocusPolicy.NoFocus
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
        assert page.list.open_index() is None
        image = button.grab().toImage()  # no go mark: the right edge is plain ground
        y = image.height() // 2
        assert len({image.pixel(x, y) for x in range(image.width() - 22, image.width())}) == 1


def test_unsure_gems_are_said_beside_a_real_count(make):
    mine = (group(gem(name="Spark"), main=True), group(NOVA))
    data = real(mine, stage(skill(SPARK, TEMPO2), skill(NOVA, MULTI1)), level=20)
    page = make(data, level=20)
    assert numbers(page)[0] == "1"
    assert "cannot be compared" in page.counts.dps.toolTip()


def test_the_count_and_the_amber_marks_always_agree(make, services):
    mine = [
        None,
        (),
        (group(COMET),),
        (group(COMET, MULTI1),),
        (group(gem(name="Comet"), MULTI1),),
        (group(SPARK, main=True), group(COMET), group(COMET, MULTI1)),
        (off(COMET, MULTI1), group(SPARK)),
        (off(SPARK, TEMPO2), off(COMET)),
    ]
    guides = [
        (skill(COMET, MULTI1),),
        (skill(COMET, MULTI2, start=30),),
        (skill(COMET, MULTI1, TEMPO2, start=30), skill(SPARK, TEMPO2)),
        (skill(COMET, MULTI1), skill(COMET, TEMPO2), skill(NOVA, start=30)),
        (skill(SPARK, MULTI1, TEMPO2, MULTI2),),
    ]
    page = make(real((), stage(*guides[0])), level=20)
    seen = 0
    for n, (have_, guide, level) in enumerate(product(mine, guides, (20, 40, None))):
        data = real(have_, stage(*guide), stage(skill(NOVA, MULTI1), label="Act 2"), level)
        paired(services, data, gen=n, level=level)
        page.refresh()
        marked = set()
        for row in page.list.rows:
            name = row.data.name
            if amber(row.state_pip) and row.state_pip.kind == "hollow":  # a skill to add
                gems = {(name, name)}
            else:
                gems = {(name, p.toolTip().split("\n")[0]) for p in chip_pips(row) if amber(p)}
                assert amber(row.state_pip) == bool(gems), (have_, guide, level, name)
            marked |= gems
        buttons = [b for b in page.changes if b.isVisible()]
        listed = {(b.change.skill, b.change.gem) for b in buttons if amber(b.pip)}
        assert listed <= marked, (have_, guide, level, listed, marked)
        if numbers(page)[0] not in (DASH,) and int(numbers(page)[0]) <= len(page.changes):
            assert listed == marked, (have_, guide, level, listed, marked)
        count = numbers(page)[0]
        where = (have_, guide, level, count, marked)
        assert (not marked) if count == DASH else int(count) == len(marked), where
        seen += bool(marked)
    assert seen > 10  # the combinations do reach amber


def off(*gems):
    return PobSkill(tuple(gem(g) for g in gems), False, False)


def test_a_next_stage_mark_is_grey(make):
    later = stage(skill(SPARK, MULTI1), label="Act 2")
    page = make(real((group(SPARK),), stage(skill(SPARK)), later), level=20)
    (button,) = [b for b in page.changes if b.isVisible()]
    assert (button.pip.kind, button.pip.colour) == ("hollow", IRON)


def test_supports_of_a_skill_not_in_the_guide_are_not_hollow(make):
    data = real((group(SPARK), group(NOVA, TEMPO2)), stage(skill(SPARK)))
    page = make(data, level=20)
    assert [p.kind for p in page.list.rows[1].pips] == ["extra"]


@pytest.mark.parametrize("wanted", [True, False])
def test_a_skill_turned_off_in_pob_keeps_its_gems(make, wanted):
    guide = stage(skill(SPARK, MULTI1) if wanted else skill(COMET))
    page = make(real((off(SPARK, MULTI1),), guide), level=20)
    row = page.list.rows[0]
    assert not row.data.enabled and row.state_pip is None
    for pip in (*row.pips, *chip_pips(row)):
        assert (pip.kind, pip.colour) == ("full", IRON)
        assert pip.accessibleName().endswith("off in PoB")
    assert row.since.text() == "off in PoB"
    assert "off in PoB" in row.head.accessibleName()
    assert "not known" not in row.head.accessibleName()
    assert numbers(page)[0] == "1"  # the guide's skill is still to add


# -- the main skill (main-skill-ui spec 4) --------------------------------------------------------


def dps(n: int, name: str, value: float) -> SkillDps:
    return SkillDps(n, 1, f"s{n}", name, value=value, unit="per_s")


OPTIONS = (dps(1, "Earthshatter", 3920), dps(2, "Leap Slam", 812), dps(3, "Rolling Slam", 455))


def resolved(state: str = "auto", main: int | None = 0, **kw) -> MainSkill:
    chosen = OPTIONS[main] if main is not None and state in ("auto", "chosen") else None
    gone = "Earthshatter" if state == "missing" else None
    return MainSkill(
        state, chosen, options=OPTIONS, missing=gone, enemy="Pinnacle", conditions=4, **kw
    )


def rows_for(state: str | None) -> tuple[SkillRow, ...]:
    if state in ("ask", "missing", "none"):  # services marks no row then
        return tuple(replace(r, main=False) for r in ROWS)
    return ROWS


@pytest.fixture
def skilled(make, services):
    """A page whose main skill is resolved; `services.picks` collects the writes."""
    services.picks = []
    services.refreshed = []

    def set_main_skill(picks, *, pair_gen):
        services.picks.append((picks, pair_gen, threading.current_thread()))
        if pair_gen != services.page.pair_gen:
            raise PairError("stale_card", "Skill was for another pair")

    services.set_main_skill = set_main_skill
    services.refresh_build_stats = lambda: services.refreshed.append(True) or True

    def _make(state="auto", size=SIZES[0], main_skill=None, **kw):
        main_skill = main_skill or (resolved(state) if state else None)
        page = make(None, size)
        paired(services, page_of(rows=rows_for(state)), **kw)
        services.page = replace(services.page, main_skill=main_skill)
        page.refresh()
        QApplication.processEvents()
        return page

    return _make


def show(page, services, **kw) -> None:
    services.page = replace(services.page, **kw)
    page.refresh()
    QApplication.processEvents()


def click(qtbot, widget) -> None:
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton)
    QApplication.processEvents()


def action(menu: SkillMenu, name: str):
    return next(a for a in menu.actions() if a.property("name") == name)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("state", [None, "auto", "chosen", "ask", "missing", "none"])
def test_every_row_is_one_height(skilled, size, state):
    page = skilled(state, size)
    assert {r.height() for r in page.list.rows} == {30 if size == SIZES[1] else 36}
    assert not _clipped_and_overlapping(page.list)


@pytest.mark.parametrize("state", [None, "auto"])
def test_the_main_skill_is_not_moved_to_the_top(skilled, services, state):
    page = skilled(state)
    names = [r.data.name for r in page.list.rows]
    moved = tuple(replace(r, main=r.name == "Rolling Slam") for r in ROWS)
    show(page, services, skills=page_of(rows=moved))
    assert [r.data.name for r in page.list.rows] == names


def test_the_tag_marks_the_main_row(skilled, services):
    page = skilled("auto")
    row = page.list.rows[0]
    assert page.list.tag.isVisible() and row.isAncestorOf(page.list.tag)
    assert page.list.tag.size().toTuple() == (54, 28)
    assert row.name.font().weight() > page.list.rows[1].name.font().weight()
    assert page.list.tag.x() - (row.name.x() + row.name.width()) == 4
    assert "Main" not in visible_text(page) and not page.ask_button.isVisible()
    assert page.list.tag.accessibleName() == "Main skill. Change"
    assert ", main skill, " in row.head.accessibleName()


def test_the_tag_follows_the_choice(skilled, services):
    page = skilled("auto")
    moved = tuple(replace(r, main=r.name == "Leap Slam") for r in ROWS)
    show(page, services, skills=page_of(rows=moved), main_skill=resolved("chosen", 1))
    assert page.list.rows[1].isAncestorOf(page.list.tag) and page.list.tag.isVisible()


def test_only_one_row_of_a_group_is_marked(skilled, services):
    page = skilled("auto")
    both = tuple(replace(r, main=r.name in ("Earthshatter", "Leap Slam")) for r in ROWS)
    show(page, services, skills=page_of(rows=both), main_skill=resolved("chosen", 1))
    assert [r.data.name for r in page.list.rows if r.data.main] == ["Leap Slam"]
    assert page.list.rows[1].isAncestorOf(page.list.tag) and "Main" not in visible_text(page)


def test_not_computed_is_plain_text(skilled):
    page = skilled(None)
    assert not page.list.tag.isVisible() and not page.ask_button.isVisible()
    assert visible_text(page).count("Main") == 1


def test_no_damage_skill_has_neither(skilled):
    page = skilled("none")
    assert not page.list.tag.isVisible() and not page.ask_button.isVisible()
    assert "Main" not in visible_text(page)


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize(
    ("state", "text", "spoken", "tip"),
    [
        ("ask", "! Pick main skill", "Pick main skill. No DPS yet.", "Your PoB save marks none"),
        (
            "missing",
            "! Earthshatter is gone",
            "Earthshatter is gone. Pick main skill.",
            "Not in your newer PoB save. Pick a skill.",
        ),
    ],
)
def test_ask_and_missing_show_the_head_button(skilled, services, size, state, text, spoken, tip):
    page = skilled("auto", size)
    head, first = page.head.height(), page.list.rows[0].mapTo(page, QPoint())
    assert page.head.title.height() == 22
    show(page, services, skills=page_of(rows=rows_for(state)), main_skill=resolved(state))
    button = page.ask_button
    assert button.isVisible() and not page.list.tag.isVisible()
    assert (button.text(), button.accessibleName(), button.toolTip()) == (text, spoken, tip)
    assert button.height() == 28
    assert (page.head.height(), page.list.rows[0].mapTo(page, QPoint())) == (head, first)
    box = button.geometry()
    for other in (page.head.title, page.head.aside):
        assert not box.intersects(other.geometry().translated(page.head.pos()))
    assert not box.intersects(page.columns.geometry())


def test_a_long_missing_name_is_cut_to_fit_the_head(skilled, services):
    gone = replace(resolved("missing"), missing="Ancestral Warrior Totem " * 6 + "& more")
    page = skilled("missing", SIZES[1], main_skill=gone)
    button = page.ask_button
    assert button.text().startswith("! ") and button.text().endswith(" is gone")
    assert "…" in button.text() and gone.missing in button.accessibleName()
    assert button.x() >= page.head.x() + page.head.title.width()


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize(
    ("state", "gone"),
    [("ask", None), ("missing", "Earthshatter"), ("missing", "Ancestral Warrior Totem " * 6)],
)
def test_the_head_button_has_a_whole_caret(skilled, size, state, gone):
    main = resolved(state) if gone is None else replace(resolved(state), missing=gone)
    button = skilled(state, size, main_skill=main).ask_button
    image, caret = button.grab().toImage(), QColor(BONE_2)
    dots = [
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y) == caret
    ]
    assert dots, "no caret"
    xs, ys = [x for x, _ in dots], [y for _, y in dots]
    assert 6 <= max(xs) - min(xs) + 1 <= 8 and 3 <= max(ys) - min(ys) + 1 <= 5
    assert max(xs) < button.width() - 6
    text = button.fontMetrics().horizontalAdvance(button.text().replace("&&", "&"))
    assert min(xs) >= 10 + text + 3  # after the words, which end where the name was cut
    assert "▾" not in button.text() + button.accessibleName()


@pytest.mark.parametrize("size", SIZES)
def test_tag_and_head_button_open_the_same_list(skilled, services, qtbot, size):
    page = skilled("auto", size)
    width = 356 if size == SIZES[1] else 372
    click(qtbot, page.list.tag)
    menu = page.skill_menu
    assert type(menu) is SkillMenu and menu.isVisible() and menu.width() == width
    under = page.list.tag.mapToGlobal(QPoint(0, page.list.tag.height()))
    room = menu.screen().availableGeometry().right() + 1 - width  # Qt keeps it on screen
    assert menu.pos() == QPoint(min(under.x(), room), under.y())
    assert page.list.open_index() is None  # the click stops at the tag
    menu.close()
    click(qtbot, page.list.rows[0].head)  # elsewhere on the row: it opens, no list
    assert page.list.open_index() == 0 and page.skill_menu is None
    show(page, services, skills=page_of(rows=rows_for("ask")), main_skill=resolved("ask"))
    click(qtbot, page.ask_button)
    menu = page.skill_menu
    assert type(menu) is SkillMenu and menu.isVisible()
    right = page.ask_button.mapToGlobal(QPoint(page.ask_button.width(), 0)).x()
    assert menu.pos().x() + menu.width() == min(right, menu.screen().availableGeometry().width())
    menu.close()


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Space, Qt.Key.Key_Down])
def test_keyboard_opens_the_list_from_the_tag(skilled, qtbot, key):
    page = skilled("auto")
    page.list.current_head().setFocus()
    page.window().focusNextPrevChild(True)
    assert QApplication.focusWidget() is page.list.tag  # the tag comes after the list
    qtbot.keyClick(page.list.tag, key)
    assert page.skill_menu.isVisible() and page.list.open_index() is None
    qtbot.keyClick(page.skill_menu, Qt.Key.Key_Escape)
    assert page.skill_menu is None and QApplication.focusWidget() is page.list.tag


def test_the_tag_follows_the_current_row_in_the_tab_order(skilled, qtbot):
    page = skilled("auto")
    page.list.current_head().setFocus()
    qtbot.keyClick(page.list.current_head(), Qt.Key.Key_End)
    page.window().focusNextPrevChild(True)
    assert QApplication.focusWidget() is page.list.tag


def test_the_head_button_comes_before_the_list(skilled, qtbot):
    page = skilled("ask")
    page.guide_button.setFocus()
    page.window().focusNextPrevChild(True)
    assert QApplication.focusWidget() is page.ask_button
    page.window().focusNextPrevChild(True)
    assert QApplication.focusWidget() is page.list.current_head()
    page.ask_button.setFocus()
    qtbot.keyClick(page.ask_button, Qt.Key.Key_Return)
    assert page.skill_menu.isVisible()
    page.skill_menu.close()


def test_a_pick_is_written_once_off_the_gui_thread(skilled, services, qtbot):
    page = skilled("auto", gen=7)
    stale = []
    page.data_stale.connect(lambda: stale.append(True))
    click(qtbot, page.list.tag)
    action(page.skill_menu, "Leap Slam").trigger()
    qtbot.waitUntil(lambda: bool(stale))
    assert [p[:2] for p in services.picks] == [(((2, 1),), 7)]
    assert services.picks[0][2] is not threading.main_thread()
    assert services.refreshed and services.page_refreshes


def test_the_list_and_rows_hold_while_picks_are_written(skilled, services, qtbot):
    page = skilled("auto")
    write, gate = services.set_main_skill, threading.Event()

    def slow(picks, **kw):
        gate.wait(5)
        write(picks, **kw)

    services.set_main_skill = slow
    stale = []
    page.data_stale.connect(lambda: stale.append(True))
    click(qtbot, page.list.tag)
    menu = page.skill_menu
    menu.box(action(menu, "Leap Slam")).click()
    menu.box(action(menu, "Rolling Slam")).click()
    # the window reads the page while services has not yet resolved the new choice
    show(page, services, main_skill=None)
    assert page.list.tag.isVisible() and menu.isVisible()
    # the same list again, rows rebuilt under it: it stays
    show(page, services, skills=page_of(rows=ROWS[:2]))
    assert menu.isVisible()
    show(page, services, main_skill=resolved("chosen", 0))
    gate.set()
    qtbot.waitUntil(lambda: bool(stale))
    assert [p[0] for p in services.picks] == [  # in order, never at once
        ((1, 1), (2, 1)),
        ((1, 1), (2, 1), (3, 1)),
    ]
    assert len(page.list.rows) == 2 and menu.isVisible()
    menu.close()


def test_a_pair_switch_closes_the_list_and_its_pick_is_refused(skilled, services, qtbot):
    page = skilled("auto")
    click(qtbot, page.list.tag)
    menu = page.skill_menu
    old = action(menu, "Leap Slam")
    paired(services, page_of(), gen=1, pair_id=2)
    services.page = replace(services.page, main_skill=resolved("auto"))
    page.refresh()
    assert page.skill_menu is None and not menu.isVisible()
    stale = []
    page.data_stale.connect(lambda: stale.append(True))
    old.trigger()  # a click that was already on its way
    qtbot.waitUntil(lambda: bool(stale))
    assert [p[:2] for p in services.picks] == [(((2, 1),), 0)]  # the old pair's gen
    assert not services.refreshed and page.head.aside.full_text().startswith("PoB")


def test_a_pick_that_cannot_be_saved_says_so(skilled, services, qtbot):
    page = skilled("auto")

    def locked(picks, **kw):
        raise sqlite3.OperationalError("database is locked")

    services.set_main_skill = locked
    click(qtbot, page.list.tag)
    action(page.skill_menu, "Leap Slam").trigger()
    qtbot.waitUntil(lambda: page.head.aside.full_text() == "Not saved, try again")


@pytest.mark.skipif(not os.environ.get("POECOACH_SHOTS"), reason="set POECOACH_SHOTS=DIR")
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("state", ["auto", "ask", "missing", "open"])
def test_main_skill_shots(skilled, qtbot, size, state):
    out = Path(os.environ["POECOACH_SHOTS"])
    out.mkdir(parents=True, exist_ok=True)
    page = skilled("auto" if state == "open" else state, size)
    window = page.window()
    if state == "open":
        click(qtbot, page.list.tag)
    image = window.grab()
    if state == "open":  # a popup is its own window: paint it where it opened
        painter = QPainter(image)
        # under the tag: the offscreen screen is narrower than the window and would shift it
        under = page.list.tag.mapTo(window, QPoint(0, page.list.tag.height()))
        painter.drawPixmap(under, page.skill_menu.grab())
        painter.end()
        page.skill_menu.close()
    assert image.save(str(out / f"mainskill-skills-{state}-{size[0]}x{size[1]}.png"))


# -- the list's top edge and Level column --------------------------------------------------------

SCROLLING = tuple(SkillRow(f"Skill {n}", "match", level=n) for n in range(1, 30))


@pytest.mark.parametrize("size", SIZES)
def test_a_fixed_line_stays_under_the_header(make, size):
    page = make(page_of(rows=SCROLLING, changes=()), size=size)
    view, columns = page.list, page.columns
    top = view.mapTo(page, QPoint(0, 0)).y()
    head = columns.mapTo(page, QPoint(0, 0))

    def lines() -> list[int]:
        QApplication.processEvents()
        image = page.grab().toImage()
        return [y for y in range(head.y(), top + 8) if image.pixelColor(head.x() + 4, y) == RULE]

    assert view.rows[0].y() == 0  # the line takes no room
    assert lines() == [top]  # at rest: one line, not the first row's and another
    for value in (17, view.verticalScrollBar().maximum()):
        view.verticalScrollBar().setValue(value)
        assert lines() == [top]
    image = page.grab().toImage()
    ground = image.pixelColor(head.x() + 4, head.y())
    ink = max(
        y
        for y in range(head.y(), top)
        for x in range(head.x(), head.x() + columns.width())
        if image.pixelColor(x, y) != ground
    )
    assert top - ink - 1 >= 3


@pytest.mark.parametrize("count", [2, 29])  # without and with the scroll bar
@pytest.mark.parametrize("size", SIZES)
def test_the_level_label_ends_where_its_numbers_do(make, size, count):
    page = make(page_of(rows=SCROLLING[:count], changes=()), size=size)
    assert page.list.verticalScrollBar().isVisible() == (count > 2)
    columns, level = page.columns, page.list.rows[0].level
    right = columns.width() - columns.contentsMargins().right()
    assert (
        columns.mapTo(page, QPoint(right, 0)).x() == level.mapTo(page, QPoint(level.width(), 0)).x()
    )


# -- a page from the real function ---------------------------------------------------------------

LONG_NAME = "Explosive Grenade of the Abyss"  # 30 characters
NEXT_GEM = "SupportGemPrimalArmamentThree"  # Elemental Confluence


def fixture_page(level: int = 62) -> SkillsPage:
    """The titan fixture as the guide, and the same build with gaps as mine, through core."""
    xml = (Path(__file__).parent.parent / "fixtures/pob/titan_2h.xml").read_text("utf-8")
    ids = "Metadata/Items/Gems/"
    base = pob_guide_family(xml).stages[0]
    found = read_skills(xml)
    groups = {(g.gems[0].name, n): g for n, g in enumerate(found)}
    at = {name: (name, n) for name, n in groups}

    def lower(g: PobSkill, old: str) -> PobSkill:
        def down(gem: PobGem) -> PobGem:
            if gem.gem_id != ids + old + "Two":
                return gem
            return replace(gem, gem_id=ids + old, name=gem.name.replace(" II", " I"))

        return replace(g, gems=tuple(map(down, g.gems)))

    slam = lower(groups[at["Earthshatter"]], "SupportGemAftershock")
    groups[at["Earthshatter"]] = replace(slam, gems=slam.gems[:-1])
    groups[at["Forge Hammer"]] = lower(groups[at["Forge Hammer"]], "SupportGemFistOfWar")
    for name in ("Boneshatter", "Infernal Cry"):
        del groups[at[name]]

    def extra(tail: str, name: str, lvl: int | None = 12, on: bool = True) -> PobSkill:
        gem = PobGem(name, ids + tail if tail else "", lvl, True, None)
        return PobSkill((gem,), False, on)

    mine = (
        *groups.values(),
        extra("SkillGemSunder", "Sunder", on=False),
        extra("", LONG_NAME, None),
        extra("SkillGemStampede", "Stampede"),
        extra("SkillGemPerfectStrike", "Perfect Strike"),
        extra("SkillGemWarBanner", "War Banner"),
        extra("SkillGemRollingSlam", "Rolling Slam"),
        extra("SkillGemShieldCharge", "Shield Charge", None),
        extra("SkillGemAncestralWarriorTotem", "Ancestral Warrior Totem"),
    )

    def edit(skill: Skill, more: str = "") -> Skill:
        tail = skill.id.rsplit("/", 1)[-1]
        if tail == "SkillGemEarthshatter":  # an eighth support, one I lack
            return replace(skill, supports=(*skill.supports, ids + "SupportGemHeft"))
        if tail == "SkillGemInfernalCry":
            return replace(skill, level_interval=(70, 100))
        if tail == "SkillGemLeapSlam" and more:
            return replace(skill, supports=(*skill.supports, ids + more))
        return skill

    def with_skills(label: str, more: str = "") -> Stage:
        entries = tuple(edit(s, more) for s in base.build.skills)
        return replace(base, label=label, build=replace(base.build, skills=entries))

    built = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    nxt = with_skills("EARLY ENDGAME", NEXT_GEM)
    return skills_page(mine, with_skills("ACT 4"), nxt, level, built)


def assert_agrees(page) -> None:
    """Every amber mark in the list is counted in "to change" and listed in "Next"."""
    marked = set()
    for row in page.list.rows:
        data = row.data
        if data.state == "missing":
            marked.add(("add_skill", data.name, data.name))
        for gem, data_gem in zip(row.chips, data.supports, strict=True):
            if data.state != "missing" and amber(gem.findChild(Pip)):
                kind = "upgrade_support" if data_gem.state == "upgrade" else "add_support"
                marked.add((kind, data.name, data_gem.name))
    now = [  # a skill the guide starts after level 62 is not "to change"
        c for c in page.data.skills.changes if c.stage is None and (c.from_level or 0) <= 62
    ]
    later = [c for c in page.data.skills.changes if c.stage is not None]
    assert marked == {(c.kind, c.skill, c.gem) for c in now}
    assert numbers(page) == (str(len(now)), str(len(later)))
    total = len(now) + len(later)
    assert shown_changes(page) == [c.gem for c in (*now, *later)][: skills.MAX_CHANGES]
    if total > skills.MAX_CHANGES:
        assert page.next_head.aside.full_text() == f"{skills.MAX_CHANGES} of {total}"


@pytest.mark.parametrize("size", SIZES)
def test_every_mark_is_counted_and_listed(make, size):
    data = fixture_page()
    assert {c.kind for c in data.changes} == {"add_skill", "add_support", "upgrade_support"}
    assert {r.state for r in data.rows} == {"partial", "match", "missing", "later", "extra", None}
    assert_agrees(make(data, size=size))
