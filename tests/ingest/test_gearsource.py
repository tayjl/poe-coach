import os
import time
from pathlib import Path

import pytest

from poecoach.ingest.gearsource import PobCodeSource, PobSavesSource, list_saves
from poecoach.ingest.pobcode import PobCodeError, encode_pob_code

FIX = Path(__file__).parent.parent / "fixtures" / "pob"
JANE = (FIX / "jane_lich.xml").read_text(encoding="utf-8")


def _save(path: Path, text: str, age: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    t = time.time() - age
    os.utime(path, (t, t))
    return path


def test_saves_source_picks_newest_incl_subfolder_and_skips_non_builds(tmp_path):
    _save(tmp_path / "old.xml", JANE.replace('level="50"', 'level="10"'), age=100)
    _save(tmp_path / "sub" / "new.xml", JANE, age=10)
    _save(tmp_path / "newest_but_poe1.xml", "<PathOfBuilding/>", age=1)
    _save(tmp_path / "a" / "b" / "c" / "too_deep.xml", JANE, age=0)
    assert tmp_path / "a" / "b" / "c" / "too_deep.xml" not in list_saves(tmp_path)
    src = PobSavesSource(tmp_path)
    assert src.available()
    got = src.fetch()
    assert got is not None and got.origin == str(tmp_path / "sub" / "new.xml")
    assert got.xml == JANE.strip() and len(got.sha256) == 64


def test_saves_source_chosen_file_and_empty_cases(tmp_path):
    f = _save(tmp_path / "x.xml", JANE)
    assert PobSavesSource(tmp_path, chosen=f).fetch().origin == str(f)
    empty = tmp_path / "empty"
    empty.mkdir()
    for src in (PobSavesSource(empty), PobSavesSource(None), PobSavesSource(None, tmp_path / "no")):
        assert not src.available() and src.fetch() is None


def test_saves_source_accepts_code_files(tmp_path):
    _save(tmp_path / "c.xml", encode_pob_code(JANE))
    assert PobSavesSource(tmp_path).fetch().xml == JANE


def test_code_source():
    src = PobCodeSource(encode_pob_code(JANE))
    assert src.available()
    got = src.fetch()
    assert got is not None and got.xml == JANE and got.origin == "pasted code"
    assert PobCodeSource("  ").fetch() is None and not PobCodeSource("").available()
    with pytest.raises(PobCodeError):
        PobCodeSource("https://pobb.in/x").fetch()


def test_saves_over_1mb_are_read(tmp_path):
    big = JANE.replace("</PathOfBuilding2>", f"<Notes>{'x' * 1_200_000}</Notes></PathOfBuilding2>")
    assert len(big) > 1_000_000
    _save(tmp_path / "big.xml", big)
    got = PobSavesSource(tmp_path).fetch()
    assert got is not None and got.origin == str(tmp_path / "big.xml")
    with pytest.raises(PobCodeError):
        PobCodeSource(big).fetch()  # hand-pasted input keeps the 1 MB cap


def test_file_vanishing_before_stat_skips_only_that_file(tmp_path, monkeypatch):
    a = _save(tmp_path / "a.xml", JANE, age=5)
    _save(tmp_path / "gone.xml", JANE, age=1)
    real, calls = Path.stat, []

    def flaky(self, *args, **kw):
        if (
            self.name == "gone.xml" and calls.append(1) is None and len(calls) > 2
        ):  # is_dir + is_file pass
            raise FileNotFoundError(str(self))
        return real(self, *args, **kw)

    monkeypatch.setattr(Path, "stat", flaky)
    assert list_saves(tmp_path) == [a]  # gone.xml passed is_file(), then vanished at sort
