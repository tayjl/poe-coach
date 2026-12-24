"""The short questions in town, gems called done and rewards of a zone (easier-plan.md, S6)."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from test_main_skill_services import AUTO, JANE, RIVAL, Engine, _open, env  # noqa: F401

from poecoach.calc.compare import SlotDelta
from poecoach.core.models import (
    Answer,
    CardHistoryRow,
    Certainty,
    GuideTarget,
    Lead,
    Method,
    Outcome,
    SlotView,
    StageView,
    Verdict,
    VerdictKind,
)
from poecoach.core.playing import Playing
from poecoach.core.questions import rewards_here, stage_question, worn_question
from poecoach.core.services import PairError, Services
from poecoach.guide.quests import quests
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import read_skills

STAMP = "2026/01/01 09:00:00 1000 3ef23181"
NOW = datetime(2026, 1, 2, 12, tzinfo=UTC)
BETTER = Answer(Outcome.BETTER, certainty=Certainty.SURE, slot="Ring 2")
GUIDE = {
    "name": "ACT 1 - Test",
    "author": "T",
    "skills": [
        {
            "id": "Metadata/Items/Gems/SkillGemEssenceDrain",
            "support_skills": [{"id": "Metadata/Items/Gems/SupportGemConcentratedEffect"}],
        },
        {"id": "Metadata/Items/Gems/SkillGemContagion"},
    ],
    "inventory_slots": [{"inventory_id": "Ring1", "unique_name": "Blackheart"}],
}


def _item(n):
    from test_setup import _item as read

    return read(n)


RING, OTHER = _item("01"), _item("02")


# -- which question ------------------------------------------------------------------------------


def _card(n=1, text=RING, answer=BETTER, ago=1, name="Kraken Loop", rarity="Rare"):
    at = (NOW - timedelta(hours=ago)).isoformat()
    verdict = Verdict(VerdictKind.UPGRADE, Method.POB, answer=answer)
    return CardHistoryRow(
        n, at, name, VerdictKind.UPGRADE, Method.POB, text, rarity, verdict=verdict
    )


def _worn(slot="Ring 2", text=OTHER, hours=5, **kw):
    kw = {"name": "Old Ring", "rarity": "Rare"} | kw
    at = (NOW - timedelta(hours=hours)).isoformat()
    return SlotView(slot, slot, item_text=text, at=at, source="captured", **kw)


def _worn_q(*cards, worn=None, asked=None):
    return worn_question(cards, (_worn(),) if worn is None else worn, asked or {}, NOW)


def test_a_better_item_that_is_not_worn_is_asked_about():
    q = _worn_q(_card())
    assert (q.kind, q.name, q.key, q.mark, q.old, q.text) == (
        *("worn", "Kraken Loop", "Ring 2", 1),
        *("Old Ring", RING),
    )
    assert _worn_q(_card(), worn=()).old is None


@pytest.mark.parametrize(
    "answer",
    [
        None,  # PoB was still checking
        Answer(Outcome.WORSE, certainty=Certainty.SURE, slot="Ring 2"),
        Answer(Outcome.NOT_YET, certainty=Certainty.SURE, slot="Ring 2", then=Outcome.BETTER),
        Answer(Outcome.BETTER, lead=Lead.GUIDE_KEEP, certainty=Certainty.SURE, slot="Ring 2"),
        Answer(Outcome.WORSE, lead=Lead.GUIDE_PICK, certainty=None, slot="Ring 2", guide="later"),
        Answer(Outcome.BETTER, certainty=Certainty.SURE),  # no slot
    ],
)
def test_no_other_answer_leads_to_it(answer):
    assert _worn_q(_card(answer=answer)) is None


def test_what_the_guide_wants_now_is_asked_about_whatever_its_numbers():
    pick = Answer(Outcome.WORSE, lead=Lead.GUIDE_PICK, slot="Ring 2", guide="now")
    assert _worn_q(_card(answer=pick)) is not None


def test_worn_old_and_answered_items_are_not_asked_about():
    assert _worn_q(_card(), worn=(_worn("Ring 1", RING),)) is None  # it is on
    assert _worn_q(_card(), worn=(_worn(hours=0.5),)) is None  # judged against the one before
    assert _worn_q(_card(ago=25)) is None
    assert _worn_q(_card(7), asked={"Ring 2": 7}) is None
    # a no to the newer one also ends the older one for that slot, not for another
    assert _worn_q(_card(7), _card(6, OTHER), worn=(), asked={"Ring 2": 7}) is None
    assert _worn_q(_card(7), asked={"Ring 1": 7}) is not None


def _stage(label, *uniques):
    targets = tuple(GuideTarget(f"Slot {n}", "x", unique_name=n) for n in uniques)
    return StageView(0, label, 65, 100, targets=targets)


EARLY = _stage("Early Endgame", "Shared")
LATE = _stage("Endgame", "Shared", "A", "B", "C", "D")


def _have(*names):
    return tuple(_worn(f"Slot {n}", name=n, rarity="Unique") for n in names)


def test_the_next_stage_is_offered_at_half_of_what_it_adds():
    assert stage_question(EARLY, LATE, _have("Shared", "A"), (), {}) is None
    q = stage_question(EARLY, LATE, _have("Shared", "A", "B"), (), {})
    assert (q.kind, q.name, q.mark, q.total) == ("stage", "Endgame", 3, 5)
    # copied counts too, a rare of that name doesn't
    assert stage_question(EARLY, LATE, _have("A"), (_card(name="b", rarity="Unique"),), {})
    assert stage_question(EARLY, LATE, _have("A"), (_card(name="B"),), {}) is None


def test_after_not_yet_the_stage_waits_for_one_more():
    asked = {"Endgame": 3}
    assert stage_question(EARLY, LATE, _have("Shared", "A", "B"), (), asked) is None
    assert stage_question(EARLY, LATE, _have("Shared", "A", "B", "C"), (), asked).mark == 4


def test_a_stage_that_adds_no_unique_is_not_offered():
    assert stage_question(EARLY, _stage("Late", "Shared"), _have("Shared"), (), {}) is None
    assert stage_question(EARLY, None, _have("Shared"), (), {}) is None


# -- where the player is -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("area", "kind", "town"),
    [
        ("G1_town", "campaign", True),
        ("G_Endgame_Town", None, True),
        ("HideoutShoreline", "hideout", True),
        ("G1_4", "campaign", False),
        ("MapSteppe", "endgame", False),
    ],
)
def test_towns_and_hideouts(area, kind, town):
    p = Playing()
    assert not p.in_town
    p.feed("zone", {"area_id": area, "zone_name": "x", "act": 1, "kind": kind})
    assert p.in_town is town  # before the log has named anyone, too
    p.feed("log_opened", {})
    assert not p.in_town


@pytest.mark.parametrize(
    ("name", "act", "who"),
    [
        ("Clearfell", 1, ["Beira"]),
        ("The Azak Bog", 3, ["Ignagduk"]),  # PoB: "Azak Bog"
        ("Halls of the Dead", 4, ["Tawhoa's Test", "Tasalio's Test", "Ngamahu's Test"]),
        ("Clearfell", 2, []),
        ("The Riverbank", 1, []),
    ],
)
def test_the_rewards_of_a_zone(name, act, who):
    place = {"zone_name": name, "act": act, "kind": "campaign"}
    assert [r.who for r in rewards_here(place, quests(), ())] == who
    assert not rewards_here(place, quests(), {q.key for q in quests()})


def test_a_pick_is_called_one_and_has_no_line_breaks():
    place = {"zone_name": "Valley of the Titans", "act": 2, "kind": "campaign"}
    (reward,) = rewards_here(place, quests(), ())
    assert reward.choices == 2 and " or " in reward.text and not {"\n", "\t"} & set(reward.text)


# -- on the services -----------------------------------------------------------------------------


@pytest.fixture
def svc(env):  # noqa: F811
    s = _open(env, Engine(AUTO))
    s.paste_pob_code(encode_pob_code(JANE))
    (env["buildplanner"] / "ACT 1 - Test.build").write_text(json.dumps(GUIDE), encoding="utf-8")
    s.tick()
    guide = next(g for g in s.known_guides() if g.stages == 1)
    s.set_pair_guide(s.pair_state().pair.id, guide.choice)
    s._log = env["client_log"]
    _say(s, ": TestLich (Witch) is now level 70")
    yield s
    s.close()


def _say(s, line, kind="INFO"):
    with s._log.open("a", encoding="utf-8") as f:
        f.write(f"{STAMP} [{kind} Client 111] {line}\n")
    s.tick()


def _go(s, area, name):
    _say(s, f'Generating level 12 area "{area}" with seed 1', "DEBUG")
    _say(s, f"[SCENE] Set Source [{name}]")
    s.refresh_page_data()
    return s.page_data().panel


def _town(s):
    return _go(s, "G1_town", "Clearfell Encampment")


def _check(s, text=RING):
    return s.check_item(text, s.evaluate_item_text(text))


def test_did_you_put_it_on_is_asked_in_town_only(svc):
    card = _check(svc)
    assert card.verdict.answer.outcome is Outcome.BETTER
    assert _go(svc, "G1_4", "The Grelwood").ask is None
    ask = _town(svc).ask
    assert (ask.kind, ask.text) == ("worn", RING)
    svc.set_setting("questions.enabled", False)
    svc.refresh_page_data()
    assert svc.page_data().panel.ask is None


def test_yes_puts_it_on_and_no_is_the_last_word(svc):
    _check(svc)
    ask = _town(svc).ask
    basis = svc.verdict_basis
    svc.answer_question(ask, yes=False)
    assert svc.tick() and svc.verdict_basis == basis
    svc.refresh_page_data()
    assert svc.page_data().panel.ask is None and svc.worn_match(RING).kind == "new"
    svc.set_setting("questions.asked", {})
    svc.answer_question(ask, yes=True)
    assert svc.worn_match(RING).slot == ask.key and svc.verdict_basis != basis
    svc.refresh_page_data()
    assert svc.page_data().panel.ask is None


def test_an_answer_for_another_pair_writes_nothing(svc):
    _check(svc)
    ask = _town(svc).ask
    svc.create_pair("Other", activate=True)
    with pytest.raises(PairError) as e:
        svc.answer_question(ask, yes=True)
    assert e.value.code == "stale_card" and svc.worn_match(RING).kind == "new"
    assert not svc.get_setting("questions.asked")


def test_nothing_is_asked_about_another_character(svc):
    _check(svc)
    svc.create_pair("Other", activate=True)
    svc.activate_pair(next(p.id for p in svc.list_pairs() if p.character == "TestLich"))
    assert _town(svc).ask is not None
    svc._playing.feed("own_chat", {"character": "Other"})
    svc.refresh_page_data()
    assert svc.page_data().panel.ask is None


def test_a_reward_shows_in_its_zone_until_the_player_has_it(svc):
    (beira,) = _go(svc, "G1_2", "Clearfell").rewards
    assert beira.text == "+10% to Cold Resistance"
    svc.got_reward(beira.key, svc.pair_gen)
    assert next(q for q in svc.quest_rewards() if q.key == beira.key).source == "user"
    assert svc.tick()
    svc.refresh_page_data()
    assert svc.page_data().panel.rewards == ()
    (crowbell,) = _go(svc, "G1_11", "Hunting Grounds").rewards  # points: nothing PoB takes
    svc.got_reward(crowbell.key)
    assert _go(svc, "G1_11", "Hunting Grounds").rewards == ()
    assert _town(svc).rewards == ()
    _say(svc, ": TestLich (Witch) is now level 1")  # made again: nothing is had yet
    assert _go(svc, "G1_11", "Hunting Grounds").rewards == (crowbell,)


# -- gems called done ----------------------------------------------------------------------------


def _steps(s):
    s.refresh_page_data()
    return [st for st in s.page_data().panel.steps if st.view == "skills"]


def _groups(s):
    return [[g.name for g in k.gems] for k in read_skills(s.current_build_xml())]


def test_done_puts_the_gem_in_the_pob_build_and_undo_takes_it_out(svc):
    basis = svc.verdict_basis
    main = svc.refresh_build_stats() and svc._stored_main()
    (step,) = _steps(svc)
    assert step.change is not None
    groups = _groups(svc)
    svc.gem_done(step.change, svc.pair_gen)
    after = _groups(svc)
    assert sum(map(len, after)) == sum(map(len, groups)) + 1 and step.name in sum(after, [])
    assert svc.verdict_basis != basis and svc.build_stats() is None and svc.last_card() is None
    assert svc.tick() and svc._stored_main() == main
    assert [st.name for st in _steps(svc)] != [step.name]
    page = svc.page_data()
    assert page.panel.undo == step.name and page.skills.added == (step.name,)
    assert _town(svc).undo == ""  # somewhere else by now
    assert svc.page_data().skills.added == (step.name,)
    assert svc.undo_gem(svc.pair_gen) and _groups(svc) == groups
    assert not svc.undo_gem(svc.pair_gen)


def test_a_newer_save_has_its_own_gems(svc):
    svc.gem_done(_steps(svc)[0].change)
    svc.paste_pob_code(encode_pob_code(JANE.replace('level="50"', 'level="51"', 1)))
    svc.refresh_page_data()
    assert svc.page_data().skills.added == ()


def test_a_support_goes_into_its_own_skill(svc):
    svc.refresh_page_data()
    changes = [c for c in svc.page_data().skills.changes if c.kind == "add_support"]
    for change in changes:
        had = _groups(svc)[change.group]
        svc.gem_done(change)
        assert _groups(svc)[change.group] == [*had, change.gem] and change.skill in had


def test_the_same_gem_twice_or_for_another_pair_writes_nothing(svc):
    change = _steps(svc)[0].change
    gen = svc.pair_gen
    svc.create_pair("Other", activate=True)
    with pytest.raises(PairError):
        svc.gem_done(change, gen)
    with pytest.raises(PairError):
        svc.undo_gem(gen)


def test_without_a_pob_build_done_changes_the_players_own_gems(svc):
    svc.set_pair_build(svc.pair_state().pair.id, None)
    svc._mine = None
    drain, contagion = svc.own_gems().groups
    off = (contagion[0].__class__(**{**vars(contagion[0]), "enabled": False}),)
    svc.set_own_gems((drain[:1], off))
    svc.refresh_page_data()
    changes = {c.gem: c for c in svc.page_data().skills.changes}
    assert set(changes) == {"Contagion", drain[1].name}
    before = svc.own_gems().groups
    svc.gem_done(changes["Contagion"])
    assert len(svc.own_gems().groups) == 2 and svc.own_gems().groups[1][0].enabled
    assert svc.undo_gem() and svc.own_gems().groups == before and not svc.undo_gem()
    svc.gem_done(changes[drain[1].name])
    assert [g.name for g in svc.own_gems().groups[0]] == [g.name for g in drain]
    svc.refresh_page_data()
    assert [c.gem for c in svc.page_data().skills.changes] == ["Contagion"]


def test_the_players_main_skill_stays_chosen(svc):
    svc.refresh_build_stats()
    svc.refresh_page_data()
    options = svc.page_data().main_skill.options
    svc.set_main_skill(((options[0].group, options[0].index),), pair_gen=svc.pair_gen)
    svc.refresh_build_stats()
    svc.refresh_page_data()
    chosen = svc.page_data().main_skill
    assert chosen.state == "chosen"
    svc.gem_done(svc.page_data().skills.changes[0])
    svc.refresh_build_stats()
    svc.refresh_page_data()
    now = svc.page_data().main_skill
    assert (now.state, now.main.id) == ("chosen", chosen.main.id) and RIVAL


# -- found by the review -------------------------------------------------------------------------


def test_the_place_counts_before_the_log_names_anyone(svc):
    """After a restart of the game only zones are logged, until a level-up, a death or a chat."""
    _check(svc)
    _say(svc, "[SHADER] Delay: OFF", "INFO")
    with svc._log.open("a", encoding="utf-8") as f:
        f.write("2026/01/01 10:00:00 ***** LOG FILE OPENING *****\n")
    svc.tick()
    assert svc._playing.current is None and _town(svc).ask is not None
    with svc._log.open("a", encoding="utf-8") as f:
        f.write(f'{STAMP} [DEBUG Client 111] Generating level 12 area "G1_2" with seed 1\n')
        f.write(f"{STAMP} [INFO Client 111] [SCENE] Set Source [Clearfell]\n")
    assert svc.tick()  # so the page is read again
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert panel.ask is None and [r.who for r in panel.rewards] == ["Beira"]


def test_undo_never_takes_back_what_was_changed_after_it(svc):
    svc.set_pair_build(svc.pair_state().pair.id, None)
    svc._mine = None
    drain, contagion = svc.own_gems().groups
    svc.set_own_gems((drain,))
    svc.refresh_page_data()
    svc.gem_done(next(c for c in svc.page_data().skills.changes if c.gem == "Contagion"))
    svc.set_own_gems((*svc.own_gems().groups, (contagion[0].__class__("Frost Bomb", "", 3, True),)))
    svc.refresh_page_data()
    assert svc.page_data().skills.added == () and not svc.undo_gem()
    assert [g[0].name for g in svc.own_gems().groups] == [
        "Essence Drain",
        "Contagion",
        "Frost Bomb",
    ]


def test_two_characters_with_one_pasted_code_keep_their_own_gems(svc):
    guide = svc.pair_state().pair
    _steps(svc)
    before = _groups(svc)
    svc.gem_done(svc.page_data().skills.changes[0])
    after = _groups(svc)
    svc.create_pair("Other", activate=True)
    svc.paste_pob_code(encode_pob_code(JANE))
    svc.refresh_page_data()
    assert _groups(svc) == before != after and svc.page_data().skills.added == ()
    assert not svc.undo_gem()
    svc.activate_pair(guide.id)
    assert _groups(svc) == after


def test_a_gem_that_is_there_is_not_added_again(svc):
    change = _steps(svc)[0].change
    svc.gem_done(change)
    after = _groups(svc)
    with pytest.raises(PairError):
        svc.gem_done(change)  # pressed again on an old page
    assert _groups(svc) == after


def test_a_remade_character_starts_with_no_old_questions(svc):
    _check(svc)
    ask = _town(svc).ask
    svc.answer_question(ask, yes=False)
    (beira,) = _go(svc, "G1_2", "Clearfell").rewards
    svc.got_reward(beira.key)
    assert _go(svc, "G1_2", "Clearfell").rewards == ()
    _say(svc, ": TestLich (Witch) is now level 1")
    assert svc.pair_state().remade and not svc.get_setting("questions.asked")
    assert _town(svc).ask is None  # its checks are the old one's until the player has said
    svc.answer_remade(clear=True)
    assert _town(svc).ask is None
    assert not [r for r in svc.quest_rewards() if r.source == "user"]


def test_a_rare_on_the_same_base_keeps_its_implicits():
    from poecoach.core.services import _plain_rare, _shown

    item = _shown(RING)
    assert item.implicits
    text = _plain_rare(item, ["+50 to maximum Life"])
    again = _shown(text)
    assert [m.text for m in again.implicits] == [m.text for m in item.implicits]
    assert [m.text for m in again.explicits] == ["+50 to maximum Life"]


# -- the weakest slot ----------------------------------------------------------------------------


@pytest.fixture
def weighed(svc, monkeypatch):
    """`svc` with a calculator that gives each slot its own gain. Returns (svc, slot -> DPS %)."""
    from poecoach.calc.statrank import Ranking, StatGain
    from poecoach.core import services

    worth = {"Boots": 5.0, "Gloves": 30.0}
    gains = tuple(StatGain((f"+{n} to maximum Life",), 1.0, 0.0, None, 1.0) for n in (1, 2, 3, 4))
    tried = []

    def evaluate(_client, slot, text, match_worn):
        assert match_worn  # with the worn one's runes and quality
        tried.append((slot, text))
        return SlotDelta(slot, worth.get(slot, 0.0), 0.0, 0, 0, {}, {})

    monkeypatch.setattr(svc, "best_stats", lambda slot, going: Ranking(gains) if going() else None)
    monkeypatch.setattr(services, "evaluate", evaluate)
    svc.refresh_build_stats()
    svc.weighed = tried
    return svc


def test_the_weakest_slot_is_worked_out_in_town_and_once(weighed):
    _go(weighed, "G1_4", "The Grelwood")
    assert not weighed.weakest_due() and weighed.weakest_slot() is None
    _town(weighed)
    assert weighed.weakest_due()
    weak = weighed.weakest_slot()
    assert (weak.slot, weak.dps_pct) == ("Gloves", 30.0)
    assert weak.stats == tuple(f"+{n} to maximum Life" for n in (1, 2, 3))
    text = next(text for slot, text in weighed.weighed if slot == "Gloves")
    assert text.startswith("Rarity: Rare\n") and text.endswith("--------\n" + "\n".join(weak.stats))
    assert not weighed.weakest_due()
    weighed.refresh_page_data()
    page = weighed.page_data()
    assert page.panel.weakest == weak
    # it stays up outside, until something it rests on changes
    assert _go(weighed, "G1_4", "The Grelwood").weakest == weak
    weighed.mark_equipped("Ring 2", RING)
    weighed.refresh_page_data()
    assert weighed.page_data().panel.weakest is None


def test_uniques_are_left_out_of_it(weighed):
    _town(weighed)
    weighed.weakest_slot()
    slots = {slot for slot, _ in weighed.weighed}
    unique = {v.slot for v in weighed.character_slots() if (v.rarity or "").upper() == "UNIQUE"}
    assert slots and unique and not slots & unique


def test_nothing_is_said_when_no_slot_gains(weighed, monkeypatch):
    from poecoach.core import services

    monkeypatch.setattr(
        services, "evaluate", lambda _c, slot, _t, **_: SlotDelta(slot, 0.2, 0.0, 0, 0, {}, {})
    )
    _town(weighed)
    assert weighed.weakest_slot() is None and not weighed.weakest_due()


# -- with the real calculator --------------------------------------------------------------------


@pytest.fixture
def real(env):  # noqa: F811
    from poecoach.engine.manager import EngineManager

    if EngineManager().status().state not in ("ready", "update_available"):
        pytest.skip("PoB engine not installed")
    ids = "Metadata/Items/Gems/"
    guide = GUIDE | {
        "skills": [
            {
                "id": f"{ids}SkillGemEssenceDrain",
                "support_skills": [{"id": f"{ids}SupportGemControlledDestruction"}],
            }
        ]
    }
    (env["buildplanner"] / "ACT 1 - Test.build").write_text(json.dumps(guide), encoding="utf-8")
    s = Services(**env | {"engine_root": EngineManager().root})
    s.create_pair("TestLich", activate=True)
    s.paste_pob_code(encode_pob_code(JANE))
    s.set_pair_guide(
        s.pair_state().pair.id, next(g for g in s.known_guides() if g.stages == 1).choice
    )
    s._log = env["client_log"]
    _say(s, ": TestLich (Witch) is now level 50")
    yield s
    s.close()


@pytest.mark.pob
def test_a_gem_called_done_changes_the_numbers_and_undo_changes_them_back(real):
    real.refresh_build_stats()
    real.refresh_page_data()
    drain = next(o for o in real.page_data().main_skill.options if o.name == "Essence Drain")
    real.set_main_skill(((drain.group, drain.index),), pair_gen=real.pair_gen)
    real.refresh_build_stats()
    before = real.build_stats().dps
    (step,) = _steps(real)
    real.gem_done(step.change)
    real.refresh_build_stats()
    assert real.build_stats().dps > before * 1.02
    assert real.undo_gem()
    real.refresh_build_stats()
    assert real.build_stats().dps == pytest.approx(before)


@pytest.mark.pob
def test_the_weakest_slot_of_a_real_build(real):
    real.refresh_build_stats()
    _town(real)
    weak = real.weakest_slot()
    assert weak is not None and max(weak.dps_pct, weak.ehp_pct) > 5 and len(weak.stats) == 3
