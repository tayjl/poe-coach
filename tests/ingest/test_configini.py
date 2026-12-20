from pathlib import Path

import pytest

from poecoach.ingest.configini import read_active_builds, read_display_mode

FIXTURE = Path(__file__).parents[1] / "fixtures" / "config" / "poe2_production_Config.ini"
CONFIGS = FIXTURE.parent


@pytest.mark.parametrize(
    ("name", "mode"),
    [
        ("display_fullscreen.ini", "fullscreen"),
        ("display_windowed_fullscreen.ini", "windowed_fullscreen"),
        ("display_windowed.ini", "windowed"),
        ("poe2_production_Config.ini", "windowed"),  # only fullscreen=false is present
    ],
)
def test_display_mode_from_the_fixtures(name, mode):
    assert read_display_mode(CONFIGS / name) == mode


def test_display_mode_unknown_cases(tmp_path):
    assert read_display_mode(None) is None
    assert read_display_mode(tmp_path / "nope.ini") is None
    f = tmp_path / "c.ini"
    f.write_text("[UI]\nfullscreen=true\n", encoding="utf-8")  # wrong section
    assert read_display_mode(f) is None
    f.write_text("[DISPLAY]\nvsync=true\n[UI]\nfullscreen=true\n", encoding="utf-8")
    assert read_display_mode(f) is None  # a flag after the section ends doesn't count
    f.write_text("[DISPLAY]\r\nfullscreen=true\r\n", encoding="utf-8")
    assert read_display_mode(f) == "fullscreen"  # CRLF, last section


def test_reads_active_builds():
    builds = read_active_builds(FIXTURE)
    assert list(builds) == ["TestLich", "TestTamer"]
    assert builds["TestLich"] == Path(
        "C:/Users/Test/Documents/My Games/Path of Exile 2/BuildPlanner/EARLY ENDGAME - Lich.build"
    )


def test_missing_none_and_malformed(tmp_path):
    assert read_active_builds(None) == {}
    assert read_active_builds(tmp_path / "nope.ini") == {}
    bad = tmp_path / "c.ini"
    bad.write_text("active_builds=[{oops\n", encoding="utf-8")
    assert read_active_builds(bad) == {}
    bad.write_text("[UI]\nx=1\n", encoding="utf-8")
    assert read_active_builds(bad) == {}
    bad.write_text('active_builds=[{"character":"A"},{"path":"x"},3]\n', encoding="utf-8")
    assert read_active_builds(bad) == {}


def test_empty_list_and_file_triple_slash(tmp_path):
    f = tmp_path / "c.ini"
    f.write_text("active_builds=[]\n", encoding="utf-8")
    assert read_active_builds(f) == {}
    f.write_text('active_builds=[{"character":"A","path":"file:///C:/b/x.build"}]\r\n')
    assert read_active_builds(f) == {"A": Path("C:/b/x.build")}
