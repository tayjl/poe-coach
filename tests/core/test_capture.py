"""Worn-gear capture (I5): Ctrl+C into captured_gear, with and without a PoB build."""

import os
from pathlib import Path

import pytest

from poecoach.calc.compose import ComposeError
from poecoach.core import ownstore
from poecoach.core.services import CardStatus, PairError, Services, SourceChoice
from poecoach.ingest.pobcode import encode_pob_code
from poecoach.ingest.pobxml import PobGem, read_pob_xml

FIX = Path(__file__).parents[1] / "fixtures"
JANE = (FIX / "pob" / "jane_lich.xml").read_text(encoding="utf-8")
ORDER = ("Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1")

# Synthetic: no real jewel copy has been captured yet (the parser only needs the class).
JEWEL = (
    "Item Class: Jewels\nRarity: Rare\nGale Eye\nRuby\n--------\n"
    "Requires: Level 10\n--------\n+8% to Fire Resistance\n"
)


def _item(n: str) -> str:
    return next((FIX / "items").glob(f"{n}_*.txt")).read_text(encoding="utf-8")


GEM = (FIX / "items" / "gem_essence_drain.txt").read_text(encoding="utf-8")


@pytest.fixture
def svc(tmp_path):
    s = Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=tmp_path / "Client.txt",
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        pob_builds=tmp_path / "pob",
    )
    s.create_pair("TestLich", activate=True)
    yield s
    s.close()


def _rows(svc, sql):
    return [tuple(r) for r in svc._db.execute(sql).fetchall()]


def _skip_to_rings(svc):
    for slot in ORDER[:-1]:
        svc.capture_skip(slot)


def test_wrong_slot_names_what_it_is_and_what_to_copy(svc):
    r = svc.capture_item(_item("01"), slot="Helmet")
    assert (r.ok, r.reason_code, r.message) == (
        False,
        "wrong_slot",
        "That's a ring. Copy your Helmet.",
    )
    assert _rows(svc, "SELECT COUNT(*) FROM captured_gear") == [(0,)]


def test_with_no_slot_it_must_fit_the_next_needed_slot(svc):
    assert svc.capture_begin().slot == "Weapon 1"
    r = svc.capture_item(_item("13"))  # a helmet while a weapon is wanted
    assert (r.ok, r.reason_code, r.slot) == (False, "wrong_slot", "Weapon 1")
    assert r.message == "That's a helmet. Copy your Weapon set 1: main hand."
    assert r.next.slot == "Weapon 1"


def test_capture_works_with_no_pob_build_and_moves_on(svc):
    assert svc.capture_begin().slot == "Weapon 1"
    r = svc.capture_item(_item("05"))  # a wand
    assert (r.ok, r.slot, r.next.slot) == (True, "Weapon 1", "Weapon 2")
    r = svc.capture_item(_item("13"), slot="Helmet")
    assert (r.ok, r.slot) == (True, "Helmet")
    plan = {p.slot: p for p in svc.capture_plan()}
    assert (plan["Weapon 1"].state, plan["Weapon 1"].item_name) == ("captured", "Volatile Wand")
    assert (plan["Helmet"].state, plan["Helmet"].item_name) == ("captured", "Divine Crown")
    assert plan["Body Armour"].state == "needed"
    assert plan["Weapon 1 Swap"].label == "Weapon set 2: main hand"


def test_the_second_ring_goes_to_ring_2_and_a_duplicate_is_refused(svc):
    svc.capture_begin()
    _skip_to_rings(svc)
    assert svc.capture_item(_item("01")).slot == "Ring 1"
    assert svc.capture_item(_item("02")).slot == "Ring 2"
    dup = svc.capture_item(_item("01"), slot="Ring 2")
    assert (dup.ok, dup.reason_code) == (False, "duplicate")
    assert dup.message == "Already have that ring as Ring 1."
    assert _rows(svc, "SELECT slot FROM captured_gear ORDER BY slot") == [("Ring 1",), ("Ring 2",)]


def test_a_jewel_with_one_free_socket_is_assigned_to_it(svc, monkeypatch):
    monkeypatch.setattr(svc, "_free_jewel_sockets", lambda: [26725])
    r = svc.capture_item(JEWEL)
    assert (r.ok, r.slot, r.reason_code) == (True, "Jewel:26725", "jewel_assigned")
    assert [p.slot for p in svc.capture_plan()][-1] == "Jewel:26725"


def test_a_jewel_without_one_free_socket_waits_for_the_tree(svc, monkeypatch):
    monkeypatch.setattr(svc, "_free_jewel_sockets", lambda: [1, 2])
    a, b = svc.capture_item(JEWEL), svc.capture_item(JEWEL.replace("Gale Eye", "Doom Eye"))
    assert (a.slot, b.slot) == ("Jewel:1", "Jewel:2")
    assert (a.ok, a.reason_code, a.message) == (
        True,
        "jewel_unassigned",
        "Pick its socket in the tree.",
    )
    assert svc.capture_item(JEWEL, slot="Helmet").reason_code == "wrong_slot"


def test_a_copied_gem_goes_to_the_gems_and_leaves_the_slot_open(svc):
    svc.capture_begin()
    r = svc.capture_item(GEM)
    assert (r.ok, r.reason_code, r.slot, r.next.slot) == (True, "gem", None, "Weapon 1")
    assert r.message == "Essence Drain, level 12."  # 3 of its 15 levels come from gear
    assert _rows(svc, "SELECT COUNT(*) FROM captured_gear") == [(0,)]
    assert not svc.own_gems().mine  # nobody said it is the only one
    assert svc.own_gems().groups == ((PobGem("Essence Drain", "", 12, True, 0),),)
    svc.set_own_gems(svc.own_gems().groups)
    assert svc.own_gems().mine
    svc.capture_item(GEM.replace("12 Levels", "14 Levels"))
    ((gem,),) = svc.own_gems().groups
    assert gem.level == 14 and svc.own_gems().mine
    svc.set_own_gems(None)
    assert svc.own_gems() is None  # no guide to start from


def test_a_gem_that_is_no_skill_and_a_pob_build(svc):
    support = GEM.replace("Essence Drain", "Rapid Attacks I")
    assert svc.capture_item(support).reason_code == "not_skill"
    assert svc.capture_item(_item("25")).reason_code == "not_skill"  # an uncut gem
    svc.paste_pob_code(encode_pob_code(JANE))
    assert svc.capture_item(GEM).reason_code == "gem_from_pob"
    assert svc.own_gems() is None
    with pytest.raises(PairError):
        svc.set_own_gems(())


def test_nothing_worn_is_kept_until_something_is(svc):
    def empty():
        return ownstore.empty_slots(svc._db, svc._character_id())

    svc.capture_begin()
    before = svc.verdict_basis
    assert svc.nothing_worn("Weapon 1").slot == "Weapon 2"
    svc.capture_begin()  # which forgets what was only skipped
    assert empty() == {"Weapon 1"} and svc.verdict_basis != before
    assert svc._next_needed().slot == "Weapon 2"
    svc.nothing_worn("Helmet")
    svc.capture_item(_item("13"), slot="Helmet")
    assert empty() == {"Weapon 1"}
    svc.nothing_worn("Helmet")
    assert "Helmet" not in svc._worn_items() and "Helmet" in empty()
    with pytest.raises(PairError):
        svc.nothing_worn("Belt", pair_gen=-1)
    assert "Belt" not in empty()


def test_text_that_is_not_an_item_and_items_with_no_slot(svc):
    assert svc.capture_item("hello").reason_code == "not_item"
    assert svc.capture_item(_item("26")).reason_code == "not_gear"  # a currency stack
    with pytest.raises(ValueError, match="Ring 9"):
        svc.capture_item(_item("01"), slot="Ring 9")


def test_skip_and_clear(svc):
    svc.capture_begin()
    assert svc.capture_skip("Weapon 1").slot == "Weapon 2"
    assert {p.slot: p.state for p in svc.capture_plan()}["Weapon 1"] == "skipped"
    svc.capture_item(_item("13"), slot="Helmet")
    svc.clear_captured("Helmet")
    assert {p.slot: p.state for p in svc.capture_plan()}["Helmet"] == "needed"
    svc.clear_captured("Helmet")  # nothing there: no error
    svc.capture_end()
    assert svc.get_setting("capture.active") is False


def test_slots_worn_in_pob_are_not_needed_and_a_capture_replaces_them(svc):
    svc.paste_pob_code(encode_pob_code(JANE))
    pob_slots = read_pob_xml(JANE).slots
    plan = {p.slot: p for p in svc.capture_plan()}
    some = next(s for s in pob_slots if s in plan)
    assert plan[some].state == "from_pob" and plan[some].item_name
    assert svc.capture_begin().slot not in pob_slots
    svc.capture_item(_item("13"), slot="Helmet")
    assert read_pob_xml(svc.current_build_xml()).slots["Helmet"] == _item("13").strip()


def test_a_newer_import_replaces_the_slots_it_supplies_but_keeps_the_rest(svc):
    svc.capture_item(_item("13"), slot="Helmet")  # the import has a helmet
    svc.capture_item(_item("05"), slot="Weapon 1 Swap")  # and no swap weapon
    svc.capture_item(JEWEL)
    svc.paste_pob_code(encode_pob_code(JANE))
    # hidden, never deleted: the captured helmet is still stored
    assert len(_rows(svc, "SELECT slot FROM captured_gear")) == 3
    assert sorted(svc._captured(all_slots=True)) == ["Jewel:1", "Weapon 1 Swap"]


def _own_log(tmp_path, roster):
    """Services over an empty Client.txt, so no character is known until a level line."""
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    ini = tmp_path / "Config.ini"
    builds = ",".join(f'{{"character":"{n}","path":"file:C:/x/a.build"}}' for n in roster)
    ini.write_text(f"[UI]\nactive_builds=[{builds}]\n", encoding="utf-8")
    s = Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=log,
        config_ini=ini,
        buildplanner=tmp_path / "bp",
        pob_builds=tmp_path / "pob",
    )
    return s, log


def _level(log, name):
    stamp = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "
    with log.open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"{stamp}: {name} (Lich) is now level 22\n")


def _old_data(s, slot, raw):
    """A row the old app kept under 'My character', before any character was chosen."""
    s._db.execute("INSERT OR IGNORE INTO characters (name, own) VALUES ('My character', 0)")
    s._db.execute(
        "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
        "SELECT id, ?, ?, 'h', 't' FROM characters WHERE name = 'My character'",
        (slot, raw),
    )


def test_old_gear_moves_to_the_first_chosen_pair_not_to_a_level_line(tmp_path):
    s, log = _own_log(tmp_path, ["TestLich"])
    try:
        _old_data(s, "Helmet", _item("13"))
        _level(log, "TestLich")
        s.tick()
        assert s.live_state().character is None
        assert _gear_owners(s) == [("My character", "Helmet")]
        s.create_pair("TestLich", activate=True)
        assert _gear_owners(s) == [("TestLich", "Helmet")]
        assert _rows(s, "SELECT name FROM characters") == [("TestLich",)]
        assert {p.slot: p.state for p in s.capture_plan()}["Helmet"] == "captured"
    finally:
        s.close()


def test_the_claim_keeps_the_characters_own_slot_and_the_loser_stays(tmp_path):
    s, _ = _own_log(tmp_path, ["TestLich"])
    try:
        _old_data(s, "Helmet", "OLD")
        _old_data(s, "Ring 1", "ring")
        s._db.execute("INSERT INTO characters (name) VALUES ('TestLich')")
        s._db.execute(
            "INSERT INTO captured_gear (character_id, slot, raw, item_hash, ts) "
            "SELECT id, 'Helmet', 'REAL', 'h', 't' FROM characters WHERE name = 'TestLich'"
        )
        s.create_pair("TestLich", activate=True)
        assert sorted(
            _rows(
                s,
                "SELECT c.name, g.slot, g.raw FROM captured_gear g "
                "JOIN characters c ON c.id = g.character_id",
            )
        ) == [
            ("My character", "Helmet", "OLD"),
            ("TestLich", "Helmet", "REAL"),
            ("TestLich", "Ring 1", "ring"),
        ]
    finally:
        s.close()


def test_the_claim_happens_once_the_second_pair_takes_nothing(tmp_path):
    s, _ = _own_log(tmp_path, ["Alpha", "Beta"])
    try:
        _old_data(s, "Helmet", "h")
        s.create_pair("Alpha", activate=True)
        _old_data(s, "Ring 1", "r")
        s.create_pair("Beta", activate=True)
        assert sorted(_gear_owners(s)) == [("Alpha", "Helmet"), ("My character", "Ring 1")]
    finally:
        s.close()


def test_a_captured_item_is_worn_even_with_no_pob_build(svc):
    svc.mark_equipped("Ring 2", _item("01"))
    r = svc.evaluate_item_text(_item("01"))
    assert (r.status, r.worn_slot) == (CardStatus.WORN, "Ring 2")


def test_no_build_and_nothing_captured_is_none_with_a_code(svc):
    assert svc.current_build_xml() is None
    assert svc._build_for_engine()[1:] == (
        "no gear synced yet. Import your character in Path of Building 2, "
        "or paste a PoB code (Settings → Pairs).",
        "no_build",
    )


def test_gear_alone_is_a_clear_incomplete_not_a_crash(svc):
    svc.mark_equipped("Helmet", _item("13"))
    with pytest.raises(ComposeError) as e:
        svc.current_build_xml()
    assert e.value.code == "incomplete"
    xml, reason, code = svc._build_for_engine()
    assert (xml, code) == (None, "incomplete") and reason == str(e.value)
    svc.refresh_build_stats()
    assert svc.build_stats_error() is None  # the engine didn't fail


def test_build_for_engine_keeps_the_compose_error_code(svc, monkeypatch):
    def boom():
        raise ComposeError("bad_penalty", "resistancePenalty must be a number")

    monkeypatch.setattr(svc, "current_build_xml", boom)
    assert svc._build_for_engine() == (None, "resistancePenalty must be a number", "bad_penalty")


def _own_log_with(tmp_path, roster, lines):
    """Like _own_log, but the log already holds `lines` (level lines) before Services starts."""
    log = tmp_path / "Client.txt"
    stamp = "2026/01/02 11:00:00 9000 3ef23181 [INFO Client 111] "
    log.write_text(
        "".join(f"{stamp}: {n} (Lich) is now level 22\n" for n in lines),
        encoding="utf-8",
        newline="\n",
    )
    ini = tmp_path / "Config.ini"
    builds = ",".join(f'{{"character":"{n}","path":"file:C:/x/a.build"}}' for n in roster)
    ini.write_text(f"[UI]\nactive_builds=[{builds}]\n", encoding="utf-8")
    return Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=log,
        config_ini=ini,
        buildplanner=tmp_path / "bp",
        pob_builds=tmp_path / "pob",
    ), log


def _gear_owners(s):
    return _rows(
        s, "SELECT c.name, g.slot FROM captured_gear g JOIN characters c ON c.id = g.character_id"
    )


def test_migrated_overrides_wait_for_a_chosen_pair(tmp_path, monkeypatch):
    from poecoach.storage import db

    migrations = db._migrations()
    monkeypatch.setattr(db, "_migrations", lambda: migrations[:2])
    conn = db.open(tmp_path / "coach.db")
    assert db.migrate(conn) == 2
    monkeypatch.setattr(db, "_migrations", lambda: migrations)
    conn.execute(
        "INSERT INTO snapshots (id, source, taken_at, role) VALUES (1, 'code', 't', 'mine')"
    )
    conn.execute(
        "INSERT INTO gear_overrides (snapshot_id, slot, raw, item_hash, ts) "
        "VALUES (1, 'Helmet', ?, 'h', 't')",
        (_item("13"),),
    )
    conn.close()

    s, _ = _own_log_with(tmp_path, ["TestLich"], ["TestLich"])
    try:
        assert s.pair_state().status == "none_saved"
        assert _gear_owners(s) == [("My character", "Helmet")]
        s.create_pair("TestLich", activate=True)
        assert _gear_owners(s) == [("TestLich", "Helmet")]
        assert set(s._worn_items()) == {"Helmet"}
    finally:
        s.close()


def test_with_no_roster_a_party_members_level_line_chooses_nothing(tmp_path):
    s, log = _own_log(tmp_path, [])
    try:
        _old_data(s, "Helmet", _item("13"))
        _level(log, "Stranger")
        s.tick()
        assert s.live_state().character is None
        assert s.capture_item(_item("13"), slot="Helmet").reason_code == "no_pair"
        assert _gear_owners(s) == [("My character", "Helmet")]
    finally:
        s.close()


@pytest.mark.parametrize("via", ["code", "save"])
def test_an_import_counts_as_newest_by_import_time_even_if_its_file_is_older(tmp_path, via):
    # plan §1.3: the import's own gear wins every slot it supplies, whatever the save's mtime
    builds = tmp_path / "pob"
    builds.mkdir()
    save = builds / "old.xml"
    save.write_text(JANE.replace('level="50"', 'level="49"'), encoding="utf-8")
    s = Services(
        db_path=tmp_path / "coach.db",
        engine_root=tmp_path / "engine",
        client_log=tmp_path / "Client.txt",
        config_ini=tmp_path / "Config.ini",
        buildplanner=tmp_path / "bp",
        pob_builds=builds,
    )
    try:
        pair = s.create_pair("TestLich", activate=True)
        if via == "save":
            s.set_pair_build(pair.id, SourceChoice("save", path=save))
        s.capture_item(_item("13"), slot="Helmet")
        assert {v.slot: v.source for v in s.character_slots()}["Helmet"] == "captured"
        if via == "code":
            s.paste_pob_code(encode_pob_code(JANE))
        else:
            save.write_text(JANE, encoding="utf-8")
            os.utime(save, (1_000_000_000, 1_000_000_000))  # 2001: older than any capture
            assert s.sync_my_build() == "updated"
        view = {v.slot: v for v in s.character_slots()}["Helmet"]
        assert view.source == "pob"
        assert view.item_text == read_pob_xml(JANE).slots["Helmet"]
    finally:
        s.close()
