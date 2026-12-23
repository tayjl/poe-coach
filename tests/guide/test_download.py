"""Guide zips from Downloads into the game's folder. All guides here are made up."""

from __future__ import annotations

import json
import os
import time
import zipfile
from pathlib import Path

import pytest

from poecoach.guide import download
from poecoach.guide.download import (
    GuideFileError,
    describe,
    find_downloads,
    place,
    plan,
    read_guide_files,
)
from poecoach.guide.stages import group_families
from poecoach.ingest.buildfile import scan_folder

LINK = "https://mobalytics.gg/poe-2/builds/fake"


def build(name: str, link: str = LINK, author: str = "Fake", floor: int = 1) -> bytes:
    skills = [{"id": "g", "level_interval": [floor, 100]}]
    doc = {"name": name, "author": author, "link": link, "ascendancy": "Lich", "skills": skills}
    return json.dumps(doc).encode()


GUIDE = {
    "ACT 1 - [1.0] Fake Guide.build": build("ACT 1 - [1.0] Fake Guide Lea"),
    "ENDGAME - [1.0] Fake.build": build("ENDGAME - [1.0] Fake", floor=65),
}


def put(files: dict[str, bytes], folder: Path, keep: Path, whole: bool = True, at: float = 0.0):
    todo = plan(files, folder, whole)
    place(files, folder, todo, keep, at)
    return todo


def held(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def loose(downloads: Path, files: dict[str, bytes]) -> list[Path]:
    for name, data in files.items():
        (downloads / name).write_bytes(data)
    return [downloads / name for name in files]


def zipped(path: Path, files: dict[str, bytes], at: int = 1_800_000_000) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    os.utime(path, (at, at))
    return path


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "BuildPlanner"
    f.mkdir()
    return f


@pytest.fixture
def downloads(tmp_path):
    f = tmp_path / "Downloads"
    f.mkdir()
    return f


def test_a_zip_says_what_it_holds(downloads, folder):
    found = describe([zipped(downloads / "a.zip", GUIDE)], folder)
    assert (found.title, found.author, found.stages) == ("[1.0] Fake Guide Lea", "Fake", 2)
    assert (found.state, found.replaces) == ("new", 0)


def test_maxroll_names_the_stage_last(downloads, folder):
    files = {f"Fake Lich - {s}.build": build(f"Fake Lich - {s}") for s in ("Campaign", "Endgame")}
    assert describe([zipped(downloads / "a.zip", files)], folder).title == "Fake Lich"


def test_a_name_with_two_acts_is_cut_after_both(downloads, folder):
    files = {f"{n}.build": build(f"{n} - [1.0] Fake -") for n in ("Act 4", "Act 5 + Act 6")}
    assert describe([zipped(downloads / "a.zip", files)], folder).title == "[1.0] Fake"


def test_an_empty_file_without_a_stage_neither_names_the_guide_nor_counts(downloads, folder):
    link = json.dumps({"name": "My Character Ninja Link - [1.0] Fake", "link": LINK}).encode()
    found = describe([zipped(downloads / "a.zip", GUIDE | {"My Char.build": link})], folder)
    assert (found.title, found.stages) == ("[1.0] Fake Guide Lea", 2)


def test_only_guides_are_found_newest_first(downloads, folder):
    zipped(downloads / "old.zip", GUIDE, at=1_700_000_000)
    zipped(downloads / "photos.zip", {"a.jpg": b"x"})
    (downloads / "broken.zip").write_bytes(b"PK\x03\x04 not a zip")
    (downloads / "setup.exe").write_bytes(b"MZ")
    other = {"ACT 1 - Other.build": build("ACT 1 - Other", link="https://maxroll.gg/other")}
    zipped(downloads / "new.zip", other, at=1_900_000_000)
    found = find_downloads(downloads, folder)
    assert [g.paths[0].name for g in found] == ["new.zip", "old.zip"]


def test_the_same_guide_downloaded_twice_is_listed_once(downloads, folder):
    zipped(downloads / "g.zip", GUIDE, at=1_700_000_000)
    zipped(downloads / "g (1).zip", GUIDE, at=1_900_000_000)
    assert [g.paths[0].name for g in find_downloads(downloads, folder)] == ["g (1).zip"]


def test_unzipped_files_of_one_guide_are_one_row(downloads, folder):
    for name, data in GUIDE.items():
        (downloads / name).write_bytes(data)
    (found,) = find_downloads(downloads, folder)
    assert (len(found.paths), found.stages) == (2, 2)


def test_no_downloads_folder(folder, tmp_path):
    assert find_downloads(None, folder) == []
    assert find_downloads(tmp_path / "gone", folder) == []


def test_names_from_a_zip_stay_inside_the_folder(downloads, folder):
    files = {
        "../../evil.build": build("ACT 1 - x"),
        "C:\\Windows\\ACT 2.build": build("ACT 2 - x"),
        "con.build": build("ACT 3 - x"),
        "a:b?.build": build("ACT 4 - x"),
        ".build": build("ACT 5 - x"),
        "__MACOSX/ACT 6.build": build("ACT 6 - x"),
    }
    content = read_guide_files([zipped(downloads / "a.zip", files)])
    assert set(content) == {"evil.build", "ACT 2.build", "a_b_.build"}
    put(content, folder, folder / "keep")
    assert {p.name for p in folder.iterdir()} == set(content)


def test_stages_in_folders_with_equal_names_stay_apart(downloads):
    files = {f"Act {n}/Tree.build": build(f"ACT {n} - x") for n in (1, 2)}
    content = read_guide_files([zipped(downloads / "a.zip", files)])
    assert set(content) == {"Act 1 - Tree.build", "Act 2 - Tree.build"}


@pytest.mark.parametrize(
    ("files", "said"),
    [
        ({"a.txt": b"x"}, "No build guide"),
        ({"a.build": b"not json"}, "No build guide"),
        ({"a.build": b" " * (download.MAX_FILE + 1)}, "too big"),
        ({f"{n}.build": b"{}" for n in range(download.MAX_FILES + 1)}, "too many"),
    ],
)
def test_other_zips_are_refused_in_words(downloads, files, said):
    with pytest.raises(GuideFileError, match=said):
        read_guide_files([zipped(downloads / "a.zip", files)])


def test_a_damaged_zip_says_so(downloads):
    path = zipped(downloads / "a.zip", GUIDE)
    path.write_bytes(path.read_bytes()[:-30])
    with pytest.raises(GuideFileError, match="damaged"):
        read_guide_files([path])


def test_adding_twice_changes_nothing(downloads, folder):
    content = read_guide_files([zipped(downloads / "a.zip", GUIDE)])
    put(content, folder, folder / "keep")
    assert held(folder) == GUIDE
    again = plan(content, folder)
    assert (again.write, again.old) == ({}, {})
    assert describe([downloads / "a.zip"], folder).state == "added"


def newer() -> dict[str, bytes]:
    """The next version: one file changed, one renamed, so its old name would stay behind."""
    return {
        "ACT 1 - [1.0] Fake Guide.build": build("ACT 1 - [1.0] Fake Guide Lea", floor=2),
        "ENDGAME - [1.1] Fake.build": build("ENDGAME - [1.1] Fake", floor=65),
    }


def test_a_newer_version_takes_the_place_of_the_old_one(downloads, folder, tmp_path):
    for name, data in GUIDE.items():
        (folder / name).write_bytes(data)
    mine = build("ACT 1 - Mine", link="https://maxroll.gg/mine")
    (folder / "ACT 1 - Mine.build").write_bytes(mine)
    path = zipped(downloads / "a.zip", newer())
    assert (describe([path], folder).state, describe([path], folder).replaces) == (
        "older_there",
        2,
    )
    content = read_guide_files([path])
    keep = tmp_path / "kept" / "1"
    put(content, folder, keep)
    assert held(folder) == newer() | {"ACT 1 - Mine.build": mine}  # another guide is left alone
    assert held(keep) == GUIDE


def test_one_stage_dropped_leaves_the_others(downloads, folder, tmp_path):
    guide = {f"ACT {n} - G.build": build(f"ACT {n} - G") for n in (1, 2, 3)}
    loose(folder, guide)
    act2 = {"ACT 2 - G.build": guide["ACT 2 - G.build"]}
    assert describe(loose(downloads, act2), folder).state == "added"
    changed = {"Act 2 new.build": build("ACT 2 - G", floor=9)}
    found = describe(loose(downloads, changed), folder)
    assert (found.state, found.replaces, found.there, found.whole) == ("older_there", 1, 3, False)
    put(changed, folder, tmp_path / "keep", whole=False)
    assert set(held(folder)) == {"ACT 1 - G.build", "Act 2 new.build", "ACT 3 - G.build"}
    fourth = {"ACT 4 - G.build": build("ACT 4 - G")}
    assert not plan(fourth, folder, whole=False).old


def test_another_guides_file_of_the_same_name_is_left_alone(folder, tmp_path):
    one = {"ACT 1.build": build("ACT 1 - One", link="https://maxroll.gg/one")}
    two = {"ACT 1.build": build("ACT 1 - Two", link="https://maxroll.gg/two")}
    loose(folder, one)
    for _ in range(2):  # and a second time finds its own numbered file
        put(two, folder, tmp_path / "keep")
        assert held(folder) == one | {"ACT 1 [2].build": two["ACT 1.build"]}
    again = {"ACT 1.build": build("ACT 1 - Two", link="https://maxroll.gg/two", floor=5)}
    put(again, folder, tmp_path / "keep")
    assert held(folder) == one | {"ACT 1 [2].build": again["ACT 1.build"]}


def test_a_file_in_the_way_that_cannot_be_read_stops_it(folder, monkeypatch):
    loose(folder, GUIDE)
    real = Path.read_bytes

    def read(self):
        if self.name.startswith("ACT 1"):
            raise PermissionError("offline")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(GuideFileError, match="Can't read ACT 1"):
        plan(newer(), folder)


def test_a_file_that_got_there_meanwhile_is_not_overwritten(folder, tmp_path):
    todo = plan(GUIDE, folder)
    (folder / "ENDGAME - [1.0] Fake.build").write_bytes(b"mine")
    with pytest.raises(GuideFileError):
        place(GUIDE, folder, todo, tmp_path / "keep", 0.0)
    assert held(folder) == {"ENDGAME - [1.0] Fake.build": b"mine"}


def test_an_older_download_is_not_offered_after_the_newer_one(downloads, folder, tmp_path):
    zipped(downloads / "old.zip", GUIDE, at=1_700_000_000)
    new = zipped(downloads / "new.zip", newer(), at=1_800_000_000)
    assert [g.paths[0].name for g in find_downloads(downloads, folder)] == ["new.zip"]
    put(newer(), folder, tmp_path / "keep", at=1_800_000_000)
    assert [g.state for g in find_downloads(downloads, folder)] == ["added"]
    new.unlink()
    assert find_downloads(downloads, folder) == []
    assert describe([downloads / "old.zip"], folder).state == "older_there"  # asked for by hand


@pytest.mark.parametrize("author", ["Fake", ""])
def test_without_a_link_another_title_is_another_guide(downloads, folder, tmp_path, author):
    one = {n: build(n, link="", author=author) for n in ("ACT 1 - One", "ENDGAME - One")}
    loose(folder, {f"{n}.build": data for n, data in one.items()})
    two = {"Two.build": build("ENDGAME - Two", link="", author=author)}
    assert describe(loose(downloads, two), folder).state == "new"
    more = {"More.build": build("ENDGAME - One and more", link="", author=author, floor=9)}
    assert describe(loose(downloads, more), folder).state == "new"  # a new name or another guide
    put(more, folder, tmp_path / "keep", whole=False)
    assert set(held(folder)) == {"ACT 1 - One.build", "ENDGAME - One.build", "More.build"}


def test_an_update_leaves_the_players_own_build(folder, tmp_path):
    def guide(floor):
        names = ("ACT 1 - G", "ENDGAME - G")
        return {f"{n}.build": build(n, link="", author="", floor=floor) for n in names}

    loose(folder, guide(1) | {"My lich.build": build("My lich", link="", author="")})
    put(guide(9), folder, tmp_path / "keep")
    assert set(held(folder)) == {*guide(9), "My lich.build"}


@pytest.mark.parametrize(
    ("new", "there"),
    [
        (("ACT 1 - Start", "ACT 2 - Contagion"), ("ENDGAME - Bossing my own",)),
        (("ACT 1 - G",), ("Endgame - my monk",)),
        (("ACT 1 - G", "ACT 2 - G"), ("Endgame",)),
        (("ACT 1 - Lich", "ENDGAME - Lich"), ("ACT 1 - Lich Ice", "ENDGAME - Lich Ice")),
        (("ACT 1 - Lich Ice", "ENDGAME - Lich Ice"), ("ACT 1 - Lich", "ENDGAME - Lich")),
    ],
)
def test_without_a_link_a_guide_never_takes_other_builds_along(folder, tmp_path, new, there):
    files = [{f"{n}.build": build(n, link="", author="") for n in names} for names in (there, new)]
    loose(folder, files[0])
    put(files[1], folder, tmp_path / "keep")
    assert set(held(folder)) == {*files[0], *files[1]}


def test_without_a_link_or_a_title_only_the_same_stage_goes(folder, tmp_path):
    acts = {f"ACT {n}.build": build(f"ACT {n}", link="") for n in (1, 2, 3)}
    loose(folder, acts)
    changed = {"new.build": build("ACT 2", link="", floor=9)}
    put(changed, folder, tmp_path / "keep", whole=False)
    assert set(held(folder)) == {"ACT 1.build", "ACT 3.build", "new.build"}


def test_a_zip_with_a_loose_stage_of_another_guide(downloads, folder):
    b = "https://maxroll.gg/b"
    loose(folder, {f"b{n}.build": build(f"ACT {n} - B", link=b) for n in (1, 2, 3)})
    stage = loose(downloads, {"b2.build": build("ACT 2 - B", link=b, floor=9)})
    found = describe([zipped(downloads / "a.zip", GUIDE), *stage], folder)
    assert (found.replaces, found.there, found.there_titles) == (1, 3, ("B",))


def test_a_loose_stage_replaces_the_one_with_a_newer_title(folder, tmp_path):
    def named(*names, **kw):
        return {f"{n}.build": build("", link="https://maxroll.gg/x", **kw) for n in names}

    loose(folder, named("Lich - Campaign", "Lich - Endgame", "Bossing - Lich - Endgame"))
    put(named("Lich v2 - Endgame", floor=9), folder, tmp_path / "keep", whole=False)
    names = {"Lich - Campaign.build", "Lich v2 - Endgame.build", "Bossing - Lich - Endgame.build"}
    assert set(held(folder)) == names


def test_a_numbered_file_is_the_same_stage(folder, tmp_path):
    for guide in ("a", "b"):
        link = f"https://maxroll.gg/{guide}"
        put(
            {f"Lich - {s}.build": build("", link=link) for s in ("Campaign", "Endgame")},
            folder,
            tmp_path / "keep",
        )
    assert len(held(folder)) == 4
    for family in group_families(scan_folder(folder)[0]):
        assert [(s.label, s.variant) for s in family.stages] == [
            ("Campaign", None),
            ("Endgame", None),
        ]


def test_a_newer_version_without_a_stage_is_the_one_to_offer(downloads, folder, tmp_path):
    zipped(downloads / "v1.zip", GUIDE, at=1_700_000_000)
    first = next(iter(GUIDE))
    v2 = {first: build("ACT 1 - [1.0] Fake Guide Lea", floor=3)}
    zipped(downloads / "v2.zip", v2, at=1_800_000_000)
    assert [g.paths[0].name for g in find_downloads(downloads, folder)] == ["v2.zip"]
    put(v2, folder, tmp_path / "keep", at=1_800_000_000)
    assert [g.paths[0].name for g in find_downloads(downloads, folder)] == ["v2.zip"]
    (downloads / "v2.zip").unlink()
    assert find_downloads(downloads, folder) == []


@pytest.mark.parametrize("at", [-2_000_000_000, 32_000_000_000])
def test_a_date_that_cannot_be_right(downloads, folder, tmp_path, at):
    (path,) = loose(downloads, GUIDE)[:1]
    os.utime(path, (at, at))
    assert describe([path], folder).at
    put(GUIDE, folder, tmp_path / "keep", at=at)
    assert all(0 <= p.stat().st_mtime <= time.time() + 1 for p in folder.iterdir())


def test_odd_files_do_not_hide_the_good_ones(downloads, folder):
    (downloads / "deep.build").write_bytes(b"[" * 200_000)
    (downloads / "long.build").write_bytes(b'{"a": ' + b"9" * 5000 + b"}")
    zipped(downloads / "good.zip", GUIDE)
    bad = zipped(downloads / "name.zip", {"xx.txt": b"x"}).read_bytes()
    name = bad.replace(b"xx.txt", b"\xff\xfe.txt")
    flags = name.index(b"PK\x01\x02") + 8
    (downloads / "name.zip").write_bytes(name[:flags] + b"\x00\x08" + name[flags + 2 :])
    with zipfile.ZipFile(downloads / "lzma.zip", "w", zipfile.ZIP_LZMA) as zf:
        zf.writestr("a.build", build("ACT 1 - x"))
    data = bytearray((downloads / "lzma.zip").read_bytes())
    data[50:70] = b"\xff" * 20
    (downloads / "lzma.zip").write_bytes(data)
    assert [g.paths[0].name for g in find_downloads(downloads, folder)] == ["good.zip"]
    for path in downloads.iterdir():
        if path.name != "good.zip":
            with pytest.raises(GuideFileError):
                describe([path], folder)


def test_equal_names_in_a_zip_are_all_kept(downloads):
    files = {
        "a/x/T.build": build("ACT 1 - x"),
        "b/x/t.build": build("ACT 2 - x"),
        "a:b.build": build("ACT 3 - x"),
        "a?b.build": build("ACT 4 - x"),
    }
    content = read_guide_files([zipped(downloads / "a.zip", files)])
    assert len(content) == len({n.lower() for n in content}) == 4


@pytest.mark.parametrize("fails_at", [1, 2])
def test_a_failure_halfway_puts_everything_back(downloads, folder, tmp_path, monkeypatch, fails_at):
    for name, data in GUIDE.items():
        (folder / name).write_bytes(data)
    content = read_guide_files([zipped(downloads / "a.zip", newer())])
    real, calls = os.rename, []

    def rename(src, dst):
        calls.append(dst)
        if len(calls) == fails_at:
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(download.os, "rename", rename)
    with pytest.raises(GuideFileError, match="Couldn't save"):
        put(content, folder, tmp_path / "kept")
    assert held(folder) == GUIDE
