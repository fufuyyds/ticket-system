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


def persist_public_task_result(result: AttemptResult, *, request_release: bool = False) -> bool:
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

    def update(task: dict) -> bool:
        return apply_public_task_result(task, result, request_release=request_release)

    try:
        return repository.mutate_job(str(result.job_id), update)
    except Exception as exc:  # noqa: BLE001
        # 结果已经落 SQLite；公开任务快照失败不能阻断结果广播和订单号核对。
        log.warning("公开任务结果快照写入失败: job=%s error=%s", result.job_id, exc)
        return False


def apply_public_task_result(task: dict, result: AttemptResult, *, request_release: bool) -> bool:
    """在任务写锁内合并结果。迟到的失败回执不能覆盖成功或已释放状态。"""
    status = str(task.get("status") or "")
    cloud = task.get("cloud") or {}
    if status in _TERMINAL_STATUSES and not result.success:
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
        # 释放意图与成功状态一起写入；重启后由协调服务恢复。
        # pending 跳过手动终止步骤，保留原始订单和成功状态。
        if (request_release and cloud.get("instance_id") and not cloud.get("released_at")
                and not cloud.get("release_requested_at")):
            cloud.update(release_requested_at=time.time(), release_state="pending",
                         release_reason="job_success")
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
