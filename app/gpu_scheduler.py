"""A small fair GPU gate with material-render priority over upscaling."""

from __future__ import annotations

import itertools
import threading
from contextlib import contextmanager
from typing import Optional


class GPUWaitCancelled(RuntimeError):
    """A queued GPU operation was cancelled before it acquired the device."""


class GPUScheduler:
    PRIORITY = {"material": 0, "inpaint": 8, "upscale": 10}

    def __init__(self):
        self._condition = threading.Condition(threading.RLock())
        self._sequence = itertools.count()
        self._waiters = []
        self._active_owner: Optional[str] = None
        self._active_thread: Optional[int] = None

    @property
    def waiting_count(self) -> int:
        with self._condition:
            return len(self._waiters)

    @property
    def active_owner(self) -> Optional[str]:
        with self._condition:
            return self._active_owner

    def wait_for_waiters(self, count: int, timeout: float = 1.0) -> bool:
        with self._condition:
            return self._condition.wait_for(lambda: len(self._waiters) >= count, timeout=max(0.0, timeout))

    @contextmanager
    def acquire(self, owner: str, cancel_event: Optional[threading.Event] = None):
        if owner not in self.PRIORITY:
            raise ValueError(f"Unknown GPU owner: {owner}")
        thread_id = threading.get_ident()
        with self._condition:
            if self._active_thread == thread_id:
                raise RuntimeError("GPU scheduler is not reentrant.")
            waiter = (self.PRIORITY[owner], next(self._sequence), owner)
            self._waiters.append(waiter)
            self._waiters.sort(key=lambda entry: (entry[0], entry[1]))
            self._condition.notify_all()
            while self._active_owner is not None or self._waiters[0] is not waiter:
                if cancel_event is not None and cancel_event.is_set():
                    self._waiters.remove(waiter)
                    self._condition.notify_all()
                    raise GPUWaitCancelled("GPU wait was cancelled.")
                self._condition.wait(timeout=0.1)
            if cancel_event is not None and cancel_event.is_set():
                self._waiters.remove(waiter)
                self._condition.notify_all()
                raise GPUWaitCancelled("GPU wait was cancelled.")
            self._waiters.remove(waiter)
            self._active_owner = owner
            self._active_thread = thread_id
            self._condition.notify_all()

        try:
            yield
        finally:
            with self._condition:
                if self._active_thread == thread_id:
                    self._active_owner = None
                    self._active_thread = None
                self._condition.notify_all()
