import hashlib
import json
from pathlib import Path

import pytest

from poecoach.ingest.buildfile import BuildFileError, parse_build, parse_priorities, scan_folder

FIX = Path(__file__).parent.parent / "fixtures" / "build"


def test_parse_fixture_fields():
    path = FIX / "EARLY ENDGAME - [1.0] Fake Guide.build"
    b = parse_build(path)
    assert (b.author, b.ascendancy) == ("FAKEAUTHOR", "Witch3")
    assert b.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert [p.id for p in b.passives] == ["cast_speed10", "chaos1", "witch_sorceress_notable1"]
    last = b.passives[2]
    assert (last.weapon_set, last.level_interval, last.additional_text) == (
        2,
        (31, 100),
        "take early",
    )
    assert b.passives[0].level_interval is None
    bolt = b.skills[0]
    assert bolt.level_interval == (31, 100)
    assert bolt.supports == (
        "Metadata/Items/Gem/SupportGemFakeOne",
        "Metadata/Items/Gem/SupportGemFakeTwo",
    )
    assert b.skills[1].supports == ()


def test_slots_and_priorities():
    b = parse_build(FIX / "EARLY ENDGAME - [1.0] Fake Guide.build")
    wand, helm, flask, ring, charm = b.slots
    assert wand.slot == "Weapon1" and wand.item_name == "Fake Wand"
    assert [(p.rank, p.text_raw) for p in wand.priorities] == [
        (1, "9% increased Cast Speed"),
        (2, "25% increased Chaos Damage"),
        (3, "+1 to Level of all Spell Skills"),
    ]
    assert all(p.stat_key is None for p in wand.priorities)
    assert (
        helm.unique_name == "Fake Crown" and helm.priorities == () and helm.level_interval is None
    )
    assert flask.item_name == "Greater Life Flask" and flask.priorities == ()
    # "3.1" is a value, not a rank marker
    assert ring.priorities[1].text_raw == "3.1 Life Regeneration per second"
    assert charm.slot == "Charm1"


def test_parse_priorities_shapes():
    assert parse_priorities(None) == (None, ())
    assert parse_priorities("") == (None, ())
    name, lines = parse_priorities(
        "Ring\n- +10 to Strength\n\u2022 +5 to Dexterity or +5 to Intelligence"
    )
    assert name == "Ring"
    assert [(p.rank, p.text_raw) for p in lines] == [
        (1, "+10 to Strength"),
        (2, "+5 to Dexterity or +5 to Intelligence"),
    ]
    # inline form from the research notes
    name, lines = parse_priorities(
        "1. 28% increased Cast Speed 2. 55% increased Spell Damage (max)"
    )
    assert name is None
    assert [(p.rank, p.text_raw) for p in lines] == [
        (1, "28% increased Cast Speed"),
        (2, "55% increased Spell Damage (max)"),
    ]


def test_missing_keys_are_tolerated(tmp_path):
    p = tmp_path / "min.build"
    p.write_text(
        json.dumps({"passives": [{"id": "a", "level_interval": "bad"}, 5], "skills": "x"}),
        encoding="utf-8",
    )
    b = parse_build(p)
    assert (b.name, b.author, b.link, b.ascendancy) == ("", "", "", "")
    assert b.passives[0].level_interval is None and len(b.passives) == 1
    assert b.skills == () and b.slots == ()


def test_utf8_bom_ok(tmp_path):
    p = tmp_path / "bom.build"
    p.write_bytes(b"\xef\xbb\xbf" + json.dumps({"name": "n"}).encode())
    assert parse_build(p).name == "n"


@pytest.mark.parametrize("content", [b'{"a": [', b"", b"[1, 2]", b"\xff\xfe\x00"])
def test_invalid_input_raises_buildfile_error(tmp_path, content):
    p = tmp_path / "bad.build"
    p.write_bytes(content)
    with pytest.raises(BuildFileError):
        parse_build(p)


def test_missing_file_raises_buildfile_error(tmp_path):
    with pytest.raises(BuildFileError):
        parse_build(tmp_path / "nope.build")


def test_scan_folder_separates_errors():
    builds, errors = scan_folder(FIX)
    assert len(builds) == 4
    assert [p.name for p, _ in errors] == ["BROKEN.build"]
