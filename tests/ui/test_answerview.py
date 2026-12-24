"""The answer card's contents (item-card spec §3-§7 and §11), fed with made-up answers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, QRect, Qt
from PySide6.QtGui import QFontMetrics

from poecoach.core.models import Answer, Certainty, Finding, Lead, Outcome
from poecoach.ui.answerview import (
    FIXES,
    GUIDE_BAR,
    REFUSALS,
    ROOM,
    AnswerPanel,
    AnswerView,
    detail_lines,
    fix_of,
    notes_of,
)
from poecoach.ui.theme import BAD, BLOCK_HI, BONE_3, GOOD, WARN, Role, font
from poecoach.verdict import explain

LIKELY, SURE = Certainty.LIKELY, Certainty.SURE


def F(code, subject=None, before=None, after=None, need=None, role="note"):
    return Finding(code, role, subject, before, after, need)


def A(outcome=Outcome.BETTER, *findings, lead=Lead.BUILD, certainty=LIKELY, **kw):
    if outcome is Outcome.CANT_TELL:
        certainty = None
    kw.setdefault("checks_done", True)
    return Answer(outcome, lead, certainty, findings=findings, **kw)


def V(answer=None, **kw):
    kw.setdefault("name", "Eagle Loop")
    kw.setdefault("rarity", "Rare")
    kw.setdefault("stage", "ACT 3")
    kw.setdefault("main_skill", "Earthshatter")
    kw.setdefault("save_slots", ("Ring 1", "Ring 2"))
    return AnswerView(answer=answer, **kw)


@pytest.fixture
def panel(qtbot, clock):
    p = AnswerPanel(clock=clock)
    qtbot.addWidget(p)
    p.show()
    return p


def texts(p):
    return (
        p.word_label.text() + p.certainty_label.text(),
        p.row_a_label.full_text(),
        p.row_b_label.full_text(),
    )


def numbers(p):
    return p.dps_cell.text(), p.ehp_cell.text(), p.slot_cell.text()


def places(p):
    """Where everything that stays put is."""
    widgets = [
        p.name_label,
        p.pin_button,
        p.close_button,
        p.bar,
        p.dps_cell,
        p.ehp_cell,
        p.slot_cell,
        p.row_a_label,
        p.row_b_label,
        p.stage_label,
        *p.save_buttons,
    ]
    footer = p.tag_label.geometry()  # right-aligned: its right end and row are its place
    return [QRect(w.geometry()) for w in widgets], (footer.right(), footer.y())


# -- the answers --------------------------------------------------------------------------------

BARS = {
    Outcome.BETTER: "▲ Better · Likely",
    Outcome.WORSE: "▼ Worse · Likely",
    Outcome.TRADE_OFF: "◆ Trade-off · Likely",
    Outcome.SAME: "= About the same · Likely",
    Outcome.NOT_YET: "⏳ Not yet · Likely",
    Outcome.CANT_TELL: "? Can't tell",
}


@pytest.mark.parametrize("outcome", Outcome)
def test_each_outcome_has_its_words_and_no_certainty_for_cant_tell(panel, outcome):
    panel.set_view(V(A(outcome), dps_pct=4.0, ehp_pct=4.0))
    assert texts(panel)[0] == BARS[outcome]
    assert panel.height() == 180 and panel.width() == 300


@pytest.mark.parametrize(
    "lead,bar", [(Lead.GUIDE_PICK, "★ Guide pick"), (Lead.GUIDE_KEEP, "★ Keep your guide pick")]
)
def test_a_guide_led_bar_is_stone_without_certainty_and_the_build_sits_below(panel, lead, bar):
    panel.set_view(V(A(Outcome.WORSE, lead=lead), dps_pct=5.0, ehp_pct=-16.0))
    word, _, row_b = texts(panel)
    assert word == bar
    assert row_b == "Build: ▼ Worse · Likely"
    assert BAD in panel.row_b_label.styleSheet()
    assert GUIDE_BAR[0] in panel.bar.styleSheet() and GOOD not in panel.bar.styleSheet()
    assert numbers(panel)[:2] == ("▲ +5% DPS", "▼ −16% EHP")


@pytest.mark.parametrize("certainty,word", [(SURE, "Sure"), (LIKELY, "Likely")])
def test_certainty_words(panel, certainty, word):
    panel.set_view(V(A(Outcome.WORSE, certainty=certainty)))
    assert texts(panel)[0] == f"▼ Worse · {word}"


@pytest.mark.parametrize("lead", Lead)
def test_pending_is_never_sure(panel, lead):
    answer = A(Outcome.WORSE, lead=lead, certainty=SURE)
    panel.set_view(V(answer, pending=True))
    said = " ".join(texts(panel))
    assert "Checking…" in said and "Sure" not in said and "Likely" not in said
    panel.set_view(V(replace(answer, checks_done=False)))  # checks not run: not Sure either
    assert "Sure" not in " ".join(texts(panel))


@pytest.mark.parametrize("lead", [Lead.BUILD, Lead.GUIDE_PICK])
def test_a_skill_that_falls_back_says_so_as_a_warning(panel, lead):
    back = F("falls_back", "Earthshatter", after=2, role="gate")
    panel.set_view(V(A(Outcome.WORSE, back, lead=lead), dps_pct=30.0, ehp_pct=0.0))
    assert "⚠ Earthshatter falls back to weapon set 2" in " ".join(texts(panel))


def test_loading_shows_no_numbers_and_the_guide_line_if_known(panel):
    panel.set_view(V(None, guide_matches=(3, 4)))
    assert texts(panel) == ("⋯ Checking", "", "★ Guide: matches 3 of 4")
    assert numbers(panel) == ("", "", "")
    assert panel.tag_label.text() == "Checking…"
    assert [b.isEnabled() for b in panel.save_buttons] == [True, True]


# -- the worked examples (spec §9) ----------------------------------------------------------------

STOPS = F("skill_stops", "Earthshatter", role="gate")
LIGHT = F("resist_below_need", "lightning", 75, 52, 75)
BELT = (F("resist_below_need", "fire", 75, 62, 75), F("resist_below_need", "cold", 75, 70, 75))
LEVEL = F("level", before=50, need=60, role="gate")
DEX = F("attribute", "dex", 0, 14, role="gate")
SHORT = (LEVEL, F("attribute", "dex", 0, 43, role="gate"), F("spirit", None, 0, 119, role="gate"))
NY, W, B = Outcome.NOT_YET, Outcome.WORSE, Outcome.BETTER
WORKED = {
    1: (V(A(W, slot="Weapon 1"), dps_pct=-25.9, ehp_pct=4.1),
        ("▼ Worse · Likely", "", ""), ("▼ −26% DPS", "▲ +4% EHP", "vs Weapon 1")),
    2: (V(A(B, *BELT, slot="Belt"), dps_pct=0.0, ehp_pct=15.1),
        ("▲ Better · Likely", "⚠ Fire 62 / 75% · Cold 70 / 75%", ""),
        ("0% DPS", "▲ +15% EHP", "vs Belt")),
    3: (V(A(NY, *SHORT, then=B), dps_pct=0.0, ehp_pct=13.6),
        ("⏳ Not yet · Likely", "Needs level 60 · 43 dex · 119 Spirit", "Then ▲ Better"),
        ("0% DPS", "▲ +14% EHP", "")),
    4: (V(A(B, slot="Ring 2"), dps_pct=22.1, ehp_pct=0.0),
        ("▲ Better · Likely", "", ""), ("▲ +22% DPS", "0% EHP", "vs Ring 2")),
    5: (V(A(W, STOPS, certainty=SURE), ehp_pct=3.0),
        ("▼ Worse · Sure", "⚠ Stops Earthshatter", ""), ("– DPS", "▲ +3% EHP", "")),
    6: (V(A(Outcome.TRADE_OFF), dps_pct=13.2, ehp_pct=-8.5),
        ("◆ Trade-off · Likely", "", ""), ("▲ +13% DPS", "▼ −9% EHP", "")),
    7: (V(A(W, LIGHT, guide="not_listed"), dps_pct=4.9, ehp_pct=-16.4, rarity="Unique"),
        ("▼ Worse · Likely", "⚠ Lightning 52 / 75%", "★ Guide: not listed"),
        ("▲ +5% DPS", "▼ −16% EHP", "")),
    8: (V(None, worn_slot="Weapon 1", save_slots=()),
        ("✓ You're wearing this", "", ""), ("", "", "in Weapon 1")),
    9: (V(A(NY, DEX, then=Outcome.TRADE_OFF), dps_pct=-31.2, ehp_pct=29.1),
        ("⏳ Not yet · Likely", "14 dex short", "Then ◆ Trade-off"),
        ("▼ −31% DPS", "▲ +29% EHP", "")),
    10: (V(A(W, lead=Lead.GUIDE_PICK, guide="now"), dps_pct=4.9, ehp_pct=-16.4),
         ("★ Guide pick", "", "Build: ▼ Worse · Likely"), ("▲ +5% DPS", "▼ −16% EHP", "")),
    11: (V(A(W, LIGHT, guide="later"), dps_pct=4.9, ehp_pct=-16.4, guide_stage="ACT 4"),
         ("▼ Worse · Likely", "⚠ Lightning 52 / 75%", "★ Guide: from Act 4, keep it"),
         ("▲ +5% DPS", "▼ −16% EHP", "")),
    12: (V(A(W, STOPS, lead=Lead.GUIDE_PICK, certainty=SURE, guide="now"), ehp_pct=3.0),
         ("★ Guide pick", "⚠ Stops Earthshatter", "Build: ▼ Worse · Sure"),
         ("– DPS", "▲ +3% EHP", "")),
    13: (V(A(NY, LEVEL, then=B, guide="now"), dps_pct=2.0, ehp_pct=2.0),
         ("⏳ Not yet · Likely", "Needs level 60", "★ Guide pick once you can use it"),
         ("▲ +2% DPS", "▲ +2% EHP", "")),
    14: (V(A(B, lead=Lead.GUIDE_KEEP, slot="Belt", replaces_guide="Midnight Braid"),
           dps_pct=0.0, ehp_pct=15.1),
         ("★ Keep your guide pick", "⚠ Replaces Midnight Braid", "Build: ▲ Better · Likely"),
         ("0% DPS", "▲ +15% EHP", "vs Belt")),
}  # fmt: skip


@pytest.mark.parametrize("case", WORKED)
def test_worked_examples(panel, case):
    view, rows, cells = WORKED[case]
    panel.set_view(view)
    assert texts(panel) == rows
    assert numbers(panel) == cells
    assert panel.height() == 180


# -- unknown, zero, rounding ----------------------------------------------------------------------


def test_missing_numbers_are_dashes_with_a_reason_never_zero(panel):
    panel.set_view(V(A(W, STOPS)))
    assert numbers(panel)[:2] == ("– DPS", "– EHP")
    assert panel.dps_cell.toolTip() == "Earthshatter has no number with this item"
    assert panel.ehp_cell.toolTip() == "Path of Building gave no EHP number"
    panel.set_view(V(A(B), dps_pct=0.2, ehp_pct=1200.0))
    assert numbers(panel)[:2] == ("0% DPS", "▲ >999% EHP")


@pytest.mark.parametrize("code", [*REFUSALS, "something_new"])
def test_cant_tell_says_one_fix_and_why(panel, code):
    subject = "Earthshatter" if code in ("no_dps", "grants", "unread") else None
    answer = A(Outcome.CANT_TELL, F(code, subject, role="refuse"))
    panel.set_view(V(answer, dps_pct=4.0, ehp_pct=4.0))  # any number here is not to be trusted
    bar, row_a, _ = texts(panel)
    assert bar == "? Can't tell"
    assert row_a and "{}" not in row_a
    fix = REFUSALS.get(code, ["Can't check this item"])[0].format(subject)
    if code in FIXES:  # the button says what to do, the row says why
        assert panel.go_button.text() == FIXES[code][0] and not panel.go_button.isHidden()
        assert row_a == panel.dps_cell.toolTip() and panel.dps_cell.isHidden()
    else:
        assert row_a == fix and panel.go_button.isHidden() and not panel.dps_cell.isHidden()
    assert numbers(panel)[:2] == ("– DPS", "– EHP")
    assert panel.dps_cell.toolTip() and "{}" not in panel.dps_cell.toolTip()
    assert panel.tag_label.text() == ""
    panel.set_view(V(replace(answer, lead=Lead.GUIDE_PICK)))
    assert texts(panel)[2] == f"Build: ? Can't tell · {fix}"
    assert panel.go_button.isHidden()  # the guide answered


def test_what_was_assumed_is_said_in_one_line_a_kind(panel):
    def note(subject, n=1):
        return Finding("assumed", "note", subject, after=n)

    found = (note("passives", 14), note("attributes", 22), note("gems"), note("unplaced"))
    guessed, left = "Guessed: gems, 14 passives, 22 attribute picks", "Left out: 1 passive, jewels"
    a = A(B, *found, note("jewels"))
    panel.set_view(V(a, dps_pct=4.0, ehp_pct=4.0))
    assert panel.row_a_label.full_text() == guessed
    assert panel.row_a_label.text() == guessed  # it fits
    assert panel.certainty_label.toolTip() == f"{guessed}\n{left}"
    panel.pin_button.click()
    assert [t for t in panel.shown_detail() if "Guessed" in t or "Left" in t] == [left]
    assert [t for t in notes_of(V(a)) if t] == [guessed, left]
    old = A(B, Finding("assumed", "note", "passives"), Finding("assumed", "note", "luck"))
    assert notes_of(V(old)) == ["Guessed: passives"]  # stored before there was a number
    assert [line.text for line in detail_lines(V(old), set(), False)] == ["Guessed: passives"]


def test_the_fix_button_says_where_to_go(panel, clock, qtbot):
    asked = []
    panel.go_requested.connect(asked.append)
    no_engine = A(Outcome.CANT_TELL, F("no_engine", role="refuse"))
    panel.set_view(V(no_engine))
    clock.now += 1000
    panel.go_button.click()
    assert asked == ["engine"]
    panel.set_view(V(no_engine, name="Other Loop"))  # it changed under the pointer
    panel.go_button.click()
    assert asked == ["engine"]
    panel.set_view(V(no_engine, outdated=True))
    assert panel.go_button.isHidden()
    panel.set_view(V(A(B), dps_pct=4.0, ehp_pct=4.0))
    assert panel.go_button.isHidden() and not panel.dps_cell.isHidden()


def test_a_missing_hand_of_another_set_is_copied_by_itself():
    def leads(slot):
        f = Finding("not_copied", "refuse", slot, after=1)
        return fix_of(V(A(Outcome.CANT_TELL, f)))

    assert leads("Helmet") == leads("Weapon 2") == ("Copy your gear", "setup")
    assert leads("Weapon 2 Swap") == ("Copy your gear", "capture:Weapon 2 Swap")


def test_every_fix_is_for_a_refusal_and_its_reason_fits():
    assert set(FIXES) <= set(REFUSALS)
    fm = QFontMetrics(font(Role.STATUS))
    for code in FIXES:
        if "{}" not in REFUSALS[code][1]:
            assert fm.horizontalAdvance(REFUSALS[code][1]) <= ROOM, code


def test_absent_engine_data_is_left_out(panel):
    bare = V(A(B, guide="later"), set_by_hand=None, guide_matches=None, main_skill=None)
    panel.set_view(bare)
    assert panel.stage_label.text() == "Act 3"
    assert panel.row_b_label.full_text() == "★ Guide: for later, keep it"
    assert panel.tag_label.text() == "PoB"
    panel.set_view(V(A(B, F("condition", "KilledRecently"))))  # PoB's own name for it
    assert texts(panel)[1] == "Only counts if killed recently"


@pytest.mark.parametrize(
    ("names", "row_a", "detail"),
    [
        (("Chilled", "LowLife"), "Only counts on low life or if chilled", []),
        (
            ("Frozen", "Chilled", "Shocked"),
            "Some mods don't always count",
            ["Only counts if frozen, chilled or shocked"],
        ),
    ],
)
def test_many_conditions_take_one_line(panel, names, row_a, detail):
    """And the worn item's are told apart from the new one's."""
    view = V(A(B, *(F("condition", n) for n in names)))
    panel.set_view(view)
    panel.pin_button.setChecked(True)
    assert texts(panel)[1] == row_a
    assert [t for t in panel.shown_detail() if t.startswith("Only")] == detail
    assert sum(t.startswith("Only counts") for t in notes_of(view)) == 1
    panel.set_view(V(A(B, F("worn_condition", "LowLife"))))
    assert texts(panel)[1] == "Yours only counts on low life"


def test_every_refusal_of_the_engine_has_words_that_fit():
    assert set(REFUSALS) == set(explain.REFUSALS)
    fm = QFontMetrics(font(Role.STATUS))
    for code, (fix, _) in REFUSALS.items():
        if "{}" not in fix:  # a skill's name can be any length: those are cut with a tooltip
            assert fm.horizontalAdvance(f"Build: ? Can't tell · {fix}") <= ROOM, code


@pytest.mark.parametrize(
    "finding, words",
    [
        (F("attribute_at_least", "dex", 0, 43, role="gate"), "43+ dex short"),
        (F("attribute_check", "str"), "Check your str"),
        (F("comes_off", "Weapon 2"), "Weapon 2 comes off"),
        (F("condition_better", "LowLife"), "Better on low life"),
        (F("condition_worse", "Enemy:Chilled"), "Worse if enemy chilled"),
        (F("runes_same", "runes_quality"), "Same with the same runes and quality"),
        (F("ignored", "Weapon 2"), "Not counted: your saved Weapon 2"),
        (F("other_character", "Vesper"), "Compared for Vesper"),
        (F("old_tree"), "On the old 0.5 tree"),
        (F("grants_lost", "Raise Shield"), "Loses Raise Shield"),
    ],
)
def test_words_for_what_the_engine_reports(panel, finding, words):
    panel.set_view(V(A(W, finding)))
    assert texts(panel)[1] == words
    assert explain.sentence(finding)  # the CLI has a sentence for it too


def test_a_guide_led_card_warns_of_everything_that_could_stop_the_player(panel):
    found = [
        F("comes_off", "Weapon 2"),
        F("grants_lost", "Raise Shield"),
        F("attribute", "dex", 5, 5),
        F("other_character", "Vesper"),
        F("mana", "mana", 5, 3),
        *(F("unchecked", s) for s in ("attributes", "sockets", "stage")),
    ]
    panel.set_view(V(A(B, *found, lead=Lead.GUIDE_PICK, guide="now")))
    shown = texts(panel)[1].split(" · ")[:-1] + panel.shown_detail()
    assert shown == [
        "⚠ Compared for Vesper",
        "⚠ 5 dex short",
        "⚠ Loses Raise Shield",
        "⚠ Weapon 2 comes off",
        "⚠ Not checked: attributes, stage",
    ]


def test_notes_for_loot_leave_nothing_out():
    found = (STOPS, F("weighed", role="weighed"), LIGHT, F("unchecked", "sockets"))
    assert notes_of(V(A(W, *found, guide="later"), guide_stage="ACT 4")) == [
        "★ Guide: from Act 4, keep it",
        "Stops Earthshatter",
        "Lightning 52 / 75%",
        "Not checked: sockets",
    ]


def test_runes_note_does_not_claim_an_answer_the_engine_has_not_worked_out(panel):
    panel.set_view(V(A(B, F("runes", "empty_sockets"))))
    assert texts(panel)[1] == "Empty rune sockets"


# -- warnings and detail --------------------------------------------------------------------------

FOUR = A(
    W,
    STOPS,
    LIGHT,
    F("unread", "Grants a very long effect that Path of Building cannot read at all"),
    F("unchecked", "attributes"),
    F("unchecked", "spirit"),
    F("corrupted"),
    lead=Lead.GUIDE_PICK,
    guide="now",
)


def fully_shown(label):
    fm = QFontMetrics(label.font())
    need = fm.boundingRect(QRect(0, 0, label.width(), 10_000), 0x1000, label.text())
    return need.height() <= label.height() and need.width() <= label.width()


def test_four_warnings_open_the_detail_without_pin(panel):
    opened = []
    panel.detail_changed.connect(opened.append)
    panel.set_view(V(FOUR, ehp_pct=3.0))
    assert not panel.pinned and opened == [True] and panel.height() > 180
    assert texts(panel)[1] == "⚠ Stops Earthshatter · +3 below"
    assert fully_shown(panel.row_a_label) and panel.row_a_label.text() == texts(panel)[1]
    assert "Warning: Lightning 52 / 75%" in panel.accessibleDescription()
    assert panel.shown_detail() == [
        "⚠ Lightning 52 / 75%",
        "⚠ PoB doesn't count: Grants a very long effect that Path of Building cannot read at all",
        "⚠ Not checked: attributes, Spirit",
    ]
    for label in panel.detail_labels:
        assert fully_shown(label) and label.geometry().bottom() < panel.height()
        assert WARN in label.styleSheet()
    at = [QRect(x.geometry()) for x in panel.detail_labels]
    panel.pin_button.setChecked(True)  # more lines, the warnings stay where they were
    assert [x.geometry() for x in panel.detail_labels[:3]] == at
    assert panel.shown_detail()[-1] == "Can't be improved"


def test_warnings_are_never_dropped_even_past_six_lines(panel):
    unread = [F("unread", f"line {i}") for i in range(8)]
    panel.set_view(V(A(W, *unread, F("corrupted"), lead=Lead.GUIDE_PICK)))
    assert panel.shown_detail() == []  # one "a line" warning fits the row
    panel.pin_button.setChecked(True)
    assert panel.shown_detail()[-1] == "+4 more in Loot"
    panel.pin_button.setChecked(False)
    panel.set_view(V(A(W, STOPS, LIGHT, *unread, lead=Lead.GUIDE_PICK), item_key="other"))
    assert texts(panel)[1] == "⚠ Stops Earthshatter · +9 below"
    assert len(panel.shown_detail()) == 9


def test_pinned_detail_is_at_most_six_lines(panel):
    many = [F("side_loss", k, 2, 1) for k in ("mana", "leech", "es_recharge", "stun_threshold")]
    view = V(
        A(B, F("close_call"), *many, F("corrupted"), F("calibration"), slot="Ring 2", move_pct=5.0),
        compared_to="Eagle Loop (Rare)",
        life=178,
        es=-20,
    )
    panel.set_view(view)
    assert panel.height() == 180
    panel.pin_button.setChecked(True)
    assert panel.shown_detail() == [
        "vs your Ring 2: Eagle Loop (Rare)",
        "Move speed +5%",
        "+178 life",
        "−20 ES",
        "Less mana",
        "+5 more in Loot",
    ]
    assert panel.height() == 315
    assert panel.slot_cell.toolTip() == "Compared with your Ring 2: Eagle Loop (Rare)"
    panel.pin_button.setChecked(False)
    assert panel.height() == 180 and panel.shown_detail() == []


def test_then_goes_to_the_detail_and_bar_tooltip_when_the_guide_takes_row_b(panel):
    panel.set_view(V(A(NY, LEVEL, then=B, guide="now"), dps_pct=2.0, ehp_pct=2.0))
    assert panel.bar.toolTip() == "Then ▲ Better"
    panel.pin_button.setChecked(True)
    assert panel.shown_detail()[0] == "Then ▲ Better"


# -- nothing moves --------------------------------------------------------------------------------


@pytest.mark.parametrize("lead", Lead)
def test_no_row_moves_from_loading_to_pending_to_checked_to_pinned(panel, lead):
    answer = A(W, LIGHT, lead=lead, slot="Ring 2", certainty=SURE)
    panel.set_view(V(None))
    seen = [places(panel)]
    panel.set_view(V(answer, pending=True, dps_pct=4.0, ehp_pct=-9.0))
    seen.append(places(panel))
    panel.set_view(V(answer, dps_pct=4.0, ehp_pct=-9.0))
    seen.append(places(panel))
    panel.pin_button.setChecked(True)
    seen.append(places(panel))
    panel.pin_button.setChecked(False)
    seen.append(places(panel))
    # the tag changes width with its words, not its right end or its row
    assert all(s == seen[0] for s in seen)


def test_a_line_on_screen_keeps_its_place_when_the_checked_answer_arrives(panel):
    panel.pin_button.setChecked(True)
    panel.set_view(V(A(B, F("close_call"), F("corrupted")), pending=True))
    panel.set_view(V(A(B, F("close_call"), F("calibration"), F("corrupted"))))
    assert panel.shown_detail() == ["Can't be improved", "PoB and the game disagree"]


class Paints(QObject):
    def __init__(self, widgets):
        super().__init__()
        self.hit = set()
        for name, w in widgets.items():
            w.setObjectName(w.objectName() or name)
            w.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:
            self.hit.add(obj)
        return False


def test_only_what_changed_is_repainted(panel, qapp):
    answer = A(B, slot="Ring 2")
    panel.set_view(V(answer, pending=True, dps_pct=4.0, ehp_pct=4.0))
    qapp.processEvents()
    still = [
        panel.name_label,
        panel.word_label,
        panel.dps_cell,
        panel.ehp_cell,
        panel.slot_cell,
        panel.row_a_label,
        panel.stage_label,
        panel.tag_label,
        *panel.save_buttons,
    ]
    watched = [*still, panel.certainty_label]
    paints = Paints({f"w{i}": w for i, w in enumerate(watched)})
    panel.set_view(V(answer, dps_pct=4.0, ehp_pct=4.0))
    qapp.processEvents()
    assert paints.hit == {panel.certainty_label}


# -- save buttons ---------------------------------------------------------------------------------


def test_opening_focuses_no_button_and_tab_still_does(panel, qtbot):
    panel.set_view(V(A(B)))
    for _ in range(2):  # first open, then reopened after Tab had moved the focus
        assert panel.focusWidget() is panel
        qtbot.keyClick(panel.focusWidget(), Qt.Key.Key_Tab)
        assert panel.focusWidget() is panel.save_buttons[0]
        panel.hide()
        panel.show()


def test_save_guard(panel, clock):
    equipped, pins, closes = [], [], []
    panel.equip_requested.connect(equipped.append)
    panel.pin_toggled.connect(pins.append)
    panel.close_requested.connect(lambda: closes.append(1))

    def click():
        panel.save_buttons[0].click()
        got = len(equipped)
        equipped.clear()
        return got == 1

    first = V(A(B), item_key="a")
    panel.set_view(first)
    assert click()  # a first card is clickable at once
    panel.set_view(replace(first, pending=True))  # same item, same layout
    assert click()
    panel.set_view(replace(first, item_key="b"))  # same name, another item
    assert not click()
    panel.close_button.click()
    panel.pin_button.click()
    assert closes == [1] and pins == [True]  # these answer at once
    clock.now += 499
    assert not click()
    clock.now += 1
    assert click()
    panel.pin_button.click()  # layout
    assert not click()
    clock.now += 500
    panel.guard_clicks()  # the host clamped it to the screen
    assert not click()
    clock.now += 500
    panel.set_view(replace(first, item_key="b", save_slots=("Ring 1",)))  # other buttons
    assert not click()
    panel.hide()
    panel.set_view(first)  # reopened
    panel.show()
    assert click()


def test_save_row_wording_and_tab_order(panel):
    replaced = []
    panel.replace_requested.connect(replaced.append)
    panel.set_view(V(A(B), save_slots=("Ring 1",)))
    assert [b.text() for b in panel.save_buttons] == ["I'm wearing this"]
    panel.set_view(V(A(B)))
    assert [b.text() for b in panel.save_buttons] == ["Ring 1", "Ring 2"]
    assert panel.save_buttons[0].accessibleName() == "Wearing it in Ring 1"
    w, tabbed = panel.save_buttons[0], []
    while len(tabbed) < 4:
        if w.focusPolicy() != Qt.FocusPolicy.NoFocus:
            tabbed.append(w)
        w = w.nextInFocusChain()
    assert tabbed == [*panel.save_buttons, panel.pin_button, panel.close_button]
    changed = V(None, worn_slot="Ring 2", replace_slot="Ring 2", save_slots=())
    panel.hide()
    panel.set_view(changed)
    panel.show()
    assert texts(panel)[:2] == ("? Changed worn item", "Update your saved Ring 2?")
    panel.save_buttons[0].click()
    assert replaced == ["Ring 2"]
    for b in panel.save_buttons:
        assert b.height() == 24 and b.y() == 130


@pytest.mark.parametrize(
    "flag,bar,why",
    [
        ("outdated", "? Not checked", "Your build changed"),
        ("not_saved", "? Not saved", "This was for another build"),
    ],
)
def test_expired_cards_keep_their_buttons_disabled_in_place(panel, flag, bar, why):
    view = V(A(B, slot="Ring 2"), dps_pct=4.0, ehp_pct=4.0)
    panel.set_view(view)
    before = [b.geometry() for b in panel.save_buttons]
    panel.set_view(replace(view, **{flag: True}))
    assert texts(panel) == (bar, why, "Copy the item again")
    assert [b.geometry() for b in panel.save_buttons] == before
    assert all(not b.isEnabled() for b in panel.save_buttons)
    assert panel.save_buttons[0].toolTip() == "Copy the item again"
    assert panel.height() == 180
    dps = "– DPS" if flag == "outdated" else "▲ +4% DPS"
    assert numbers(panel)[0] == dps


# -- long text, fit, contrast, reading aloud ------------------------------------------------------


def test_long_names_are_cut_with_the_full_text_to_hand(panel):
    long = "Dread Whisper of the Unending Sorrows II"
    skill, stage = "Earthshatter of the Colossal Ancestors", "Act 4 interlude: the long way home"
    view = V(A(B), name=long, stage=stage, main_skill=skill, set_by_hand=True)
    panel.set_view(view)
    assert panel.name_label.text().endswith("…") and panel.name_label.toolTip() == long
    assert panel.stage_label.text().startswith("Set by you · ")
    assert panel.stage_label.text().endswith("…")
    assert panel.stage_label.toolTip() == f"Set by you · {stage}"
    assert panel.tag_label.text().endswith("…") and "PoB" not in panel.tag_label.text()
    assert skill in panel.tag_label.toolTip()
    assert panel.stage_label.geometry().right() < panel.tag_label.x()
    assert panel.tag_label.geometry().right() <= 286
    assert panel.pin_button.geometry() == QRect(204, 3, 56, 24)
    assert panel.name_label.geometry().right() < panel.pin_button.x()
    guide = V(A(W, replaces_guide="The Very Long Name Of A Unique Belt Indeed"))
    panel.set_view(guide)
    row = panel.row_b_label
    assert row.text().endswith("…") and row.toolTip() == row.full_text()


def test_spoken_description(panel):
    panel.set_view(V(A(W, STOPS, slot="Ring 2"), ehp_pct=3.0))
    assert panel.accessibleDescription() == (
        "Eagle Loop. Rare. Worse. Likely. vs Ring 2. DPS unknown. +3% EHP. "
        "Warning: Stops Earthshatter. Act 3. Earthshatter."
    )


def test_footer_text_contrast():
    def light(hex_):
        def channel(i):
            c = int(hex_[i : i + 2], 16) / 255
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)

    assert (light(BONE_3) + 0.05) / (light(BLOCK_HI) + 0.05) >= 4.5


SLOTS = (
    "Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1",
    "Ring 2", "Belt",
)  # fmt: skip
ROWS = (
    "Needs level 60 · 43 dex · 119 Spirit", "Needs level 78 · not for a while",
    "⚠ Fire 62 / 75% · Cold 62 / 75%", "Better at the same quality", "PoB and the game disagree",
    "Your gear is from level 42", "★ Guide pick once you can use it",
    "★ Guide: from Act 4, keep it", "★ Guide: replaced after Act 2", "PoB doesn't count a line",
    "Build: ? Can't tell · Needs a one-hander", "PoB too slow, copy it again",
    "In your other weapon set", "This was for another build",
    "Update your saved Body Armour?",
)  # fmt: skip


@pytest.mark.parametrize("text", ROWS)
def test_fixed_row_strings_fit(text):
    assert QFontMetrics(font(Role.STATUS)).horizontalAdvance(text) <= 272


def test_bar_numbers_slots_and_save_row_fit(panel):
    for view in (
        V(A(Outcome.SAME), pending=True),
        V(A(W, lead=Lead.GUIDE_KEEP)),
    ):
        panel.set_view(view)
        need = panel.certainty_label.sizeHint().width() if panel.certainty_label.text() else 0
        assert panel.word_label.geometry().right() + need <= 284
    for pct in (-100.0, 1500.0):
        panel.set_view(V(A(W), dps_pct=pct, ehp_pct=pct))
        assert panel.dps_cell.needed() <= panel.dps_cell.width()
    for slot in SLOTS:
        panel.set_view(V(A(B, slot=slot), worn_slot=None))
        assert panel.slot_cell.needed() <= panel.slot_cell.width(), slot
        short = "Body" if slot == "Body Armour" else slot
        assert panel.slot_cell.text() == f"vs {short}"
        assert f"vs {slot}" in panel.accessibleDescription()
        panel.set_view(V(None, worn_slot=slot, save_slots=()))
        assert panel.slot_cell.needed() <= panel.slot_cell.width(), slot
    for worn in ("Ring 1", "Weapon 1", "Weapon 2"):
        both = ("Weapon 1", "Weapon 2") if "Weapon" in worn else ("Ring 1", "Ring 2")
        panel.set_view(V(None, worn_slot=worn, replace_slot=worn, save_slots=both))
        assert [b.text() for b in panel.save_buttons] == ["Replace", *(set(both) - {worn})]
        assert panel.save_buttons[-1].geometry().right() <= 286


PROBE = """
import json, sys
from PySide6.QtWidgets import QApplication
app = QApplication([])
from poecoach.core.models import Answer, Finding, Lead, Outcome
from poecoach.ui.answerview import AnswerPanel, AnswerView
from poecoach.ui.theme import Role, font, load_fonts
load_fonts(); app.setFont(font(Role.BODY))
p = AnswerPanel(); p.show()
answer = Answer(Outcome.SAME, slot="Body Armour", findings=(Finding("close_call", "note"),))
p.set_view(AnswerView("Eagle Loop", "Rare", answer, dps_pct=-100.0, ehp_pct=1500.0,
    stage="Act 3", main_skill="Earthshatter", pending=True, save_slots=("Ring 1", "Ring 2")))
app.processEvents()
print(json.dumps({
    "scale": p.devicePixelRatioF(), "size": [p.width(), p.height()],
    "image": [p.grab().width(), p.grab().height()],
    "bar": p.word_label.width() + p.certainty_label.sizeHint().width() <= 272,
    "cells": p.dps_cell.needed() <= 96 and p.ehp_cell.needed() <= 96,
    "save": [b.height() for b in p.save_buttons],
}))
"""


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5"])
def test_size_and_fit_at_each_scale(scale):
    src = str(Path(__file__).parents[2] / "src")
    env = {**os.environ, "QT_SCALE_FACTOR": scale, "QT_QPA_PLATFORM": "offscreen"}
    env["PYTHONPATH"] = src
    out = subprocess.run(
        [sys.executable, "-c", PROBE], env=env, capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr[-2000:]
    got = json.loads(out.stdout.strip().splitlines()[-1])
    assert got["scale"] == float(scale)
    assert got["size"] == [300, 180]
    assert got["image"] == [round(300 * float(scale)), round(180 * float(scale))]
    assert got["bar"] and got["cells"] and got["save"] == [24, 24]


MARKS_PROBE = """
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
app = QApplication([])
from poecoach.core.models import Answer, Certainty, Outcome
from poecoach.ui.answerview import SHAPES, AnswerPanel, AnswerView
from poecoach.ui.theme import PIT, WARN, load_fonts
load_fonts()
p = AnswerPanel(); p.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen); p.show()
p.set_view(AnswerView("Ring", answer=Answer(Outcome.NOT_YET, certainty=Certainty.LIKELY)))
app.processEvents()
label, image = p.word_label, p.grab().toImage()
at = label.mapTo(p, label.rect().topLeft())
wide = label.fontMetrics().horizontalAdvance(label.text()[0])
px = [image.pixelColor(at.x() + x, at.y() + y).name()
      for x in range(wide) for y in range(label.height())]
print(json.dumps({"mark": label.text()[0], "ink": PIT, "fill": WARN, "px": px}))
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own fonts have the colour emoji")
def test_a_mark_is_one_colour_on_windows_fonts():
    env = {**os.environ, "QT_QPA_PLATFORM": "windows", "QT_SCALE_FACTOR": "1"}
    env["PYTHONPATH"] = str(Path(__file__).parents[2] / "src")
    out = subprocess.run(
        [sys.executable, "-c", MARKS_PROBE], env=env, capture_output=True, text=True, timeout=60
    )
    assert out.returncode == 0, out.stderr[-2000:]
    got = json.loads(out.stdout.strip().splitlines()[-1])
    rgb = lambda c: [int(c[i : i + 2], 16) for i in (1, 3, 5)]  # noqa: E731
    ink, fill = rgb(got["ink"]), rgb(got["fill"])
    assert got["mark"] == "⏳" and got["ink"].lower() in got["px"]
    for c in set(got["px"]):  # every pixel is a blend of the two: nothing from another font
        t = (rgb(c)[0] - fill[0]) / (ink[0] - fill[0])
        assert all(abs(fill[i] + t * (ink[i] - fill[i]) - rgb(c)[i]) <= 3 for i in range(3)), c
