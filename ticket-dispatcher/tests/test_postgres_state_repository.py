"""PostgreSQL Adapter 的行级并发契约；提供 TEST_POSTGRES_URL 时执行。"""
from __future__ import annotations

import os
import threading

import pytest

from src.postgres_state_repository import (
    PostgresAccountRepository,
    PostgresPublicSessionRepository,
    PostgresPublicTaskRepository,
    close_state_pool,
    ensure_runtime_state_schema,
)


pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="需要 TEST_POSTGRES_URL",
)


@pytest.fixture(autouse=True)
def clean_runtime_state(monkeypatch):
    monkeypatch.setenv("TICKET_STATE_DATABASE_URL", os.environ.get("TEST_POSTGRES_URL", ""))
    close_state_pool()
    ensure_runtime_state_schema()
    from src.postgres_state_repository import _pool

    with _pool().connection() as connection:
        connection.execute(
            "TRUNCATE runtime_public_sessions, runtime_public_tasks, runtime_accounts "
            "RESTART IDENTITY"
        )
    yield
    close_state_pool()


def test_different_task_rows_update_concurrently_without_lost_updates():
    repository = PostgresPublicTaskRepository()
    repository.upsert_many([
        {"task_id": "task-a", "status": "queued"},
        {"task_id": "task-b", "status": "queued"},
    ])
    ready = threading.Barrier(2)

    def mutate(task_id, field):
        ready.wait()
        assert repository.mutate_task(
            task_id,
            lambda task: task.update({field: True}),
        )

    threads = [
        threading.Thread(target=mutate, args=("task-a", "cloud_ready")),
        threading.Thread(target=mutate, args=("task-b", "result_ready")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert repository.find_task("task-a")["cloud_ready"] is True
    assert repository.find_task("task-b")["result_ready"] is True


def test_only_one_concurrent_transition_claims_same_task():
    repository = PostgresPublicTaskRepository()
    repository.upsert({"task_id": "claim", "status": "pending_review"})
    ready = threading.Barrier(2)
    claims = []

    def claim(worker_id):
        ready.wait()
        claims.append(repository.transition(
            "claim",
            expected_statuses={"pending_review"},
            status="provisioning",
            fields={"worker_id": worker_id},
        ))

    threads = [
        threading.Thread(target=claim, args=("worker-a",)),
        threading.Thread(target=claim, args=("worker-b",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len([item for item in claims if item]) == 1


def test_concurrent_same_account_logins_merge_and_leave_one_token():
    repository = PostgresPublicSessionRepository(touch_write_interval=60)
    ready = threading.Barrier(2)

    def login(token, field):
        ready.wait()
        repository.put({
            "token": token,
            "account_id": "public_bili_404",
            "uid": 404,
            field: True,
            "last_seen": 100,
        })

    threads = [
        threading.Thread(target=login, args=("token-a", "from_a")),
        threading.Thread(target=login, args=("token-b", "from_b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    sessions = [
        session
        for token in ("token-a", "token-b")
        if (session := repository.touch(token, now=120)) is not None
    ]
    assert len(sessions) == 1
    assert sessions[0]["from_a"] is True
    assert sessions[0]["from_b"] is True


def test_account_updates_touch_only_target_rows():
    repository = PostgresAccountRepository()
    repository.upsert_many([
        {"account_id": "bili_1", "uid": 1, "username": "one"},
        {"account_id": "bili_2", "uid": 2, "username": "two"},
    ])

    assert repository.update_fields("bili_1", {"cookie_status": "valid"})
    assert repository.get("bili_1")["cookie_status"] == "valid"
    assert "cookie_status" not in repository.get("bili_2")


def test_phone_query_uses_index_fields_and_supports_masked_bound_phone():
    repository = PostgresPublicTaskRepository()
    repository.upsert_many([
        {
            "task_id": "exact",
            "query_phone": "13800000001",
            "status": "queued",
            "updated_at": 2,
        },
        {
            "task_id": "masked",
            "query_phone": "159*****328",
            "status": "queued",
            "updated_at": 3,
        },
        {
            "task_id": "other",
            "query_phone": "13700000000",
            "status": "queued",
            "updated_at": 4,
        },
    ])

    assert [item["task_id"] for item in repository.query_phone(
        "15996816328", {"rejected"}
    )] == ["masked"]
    assert [item["task_id"] for item in repository.query_phone(
        "13800000001", {"rejected"}
    )] == ["exact"]


def test_admin_listing_filters_owner_and_status_in_database():
    repository = PostgresPublicTaskRepository()
    repository.upsert_many([
        {"task_id": "old-visible", "owner_admin_id": 7, "status": "queued"},
        {"task_id": "hidden", "owner_admin_id": 8, "status": "queued"},
        {"task_id": "terminal", "owner_admin_id": 7, "status": "rejected"},
        {"task_id": "new-visible", "owner_admin_id": 7, "status": "running"},
    ])

    assert [item["task_id"] for item in repository.list_tasks(
        owner_ids={7},
        statuses={"queued", "running"},
        limit=10,
        newest_first=True,
    )] == ["new-visible", "old-visible"]
