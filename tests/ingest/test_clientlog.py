import os
from pathlib import Path

import pytest

from poecoach.ingest.clientlog import (
    DeathEvent,
    LevelEvent,
    PassiveAllocEvent,
    PointsGrantedEvent,
    Tailer,
    ZoneEvent,
    lookup_area,
)
from poecoach.platform.paths import find_client_log

FIXTURE = Path(__file__).parents[1] / "fixtures" / "clientlog" / "campaign.txt"
_env_log = os.environ.get("POECOACH_CLIENT_LOG")
REAL_LOG = Path(_env_log) if _env_log else find_client_log()
LINE = "2026/01/01 11:00:00 9000 3ef23181 [INFO Client 111] "


def _tailer(tmp_path, content: bytes, **kw) -> tuple[Tailer, Path]:
    p = tmp_path / "Client.txt"
    p.write_bytes(content)
    return Tailer(p, **kw), p


def test_fixture_events(tmp_path):
    t, _ = _tailer(tmp_path, FIXTURE.read_bytes(), own_characters={"TestLich"})
    ev = t.poll()
    assert [e.level for e in ev if isinstance(e, LevelEvent)] == [2, 21]
    assert [e.char_class for e in ev if isinstance(e, LevelEvent)] == ["Witch", "Lich"]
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
