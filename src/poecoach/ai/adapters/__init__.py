"""The two ways to reach a model. What they share: a worker's output, read with a stop button."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from poecoach.ai import AiError

_POLL_S = 0.1


class Feed:
    """Items from a worker thread. The reader notices a cancel within about 0.1 s, even while the
    worker is stuck in a blocking read."""

    def __init__(self, cancel: threading.Event, timeout_s: float) -> None:
        self._cancel = cancel
        self._timeout_s = timeout_s
        self._deadline = time.monotonic() + timeout_s
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=64)  # a slow reader slows the worker
        self._stop = threading.Event()

    def put(self, item: Any) -> bool:
        """From the worker. An AiError is raised in the reader, None ends it. False: give up."""
        while not self._stop.is_set():
            try:
                self._queue.put(item, timeout=_POLL_S)
                return True
            except queue.Full:
                continue
        return False

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def items(self, idle: Callable[[], None] = lambda: None) -> Iterator[Any]:
        while True:
            if self._cancel.is_set():
                raise AiError("cancelled", "Stopped.")
            if time.monotonic() > self._deadline:
                raise AiError("timeout", f"No full answer after {self._timeout_s:.0f} seconds.")
            try:
                item = self._queue.get(timeout=_POLL_S)
            except queue.Empty:
                idle()
                continue
            if item is None:
                return
            if isinstance(item, AiError):
                raise item
            yield item
