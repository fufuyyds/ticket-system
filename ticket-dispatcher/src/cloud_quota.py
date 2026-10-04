"""同一阿里云账号下多个独立业务共享的 RunInstances 额度模块。"""
from __future__ import annotations

import fcntl
import json
import os
import time
from contextlib import contextmanager
from typing import Callable, Iterator


class SharedRunInstancesRateLimiter:
    """跨进程协调滑动窗口；状态位于 /run，主机重启后自然清空。"""

    def __init__(
        self,
        limit: int = 95,
        *,
        throttled_limit: int = 80,
        recovery_seconds: float = 120.0,
        window_seconds: float = 60.0,
        state_path: str | None = None,
        clock: Callable[[], float] = time.time,
        wait: Callable[[float], None] = time.sleep,
    ):
        self.limit = max(1, int(limit))
        self.throttled_limit = max(1, min(int(throttled_limit), self.limit))
        self.recovery_seconds = max(0.001, float(recovery_seconds))
        self.window_seconds = max(0.001, float(window_seconds))
        self.state_path = os.path.abspath(
            state_path
            or os.environ.get(
                "CLOUD_RUN_INSTANCES_RATE_STATE_PATH",
                "/run/ticket-dispatcher-run-instances-rate.json",
            )
        )
        self._clock = clock
        self._wait = wait

    @contextmanager
    def _locked_state(self) -> Iterator[tuple[object, dict]]:
        os.makedirs(os.path.dirname(self.state_path), mode=0o700, exist_ok=True)
        fd = os.open(self.state_path, os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(fd, "r+", encoding="utf-8") as stream:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                try:
                    stream.seek(0)
                    state = json.load(stream)
                    if not isinstance(state, dict):
                        state = {}
                except (json.JSONDecodeError, OSError, ValueError):
                    state = {}
                yield stream, state
                stream.seek(0)
                stream.truncate()
                json.dump(state, stream, ensure_ascii=False, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def _current_limit(self, state: dict, now: float) -> int:
        if now < float(state.get("throttled_until") or 0):
            return self.throttled_limit
        return self.limit

    def current_limit(self) -> int:
        now = self._clock()
        with self._locked_state() as (_stream, state):
            return self._current_limit(state, now)

    def notify_throttled(self) -> None:
        now = self._clock()
        with self._locked_state() as (_stream, state):
            state["throttled_until"] = max(
                float(state.get("throttled_until") or 0),
                now + self.recovery_seconds,
            )

    def acquire(self) -> None:
        while True:
            now = self._clock()
            with self._locked_state() as (_stream, state):
                cutoff = now - self.window_seconds
                timestamps = sorted(
                    float(value)
                    for value in state.get("timestamps") or []
                    if float(value) > cutoff
                )
                current_limit = self._current_limit(state, now)
                if len(timestamps) < current_limit:
                    timestamps.append(now)
                    state["timestamps"] = timestamps
                    return
                delay = timestamps[0] + self.window_seconds - now
                state["timestamps"] = timestamps
            self._wait(max(0.001, delay))
