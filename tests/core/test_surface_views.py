"""Character slots (G2), and guide view (G4) of the surfaces (3.0)."""

import json
import shutil
from pathlib import Path

import pytest

from poecoach.core.models import SCHEMA, GuideView
from poecoach.core.services import NO_STAGE, Services
from poecoach.ingest.pobcode import encode_pob_code

FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
EARLY = "EARLY ENDGAME - [1.0] Fake Guide.build"
CROWN = (
    "Item Class: Helmets\nRarity: Unique\nFake Crown\nDivine Crown\n--------\n"
    "Requires: Level 75\n--------\n+50 to maximum Life\n"
)
NO_GUIDE = "[UI]\nactive_builds=[]\n"


def _item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    log = tmp_path / "Client.txt"
    shutil.copy(FIX / "clientlog" / "campaign.txt", log)
    bp = tmp_path / "BuildPlanner"
    shutil.copytree(FIX / "build", bp)
    ini = tmp_path / "poe2_production_Config.ini"
    ini.write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/Elsewhere/BuildPlanner/'
        'ACT 2 - [1.0] Fake Guide League.build"}]\n',
        encoding="utf-8",
    )
    (tmp_path / "PobBuilds").mkdir()
    return {
        "db_path": tmp_path / "coach.db",
        "client_log": log,
        "config_ini": ini,
        "buildplanner": bp,
        "engine_root": tmp_path / "engine",
        "pob_builds": tmp_path / "PobBuilds",
    }


@pytest.fixture
def svc(env):
    s = Services(**env)
    s.create_pair("TestLich", activate=True)
    line = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "
    with Path(env["client_log"]).open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"{line}: TestLich has been slain.\n")
        f.write(f'{line}Generating level 21 area "G2_4_1" with seed 1\n')
        f.write(f"{line}[SCENE] Set Source [Keth]\n")
        f.write(f"{line}: TestLich (Lich) is now level 22\n")
    s.tick()  # level 22, act 2, one death of its own
    yield s
    s.close()


def _by_slot(svc):
    return {v.slot: v for v in svc.character_slots()}


def _drop_guide(svc, env):
    Path(env["config_ini"]).write_text(NO_GUIDE, encoding="utf-8")
    shutil.rmtree(env["buildplanner"])
    Path(env["buildplanner"]).mkdir()
    svc.tick()


# -- G2 ---------------------------------------------------------------------------------


def test_with_nothing_known_the_capture_slots_are_listed_empty(svc):
    rows = svc.character_slots()
    assert [r.slot for r in rows] == [
        "Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet",
        "Ring 1", "Ring 2", "Belt", "Weapon 1 Swap", "Weapon 2 Swap",
    ]  # fmt: skip
    assert all(r.source == "unknown" and r.name is None and r.item_text is None for r in rows)
    by = {r.slot: r for r in rows}
    assert (by["Weapon 1"].weapon_set, by["Weapon 2 Swap"].weapon_set) == (1, 2)
    assert by["Helmet"].weapon_set is None
    assert by["Weapon 1 Swap"].label == "Weapon set 2: main hand"


def test_a_captured_unique_names_where_the_guide_puts_it(svc):
    svc.mark_equipped("Helmet", CROWN)
    helmet = _by_slot(svc)["Helmet"]
    assert (helmet.source, helmet.name, helmet.base, helmet.rarity) == (
        "captured",
        "Fake Crown",
        "Divine Crown",
        "Unique",
    )
    assert helmet.at and helmet.item_text.startswith("Item Class: Helmets")
    assert helmet.guide is not None and helmet.guide.status == "now"
    assert helmet.guide.unique_name == "Fake Crown"


def test_a_rare_is_checked_against_the_guides_top_mods(svc):
    svc.mark_equipped("Ring 1", _item("02"))
    ring = _by_slot(svc)["Ring 1"]
    assert ring.guide is None
    assert set(ring.mods_hit) | set(ring.mods_missing) == {
        "+60 to maximum Life",
        "3.1 Life Regeneration per second",
    }
    assert "+60 to maximum Life" in ring.mods_missing


def test_no_guide_means_no_guide_marks(svc, env):
    _drop_guide(svc, env)
    svc.mark_equipped("Helmet", CROWN)
    helmet = _by_slot(svc)["Helmet"]
    assert helmet.name == "Fake Crown" and helmet.guide is None
    assert helmet.mods_hit == () and helmet.mods_missing == ()


def test_pob_items_are_labelled_and_the_newer_source_wins_per_slot(svc):
    svc.mark_equipped("Helmet", CROWN)
    svc.paste_pob_code(encode_pob_code(JANE))
    rows = _by_slot(svc)
    from_pob = [r for r in rows.values() if r.source == "pob"]
    assert from_pob and all(r.at and r.item_text and r.name for r in from_pob)
    assert rows["Helmet"].source == "pob"  # the import is newer than the capture
    svc.mark_equipped("Helmet", CROWN)
    rows = _by_slot(svc)
    assert rows["Helmet"].source == "captured" and rows["Helmet"].name == "Fake Crown"
    assert rows["Body Armour"].source == "pob"  # other slots keep the import


def test_a_slot_view_round_trips(svc):
    svc.mark_equipped("Helmet", CROWN)
    helmet = _by_slot(svc)["Helmet"]
    assert type(helmet).from_json(helmet.to_json()) == helmet


# -- G4 ---------------------------------------------------------------------------------


def test_guide_view_carries_the_stages_targets_and_skills(svc):
    view = svc.guide_view()
    assert view is not None
    assert view.author == "FAKEAUTHOR"
    assert view.link == "https://example.invalid/builds/fake-guide"
    assert [s.label for s in view.stages] == ["ACT 1", "ACT 2", "EARLY ENDGAME"]
    assert view.current == 1 and view.pinned is None
    early = view.stages[2]
    by = {t.slot: t for t in early.targets}
    assert by["Helmet"].unique_name == "Fake Crown" and by["Helmet"].label == "Helmet"
    assert by["Weapon 1"].priorities == (
        "9% increased Cast Speed",
        "25% increased Chaos Damage",
        "+1 to Level of all Spell Skills",
    )
    assert by["Weapon 1"].from_level == 1
    bolt, nova = early.skills
    assert (bolt.name, bolt.supports, bolt.from_level) == (
        "Fake Bolt",
        ("Fake One", "Fake Two"),
        31,
    )
    assert nova.from_level is None
    assert early.passives == 3


def test_a_pinned_stage_is_the_current_one(svc):
    svc.set_stage_pin("ACT 1")
    view = svc.guide_view()
    assert (view.current, view.pinned) == (0, "ACT 1")
    assert svc.live_state().stage_label == "ACT 1"
    svc.set_stage_pin(None)
    assert svc.guide_view().pinned is None


def test_no_guide_no_view(svc, env):
    _drop_guide(svc, env)
    assert svc.guide_view() is None


def test_guide_view_round_trips(svc):
    view = svc.guide_view()
    assert GuideView.from_json(view.to_json()) == view
    assert json.loads(view.to_json())["schema"] == SCHEMA


# -- a guide with no stage for the character --------------------------------------------


@pytest.mark.parametrize("guide", ["endgame_only", "none"])
def test_no_stage_is_told_apart_from_no_guide(env, guide):
    for path in env["buildplanner"].glob("*.build"):
        if guide == "none" or path.name != EARLY:
            path.unlink()
    env["config_ini"].write_text(
        '[UI]\nactive_builds=[{"character":"TestLich","path":"file:C:/x/BuildPlanner/'
        + EARLY
        + '"}]\n',
        encoding="utf-8",
    )
    s = Services(**env)
    try:
        s.create_pair("TestLich", activate=True)
        s.tick()
        chosen = guide == "endgame_only"
        assert s.live_state().stage_label is None
        assert s.no_stage() is chosen
        card = s.evaluate_item_text(_item("01"))
        assert card.status.value == "verdict"  # PoB answers without a guide too
        assert card.lines == ((NO_STAGE,) if chosen else ())
        s.refresh_page_data()
        assert s.page_data().no_stage is chosen
    finally:
        s.close()
