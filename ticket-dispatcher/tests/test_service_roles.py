"""独立服务之间只共享持久化状态，测试不访问线上账号和云资源。"""
import json
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from src import api, public_task_state, service_roles
from src.admin_auth import AdminAuthService
from src.cpp_business import cloud_execution
from src.cpp_business.repository import CppRepository
from src.models import AttemptResult


def test_exclusive_service_role(tmp_path, monkeypatch):
    monkeypatch.setattr(service_roles, "RUNTIME_DIR", str(tmp_path))
    with service_roles.claim_roles("results", "logs", "cloud"):
        with pytest.raises(RuntimeError, match="拒绝重复启动"):
            with service_roles.claim_roles("results"):
                pytest.fail("重复结果服务启动")
    with service_roles.claim_roles("results"):
        pass


def test_cross_process_ws_ticket_single_use(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_BOOTSTRAP_USERNAME", "testadmin")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_EMAIL", "admin@example.com")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "TestOnly-Auth-9023")
    path = str(tmp_path / "auth.db")
    issuer = AdminAuthService(path, secret=b"x" * 32)
    receiver = AdminAuthService(path, secret=b"x" * 32)
    ticket = issuer.issue_ws_ticket(1, 1)
    assert receiver.consume_ws_ticket(ticket)["id"] == 1
    with pytest.raises(HTTPException) as error:
        issuer.consume_ws_ticket(ticket)
    assert error.value.status_code == 401


@pytest.mark.parametrize("role,method,path", [
    ("stream", "get", "/workers/w/logs/recent"),
    ("stream", "get", "/cpp/admin/accounts/a/logs"),
    ("cloud", "post", "/admin/public-tasks/t/release-cloud"),
    ("cloud", "post", "/cpp/admin/tasks/t/action"),
])
def test_management_routes_require_login(role, method, path):
    client = TestClient(service_roles.build_sidecar(role))
    assert client.request(method, path).status_code == 401
    assert client.get("/livez").status_code == 200
    assert client.get("/public/cloud/report/invalid").status_code == 404


def test_confirmed_release_is_durable(tmp_path, monkeypatch):
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps([dict(task_id="task", job_id="job", status="running",
                                     cloud={"instance_id": "i-test"})]))
    for module in (api, public_task_state):
        monkeypatch.setattr(module, "PUBLIC_TASKS_PATH", str(path))
    batches = []
    monkeypatch.setattr(api, "_schedule_cloud_instances_release_batch",
                        lambda instances, reason: batches.append((instances, reason)))
    result = AttemptResult(job_id="job", worker_id="w", success=True)
    public_task_state.persist_public_task_result(result)
    api._reconcile_cloud_releases_once()
    assert not batches
    result.order_id = "confirmed"
    public_task_state.persist_public_task_result(result, request_release=True)
    api._reconcile_cloud_releases_once()
    assert batches == [([("task", "i-test")], "job_success")]
    monkeypatch.setattr(api, "_bus", None)
    monkeypatch.setattr(api, "_store", None)
    api._mark_cloud_instance_released("task", "i-test", reason="job_success", response={})
    api._reconcile_cloud_releases_once()
    assert len(batches) == 1
    task = json.loads(path.read_text())[0]
    assert (task["status"], task["order_id"]) == ("success", "confirmed")


def test_cpp_release_recovers_in_another_service(tmp_path, monkeypatch):
    path = str(tmp_path / "cpp.db")
    repo = CppRepository(path)
    account = repo.upsert_account(7, "13800138000", "password", "测试")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "测试", "session_name": "2026-08-22",
        "ticket_name": "DAY1", "quantity": 1, "buyers": ["甲"],
    })
    task_id = task["task_id"]
    repo.update_task_execution(task_id, status="running", worker_id="w", job_id="j",
                               cloud={"instance_id": "i-test"})
    released = []
    class FakeClient:
        def delete_instance(self, instance_id, force):
            released.append(instance_id)
            return {}
    monkeypatch.setattr(cloud_execution, "AliyunEcsClient", FakeClient)
    monkeypatch.setattr(cloud_execution, "_bus", lambda: None)
    result = AttemptResult(task_id=task_id, job_id="j", worker_id="w",
                           success=True, order_id="order")
    cloud_execution.handle_result(repo, result.model_copy(update={"job_id": "old"}), defer_release=True)
    assert not repo.pending_success_releases()
    assert cloud_execution.handle_result(repo, result, defer_release=True)
    assert not released
    other = CppRepository(path)
    assert other.pending_success_releases()[0]["order_id"] == "order"
    cloud_execution.reconcile_success_releases(other)
    cloud_execution.reconcile_success_releases(other)
    for _ in range(100):
        if not repo.pending_success_releases():
            break
        time.sleep(0.01)
    assert released == ["i-test"]
    assert not cloud_execution.handle_result(repo, result, defer_release=True)
    stored = repo.task(task_id)
    assert stored["cloud"]["release_state"] == "released"
    assert (stored["status"], stored["job_id"], stored["order_id"]) == ("success", "j", "order")


def test_manual_stop_does_not_overwrite_success(tmp_path, monkeypatch):
    from src.bus import InMemoryBus
    from src.collector import Collector
    from src.store import Store

    monkeypatch.setenv("TICKET_SPLIT_SERVICES", "1")
    monkeypatch.setattr(api, "_bus", InMemoryBus())
    store = Store(str(tmp_path / "stop.db"))
    monkeypatch.setattr(api, "_store", store)
    assert store.record_result(AttemptResult(job_id="job", worker_id="w", success=True, order_id="ok"))
    api._record_admin_result({"job_id": "job", "worker_id": "w"}, "manual_cloud_release", "测试")
    results = Collector(api._bus, store, role="results")
    results._drain_results()
    assert store.get_result("job")["order_id"] == "ok"
    results._shutdown()
    store.close()
