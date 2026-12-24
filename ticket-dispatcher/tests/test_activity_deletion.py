"""活动删除的隔离、确认、运行状态保护与完整清理契约。"""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src import api, config
from src.account_repository import AccountRepository
from src.models import AttemptResult, Job
from src.public_state_repository import PublicTaskRepository
from src.store import Store
from src.ticket_catalog_repository import TicketCatalogRepository
from src.platform import xianyu


@pytest.fixture
def scenario(monkeypatch, tmp_path):
    monkeypatch.setenv("TICKET_STATE_BACKEND", "file")
    accounts_path = str(tmp_path / "accounts.yaml")
    tasks_path = str(tmp_path / "tasks.json")
    catalog_path = str(tmp_path / "catalog.json")
    monkeypatch.setattr(api, "ACCOUNTS_PATH", accounts_path)
    monkeypatch.setattr(config, "ACCOUNTS_PATH", accounts_path)
    monkeypatch.setattr(api, "PUBLIC_TASKS_PATH", tasks_path)
    monkeypatch.setattr(api, "PUBLIC_TICKET_CATALOG_PATH", catalog_path)
    monkeypatch.setattr(api, "_request_admin", lambda _request: {"id": 1, "role": "super_admin"})
    monkeypatch.setattr(api, "_record_admin_operation", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api, "_bus", None)
    monkeypatch.setattr(api, "_decorate_public_tasks", lambda tasks: deepcopy(tasks))
    store = Store(str(tmp_path / "audit.db"))
    monkeypatch.setattr(api, "_store", store)
    accounts = AccountRepository(accounts_path)
    tasks = PublicTaskRepository(tasks_path)
    catalog = TicketCatalogRepository(catalog_path)
    market = xianyu.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"t" * 32)
    monkeypatch.setattr(xianyu, "_repository", lambda: market)
    for number in [10, 20]:
        account = {"account_id": f"bili_{number}", "uid": number, "username": "账号", "program": "bhyg", "activity_project_id": number, "cookie": {"sess_data": f"cookie-{number}"}, "buyers": [{"id": number, "name": "购买人"}]}
        accounts.upsert(account)
        task = {"task_id": f"app-{number}", "project_id": number, "project_name": "同名活动", "account_id": account["account_id"], "worker_id": f"cloud-worker-{number}", "job_id": f"job-{number}", "status": "success", "order_id": f"ticket-{number}", "xianyu_order_id": f"market-{number}", "created_at": 100, "cloud": {"instance_id": f"i-{number}", "released_at": 150}}
        tasks.upsert(task)
        store.record_application(task)
        job = Job.build(job_id=task["job_id"], task_id="同名活动", worker_id=task["worker_id"], program="test", project_id=number, screen_id=1, sku_id=1, deadline=100, account=account, buyers=[], pay_money=100, count=1)
        store.record_attempt(job)
        store.record_result(AttemptResult(job_id=task["job_id"], task_id="同名活动", worker_id=task["worker_id"], success=True, order_id=task["order_id"]))
        store.record_worker_logs(task["worker_id"], task["job_id"], task["task_id"], ["日志"])
        store.record_operation("测试操作", task_id=task["task_id"], worker_id=task["worker_id"])
        catalog.create(number, "同名活动")
        with market._connect() as db:
            db.execute("INSERT INTO xianyu_order_prices (order_id,amount_cents,queried_at) VALUES (?,?,?)", (f"market-{number}", 100, 100))
        market.save_actual_report(order_id=f"market-{number}", order_owner_admin_id=1, amount_cents=100, evidence_mime="image/png", evidence_name="凭证", evidence_content=b"test-proof", note="", reporter_admin_id=1, reporter_name="测试管理员")
    yield SimpleNamespace(store=store, accounts=accounts, tasks=tasks, catalog=catalog, market=market, tmp=tmp_path)
    store.close()


def delete(scenario):
    preview = api.preview_activity_deletion(10, None)
    return api.delete_activity(10, {"confirmation_token": preview["confirmation_token"]}, None)


def test_deletes_only_target_activity_and_preserves_accounts_and_buyers(scenario):
    before = scenario.accounts.all_records()
    preview = api.preview_activity_deletion(10, None)
    assert preview["can_delete"]
    assert preview["counts"]["orders"] == 1
    assert preview["counts"]["worker_logs"] == 1
    assert delete(scenario)["status"] == "ok"
    assert [row["project_id"] for row in scenario.tasks.snapshot()] == [20]
    assert [row["project_id"] for row in scenario.catalog.snapshot()] == [20]
    assert scenario.store.get_result("job-10") is None
    assert scenario.store.get_result("job-20")["success"]
    assert scenario.store.get_worker_logs("cloud-worker-10") == []
    assert len(scenario.store.get_worker_logs("cloud-worker-20")) == 1
    after = scenario.accounts.all_records()
    assert after[0] == {**before[0], "activity_project_id": 0}
    assert after[1] == before[1]
    assert scenario.market.cached_prices(["market-10"]) == {}
    assert "market-20" in scenario.market.cached_prices(["market-20"])
    assert "market-10" not in scenario.market.latest_actual_reports(["market-10"])
    assert "market-20" in scenario.market.latest_actual_reports(["market-20"])
    with pytest.raises(HTTPException) as gone:
        api.preview_activity_deletion(10, None)
    assert gone.value.status_code == 404


def test_rejects_non_super_admin_before_reading_or_writing(scenario, monkeypatch):
    monkeypatch.setattr(api, "_request_admin", lambda _request: {"id": 2, "role": "admin"})
    for action in [lambda: api.preview_activity_deletion(10, None), lambda: api.delete_activity(10, {}, None)]:
        with pytest.raises(HTTPException) as forbidden:
            action()
        assert forbidden.value.status_code == 403
    assert len(scenario.tasks.snapshot()) == 2


def test_requires_current_confirmation_and_does_not_partially_delete(scenario):
    preview = api.preview_activity_deletion(10, None)
    task = scenario.tasks.find_task("app-10")
    task["updated_at"] = 999
    scenario.tasks.upsert(task)
    for token in ["", preview["confirmation_token"]]:
        with pytest.raises(HTTPException) as changed:
            api.delete_activity(10, {"confirmation_token": token}, None)
        assert changed.value.status_code == 409
    assert scenario.store.get_result("job-10")
    assert len(scenario.catalog.snapshot()) == 2


@pytest.mark.parametrize("status,cloud", [("running", {}), ("success", {"instance_id": "i-still-running"})])
def test_blocks_active_jobs_and_unreleased_instances(scenario, status, cloud):
    task = scenario.tasks.find_task("app-10")
    task.update(status=status, cloud=cloud)
    scenario.tasks.upsert(task)
    preview = api.preview_activity_deletion(10, None)
    assert not preview["can_delete"]
    with pytest.raises(HTTPException) as blocked:
        api.delete_activity(10, {"confirmation_token": preview["confirmation_token"]}, None)
    assert blocked.value.status_code == 409
    assert scenario.store.get_result("job-10")


def test_shared_marketplace_orders_are_preserved(scenario):
    other = scenario.tasks.find_task("app-20")
    other["xianyu_order_id"] = "market-10"
    scenario.tasks.upsert(other)
    scenario.store.record_application(other)
    delete(scenario)
    assert "market-10" in scenario.market.cached_prices(["market-10"])


def test_cpp_reference_protects_shared_marketplace_records(scenario, monkeypatch):
    from src.cpp_business import router
    monkeypatch.setattr(router.repository, "marketplace_order_ids", lambda: {"market-10"})
    delete(scenario)
    assert "market-10" in scenario.market.cached_prices(["market-10"])
    assert "market-10" in scenario.market.latest_actual_reports(["market-10"])


def test_shared_worker_keeps_unscoped_logs_and_other_activity(scenario):
    other = scenario.tasks.find_task("app-20")
    other["worker_id"] = "cloud-worker-10"
    scenario.tasks.upsert(other)
    scenario.store.record_application(other)
    scenario.store.conn.execute("UPDATE attempts SET worker_id='cloud-worker-10' WHERE project_id=20")
    scenario.store.record_worker_logs("cloud-worker-10", "", "", ["共享日志"])
    delete(scenario)
    assert [row["line"] for row in scenario.store.get_worker_logs("cloud-worker-10")] == ["共享日志"]
    assert scenario.store.get_result("job-20")


def test_sql_failure_rolls_back_history_before_other_storage_changes(scenario, monkeypatch):
    from src import activity_deletion

    def failed_purge(store, scope):
        store.conn.execute("DELETE FROM results WHERE job_id='job-10'")
        raise RuntimeError("模拟写入失败")

    monkeypatch.setattr(activity_deletion, "purge_records", failed_purge)
    with pytest.raises(RuntimeError):
        delete(scenario)
    assert scenario.store.get_result("job-10")
    assert scenario.tasks.find_task("app-10")
    assert len(scenario.catalog.snapshot()) == 2


def test_postgres_rechecks_locked_task_before_deleting(scenario):
    from src.activity_deletion import ActivityChanged
    from src.postgres_store import PostgresStore
    scope = scenario.store.activity_deletion_scope(10, scenario.tasks.snapshot())
    changed = {**scope["public_tasks"][0], "status": "running"}
    statements = []

    class Connection:
        def execute(self, sql, params):
            statements.append(sql)
            assert sql.startswith("SELECT")
            return SimpleNamespace(fetchone=lambda: (changed,))

    with pytest.raises(ActivityChanged):
        PostgresStore._delete_activity_runtime(SimpleNamespace(conn=Connection()), scope)
    assert len(statements) == 1
    assert "FOR UPDATE" in statements[0]
