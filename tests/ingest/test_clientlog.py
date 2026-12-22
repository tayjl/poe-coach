import os
from pathlib import Path

import pytest

from poecoach.core.services import _event_record
from poecoach.ingest.clientlog import (
    DeathEvent,
    LevelEvent,
    LogOpened,
    OwnChat,
    PassiveAllocEvent,
    PointsGrantedEvent,
    Tailer,
    ZoneEvent,
    lookup_area,
)
from poecoach.tree.classes import resolve_class

FIXTURE = Path(__file__).parents[1] / "fixtures" / "clientlog" / "campaign.txt"
REPLAY = Path(__file__).parents[1] / "fixtures" / "clientlog" / "replay.txt"
_env_log = os.environ.get("POECOACH_CLIENT_LOG")
REAL_LOG = Path(_env_log) if _env_log else None  # opt in: runs before any fixture
LINE = "2026/01/01 11:00:00 9000 3ef23181 [INFO Client 111] "


def _tailer(tmp_path, content: bytes, **kw) -> tuple[Tailer, Path]:
    p = tmp_path / "Client.txt"
    p.write_bytes(content)
    return Tailer(p, **kw), p


def test_fixture_events(tmp_path):
    t, _ = _tailer(tmp_path, FIXTURE.read_bytes(), own_characters={"TestLich"})
    ev = t.poll()
    assert [e.level for e in ev if isinstance(e, LevelEvent)] == [2, 21]
    assert [e.char_class for e in ev if isinstance(e, LevelEvent)] == ["Witch", "Witch"]
    assert [e.ascendancy for e in ev if isinstance(e, LevelEvent)] == [None, "Lich"]
    assert [e.character for e in ev if isinstance(e, DeathEvent)] == ["TestLich"]
    zones = [e for e in ev if isinstance(e, ZoneEvent)]
    assert [(z.area_id, z.area_level, z.zone_name, z.act, z.kind) for z in zones] == [
        ("G1_1", 1, "The Riverbank", 1, "campaign"),
        ("G2_4_1", 21, "Keth", 2, "campaign"),
        ("G1_town", 15, "Clearfell Encampment", 1, "campaign"),
        ("HideoutShoreline", 65, "Shoreline Hideout", None, "hideout"),
    ]
    assert [(e.passive_id, e.name) for e in ev if isinstance(e, PassiveAllocEvent)] == [
        ("melee17", "Melee Damage")
    ]
    assert [(e.points, e.weapon_set) for e in ev if isinstance(e, PointsGrantedEvent)] == [
        (2, False),
        (2, True),
    ]
    assert t.active_character == "TestLich"


def test_other_players_ignored_with_roster(tmp_path):
    t, _ = _tailer(tmp_path, FIXTURE.read_bytes(), own_characters={"TestLich"})
    ev = t.poll()
    assert not [e for e in ev if getattr(e, "character", None) == "OtherPlayer"]


_STRANGER = "".join(
    LINE + msg + "\n"
    for msg in (
        ": TestLich (Lich) is now level 22",
        ": Stranger (Titan) is now level 7",
        ": Stranger has been slain.",
        "#Stranger: hi",
    )
)


@pytest.mark.parametrize(
    ("own", "any_level", "names"),
    [
        ({"TestLich"}, True, ["TestLich", "Stranger"]),
        ({"TestLich"}, False, ["TestLich"]),
        ({"TestLich"}, None, ["TestLich"]),  # the default: as before
        (set(), None, ["TestLich", "Stranger"]),  # the default: as before
        (set(), False, []),
    ],
)
def test_any_level_passes_only_level_lines_of_strangers(tmp_path, own, any_level, names):
    t, _ = _tailer(tmp_path, _STRANGER.encode(), own_characters=own, any_level=any_level)
    ev = t.poll()
    assert [e.character for e in ev] == names
    assert all(isinstance(e, LevelEvent) for e in ev)


def test_a_stranger_does_not_become_the_active_character(tmp_path):
    t, _ = _tailer(tmp_path, _STRANGER.encode(), own_characters={"TestLich"}, any_level=True)
    t.poll()
    assert t.active_character == "TestLich"


def test_chat_line_is_not_a_death(tmp_path):
    # "#SomeChatter: TestLich has been slain." in the fixture must not count
    t, _ = _tailer(tmp_path, FIXTURE.read_bytes(), own_characters={"TestLich"})
    assert len([e for e in t.poll() if isinstance(e, DeathEvent)]) == 1


def test_no_roster_uses_latest_level_character(tmp_path):
    t, _ = _tailer(tmp_path, FIXTURE.read_bytes())
    ev = t.poll()
    deaths = [e for e in ev if isinstance(e, DeathEvent)]
    # No roster: a death cannot be attributed to us, so none is emitted (neither party's)...
    assert deaths == []
    # ...but level-ups and zones still are.
    assert any(isinstance(e, LevelEvent) for e in ev)
    assert any(isinstance(e, ZoneEvent) for e in ev)
    assert t.active_character == "TestLich"


def test_offset_resume_and_no_reread(tmp_path):
    t, p = _tailer(tmp_path, FIXTURE.read_bytes(), own_characters={"TestLich"})
    t.poll()
    assert t.offset == p.stat().st_size
    assert t.poll() == []
    with p.open("ab") as f:
        f.write((LINE + ": TestLich (Lich) is now level 22\n").encode())
    ev = t.poll()
    assert [e.level for e in ev] == [22]
    t2 = Tailer(p, offset=t.offset, own_characters={"TestLich"})
    assert t2.poll() == []


def test_partial_last_line_waits(tmp_path):
    t, p = _tailer(tmp_path, b"", own_characters={"TestLich"})
    full = (LINE + ": TestLich (Lich) is now level 30").encode()
    p.write_bytes(full[:40])
    assert t.poll() == []
    assert t.offset == 0
    p.write_bytes(full + b"\r\n")
    ev = t.poll()
    assert [e.level for e in ev] == [30]


def test_truncation_resets_offset(tmp_path):
    t, p = _tailer(
        tmp_path,
        (LINE + ": TestLich (Lich) is now level 40\n").encode() * 3,
        own_characters={"TestLich"},
    )
    assert len(t.poll()) == 3
    p.write_bytes((LINE + ": TestLich (Lich) is now level 41\n").encode())
    assert [e.level for e in t.poll()] == [41]


def test_file_gen_changes_on_truncation(tmp_path):
    t, p = _tailer(
        tmp_path,
        (LINE + ": TestLich (Lich) is now level 40\n").encode() * 3,
        own_characters={"TestLich"},
    )
    assert t.file_gen is None
    t.poll()
    first = t.file_gen
    assert first
    t.poll()
    assert t.file_gen == first  # stable while the file only grows
    p.write_bytes((LINE + ": TestLich (Lich) is now level 41\n").encode())
    t.poll()
    assert t.file_gen != first
    assert t.offset == p.stat().st_size


@pytest.mark.parametrize("seen_empty", [False, True])
def test_in_place_clear_with_the_same_first_line_starts_a_new_generation(tmp_path, seen_empty):
    line = (LINE + ": TestLich (Lich) is now level 40\n").encode()
    t, p = _tailer(tmp_path, b"\n" + line * 2, own_characters={"TestLich"})
    t.poll()
    first = t.file_gen
    for n in (2, 3):
        if seen_empty:
            p.write_bytes(b"")
            assert t.poll() == []
        p.write_bytes(b"\n")
        t.poll()
        p.write_bytes(b"\n" + line)
        assert len(t.poll()) == 1
        assert t.file_gen == f"{first}#{n}"
        p.write_bytes(b"\n" + line * 2)
        assert len(t.poll()) == 1  # growth keeps the counter
        assert t.file_gen == f"{first}#{n}"


@pytest.mark.parametrize("suffix", ["", "#2"])
def test_a_stored_generation_is_not_read_again(tmp_path, suffix):
    line = (LINE + ": TestLich (Lich) is now level 40\n").encode()
    t, p = _tailer(tmp_path, line, own_characters={"TestLich"})
    t.poll()
    stored = t.file_gen + suffix
    resumed = Tailer(p, offset=t.offset, file_gen=stored, own_characters={"TestLich"})
    assert resumed.poll() == []
    assert (resumed.file_gen, resumed.offset) == (stored, len(line))


def test_replacement_by_larger_file_resets_offset(tmp_path):
    first = (LINE + ": TestLich (Lich) is now level 40\n").encode()
    t, p = _tailer(tmp_path, first, own_characters={"TestLich"})
    t.poll()
    # larger than the old offset, so a size check alone would not notice
    p.write_bytes(first.replace(b"40", b"41") + first.replace(b"40", b"42"))
    assert [e.level for e in t.poll()] == [41, 42]


def test_invalid_utf8_and_missing_file(tmp_path):
    bad = (LINE + "\xff\xfe junk\n").encode("latin-1")
    t, p = _tailer(tmp_path, bad + (LINE + ": TestLich (Lich) is now level 5\n").encode())
    assert [e.level for e in t.poll()] == [5]
    assert Tailer(tmp_path / "missing.txt").poll() == []


def test_scene_without_generating_is_ignored(tmp_path):
    t, _ = _tailer(tmp_path, (LINE + "[SCENE] Set Source [Act 1]\n").encode())
    assert t.poll() == []


def test_unnamed_zone_flushed_by_next_generating(tmp_path):
    gen = LINE + 'Generating level 3 area "G1_3" with seed 1\n'
    t, _ = _tailer(tmp_path, (gen + gen.replace("G1_3", "G1_4")).encode())
    ev = t.poll()
    assert [(e.area_id, e.zone_name) for e in ev] == [("G1_3", None)]


@pytest.mark.parametrize(
    ("area", "act", "kind"),
    [
        ("G4_town", 4, "campaign"),
        ("G3_10_Airlock", 3, "campaign"),
        ("MapHideoutShoreline_Claimable", None, "hideout"),
        ("Conquerors_Prison", None, "league"),
        ("Sanctum_1_Foyer_1", None, "endgame"),
    ],
)
def test_lookup_area(area, act, kind):
    info = lookup_area(area)
    assert info is not None
    assert (info.get("act"), info["kind"]) == (act, kind)


def test_lookup_unknown_area():
    assert lookup_area("Totally_New") is None


@pytest.mark.skipif(REAL_LOG is None or not REAL_LOG.is_file(), reason="no local Client.txt")
def test_real_log_tail_parses():
    size = REAL_LOG.stat().st_size
    t = Tailer(REAL_LOG, offset=max(0, size - 400_000))
    ev = t.poll()
    assert any(isinstance(e, LevelEvent) for e in ev)


def _replay(tmp_path) -> list:
    t, _ = _tailer(tmp_path, REPLAY.read_bytes(), own_characters={"TestLich"})
    return t.poll()


def test_replay_passive_events_keep_log_order_and_refunds(tmp_path):
    passives = [
        (e.passive_id, e.allocated) for e in _replay(tmp_path) if isinstance(e, PassiveAllocEvent)
    ]
    assert passives == [
        ("life12", True),  # before any own signal; attribution is the caller's job
        ("intelligence35_", True),
        ("AscendancyWitch3Notable6_0", True),
        ("passive_keystone_unwavering_stance_", True),
        ("intelligence35_", False),
        ("intelligence35_", True),
    ]


def test_replay_weapon_set_points_are_separate(tmp_path):
    pts = [(e.points, e.weapon_set) for e in _replay(tmp_path) if isinstance(e, PointsGrantedEvent)]
    assert pts == [(2, False), (2, True)]


def test_replay_signals(tmp_path):
    ev = _replay(tmp_path)
    assert isinstance(ev[0], LogOpened)
    assert [e.character for e in ev if isinstance(e, OwnChat)] == ["TestLich"]  # not OtherPlayer's
    assert [e.character for e in ev if isinstance(e, DeathEvent)] == [
        "TestLich"
    ]  # chat is no death
    lv = [e for e in ev if isinstance(e, LevelEvent)]
    assert [(e.char_class, e.ascendancy, e.level) for e in lv] == [
        ("Witch", None, 20),
        ("Witch", "Lich", 21),
    ]


def test_log_opening_resets_active_character(tmp_path):
    t, p = _tailer(tmp_path, REPLAY.read_bytes(), own_characters={"TestLich"})
    t.poll()
    assert t.active_character == "TestLich"
    with p.open("ab") as f:
        f.write(b"2026/01/02 09:00:00 ***** LOG FILE OPENING *****\n")
    assert [type(e) for e in t.poll()] == [LogOpened]
    assert t.active_character is None


def test_unalloc_line_without_roster(tmp_path):
    line = LINE + "Successfully unallocated passive skill id: melee17, name: Melee Damage\n"
    t, _ = _tailer(tmp_path, line.encode())
    (e,) = t.poll()
    assert (e.passive_id, e.name, e.allocated) == ("melee17", "Melee Damage", False)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Lich", ("Witch", "Lich")),
        ("Smith of Kitava", ("Warrior", "Smith of Kitava")),
        ("Witch", ("Witch", None)),
        ("Brand New", ("Brand New", None)),
    ],
)
def test_resolve_class(label, expected):
    assert resolve_class(label) == expected


def test_event_records_for_new_events(tmp_path):
    recs = [_event_record(e) for e in _replay(tmp_path)]
    kinds = [r[0] for r in recs if r]
    assert {"log_opened", "passive_unalloc", "own_chat", "death", "points"} <= set(kinds)
    assert (
        "level",
        {"character": "TestLich", "class": "Witch", "level": 21, "ascendancy": "Lich"},
    ) in recs
