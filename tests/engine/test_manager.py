import dataclasses
import hashlib
import io
import json
import threading
import urllib.error
import zipfile
from pathlib import Path

import pytest

from poecoach.core.services import EngineStatus, Services
from poecoach.engine import manager as mgr
from poecoach.engine.manager import EngineManager, load_pin

DEF_LUA = Path(mgr.__file__).parent / "_SimpleGraphic.def.lua"
DLL = b"fake lua51"
UTF8 = b"fake utf8"


def build_zip(extra: dict[str, bytes] | None = None, drop: tuple[str, ...] = ()) -> bytes:
    files = {
        "Launch.lua": b"launch",
        "manifest.xml": b"<m/>",
        "GameVersions.lua": b"gv",
        "UpdateCheck.lua": b"uc",
        "LICENSE.md": b"MIT licence text",
        "Modules/Main.lua": b"m",
        "Classes/A.lua": b"c",
        "Data/Skills/act.lua": b"d",
        "lua/dkjson.lua": b"j",
        "TreeData/1_0/tree.lua": b"t",
        "TreeData/0_1/old.lua": b"old tree",
        "lua51.dll": DLL,
        "lua-utf8.dll": UTF8,
        "Path of Building-PoE2.exe": b"exe",
        "Assets/pic.png": b"png",
    }
    files.update(extra or {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in files:
            if name not in drop:
                zf.writestr(name, files[name])
    return buf.getvalue()


class FakeResp:
    def __init__(self, data: bytes, length: int | None = None):
        self._io = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def read(self, n: int = -1) -> bytes:
        return self._io.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def make_pin(data: bytes, tag: str = "v1"):
    return dataclasses.replace(
        load_pin(),
        tag=tag,
        sha256=hashlib.sha256(data).hexdigest(),
        size=len(data),
        dll_sha256=hashlib.sha256(DLL).hexdigest(),
        utf8_sha256=hashlib.sha256(UTF8).hexdigest(),
    )


def make(tmp_path, data: bytes | None = None, tag: str = "v1", **kw):
    data = build_zip() if data is None else data
    calls = []

    def opener(req):
        calls.append(req)
        return FakeResp(data)

    m = EngineManager(tmp_path / "engine", make_pin(data, tag), opener, **kw)
    m.calls = calls
    return m


def leftovers(m: EngineManager) -> list[str]:
    return sorted(p.name for p in m.root.iterdir() if p.name.startswith("."))


def test_pin_matches_adr():
    p = load_pin()
    assert p.tag == "v0.26.0" and p.size == 421640197
    assert (
        p.extra_files["_SimpleGraphic.def.lua"] == hashlib.sha256(DEF_LUA.read_bytes()).hexdigest()
    )


def test_not_installed_makes_no_network_call(tmp_path):
    m = make(tmp_path)
    s = m.status()
    assert (s.state, s.active_version, s.previous_version) == ("not_installed", None, None)
    assert s.pinned_version == "v1" and s.download_bytes == m.pin.size
    assert m.calls == []


def test_install_ready_allow_list_and_licence(tmp_path):
    m = make(tmp_path)
    seen = []
    s = m.install(progress=lambda d, t: seen.append((d, t)))
    assert s.state == "ready" and s.active_version == "v1"
    d = m.root / "v1"
    assert (d / "Launch.lua").is_file() and (d / "Data/Skills/act.lua").is_file()
    assert (d / "LICENSE.md").read_bytes() == b"MIT licence text"
    assert (d / "TreeData/1_0/tree.lua").is_file()
    assert (d / "_SimpleGraphic.def.lua").read_bytes() == DEF_LUA.read_bytes()
    for absent in ("TreeData/0_1", "Assets", "Path of Building-PoE2.exe"):
        assert not (d / absent).exists()
    assert seen[-1] == (m.pin.size, m.pin.size)
    assert leftovers(m) == []  # zip, staging and temp dir are gone
    assert m.calls[0].get_header("User-agent").startswith("poe-coach/")
    assert json.loads((m.root / "active.json").read_text())["active"] == "v1"


def test_checksum_mismatch_refused_and_deleted(tmp_path):
    data = build_zip()
    m = make(tmp_path, data)
    m.pin = dataclasses.replace(m.pin, sha256="0" * 64)
    s = m.install()
    assert s.state == "not_installed" and "SHA-256" in s.message
    assert not (m.root / "v1").exists() and leftovers(m) == []


def test_size_mismatch_refused(tmp_path):
    m = make(tmp_path)
    m.pin = dataclasses.replace(m.pin, size=m.pin.size + 5)
    s = m.install()
    assert s.state == "not_installed" and "size" in s.message
    assert leftovers(m) == []


def test_short_body_refused(tmp_path):
    data = build_zip()
    m = make(tmp_path, data)
    m._open = lambda req: FakeResp(data[:-3], length=len(data))
    s = m.install()
    assert "incomplete" in s.message and not (m.root / "v1").exists()
    assert leftovers(m) == []


def test_zip_slip_rejected(tmp_path):
    m = make(tmp_path, build_zip({"../evil.lua": b"x"}))
    s = m.install()
    assert s.state == "not_installed" and "unsafe" in s.message
    assert not (tmp_path / "evil.lua").exists() and not (m.root.parent / "evil.lua").exists()
    assert leftovers(m) == []


def test_wrong_dll_hash_refused(tmp_path):
    m = make(tmp_path)
    m.pin = dataclasses.replace(m.pin, dll_sha256="1" * 64)
    s = m.install()
    assert s.state == "not_installed" and "lua51.dll" in s.message


def test_bad_def_lua_refused(tmp_path):
    bad = tmp_path / "def.lua"
    bad.write_text("tampered")
    m = make(tmp_path, def_lua=bad)
    s = m.install()
    assert s.state == "not_installed" and "pinned hash" in s.message


def test_missing_required_file_refused(tmp_path):
    m = make(tmp_path, build_zip(drop=("Launch.lua",)))
    s = m.install()
    assert s.state == "not_installed" and "Launch.lua" in s.message


@pytest.mark.parametrize(
    "exc",
    [urllib.error.URLError("getaddrinfo failed"), urllib.error.HTTPError("u", 503, "x", {}, None)],
)
def test_offline_or_http_error_leaves_nothing(tmp_path, exc):
    m = make(tmp_path)

    def boom(req):
        raise exc

    m._open = boom
    s = m.install()
    assert s.state == "not_installed" and "Could not download" in s.message
    assert not (m.root / "v1").exists() and leftovers(m) == []


def test_cancel_cleans_up_and_keeps_previous_state(tmp_path):
    m = make(tmp_path)
    m.install()
    m.pin = dataclasses.replace(m.pin, tag="v2")
    cancel = threading.Event()
    s = m.install(progress=lambda d, t: cancel.set(), cancel=cancel)
    assert "cancelled" in s.message
    assert s.active_version == "v1" and not (m.root / "v2").exists()
    assert leftovers(m) == []


def test_update_then_rollback(tmp_path):
    m = make(tmp_path)
    m.install()
    m.pin = dataclasses.replace(m.pin, tag="v2")
    s = m.status()
    assert s.state == "update_available" and s.active_version == "v1"
    s = m.install()
    assert (s.state, s.active_version, s.previous_version) == ("ready", "v2", "v1")
    assert (m.root / "v1").is_dir()
    s = m.rollback()
    assert (s.active_version, s.previous_version) == ("v1", "v2")
    assert s.state == "update_available"


def test_rollback_without_previous(tmp_path):
    m = make(tmp_path)
    m.install()
    s = m.rollback()
    assert s.active_version == "v1" and "no previous" in s.message


def test_pointer_written_atomically(tmp_path, monkeypatch):
    m = make(tmp_path)
    calls = []
    real = mgr.os.replace
    monkeypatch.setattr(mgr.os, "replace", lambda a, b: (calls.append(Path(b).name), real(a, b)))
    m.install()
    assert calls[-1] == "active.json"
    assert not list(m.root.glob(".active-*"))


@pytest.mark.parametrize("victim", ["lua51.dll", "Data", "LICENSE.md"])
def test_missing_file_means_broken_then_reinstall_fixes(tmp_path, victim):
    m = make(tmp_path)
    m.install()
    p = m.root / "v1" / victim
    if p.is_dir():
        import shutil

        shutil.rmtree(p)
    else:
        p.unlink()
    s = m.status()
    assert s.state == "broken" and victim in s.message and "again" in s.message
    assert m.install().state == "ready"


def test_corrupt_pointer_is_not_installed(tmp_path):
    m = make(tmp_path)
    m.root.mkdir(parents=True)
    (m.root / "active.json").write_text("{nope")
    assert m.status().state == "not_installed"


@pytest.mark.parametrize(
    "bad", ["/abs.lua", "C:/evil.lua", "C:\\evil.lua", "Data/x.lua:stream", "Data\\..\\..\\e.lua"]
)
def test_unsafe_zip_entries_refused(tmp_path, bad):
    m = make(tmp_path, build_zip({bad: b"x"}))
    s = m.install()
    assert s.state == "not_installed" and "unsafe" in s.message
    assert not (m.root / "v1").exists() and leftovers(m) == []


def test_corrupt_zip_refused(tmp_path):
    m = make(tmp_path, b"this is not a zip file")
    s = m.install()
    assert s.state == "not_installed" and "failed" in s.message
    assert not (m.root / "v1").exists() and leftovers(m) == []


def test_malformed_content_length_ignored(tmp_path):
    data = build_zip()
    m = make(tmp_path, data)

    def opener(req):
        r = FakeResp(data)
        r.headers = {"Content-Length": "12 bytes"}
        return r

    m._open = opener
    assert m.install().state == "ready"


def test_not_enough_disk_space(tmp_path, monkeypatch):
    m = make(tmp_path)
    usage = type("U", (), {"free": 10 * 1048576})()
    monkeypatch.setattr(mgr.shutil, "disk_usage", lambda p: usage)
    s = m.install()
    assert s.state == "not_installed" and "free disk space" in s.message and "MiB" in s.message
    assert m.calls == [] and leftovers(m) == []


@pytest.mark.parametrize("value", [5, ["v1"], "../outside", "C:\\x", "", None])
def test_pointer_with_bad_values_is_ignored(tmp_path, value):
    m = make(tmp_path)
    m.root.mkdir(parents=True)
    (m.root / "active.json").write_text(json.dumps({"active": value, "previous": value}))
    s = m.status()
    assert (s.state, s.active_version, s.previous_version) == ("not_installed", None, None)


@pytest.mark.parametrize("fail_on", ["staging", "pointer"])
def test_failed_reinstall_keeps_old_engine_working(tmp_path, monkeypatch, fail_on):
    m = make(tmp_path)
    assert m.install().state == "ready"
    marker = m.root / "v1" / "marker.txt"
    marker.write_text("old install")
    real = mgr.os.replace

    def flaky(src, dst):
        if (fail_on == "staging" and Path(src).name.startswith(".staging")) or (
            fail_on == "pointer" and Path(dst).name == "active.json"
        ):
            raise PermissionError("locked by antivirus")
        return real(src, dst)

    monkeypatch.setattr(mgr.os, "replace", flaky)
    s = m.install()
    assert "install failed" in s.message
    monkeypatch.undo()
    assert marker.read_text() == "old install"  # the old folder is back, untouched
    assert (s.state, s.active_version) == ("ready", "v1")
    assert json.loads((m.root / "active.json").read_text())["active"] == "v1"
    assert leftovers(m) == []


def test_reinstall_replaces_folder_and_drops_old_copy(tmp_path):
    m = make(tmp_path)
    m.install()
    (m.root / "v1" / "stale.txt").write_text("x")
    assert m.install().state == "ready"
    assert not (m.root / "v1" / "stale.txt").exists() and leftovers(m) == []


def test_second_install_while_busy_is_refused(tmp_path):
    m = make(tmp_path)
    m.install()
    m.calls.clear()
    assert m._busy.acquire(blocking=False)
    try:
        assert "already running" in m.install().message
        assert "download is running" in m.rollback().message
    finally:
        m._busy.release()
    assert m.calls == []


def test_crash_leftovers_are_swept_on_install(tmp_path):
    m = make(tmp_path)
    m.root.mkdir(parents=True)
    (m.root / ".download-abc").mkdir()
    (m.root / ".download-abc" / "big.zip").write_bytes(b"x")
    (m.root / ".staging-v1").mkdir()
    (m.root / ".active-zz.tmp").write_text("{}")
    assert m.install().state == "ready"
    assert leftovers(m) == []


def test_interrupted_swap_is_restored(tmp_path):
    m = make(tmp_path)
    m.install()
    (m.root / "v1").rename(m.root / ".old-v1")  # crash between the two renames
    m._sweep()
    assert (m.root / "v1" / "Launch.lua").is_file() and leftovers(m) == []


def test_stalled_read_fails_cleanly(tmp_path):
    class Stalled(FakeResp):
        def read(self, n=-1):
            raise TimeoutError("timed out")

    m = make(tmp_path)
    m._open = lambda req: Stalled(b"x", length=m.pin.size)
    s = m.install()
    assert s.state == "not_installed" and "Could not download" in s.message
    assert leftovers(m) == []


def test_download_timeout_is_short(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        mgr.urllib.request, "urlopen", lambda req, timeout: seen.update(timeout=timeout)
    )
    mgr._urlopen(object())
    assert seen["timeout"] <= 10


def test_failing_swap_restore_does_not_block_install(tmp_path, monkeypatch):
    m = make(tmp_path)
    m.install()
    (m.root / "v1").rename(m.root / ".old-v1")

    def locked(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(mgr.os, "replace", locked)
    m._sweep()  # must not raise
    assert (m.root / ".old-v1").is_dir()
    monkeypatch.undo()
    assert m.install().state == "ready"


def test_prune_only_touches_version_folders(tmp_path):
    m = make(tmp_path)
    m.root.mkdir(parents=True)
    (m.root / "v0.1").mkdir()
    (m.root / "Documents").mkdir()
    m.install()
    assert not (m.root / "v0.1").exists() and (m.root / "Documents").is_dir()


# -- facade ---------------------------------------------------------------------------


@pytest.fixture
def svc(tmp_path):
    s = Services(
        db_path=tmp_path / "c.db", client_log=tmp_path / "none.txt", engine_root=tmp_path / "eng"
    )
    data = build_zip()
    s._engine = make(tmp_path, data)
    s._engine.root = tmp_path / "eng"
    s._write_tree_layout = lambda: None  # the fake engine can't boot a worker
    yield s
    s.close()


def test_services_contract(tmp_path, svc):
    st = svc.engine_status()
    assert isinstance(st, EngineStatus)
    assert [f.name for f in dataclasses.fields(st)] == [
        "state",
        "active_version",
        "pinned_version",
        "download_bytes",
        "previous_version",
        "message",
    ]
    assert st.state == "not_installed"
    st = svc.install_engine(progress=lambda d, t: None, cancel=threading.Event())
    assert st.state == "ready" and st.active_version == "v1"
    row = svc._db.execute("SELECT version, active FROM engine_installs").fetchall()
    assert [tuple(r) for r in row] == [("v1", 1)]
    svc._engine.pin = dataclasses.replace(svc._engine.pin, tag="v2")
    assert svc.engine_status().state == "update_available"
    assert svc.install_engine().active_version == "v2"
    assert svc.rollback_engine().active_version == "v1"
    rows = svc._db.execute("SELECT version FROM engine_installs WHERE active = 1").fetchall()
    assert [r[0] for r in rows] == ["v1"]


def test_services_install_failure_does_not_raise(tmp_path, svc):
    def boom(req):
        raise urllib.error.URLError("offline")

    svc._engine._open = boom
    st = svc.install_engine()
    assert st.state == "not_installed" and "Could not download" in st.message
    assert svc._db.execute("SELECT count(*) FROM engine_installs").fetchone()[0] == 0


def test_install_finishing_after_close_skips_db_write(tmp_path, svc):
    svc.close()
    st = svc.install_engine()  # must not raise sqlite3.ProgrammingError
    assert st.state == "ready" and st.active_version == "v1"
