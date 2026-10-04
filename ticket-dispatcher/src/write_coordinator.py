"""Short-window write coalescing for bursty file-backed state."""
from __future__ import annotations

from dataclasses import dataclass, field
import threading
import time
from collections.abc import Callable
from typing import Generic, TypeVar


InputT = TypeVar("InputT")
ResultT = TypeVar("ResultT")


@dataclass
class _Pending(Generic[InputT, ResultT]):
    value: InputT
    event: threading.Event = field(default_factory=threading.Event)
    result: ResultT | None = None
    error: BaseException | None = None


class CoalescingWriter(Generic[InputT, ResultT]):
    """Let the first caller persist all writes arriving in a short burst."""

    def __init__(
        self,
        write_batch: Callable[[list[InputT]], list[ResultT]],
        *,
        window_seconds: float = 0.04,
    ):
        self._write_batch = write_batch
        self._window_seconds = max(0.0, float(window_seconds))
        self._lock = threading.Lock()
        self._pending: list[_Pending[InputT, ResultT]] = []
        self._flushing = False

    def submit(self, value: InputT) -> ResultT:
        pending = _Pending[InputT, ResultT](value=value)
        with self._lock:
            self._pending.append(pending)
            leader = not self._flushing
            if leader:
                self._flushing = True
        if leader:
            self._flush()
        else:
            pending.event.wait()
        if pending.error is not None:
            raise pending.error
        return pending.result  # type: ignore[return-value]

    def _flush(self) -> None:
        while True:
            if self._window_seconds:
                time.sleep(self._window_seconds)
            with self._lock:
                batch = self._pending
                self._pending = []
            try:
                results = self._write_batch([item.value for item in batch])
                if len(results) != len(batch):
                    raise RuntimeError("coalesced writer returned an invalid result count")
                for item, result in zip(batch, results):
                    item.result = result
            except BaseException as exc:  # noqa: BLE001
                for item in batch:
                    item.error = exc
            finally:
                for item in batch:
                    item.event.set()
            with self._lock:
                if self._pending:
                    continue
                self._flushing = False
                return
