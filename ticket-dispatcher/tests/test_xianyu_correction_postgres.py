"""PostgreSQL 原子同步运行快照与审计订单号，运行于隔离测试库。"""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from src.postgres_state_repository import PostgresPublicTaskRepository, close_state_pool
from src.postgres_store import PostgresStore

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="requires TEST_POSTGRES_URL")


@pytest.fixture
def records(monkeypatch):
    monkeypatch.setenv("TICKET_STATE_BACKEND", "postgres")
    monkeypatch.setenv("TICKET_STATE_DATABASE_URL", os.environ["TEST_POSTGRES_URL"])
    close_state_pool()
    store = PostgresStore()
    tasks = PostgresPublicTaskRepository()
    for index in range(2):
        row = {"task_id": f"correction-{index}", "project_id": 999999, "owner_admin_id": 7, "xianyu_order_id": "zch", "status": "running", "created_at": 123, "assign_body": {"xianyu_order_id": "zch"}}
        tasks.upsert(row)
        store.record_application(row)
    yield store, tasks
    for index in range(2):
        tasks.remove(f"correction-{index}")
    store.truncate_for_test()
    close_state_pool()


def test_runtime_and_archive_are_updated_in_one_transaction(records):
    store, tasks = records
    before = tasks.find_task("correction-0")
    assert store.correct_application_order_ids(["correction-0"], "zch", "3316528560039024990", 7) == 1
    after = tasks.find_task("correction-0")
    assert after == {**before, "xianyu_order_id": "3316528560039024990", "assign_body": {"xianyu_order_id": "3316528560039024990"}}
    assert tasks.find_task("correction-1")["xianyu_order_id"] == "zch"


def test_stale_runtime_rolls_back_entire_archive_and_runtime_batch(records):
    store, tasks = records
    tasks.mutate_task("correction-1", lambda row: row.update(xianyu_order_id="already-changed"))
    with pytest.raises(ValueError):
        store.correct_application_order_ids(["correction-0", "correction-1"], "zch", "3316528560039024990", 7)
    assert tasks.find_task("correction-0")["xianyu_order_id"] == "zch"
    assert all(row["xianyu_order_id"] == "zch" for row in store.get_audit_applications())


def test_concurrent_edits_do_not_overwrite_one_another(records):
    store, tasks = records
    def edit(new_id):
        try:
            store.correct_application_order_ids(["correction-0"], "zch", new_id, 7)
            return new_id
        except ValueError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(edit, ["3316528560039024990", "3316528560039024991"]))
    winners = [value for value in results if value]
    assert len(winners) == 1
    assert tasks.find_task("correction-0")["xianyu_order_id"] == winners[0]
    assert next(row for row in store.get_audit_applications() if row["application_task_id"] == "correction-0")["xianyu_order_id"] == winners[0]
