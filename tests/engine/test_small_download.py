"""The small engine download: joined ranges into the release zip, every file checked."""

import dataclasses
import hashlib
import io
import json
import threading
import urllib.error
import zipfile

import pytest
from test_legacy_tree import RangeResp
from test_manager import FakeResp, leftovers, make_pin

from poecoach.engine import manager as mgr
from poecoach.engine.manager import EngineFile, EngineFiles, EngineManager, load_files, load_pin

FILES = {
    "Launch.lua": b"launch " * 50,
    "LICENSE.md": b"MIT licence text",
    "Data/Skills/act.lua": b"skill " * 400,
    "Data/Skills/icons.dds.zst": b"i" * 100,  # small gap: fetched with its neighbours, not kept
    "Modules/Main.lua": b"main",
    "TreeData/0_1/old.lua": bytes(range(256)) * 600,  # 150 kB we don't want: splits the ranges
    "TreeData/1_0/tree.lua": b"tree " * 100,
    "TreeData/1_0/art.png": b"p" * 50,
    "lua51.dll": b"fake lua51",
    "lua-utf8.dll": b"fake utf8",
}


def make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in FILES.items():
            stored = name.startswith("TreeData/0_1") or name == "LICENSE.md"
            zf.writestr(name, data, zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def list_files(data: bytes, pin) -> EngineFiles:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        files = tuple(
            EngineFile(
                i.filename,
                i.header_offset,
                i.compress_size,
                i.compress_type,
                i.file_size,
                hashlib.sha256(zf.read(i)).hexdigest(),
            )
            for i in zf.infolist()
            if pin.wants(i.filename)
        )
    return EngineFiles(pin.tag, pin.sha256, pin.size, files)


def make(tmp_path, change=None, status=206):
    """`change(n, body)` edits the body of the n-th ranged request (from 1)."""
    data = make_zip()
    pin = make_pin(data)
    pin = dataclasses.replace(pin, files=list_files(data, pin))
    ranged, whole = [], []

    def opener(req):
        if "Range" not in req.headers:
            whole.append(req)
            return FakeResp(data)
        ranged.append(req)
        if status != 206:
            return RangeResp(data, status)
        a, b = req.headers["Range"].removeprefix("bytes=").split("-")
        body = data[int(a) : int(b) + 1]
        return RangeResp(change(len(ranged), body) if change else body)

    m = EngineManager(tmp_path / "engine", pin, opener)
    m.ranged, m.whole = ranged, whole
    return m


def nothing_installed(m) -> bool:
    return not (m.root / m.pin.tag).exists() and leftovers(m) == []


def flip(body: bytes) -> bytes:
    """One damaged byte inside the first entry's data."""
    return body[:45] + bytes([body[45] ^ 0xFF]) + body[46:]


def test_the_shipped_list_matches_the_pin():
    pin, files = load_pin(), load_files()
    assert (files.tag, files.zip_sha256, files.zip_size) == (pin.tag, pin.sha256, pin.size)
    names = [f.path for f in files.files]
    assert len(names) == len(set(names)) == 1277
    assert all(pin.wants(n) and mgr._safe_name(n) == n for n in names)
    by_name = {f.path: f for f in files.files}
    assert by_name[pin.dll].sha256 == pin.dll_sha256
    assert by_name[pin.utf8_dll].sha256 == pin.utf8_sha256
    assert pin.licence_file in by_name and "Launch.lua" in by_name
    assert all(f.end <= pin.size for f in files.files)
    assert len(files.ranges) == 8 and files.download_bytes == 5598106


def test_neighbours_share_a_request_and_only_wanted_files_are_written(tmp_path):
    m = make(tmp_path)
    seen = []
    assert m.status().download_bytes == m.pin.files.download_bytes < m.pin.size
    s = m.install(progress=lambda d, t: seen.append((d, t)))
    assert s.state == "ready" and leftovers(m) == []
    assert len(m.ranged) == 2 and m.whole == []
    assert all(r.get_header("User-agent").startswith("poe-coach/") for r in m.ranged)
    d = m.root / "v1"
    written = {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()}
    wanted = {n for n in FILES if m.pin.wants(n)}
    assert written == wanted | {"_SimpleGraphic.def.lua"}
    assert "TreeData/1_0/art.png" not in wanted and "Data/Skills/icons.dds.zst" not in wanted
    assert all((d / n).read_bytes() == FILES[n] for n in wanted)
    total = m.pin.files.download_bytes
    assert seen == sorted(seen) and seen[-1] == (total, total)


def test_a_range_damaged_once_is_fetched_again(tmp_path):
    m = make(tmp_path, change=lambda n, body: flip(body) if n == 1 else body)
    assert m.install().state == "ready"
    assert len(m.ranged) == 3


def test_a_damaged_range_is_refused_and_the_full_zip_offered_with_its_size(tmp_path):
    m = make(tmp_path, change=lambda n, body: flip(body))
    s = m.install()
    assert s.state == "not_installed" and "full download" in s.message and "MiB" in s.message
    assert len(m.ranged) == 2 and m.whole == [] and nothing_installed(m)
    assert s.download_bytes == m.pin.size


def test_a_wrong_hash_in_the_second_range_leaves_nothing(tmp_path):
    m = make(tmp_path)
    files = tuple(
        dataclasses.replace(f, sha256="0" * 64) if f.path == "lua-utf8.dll" else f
        for f in m.pin.files.files
    )
    m.pin = dataclasses.replace(m.pin, files=dataclasses.replace(m.pin.files, files=files))
    assert m.install().state == "not_installed" and nothing_installed(m)


def test_server_ignoring_range_needs_a_second_yes_for_the_full_zip(tmp_path):
    m = make(tmp_path, status=200)
    s = m.install()
    assert s.state == "not_installed" and "full download" in s.message
    assert len(m.ranged) == 1 and m.whole == [] and nothing_installed(m)  # never by itself
    assert m.status().download_bytes == m.pin.size  # what the button now says
    assert m.install().state == "ready" and len(m.whole) == 1
    assert not (m.root / "v1" / "TreeData/1_0/art.png").exists()


def test_a_refused_range_offers_the_full_zip_too(tmp_path):
    m = make(tmp_path)

    def refuse(req):
        raise urllib.error.HTTPError(req.full_url, 416, "Range Not Satisfiable", {}, None)

    m._open = refuse
    s = m.install()
    assert "full download" in s.message and s.download_bytes == m.pin.size and nothing_installed(m)


def test_a_short_range_is_a_connection_problem_not_a_reason_for_the_full_zip(tmp_path):
    m = make(tmp_path, change=lambda n, body: body[:-3])
    s = m.install()
    assert "incomplete" in s.message and nothing_installed(m)
    assert s.download_bytes == m.pin.files.download_bytes


def test_cancel_between_ranges(tmp_path):
    m = make(tmp_path)
    cancel = threading.Event()
    s = m.install(progress=lambda d, t: cancel.set(), cancel=cancel)
    assert s.message == "Download cancelled." and s.state == "not_installed"
    assert len(m.ranged) == 1 and nothing_installed(m)


def test_offline_leaves_nothing(tmp_path):
    m = make(tmp_path)

    def boom(req):
        raise urllib.error.URLError("offline")

    m._open = boom
    s = m.install()
    assert "Could not download" in s.message and nothing_installed(m)
    assert s.download_bytes == m.pin.files.download_bytes


def test_another_file_in_the_header_is_refused(tmp_path):
    m = make(tmp_path, change=lambda n, body: body.replace(b"Launch.lua", b"Launch.lub"))
    assert m.install().state == "not_installed" and nothing_installed(m)


@pytest.mark.parametrize("bad", ["../evil.lua", "C:/evil.lua", "/evil.lua", "a.lua:stream"])
def test_unsafe_path_in_the_list_is_refused_before_any_request(tmp_path, bad):
    m = make(tmp_path)
    first, *rest = m.pin.files.files
    files = (*rest, dataclasses.replace(first, path=bad))
    m.pin = dataclasses.replace(m.pin, files=dataclasses.replace(m.pin.files, files=files))
    s = m.install()
    assert "unsafe" in s.message and m.ranged == [] and nothing_installed(m)


def test_unpacking_stops_at_the_pinned_size():
    data = make_zip()
    f = next(f for f in list_files(data, make_pin(data)).files if f.path == "Data/Skills/act.lua")
    small = dataclasses.replace(f, extracted_size=10)
    with pytest.raises(mgr._RangeError, match="SHA-256"):
        mgr.read_entry(data[f.local_header_offset : f.end], small)


@pytest.mark.parametrize("field, value", [("tag", "v9"), ("zip_sha256", "0" * 64)])
def test_a_list_for_another_release_is_not_used(tmp_path, field, value):
    """The pin decides: the size shown and the download are then the full zip's."""
    m = make(tmp_path)
    m.pin = dataclasses.replace(m.pin, files=dataclasses.replace(m.pin.files, **{field: value}))
    assert m.status().download_bytes == m.pin.size
    assert m.install().state == "ready"
    assert m.ranged == [] and len(m.whole) == 1


def test_disk_check_uses_the_small_sizes(tmp_path, monkeypatch):
    m = make(tmp_path)
    need = m.pin.files.download_bytes + m.pin.files.extracted_bytes
    for free, state in ((need - 1, "not_installed"), (need, "ready")):
        usage = type("U", (), {"free": free})()
        monkeypatch.setattr(mgr.shutil, "disk_usage", lambda p, u=usage: u)
        assert m.install().state == state


def test_an_engine_installed_from_the_whole_zip_stays_ready(tmp_path):
    m = make(tmp_path)
    m._full_zip = True
    assert m.install().state == "ready"
    art = m.root / "v1" / "TreeData/1_0/art.png"  # older versions of the app kept the art
    art.write_bytes(b"p")
    new = EngineManager(m.root, m.pin, m._open)
    assert new.status().state == "ready" and art.exists() and m.ranged == []
    assert json.loads((m.root / "active.json").read_text())["active"] == "v1"
