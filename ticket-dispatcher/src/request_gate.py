"""Bounded, single-flight adapter for slow external reads."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
import threading
import time
from collections.abc import Callable
from typing import TypeVar


T = TypeVar("T")


class RequestGateBusy(RuntimeError):
    """The external-service concurrency budget is temporarily exhausted."""


class RequestGate:
    """Coalesce identical reads and cap distinct upstream calls."""

    def __init__(self, *, max_concurrency: int, acquire_timeout: float = 2.0):
        self._slots = threading.BoundedSemaphore(max(1, int(max_concurrency)))
        self._acquire_timeout = max(0.01, float(acquire_timeout))
        self._lock = threading.Lock()
        self._cache: dict[object, tuple[float, object]] = {}
        self._inflight: dict[object, threading.Event] = {}

    @contextmanager
    def slot(self):
        acquired = self._slots.acquire(timeout=self._acquire_timeout)
        if not acquired:
            raise RequestGateBusy("external request is busy")
        try:
            yield
        finally:
            self._slots.release()

    def get(
        self,
        key: object,
        loader: Callable[[], T],
        *,
        ttl: float,
        stale_ttl: float = 0.0,
    ) -> T:
        while True:
            now = time.monotonic()
            with self._lock:
                cached = self._cache.get(key)
                if cached and now - cached[0] <= ttl:
                    return deepcopy(cached[1])
                event = self._inflight.get(key)
                if event is None:
                    event = threading.Event()
                    self._inflight[key] = event
                    leader = True
                else:
                    leader = False
            if leader:
                break
            if not event.wait(self._acquire_timeout):
                with self._lock:
                    cached = self._cache.get(key)
                    if cached and now - cached[0] <= stale_ttl:
                        return deepcopy(cached[1])
                raise RequestGateBusy("external request is busy")

        acquired = self._slots.acquire(timeout=self._acquire_timeout)
        try:
            if not acquired:
                with self._lock:
                    cached = self._cache.get(key)
                    if cached and time.monotonic() - cached[0] <= stale_ttl:
                        return deepcopy(cached[1])
                raise RequestGateBusy("external request is busy")
            try:
                value = loader()
            except Exception:
                with self._lock:
                    cached = self._cache.get(key)
                    if cached and time.monotonic() - cached[0] <= stale_ttl:
                        return deepcopy(cached[1])
                raise
            with self._lock:
                self._cache[key] = (time.monotonic(), deepcopy(value))
            return deepcopy(value)
        finally:
            if acquired:
                self._slots.release()
            with self._lock:
                pending = self._inflight.pop(key, None)
                if pending:
                    pending.set()
