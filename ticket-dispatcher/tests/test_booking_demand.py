"""同一需求可跨账号识别，但不能仅按姓名、账号内购买人 ID 或部分购买人合并。"""
from src.booking_demand import booking_demand_key


def task(**overrides):
    return {
        "owner_admin_id": 7, "project_id": 100, "screen_id": 200, "sku_id": 300,
        "deadline": 1800000000, "count": 2, "account_id": "account-a",
        "buyer_snapshot": [
            {"id": 1, "name": "测试甲", "personal_id": "TEST-00001"},
            {"id": 2, "name": "测试乙", "personal_id": "TEST-00002"},
        ],
        **overrides,
    }


def test_same_people_and_target_group_across_accounts_and_buyer_order():
    first = task()
    second = task(account_id="account-b", xianyu_order_id="another-order", program="biliticket")
    second["buyer_snapshot"] = [{**buyer, "id": buyer["id"] + 50} for buyer in reversed(second["buyer_snapshot"])]
    assert booking_demand_key(first) == booking_demand_key(second)
    assert booking_demand_key(first).startswith("demand:v1:")
    assert "TEST-00001" not in booking_demand_key(first)


def test_different_target_sale_batch_owner_quantity_or_buyers_are_separate():
    first = task()
    for changes in [{"project_id": 101}, {"screen_id": 201}, {"sku_id": 301}, {"deadline": 1800000060}, {"owner_admin_id": 8}, {"count": 1}]:
        assert booking_demand_key(first) != booking_demand_key(task(**changes))
    different = task()
    different["buyer_snapshot"][1]["personal_id"] = "TEST-00003"
    assert booking_demand_key(first) != booking_demand_key(different)


def test_incomplete_or_masked_id_never_merges_by_same_name():
    for people in [[{"name": "同名"}], [{"name": "同名", "personal_id": "1234****1234"}], []]:
        assert booking_demand_key(task(count=1, buyer_snapshot=people)) == ""


def test_cpp_and_bili_do_not_share_demand_identity():
    item = task(event_id="event-1", session_name="2026-11-27", ticket_name="普通票", sale_time="2026-11-18 18:00:00")
    assert booking_demand_key(item, business="cpp")
    assert booking_demand_key(item, business="cpp") != booking_demand_key(item)


def test_application_demand_identity_survives_released_and_missing_snapshot(tmp_path):
    from src.store import Store

    store = Store(str(tmp_path / "audit.db"))
    original = task(task_id="task-a", created_at=1800000000, status="running")
    assert store.record_applications([original]) == [True]
    saved = store.get_audit_applications()[0]
    assert saved["demand_key"] == booking_demand_key(original)
    assert store.record_applications([{**original, "status": "terminated", "buyer_snapshot": []}]) == [True]
    assert store.get_audit_applications()[0]["demand_key"] == saved["demand_key"]
    assert store.record_applications([{**original, "sku_id": 999, "buyer_snapshot": []}]) == [True]
    assert store.get_audit_applications()[0]["demand_key"] == ""
    store.close()


def test_attempt_demand_identity_is_saved_from_original_job_snapshot(tmp_path):
    from src.store import Store
    from src.models import Job

    original = task()
    store = Store(str(tmp_path / "attempt.db"))
    job = Job.build(job_id="job-a", worker_id="worker-a", program="test", project_id=100,
                    screen_id=200, sku_id=300, count=2, pay_money=10000, deadline=1800000000,
                    account={"account_id": "account-a", "owner_admin_id": 7}, buyers=original["buyer_snapshot"])
    assert store.record_attempt(job) is True
    assert store.get_audit_attempts()[0]["demand_key"] == booking_demand_key(original)
    store.close()


def test_cpp_demand_is_shared_across_accounts_persisted_and_backfilled(tmp_path):
    from src.cpp_business.repository import CppRepository

    repo = CppRepository(str(tmp_path / "cpp.db"))
    body = {"event_id": "event-1", "event_name": "测试活动", "session_name": "11-27", "ticket_name": "普通票", "quantity": 1, "sale_time": "2026-11-18 18:00:00"}
    tasks = []
    for index in range(2):
        account = repo.upsert_account(7, f"1380000000{index}", "test")
        repo.set_account_buyers(account["account_id"], [{"id": f"buyer-{index}", "name": "测试购买人", "personal_id": "TEST-00001"}])
        tasks.append(repo.create_task(account, {**body, "buyers": ["测试购买人"], "buyer_ids": [f"buyer-{index}"]}))
    assert tasks[0]["demand_key"]
    assert tasks[0]["demand_key"] == tasks[1]["demand_key"]
    with repo.connect() as db:
        db.execute("UPDATE cpp_tasks SET demand_key='' WHERE task_id=?", (tasks[1]["task_id"],))
    assert repo.backfill_demand_keys() == 1
    assert repo.task(tasks[1]["task_id"])["demand_key"] == tasks[0]["demand_key"]
    repo.remove_task(tasks[0]["task_id"])
    archived = next(task for task in repo.audit_tasks(None) if task.get("audit_archived"))
    assert archived["demand_key"] == tasks[0]["demand_key"]
