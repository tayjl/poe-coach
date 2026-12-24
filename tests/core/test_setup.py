"""Setup (docs/design/easier-plan.md, S4): what is asked, and the copies made while it is."""

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from poecoach.core.pairs import DetectedCharacter
from poecoach.core.services import CardStatus, PairError, Services
from poecoach.core.setup import STEPS, likeliest, next_step
from poecoach.ingest.pobcode import encode_pob_code

FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
GEM = (FIX / "items" / "gem_essence_drain.txt").read_text(encoding="utf-8")
STAMP = "2026/01/01 09:00:00 1000 3ef23181 [INFO Client 111] "
GUIDE = {
    "name": "ACT 1 - Test",
    "author": "T",
    "passives": [],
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
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


@pytest.fixture
def make(tmp_path):
    opened = []

    def open_(lines=(": Jane (Witch) is now level 12",), guide=True, **kw):
        folder = tmp_path / str(len(opened))
        (folder / "bp").mkdir(parents=True)
        if guide:
            path = folder / "bp" / "ACT 1 - Test.build"
            path.write_text(json.dumps(GUIDE), encoding="utf-8")
        log = folder / "Client.txt"
        log.write_text("".join(f"{STAMP}{line}\n" for line in lines), encoding="utf-8")
        s = Services(
            db_path=folder / "coach.db",
            engine_root=folder / "engine",
            client_log=log,
            config_ini=folder / "Config.ini",
            buildplanner=folder / "bp",
            pob_builds=folder / "pob",
            **kw,
        )
        opened.append(s)
        return s

    yield open_
    for s in opened:
        s.close()


@pytest.fixture
def svc(make):
    s = make()
    s.create_pair("Jane", activate=True)
    return s


def follow_the_guide(s):
    s.set_pair_guide(s.pair_state().pair.id, s.known_guides()[0].choice)


def wear_nothing(s, *but):
    for slot in s.setup_state().slots:
        if slot.state == "needed" and slot.slot not in but:
            s.nothing_worn(slot.slot)


# -- what is asked --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("needs", "later", "step"),
    [
        (STEPS, (), "guide"),
        (STEPS, ("guide",), "gear"),
        (("attributes", "gems"), (), "gems"),
        (("engine",), ("engine",), "ready"),
        ((), (), "ready"),
    ],
)
def test_one_thing_is_asked_at_a_time(needs, later, step):
    assert next_step(needs, later) == step


def test_the_character_being_played_is_offered_first_and_party_members_last():
    def who(name, **kw):
        return DetectedCharacter(name, "Witch", 9, None, **{"own": False, "playing": False} | kw)

    found = [who("Party"), who("Old", own=True), who("Now", own=True, playing=True)]
    assert [c.name for c in likeliest(found)] == ["Now", "Old", "Party"]
    assert len(likeliest([who(str(n)) for n in range(9)])) == 4


def test_it_asks_for_a_character_then_the_guide_then_the_gear(make):
    s = make((": Jane (Witch) is now level 12", ": Jane (Witch) is now level 13"))
    asks = s.setup_state()
    assert (asks.step, [c.name for c in asks.characters]) == ("who", ["Jane"])
    s.create_pair("Jane", activate=True)
    assert s.setup_state().step == "guide"
    follow_the_guide(s)
    asks = s.setup_state()
    assert (asks.step, asks.next.slot, asks.got, len(asks.slots)) == ("gear", "Weapon 1", 0, 10)
    assert asks.guide and not asks.has_build


def test_gear_then_gems_then_the_calculator(svc):
    follow_the_guide(svc)
    wear_nothing(svc)
    assert svc.setup_state().step == "gems"
    assert [g[0].name for g in svc.own_gems().groups] == ["Essence Drain", "Contagion"]
    svc.set_own_gems(svc.own_gems().groups)
    assert svc.setup_state().step == "engine"


def test_a_step_put_off_is_not_asked_until_the_player_wants_it(svc):
    svc.setup_later("guide")
    svc.setup_later("gear")
    asks = svc.setup_state()
    assert (asks.step, asks.later) == ("gems", {"guide", "gear"})
    follow_the_guide(svc)  # done all the same: no longer open
    assert svc.setup_state().later == {"gear"}
    svc.setup_again()
    assert (svc.setup_state().step, svc.setup_state().later) == ("gear", set())
    with pytest.raises(ValueError):
        svc.setup_later("who")


def test_after_setup_what_opens_up_waits_for_the_player(svc):
    follow_the_guide(svc)
    wear_nothing(svc)
    svc.setup_done()
    assert svc.setup_state().step == "ready"
    svc.clear_captured("Ring 1")
    asks = svc.setup_state()
    assert asks.step == "ready" and "gear" in asks.later


def test_what_was_put_off_belongs_to_one_character(svc):
    svc.setup_later("guide")
    svc.create_pair("Kess", activate=True)
    assert svc.setup_state().step == "guide"


def test_a_pob_build_leaves_only_the_guide_and_the_calculator_to_ask(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    asks = svc.setup_state()
    assert (asks.step, asks.has_build) == ("guide", True)
    follow_the_guide(svc)
    assert svc.setup_state().step == "engine"  # nothing can be checked without it
    svc._engine.status = lambda: SimpleNamespace(state="ready", active_version=None)
    assert svc.setup_state().step == "check"  # its numbers against the game's


# -- the copies -----------------------------------------------------------------------------------


def test_gear_is_copied_in_any_order(svc):
    for n, slot in (("13", "Helmet"), ("01", "Ring 1"), ("06", "Weapon 1"), ("02", "Ring 2")):
        got = svc.capture_worn(_item(n))
        assert (got.ok, got.slot) == (True, slot)
        assert got.message.startswith("Got ")
    assert svc.setup_state().next.slot == "Weapon 2"
    assert svc.setup_state().got == 4


def test_a_copy_never_replaces_what_is_known(svc):
    """An item copied to look at during setup must not take the place of the worn one."""
    svc.capture_worn(_item("13"))
    got = svc.capture_worn(_item("14"))
    assert (got.ok, got.reason_code) == (False, "no_open_slot")
    assert {v.slot: v.name for v in svc.character_slots()}["Helmet"] == "Divine Crown"


def test_two_of_the_same_ring_are_asked_about(svc):
    svc.capture_worn(_item("01"))
    again = svc.capture_worn(_item("01"))
    assert (again.ok, again.reason_code, again.slot) == (False, "duplicate", "Ring 2")
    assert svc.capture_worn(_item("01"), twin=True).slot == "Ring 2"
    full = svc.capture_worn(_item("01"))
    assert (full.reason_code, full.slot) == ("duplicate", None)  # no third ring to offer


def test_a_two_hander_takes_the_off_hand_with_it(svc):
    assert svc.capture_worn(_item("08")).slot == "Weapon 1"
    assert "Weapon 2" not in [s.slot for s in svc.setup_state().slots]
    assert len(svc.setup_state().slots) == 9


def test_a_second_one_hander_goes_in_the_off_hand(svc):
    svc.capture_worn(_item("06"))
    svc.nothing_worn("Ring 1")
    got = svc.capture_worn(_item("22"))
    assert (got.ok, got.slot) == (True, "Weapon 2")
    svc.clear_captured("Weapon 2")
    assert svc.capture_item(_item("22"), slot="Weapon 2").ok  # the full walk takes it as well


def test_a_copied_gem_sets_its_level_and_leaves_the_rest_to_the_player(svc):
    follow_the_guide(svc)
    assert svc.capture_worn(GEM).ok
    own = svc.own_gems()
    assert not own.mine and own.groups[0][0].level and own.groups[1][0].level is None


def test_an_item_in_another_language_is_named_as_one(svc):
    text = (
        _item("13").replace("Item Class:", "Gegenstandsklasse:").replace("Rarity:", "Seltenheit:")
    )
    assert svc.capture_worn(text).reason_code == "not_english"
    assert svc.capture_worn("just some words").reason_code == "not_item"
    card = svc.evaluate_item_text(text)
    assert card is not None and card.status is not CardStatus.VERDICT
    words = svc.evaluate_item_text("just some words -------- here")
    assert words.status is CardStatus.NOT_ITEM


def test_a_copy_for_another_character_is_refused(svc):
    old = svc.page_data().pair_gen
    svc.create_pair("Kess", activate=True)
    with pytest.raises(PairError):
        svc.capture_worn(_item("13"), old)
    assert svc.setup_state().got == 0


# -- what setup is for: the guide says what to add ------------------------------------------------


def test_the_guide_compares_with_the_gems_and_gear_told_in_setup(svc):
    follow_the_guide(svc)
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert not panel.compared and svc.page_data().skills.missing == "no_build"

    wear_nothing(svc, "Ring 1", "Ring 2")
    drain, contagion = svc.own_gems().groups
    off = dataclasses.replace(contagion[0], enabled=False)
    svc.set_own_gems(((drain[0],), (off,)))  # no support, and no Contagion yet
    svc.refresh_page_data()
    skills = svc.page_data().skills
    assert skills.missing is None
    assert {(c.kind, c.gem) for c in skills.changes} == {
        ("add_support", "Concentrated Area"),
        ("add_skill", "Contagion"),
    }
    assert not svc.page_data().panel.compared  # the rings aren't told yet

    svc.nothing_worn("Ring 1")
    svc.nothing_worn("Ring 2")
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert panel.compared and panel.counts.skills == 2
    ring = next(g for g in panel.gear if g.unique == "Blackheart")
    assert ring.state == "get"

    svc.set_own_gems((drain, (contagion[0],)))
    svc.refresh_page_data()
    assert svc.page_data().panel.counts.skills == 0


# -- the game's files ------------------------------------------------------------------------------


def test_the_log_beside_the_running_game_is_found(tmp_path):
    ini = tmp_path / "poe2_production_Config.ini"
    s = Services(
        db_path=tmp_path / "coach.db", engine_root=tmp_path / "e", buildplanner=tmp_path / "bp"
    )
    try:
        assert not s.log_found and not s.find_client_log()
        logs = tmp_path / "Odd place" / "logs"
        logs.mkdir(parents=True)
        (logs / "Client.txt").write_text(f"{STAMP}: Jane (Witch) is now level 12\n", "utf-8")
        ini.write_text("[UI]\n", encoding="utf-8")
        assert s.find_client_log(tmp_path / "Odd place" / "PathOfExileSteam.exe")
        assert [c.name for c in s.setup_state().characters] == ["Jane"]
    finally:
        s.close()


def test_a_chosen_guide_whose_file_is_gone_is_not_asked_again(svc):
    follow_the_guide(svc)
    for f in svc._buildplanner.glob("*.build"):
        f.unlink()
    svc._refresh_guides()
    assert svc.setup_state().step == "gear"  # the Character page says it is missing


def test_attributes_wait_until_all_gear_is_known(svc, monkeypatch):
    """The three numbers say nothing while some gear isn't known, and nothing is computed for a
    character that wears nothing."""
    own = SimpleNamespace(assumed=SimpleNamespace(attributes=2))
    monkeypatch.setattr(svc, "_own_build", lambda: own)
    svc._engine.status = lambda: SimpleNamespace(state="ready", active_version=None)
    svc.setup_later("guide")
    svc.setup_later("gems")
    svc.capture_worn(_item("13"))
    svc.setup_later("gear")
    assert svc.setup_state().step == "ready"
    wear_nothing(svc)
    assert svc.setup_state().step == "attributes"
    svc.nothing_worn("Helmet")
    assert svc.setup_state().step == "ready"
    svc.capture_item(_item("13"), slot="Helmet")
    own.assumed.attributes = 0
    assert svc.setup_state().step == "check"  # guessed ones would make life differ
    monkeypatch.setattr(svc, "_own_build", lambda: None)  # no guide, and no passives in the log
    assert svc.setup_state().step == "ready"  # there will never be a number to look at


def test_a_weapon_set_nobody_asked_about_is_not_called_missing(svc):
    path = next(svc._buildplanner.glob("*.build"))
    guide = json.loads(path.read_text(encoding="utf-8"))
    guide["inventory_slots"].append({"inventory_id": "Weapon2", "unique_name": "Widowhail"})
    path.write_text(json.dumps(guide), encoding="utf-8")
    svc._refresh_guides()
    follow_the_guide(svc)
    wear_nothing(svc)
    svc.set_own_gems(svc.own_gems().groups)
    svc.refresh_page_data()
    panel = svc.page_data().panel
    assert panel.compared
    assert {g.unique: g.state for g in panel.gear} == {"Blackheart": "get", "Widowhail": "unknown"}


def test_a_step_can_be_put_off_only_with_a_character(make):
    with pytest.raises(PairError):
        make().setup_later("gear")
