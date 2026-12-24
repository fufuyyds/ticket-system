"""CPP 活动记录的完整清理计划，始终保留账号、密码和登录会话。"""
from __future__ import annotations

from src.activity_deletion import ActivityChanged, fingerprint
from .repository import _decode


def activity_key(task):
    return str(task.get("event_id") or task.get("event_name") or "").strip()


def scope_for(repository, db, key):
    live = [repository._task(row) for row in db.execute("SELECT * FROM cpp_tasks").fetchall()]
    archives = [_decode(row["task_json"], {}) for row in db.execute("SELECT task_json FROM cpp_task_audit_snapshots").fetchall()]
    matching_live = [task for task in live if activity_key(task) == key]
    matching_archived = [task for task in archives if activity_key(task) == key]
    matching = {task["task_id"]: task for task in [*matching_archived, *matching_live]}
    tasks = list(matching.values())
    task_ids = sorted(matching)
    ids_clause = f"task_id IN ({','.join('?' for _ in task_ids)})" if task_ids else "1=0"
    audit_clause = ids_clause.replace("task_id", "target_id")
    filters = {
        "cpp_tasks": (ids_clause, task_ids),
        "cpp_task_audit_snapshots": (ids_clause, task_ids),
        "cpp_task_logs": (ids_clause, task_ids),
        "cpp_audit": (f"(target_type='task' AND ({audit_clause})) OR (target_type='event' AND target_id=?)", [*task_ids, key]),
        "cpp_ticket_catalog": ("event_id=?", [key]),
    }
    counts = {table: db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0] for table, (where, args) in filters.items()}
    other = [task for task in [*live, *archives] if activity_key(task) != key]
    other_accounts = {task.get("account_id") for task in other}
    accounts = sorted({str(task["account_id"]) for task in tasks if task.get("account_id")})
    orders = {str(task.get("xianyu_order_id") or "").strip() for task in tasks} - {""}
    orders -= {str(task.get("xianyu_order_id") or "").strip() for task in other}
    blocked = []
    terminal = {"success", "failed", "rejected", "terminated", "stopped", "provision_failed", "cancelled", "dispatch_failed"}
    for task in tasks:
        cloud = task.get("cloud") or {}
        if cloud.get("instance_id") and not cloud.get("released_at"):
            blocked.append(task["task_id"])
        elif task in matching_live and task.get("status") not in terminal:
            pending_without_job = task.get("status") == "pending" and not task.get("job_id")
            if not pending_without_job:
                blocked.append(task["task_id"])
    catalog = db.execute("SELECT * FROM cpp_ticket_catalog WHERE event_id=?", (key,)).fetchone()
    counts.update(applications=len(tasks), orders=sum(bool(task.get("order_id")) for task in tasks), accounts_preserved=len(accounts))
    return {
        "key": key, "tasks": tasks, "accounts": accounts, "exclusive_accounts": sorted(set(accounts) - other_accounts),
        "marketplace_orders": sorted(orders), "filters": filters, "counts": counts,
        "blocked_tasks": sorted(set(blocked)), "catalog": dict(catalog) if catalog else None,
    }


def preview_for(scope):
    return {
        "event_id": scope["key"], "counts": scope["counts"],
        "can_delete": not scope["blocked_tasks"], "blocked_tasks": scope["blocked_tasks"],
        "confirmation_token": fingerprint(scope),
    }


def delete_records(repository, key, token):
    # IMMEDIATE 将审批、任务更新与确认校验放在同一写锁中；中途失败自动回滚。
    with repository._lock, repository.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        scope = scope_for(repository, db, key)
        preview = preview_for(scope)
        if not token or token != preview["confirmation_token"]:
            raise ActivityChanged("CPP 活动数据已变化，请重新打开删除菜单并确认")
        if not preview["can_delete"]:
            raise ActivityChanged("CPP 活动仍有执行中的任务或未释放的云服务器，请先停止并释放")
        for table, (where, args) in scope["filters"].items():
            db.execute(f"DELETE FROM {table} WHERE {where}", args)
        return scope
