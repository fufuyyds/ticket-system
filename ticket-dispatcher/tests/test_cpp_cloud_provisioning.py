from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.cloud import AliyunApiError
from src.cpp_business.cloud_execution import start_task
from src.cpp_business.cloud_provisioning import CppCloudProvisioner
from src.cpp_business.repository import CppRepository
from src.cpp_business.runtime import CppTicketRuntime


class FakeBus:
    def __init__(self):
        self.jobs = []
        self.events = []

    def list_workers(self):
        return {}

    def publish(self, event):
        self.events.append(event)

    def push_job(self, job):
        self.jobs.append(job)

    def drop_job(self, *_args):
        pass

    def push_signal(self, *_args):
        pass

    def forget_worker(self, *_args):
        pass


class FakeLimiter:
    def __init__(self):
        self.acquired = 0
        self.throttled = 0

    def acquire(self):
        self.acquired += 1

    def notify_throttled(self):
        self.throttled += 1


def _queued_task(tmp_path):
    repository = CppRepository(str(tmp_path / "cpp-provisioning.db"))
    account = repository.upsert_account(7, "13800138000", "password", "测试昵称")
    repository.set_account_buyers(
        account["account_id"], [{"id": "buyer-one", "name": "甲"}]
    )
    cookies = {"JSESSIONID": "cpp-session"}
    repository.set_account_session(account["account_id"], cookies)
    task = repository.create_task(repository.session(repository.create_session(account)), {
        "event_id": "7073",
        "event_name": "COMICUPG08",
        "session_name": "DAY1",
        "ticket_name": "DAY1 VIP票",
        "quantity": 1,
        "buyers": ["甲"],
        "buyer_ids": ["buyer-one"],
        "sale_time": "1786878000000",
    })
    runtime = CppTicketRuntime(runtime_root=str(tmp_path / "api-runtime"))
    runtime.restore_account(account["account_id"], account["phone"], "password", cookies)
    runtime.event_info = lambda *_args: {
        "name": "COMICUPG08",
        "tickets": [{
            "ticket_id": "6163",
            "name": "DAY1 VIP票",
            "square": "DAY1",
            "price": 15800,
            "sale_start": 1786878000000,
            "realname_auth": True,
        }],
    }
    queued = start_task(repository, runtime, task, "agent-seven")
    assert queued["status"] == "provision_queued"
    return repository, runtime, task


def test_cpp_throttling_waits_until_next_minute_plus_three_seconds(
    tmp_path, monkeypatch
):
    repository, runtime, task = _queued_task(tmp_path)
    limiter = FakeLimiter()
    monkeypatch.setattr("src.cpp_business.cloud_provisioning.time.time", lambda: 120.0)

    class ThrottledClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=300)

        @staticmethod
        def run_worker_instance(**_kwargs):
            raise AliyunApiError(
                "RunInstances", "Throttling", "request throttled", status_code=400
            )

    provisioner = CppCloudProvisioner(
        repository=repository,
        runtime=runtime,
        bus=FakeBus(),
        concurrency=1,
        client_factory=ThrottledClient,
        run_instances_limiter=limiter,
    )
    try:
        retried = provisioner.provision_task(task["task_id"])
    finally:
        provisioner.close()

    assert retried["status"] == "provision_queued"
    assert retried["cloud"]["provision_retry_count"] == 1
    assert retried["cloud"]["provision_retry_kind"] == "throttling"
    assert retried["cloud"]["provision_retry_not_before"] == 183
    assert limiter.throttled == 1


def test_cpp_network_error_uses_exponential_backoff_and_stops_after_three_retries(
    tmp_path, monkeypatch
):
    repository, runtime, task = _queued_task(tmp_path)
    monkeypatch.setattr("src.cpp_business.cloud_provisioning.time.time", lambda: 120.0)

    class OfflineClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=300)

        @staticmethod
        def run_worker_instance(**_kwargs):
            raise TimeoutError("RunInstances timed out")

    provisioner = CppCloudProvisioner(
        repository=repository,
        runtime=runtime,
        bus=FakeBus(),
        concurrency=1,
        client_factory=OfflineClient,
        run_instances_limiter=FakeLimiter(),
    )
    try:
        retry_at = []
        for _ in range(3):
            result = provisioner.provision_task(task["task_id"])
            retry_at.append(result["cloud"]["provision_retry_not_before"])
        failed = provisioner.provision_task(task["task_id"])
    finally:
        provisioner.close()

    assert retry_at == [123, 126, 132]
    assert failed["status"] == "provision_failed"
    assert failed["cloud"]["provision_retry_count"] == 3


def test_cpp_permanent_aliyun_error_is_not_retried(tmp_path):
    repository, runtime, task = _queued_task(tmp_path)

    class InvalidImageClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=300)

        @staticmethod
        def run_worker_instance(**_kwargs):
            raise AliyunApiError(
                "RunInstances", "InvalidImageId.NotFound", "image missing", status_code=400
            )

    provisioner = CppCloudProvisioner(
        repository=repository,
        runtime=runtime,
        bus=FakeBus(),
        concurrency=1,
        client_factory=InvalidImageClient,
        run_instances_limiter=FakeLimiter(),
    )
    try:
        failed = provisioner.provision_task(task["task_id"])
    finally:
        provisioner.close()

    assert failed["status"] == "provision_failed"
    assert failed["cloud"]["provision_retry_count"] == 0


def test_cpp_worker_has_five_minutes_then_only_one_automatic_replacement(
    tmp_path, monkeypatch
):
    repository, runtime, task = _queued_task(tmp_path)
    clock = [1_000.0]
    monkeypatch.setattr("src.cpp_business.cloud_provisioning.time.time", lambda: clock[0])
    monkeypatch.setattr(
        "src.cpp_business.cloud_provisioning.allow_redis_from_ip",
        lambda *_args: {"ok": True},
    )
    monkeypatch.setattr(
        "src.cpp_business.cloud_provisioning.delete_redis_firewall_for_ip",
        lambda *_args: {"ok": True},
    )
    created = []
    deleted = []

    class FakeClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=300)

        @staticmethod
        def run_worker_instance(**kwargs):
            instance_id = f"i-{len(created) + 1}"
            created.append((instance_id, kwargs["worker_id"]))
            return {"instance_id": instance_id, "program": "cppticket"}

        @staticmethod
        def wait_instance_network(_instance_id, timeout):
            assert timeout == 90
            return {"public_ip": "203.0.113.9"}

        @staticmethod
        def delete_instance(instance_id, force=True):
            deleted.append((instance_id, force))
            return {"deleted": instance_id}

    provisioner = CppCloudProvisioner(
        repository=repository,
        runtime=runtime,
        bus=FakeBus(),
        concurrency=1,
        client_factory=FakeClient,
        run_instances_limiter=FakeLimiter(),
    )
    try:
        first = provisioner.provision_task(task["task_id"])
        assert first["cloud"]["worker_boot_deadline"] == pytest.approx(1_300)

        clock[0] = 1_301
        replacement = provisioner.handle_boot_timeout(task["task_id"])
        assert replacement["status"] == "provision_queued"
        assert replacement["cloud"]["boot_replacement_count"] == 1

        second = provisioner.provision_task(task["task_id"])
        assert second["status"] == "worker_booting"
        assert second["cloud"]["worker_boot_deadline"] == pytest.approx(1_601)

        clock[0] = 1_602
        failed = provisioner.handle_boot_timeout(task["task_id"])
    finally:
        provisioner.close()

    assert failed["status"] == "dispatch_failed"
    assert failed["cloud"]["released_at"] == pytest.approx(1_602)
    assert [item[0] for item in created] == ["i-1", "i-2"]
    assert deleted == [("i-1", True), ("i-2", True)]


@pytest.mark.parametrize("stage", ["provision", "dispatch"])
def test_cpp_provisioner_loads_login_saved_after_startup(tmp_path, monkeypatch, stage):
    """API 后登录/续期的 Cookie 必须跨进程同步到创建和派发两条路径。"""
    runtime = CppTicketRuntime(runtime_root=str(tmp_path / "isolated-runtime"))
    repository, api_runtime, task = _queued_task(tmp_path)
    account = repository.account(task["account_id"])
    if stage == "dispatch":
        # 创建时读到的旧会话，随后在 API 中续期。
        runtime.restore_account(account["account_id"], account["phone"], "password", {
            "JSESSIONID": "old-session",
        })
        repository.update_task_execution(
            task["task_id"], status="worker_booting",
            cloud={"instance_id": "i-existing", "program": "cppticket"},
        )
    repository.set_account_session(account["account_id"], {"JSESSIONID": "latest-session"})
    runtime.event_info = api_runtime.event_info
    bus = FakeBus()
    created = []

    class FakeClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=300)

        def run_worker_instance(self, **kwargs):
            created.append(kwargs["task_id"])
            return {"instance_id": "i-new", "public_ip": "203.0.113.9"}

    monkeypatch.setattr(
        "src.cpp_business.cloud_provisioning.allow_redis_from_ip", lambda *_args: {"ok": True},
    )
    provisioner = CppCloudProvisioner(
        repository=repository, runtime=runtime, bus=bus, concurrency=1,
        client_factory=FakeClient, run_instances_limiter=FakeLimiter(),
    )
    try:
        if stage == "provision":
            assert provisioner.provision_task(task["task_id"])["status"] == "worker_booting"
        assert provisioner.dispatch_task(task["task_id"])["status"] == "dispatching"
    finally:
        provisioner.close()

    assert created == ([task["task_id"]] if stage == "provision" else [])
    assert len(bus.jobs) == 1
    assert bus.jobs[0].account["cookie"] == {"JSESSIONID": "latest-session"}


@pytest.mark.parametrize("stage", ["provision", "dispatch"])
def test_cpp_provisioner_rejects_cleared_session_even_with_cached_login(tmp_path, stage):
    """数据库会话已清除时，不得用进程内旧 Cookie 创建 ECS 或派发。"""
    repository, api_runtime, task = _queued_task(tmp_path)
    account = repository.account(task["account_id"])
    runtime = CppTicketRuntime(runtime_root=str(tmp_path / "isolated-runtime"))
    runtime.restore_account(account["account_id"], account["phone"], "password", {
        "JSESSIONID": "cached-but-revoked",
    })
    runtime.event_info = api_runtime.event_info
    repository.set_account_session(account["account_id"], {})
    if stage == "dispatch":
        repository.update_task_execution(task["task_id"], status="worker_booting")
    bus = FakeBus()
    created = []

    class FakeClient:
        def run_worker_instance(self, **_kwargs):
            created.append(True)
            raise AssertionError("失效会话不允许创建付费资源")

    provisioner = CppCloudProvisioner(
        repository=repository, runtime=runtime, bus=bus, concurrency=1,
        client_factory=FakeClient, run_instances_limiter=FakeLimiter(),
    )
    try:
        result = getattr(provisioner, f"{stage}_task")(task["task_id"])
    finally:
        provisioner.close()
    assert result["status"] == ("provision_failed" if stage == "provision" else "dispatch_failed")
    assert "登录状态已失效" in result["status_message"]
    assert created == []
    assert bus.jobs == []
