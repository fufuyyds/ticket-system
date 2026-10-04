"""将 Worker 结果持久化回公开任务，避免展示依赖可清空的审计表。"""
from __future__ import annotations

import logging
import time

from .models import AttemptResult
from .paths import PUBLIC_TASKS_PATH
from .public_state_repository import PublicTaskRepository

log = logging.getLogger("public_task_state")

_STOP_REASONS = {"manual_pause", "manual_worker_stop"}
_TERMINAL_REASONS = {
    "manual_cloud_release",
    "worker_deleted",
    "worker_shutdown",
}
_TERMINAL_STATUSES = {
    "success",
    "failed",
    "cancelled",
    "terminated",
    "rejected",
}


def recovered_public_task_from_success(
    result: AttemptResult,
    attempt: dict,
) -> dict:
    """Rebuild a display record only from a persisted, successful attempt.

    This is deliberately a data-recovery helper rather than a normal dispatch
    path.  A manually deleted card must not be recreated merely because a
    worker is still emitting events; callers may use it only with the durable
    ``results.success`` evidence collected by the reconciler.
    """
    worker_id = str(result.worker_id or attempt.get("worker_id") or "")
    prefix = "cloud-worker-"
    recovered_task_id = (
        worker_id[len(prefix):]
        if worker_id.startswith(prefix)
        and worker_id[len(prefix):].startswith("utask-")
        else f"recovered-{result.job_id}"
    )
    result_ts = float(result.ts or time.time())
    created_at = float(attempt.get("created_at") or result_ts)
    project_name = str(attempt.get("project_name") or attempt.get("task_id") or "")
    return {
        "task_id": recovered_task_id,
        "job_id": str(result.job_id),
        "worker_id": worker_id,
        "account_id": str(attempt.get("account_id") or ""),
        "account_label": str(attempt.get("account_label") or ""),
        "owner_admin_id": int(attempt.get("owner_admin_id") or 0),
        "project_id": attempt.get("project_id"),
        "screen_id": attempt.get("screen_id"),
        "sku_id": attempt.get("sku_id"),
        "screen_name": str(attempt.get("screen_name") or ""),
        "sku_desc": str(attempt.get("sku_desc") or ""),
        "label": project_name,
        "program": "biliticket",
        "buyer_ids": list(attempt.get("buyer_ids") or []),
        "buyer_names": list(attempt.get("buyer_names") or []),
        "count": int(attempt.get("ticket_count") or 1),
        "pay_money": attempt.get("pay_money") or 0,
        "deadline": attempt.get("deadline") or 0,
        "created_at": created_at,
        "updated_at": result_ts,
        "recovered_at": time.time(),
        "recovery_source": "persisted_success_result",
    }


def persist_public_task_result(result: AttemptResult) -> bool:
    """按 job_id 保存最终状态；返回是否找到并更新了任务。"""
    if not result.job_id:
        return False
    # Collector 也处理非公开任务。先读一次可避免它们无意义地重写公开任务文件。
    try:
        repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
        current = repository.find_job(str(result.job_id))
    except Exception as exc:  # noqa: BLE001
        log.warning("公开任务快照读取失败: job=%s error=%s", result.job_id, exc)
        return False
    if not current:
        return False
    current_status = str(current.get("status") or "")
    current_cloud = current.get("cloud") or {}
    enrich_success_order = (
        current_status == "success"
        and bool(result.success)
        and bool(str(result.order_id or "").strip())
        and not bool(str(current.get("order_id") or "").strip())
    )
    # A durable worker success is stronger evidence than a preceding manual
    # release.  The latter can race with the order-list confirmation and used
    # to hide genuinely successful orders permanently.
    if current_status in _TERMINAL_STATUSES and not (
        enrich_success_order or result.success
    ):
        return False
    if current_cloud.get("released_at") and not result.success:
        return False

    def update(task: dict) -> bool:
        # The snapshot can change between find_job() and mutate_job(). Repeat the
        # terminal guard inside the atomic mutation so a delayed Redis result
        # cannot resurrect a task after its cloud server has been released.
        status = str(task.get("status") or "")
        cloud = task.get("cloud") or {}
        enrich_order = (
            status == "success"
            and bool(result.success)
            and bool(str(result.order_id or "").strip())
            and not bool(str(task.get("order_id") or "").strip())
        )
        if status in _TERMINAL_STATUSES and not (enrich_order or result.success):
            return False
        if cloud.get("released_at") and not result.success:
            return False
        reason = str(result.reason or "")
        task["result"] = {
            "job_id": result.job_id,
            "success": bool(result.success),
            "order_id": str(result.order_id or ""),
            "reason": reason,
            "ts": float(result.ts or time.time()),
        }
        task["result_at"] = float(result.ts or time.time())
        task["updated_at"] = time.time()
        if result.success:
            task["status"] = "success"
            task["reason"] = "ok"
            task["order_id"] = str(result.order_id or task.get("order_id") or "")
            task["success_at"] = task.get("success_at") or float(
                result.ts or time.time()
            )
        elif reason in _STOP_REASONS:
            task["status"] = "stopped"
            task["reason"] = reason
        elif reason in _TERMINAL_REASONS:
            task["status"] = "terminated"
            task["reason"] = reason
        elif reason == "cancelled":
            task["status"] = "cancelled"
            task["reason"] = reason
        else:
            task["status"] = "failed"
            task["reason"] = reason
        return True

    try:
        return repository.mutate_job(str(result.job_id), update)
    except Exception as exc:  # noqa: BLE001
        # 结果已经落 SQLite；公开任务快照失败不能阻断结果广播和订单号核对。
        log.warning("公开任务结果快照写入失败: job=%s error=%s", result.job_id, exc)
        return False
