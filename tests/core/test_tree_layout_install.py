"""Services: the layout is written at the end of an install, and log lines keep the engine alive."""

import types

import pytest

from poecoach.calc.engine import EngineClient, EngineError
from poecoach.core import services as services_mod
from poecoach.core.services import Services
from poecoach.tree.layout import layout_path, layout_stamp


class Source:
    closed = 0

    def __init__(self, fail=False):
        self.fail = fail

    def tree(self, version="1_0"):
        if self.fail:
            raise EngineError("worker would not start")
        return {
            "version": version,
            "nodes": [],
            "edges": [],
            "arcs": [],
            "groups": {},
            "bounds": [0, 0, 1, 1],
        }

    def close(self):
        Source.closed += 1


@pytest.fixture
def svc(tmp_path):
    log = tmp_path / "Client.txt"
    log.write_text("", encoding="utf-8")
    s = Services(db_path=tmp_path / "c.db", client_log=log, engine_root=tmp_path / "eng")
    status = types.SimpleNamespace(state="ready", active_version="v1")
    s._engine = types.SimpleNamespace(status=lambda: status, root=tmp_path / "eng")
    yield s
    s.close()


def test_install_writes_the_layout_next_to_the_engine_folder(svc, tmp_path, monkeypatch):
    monkeypatch.setattr(EngineClient, "from_manager", classmethod(lambda cls, m, **kw: Source()))
    Source.closed = 0
    svc._write_tree_layout()
    assert layout_stamp(layout_path(tmp_path / "data", "1_0")) == "v1"
    assert Source.closed == 1  # the short-lived worker is stopped, not left running


def test_the_old_client_is_stopped_first_so_only_one_worker_exists(svc, monkeypatch):
    order = []
    old = types.SimpleNamespace(close=lambda: order.append("old closed"))
    svc._client, svc._loaded = old, ("x", False)
    monkeypatch.setattr(
        EngineClient,
        "from_manager",
        classmethod(lambda cls, m, **kw: order.append("new started") or Source()),
    )
    svc._write_tree_layout()
    assert order == ["old closed", "new started"]
    assert svc._client is None and svc._loaded is None


def test_a_layout_failure_is_logged_not_raised(svc, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(
        EngineClient, "from_manager", classmethod(lambda cls, m, **kw: Source(fail=True))
    )
    svc._write_tree_layout()
    assert not layout_path(tmp_path / "data", "1_0").exists()
    assert "tree layout not written" in caplog.text


def test_install_and_rollback_call_it_only_when_the_engine_changed(svc, monkeypatch):
    calls = []
    monkeypatch.setattr(svc, "_write_tree_layout", lambda: calls.append(1))
    monkeypatch.setattr(svc, "_record_engine", lambda v: None)
    versions = iter(["v1", "v2", "v2"])  # active before / after, per call
    svc._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version=next(versions)),
        install=lambda p, c: types.SimpleNamespace(active_version="v2"),
        rollback=lambda: types.SimpleNamespace(active_version="v2"),
    )
    svc.install_engine()  # v1 -> v2
    assert calls == [1]
    versions = iter(["v2"])
    svc.rollback_engine()  # v2 -> v2: nothing changed
    assert calls == [1]


def test_new_log_bytes_touch_a_running_client_only(svc, tmp_path, monkeypatch):
    touched = []
    svc._client = types.SimpleNamespace(touch=lambda: touched.append(1), close=lambda: None)
    svc.tick()
    assert touched == []  # nothing new in the log
    with (tmp_path / "Client.txt").open("a", encoding="utf-8") as f:
        f.write("2026/12/20 10:00:00 1 abc [INFO Client 1] some line that is not an event\n")
    svc.tick()
    assert touched == [1]
    svc.tick()
    assert touched == [1]  # a quiet tick is not activity


def test_no_client_means_no_engine_is_started_by_a_log_line(svc, tmp_path, monkeypatch):
    monkeypatch.setattr(services_mod, "EngineClient", None)  # any construction would blow up
    with (tmp_path / "Client.txt").open("a", encoding="utf-8") as f:
        f.write("2026/12/20 10:00:00 1 abc [INFO Client 1] line\n")
    svc.tick()
    assert svc._client is None


def test_idle_timeout_comes_from_the_setting(svc, monkeypatch):
    seen = {}
    manager = types.SimpleNamespace(status=lambda: types.SimpleNamespace(state="ready"))
    svc._engine = manager

    def fake(cls, m, **kw):
        seen.update(kw)
        return Source()

    monkeypatch.setattr(EngineClient, "from_manager", classmethod(fake))
    svc.set_setting("engine.idle_timeout_s", 120)
    svc._engine_client(120.0)
    assert seen == {"idle_timeout": 120.0}


def _engine_calls(monkeypatch, fail=False) -> list[int]:
    calls: list[int] = []

    def start(cls, m, **kw):
        calls.append(1)
        return Source(fail=fail)

    monkeypatch.setattr(EngineClient, "from_manager", classmethod(start))
    return calls


def test_a_missing_layout_is_made_once(svc, tmp_path, monkeypatch):
    calls = _engine_calls(monkeypatch)
    assert svc.ensure_tree_layout() is True
    assert layout_stamp(layout_path(tmp_path / "data", "1_0")) == "v1"
    assert svc.ensure_tree_layout() is False
    assert calls == [1]


def test_a_current_layout_starts_no_engine(svc, monkeypatch):
    calls = _engine_calls(monkeypatch)
    svc._write_tree_layout()
    svc._layout_tried = None  # as after a restart
    assert svc.ensure_tree_layout() is False
    assert calls == [1]


@pytest.mark.parametrize("old", ['{"schema":"poecoach/tree-layout/1","engine":"v1"}', "broken"])
def test_an_old_or_broken_layout_is_written_again(svc, tmp_path, monkeypatch, old):
    path = layout_path(tmp_path / "data", "1_0")
    path.parent.mkdir()
    path.write_text(old, encoding="utf-8")
    calls = _engine_calls(monkeypatch)
    assert svc.ensure_tree_layout() is True
    assert svc.tree_layout() is not None and calls == [1]


def test_a_failed_export_is_not_repeated(svc, monkeypatch):
    calls = _engine_calls(monkeypatch, fail=True)
    assert svc.ensure_tree_layout() is False
    assert svc.ensure_tree_layout() is False
    assert calls == [1]


def test_without_an_engine_nothing_is_started(svc, tmp_path, monkeypatch):
    calls = _engine_calls(monkeypatch)
    svc._engine = types.SimpleNamespace(
        status=lambda: types.SimpleNamespace(active_version=None), root=tmp_path / "eng"
    )
    assert svc.ensure_tree_layout() is False
    assert calls == []


def test_start_up_does_not_export_and_a_page_refresh_does(svc, monkeypatch):
    calls = _engine_calls(monkeypatch)
    assert svc.tick() is False and svc.page_data() is not None
    assert calls == []
    svc.create_pair("TestLich", activate=True)
    svc.refresh_page_data()
    svc.refresh_page_data()
    assert calls == [1]
    assert svc.page_data().tree.read_only == "no_build"
