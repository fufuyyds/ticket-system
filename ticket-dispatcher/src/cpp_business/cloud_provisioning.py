"""CPP独立云创建队列；只读取CPP数据库，不进入B站任务与日志链路。"""
from __future__ import annotations

import concurrent.futures
import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any

from src.bus import worker_heartbeats
from src.cloud import (
    AliyunEcsClient,
    AliyunConfig,
    allow_redis_from_ip,
    delete_redis_firewall_for_ip,
)
from src.cloud_quota import SharedRunInstancesRateLimiter
from src.cloud_retry import next_minute_plus_three_seconds, provision_error_kind
from src.models import ControlSignal

from .cloud_execution import (
    _next_launch_attempt,
    _selected_ticket,
    _validated_job,
    _worker_id,
    account_for_task,
)
from .runtime import CppRuntimeError


log = logging.getLogger("cpp-cloud-provisioner")


def _positive_int(name: str, default: int, maximum: int = 6000) -> int:
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, maximum))


def _instance_missing(exc: Exception) -> bool:
    text = str(exc).lower()
    return "invalidinstanceid.notfound" in text or "instancenotfound" in text


class CppCloudProvisioner:
    """CPP队列、创建、上线派发和一次自动补建的深模块。"""

    def __init__(
        self,
        *,
        repository,
        runtime,
        bus,
        concurrency: int | None = None,
        poll_interval: float = 0.5,
        client_factory: Callable[[], Any] = AliyunEcsClient,
        run_instances_limiter: Any | None = None,
    ):
        self.repository = repository
        self.runtime = runtime
        self.bus = bus
        self.concurrency = concurrency or _positive_int(
            "CPP_CLOUD_PROVISION_CONCURRENCY", 30, 64
        )
        self.poll_interval = max(0.05, float(poll_interval))
        self.max_auto_retries = _positive_int("CLOUD_PROVISION_MAX_AUTO_RETRIES", 3, 10)
        self.normal_limit = _positive_int("CLOUD_RUN_INSTANCES_LIMIT_PER_MINUTE", 95)
        self.throttled_limit = _positive_int(
            "CLOUD_RUN_INSTANCES_THROTTLED_LIMIT_PER_MINUTE", 80
        )
        self.recovery_seconds = _positive_int(
            "CLOUD_RUN_INSTANCES_THROTTLE_RECOVERY_SECONDS", 120, 3600
        )
        self.client_factory = client_factory
        self.run_instances_limiter = run_instances_limiter or SharedRunInstancesRateLimiter(
            self.normal_limit,
            throttled_limit=self.throttled_limit,
            recovery_seconds=self.recovery_seconds,
        )
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.concurrency,
            thread_name_prefix="cpp-cloud-create",
        )
        self._inflight: dict[str, concurrent.futures.Future] = {}
        self._lock = threading.Lock()

    def _emit(self, event: dict) -> None:
        try:
            self.bus.publish(event)
        except Exception as exc:  # noqa: BLE001
            log.warning("发布CPP云创建事件失败: %s", exc)

    def _context(self, task: dict, worker_id: str):
        account = account_for_task(self.repository, task)
        if not account:
            raise ValueError("CPP 登录账号不存在")
        # API 与创建服务是独立进程；每次创建和派发都重新读取加密会话，
        # 避免沿用服务启动时的缓存，漏掉之后新增、续期或清除的登录状态。
        restored = self.runtime.restore_account(
            account["account_id"], account["phone"],
            account.get("login_method") or "restored",
            self.repository.account_session(account["account_id"]),
        )
        if not restored:
            raise CppRuntimeError("CPP 登录状态已失效，请重新登录后再创建抢票服务器")
        session_snapshot = self.runtime.account_snapshot(task["account_id"])
        event = self.runtime.event_info(
            str(task.get("event_id") or ""),
            {str(task["account_id"])},
        )
        ticket = _selected_ticket(event, task)
        job = _validated_job(task, account, session_snapshot, worker_id, ticket)
        return session_snapshot, account, ticket, job

    def recover_stale(self, now: float | None = None) -> int:
        current = float(now if now is not None else time.time())
        recovered = 0
        for task in self.repository.tasks_with_statuses({"provisioning"}):
            cloud = dict(task.get("cloud") or {})
            started_at = float(cloud.get("provision_started_at") or 0)
            if started_at and current - started_at < 600:
                continue
            cloud["provision_queued_at"] = current
            cloud.pop("provision_started_at", None)
            updated = self.repository.transition_task_execution(
                task["task_id"],
                expected_statuses={"provisioning"},
                status="provision_queued",
                message="CPP创建进程恢复中断任务",
                cloud=cloud,
            )
            recovered += int(bool(updated))
        return recovered

    def _retire_previous_cloud(self, task: dict, client) -> tuple[dict, dict]:
        cloud = dict(task.get("cloud") or {})
        if not cloud.get("replace_cloud_before_provision"):
            return task, cloud
        worker_id = str(cloud.get("previous_worker_id") or "")
        job_id = str(cloud.get("previous_job_id") or "")
        instance_id = str(cloud.get("instance_id") or "")
        if worker_id:
            if job_id:
                self.bus.drop_job(worker_id, job_id)
                self.bus.push_signal(ControlSignal(
                    signal="cancel", worker_id=worker_id, job_id=job_id,
                    reason="server_replaced", detail="CPP自动补建，更换云服务器",
                ))
            self.bus.push_signal(ControlSignal(
                signal="shutdown", worker_id=worker_id, job_id=job_id,
                reason="server_replaced", detail="CPP自动补建，更换云服务器",
            ))
            self.bus.forget_worker(worker_id)
        response: dict[str, Any] = {"already_absent": True}
        if instance_id and not cloud.get("released_at"):
            try:
                response = client.delete_instance(instance_id, force=True)
            except Exception as exc:  # noqa: BLE001
                if not _instance_missing(exc):
                    raise
            public_ip = str(cloud.get("public_ip") or "")
            if public_ip:
                cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(
                    public_ip, client.config.redis_port,
                )
                cloud["redis_firewall_deleted_at"] = time.time()
        cloud.update({
            "released_at": time.time(),
            "release_reason": "worker_boot_timeout",
            "release_response": response,
            "release_state": "released",
        })
        history = list(cloud.get("cloud_history") or [])
        archived = dict(cloud)
        archived.pop("cloud_history", None)
        history.append(archived)
        next_attempt = max(
            0,
            int(cloud.get("next_launch_attempt") or _next_launch_attempt(task)),
        )
        current_cloud = {
            "program": "cppticket",
            "launch_attempt": next_attempt,
            "provision_actor": str(cloud.get("provision_actor") or "system"),
            "provision_retry_count": int(cloud.get("provision_retry_count") or 0),
            "boot_replacement_count": int(cloud.get("boot_replacement_count") or 0),
            "cloud_history": history[-10:],
        }
        updated = self.repository.transition_task_execution(
            task["task_id"],
            expected_statuses={"provisioning"},
            status="provisioning",
            message="旧CPP云服务器已释放，正在自动补建",
            cloud=current_cloud,
        )
        if not updated:
            raise RuntimeError("CPP自动补建任务状态已变化")
        return updated, current_cloud

    def _schedule_retry(
        self,
        task: dict,
        cloud: dict,
        exc: Exception,
        kind: str,
    ) -> dict:
        previous = max(0, int(cloud.get("provision_retry_count") or 0))
        if kind == "permanent" or previous >= self.max_auto_retries:
            return {}
        now = time.time()
        retry_number = previous + 1
        if kind == "throttling":
            retry_at = next_minute_plus_three_seconds(now)
            notify = getattr(self.run_instances_limiter, "notify_throttled", None)
            if callable(notify):
                notify()
        else:
            retry_at = now + 3 * (2 ** previous)
        cloud.update({
            "provision_retry_count": retry_number,
            "provision_retry_kind": kind,
            "provision_retry_error": str(exc),
            "provision_retry_not_before": retry_at,
            "provision_queued_at": now,
            "provision_error": str(exc),
            "provision_error_at": now,
        })
        cloud.pop("provision_started_at", None)
        queued = self.repository.transition_task_execution(
            task["task_id"],
            expected_statuses={"provisioning"},
            status="provision_queued",
            message=f"CPP创建暂时失败，等待第{retry_number}/{self.max_auto_retries}次自动重试",
            cloud=cloud,
        )
        if queued:
            self.repository.audit(
                task["owner_admin_id"], str(cloud.get("provision_actor") or "system"),
                "cloud_create_retry_scheduled", "task", task["task_id"],
                f"kind={kind}, retry={retry_number}, retry_at={retry_at:.3f}, error={exc}",
            )
            self._emit({
                "type": "cpp_cloud_create_retry_scheduled",
                "task_id": task["task_id"],
                "retry_number": retry_number,
                "retry_at": retry_at,
                "kind": kind,
            })
        return queued

    def provision_task(self, task_id: str) -> dict:
        snapshot = self.repository.task(task_id)
        if not snapshot:
            return {}
        cloud = dict(snapshot.get("cloud") or {})
        cloud["provision_started_at"] = time.time()
        claimed = self.repository.transition_task_execution(
            task_id,
            expected_statuses={"provision_queued"},
            status="provisioning",
            message="正在创建CPP云抢票服务器",
            cloud=cloud,
        )
        if not claimed:
            return {}
        worker_id = str(claimed.get("worker_id") or "")
        created: dict[str, Any] = {}
        try:
            client = self.client_factory()
            claimed, cloud = self._retire_previous_cloud(claimed, client)
            # 所有ALLCPP票档、购票人和Worker配置校验均在付费创建之前完成。
            self._context(claimed, worker_id)
            self.run_instances_limiter.acquire()
            created = client.run_worker_instance(
                task_id=task_id, worker_id=worker_id, program="cppticket",
            )
            cloud.update({
                **created,
                "provider": "aliyun",
                "created_at": time.time(),
                "release_on_success": True,
            })
            instance_id = str(cloud.get("instance_id") or "")
            if instance_id and not cloud.get("public_ip"):
                cloud.update(client.wait_instance_network(instance_id, timeout=90))
            public_ip = str(cloud.get("public_ip") or "")
            if public_ip:
                firewall = allow_redis_from_ip(public_ip, client.config.redis_port)
                cloud["redis_firewall"] = firewall
                if firewall.get("ok") or firewall.get("skipped"):
                    cloud["redis_firewall_allowed_at"] = time.time()
                else:
                    cloud["redis_firewall_error"] = str(
                        firewall.get("error") or firewall.get("stderr") or "防火墙放行失败"
                    )
            for key in (
                "provision_started_at", "provision_retry_not_before",
                "provision_retry_kind", "provision_retry_error",
                "replace_cloud_before_provision", "next_launch_attempt",
                "previous_worker_id", "previous_job_id",
            ):
                cloud.pop(key, None)
            cloud["worker_boot_deadline"] = time.time() + float(
                client.config.worker_boot_timeout
            )
            activated = self.repository.transition_task_execution(
                task_id,
                expected_statuses={"provisioning"},
                status="worker_booting",
                message="CPP云服务器已创建，正在等待Worker上线",
                worker_id=worker_id,
                cloud=cloud,
            )
            if not activated:
                if instance_id:
                    client.delete_instance(instance_id, force=True)
                return {}
            self.repository.audit(
                claimed["owner_admin_id"], str(cloud.get("provision_actor") or "system"),
                "cloud_instance_created", "task", task_id, instance_id,
            )
            self._emit({
                "type": "cpp_cloud_instance_created",
                "task_id": task_id,
                "worker_id": worker_id,
                "instance_id": instance_id,
            })
            return activated
        except Exception as exc:  # noqa: BLE001
            kind = provision_error_kind(exc)
            queued = self._schedule_retry(claimed, cloud, exc, kind)
            if queued:
                return queued
            cloud.update({"provision_error": str(exc), "provision_error_at": time.time()})
            cloud.pop("provision_started_at", None)
            failed = self.repository.transition_task_execution(
                task_id,
                expected_statuses={"provisioning"},
                status="provision_failed",
                message=f"创建CPP云服务器失败：{exc}",
                cloud=cloud,
            )
            self.repository.audit(
                claimed["owner_admin_id"], str(cloud.get("provision_actor") or "system"),
                "cloud_instance_create_failed", "task", task_id, str(exc),
            )
            self._emit({
                "type": "cpp_cloud_instance_create_failed",
                "task_id": task_id,
                "worker_id": worker_id,
                "detail": str(exc),
            })
            log.exception("创建CPP阿里云ECS失败: task=%s", task_id)
            return failed

    def dispatch_task(self, task_id: str) -> dict:
        snapshot = self.repository.task(task_id)
        if not snapshot or snapshot.get("status") != "worker_booting":
            return {}
        worker_id = str(snapshot.get("worker_id") or "")
        try:
            _session, _account, _ticket, job = self._context(snapshot, worker_id)
            claimed = self.repository.transition_task_execution(
                task_id,
                expected_statuses={"worker_booting"},
                status="dispatching",
                message="正在向CPP Worker派发cppticket",
                worker_id=worker_id,
                job_id=job.job_id,
                cloud=snapshot.get("cloud") or {},
            )
            if not claimed:
                return {}
            self.bus.push_job(job)
            self._emit({
                "type": "cpp_task_dispatched",
                "task_id": task_id,
                "job_id": job.job_id,
                "worker_id": worker_id,
            })
            self.repository.audit(
                snapshot["owner_admin_id"],
                str((snapshot.get("cloud") or {}).get("provision_actor") or "system"),
                "task_started", "task", task_id, "CPP云Worker已接管申请",
            )
            return self.repository.task(task_id)
        except Exception as exc:  # noqa: BLE001
            failed = self.repository.transition_task_execution(
                task_id,
                expected_statuses={"worker_booting", "dispatching"},
                status="dispatch_failed",
                message=str(exc),
                worker_id=worker_id,
                cloud=snapshot.get("cloud") or {},
            )
            if failed:
                self.repository.audit(
                    snapshot["owner_admin_id"], "system", "task_failed", "task", task_id, str(exc),
                )
            return failed

    def _release_failed_boot(self, task: dict) -> dict:
        cloud = dict(task.get("cloud") or {})
        instance_id = str(cloud.get("instance_id") or "")
        if instance_id and not cloud.get("released_at"):
            try:
                response = self.client_factory().delete_instance(instance_id, force=True)
            except Exception as exc:  # noqa: BLE001
                if not _instance_missing(exc):
                    cloud.update({"release_error": str(exc), "release_error_at": time.time()})
                    return self.repository.update_task_execution(
                        task["task_id"], status="dispatch_failed",
                        message=f"CPP Worker补建后仍未上线，释放ECS失败：{exc}", cloud=cloud,
                    )
                response = {"already_absent": True}
            public_ip = str(cloud.get("public_ip") or "")
            if public_ip:
                cloud["redis_firewall_delete"] = delete_redis_firewall_for_ip(
                    public_ip, AliyunConfig.from_env().redis_port,
                )
            cloud.update({
                "released_at": time.time(),
                "release_reason": "worker_boot_timeout",
                "release_response": response,
                "release_state": "released",
            })
        return self.repository.update_task_execution(
            task["task_id"], status="dispatch_failed",
            message="CPP Worker补建后5分钟仍未上线，ECS已释放",
            cloud=cloud,
        )

    def handle_boot_timeout(self, task_id: str) -> dict:
        task = self.repository.task(task_id)
        if not task or task.get("status") != "worker_booting":
            return {}
        cloud = dict(task.get("cloud") or {})
        replacements = max(0, int(cloud.get("boot_replacement_count") or 0))
        if replacements >= 1:
            failed = self.repository.transition_task_execution(
                task_id,
                expected_statuses={"worker_booting"},
                status="dispatch_failed",
                message="CPP Worker补建后5分钟仍未上线，正在释放ECS",
                cloud=cloud,
            )
            return self._release_failed_boot(failed) if failed else {}
        next_attempt = _next_launch_attempt(task)
        new_worker_id = _worker_id(task_id, next_attempt)
        cloud.update({
            "worker_boot_timeout_at": time.time(),
            "boot_replacement_count": replacements + 1,
            "replace_cloud_before_provision": True,
            "next_launch_attempt": next_attempt,
            "provision_retry_count": 0,
            "provision_queued_at": time.time(),
            "previous_worker_id": str(task.get("worker_id") or ""),
            "previous_job_id": str(task.get("job_id") or ""),
        })
        queued = self.repository.transition_task_execution(
            task_id,
            expected_statuses={"worker_booting"},
            status="provision_queued",
            message="CPP Worker 5分钟未上线，正在自动释放并补建一次",
            worker_id=new_worker_id,
            job_id="",
            cloud=cloud,
        )
        if queued:
            self.repository.audit(
                task["owner_admin_id"], "system", "worker_boot_replacement_queued",
                "task", task_id, f"{task.get('worker_id')} -> {new_worker_id}",
            )
        return queued

    def _eligible_task_ids(self) -> list[str]:
        now = time.time()
        tasks = self.repository.tasks_with_statuses({"provision_queued", "worker_booting"})
        workers = worker_heartbeats(self.bus, (
            task.get("worker_id") for task in tasks if task.get("status") == "worker_booting"
        ))
        eligible: list[str] = []
        for task in tasks:
            cloud = dict(task.get("cloud") or {})
            if task.get("status") == "provision_queued":
                if float(cloud.get("provision_retry_not_before") or 0) <= now:
                    eligible.append(task["task_id"])
                continue
            worker = workers.get(str(task.get("worker_id") or ""))
            deadline = float(cloud.get("worker_boot_deadline") or 0)
            if (worker and worker.get("status") != "offline") or (deadline and now >= deadline):
                eligible.append(task["task_id"])
        return eligible

    def process_task(self, task_id: str) -> dict:
        task = self.repository.task(task_id)
        if not task:
            return {}
        if task.get("status") == "provision_queued":
            return self.provision_task(task_id)
        if task.get("status") != "worker_booting":
            return {}
        worker_id = str(task.get("worker_id") or "")
        worker = worker_heartbeats(self.bus, [worker_id]).get(worker_id)
        if worker and worker.get("status") != "offline":
            return self.dispatch_task(task_id)
        cloud = dict(task.get("cloud") or {})
        if float(cloud.get("worker_boot_deadline") or 0) <= time.time():
            return self.handle_boot_timeout(task_id)
        return {}

    def submit_work(self) -> int:
        with self._lock:
            finished = [task_id for task_id, future in self._inflight.items() if future.done()]
            for task_id in finished:
                future = self._inflight.pop(task_id)
                try:
                    future.result()
                except Exception:  # pragma: no cover - process_task已收口
                    log.exception("CPP云创建线程意外退出: task=%s", task_id)
            capacity = self.concurrency - len(self._inflight)
            if capacity <= 0:
                return 0
            submitted = 0
            for task_id in self._eligible_task_ids():
                if task_id in self._inflight:
                    continue
                self._inflight[task_id] = self._executor.submit(self.process_task, task_id)
                submitted += 1
                if submitted >= capacity:
                    break
            return submitted

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop = stop_event or threading.Event()
        recovered = self.recover_stale()
        if recovered:
            log.warning("已恢复%d条中断的CPP云创建任务", recovered)
        log.info(
            "CPP云创建服务启动，并发=%d，共享RunInstances=%d次/60秒，限流后=%d次/60秒，自动重试=%d次",
            self.concurrency, self.normal_limit, self.throttled_limit, self.max_auto_retries,
        )
        while not stop.wait(self.poll_interval):
            self.submit_work()

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=False)
