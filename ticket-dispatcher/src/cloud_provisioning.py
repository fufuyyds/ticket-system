"""B站公开申请的独立云服务器创建队列。

API 只把任务持久化为 ``provision_queued``。本模块由独立 systemd 服务运行，
避免阿里云阻塞调用、镜像查询和公网 IP 等待占用 Web API 的线程与生命周期。
CPP 使用自己的 ``src.cpp_business`` 执行链路，不进入这个队列。
"""
from __future__ import annotations

import concurrent.futures
import logging
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from .cloud import (
    AliyunApiError,
    AliyunEcsClient,
    allow_redis_from_ip,
    delete_redis_firewall_for_ip,
)
from .cloud_quota import SharedRunInstancesRateLimiter
from .cloud_retry import (
    next_minute_plus_three_seconds as _next_minute_plus_three_seconds,
    provision_error_kind as _provision_error_kind,
)
from .paths import PUBLIC_TASKS_PATH
from .public_state_repository import PublicTaskRepository


log = logging.getLogger("cloud-provisioner")


def _positive_int(name: str, default: int, maximum: int = 64) -> int:
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


class SlidingWindowRateLimiter:
    """保证任意滑动时间窗内不超限，并在厂商限流后临时降速。"""

    def __init__(
        self,
        limit: int,
        *,
        throttled_limit: int = 80,
        recovery_seconds: float = 120.0,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[float], None] = time.sleep,
    ):
        self.limit = max(1, int(limit))
        self.throttled_limit = max(1, min(int(throttled_limit), self.limit))
        self.recovery_seconds = max(0.001, float(recovery_seconds))
        self.window_seconds = max(0.001, float(window_seconds))
        self._clock = clock
        self._wait = wait
        self._timestamps: deque[float] = deque()
        self._lock = threading.Lock()
        self._throttled_until = 0.0

    def notify_throttled(self) -> None:
        """每次收到 Throttling 都重新计算连续两分钟正常观察期。"""
        with self._lock:
            self._throttled_until = max(
                self._throttled_until,
                self._clock() + self.recovery_seconds,
            )

    def current_limit(self) -> int:
        with self._lock:
            return self._current_limit(self._clock())

    def _current_limit(self, now: float) -> int:
        if now < self._throttled_until:
            return self.throttled_limit
        return self.limit

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = self._clock()
                cutoff = now - self.window_seconds
                while self._timestamps and self._timestamps[0] <= cutoff:
                    self._timestamps.popleft()
                current_limit = self._current_limit(now)
                if len(self._timestamps) < current_limit:
                    self._timestamps.append(now)
                    return
                delay = self._timestamps[0] + self.window_seconds - now
            self._wait(max(0.001, delay))


class CloudProvisioner:
    """从持久化队列认领并创建 B站云 Worker。"""

    def __init__(
        self,
        *,
        repository_path: str = PUBLIC_TASKS_PATH,
        concurrency: int | None = None,
        poll_interval: float = 0.5,
        stale_after: float | None = None,
        client_factory: Callable[[], Any] = AliyunEcsClient,
        run_instances_limiter: SlidingWindowRateLimiter | None = None,
        publish: Callable[[dict], None] | None = None,
        record_operation: Callable[..., None] | None = None,
    ):
        self.repository_path = repository_path
        self.concurrency = concurrency or _positive_int(
            "CLOUD_PROVISION_CONCURRENCY", 30
        )
        self.poll_interval = max(0.05, float(poll_interval))
        self.stale_after = max(
            30.0,
            float(
                stale_after
                if stale_after is not None
                else _positive_int("CLOUD_PROVISION_STALE_AFTER", 600, 3600)
            ),
        )
        self.client_factory = client_factory
        self.run_instances_limit_per_minute = _positive_int(
            "CLOUD_RUN_INSTANCES_LIMIT_PER_MINUTE", 95, 6000
        )
        self.run_instances_throttled_limit_per_minute = _positive_int(
            "CLOUD_RUN_INSTANCES_THROTTLED_LIMIT_PER_MINUTE", 80, 6000
        )
        self.throttle_recovery_seconds = _positive_int(
            "CLOUD_RUN_INSTANCES_THROTTLE_RECOVERY_SECONDS", 120, 3600
        )
        self.max_auto_retries = _positive_int(
            "CLOUD_PROVISION_MAX_AUTO_RETRIES", 3, 10
        )
        self.run_instances_limiter = run_instances_limiter or SharedRunInstancesRateLimiter(
            self.run_instances_limit_per_minute,
            throttled_limit=self.run_instances_throttled_limit_per_minute,
            recovery_seconds=self.throttle_recovery_seconds,
        )
        self.publish = publish
        self.record_operation = record_operation
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.concurrency,
            thread_name_prefix="bilibili-cloud-create",
        )
        self._inflight: dict[str, concurrent.futures.Future] = {}
        self._lock = threading.Lock()

    def _repository(self):
        return PublicTaskRepository(self.repository_path)

    def _emit(self, event: dict) -> None:
        if not self.publish:
            return
        try:
            self.publish(event)
        except Exception as exc:  # noqa: BLE001
            log.warning("发布云创建事件失败: %s", exc)

    def _audit(self, action: str, task: dict, detail: str = "") -> None:
        if not self.record_operation:
            return
        try:
            self.record_operation(
                action,
                label=str(task.get("label") or task.get("task_id") or action),
                task_id=str(task.get("task_id") or ""),
                worker_id=str(task.get("worker_id") or ""),
                detail=detail,
                owner_admin_id=int(task.get("owner_admin_id") or 0),
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("记录云创建审计失败: %s", exc)

    def recover_stale(self, now: float | None = None) -> int:
        """把无实例且租约过期的创建任务放回队列；ClientToken 保证重试幂等。"""
        current = float(now if now is not None else time.time())
        recovered = 0
        repository = self._repository()
        for snapshot in repository.snapshot():
            if snapshot.get("status") != "provisioning":
                continue
            if (snapshot.get("cloud") or {}).get("instance_id"):
                continue
            started_at = float(snapshot.get("provision_started_at") or 0)
            if started_at and current - started_at < self.stale_after:
                continue
            task_id = str(snapshot.get("task_id") or "")
            transitioned = repository.transition(
                task_id,
                expected_statuses={"provisioning"},
                status="provision_queued",
                fields={
                    "provision_queued_at": current,
                    "updated_at": current,
                    "provision_recovered_at": current,
                },
                remove_fields={"provision_started_at"},
            )
            recovered += int(bool(transitioned))
        return recovered

    def _retire_boot_timeout_cloud(
        self,
        repository,
        claimed: dict,
        client,
    ) -> tuple[dict, dict]:
        """补建前先释放未上线的旧实例，避免同时保留两台付费 ECS。"""
        if not claimed.get("replace_cloud_before_provision"):
            return claimed, dict(claimed.get("cloud") or {})
        old_cloud = dict(claimed.get("cloud") or {})
        instance_id = str(old_cloud.get("instance_id") or "")
        response: dict[str, Any] = {"already_absent": True}
        if instance_id and not old_cloud.get("released_at"):
            try:
                response = client.delete_instance(instance_id, force=True)
            except AliyunApiError as exc:
                if "notfound" not in exc.code.lower():
                    raise
            public_ip = str(old_cloud.get("public_ip") or "")
            if public_ip:
                old_cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(
                    public_ip,
                    client.config.redis_port,
                )
                old_cloud["redis_firewall_deleted_at"] = time.time()
        old_cloud.update(
            {
                "released_at": time.time(),
                "release_reason": "worker_boot_timeout",
                "release_response": response,
                "release_state": "released",
            }
        )
        history = claimed.get("cloud_history")
        history = list(history) if isinstance(history, list) else []
        if old_cloud:
            history.append(old_cloud)
        current_cloud = {"program": str(claimed.get("program") or "bhyg")}
        updated = repository.transition(
            str(claimed.get("task_id") or ""),
            expected_statuses={"provisioning"},
            status="provisioning",
            fields={
                "cloud": current_cloud,
                "cloud_history": history[-10:],
                "updated_at": time.time(),
            },
            remove_fields={"replace_cloud_before_provision"},
        )
        if not updated:
            raise RuntimeError("Worker超时补建任务状态已变化")
        return updated, current_cloud

    def _schedule_retry(
        self,
        repository,
        claimed: dict,
        cloud: dict,
        exc: Exception,
        kind: str,
    ) -> dict | None:
        previous = max(0, int(claimed.get("provision_retry_count") or 0))
        if kind == "permanent" or previous >= self.max_auto_retries:
            return None
        now = time.time()
        retry_number = previous + 1
        if kind == "throttling":
            retry_at = _next_minute_plus_three_seconds(now)
            notify = getattr(self.run_instances_limiter, "notify_throttled", None)
            if callable(notify):
                notify()
        else:
            retry_at = now + 3 * (2 ** previous)
        queued = repository.transition(
            str(claimed.get("task_id") or ""),
            expected_statuses={"provisioning"},
            status="provision_queued",
            fields={
                "cloud": cloud,
                "provision_retry_count": retry_number,
                "provision_retry_kind": kind,
                "provision_retry_error": str(exc),
                "provision_retry_scheduled_at": now,
                "provision_retry_not_before": retry_at,
                "provision_queued_at": now,
                "updated_at": now,
            },
            remove_fields={"provision_started_at"},
        )
        if queued:
            detail = f"第{retry_number}/{self.max_auto_retries}次自动重试，not_before={retry_at:.3f}，{exc}"
            self._audit("cloud_instance_create_retry_scheduled", queued, detail)
            self._emit(
                {
                    "type": "cloud_instance_create_retry_scheduled",
                    "task_id": str(claimed.get("task_id") or ""),
                    "worker_id": str(claimed.get("worker_id") or ""),
                    "retry_number": retry_number,
                    "retry_at": retry_at,
                    "kind": kind,
                }
            )
            log.warning(
                "创建阿里云 ECS 暂时失败，已安排自动重试: task=%s kind=%s retry=%d/%d at=%.3f error=%s",
                claimed.get("task_id"),
                kind,
                retry_number,
                self.max_auto_retries,
                retry_at,
                exc,
            )
        return queued

    def provision_task(self, task_id: str) -> dict | None:
        """同步处理一条已排队任务，供线程池和确定性回归测试复用。"""
        repository = self._repository()
        snapshot = repository.find_task(task_id)
        if not snapshot:
            return None
        now = time.time()
        claimed = repository.transition(
            task_id,
            expected_statuses={"provision_queued"},
            status="provisioning",
            fields={
                "provision_started_at": now,
                "updated_at": now,
                "provision_attempt": int(snapshot.get("provision_attempt") or 0) + 1,
            },
            remove_fields={"provision_error", "provision_error_at"},
        )
        if not claimed:
            return None

        worker_id = str(claimed.get("worker_id") or "")
        program = str(claimed.get("program") or "bhyg")
        cloud = dict(claimed.get("cloud") or {})
        created: dict[str, Any] = {}
        try:
            if program not in {"bhyg", "biliticket"}:
                raise RuntimeError(f"B站云创建队列拒绝 program={program}")
            client = self.client_factory()
            claimed, cloud = self._retire_boot_timeout_cloud(
                repository,
                claimed,
                client,
            )
            self.run_instances_limiter.acquire()
            created = client.run_worker_instance(
                task_id=task_id,
                worker_id=worker_id,
                program=program,
            )
            cloud.update(
                {
                    **created,
                    "provider": "aliyun",
                    "created_at": time.time(),
                    "release_on_success": True,
                }
            )
            instance_id = str(cloud.get("instance_id") or "")
            if instance_id and not cloud.get("public_ip"):
                cloud.update(client.wait_instance_network(instance_id, timeout=90))
            public_ip = str(cloud.get("public_ip") or "").strip()
            if public_ip:
                firewall = allow_redis_from_ip(public_ip, client.config.redis_port)
                cloud["redis_firewall"] = firewall
                if firewall.get("ok") or firewall.get("skipped"):
                    cloud["redis_firewall_allowed_at"] = time.time()
                else:
                    cloud["redis_firewall_error"] = str(
                        firewall.get("error") or firewall.get("stderr") or "防火墙放行失败"
                    )

            latest = repository.find_task(task_id) or claimed
            if (
                latest.get("status") != "provisioning"
                or str(latest.get("worker_id") or "") != worker_id
            ):
                if instance_id:
                    client.delete_instance(instance_id, force=True)
                return latest

            activated = repository.transition(
                task_id,
                expected_statuses={"provisioning"},
                status="worker_booting",
                fields={
                    "cloud": cloud,
                    "updated_at": time.time(),
                    "worker_boot_deadline": time.time()
                    + float(client.config.worker_boot_timeout),
                },
                remove_fields={
                    "provision_started_at",
                    "provision_retry_not_before",
                    "provision_retry_kind",
                    "provision_retry_error",
                    "provision_retry_scheduled_at",
                },
            )
            if not activated:
                if instance_id:
                    client.delete_instance(instance_id, force=True)
                return None
            self._audit("cloud_instance_created", activated, instance_id)
            self._emit(
                {
                    "type": "cloud_instance_created",
                    "task_id": task_id,
                    "worker_id": worker_id,
                    "instance_id": instance_id,
                }
            )
            return activated
        except Exception as exc:  # noqa: BLE001
            cloud["provision_error"] = str(exc)
            cloud["provision_error_at"] = time.time()
            kind = _provision_error_kind(exc)
            queued = self._schedule_retry(
                repository,
                claimed,
                cloud,
                exc,
                kind,
            )
            if queued:
                return queued
            failed = repository.transition(
                task_id,
                expected_statuses={"provisioning"},
                status="provision_failed",
                fields={"cloud": cloud, "updated_at": time.time()},
                remove_fields={"provision_started_at"},
            )
            self._audit("cloud_instance_create_failed", failed or claimed, str(exc))
            self._emit(
                {
                    "type": "cloud_instance_create_failed",
                    "task_id": task_id,
                    "worker_id": worker_id,
                    "detail": str(exc),
                }
            )
            log.exception("创建阿里云 ECS 失败: task=%s", task_id)
            return failed

    def submit_queued(self) -> int:
        """填满并发窗口，但绝不为同一任务提交第二个 Future。"""
        with self._lock:
            finished = [task_id for task_id, future in self._inflight.items() if future.done()]
            for task_id in finished:
                future = self._inflight.pop(task_id)
                try:
                    future.result()
                except Exception:  # pragma: no cover - provision_task 已收口异常
                    log.exception("云创建线程意外退出: task=%s", task_id)
            capacity = self.concurrency - len(self._inflight)
            if capacity <= 0:
                return 0
            queued = [
                str(task.get("task_id") or "")
                for task in self._repository().snapshot()
                if task.get("status") == "provision_queued"
                and task.get("task_id")
                and float(task.get("provision_retry_not_before") or 0) <= time.time()
            ]
            submitted = 0
            for task_id in queued:
                if task_id in self._inflight:
                    continue
                self._inflight[task_id] = self._executor.submit(
                    self.provision_task, task_id
                )
                submitted += 1
                if submitted >= capacity:
                    break
            return submitted

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        recovered = self.recover_stale()
        if recovered:
            log.warning("已恢复 %d 条中断的云创建任务", recovered)
        log.info(
            "B站云创建服务启动，并发=%d，RunInstances限速=%d次/60秒，限流后=%d次/60秒，恢复观察=%d秒，自动重试=%d次",
            self.concurrency,
            self.run_instances_limit_per_minute,
            self.run_instances_throttled_limit_per_minute,
            self.throttle_recovery_seconds,
            self.max_auto_retries,
        )
        while not stop.wait(self.poll_interval):
            self.submit_queued()

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=False)
