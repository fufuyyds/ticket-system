"""按 B 站项目标识清理本站记录，账号与平台上的真实订单始终保留。"""
from __future__ import annotations

import hashlib
import json
import re


class ActivityChanged(RuntimeError):
    """确认后活动数据变化，必须重新预览。"""


def project_id(row):
    try:
        return int(row.get("project_id") or (row.get("assign_body") or {}).get("project_id") or 0)
    except (TypeError, ValueError):
        return 0


def order_ids(value):
    if isinstance(value, list):
        return {str(item).strip() for item in value if str(item).strip()}
    return {part for part in re.split(r"[\s,;，；]+", str(value or "").strip()) if part}


def fingerprint(scope):
    return hashlib.sha256(json.dumps(scope, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def build_scope(store, target, tasks):
    """同时覆盖已离开任务列表的历史申请；所有关联都用 ID，绝不按活动名称匹配。"""
    matching = [task for task in tasks if project_id(task) == target]
    other = [task for task in tasks if project_id(task) != target]
    applications = [dict(zip(("task_id", "job_id", "worker_id", "account_id", "xianyu_order_id"), row)) for row in store.conn.execute(
        "SELECT task_id,job_id,worker_id,account_id,xianyu_order_id FROM audit_applications WHERE project_id=?", (target,),
    ).fetchall()]
    attempts = [dict(zip(("job_id", "worker_id", "account_id"), row)) for row in store.conn.execute(
        "SELECT job_id,worker_id,account_id FROM attempts WHERE project_id=?", (target,),
    ).fetchall()]
    rows = [*matching, *applications, *attempts]
    ids = lambda field: sorted({str(row.get(field) or "") for row in rows} - {""})
    jobs = sorted(set(ids("job_id")) | {str(row["paused_job_id"]) for row in matching if row.get("paused_job_id")})
    workers = set(ids("worker_id"))
    # 共享 Worker 的无任务日志和事件属于其他活动，不能一起删除。
    for table in ("attempts", "audit_applications"):
        workers -= {str(row[0]) for row in store.conn.execute(f"SELECT DISTINCT worker_id FROM {table} WHERE project_id<>?", (target,)).fetchall()}
    workers -= {str(row.get("worker_id") or "") for row in other}
    ticket_orders = {(str(account), str(order)) for account, raw in store.conn.execute(
        "SELECT a.account_id,r.order_id FROM results r JOIN attempts a ON a.job_id=r.job_id WHERE a.project_id=?", (target,),
    ).fetchall() for order in order_ids(raw)}
    ticket_orders |= {(str(row.get("account_id") or ""), order) for row in matching for order in order_ids(row.get("order_id"))}
    other_orders = {(str(account), str(order)) for account, raw in store.conn.execute(
        "SELECT a.account_id,r.order_id FROM results r JOIN attempts a ON a.job_id=r.job_id WHERE a.project_id<>?", (target,),
    ).fetchall() for order in order_ids(raw)}
    other_orders |= {(str(row.get("account_id") or ""), order) for row in other for order in order_ids(row.get("order_id"))}
    ticket_orders -= other_orders
    marketplace_orders = {str(row.get("xianyu_order_id") or (row.get("assign_body") or {}).get("xianyu_order_id") or "").strip() for row in [*matching, *applications]} - {""}
    shared_marketplace = {str(row[0] or "").strip() for row in store.conn.execute("SELECT xianyu_order_id FROM audit_applications WHERE project_id<>?", (target,)).fetchall()}
    shared_marketplace |= {str(row.get("xianyu_order_id") or (row.get("assign_body") or {}).get("xianyu_order_id") or "").strip() for row in other}
    return {
        "project_id": target, "task_ids": ids("task_id"), "job_ids": jobs,
        "worker_ids": sorted(workers), "all_worker_ids": ids("worker_id"), "account_ids": ids("account_id"),
        "ticket_orders": sorted(ticket_orders),
        "marketplace_orders": sorted(marketplace_orders - shared_marketplace),
        "public_tasks": matching,
    }


def deletion_filters(scope):
    """返回固定表名、占位符查询；用户提供的 ID 只作为参数。"""
    def membership(column, values):
        return (f"{column} IN ({','.join('?' for _ in values)})", list(values)) if values else ("1=0", [])

    jobs, job_args = membership("job_id", scope["job_ids"])
    tasks, task_args = membership("task_id", scope["task_ids"])
    workers, worker_args = membership("worker_id", scope["worker_ids"])
    return {
        "results": (jobs, job_args),
        "worker_logs": (f"({jobs}) OR ({tasks}) OR ({workers})", job_args + task_args + worker_args),
        "worker_events": (workers, worker_args),
        "operation_events": (f"({tasks}) OR ({workers})", task_args + worker_args),
        "audit_applications": ("project_id=?", [scope["project_id"]]),
        "attempts": ("project_id=?", [scope["project_id"]]),
    }


def counts_for(store, scope):
    counts = {table: int(store.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]) for table, (where, args) in deletion_filters(scope).items()}
    counts.update(public_tasks=len(scope["public_tasks"]), applications=len(scope["task_ids"]), orders=len(scope["ticket_orders"]), accounts_preserved=len(scope["account_ids"]))
    return counts


def purge_records(store, scope):
    """在 Store 的同一事务中移除申请、结果、订单状态及日志。"""
    counts = {}
    for account_id, order_id in scope["ticket_orders"]:
        store.conn.execute("DELETE FROM order_status_history WHERE account_id=? AND order_id=?", (account_id, order_id))
    for table, (where, args) in deletion_filters(scope).items():
        counts[table] = store.conn.execute(f"DELETE FROM {table} WHERE {where}", args).rowcount
    return counts
