#!/usr/bin/env python3
"""Repair the 2026-08-16 COMICUP public-task cards from durable results.

The script is intentionally one-shot and idempotent: it only promotes existing
cards or recreates a card when a matching ``results.success=1`` row exists.
It never infers success from a worker heartbeat or an account's unrelated order
history.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.models import AttemptResult
from src.paths import PUBLIC_TASKS_PATH
from src.postgres_state_repository import _pool
from src.public_state_repository import PublicTaskRepository
from src.public_task_state import (
    persist_public_task_result,
    recovered_public_task_from_success,
)

_PROJECT_ID = 1004605
_SALE_DEADLINE = 1786878000.0


def _rows() -> list[dict]:
    with _pool().connection() as connection:
        rows = connection.execute(
            """
            SELECT r.job_id,r.task_id,r.worker_id,r.success,r.order_id,r.reason,
                   r.detail,r.buyers_secured,r.order_created_at,r.ts,
                   a.account_id,a.account_label,a.owner_admin_id,a.project_id,
                   a.project_name,a.screen_id,a.sku_id,a.screen_name,a.sku_desc,
                   a.ticket_count,a.pay_money,a.deadline,a.buyer_ids,a.buyer_names,
                   a.created_at
            FROM results r
            JOIN attempts a ON a.job_id=r.job_id
            LEFT JOIN runtime_public_tasks p ON p.job_id=r.job_id
            WHERE r.success=1 AND LOWER(COALESCE(a.program,''))='biliticket'
              AND a.project_id=%s AND a.deadline=%s
              AND (
                  p.job_id IS NULL
                  OR p.status <> 'success'
                  OR (COALESCE(r.order_id,'') <> ''
                      AND COALESCE(p.data->>'order_id','') = '')
              )
            ORDER BY r.ts ASC
            """,
            (_PROJECT_ID, _SALE_DEADLINE),
        ).fetchall()
    output = []
    for row in rows:
        item = dict(row)
        for field in ("buyers_secured", "buyer_ids", "buyer_names"):
            try:
                item[field] = json.loads(item.get(field) or "[]")
            except (TypeError, ValueError):
                item[field] = []
        output.append(item)
    return output


def main() -> None:
    repository = PublicTaskRepository(PUBLIC_TASKS_PATH)
    rows = _rows()
    promoted = 0
    recreated = 0
    skipped = 0
    for row in rows:
        result = AttemptResult(
            job_id=str(row["job_id"]), task_id=str(row.get("task_id") or ""),
            worker_id=str(row.get("worker_id") or ""), success=True,
            order_id=str(row.get("order_id") or ""), reason=str(row.get("reason") or "ok"),
            detail=str(row.get("detail") or ""),
            buyers_secured=list(row.get("buyers_secured") or []),
            order_created_at=float(row.get("order_created_at") or 0),
            ts=float(row.get("ts") or 0),
        )
        if repository.find_job(result.job_id):
            promoted += int(persist_public_task_result(result))
            continue
        if not str(result.order_id).strip():
            skipped += 1
            continue
        repository.upsert(recovered_public_task_from_success(result, row))
        # Apply the single normal result-persistence path after reconstruction.
        promoted += int(persist_public_task_result(result))
        recreated += 1
    print(json.dumps({
        "candidates": len(rows), "promoted": promoted,
        "recreated": recreated, "skipped_without_order_id": skipped,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
