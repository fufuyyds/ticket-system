"""为阻塞工作提供有界执行、背压和可观测性的深 module。"""
from __future__ import annotations

import asyncio
import concurrent.futures
import functools
import threading
from collections.abc import Callable
from typing import TypeVar


T = TypeVar("T")


class WorkLaneBusy(RuntimeError):
    """lane 的并发与等待预算已经耗尽。"""


class BlockingWorkLane:
    """把线程池、等待队列、超时和运行指标收进一个 interface。"""

    def __init__(
        self,
        name: str,
        *,
        max_workers: int,
        max_inflight: int | None = None,
        acquire_timeout: float = 2.0,
    ):
        self.name = str(name)
        self.max_workers = max(1, int(max_workers))
        self.max_inflight = max(
            self.max_workers,
            int(max_inflight or self.max_workers * 2),
        )
        self.acquire_timeout = max(0.01, float(acquire_timeout))
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.max_workers,
            thread_name_prefix=self.name,
        )
        self._capacity = asyncio.Semaphore(self.max_inflight)
        self._lock = threading.Lock()
        self._inflight = 0
        self._active = 0
        self._accepted = 0
        self._completed = 0
        self._failed = 0
        self._rejected = 0
        self._peak_inflight = 0
        self._closed = False

    async def run(self, callable_: Callable[..., T], *args, **kwargs) -> T:
        with self._lock:
            if self._closed:
                self._rejected += 1
                raise WorkLaneBusy(f"{self.name} is closed")
        try:
            await asyncio.wait_for(
                self._capacity.acquire(),
                timeout=self.acquire_timeout,
            )
        except TimeoutError as exc:
            with self._lock:
                self._rejected += 1
            raise WorkLaneBusy(f"{self.name} is busy") from exc

        with self._lock:
            if self._closed:
                self._capacity.release()
                self._rejected += 1
                raise WorkLaneBusy(f"{self.name} is closed")
            self._inflight += 1
            self._accepted += 1
            self._peak_inflight = max(self._peak_inflight, self._inflight)

        def invoke():
            with self._lock:
                self._active += 1
            try:
                result = callable_(*args, **kwargs)
            except BaseException:
                with self._lock:
                    self._failed += 1
                raise
            else:
                with self._lock:
                    self._completed += 1
                return result
            finally:
                with self._lock:
                    self._active -= 1

        loop = asyncio.get_running_loop()
        try:
            future = loop.run_in_executor(self._executor, functools.partial(invoke))
        except BaseException:
            self._release_slot()
            raise
        # 即使调用协程被取消，阻塞函数仍会在线程内执行；只有线程真正结束才释放
        # inflight 预算，避免取消风暴绕过背压。
        future.add_done_callback(lambda _future: self._release_slot())
        return await asyncio.shield(future)

    def _release_slot(self) -> None:
        with self._lock:
            self._inflight -= 1
        self._capacity.release()

    def snapshot(self) -> dict[str, int | str | bool]:
        with self._lock:
            return {
                "name": self.name,
                "max_workers": self.max_workers,
                "max_inflight": self.max_inflight,
                "inflight": self._inflight,
                "active": self._active,
                "accepted": self._accepted,
                "completed": self._completed,
                "failed": self._failed,
                "rejected": self._rejected,
                "peak_inflight": self._peak_inflight,
                "closed": self._closed,
            }

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._executor.shutdown(wait=True, cancel_futures=False)
