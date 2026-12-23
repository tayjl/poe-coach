import io
import sys
import threading
import time
from pathlib import Path

import pytest

from poecoach.calc.engine import (
    ILLEGAL_SLOT,
    MAX_LOG_BYTES,
    EngineClient,
    EngineError,
    rough_fallback,
)
from poecoach.calc.worker.worker import serve
from poecoach.core.models import Method, Verdict, VerdictKind

FAKE = str(Path(__file__).with_name("fake_worker.py"))


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make(clock: Clock, mode: str = "ok", **kwargs) -> EngineClient:
    kwargs.setdefault("boot_timeout", 20)
    kwargs.setdefault("op_timeout", 1.5)
    kwargs.setdefault("backoff", (1.0, 2.0, 4.0))
    return EngineClient(command=[sys.executable, FAKE, mode], clock=clock, **kwargs)


@pytest.fixture
def client(clock):
    c = make(clock)
    yield c
    c.close()


def test_roundtrip_survives_stdout_noise(client):
    # The child writes junk to fd 1 and print() before and during every reply.
    assert client.load("<xml/>") == {"Life": 100.0}
    assert client.version["pob"] == "fake"
    assert client.stats()["xml_len"] == len("<xml/>")
    assert client.eval_item("Ring 1", "Rarity: RARE")["delta"] == {"Life": 10.0}


def test_error_reply_is_an_error_but_keeps_the_worker(client, clock):
    client.load("<xml/>")
    pid = client.version["pid"]
    with pytest.raises(EngineError, match="unknown item base"):
        client.eval_item("Ring 1", "bad")
    assert client.eval_item("Ring 1", "ok")["delta"]  # no backoff, same process
    assert client.version["pid"] == pid


def test_a_refused_swap_keeps_its_code_and_the_worker(client):
    client.load("<xml/>")
    pid = client.version["pid"]
    with pytest.raises(EngineError, match="one-hand weapon") as e:
        client.eval_item("Weapon 2", "illegal")
    assert e.value.code == ILLEGAL_SLOT and client.version["pid"] == pid


def test_timeout_kills_then_restarts_after_backoff_and_reloads_build(client, clock):
    client.load("<xml/>")
    with pytest.raises(EngineError, match="timed out"):
        client.eval_item("Ring 1", "hang")
    with pytest.raises(EngineError, match="restarting; retry in 1s"):
        client.stats()
    clock.now += 1.1
    assert client.stats()["xml_len"] == len("<xml/>")  # new process got the build again


def test_crash_restarts_with_growing_backoff(client, clock):
    client.load("<xml/>")
    with pytest.raises(EngineError, match="exited"):
        client.eval_item("Ring 1", "crash")
    clock.now += 1.1
    client.stats()  # restarted fine; the failure counter resets after a good answer
    with pytest.raises(EngineError, match="exited"):
        client.eval_item("Ring 1", "crash")
    with pytest.raises(EngineError, match="retry in 1s"):  # back to the first step, not the second
        client.stats()


def test_repeated_boot_failures_double_the_delay(clock):
    c = make(clock, "bootfail")
    with pytest.raises(EngineError, match="boot failed: no lua"):
        c.stats()
    with pytest.raises(EngineError, match="retry in 1s"):
        c.stats()
    clock.now += 1.1
    with pytest.raises(EngineError, match="boot failed"):
        c.stats()
    with pytest.raises(EngineError, match="retry in 2s"):
        c.stats()
    c.close()


def test_boot_timeout(clock):
    c = make(clock, "slowboot", boot_timeout=0.5)
    with pytest.raises(EngineError, match=r"timed out after 0\.5s \(boot\)"):
        c.stats()
    c.close()


def test_missing_executable_is_an_error_not_a_crash(clock):
    c = EngineClient(command=["definitely-not-a-program.exe"], clock=clock)
    with pytest.raises(EngineError, match="cannot start"):
        c.stats()


def test_rough_fallback_sets_method_and_reason():
    v = Verdict(
        kind=VerdictKind.UPGRADE,
        method=Method.POB,
        slot="Ring 1",
        warnings=("Corrupted: it cannot be modified further.",),
        engine_version="0.26.0",
    )
    out = rough_fallback(v, EngineError("PoB worker timed out after 10s (eval_item)"))
    assert out.method is Method.ROUGH
    assert out.engine_version is None
    assert out.kind is VerdictKind.UPGRADE
    assert out.warnings[0] == v.warnings[0]
    assert out.warnings[-1] == "PoB check unavailable: PoB worker timed out after 10s (eval_item)"


def test_close_during_a_hung_op_returns_promptly_and_blocks_respawn(clock):
    c = make(clock, op_timeout=30)
    c.load("<xml/>")
    errors = []

    def hung() -> None:
        try:
            c.eval_item("Ring 1", "hang")
        except EngineError as exc:
            errors.append(exc)

    t = threading.Thread(target=hung)
    t.start()
    time.sleep(0.5)  # let the worker take the request
    start = time.monotonic()
    c.close()
    t.join(5)
    assert time.monotonic() - start < 5
    assert not t.is_alive() and len(errors) == 1
    clock.now += 100
    with pytest.raises(EngineError, match="closed"):
        c.stats()


def test_load_uses_the_longer_load_timeout(clock):
    c = make(clock, op_timeout=0.3, load_timeout=20)
    try:
        assert c.load("<xml>slow</xml>") == {"Life": 100.0}  # the fake takes 1 s to load
    finally:
        c.close()


def test_worker_that_boots_but_dies_on_every_op_keeps_backing_off(clock):
    c = make(clock, "dieonop")
    try:
        with pytest.raises(EngineError, match="exited"):
            c.load("<xml/>")
        clock.now += 1.1
        with pytest.raises(EngineError, match="exited"):
            c.load("<xml/>")  # the boot hello succeeded again, but that must not reset the count
        with pytest.raises(EngineError, match="retry in 2s"):
            c.load("<xml/>")
    finally:
        c.close()


def test_worker_log_is_appended_and_capped(tmp_path, clock):
    log = tmp_path / "worker.log"
    log.write_bytes(b"old crash\n")
    c = EngineClient(command=[sys.executable, FAKE, "ok"], clock=clock)
    c._log_path = log
    c.load("<xml/>")
    c.close()
    assert log.read_bytes().startswith(b"old crash\n")
    log.write_bytes(b"x" * (MAX_LOG_BYTES + 1))
    c = EngineClient(command=[sys.executable, FAKE, "ok"], clock=clock)
    c._log_path = log
    c.load("<xml/>")
    c.close()
    assert log.stat().st_size < MAX_LOG_BYTES


def test_serve_answers_undecodable_bytes_with_bad_request():
    out = io.BytesIO()
    serve(lambda line: line.upper(), io.BytesIO(b'\xff\xfe\n{"a"}\n'), out)
    assert out.getvalue() == b'{"ok": false, "err": "bad request"}\n{"A"}\n'


def test_close_during_boot_returns_promptly_and_leaves_no_child(clock):
    c = make(clock, "slowboot", boot_timeout=30)
    errors = []

    def boot() -> None:
        try:
            c.load("<xml/>")
        except EngineError as exc:
            errors.append(exc)

    t = threading.Thread(target=boot)
    t.start()
    deadline = time.monotonic() + 5
    while c._proc is None and time.monotonic() < deadline:
        time.sleep(0.01)
    proc = c._proc
    assert proc is not None
    time.sleep(0.3)  # inside the boot read
    start = time.monotonic()
    c.close()
    t.join(5)
    assert time.monotonic() - start < 5
    assert not t.is_alive() and len(errors) == 1 and "closed" in str(errors[0])
    assert proc.poll() is not None and c._proc is None


def test_failed_replay_after_restart_drops_the_build(clock):
    c = make(clock)
    try:
        c.load("<xml/>")
        c._command = [sys.executable, FAKE, "badload"]  # the next worker refuses the replay
        c._kill()
        with pytest.raises(EngineError, match="replay refused"):
            c.stats()
        assert c._xml is None
        c._command = [sys.executable, FAKE, "ok"]
        c._kill()  # drop the empty worker the failed replay left alive
        assert c.stats()["xml_len"] == 0  # restarted clean, no stale build replayed
    finally:
        c.close()
