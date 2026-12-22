import os
import time
from pathlib import Path

from poecoach.ingest.pobsaves import (
    FILE,
    NEWEST,
    SaveWatcher,
    pick_save,
    read_save,
    save_mtime,
)

FIX = Path(__file__).parent.parent / "fixtures" / "pob"
JANE = (FIX / "jane_lich.xml").read_text(encoding="utf-8")
TITAN = (FIX / "titan_2h.xml").read_text(encoding="utf-8")


def _save(path: Path, text: str, age: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    t = time.time() - age
    os.utime(path, (t, t))
    return path


def test_newest_is_picked_and_a_pinned_file_wins(tmp_path):
    old = _save(tmp_path / "jane.xml", JANE, age=100)
    new = _save(tmp_path / "sub" / "titan.xml", TITAN, age=1)
    assert pick_save(tmp_path, NEWEST, None) == new
    assert pick_save(tmp_path, FILE, old) == old
    assert pick_save(tmp_path, FILE, None) == new  # "file" mode with nothing pinned
    assert pick_save(tmp_path, FILE, tmp_path / "gone.xml") is None
    assert pick_save(None, NEWEST, None) is None


def test_read_save_reads_only_the_named_file(tmp_path):
    named = _save(tmp_path / "jane.xml", JANE, age=100)
    _save(tmp_path / "titan.xml", TITAN, age=1)
    got = read_save(named)
    assert got is not None and got.gear.origin == str(named)
    assert got.mtime_ns == save_mtime(named) == named.stat().st_mtime_ns


def test_read_save_and_save_mtime_of_missing_or_unreadable_files(tmp_path):
    _save(tmp_path / "jane.xml", JANE)  # never used as a fallback
    bad = _save(tmp_path / "poe1.xml", "<PathOfBuilding/>")
    empty = _save(tmp_path / "empty.xml", "")
    assert read_save(bad) is None and read_save(empty) is None
    assert save_mtime(bad) is not None
    assert read_save(tmp_path / "gone.xml") is None and save_mtime(tmp_path / "gone.xml") is None
    assert read_save(tmp_path) is None and save_mtime(tmp_path) is None


def test_a_changed_file_is_read_on_the_second_poll_with_the_same_signature(tmp_path):
    f = _save(tmp_path / "jane.xml", JANE)
    w = SaveWatcher()
    assert w.poll(tmp_path, NEWEST, None) is None  # first sight: settling
    got = w.poll(tmp_path, NEWEST, None)
    assert got is not None and got.gear.origin == str(f)
    assert got.mtime_ns == f.stat().st_mtime_ns
    assert w.poll(tmp_path, NEWEST, None) is None  # unchanged now


def test_a_file_still_being_written_restarts_the_settle(tmp_path):
    f = _save(tmp_path / "jane.xml", JANE)
    w = SaveWatcher()
    assert w.poll(tmp_path, NEWEST, None) is None
    f.write_text(JANE + "\n<!-- more -->", encoding="utf-8")  # size changed between polls
    assert w.poll(tmp_path, NEWEST, None) is None
    assert w.poll(tmp_path, NEWEST, None) is not None


def test_force_reads_now_even_if_unchanged_and_none_when_empty(tmp_path):
    w = SaveWatcher()
    assert w.poll(tmp_path, NEWEST, None, force=True) is None
    _save(tmp_path / "jane.xml", JANE)
    assert w.poll(tmp_path, NEWEST, None, force=True) is not None
    assert w.poll(tmp_path, NEWEST, None, force=True) is not None


def test_pinned_file_is_followed_and_newer_unpinned_saves_are_ignored(tmp_path):
    pinned = _save(tmp_path / "jane.xml", JANE, age=100)
    _save(tmp_path / "titan.xml", TITAN, age=1)
    w = SaveWatcher()
    w.poll(tmp_path, FILE, pinned)
    got = w.poll(tmp_path, FILE, pinned)
    assert got is not None and got.gear.origin == str(pinned)


def test_newest_that_is_not_a_poe2_build_falls_back_to_the_next(tmp_path):
    good = _save(tmp_path / "jane.xml", JANE, age=50)
    _save(tmp_path / "poe1.xml", "<PathOfBuilding/>", age=1)
    w = SaveWatcher()
    w.poll(tmp_path, NEWEST, None)
    got = w.poll(tmp_path, NEWEST, None)
    assert got is not None and got.gear.origin == str(good)
    assert w.poll(tmp_path, NEWEST, None) is None  # not retried every tick
