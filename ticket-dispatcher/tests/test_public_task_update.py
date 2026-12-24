import asyncio
import inspect
import time
import yaml
import pytest
import threading
from fastapi import HTTPException
from types import SimpleNamespace

from src import api as api_mod
from src import cloud as cloud_mod
from src.json_store import load_json_file, save_json_file
from src.models import AttemptResult, Buyer, ControlSignal, Job
from src.store import Store


@pytest.fixture(autouse=True)
def allow_public_authorization(monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "_public_authorization",
        lambda _body, request=None: {"id": api_mod._legacy_owner_id(), "username": "owner"},
    )


def test_public_query_matches_only_bilibili_account_phone(monkeypatch):
    monkeypatch.setattr(
        api_mod,
        "_public_authorization",
        lambda _body: (_ for _ in ()).throw(AssertionError("查询不应校验授权码")),
    )
    owner_id = api_mod._legacy_owner_id()
    task = {
        "task_id": "utask-bound-phone",
        "account_id": "bili_103",
        "owner_admin_id": owner_id + 100,
        "status": "queued",
        "contact_tel": "18800000000",
        "prefill_phone": "17300000000",
        "buyer_snapshot": [{"id": 1, "name": "购票人", "tel": "17300000000"}],
        "available_buyers": [],
    }
    account = SimpleNamespace(
        account_id="bili_103",
        phone="15996816328",
        owner_admin_id=owner_id,
    )
    monkeypatch.setattr(api_mod, "_public_task_snapshot", lambda: [task])
    monkeypatch.setattr(
        "src.config.load_account",
        lambda account_id: account if account_id == "bili_103" else None,
    )

    matched = api_mod.public_query_task({
        "phone": "15996816328",
    })
    buyer_phone = api_mod.public_query_task({
        "phone": "17300000000",
    })
    contact_phone = api_mod.public_query_task({
        "phone": "18800000000",
    })

    assert [item["task_id"] for item in matched["tasks"]] == [
        "utask-bound-phone"
    ]
    assert buyer_phone == {"tasks": []}
    assert contact_phone == {"tasks": []}


def test_public_query_filters_before_decorating_task_cards(monkeypatch):
    account = SimpleNamespace(
        account_id="bili_103",
        phone="15996816328",
        owner_admin_id=1,
        buyers=[],
    )
    tasks = [
        {
            "task_id": "matching",
            "account_id": "bili_103",
            "status": "queued",
            "updated_at": 2,
        },
        {
            "task_id": "unrelated",
            "account_id": "bili_999",
            "status": "queued",
            "updated_at": 1,
        },
    ]
    decorated_inputs = []

    def decorate(items):
        decorated_inputs.append([item["task_id"] for item in items])
        return items

    monkeypatch.setattr(api_mod, "_public_task_snapshot", lambda: tasks)
    monkeypatch.setattr(api_mod, "_decorate_public_tasks", decorate)
    monkeypatch.setattr(
        "src.config.load_account",
        lambda account_id: account if account_id == "bili_103" else None,
    )

    result = api_mod.public_query_task({"phone": "15996816328"})

    assert decorated_inputs == [["matching"]]
    assert [item["task_id"] for item in result["tasks"]] == ["matching"]


def test_masked_phone_does_not_expose_other_accounts_tasks(tmp_path, monkeypatch):
    tasks_path = tmp_path / "tasks.json"
    first = {"task_id": "first", "account_id": "bili_103", "status": "pending_review", "query_phone": "159*****328"}
    second = {**first, "task_id": "second", "account_id": "bili_104"}
    ended = {**first, "task_id": "ended", "status": "success"}
    save_json_file(str(tasks_path), [first, second, ended])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_public_session", lambda _: {"account_id": "bili_103"})
    monkeypatch.setattr(api_mod, "_decorate_public_tasks", lambda tasks: tasks)

    assert api_mod.public_query_task({"phone": "15996816328"}) == {"tasks": []}
    assert [task["task_id"] for task in api_mod.public_query_task({"token": "test-login"})["tasks"]] == ["first"]


def test_masked_phone_update_requires_login_to_the_owning_account(monkeypatch):
    owner = api_mod._legacy_owner_id()
    target = {"task_id": "target", "account_id": "bili_103", "status": "pending_review",
              "query_phone": "159*****328", "owner_admin_id": owner}
    monkeypatch.setattr(api_mod, "_find_public_task", lambda _: target)
    monkeypatch.setattr(api_mod, "_public_task_account_owner_id", lambda _: owner)
    monkeypatch.setattr(api_mod, "_public_session", lambda _: {"account_id": "bili_104"})
    with pytest.raises(HTTPException) as anonymous:
        api_mod.public_update_task({"phone": "15996816328", "task_id": "target"})
    assert anonymous.value.status_code == 403
    with pytest.raises(HTTPException) as other_account:
        api_mod.public_update_task({"token": "test-login", "task_id": "target"})
    assert other_account.value.status_code == 404


def _ticket_meta(id_bind=0):
    return {
        "project_name": "测试活动",
        "venue_text": "上海 · 测试场馆",
        "id_bind": id_bind,
        "screen_name": "8月5日 16:00",
        "sku_desc": "看台票",
        "sale_start": "2026-08-02 10:00:00",
        "price": 13800,
        "pay_money": 13800,
        "unit_price": 13800,
        "count": 1,
        "max_per_order": 4,
        "sale_date": "2026-08-05",
        "ticket_status": "售卖中",
        "hot_project": False,
        "buyer_info": "",
    }


def test_public_submit_saves_bilibili_account_phone_for_query(monkeypatch):
    saved = []
    monkeypatch.setattr(api_mod, "_public_session", lambda _token: {
        "account_id": "bili_103",
        "uid": 103,
        "username": "用户",
        "phone": "159*****328",
        "owner_admin_id": 7,
    })
    monkeypatch.setattr(
        api_mod,
        "_validate_public_ticket_payload",
        lambda *_args, **_kwargs: _ticket_meta(id_bind=1),
    )
    monkeypatch.setattr(api_mod, "_public_task_buyers_snapshot", lambda *_args: [])
    monkeypatch.setattr(api_mod, "_find_active_public_task", lambda _signature: None)
    monkeypatch.setattr(api_mod, "_upsert_public_task", lambda task: saved.append(task))
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr("src.config.load_bhyg_settings", lambda: {
        "order_interval": 0.3,
        "after_sale_begin_delay": 0.0,
        "debug": False,
    })

    api_mod.public_submit_task({
        "token": "session",
        "project_id": 1,
        "screen_id": 2,
        "sku_id": 3,
        "id_bind": 0,
        "contact_name": "联系人",
        "contact_tel": "18800000000",
        "count": 1,
        "xianyu_order_id": "XY-1",
    })

    assert saved[0]["account_phone"] == "159*****328"
    assert saved[0]["query_phone"] == "159*****328"
    assert saved[0]["program"] == "biliticket"
    assert saved[0]["assign_body"]["program"] == "biliticket"


def test_bilibili_resubmit_same_config_only_updates_xianyu_order(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    body = {
        "token": "session",
        "project_id": 1,
        "screen_id": 2,
        "sku_id": 3,
        "id_bind": 1,
        "buyer_ids": [7],
        "xianyu_order_id": "XY-NEW",
    }
    ticket_meta = _ticket_meta(id_bind=1)
    signature = api_mod._public_task_signature(
        "bili_103",
        {**body, "id_bind": 1, "count": 1, "sale_date": ticket_meta["sale_date"]},
        1,
        2,
        3,
    )
    save_json_file(tasks_path, [{
        "task_id": "utask-existing",
        "account_id": "bili_103",
        "owner_admin_id": 7,
        "signature": signature,
        "status": "pending_review",
        "worker_id": "",
        "xianyu_order_id": "XY-OLD",
        "created_at": 1,
        "updated_at": 1,
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod, "_public_session", lambda _token: {
        "account_id": "bili_103", "owner_admin_id": 7,
    })
    monkeypatch.setattr(api_mod, "_validate_public_ticket_payload", lambda *_args: ticket_meta)
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *_args, **_kwargs: None)

    result = api_mod.public_submit_task(body)
    tasks = api_mod._public_task_snapshot()

    assert result["updated"] is True
    assert result["duplicate"] is True
    assert result["message"] == "已更新上一个抢票申请的闲鱼订单号"
    assert len(tasks) == 1
    assert tasks[0]["task_id"] == "utask-existing"
    assert tasks[0]["xianyu_order_id"] == "XY-NEW"
    assert tasks[0]["status"] == "pending_review"


def test_admin_manual_task_follows_account_owner_and_phone(monkeypatch):
    saved = []
    account = SimpleNamespace(
        account_id="bili_103",
        uid=103,
        username="用户",
        phone="159*****328",
        owner_admin_id=7,
        cookie={"sess_data": "session"},
        buyers=[],
    )
    monkeypatch.setattr("src.config.load_accounts", lambda: {"bili_103": account})
    monkeypatch.setattr("src.config.load_bhyg_settings", lambda: {
        "order_interval": 0.3,
        "after_sale_begin_delay": 0.0,
        "debug": False,
    })
    monkeypatch.setattr(
        api_mod,
        "_validate_public_ticket_payload",
        lambda *_args, **_kwargs: _ticket_meta(),
    )
    monkeypatch.setattr(api_mod, "_find_active_public_task", lambda _signature: None)
    monkeypatch.setattr(api_mod, "_upsert_public_task", lambda task: saved.append(task))
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(api_mod, "_bus", None)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 1,
        "username": "super",
        "role": "super_admin",
    }))

    api_mod.admin_create_public_task({
        "account_id": "bili_103",
        "project_id": 1,
        "screen_id": 2,
        "sku_id": 3,
        "id_bind": 0,
        "contact_name": "联系人",
        "contact_tel": "18800000000",
        "count": 1,
        "xianyu_order_id": "XY-2",
    }, request)

    assert saved[0]["owner_admin_id"] == 7
    assert saved[0]["account_phone"] == "159*****328"
    assert saved[0]["query_phone"] == "159*****328"
    assert saved[0]["program"] == "bhyg"
    assert saved[0]["assign_body"]["program"] == "bhyg"


def test_cloud_create_uses_stable_idempotency_token():
    config = cloud_mod.AliyunConfig(
        access_key_id="test-key",
        access_key_secret="test-secret",
        image_id="ubuntu-test",
        repo_url="https://example.invalid/repo.git",
        redis_host="127.0.0.1",
    )
    client = cloud_mod.AliyunEcsClient(config=config)
    requests = []

    def request(action, params):
        requests.append((action, params))
        return {"InstanceIdSets": {"InstanceIdSet": ["i-stable"]}}

    client.request = request
    client.run_worker_instance(
        task_id="task-stable",
        worker_id="worker-stable",
    )
    client.run_worker_instance(
        task_id="task-stable",
        worker_id="worker-stable",
    )

    assert [action for action, _params in requests] == [
        "RunInstances",
        "RunInstances",
    ]
    assert requests[0][1]["ClientToken"] == requests[1][1]["ClientToken"]
    assert len(requests[0][1]["ClientToken"]) == 64
    assert requests[0][1]["InstanceChargeType"] == "PostPaid"
    assert requests[0][1]["SpotStrategy"] == "NoSpot"
    assert "SpotDuration" not in requests[0][1]


def test_cloud_create_uses_configured_spot_strategy():
    config = cloud_mod.AliyunConfig(
        access_key_id="test-key",
        access_key_secret="test-secret",
        image_id="ubuntu-test",
        repo_url="https://example.invalid/repo.git",
        redis_host="127.0.0.1",
        spot_strategy="SpotAsPriceGo",
        spot_duration=1,
    )
    client = cloud_mod.AliyunEcsClient(config=config)
    requests = []
    client.request = lambda action, params: requests.append((action, params)) or {
        "InstanceIdSets": {"InstanceIdSet": ["i-spot"]}
    }

    client.run_worker_instance(task_id="task-spot", worker_id="worker-spot")

    assert requests[0][1]["SpotStrategy"] == "SpotAsPriceGo"
    assert requests[0][1]["SpotDuration"] == 1


def test_cloud_batch_delete_uses_one_idempotent_request():
    config = cloud_mod.AliyunConfig(
        access_key_id="test-key",
        access_key_secret="test-secret",
        region_id="cn-shanghai",
    )
    client = cloud_mod.AliyunEcsClient(config=config)
    requests = []
    client.request = lambda action, params: requests.append((action, params)) or {
        "RequestId": "delete-batch",
    }

    client.delete_instances(["i-2", "i-1", "i-2"], force=True)
    client.delete_instances(["i-2", "i-1"], force=True)

    assert [action for action, _params in requests] == [
        "DeleteInstances",
        "DeleteInstances",
    ]
    first = requests[0][1]
    second = requests[1][1]
    assert first["RegionId"] == "cn-shanghai"
    assert first["Force"] == "true"
    assert first["InstanceId.1"] == "i-2"
    assert first["InstanceId.2"] == "i-1"
    assert "InstanceId.3" not in first
    assert first["ClientToken"] == second["ClientToken"]
    assert len(first["ClientToken"]) == 64


def test_failed_provision_retry_reuses_worker_identity(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    worker_id = "cloud-worker-retry-stable"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-retry-stable",
        "status": "provision_failed",
        "program": "bhyg",
        "worker_id": worker_id,
        "job_id": "",
        "cloud": {
            "program": "bhyg",
            "provision_error": "中心进程中断",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(
        api_mod,
        "_reload_worker_configs",
        lambda: None,
    )
    monkeypatch.setattr(
        "src.config.delete_worker_decl",
        lambda _worker_id: True,
    )
    monkeypatch.setattr(
        api_mod,
        "_schedule_public_task_dispatch",
        lambda *a, **k: None,
    )
    used_workers = []

    class FakeAliyun:
        def __init__(self):
            self.config = SimpleNamespace(worker_boot_timeout=360)

        def run_worker_instance(self, *, task_id, worker_id, program="bhyg"):
            used_workers.append(worker_id)
            return {"instance_id": "i-recovered"}

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeAliyun)
    monkeypatch.setattr(
        "src.cloud.delete_redis_firewall_for_ip",
        lambda _ip: {},
    )

    target = api_mod._find_public_task("utask-retry-stable")
    api_mod._replace_public_task_cloud_server(target)

    assert used_workers == [worker_id]
    assert api_mod._public_task_snapshot()[0]["worker_id"] == worker_id


def test_save_account_record_merges_same_uid(tmp_path, monkeypatch):
    path = tmp_path / "accounts.yaml"
    path.write_text("accounts: []\n", encoding="utf-8")
    monkeypatch.setattr(api_mod, "ACCOUNTS_PATH", str(path))

    api_mod._save_account_record({
        "account_id": "public_bili_103",
        "program": "bhyg",
        "uid": 103,
        "username": "public",
        "cookie": {"sess_data": "a"},
        "buyers": [],
    })
    api_mod._save_account_record({
        "account_id": "bili_103",
        "program": "bhyg",
        "uid": 103,
        "username": "admin",
        "cookie": {"sess_data": "b"},
        "buyers": [{"id": 1, "name": "甲"}],
    })

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    accounts = data["accounts"]
    assert len(accounts) == 1
    assert accounts[0]["account_id"] == "bili_103"
    assert accounts[0]["username"] == "admin"
    assert accounts[0]["cookie"]["sess_data"] == "b"


def test_delete_public_task_requires_terminal_and_released_cloud(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)

    save_json_file(str(tasks_path), [{
        "task_id": "utask-active",
        "status": "running",
        "worker_id": "worker-active",
    }])
    with pytest.raises(HTTPException) as active_error:
        api_mod.admin_delete_public_task("utask-active")
    assert active_error.value.status_code == 409

    save_json_file(str(tasks_path), [{
        "task_id": "utask-cloud",
        "status": "success",
        "worker_id": "worker-cloud",
        "cloud": {"instance_id": "i-still-present"},
    }])
    with pytest.raises(HTTPException) as cloud_error:
        api_mod.admin_delete_public_task("utask-cloud")
    assert cloud_error.value.status_code == 409
    assert "尚未释放" in cloud_error.value.detail


def test_delete_terminal_public_task_after_cloud_release(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-complete",
        "status": "success",
        "worker_id": "worker-complete",
        "cloud": {"instance_id": "i-released", "released_at": 123},
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    deleted_workers = []
    monkeypatch.setattr(api_mod, "delete_worker", lambda worker_id: deleted_workers.append(worker_id))

    response = api_mod.admin_delete_public_task("utask-complete")

    assert response["status"] == "ok"
    assert deleted_workers == ["worker-complete"]
    assert api_mod._public_task_snapshot() == []


def test_admin_audit_result_survives_instance_record_deletion(tmp_path, monkeypatch):
    """删除实例卡片只应清理实例记录，不能抹掉该管理员的历史审计可见性。"""
    tasks_path = tmp_path / "public_tasks.json"
    db_path = tmp_path / "audit-survives-delete.db"
    task = {
        "task_id": "utask-audit-owner",
        "label": "管理员七的活动",
        "job_id": "job-audit-owner",
        "status": "success",
        "worker_id": "worker-audit-owner",
        "owner_admin_id": 7,
        "cloud": {"instance_id": "i-released", "released_at": 123},
    }
    save_json_file(str(tasks_path), [task])

    store = Store(db_path=str(db_path))
    job = Job.build(
        job_id=task["job_id"],
        task_id=task["label"],
        worker_id=task["worker_id"],
        program="biliticket",
        project_id=1,
        screen_id=2,
        sku_id=3,
        count=1,
        pay_money=100,
        deadline=9999,
        account={
            "account_id": "account-owner-7",
            "uid": 7,
            "username": "管理员七的账号",
            "cookie": {},
            "owner_admin_id": 7,
        },
        buyers=[Buyer(id=1, name="购买人")],
    )
    store.record_attempt(job)
    store.mark_attempt_started(task["job_id"], started_at=100)
    store.record_result(AttemptResult(
        job_id=task["job_id"],
        task_id=task["label"],
        worker_id=task["worker_id"],
        success=True,
        order_id="ORDER-7",
        reason="ok",
        ts=200,
    ))

    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", store)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod, "delete_worker", lambda _worker_id: None)
    owner_lookup = {1: "root", 7: "admin-7", 8: "admin-8"}
    monkeypatch.setattr(
        api_mod._admin_auth,
        "owner_name",
        lambda owner_id: owner_lookup.get(owner_id, "未知"),
    )
    monkeypatch.setattr(
        api_mod._admin_auth,
        "owner_names",
        lambda owner_ids: {
            owner_id: owner_lookup.get(owner_id, "未知")
            for owner_id in owner_ids
        },
    )
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "username": "admin-7",
        "role": "admin",
    }))

    assert [row["job_id"] for row in api_mod.history_results(request)] == [task["job_id"]]
    api_mod.admin_delete_public_task(task["task_id"], request)
    assert [row["job_id"] for row in store.get_recent_audit_results(10)] == [task["job_id"]]
    super_request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 1,
        "username": "root",
        "role": "super_admin",
    }))
    super_rows = api_mod.history_results(super_request)
    assert [row["job_id"] for row in super_rows] == [task["job_id"]]
    assert super_rows[0]["owner_admin_id"] == 7
    assert super_rows[0]["owner_admin_name"] == "admin-7"
    assert [row["job_id"] for row in api_mod.history_results(request)] == [task["job_id"]]
    other_request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 8,
        "username": "admin-8",
        "role": "admin",
    }))
    assert api_mod.history_results(other_request) == []
    assert [row["action"] for row in api_mod.history_operations(request)] == [
        "public_task_deleted"
    ]
    assert api_mod.history_operations(other_request) == []
    super_operations = api_mod.history_operations(super_request)
    assert super_operations[0]["owner_admin_id"] == 7
    assert super_operations[0]["owner_admin_name"] == "admin-7"
    assert api_mod.get_metrics(request)["total_orders"] == 1
    assert api_mod.get_metrics(other_request)["total_orders"] == 0
    assert api_mod.get_metrics(super_request)["total_orders"] == 1
    store.close()


def test_delete_queued_public_task_after_success_result_and_cloud_release(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-success-still-queued",
        "job_id": "job-success",
        "status": "queued",
        "worker_id": "worker-success",
        "cloud": {
            "instance_id": "i-released",
            "released_at": 123,
            "release_reason": "job_success",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(
        api_mod,
        "_store",
        SimpleNamespace(
            get_recent_results=lambda _limit: [{
                "job_id": "job-success",
                "success": True,
                "order_id": "order-success",
                "reason": "ok",
            }],
            record_operation=lambda *args, **kwargs: None,
        ),
    )
    deleted_workers = []
    monkeypatch.setattr(api_mod, "delete_worker", lambda worker_id: deleted_workers.append(worker_id))

    response = api_mod.admin_delete_public_task("utask-success-still-queued")

    assert response["status"] == "ok"
    assert deleted_workers == ["worker-success"]
    assert api_mod._public_task_snapshot() == []


def test_delete_queued_public_task_without_success_stays_blocked(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-queued",
        "job_id": "job-queued",
        "status": "queued",
        "worker_id": "worker-queued",
        "cloud": {"instance_id": "i-released", "released_at": 123},
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)

    with pytest.raises(HTTPException) as exc:
        api_mod.admin_delete_public_task("utask-queued")

    assert exc.value.status_code == 409
    assert api_mod._public_task_snapshot()[0]["task_id"] == "utask-queued"


def test_zero_static_limit_defaults_to_one_ticket():
    assert api_mod._ticket_max_per_order({"static_limit": {"num": 0}}) == 1


def test_limit_toast_blocks_unqualified_ticket():
    item = {"sale_flag": {"number": 1}, "limit_buy_toast": "当前票种无法购买，仅限等级在lv5及以上的用户购买"}

    assert api_mod._ticket_selectable(item) is False
    assert "lv5" in api_mod._ticket_limit_reason(item)


def test_sold_out_ticket_passes_submission_validation_for_return_stock(monkeypatch):
    monkeypatch.setattr(api_mod, "_public_cookie_header", lambda *args, **kwargs: "")
    monkeypatch.setattr(api_mod, "_public_project_raw", lambda *args, **kwargs: {
        "code": 0,
        "data": {
            "name": "回流票活动",
            "id_bind": 1,
            "screen_list": [{
                "id": 10,
                "name": "晚场",
                "sale_flag": {"number": 4},
                "ticket_list": [{
                    "id": 100,
                    "desc": "单人预售票",
                    "price": 12800,
                    "sale_flag": {"number": 8},
                    "static_limit": {"num": 1},
                }],
            }],
        },
    })

    meta = api_mod._validate_public_ticket_payload(
        {"buyer_ids": [1], "count": 1},
        project_id=1004021,
        screen_id=10,
        sku_id=100,
    )

    assert meta["ticket_status"] == "暂时售罄"
    assert meta["count"] == 1


def test_public_event_info_uses_logged_in_cookie(monkeypatch):
    calls = {}

    monkeypatch.setattr(api_mod, "_public_cookie_header", lambda body: "SESSDATA=session-value")

    def fake_project_raw(project_id, sale_date="", cookie_header=""):
        calls["project_id"] = project_id
        calls["sale_date"] = sale_date
        calls["cookie_header"] = cookie_header
        return {
            "code": 0,
            "data": {
                "name": "测试活动",
                "project_type": 1,
                "id_bind": 2,
                "screen_list": [{
                    "id": 10,
                    "name": "测试场次",
                    "sale_flag": {"number": 1},
                    "ticket_list": [{
                        "id": 100,
                        "desc": "测试票档",
                        "price": 12800,
                        "sale_flag": {"number": 1},
                        "static_limit": {"num": 2},
                    }],
                }],
            },
        }

    monkeypatch.setattr(api_mod, "_public_project_raw", fake_project_raw)

    resp = api_mod.public_event_info({"project_id": 1004021, "token": "public-token"})

    assert calls == {
        "project_id": 1004021,
        "sale_date": "",
        "cookie_header": "SESSDATA=session-value",
    }
    assert resp["screens"][0]["skus"][0]["max_per_order"] == 2


def test_public_event_info_uses_task_account_after_phone_match(monkeypatch):
    monkeypatch.setattr(api_mod, "_public_cookie_header", lambda body: "")
    monkeypatch.setattr(api_mod, "_public_task_snapshot", lambda: [{
        "task_id": "utask-lookup",
        "account_id": "bili_42",
        "account_phone": "13800000000",
        "prefill_phone": "13800000000",
    }])
    monkeypatch.setattr(
        api_mod,
        "_account_cookie_header",
        lambda account_id, required=False: (
            "SESSDATA=lookup-session"
            if account_id == "bili_42" and required
            else ""
        ),
    )
    captured = {}

    def fake_project_raw(project_id, sale_date="", cookie_header=""):
        captured["cookie_header"] = cookie_header
        return {
            "code": 0,
            "data": {
                "name": "实名活动",
                "project_type": 1,
                "screen_list": [],
            },
        }

    monkeypatch.setattr(api_mod, "_public_project_raw", fake_project_raw)

    api_mod.public_event_info({
        "project_id": 1004021,
        "lookup_task_id": "utask-lookup",
        "lookup_phone": "13800000000",
    })

    assert captured["cookie_header"] == "SESSDATA=lookup-session"


def test_public_event_info_rejects_mismatched_lookup_phone(monkeypatch):
    monkeypatch.setattr(api_mod, "_public_cookie_header", lambda body: "")
    monkeypatch.setattr(api_mod, "_public_task_snapshot", lambda: [{
        "task_id": "utask-lookup",
        "account_id": "bili_42",
        "account_phone": "13800000000",
        "prefill_phone": "13800000000",
    }])

    with pytest.raises(HTTPException) as exc:
        api_mod.public_event_info({
            "project_id": 1004021,
            "lookup_task_id": "utask-lookup",
            "lookup_phone": "13900000000",
        })

    assert exc.value.status_code == 403


def test_released_task_is_decorated_terminal_despite_stale_pause_result(
    monkeypatch,
):
    class FakeStore:
        @staticmethod
        def get_recent_results(_limit):
            return [{
                "job_id": "job-released",
                "success": 0,
                "reason": "manual_pause",
            }]

    monkeypatch.setattr(api_mod, "_store", FakeStore())
    monkeypatch.setattr(api_mod, "_bus", None)

    task = api_mod._decorate_public_tasks([{
        "task_id": "utask-released",
        "job_id": "job-released",
        "status": "stopped",
        "reason": "manual_pause",
        "terminated_at": 100.0,
        "cloud": {
            "released_at": 101.0,
            "release_reason": "manual",
        },
    }])[0]

    assert task["status"] == "terminated"
    assert task["reason"] == "manual_cloud_release"


def test_normalize_released_public_tasks_repairs_active_status(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [
        {
            "task_id": "released-task",
            "job_id": "job-released",
            "status": "stopped",
            "reason": "manual_pause",
            "cloud": {
                "released_at": 123.0,
                "release_reason": "manual",
            },
        },
        {
            "task_id": "running-task",
            "job_id": "job-running",
            "status": "running",
            "cloud": {},
        },
    ])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))

    changed = api_mod._normalize_released_public_tasks(now=456.0)

    persisted = load_json_file(str(tasks_path), [])
    assert changed == 1
    assert persisted[0]["status"] == "terminated"
    assert persisted[0]["reason"] == "manual_cloud_release"
    assert persisted[0]["terminated_at"] == 123.0
    assert persisted[0]["updated_at"] == 456.0
    assert persisted[1]["status"] == "running"


def test_decorate_keeps_active_task_when_worker_heartbeat_temporarily_missing(monkeypatch):
    class FakeBus:
        def list_workers(self):
            return {}

    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr(api_mod, "_store", None)

    decorated = api_mod._decorate_public_tasks([{
        "task_id": "utask-1",
        "job_id": "job-1",
        "worker_id": "public-worker-1",
        "status": "running",
    }])

    assert decorated[0]["status"] == "running"
    assert decorated[0]["worker_missing"] is True


def test_decorate_pause_intent_wins_over_old_busy_heartbeat(monkeypatch):
    class FakeBus:
        def list_workers(self):
            return {
                "public-worker-1": {
                    "worker_id": "public-worker-1",
                    "status": "busy",
                    "paused": False,
                    "current_job_id": "job-1",
                },
            }

    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr(api_mod, "_store", None)

    decorated = api_mod._decorate_public_tasks([{
        "task_id": "utask-1",
        "job_id": "job-1",
        "worker_id": "public-worker-1",
        "status": "stopped",
    }])

    assert decorated[0]["status"] == "stopped"
    assert decorated[0]["worker"]["status"] == "busy"


def test_expired_worker_heartbeat_is_always_offline(monkeypatch):
    class FakeBus:
        def list_workers(self):
            return {
                "cloud-worker-1": {
                    "worker_id": "cloud-worker-1",
                    "status": "busy",
                    "busy_slots": 1,
                    "current_job_id": "job-old",
                    "current": {"label": "旧任务"},
                    "ts": 100.0,
                },
            }

    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr(api_mod, "_worker_configs", {})
    monkeypatch.setattr(api_mod, "_deleted_workers", set())
    # 云 Worker 只有关联活动申请才会出现在列表中，先补齐任务再检查心跳过期。
    monkeypatch.setattr(api_mod, "_public_task_snapshot", lambda: [{
        "task_id": "heartbeat-task",
        "worker_id": "cloud-worker-1",
        "status": "running",
        "owner_admin_id": 7,
    }])
    monkeypatch.setattr(api_mod.time, "time", lambda: 1000.0)

    worker = api_mod.list_workers()["cloud-worker-1"]

    assert worker["status"] == "offline"
    assert worker["heartbeat_status"] == "busy"
    assert worker["busy_slots"] == 0
    assert worker["current_job_id"] is None


def test_bulk_release_saves_requests_before_scheduling_and_skips_duplicates(tmp_path, monkeypatch):
    path = tmp_path / "public_tasks.json"
    save_json_file(str(path), [
        {"task_id": "t1", "status": "queued", "cloud": {"instance_id": "i-1"}},
        {"task_id": "t2", "status": "queued", "cloud": {"instance_id": "i-2"}},
        {"task_id": "done", "cloud": {"instance_id": "i-3", "released_at": 1}},
        {"task_id": "pending", "cloud": {"instance_id": "i-4", "release_requested_at": 1}},
    ])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(path))
    monkeypatch.setattr(api_mod, "_bus", None)

    def no_cloud_call(*args, **kwargs):
        pytest.fail("提交批次不应等待云接口")

    monkeypatch.setattr(api_mod, "_request_public_task_cloud_release", no_cloud_call)
    monkeypatch.setattr(api_mod, "_schedule_cloud_instances_release_batch", no_cloud_call)

    result = api_mod.admin_release_all_public_task_clouds(body={"task_ids": ["t1", "done", "pending"]})
    assert result["requested"] == 2
    assert result["queued"] == 1
    assert result["already_pending"] == 1
    again = api_mod.admin_release_all_public_task_clouds(body={"task_ids": ["t1"]})
    assert (again["queued"], again["already_pending"]) == (0, 1)

    tasks = {task["task_id"]: task for task in api_mod._public_task_snapshot()}
    assert tasks["t1"]["cloud"]["release_state"] == "queued"
    assert tasks["t1"]["cloud"]["release_requested_at"] > 0
    assert "release_requested_at" not in tasks["t2"]["cloud"]


def test_batch_release_falls_back_to_per_instance_retry(monkeypatch):
    api_mod._cloud_release_instances.difference_update({"i-1", "i-2"})
    retried = []

    class FakeAliyun:
        def delete_instances(self, instance_ids, force=True):
            assert (instance_ids, force) == (["i-1", "i-2"], True)
            raise RuntimeError("IncorrectInstanceStatus.Initializing")

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeAliyun)
    monkeypatch.setattr(
        api_mod,
        "_schedule_cloud_instance_release",
        lambda task_id, instance_id, reason="manual": retried.append(
            (task_id, instance_id, reason)
        ),
    )

    api_mod._schedule_cloud_instances_release_batch([
        ("t1", "i-1"),
        ("t2", "i-2"),
    ])
    for _ in range(100):
        if len(retried) == 2:
            break
        threading.Event().wait(0.01)

    assert retried == [
        ("t1", "i-1", "manual"),
        ("t2", "i-2", "manual"),
    ]
    api_mod._cloud_release_instances.difference_update({"i-1", "i-2"})


def test_release_reconciliation_resumes_queued_and_already_stopped_instances(tmp_path, monkeypatch):
    tasks = [
        {"task_id": "queued", "cloud": {"instance_id": "i-queued", "release_state": "queued", "release_requested_at": 1}},
        {"task_id": "pending", "cloud": {"instance_id": "i-pending", "release_state": "pending", "release_requested_at": 1}},
        {"task_id": "failed", "cloud": {"instance_id": "i-failed", "release_state": "failed", "release_requested_at": 1}},
        {"task_id": "untouched", "cloud": {"instance_id": "i-untouched"}},
    ]
    prepared, scheduled = [], []
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), tasks)
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_cloud_release_instances", set())
    monkeypatch.setattr(api_mod, "_reload_worker_configs", lambda: None)
    monkeypatch.setattr(api_mod, "_request_public_task_cloud_release", lambda task_id, **kwargs: prepared.append(task_id))
    monkeypatch.setattr(api_mod, "_schedule_cloud_instances_release_batch", lambda rows, reason: scheduled.extend(rows))

    api_mod._reconcile_cloud_releases_once()

    assert prepared == ["queued"]
    assert scheduled == [("queued", "i-queued"), ("pending", "i-pending")]


def test_batch_release_marks_every_instance_with_one_cloud_call(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [
        {
            "task_id": "t1",
            "status": "terminated",
            "cloud": {"instance_id": "i-1", "release_requested_at": 1},
        },
        {
            "task_id": "t2",
            "status": "terminated",
            "cloud": {"instance_id": "i-2", "release_requested_at": 1},
        },
    ])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    api_mod._cloud_release_instances.difference_update({"i-1", "i-2"})
    calls = []

    class FakeAliyun:
        def delete_instances(self, instance_ids, force=True):
            calls.append((instance_ids, force))
            return {"RequestId": "delete-batch"}

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeAliyun)

    api_mod._schedule_cloud_instances_release_batch([
        ("t1", "i-1"),
        ("t2", "i-2"),
    ])
    for _ in range(100):
        tasks = api_mod._public_task_snapshot()
        if all((task.get("cloud") or {}).get("released_at") for task in tasks):
            break
        threading.Event().wait(0.01)

    assert calls == [(["i-1", "i-2"], True)]
    tasks = api_mod._public_task_snapshot()
    assert {task["cloud"]["release_state"] for task in tasks} == {"released"}
    assert {
        task["cloud"]["release_response"]["RequestId"]
        for task in tasks
    } == {"delete-batch"}
    assert not ({"i-1", "i-2"} & api_mod._cloud_release_instances)


@pytest.mark.parametrize("login", [False, True])
def test_public_update_reuses_worker_and_replaces_job(tmp_path, monkeypatch, login):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-1",
        "job_id": "job-old",
        "worker_id": "public-worker-1",
        "account_id": "bili_103",
        "account_phone": "138*****000" if login else "13800000000",
        "uid": 103,
        "project_id": 1,
        "screen_id": 10,
        "sku_id": 100,
        "pay_money": 9800,
        "deadline": "2026-07-25 19:30:00",
        "screen_name": "7月25日",
        "sku_desc": "单日预售票",
        "status": "running",
        "prefill_phone": "13800000000",
        "buyer_snapshot": [{"id": 1, "name": "甲", "tel": "13800000000"}],
        "buyer_ids": [1],
        "assign_body": {
            "account_id": "bili_103",
            "buyer_ids": [1],
            "project_id": 1,
            "screen_id": 10,
            "sku_id": 100,
            "pay_money": 9800,
            "deadline": "2026-07-25 19:30:00",
            "screen_name": "7月25日",
            "sku_desc": "单日预售票",
            "label": "旧票",
            "program": "bhyg",
            "id_bind": 1,
            "prefill_phone": "13800000000",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_public_session", lambda _: {"account_id": "bili_103"})
    monkeypatch.setattr(api_mod, "_public_cookie_header", lambda body, account_id="": "SESSDATA=session-value")
    monkeypatch.setattr(api_mod, "_public_task_buyers_snapshot", lambda account_id, buyer_ids: [
        {"id": 2, "name": "乙", "tel": "13800000000"}
    ])
    monkeypatch.setattr("src.config.load_bhyg_settings", lambda *a, **k: {
        "order_interval": 0.2,
        "after_sale_begin_delay": 0.1,
    })

    signals = []
    events = []

    class FakeBus:
        def list_workers(self):
            return {"public-worker-1": {"worker_id": "public-worker-1", "status": "busy", "program": "bhyg"}}
        def drop_job(self, worker_id, job_id):
            return worker_id == "public-worker-1" and job_id == "job-old"
        def push_signal(self, sig):
            signals.append(sig if isinstance(sig, ControlSignal) else ControlSignal.from_dict(sig))
        def publish(self, ev):
            events.append(ev)

    assigned_bodies = []

    def fake_assign(worker_id, body):
        assigned_bodies.append((worker_id, body))
        return {"status": "ok", "job_id": "job-new", "worker_id": worker_id}

    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr(api_mod, "assign_worker", fake_assign)

    resp = api_mod.public_update_task({
        **({"token": "test-login"} if login else {"phone": "13800000000"}),
        "task_id": "utask-1",
        "screen_id": 11,
        "sku_id": 101,
        "pay_money": 16800,
        "screen_name": "7月26日",
        "sku_desc": "VIP 快速票",
        "buyer_ids": [2],
        "xianyu_order_id": "XY-2",
    })

    assert resp["status"] == "ok"
    assert resp["message"] == "上号成功！"
    assert assigned_bodies[0][0] == "public-worker-1"
    assert assigned_bodies[0][1]["screen_id"] == 11
    assert assigned_bodies[0][1]["sku_id"] == 101
    assert signals[0].signal == "cancel"
    assert signals[0].worker_id == "public-worker-1"
    assert signals[0].job_id == "job-old"
    assert all(sig.signal != "shutdown" for sig in signals)
    assert any(ev["type"] == "public_task_updated" for ev in events)

    updated = api_mod._public_task_snapshot()[0]
    assert updated["worker_id"] == "public-worker-1"
    assert updated["job_id"] == "job-new"
    assert updated["status"] == "queued"
    assert updated["xianyu_order_id"] == "XY-2"


def test_admin_redispatch_replaces_cloud_server_without_losing_task(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-redispatch",
        "job_id": "job-old",
        "worker_id": "cloud-worker-old",
        "account_id": "bili_103",
        "uid": 103,
        "username": "admin",
        "project_id": 1,
        "screen_id": 10,
        "sku_id": 100,
        "pay_money": 9800,
        "deadline": "2026-07-25 19:30:00",
        "screen_name": "7月25日",
        "sku_desc": "单日预售票",
        "label": "旧票",
        "status": "running",
        "xianyu_order_id": "XY-OLD",
        "buyer_snapshot": [{"id": 1, "name": "甲", "tel": "13800000000"}],
        "assign_body": {
            "account_id": "bili_103",
            "buyer_ids": [1],
            "project_id": 1,
            "screen_id": 10,
            "sku_id": 100,
            "pay_money": 9800,
            "deadline": "2026-07-25 19:30:00",
            "screen_name": "7月25日",
            "sku_desc": "单日预售票",
            "label": "旧票",
            "program": "bhyg",
            "id_bind": 1,
        },
        "cloud": {
            "instance_id": "i-old",
            "public_ip": "1.2.3.4",
            "provider": "aliyun",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_reload_worker_configs", lambda: None)
    scheduled = []
    monkeypatch.setattr(api_mod, "_schedule_public_task_dispatch", lambda *a, **k: scheduled.append((a, k)))
    monkeypatch.setattr("src.config.delete_worker_decl", lambda worker_id: True)
    monkeypatch.setattr("src.cloud.delete_redis_firewall_for_ip", lambda ip: {"ok": True, "ip": ip})
    monkeypatch.setattr("src.cloud.allow_redis_from_ip", lambda ip, port: {"ok": True, "ip": ip, "port": port})

    signals = []
    events = []

    class FakeBus:
        def list_workers(self):
            return {}
        def drop_job(self, worker_id, job_id):
            return worker_id == "cloud-worker-old" and job_id == "job-old"
        def push_signal(self, sig):
            signals.append(sig if isinstance(sig, ControlSignal) else ControlSignal.from_dict(sig))
        def forget_worker(self, worker_id):
            events.append({"type": "forgot", "worker_id": worker_id})
        def publish(self, ev):
            events.append(ev)

    class FakeAliyun:
        def __init__(self):
            self.config = SimpleNamespace(worker_boot_timeout=0.01, redis_port=6379)
        def delete_instance(self, instance_id, force=True):
            return {"deleted": instance_id, "force": force}
        def run_worker_instance(self, *, task_id, worker_id, program="bhyg"):
            return {
                "instance_id": "i-new",
                "instance_name": "ticket-new",
                "program": program,
            }
        def wait_instance_network(self, instance_id, timeout=90):
            return {"instance_id": instance_id, "public_ip": "5.6.7.8"}

    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeAliyun)

    resp = api_mod.admin_dispatch_public_task("utask-redispatch")

    assert resp["status"] == "ok"
    updated = api_mod._public_task_snapshot()[0]
    assert updated["task_id"] == "utask-redispatch"
    assert updated["xianyu_order_id"] == "XY-OLD"
    assert updated["screen_name"] == "7月25日"
    assert updated["sku_desc"] == "单日预售票"
    assert updated["buyer_snapshot"][0]["name"] == "甲"
    assert updated["worker_id"].startswith("cloud-worker-utask-redispatch-")
    assert updated["worker_id"] != "cloud-worker-old"
    assert updated["job_id"] == ""
    assert updated["status"] == "worker_booting"
    assert updated["cloud"]["instance_id"] == "i-new"
    assert "public_ip" not in updated["cloud"]
    assert updated["cloud_history"][0]["instance_id"] == "i-old"
    assert updated["cloud_history"][0]["release_reason"] == "server_replaced"
    assert scheduled and scheduled[0][0][0] == "utask-redispatch"
    assert any(sig.signal == "shutdown" and sig.worker_id == "cloud-worker-old" for sig in signals)
    assert any(ev.get("type") == "public_task_redispatched" for ev in events)


def test_admin_approve_only_persists_durable_provision_queue(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-async-approve",
        "status": "pending_review",
        "program": "bhyg",
        "id_bind": 1,
        "worker_id": "",
        "job_id": "",
        "assign_body": {
            "program": "bhyg",
            "account_id": "bili_103",
            "project_id": 1,
            "screen_id": 10,
            "sku_id": 100,
            "pay_money": 9800,
            "deadline": "2026-07-25 19:30:00",
            "id_bind": 1,
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    class ForbiddenAliyun:
        def __init__(self):
            pytest.fail("审批请求不能在 API 进程中初始化阿里云客户端")

    monkeypatch.setattr("src.cloud.AliyunEcsClient", ForbiddenAliyun)

    response = api_mod.admin_approve_public_task("utask-async-approve")
    updated = api_mod._public_task_snapshot()[0]

    assert response["status"] == "accepted"
    assert "创建队列" in response["message"]
    assert updated["status"] == "provision_queued"
    assert updated["provision_queued_at"] > 0
    assert updated["worker_id"].startswith("cloud-worker-")
    assert not updated["cloud"].get("instance_id")


def test_repeated_approve_does_not_create_second_instance(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-already-booting",
        "status": "worker_booting",
        "program": "bhyg",
        "worker_id": "cloud-worker-already-booting",
        "job_id": "",
        "cloud": {"instance_id": "i-existing", "program": "bhyg"},
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    scheduled = []
    monkeypatch.setattr(
        api_mod,
        "_schedule_public_task_dispatch",
        lambda *a, **k: scheduled.append((a, k)),
    )

    response = api_mod.admin_approve_public_task("utask-already-booting")

    assert response["status"] == "ok"
    assert "请勿重复提交" in response["message"]
    assert api_mod._public_task_snapshot()[0]["cloud"]["instance_id"] == "i-existing"
    assert scheduled and scheduled[0][0][1] == "cloud-worker-already-booting"


def test_concurrent_approve_enqueues_only_one_cloud_request(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-concurrent-approve",
        "status": "pending_review",
        "program": "bhyg",
        "id_bind": 1,
        "worker_id": "",
        "job_id": "",
        "assign_body": {
            "program": "bhyg",
            "account_id": "bili_103",
            "project_id": 1,
            "screen_id": 10,
            "sku_id": 100,
            "pay_money": 9800,
            "deadline": "2026-07-25 19:30:00",
            "id_bind": 1,
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(
        api_mod,
        "_schedule_public_task_dispatch",
        lambda *a, **k: None,
    )
    original_find = api_mod._find_public_task
    simultaneous_reads = threading.Barrier(2)
    read_count = 0
    read_lock = threading.Lock()

    def synchronized_find(task_id):
        nonlocal read_count
        task = original_find(task_id)
        with read_lock:
            read_count += 1
            should_wait = read_count <= 2
        if should_wait:
            simultaneous_reads.wait()
        return task

    monkeypatch.setattr(api_mod, "_find_public_task", synchronized_find)
    responses = []

    def approve():
        responses.append(
            api_mod.admin_approve_public_task("utask-concurrent-approve")
        )

    threads = [threading.Thread(target=approve) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(responses) == 2
    queued = api_mod._public_task_snapshot()[0]
    assert queued["status"] == "provision_queued"
    assert queued["provision_queued_at"] > 0
    assert not queued["cloud"].get("instance_id")


def test_forty_distinct_cloud_queues_preserve_every_task(
    tmp_path,
    monkeypatch,
):
    """模拟高于前端上限的并发，验证后端状态仓库不丢任务。"""
    task_count = 40
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [
        {
            "task_id": f"utask-load-{index}",
            "status": "pending_review",
            "program": "bhyg",
            "id_bind": 0,
            "worker_id": "",
            "job_id": "",
        }
        for index in range(task_count)
    ])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)

    errors = []

    def approve(index):
        try:
            api_mod.admin_approve_public_task(f"utask-load-{index}")
        except Exception as exc:  # noqa: BLE001 - 线程异常要回传给主测试
            errors.append(exc)

    threads = [threading.Thread(target=approve, args=(index,)) for index in range(task_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert all(not thread.is_alive() for thread in threads)
    persisted = api_mod._public_task_snapshot()
    assert len(persisted) == task_count
    assert {task["status"] for task in persisted} == {"provision_queued"}
    assert all(task["provision_queued_at"] > 0 for task in persisted)
    assert all(not task["cloud"].get("instance_id") for task in persisted)


def test_release_immediately_blocks_late_dispatch(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-release-race",
        "status": "worker_booting",
        "program": "biliticket",
        "worker_id": "cloud-worker-release",
        "job_id": "",
        "cloud": {
            "instance_id": "i-initializing",
            "program": "biliticket",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_reload_worker_configs", lambda: None)
    monkeypatch.setattr("src.config.delete_worker_decl", lambda worker_id: True)
    scheduled_releases = []
    signals = []

    class FakeBus:
        def list_workers(self):
            return {"cloud-worker-release": {"status": "idle", "program": "biliticket"}}
        def drop_job(self, worker_id, job_id):
            return False
        def push_signal(self, signal):
            signals.append(signal)
        def forget_worker(self, worker_id):
            return None
        def publish(self, event):
            return None

    monkeypatch.setattr(api_mod, "_bus", FakeBus())
    monkeypatch.setattr(
        api_mod,
        "_schedule_cloud_instance_release",
        lambda *a, **k: scheduled_releases.append((a, k)),
    )
    monkeypatch.setattr(
        api_mod,
        "assign_worker",
        lambda *a, **k: pytest.fail("释放后不能发生延迟派发"),
    )

    response = api_mod.admin_release_public_task_cloud("utask-release-race")
    updated = api_mod._public_task_snapshot()[0]

    assert response["status"] == "ok"
    assert response["release_pending"] is True
    assert updated["status"] == "terminated"
    assert updated["cloud"]["release_requested_at"] > 0
    assert api_mod._dispatch_ready_public_task("utask-release-race", "cloud-worker-release") is None
    assert scheduled_releases[0][0] == ("utask-release-race", "i-initializing")
    assert any(signal.signal == "shutdown" for signal in signals)


def test_background_release_retries_initializing_instance(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-release-retry",
        "status": "terminated",
        "worker_id": "cloud-worker-release-retry",
        "cloud": {
            "instance_id": "i-release-retry",
            "public_ip": "1.2.3.4",
            "release_requested_at": 1,
            "release_state": "pending",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod.time, "sleep", lambda seconds: None)
    api_mod._cloud_release_instances.discard("i-release-retry")
    calls = []

    class FakeAliyun:
        def delete_instance(self, instance_id, force=True):
            calls.append(instance_id)
            if len(calls) == 1:
                raise RuntimeError("IncorrectInstanceStatus.Initializing")
            return {"deleted": instance_id}

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeAliyun)
    monkeypatch.setattr(
        "src.cloud.delete_redis_firewall_for_ip",
        lambda ip: {"ok": True, "ip": ip},
    )

    api_mod._schedule_cloud_instance_release(
        "utask-release-retry",
        "i-release-retry",
        timeout=5,
    )
    for _ in range(100):
        updated = api_mod._public_task_snapshot()[0]
        if (updated.get("cloud") or {}).get("released_at"):
            break
        threading.Event().wait(0.01)

    updated = api_mod._public_task_snapshot()[0]
    assert len(calls) == 2
    assert updated["cloud"]["release_state"] == "released"
    assert updated["cloud"]["released_at"] > 0
    assert updated["cloud"]["redis_firewall_deleted_at"] > 0


def test_auto_release_merge_does_not_resurrect_terminated_task(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-auto-release-race",
        "job_id": "job-auto-release-race",
        "status": "terminated",
        "reason": "manual_cloud_release",
        "cloud": {
            "instance_id": "i-auto-release-race",
            "release_requested_at": 1,
        },
    }])
    monkeypatch.setattr(cloud_mod, "PUBLIC_TASKS_PATH", str(tasks_path))

    cloud_mod._merge_job_cloud_state(
        "job-auto-release-race",
        "i-auto-release-race",
        {
            "released_at": 2,
            "release_reason": "job_success",
            "release_state": "released",
        },
    )

    updated = load_json_file(str(tasks_path), [])[0]
    assert updated["status"] == "terminated"
    assert updated["reason"] == "manual_cloud_release"
    assert updated["cloud"]["released_at"] == 2


def test_redispatch_rejects_duplicate_while_worker_booting(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-booting",
        "status": "worker_booting",
        "program": "bhyg",
        "worker_id": "cloud-worker-booting",
        "job_id": "",
        "cloud": {"instance_id": "i-booting"},
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))

    with pytest.raises(HTTPException) as exc:
        api_mod.admin_dispatch_public_task("utask-booting")

    assert exc.value.status_code == 409
    assert "请勿重复创建" in exc.value.detail


def test_admin_public_tasks_keeps_success_task_visible(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-success",
        "job_id": "job-success",
        "worker_id": "cloud-worker-success",
        "username": "admin",
        "label": "成功票",
        "project_id": 1,
        "screen_name": "7月25日",
        "sku_desc": "单日预售票",
        "status": "success",
        "order_id": "800123",
        "xianyu_order_id": "XY-SUCCESS",
        "buyer_snapshot": [{"id": 1, "name": "甲"}],
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod, "_store", None)

    resp = api_mod.admin_public_tasks()

    assert len(resp["tasks"]) == 1
    task = resp["tasks"][0]
    assert task["task_id"] == "utask-success"
    assert task["status"] == "success"
    assert task["order_id"] == "800123"
    assert task["xianyu_order_id"] == "XY-SUCCESS"


def test_admin_public_tasks_returns_up_to_two_thousand_cards(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [
        {
            "task_id": f"utask-{index:04d}",
            "status": "pending_review",
            "label": f"申请 {index}",
        }
        for index in range(2050)
    ])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod, "_store", None)

    # 已打开的旧管理端仍会持续发送 limit=100，后端也必须恢复完整卡片。
    resp = api_mod.admin_public_tasks(limit=100)

    assert len(resp["tasks"]) == 2000
    assert resp["tasks"][0]["task_id"] == "utask-2049"
    assert resp["tasks"][-1]["task_id"] == "utask-0050"


def test_decorate_owners_uses_one_batch_lookup(monkeypatch):
    calls = []

    monkeypatch.setattr(
        api_mod._admin_auth,
        "owner_names",
        lambda owner_ids: calls.append(list(owner_ids)) or {1: "甲", 2: "乙"},
        raising=False,
    )
    monkeypatch.setattr(
        api_mod._admin_auth,
        "owner_name",
        lambda _owner_id: pytest.fail("批量装饰不得逐条查询管理员"),
    )

    result = api_mod._decorate_owners(
        [
            {"task_id": "task-1", "owner_admin_id": 1},
            {"task_id": "task-2", "owner_admin_id": 2},
            {"task_id": "task-3", "owner_admin_id": 1},
        ],
        {"role": "super_admin"},
    )

    assert [item["owner_admin_name"] for item in result] == ["甲", "乙", "甲"]
    assert calls == [[1, 2]]


def test_regular_admin_owner_name_uses_authenticated_username():
    user = {"id": 4, "username": "林澈", "role": "admin"}

    tasks = api_mod._decorate_owners(
        [{"task_id": "task-4", "owner_admin_id": 4}],
        user,
    )
    history = api_mod._scope_history_rows(
        [{"job_id": "job-4", "owner_admin_id": 4}],
        user,
    )

    assert tasks[0]["owner_admin_name"] == "林澈"
    assert history[0]["owner_admin_name"] == "林澈"


def test_cloud_approval_http_route_is_async():
    route = next(
        route
        for route in api_mod.app.routes
        if getattr(route, "path", "") == "/admin/public-tasks/{task_id}/approve"
    )

    assert inspect.iscoroutinefunction(route.endpoint)


def test_cloud_approval_http_route_returns_202():
    route = next(
        route
        for route in api_mod.app.routes
        if getattr(route, "path", "") == "/admin/public-tasks/{task_id}/approve"
    )

    assert route.status_code == 202


def test_cloud_provision_executor_keeps_default_executor_responsive():
    gate = threading.Event()
    counter_lock = threading.Lock()
    started = 0

    def blocking_cloud_call(index):
        nonlocal started
        with counter_lock:
            started += 1
        gate.wait(timeout=3)
        return index

    async def scenario():
        tasks = [
            asyncio.create_task(
                api_mod._run_cloud_provisioning(blocking_cloud_call, index)
            )
            for index in range(40)
        ]
        deadline = time.monotonic() + 2
        while True:
            with counter_lock:
                active = started
            if active >= api_mod.CLOUD_PROVISION_CONCURRENCY:
                break
            if time.monotonic() >= deadline:
                raise AssertionError("专用云创建线程池未按预期启动")
            await asyncio.sleep(0.01)
        try:
            loop = asyncio.get_running_loop()
            heartbeat = await asyncio.wait_for(
                loop.run_in_executor(None, lambda: "ordinary-api-ready"),
                timeout=0.5,
            )
            assert heartbeat == "ordinary-api-ready"
        finally:
            gate.set()
            await asyncio.gather(*tasks)

    asyncio.run(scenario())
