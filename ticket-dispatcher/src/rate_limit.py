"""公网入口的进程内滑动窗口限流。"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import threading
import time


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after: int = 0


class PublicRateLimiter:
    """按“来源地址 + 路径”隔离的高容量滑动窗口。"""

    def __init__(
        self,
        *,
        window_seconds: float,
        default_limit: int,
        route_limits: dict[str, int] | None = None,
    ):
        self.window_seconds = max(1.0, float(window_seconds))
        self.default_limit = max(1, int(default_limit))
        self.route_limits = {
            str(path): max(1, int(limit))
            for path, limit in (route_limits or {}).items()
        }
        self._requests: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._checks = 0

    def check(
        self,
        path: str,
        client_id: str,
        *,
        now: float | None = None,
    ) -> RateLimitDecision:
        checked_at = float(time.monotonic() if now is None else now)
        limit = self.route_limits.get(path, self.default_limit)
        key = (str(client_id or "unknown"), str(path))
        cutoff = checked_at - self.window_seconds
        with self._lock:
            self._checks += 1
            if self._checks % 1024 == 0:
                expired_keys = [
                    tracked_key
                    for tracked_key, tracked in self._requests.items()
                    if not tracked or tracked[-1] <= cutoff
                ]
                for expired_key in expired_keys:
                    self._requests.pop(expired_key, None)
            timestamps = self._requests.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= limit:
                retry_after = max(
                    1,
                    math.ceil(
                        timestamps[0] + self.window_seconds - checked_at
                    ),
                )
                return RateLimitDecision(
                    allowed=False,
                    remaining=0,
                    retry_after=retry_after,
                )
            timestamps.append(checked_at)
            return RateLimitDecision(
                allowed=True,
                remaining=max(0, limit - len(timestamps)),
            )
