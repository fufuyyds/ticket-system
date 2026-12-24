"""线程安全的短时只读快照缓存。

缓存键必须包含权限视角；返回深拷贝，避免调用方修改共享快照。相同键首次并发
加载时只执行一次 loader，后续请求等待该结果，防止缓存击穿。
"""
from __future__ import annotations

from copy import deepcopy
import threading
import time
from collections.abc import Callable
from typing import TypeVar


T = TypeVar("T")


class ReadSnapshotCache:
    def __init__(self, *, max_entries: int | None = None):
        self._max_entries = max_entries
        self._condition = threading.Condition(threading.RLock())
        self._entries: dict[object, tuple[float, object]] = {}
        self._loading: set[object] = set()
        self._epoch = 0
        self._versions: dict[object, int] = {}

    @staticmethod
    def _namespace(key: object) -> object:
        return key[0] if isinstance(key, tuple) and key else key

    def get(self, key: object, loader: Callable[[], T], *, ttl: float) -> T:
        ttl = max(0.0, float(ttl))
        with self._condition:
            while True:
                cached = self._entries.get(key)
                if cached and time.monotonic() - cached[0] <= ttl:
                    return deepcopy(cached[1])
                if key not in self._loading:
                    self._loading.add(key)
                    namespace = self._namespace(key)
                    load_version = (self._epoch, self._versions.get(namespace, 0))
                    break
                self._condition.wait()
        try:
            value = loader()
        except BaseException:
            with self._condition:
                self._loading.discard(key)
                self._condition.notify_all()
            raise
        with self._condition:
            current_version = (self._epoch, self._versions.get(namespace, 0))
            if current_version == load_version:
                if self._max_entries and key not in self._entries and len(self._entries) >= self._max_entries:
                    self._entries.pop(next(iter(self._entries)))
                self._entries[key] = (time.monotonic(), deepcopy(value))
            self._loading.discard(key)
            self._condition.notify_all()
        return deepcopy(value)

    def invalidate(self, namespace: object | None = None) -> None:
        with self._condition:
            if namespace is None:
                self._entries.clear()
                self._epoch += 1
                return
            self._versions[namespace] = self._versions.get(namespace, 0) + 1
            self._entries = {
                key: value
                for key, value in self._entries.items()
                if not (
                    key == namespace
                    or (isinstance(key, tuple) and key and key[0] == namespace)
                )
            }
