"""Idle shutdown of the PoB worker: a fake clock for the rule, one real timer for the wiring."""

import time

import pytest
from test_engine_client import Clock, make

from poecoach.calc.engine import IDLE_TIMEOUT


@pytest.fixture
def clock() -> Clock:
    return Clock()


def alive(client) -> bool:
    return client._proc is not None and client._proc.poll() is None


def test_default_idle_timeout_is_ten_minutes():
    assert IDLE_TIMEOUT == 600.0


def test_exits_after_the_timeout_and_restarts_with_the_build(clock):
    c = make(clock, idle_timeout=600)
    try:
        c.load("<xml/>")
        first_pid = c.version["pid"]
        clock.now += 599
        c._idle_check()
        assert alive(c)  # one second short

        clock.now += 2
        c._idle_check()
        assert not alive(c) and c._idle_timer is None

        # no backoff: the next op restarts the worker and replays the build
        assert c.stats()["xml_len"] == len("<xml/>")
        assert alive(c) and c.version["pid"] != first_pid
    finally:
        c.close()


def test_an_op_or_a_log_line_postpones_the_exit(clock):
    c = make(clock, idle_timeout=600)
    try:
        c.load("<xml/>")
        clock.now += 500
        c.touch()  # a Client.txt line
        clock.now += 500
        c._idle_check()
        assert alive(c)  # 500 s since the log line, 1000 s since the load
        assert c._idle_timer is not None  # re-armed for the rest

        clock.now += 50
        c.stats()  # an engine op
        clock.now += 599
        c._idle_check()
        assert alive(c)
        clock.now += 2
        c._idle_check()
        assert not alive(c)
    finally:
        c.close()


def test_touch_never_starts_the_worker(clock):
    c = make(clock, idle_timeout=600)
    try:
        c.touch()
        assert c._proc is None and c._idle_timer is None
    finally:
        c.close()


def test_a_running_op_is_not_interrupted(clock):
    c = make(clock, idle_timeout=600)
    try:
        c.load("<xml/>")
        clock.now += 5000
        with c._lock:  # an op holds the lock
            c._idle_check()
        assert alive(c)
        c._idle_check()
        assert not alive(c)
    finally:
        c.close()


def test_close_cancels_the_timer(clock):
    c = make(clock, idle_timeout=600)
    c.load("<xml/>")
    timer = c._idle_timer
    assert timer is not None and timer.is_alive()
    c.close()
    timer.join(2)
    assert not timer.is_alive() and c._idle_timer is None


def test_the_real_timer_stops_an_idle_worker():
    c = make(time.monotonic, idle_timeout=0.3)  # real clock and a real timer thread
    try:
        c.load("<xml/>")
        deadline = time.monotonic() + 5
        while alive(c) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not alive(c)
        assert c.stats()["xml_len"] == len("<xml/>")  # and it comes back on demand
    finally:
        c.close()
