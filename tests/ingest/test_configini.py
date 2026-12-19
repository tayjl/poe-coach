from pathlib import Path

from poecoach.ingest.configini import read_active_builds

FIXTURE = Path(__file__).parents[1] / "fixtures" / "config" / "poe2_production_Config.ini"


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
