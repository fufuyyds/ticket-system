"""PostgreSQL audit store concurrency and compatibility contracts."""
from __future__ import annotations

import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.models import AttemptResult, Buyer, Job
from src.postgres_state_repository import close_state_pool
from src.postgres_store import PostgresStore


pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="requires TEST_POSTGRES_URL",
)


@pytest.fixture(autouse=True)
def clean_audit_store(monkeypatch):
    monkeypatch.setenv("TICKET_STATE_BACKEND", "postgres")
    monkeypatch.setenv("TICKET_STATE_DATABASE_URL", os.environ.get("TEST_POSTGRES_URL", ""))
    close_state_pool()
    store = PostgresStore()
    store.truncate_for_test()
    yield
    close_state_pool()


def _application(index: int) -> dict:
    return {
        "task_id": f"load-{index}",
        "source": "public_user",
        "created_at": 1_800_000_000 + index,
        "updated_at": 1_800_000_000 + index,
        "project_id": 42,
        "project_name": "并发测试",
        "owner_admin_id": index % 20 + 1,
        "status": "submitted",
    }


def test_follow_targets_preserve_owner_isolation_and_upsert():
    store = PostgresStore()
    store.save_follow_target(7, "202", "目标账号")
    store.save_follow_target(7, "202", "新昵称")
    store.save_follow_target(8, "202", "其他代理")
    assert store.list_follow_targets(7) == [{"uid": "202", "username": "新昵称"}]
    assert store.count_table("bilibili_follow_targets") == 2
    store.delete_follow_target(7, "202")
    assert store.list_follow_targets(7) == []
    assert store.list_follow_targets(8) == [{"uid": "202", "username": "其他代理"}]


def test_500_application_writes_do_not_queue_behind_a_process_lock():
    store = PostgresStore()

    def write(index: int) -> tuple[bool, float]:
        started = time.perf_counter()
        result = store.record_application(_application(index))
        return result, (time.perf_counter() - started) * 1000

    with ThreadPoolExecutor(max_workers=64) as executor:
        samples = list(executor.map(write, range(500)))

    assert all(ok for ok, _latency in samples)
    latencies = sorted(latency for _ok, latency in samples)
    assert store.count_table("audit_applications") == 500
    assert statistics.quantiles(latencies, n=20)[18] < 200


def test_full_audit_store_contract_roundtrip():
    store = PostgresStore()
    job = Job.build(
        job_id="job-contract",
        task_id="task-contract",
        worker_id="worker-1",
        program="biliticket",
        project_id=42,
        screen_id=7,
        sku_id=9,
        count=1,
        pay_money=68000,
        deadline=1_900_000_000,
        account={
            "account_id": "bili-1",
            "username": "测试账号",
            "owner_admin_id": 7,
        },
        buyers=[Buyer(id=1, name="甲")],
    )
    assert store.record_attempt(job)
    assert store.record_application({
        "task_id": "task-contract",
        "project_id": 42,
        "owner_admin_id": 7,
        "status": "running",
        "job_id": "job-contract",
        "worker_id": "worker-1",
        "created_at": 100,
        "deadline": 200,
    })
    assert store.record_worker_logs(
        "worker-1",
        job_id="job-contract",
        task_id="task-contract",
        lines=["line-1", "line-2"],
        ts=110,
        source_event_uid="event-1",
    )
    assert store.record_worker_logs(
        "worker-1",
        job_id="job-contract",
        lines=["line-1", "line-2"],
        ts=110,
        source_event_uid="event-1",
    )
    assert store.record_worker_event("worker-1", "online")
    assert store.record_operation("assign", worker_id="worker-1")
    assert store.mark_attempt_output_complete("job-contract", 130)
    assert store.record_result(AttemptResult(
        job_id="job-contract",
        task_id="task-contract",
        worker_id="worker-1",
        success=True,
        order_id="order-1",
        reason="ok",
        detail="done",
        buyers_secured=["甲"],
        ts=120,
    ))
    assert store.record_order_statuses([{
        "account_id": "bili-1",
        "order_id": "order-1",
        "status": 2,
        "status_text": "已完成",
        "state": "completed",
        "ctime": "2026-08-12 10:00:00",
        "refreshed_at": 140,
    }]) == 1

    assert store.get_attempt("job-contract")["owner_admin_id"] == 7
    assert store.get_result("job-contract")["detail"] == "done"
    assert len(store.get_worker_logs("worker-1")) == 2
    assert store.order_output_states(["job-contract"]) == {"job-contract": (True, True, 120.0)}
    assert len(store.get_worker_events(owner_admin_id=7)) == 1
    assert len(store.get_operation_events(owner_admin_id=7)) == 1
    assert len(store.get_audit_applications(owner_admin_id=7)) == 1
    assert store.get_audit_attempts(owner_admin_id=7)[0]["platform_status"] == 2
    assert store.get_recent_results(10)[0]["job_id"] == "job-contract"
    assert store.get_recent_audit_results(10, owner_admin_id=7)[0]["job_id"] == "job-contract"
    assert store.metrics(owner_admin_id=7)["success_count"] == 1
    assert store.get_order_statuses("bili-1", ["order-1"])["order-1"]["found"]
    assert store.reassign_attempt_owner("bili-1", 8) == 1
    assert store.clear_audit(150) == 150
    assert store.audit_cutoff() == 150


def test_split_result_and_release_commit_together(monkeypatch):
    from src.postgres_state_repository import PostgresPublicTaskRepository

    store = PostgresStore()
    repo = PostgresPublicTaskRepository()
    repo.upsert(dict(task_id="isolated", job_id="job-split", status="running",
                     cloud={"instance_id": "i-test"}))
    result = AttemptResult(job_id="job-split", worker_id="w-split", success=True, order_id="order")
    event = dict(worker_id="w-split", lines=["测试订单已确认"], job_id=result.job_id)

    def fail(*args):
        raise RuntimeError("模拟中断")

    with monkeypatch.context() as patch:
        patch.setattr(PostgresPublicTaskRepository, "_save", fail)
        with pytest.raises(RuntimeError, match="模拟中断"):
            store.record_dispatch_result(result, request_release=True, confirmation=event)
    assert not store.get_result(result.job_id)
    assert not store.get_worker_logs(result.worker_id)
    assert repo.find_job(result.job_id)["status"] == "running"
    assert store.record_dispatch_result(result, request_release=True, confirmation=event)
    assert store.get_result(result.job_id)["order_id"] == "order"
    assert len(store.get_worker_logs(result.worker_id)) == 1
    task = repo.find_job(result.job_id)
    assert task["status"] == "success"
    assert task["cloud"]["release_state"] == "pending"


def test_log_page_cursor_preserves_duplicate_lines_and_scope():
    store = PostgresStore()
    assert store.record_worker_log_events([
        {"worker_id": "one", "event_uid": "first", "lines": ["A", "A"], "line_ts": [10, 11]},
        {"worker_id": "other", "event_uid": "hidden", "lines": ["B"]},
        {"worker_id": "one", "event_uid": "second", "lines": ["C"]},
    ])
    latest = store.worker_log_page("one", after_id=0, limit=2)
    assert latest["has_more"]
    assert [row["key"] for row in latest["lines"]] == ["first:1", "second:0"]
    before = store.worker_log_page("one", before_id=latest["lines"][0]["id"])
    assert [row["ts"] for row in before["lines"]] == [10]
    assert not before["has_more"]
    after = store.worker_log_page("one", after_id=before["lines"][0]["id"], limit=1)
    assert after["has_more"] and after["lines"][0]["ts"] == 11
