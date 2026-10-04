#!/usr/bin/env python3
"""真实 B 站云准备批次的创建、审批、计时释放和状态核验。

只操作 manifest 中明确列出的任务。每个账号只选择一名完整实名购票人，
并在抢票黑盒记录 started_at 后 600 秒释放对应 ECS。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import secrets
import sys
import time
from collections import Counter
from copy import deepcopy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_accounts  # noqa: E402
from src.paths import PUBLIC_TASKS_PATH  # noqa: E402
from src.postgres_state_repository import _pool  # noqa: E402
from src.postgres_store import PostgresStore  # noqa: E402
from src.public_state_repository import PublicTaskRepository  # noqa: E402
from src.state_backend import postgres_enabled  # noqa: E402


ACTIVE_STATUSES = {
    "pending_review",
    "submitted",
    "approved",
    "provision_queued",
    "provisioning",
    "worker_booting",
    "dispatching",
    "running",
    "queued",
    "paused",
    "stopped",
    "stop_requested",
}
MANIFEST_ROOT = Path("/var/lib/ticket-dispatcher/real-cloud-batches")


def _repository():
    if not postgres_enabled():
        raise RuntimeError("真实云准备批次只允许在 PostgreSQL 生产状态后端运行")
    return PublicTaskRepository(PUBLIC_TASKS_PATH)


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def _load_manifest(path: str) -> tuple[Path, dict]:
    manifest_path = Path(path).resolve()
    with manifest_path.open("r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    if not manifest.get("run_id") or not manifest.get("task_ids"):
        raise RuntimeError("manifest 缺少 run_id 或 task_ids")
    return manifest_path, manifest


def _buyer_snapshot(buyer) -> dict:
    return {
        "id": int(buyer.id),
        "name": str(buyer.name or ""),
        "tel": str(buyer.tel or ""),
        "personal_id": str(buyer.personal_id or ""),
    }


def prepare(args) -> None:
    from src import api

    repository = _repository()
    template = repository.find_task(args.template_task_id)
    if not template:
        raise RuntimeError(f"模板任务不存在: {args.template_task_id}")
    template_assign = deepcopy(template.get("assign_body") or {})
    if str(template.get("program") or template_assign.get("program") or "").lower() != "biliticket":
        raise RuntimeError("模板任务不是 Biliticket")
    if int(template.get("id_bind") or template_assign.get("id_bind") or 0) not in (1, 2):
        raise RuntimeError("模板任务不是实名票")

    active_tasks = repository.list_tasks(
        statuses=ACTIVE_STATUSES,
        limit=5000,
        newest_first=False,
    )
    active_accounts = {
        str(task.get("account_id") or "")
        for task in active_tasks
        if task.get("account_id")
    }
    accounts = load_accounts()
    candidates = []
    for account_id, account in sorted(accounts.items()):
        if account_id in active_accounts or not api._cookie_text(account.cookie or {}):
            continue
        buyer = next(
            (
                item
                for item in account.buyers
                if str(item.id).isdigit()
                and str(item.name or "").strip()
                and str(item.personal_id or "").strip()
                and str(item.tel or "").strip()
            ),
            None,
        )
        if buyer is not None:
            candidates.append((account_id, account, buyer))
    if len(candidates) < args.count:
        raise RuntimeError(
            f"可用且无活跃任务的完整账号+购票人只有 {len(candidates)} 组，少于 {args.count}"
        )

    run_id = args.run_id or time.strftime("b-prep-%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    now = time.time()
    records = []
    selected = []
    project_id = int(template.get("project_id") or template_assign.get("project_id") or 0)
    screen_id = int(template.get("screen_id") or template_assign.get("screen_id") or 0)
    sku_id = int(template.get("sku_id") or template_assign.get("sku_id") or 0)
    if not all((project_id, screen_id, sku_id)):
        raise RuntimeError("模板缺少 project_id/screen_id/sku_id")

    for index, (account_id, account, buyer) in enumerate(candidates[: args.count], start=1):
        assign_body = deepcopy(template_assign)
        assign_body.update(
            {
                "account_id": account_id,
                "buyer_ids": [int(buyer.id)],
                "program": "biliticket",
                "id_bind": int(template.get("id_bind") or assign_body.get("id_bind") or 2),
                "count": 1,
                "contact_name": "",
                "contact_tel": "",
                "push_config": {"push_actions": []},
            }
        )
        signature = api._public_task_signature(
            account_id, assign_body, project_id, screen_id, sku_id
        )
        if repository.active_signature(signature, ACTIVE_STATUSES):
            raise RuntimeError(f"候选账号在准备期间出现相同活跃任务: {account_id}")
        task_id = f"utask-{int(now * 1000) + index}-{secrets.token_hex(3)}"
        label = (
            str(template.get("label") or assign_body.get("label") or "B站抢票")
            + f" [准备压测 {run_id} #{index:03d}]"
        )
        assign_body["label"] = label
        buyer_snapshot = [_buyer_snapshot(buyer)]
        account_phone = str(account.phone or "").strip()
        record = {
            "task_id": task_id,
            "job_id": "",
            "worker_id": "",
            "account_id": account_id,
            "uid": account.uid,
            "username": account.username,
            "project_id": project_id,
            "screen_id": screen_id,
            "sku_id": sku_id,
            "screen_name": assign_body.get("screen_name", ""),
            "sku_desc": assign_body.get("sku_desc", ""),
            "label": label,
            "program": "biliticket",
            "signature": signature,
            "status": "pending_review",
            "source": "admin_manual",
            "owner_admin_id": int(account.owner_admin_id or api._legacy_owner_id()),
            "created_at": now + index / 1000,
            "updated_at": now + index / 1000,
            "assign_body": assign_body,
            "buyer_ids": [int(buyer.id)],
            "pay_money": int(assign_body.get("pay_money") or template.get("pay_money") or 0),
            "unit_price": int(assign_body.get("unit_price") or template.get("unit_price") or 0),
            "deadline": assign_body.get("deadline") or template.get("deadline"),
            "action": str(assign_body.get("action") or "rush"),
            "id_bind": int(assign_body.get("id_bind") or 2),
            "contact_name": "",
            "contact_tel": "",
            "count": 1,
            "prefill_phone": str(assign_body.get("prefill_phone") or ""),
            "account_phone": account_phone,
            "query_phone": account_phone,
            "xianyu_order_id": f"REAL-PREP-{run_id}-{index:03d}",
            "sale_date": str(assign_body.get("sale_date") or template.get("sale_date") or ""),
            "max_per_order": int(assign_body.get("max_per_order") or template.get("max_per_order") or 1),
            "ticket_status": str(assign_body.get("ticket_status") or template.get("ticket_status") or ""),
            "hot_project": bool(assign_body.get("hot_project", template.get("hot_project", False))),
            "buyer_info": str(assign_body.get("buyer_info") or template.get("buyer_info") or ""),
            "advanced_mode": False,
            "buyer_snapshot": buyer_snapshot,
            "push_config": {"push_actions": []},
            "check_interval": float(assign_body.get("check_interval", 3.0)),
            "stock_check_available_delay": float(assign_body.get("stock_check_available_delay", 0.0)),
            "delta": float(assign_body.get("delta", 0.05)),
            "params": deepcopy(template.get("params") or {
                "order_interval": float(assign_body.get("retry_interval", 0.3)),
                "after_sale_begin_delay": float(assign_body.get("after_sale_begin_delay", 0.0)),
                "debug": bool(assign_body.get("debug", True)),
            }),
            "loadtest_run_id": run_id,
            "loadtest_template_task_id": args.template_task_id,
            "loadtest_release_after_seconds": int(args.release_after),
        }
        records.append(record)
        selected.append({"task_id": task_id, "account_id": account_id, "buyer_id": int(buyer.id)})

    saved = repository.upsert_many(records)
    if len(saved) != args.count:
        raise RuntimeError(f"批量写入数量异常: {len(saved)} != {args.count}")
    store = PostgresStore()
    archived = store.record_applications(saved)
    store.record_operations(
        [
            {
                "action": "manual_task_created",
                "label": record["label"],
                "task_id": record["task_id"],
                "worker_id": "",
                "detail": f"真实云准备批次 {run_id} 创建待审核申请",
                "owner_admin_id": record["owner_admin_id"],
            }
            for record in saved
        ]
    )
    manifest = {
        "version": 1,
        "run_id": run_id,
        "template_task_id": args.template_task_id,
        "created_at": time.time(),
        "release_after_seconds": int(args.release_after),
        "startup_timeout_seconds": int(args.startup_timeout),
        "task_ids": [record["task_id"] for record in saved],
        "selected": selected,
        "started_at": {},
        "release_requested_at": {},
        "archived_applications": int(sum(bool(value) for value in archived)),
    }
    manifest_path = MANIFEST_ROOT / f"{run_id}.json"
    _atomic_json(manifest_path, manifest)
    print(json.dumps({
        "status": "prepared",
        "run_id": run_id,
        "created": len(saved),
        "manifest": str(manifest_path),
    }, ensure_ascii=False))


def _init_api_runtime():
    from src import api
    from src.bus import get_bus

    api._store = PostgresStore()
    api._bus = get_bus()
    api._reload_worker_configs()
    return api


def approve(args) -> None:
    manifest_path, manifest = _load_manifest(args.manifest)
    repository = _repository()
    task_ids = list(dict.fromkeys(str(value) for value in manifest["task_ids"]))
    tasks = {task_id: repository.find_task(task_id) for task_id in task_ids}
    invalid = [
        task_id
        for task_id, task in tasks.items()
        if not task
        or task.get("loadtest_run_id") != manifest["run_id"]
        or task.get("status") != "pending_review"
    ]
    if invalid:
        raise RuntimeError(f"审批前批次状态不一致，异常任务数: {len(invalid)}")
    api = _init_api_runtime()

    def one(task_id: str):
        try:
            response = api.admin_approve_public_task(task_id, None, {"program": "biliticket"})
            return task_id, str(response.get("status") or "ok"), ""
        except Exception as exc:  # noqa: BLE001
            return task_id, "failed", f"{type(exc).__name__}: {exc}"

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        for result in executor.map(one, task_ids):
            results.append(result)
    statuses = Counter(status for _task_id, status, _error in results)
    failures = [
        {"task_id": task_id, "error": error}
        for task_id, status, error in results
        if status == "failed"
    ]
    manifest["approved_at"] = time.time()
    manifest["approval_statuses"] = dict(statuses)
    manifest["approval_failures"] = failures
    _atomic_json(manifest_path, manifest)
    print(json.dumps({
        "status": "approved" if not failures else "partial",
        "run_id": manifest["run_id"],
        "counts": dict(statuses),
        "failures": len(failures),
    }, ensure_ascii=False))
    if failures:
        raise SystemExit(2)


def retry_failed(args) -> None:
    manifest_path, manifest = _load_manifest(args.manifest)
    repository = _repository()
    tasks = _batch_snapshot(manifest)
    retry_ids = [
        task_id
        for task_id, task in tasks.items()
        if task.get("status") in {"provision_failed", "dispatch_failed"}
    ][: args.batch_size]
    if not retry_ids:
        print(json.dumps({"status": "nothing_to_retry", "run_id": manifest["run_id"]}, ensure_ascii=False))
        return
    for task_id in retry_ids:
        task = repository.find_task(task_id) or {}
        cloud = dict(task.get("cloud") or {})
        for field in ("provision_error", "provision_error_at"):
            cloud.pop(field, None)
        repository.upsert({"task_id": task_id, "cloud": cloud, "updated_at": time.time()})

    api = _init_api_runtime()

    retry_statuses = {
        task_id: str((repository.find_task(task_id) or {}).get("status") or "")
        for task_id in retry_ids
    }

    def one(task_id: str):
        try:
            body = None if retry_statuses.get(task_id) == "dispatch_failed" else {"program": "biliticket"}
            response = api.admin_approve_public_task(task_id, None, body)
            return task_id, str(response.get("status") or "ok"), ""
        except Exception as exc:  # noqa: BLE001
            return task_id, "failed", f"{type(exc).__name__}: {exc}"

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        results = list(executor.map(one, retry_ids))
    statuses = Counter(status for _task_id, status, _error in results)
    failures = [
        {"task_id": task_id, "error": error}
        for task_id, status, error in results
        if status == "failed"
    ]
    manifest.setdefault("retry_batches", []).append({
        "at": time.time(),
        "requested": len(retry_ids),
        "statuses": dict(statuses),
        "failures": failures,
    })
    _atomic_json(manifest_path, manifest)
    print(json.dumps({
        "status": "retried" if not failures else "partial",
        "run_id": manifest["run_id"],
        "requested": len(retry_ids),
        "counts": dict(statuses),
        "failures": len(failures),
    }, ensure_ascii=False))


def _started_times(job_ids: list[str]) -> dict[str, float]:
    if not job_ids:
        return {}
    with _pool().connection() as connection:
        rows = connection.execute(
            "SELECT job_id, started_at FROM attempts WHERE job_id = ANY(%s) AND started_at IS NOT NULL",
            (job_ids,),
        ).fetchall()
    return {str(row["job_id"]): float(row["started_at"]) for row in rows}


def _heartbeat_started_times(tasks: dict[str, dict]) -> dict[str, float]:
    """从 Worker 当前任务心跳补回高并发窗口中可能丢失的 job_started。"""
    from src.bus import get_bus

    workers = get_bus().list_workers()
    started: dict[str, float] = {}
    for task in tasks.values():
        job_id = str(task.get("job_id") or "")
        worker_id = str(task.get("worker_id") or "")
        worker = workers.get(worker_id) or {}
        current = worker.get("current") if isinstance(worker.get("current"), dict) else {}
        if (
            job_id
            and str(worker.get("current_job_id") or "") == job_id
            and str(current.get("job_id") or "") == job_id
            and current.get("started_at")
        ):
            started[job_id] = float(current["started_at"])
    return started


def _batch_snapshot(manifest: dict) -> dict[str, dict]:
    wanted_ids = list(dict.fromkeys(str(value) for value in manifest["task_ids"]))
    if not wanted_ids:
        return {}
    with _pool().connection() as connection:
        rows = connection.execute(
            "SELECT data FROM runtime_public_tasks WHERE task_id = ANY(%s)",
            (wanted_ids,),
        ).fetchall()
    return {
        str(task.get("task_id") or ""): task
        for task in (deepcopy(row["data"]) for row in rows)
        if task.get("loadtest_run_id") == manifest["run_id"]
    }


def _status_payload(manifest: dict, tasks: dict[str, dict]) -> dict:
    statuses = Counter(str(task.get("status") or "missing") for task in tasks.values())
    instances = sum(bool((task.get("cloud") or {}).get("instance_id")) for task in tasks.values())
    released = sum(bool((task.get("cloud") or {}).get("released_at")) for task in tasks.values())
    provision_errors = Counter(
        str((task.get("cloud") or {}).get("provision_error") or "")[:180]
        for task in tasks.values()
        if (task.get("cloud") or {}).get("provision_error")
    )
    return {
        "run_id": manifest["run_id"],
        "tasks": len(tasks),
        "statuses": dict(statuses),
        "instances": instances,
        "program_started": len(manifest.get("started_at") or {}),
        "release_requested": len(manifest.get("release_requested_at") or {}),
        "released": released,
        "provision_errors": dict(provision_errors.most_common(5)),
    }


def status(args) -> None:
    _path, manifest = _load_manifest(args.manifest)
    tasks = _batch_snapshot(manifest)
    print(json.dumps(_status_payload(manifest, tasks), ensure_ascii=False, indent=2))


def _release_task_ids(api, task_ids: list[str], manifest_path: Path, manifest: dict) -> None:
    if not task_ids:
        return
    response = api.admin_release_all_public_task_clouds(None, {"task_ids": task_ids})
    now = time.time()
    for task_id in task_ids:
        manifest.setdefault("release_requested_at", {})[task_id] = now
    manifest.setdefault("release_batches", []).append({
        "at": now,
        "task_count": len(task_ids),
        "response": {
            "requested": response.get("requested"),
            "released": response.get("released"),
            "failed": response.get("failed"),
        },
    })
    _atomic_json(manifest_path, manifest)


def release(args) -> None:
    manifest_path, manifest = _load_manifest(args.manifest)
    tasks = _batch_snapshot(manifest)
    api = _init_api_runtime()
    with_instance = [
        task_id
        for task_id, task in tasks.items()
        if (task.get("cloud") or {}).get("instance_id")
        and not (task.get("cloud") or {}).get("released_at")
    ]
    no_instance = [
        task_id
        for task_id, task in tasks.items()
        if not (task.get("cloud") or {}).get("instance_id")
        and task.get("status") in ACTIVE_STATUSES | {"provision_failed", "dispatch_failed"}
    ]
    for task_id in no_instance:
        _repository().transition(
            task_id,
            expected_statuses=ACTIVE_STATUSES | {"provision_failed", "dispatch_failed"},
            status="terminated",
            fields={"reason": "loadtest_safety_release", "terminated_at": time.time(), "updated_at": time.time()},
        )
    _release_task_ids(api, with_instance, manifest_path, manifest)
    print(json.dumps({
        "status": "release_requested",
        "with_instance": len(with_instance),
        "cancelled_without_instance": len(no_instance),
    }, ensure_ascii=False))


def monitor(args) -> None:
    manifest_path, manifest = _load_manifest(args.manifest)
    wait_deadline = time.time() + 600
    while not manifest.get("approved_at"):
        if time.time() >= wait_deadline:
            raise RuntimeError("等待批次审批超过600秒")
        time.sleep(1)
        manifest_path, manifest = _load_manifest(args.manifest)
    release_after = int(manifest.get("release_after_seconds") or 600)
    startup_timeout = int(manifest.get("startup_timeout_seconds") or 1800)
    hard_deadline = float(manifest["approved_at"]) + startup_timeout
    api = _init_api_runtime()
    last_summary = ""

    while True:
        now = time.time()
        tasks = _batch_snapshot(manifest)
        if len(tasks) != len(manifest["task_ids"]):
            raise RuntimeError(f"批次任务缺失: {len(tasks)}/{len(manifest['task_ids'])}")
        job_ids = [str(task.get("job_id") or "") for task in tasks.values() if task.get("job_id")]
        started_by_job = _started_times(job_ids)
        heartbeat_started = _heartbeat_started_times(tasks)
        for job_id, started_at in heartbeat_started.items():
            if job_id not in started_by_job:
                api._store.mark_attempt_started(job_id, started_at=started_at)
                started_by_job[job_id] = started_at
        changed = False
        for task_id, task in tasks.items():
            job_id = str(task.get("job_id") or "")
            started_at = started_by_job.get(job_id)
            if started_at and task_id not in manifest.setdefault("started_at", {}):
                manifest["started_at"][task_id] = started_at
                changed = True
        if changed:
            _atomic_json(manifest_path, manifest)

        due = []
        for task_id, started_at in manifest.get("started_at", {}).items():
            task = tasks.get(task_id) or {}
            cloud = task.get("cloud") or {}
            previous_request = float(manifest.get("release_requested_at", {}).get(task_id) or 0)
            if (
                now >= float(started_at) + release_after
                and cloud.get("instance_id")
                and not cloud.get("released_at")
                and (not previous_request or now - previous_request >= 60)
            ):
                due.append(task_id)
        for task_id, task in tasks.items():
            cloud = task.get("cloud") or {}
            if (
                task.get("status") in {"provision_failed", "dispatch_failed", "failed"}
                and cloud.get("instance_id")
                and not cloud.get("released_at")
                and task_id not in manifest.get("started_at", {})
                and (
                    not float(manifest.get("release_requested_at", {}).get(task_id) or 0)
                    or now - float(manifest.get("release_requested_at", {}).get(task_id) or 0) >= 60
                )
            ):
                due.append(task_id)
        due = list(dict.fromkeys(due))
        _release_task_ids(api, due, manifest_path, manifest)

        if now >= hard_deadline and not manifest.get("hard_deadline_enforced_at"):
            manifest["hard_deadline_enforced_at"] = now
            _atomic_json(manifest_path, manifest)
            tasks = _batch_snapshot(manifest)
            with_instance = [
                task_id
                for task_id, task in tasks.items()
                if (task.get("cloud") or {}).get("instance_id")
                and not (task.get("cloud") or {}).get("released_at")
                and task_id not in manifest.setdefault("release_requested_at", {})
            ]
            for task_id, task in tasks.items():
                if (task.get("cloud") or {}).get("instance_id"):
                    continue
                _repository().transition(
                    task_id,
                    expected_statuses=ACTIVE_STATUSES | {"provision_failed", "dispatch_failed"},
                    status="terminated",
                    fields={"reason": "loadtest_startup_timeout", "terminated_at": now, "updated_at": now},
                )
            _release_task_ids(api, with_instance, manifest_path, manifest)

        tasks = _batch_snapshot(manifest)
        payload = _status_payload(manifest, tasks)
        summary = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        if summary != last_summary:
            print(summary, flush=True)
            last_summary = summary

        all_terminal_or_released = all(
            (task.get("cloud") or {}).get("released_at")
            or (
                not (task.get("cloud") or {}).get("instance_id")
                and task.get("status") in {"terminated", "rejected", "cancelled", "failed", "provision_failed", "dispatch_failed"}
                and now >= hard_deadline
            )
            for task in tasks.values()
        )
        if all_terminal_or_released:
            manifest["completed_at"] = time.time()
            manifest["final_status"] = payload
            _atomic_json(manifest_path, manifest)
            return
        time.sleep(max(1.0, float(args.poll_interval)))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser()
    commands = root.add_subparsers(dest="command", required=True)
    prepare_cmd = commands.add_parser("prepare")
    prepare_cmd.add_argument("--template-task-id", required=True)
    prepare_cmd.add_argument("--count", type=int, default=300)
    prepare_cmd.add_argument("--release-after", type=int, default=600)
    prepare_cmd.add_argument("--startup-timeout", type=int, default=1800)
    prepare_cmd.add_argument("--run-id", default="")
    prepare_cmd.set_defaults(func=prepare)

    approve_cmd = commands.add_parser("approve")
    approve_cmd.add_argument("--manifest", required=True)
    approve_cmd.add_argument("--concurrency", type=int, default=30)
    approve_cmd.set_defaults(func=approve)

    retry_cmd = commands.add_parser("retry-failed")
    retry_cmd.add_argument("--manifest", required=True)
    retry_cmd.add_argument("--batch-size", type=int, default=30)
    retry_cmd.add_argument("--concurrency", type=int, default=30)
    retry_cmd.set_defaults(func=retry_failed)

    monitor_cmd = commands.add_parser("monitor")
    monitor_cmd.add_argument("--manifest", required=True)
    monitor_cmd.add_argument("--poll-interval", type=float, default=5.0)
    monitor_cmd.set_defaults(func=monitor)

    status_cmd = commands.add_parser("status")
    status_cmd.add_argument("--manifest", required=True)
    status_cmd.set_defaults(func=status)

    release_cmd = commands.add_parser("release")
    release_cmd.add_argument("--manifest", required=True)
    release_cmd.set_defaults(func=release)
    return root


if __name__ == "__main__":
    parsed = parser().parse_args()
    parsed.func(parsed)
