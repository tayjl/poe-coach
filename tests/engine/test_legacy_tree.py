"""Legacy 0.5 passive tree add-on: one Range request into the release zip, verified, atomic."""

import dataclasses
import errno
import hashlib
import io
import threading
import types
import urllib.error
import zipfile

import pytest
from test_manager import FakeResp, build_zip, make_pin

from poecoach.core.services import Services
from poecoach.engine.manager import (
    EngineManager,
    LegacyTreeCancelled,
    LegacyTreeError,
    LegacyTreePin,
    load_pin,
)

TREE = b"return {nodes = {}}\n" * 500
PATH = "TreeData/0_5/tree.lua"


def zip_with_tree(tree: bytes = TREE, method: int = zipfile.ZIP_DEFLATED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", b"x" * 1000)  # so the entry does not sit at offset 0
        zf.writestr(zipfile.ZipInfo(PATH), tree, compress_type=method)
        zf.writestr("z.txt", b"y" * 1000)
    data = buf.getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        info = zf.getinfo(PATH)
    lt = LegacyTreePin(
        "0_5",
        PATH,
        info.header_offset,
        info.compress_size,
        info.compress_type,
        info.file_size,
        hashlib.sha256(tree).hexdigest(),
    )
    return data, lt


class RangeResp(FakeResp):
    def __init__(self, data: bytes, status: int = 206):
        super().__init__(data)
        self.status = status


def make_manager(tmp_path, zdata, lt, *, ready=True, status=206):
    full = build_zip()
    calls = []

    def opener(req):
        if "Range" not in req.headers:  # the engine install itself
            return FakeResp(full)
        calls.append(req)
        a, b = req.headers["Range"].removeprefix("bytes=").split("-")
        return RangeResp(zdata[int(a) : int(b) + 1], status)

    pin = dataclasses.replace(make_pin(full), legacy_tree=lt)
    m = EngineManager(tmp_path / "engine", pin, opener)
    m.calls = calls  # type: ignore[attr-defined]
    if ready:
        assert m.install().state == "ready"
    return m


def tree_file(m):
    return m.root / m.pin.tag / PATH


def test_pin_has_the_real_legacy_tree():
    lt = load_pin().legacy_tree
    assert lt and lt.path == PATH and lt.extracted_size == 3002470 and lt.compression == 8
    assert len(lt.sha256) == 64


def test_load_pin_without_the_section_still_works(tmp_path):
    text = (load_pin.__globals__["_HERE"] / "pin.toml").read_text(encoding="utf-8")
    p = tmp_path / "pin.toml"
    p.write_text(text.split("[legacy_tree]")[0], encoding="utf-8")
    assert load_pin(p).legacy_tree is None


@pytest.mark.parametrize("method", [zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED])
def test_install_writes_the_verified_file(tmp_path, method):
    zdata, lt = zip_with_tree(method=method)
    m = make_manager(tmp_path, zdata, lt)
    assert m.legacy_tree_status() == "not_installed"
    seen = []
    assert m.install_legacy_tree(progress=lambda d, t: seen.append((d, t))) == "installed"
    assert tree_file(m).read_bytes() == TREE
    assert m.legacy_tree_status() == "installed"
    assert seen and seen[-1][0] <= seen[-1][1]
    # one ranged request, honest UA
    (req,) = m.calls
    assert req.headers["Range"].startswith(f"bytes={lt.local_header_offset}-")
    assert req.headers["User-agent"].startswith("poe-coach/")
    assert not [p for p in tree_file(m).parent.iterdir() if p.name != "tree.lua"]


def test_bad_hash_is_refused_and_nothing_is_written(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, dataclasses.replace(lt, sha256="0" * 64))
    with pytest.raises(LegacyTreeError, match="SHA-256") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "hash"
    assert not (m.root / m.pin.tag / "TreeData" / "0_5").exists()
    assert m.legacy_tree_status() == "not_installed"


def test_wrong_offset_is_refused(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, dataclasses.replace(lt, local_header_offset=5))
    with pytest.raises(LegacyTreeError):
        m.install_legacy_tree()
    assert not tree_file(m).exists()


def test_server_ignoring_range_is_refused(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt, status=200)
    with pytest.raises(LegacyTreeError, match="range") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "range"
    assert not tree_file(m).exists()


def test_truncated_download_is_refused(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata[: lt.local_header_offset + 60], lt)
    with pytest.raises(LegacyTreeError, match="incomplete") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "network"
    assert not tree_file(m).exists()


def test_cancel_writes_nothing(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(LegacyTreeCancelled):
        m.install_legacy_tree(cancel=cancel)
    assert not tree_file(m).exists()


def test_network_failure_is_a_clear_error(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)

    def boom(req):
        raise urllib.error.URLError("offline")

    m._open = boom
    with pytest.raises(LegacyTreeError, match="Could not download") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "network"


def test_failed_write_keeps_the_previous_file_and_leaves_no_temp(tmp_path, monkeypatch):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    m.install_legacy_tree()
    monkeypatch.setattr("poecoach.engine.manager.os.replace", _raise_oserror)
    with pytest.raises(LegacyTreeError, match="failed") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "locked"
    monkeypatch.undo()
    assert tree_file(m).read_bytes() == TREE
    assert [p.name for p in tree_file(m).parent.iterdir()] == ["tree.lua"]


def _raise_oserror(*a, **k):
    e = OSError("locked")
    e.winerror = 32  # sharing violation
    raise e


def _raiser(**attrs):
    def raise_it(*a, **k):
        e = OSError("boom")
        for k_, v in attrs.items():
            setattr(e, k_, v)
        raise e

    return raise_it


_FS_CASES = [
    ({"winerror": 32}, "locked"),
    ({"winerror": 33}, "locked"),
    ({"errno": errno.EBUSY}, "locked"),
    ({"errno": errno.ENOSPC}, "disk"),
    ({"errno": errno.EACCES}, "fs"),
    ({}, "fs"),
]


@pytest.mark.parametrize(("attrs", "kind"), _FS_CASES)
def test_install_oserror_kinds(tmp_path, monkeypatch, attrs, kind):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    monkeypatch.setattr("poecoach.engine.manager.os.replace", _raiser(**attrs))
    with pytest.raises(LegacyTreeError) as ei:
        m.install_legacy_tree()
    assert ei.value.kind == kind


@pytest.mark.parametrize(("attrs", "kind"), _FS_CASES)
def test_remove_oserror_kinds(tmp_path, monkeypatch, attrs, kind):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    m.install_legacy_tree()
    monkeypatch.setattr("pathlib.Path.unlink", _raiser(**attrs))
    with pytest.raises(LegacyTreeError) as ei:
        m.remove_legacy_tree()
    assert ei.value.kind == kind


def test_low_disk_space_is_refused(tmp_path, monkeypatch):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    monkeypatch.setattr(
        "poecoach.engine.manager.shutil.disk_usage",
        lambda p: types.SimpleNamespace(free=10),
    )
    with pytest.raises(LegacyTreeError, match="disk space") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "disk"
    assert m.calls == []


def test_status_without_an_engine_is_unavailable(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt, ready=False)
    assert m.legacy_tree_status() == "unavailable"
    with pytest.raises(LegacyTreeError, match="engine") as ei:
        m.install_legacy_tree()
    assert ei.value.kind == "unavailable"
    assert m.remove_legacy_tree() == "unavailable"


def test_install_and_remove_refuse_while_busy_without_reading_the_pointer(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    m._busy.acquire()

    def no_peek():
        raise AssertionError("active tag read before the lock was taken")

    m._pointer = no_peek
    for call in (m.install_legacy_tree, m.remove_legacy_tree):
        with pytest.raises(LegacyTreeError) as ei:
            call()
        assert ei.value.kind == "busy"
    assert m.calls == []


def test_remove_reports_a_locked_file(tmp_path, monkeypatch):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    m.install_legacy_tree()
    monkeypatch.setattr("pathlib.Path.unlink", _raise_oserror)
    with pytest.raises(LegacyTreeError) as ei:
        m.remove_legacy_tree()
    assert ei.value.kind == "locked"
    assert not m._busy.locked()
    monkeypatch.undo()
    assert m.legacy_tree_status() == "installed"


def test_remove_and_per_version_scope(tmp_path):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    m.install_legacy_tree()
    # a newer engine version starts without the add-on; rollback finds the old one intact
    m.pin = dataclasses.replace(m.pin, tag="v2")
    assert m.install().state == "ready"
    assert m.legacy_tree_status() == "not_installed"
    m.rollback()
    assert m.legacy_tree_status() == "installed"
    assert m.remove_legacy_tree() == "not_installed"
    assert not tree_file(m).exists()
    assert (m.root / "v1" / "TreeData" / "1_0" / "tree.lua").exists()  # the engine is untouched


def _services(tmp_path, m):
    s = Services(
        db_path=tmp_path / "c.db", client_log=tmp_path / "none.txt", engine_root=tmp_path / "eng"
    )
    s._engine = m
    return s


def test_services_cancel_has_no_message(tmp_path):
    zdata, lt = zip_with_tree()
    s = _services(tmp_path, make_manager(tmp_path, zdata, lt))
    try:
        s.record_legacy_tree_consent()
        cancel = threading.Event()
        cancel.set()
        assert s.install_legacy_tree(cancel=cancel) == ("not_installed", None)
    finally:
        s.close()


def test_services_maps_failures_to_plain_messages(tmp_path, monkeypatch):
    zdata, lt = zip_with_tree()
    m = make_manager(tmp_path, zdata, lt)
    s = _services(tmp_path, m)
    try:
        s.record_legacy_tree_consent()
        good_pin, good_open = m.pin, m._open
        m.pin = dataclasses.replace(good_pin, legacy_tree=dataclasses.replace(lt, sha256="0" * 64))
        assert s.install_legacy_tree() == (
            "not_installed",
            "The download didn't match the expected file, so nothing was installed.",
        )
        m.pin = good_pin
        m._busy.acquire()
        assert s.install_legacy_tree() == (
            "not_installed",
            "Another engine download is running. Try again when it finishes.",
        )
        m._busy.release()
        monkeypatch.setattr(
            "poecoach.engine.manager.shutil.disk_usage",
            lambda p: types.SimpleNamespace(free=10),
        )
        assert s.install_legacy_tree() == ("not_installed", "Not enough disk space.")
        monkeypatch.undo()

        def boom(req):
            raise urllib.error.URLError("offline")

        m._open = boom
        assert s.install_legacy_tree() == (
            "not_installed",
            "Couldn't reach GitHub. Check your connection and try again.",
        )
        m._open = good_open
        assert s.install_legacy_tree() == ("installed", None)
        monkeypatch.setattr("pathlib.Path.unlink", _raise_oserror)
        assert s.remove_legacy_tree() == ("installed", "Close any open build and try again.")
        monkeypatch.setattr("pathlib.Path.unlink", _raiser())
        assert s.remove_legacy_tree() == (
            "installed",
            "Couldn't write the file. Check disk space and folder permissions.",
        )
    finally:
        s.close()


def test_services_requires_consent_then_installs(tmp_path):
    zdata, lt = zip_with_tree()
    s = _services(tmp_path, make_manager(tmp_path, zdata, lt))
    try:
        assert s.legacy_tree_status() == "not_installed"
        assert s.install_legacy_tree() == ("not_installed", "Confirm the warning first.")
        assert not tree_file(s._engine).exists() and s._engine.calls == []
        s.record_legacy_tree_consent()
        row = s._db.execute("SELECT key, granted FROM consents").fetchall()
        assert [tuple(r) for r in row] == [("legacy_tree_0_5", 1)]
        s.record_legacy_tree_consent()  # idempotent
        assert s.install_legacy_tree() == ("installed", None)
        assert s.legacy_tree_status() == "installed"
        assert s.remove_legacy_tree() == ("not_installed", None)
    finally:
        s.close()
