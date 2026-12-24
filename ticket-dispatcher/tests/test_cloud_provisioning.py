"""B站云创建队列的回归测试；全部使用假云客户端。"""
from __future__ import annotations

from types import SimpleNamespace

from src import api as api_mod
from src.cloud import AliyunApiError
from src.cloud_provisioning import (
    CloudProvisioner,
    SlidingWindowRateLimiter,
    _provision_error_kind,
)
from src.json_store import save_json_file


def _queued_task(task_id: str = "task-queued") -> dict:
    return {
        "task_id": task_id,
        "label": "测试申请",
        "status": "provision_queued",
        "program": "biliticket",
        "worker_id": f"cloud-worker-{task_id}",
        "job_id": "",
        "cloud": {"program": "biliticket"},
        "owner_admin_id": 7,
    }


def test_run_instances_limiter_enforces_sliding_minute_window():
    now = [0.0]
    waits = []

    def wait(seconds):
        waits.append(seconds)
        now[0] += seconds

    limiter = SlidingWindowRateLimiter(
        3,
        window_seconds=60,
        clock=lambda: now[0],
        wait=wait,
    )

    limiter.acquire()
    limiter.acquire()
    limiter.acquire()
    limiter.acquire()

    assert waits == [60.0]
    assert now[0] == 60.0


def test_run_instances_limiter_drops_to_80_then_recovers_after_two_minutes():
    now = [0.0]
    limiter = SlidingWindowRateLimiter(
        95,
        throttled_limit=80,
        recovery_seconds=120,
        clock=lambda: now[0],
        wait=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )

    assert limiter.current_limit() == 95
    limiter.notify_throttled()
    assert limiter.current_limit() == 80
    now[0] = 119.999
    assert limiter.current_limit() == 80
    now[0] = 120.0
    assert limiter.current_limit() == 95


def test_provisioner_waits_for_run_instances_slot(tmp_path):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [_queued_task("task-limited")])
    calls = []

    class FakeLimiter:
        @staticmethod
        def acquire():
            calls.append("acquire")

    class FakeClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=120)

        @staticmethod
        def run_worker_instance(**_kwargs):
            calls.append("run")
            return {"instance_id": "i-limited", "program": "biliticket"}

        @staticmethod
        def wait_instance_network(_instance_id, timeout):
            assert timeout == 90
            return {}

    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=FakeClient,
        run_instances_limiter=FakeLimiter(),
    )
    try:
        result = provisioner.provision_task("task-limited")
    finally:
        provisioner.close()

    assert result["status"] == "worker_booting"
    assert calls == ["acquire", "run"]


def test_provisioner_claims_queue_and_persists_worker_booting(
    tmp_path, monkeypatch
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [_queued_task()])
    events = []
    audits = []

    class FakeClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=120)

        @staticmethod
        def run_worker_instance(*, task_id, worker_id, program):
            assert (task_id, worker_id, program) == (
                "task-queued",
                "cloud-worker-task-queued",
                "biliticket",
            )
            return {"instance_id": "i-queued", "program": program}

        @staticmethod
        def wait_instance_network(instance_id, timeout):
            assert (instance_id, timeout) == ("i-queued", 90)
            return {"public_ip": "203.0.113.8"}

        @staticmethod
        def delete_instance(*_args, **_kwargs):
            raise AssertionError("成功任务不应回收实例")

    monkeypatch.setattr(
        "src.cloud_provisioning.allow_redis_from_ip",
        lambda ip, port: {"ok": True, "ip": ip, "port": port},
    )
    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=FakeClient,
        publish=events.append,
        record_operation=lambda action, **fields: audits.append((action, fields)),
    )
    try:
        result = provisioner.provision_task("task-queued")
    finally:
        provisioner.close()

    assert result["status"] == "worker_booting"
    assert result["cloud"]["instance_id"] == "i-queued"
    assert result["cloud"]["redis_firewall_allowed_at"] > 0
    assert result["worker_boot_deadline"] > result["updated_at"]
    assert events[0]["type"] == "cloud_instance_created"
    assert audits[0][0] == "cloud_instance_created"


def test_network_failure_uses_exponential_backoff_and_stops_after_three_retries(
    tmp_path, monkeypatch
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [_queued_task("task-failed")])
    now = [100.0]
    monkeypatch.setattr("src.cloud_provisioning.time.time", lambda: now[0])

    class FailingClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=120)

        @staticmethod
        def run_worker_instance(**_kwargs):
            raise TimeoutError("provider timeout")

    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=FailingClient,
    )
    try:
        results = [provisioner.provision_task("task-failed") for _ in range(4)]
    finally:
        provisioner.close()

    assert [item["status"] for item in results] == [
        "provision_queued",
        "provision_queued",
        "provision_queued",
        "provision_failed",
    ]
    assert [item["provision_retry_not_before"] for item in results[:3]] == [
        103.0,
        106.0,
        112.0,
    ]
    assert results[-1]["provision_retry_count"] == 3
    assert results[-1]["provision_attempt"] == 4


def test_throttling_retries_next_minute_plus_three_seconds_and_reduces_limit(
    tmp_path, monkeypatch
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [_queued_task("task-throttled")])
    monkeypatch.setattr("src.cloud_provisioning.time.time", lambda: 125.5)
    notifications = []

    class FakeLimiter:
        @staticmethod
        def acquire():
            return None

        @staticmethod
        def notify_throttled():
            notifications.append("throttled")

    class FailingClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=120)

        @staticmethod
        def run_worker_instance(**_kwargs):
            raise AliyunApiError(
                "RunInstances",
                "Throttling",
                "Request was denied due to request throttling",
                status_code=400,
            )

    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=FailingClient,
        run_instances_limiter=FakeLimiter(),
    )
    try:
        result = provisioner.provision_task("task-throttled")
    finally:
        provisioner.close()

    assert result["status"] == "provision_queued"
    assert result["provision_retry_kind"] == "throttling"
    assert result["provision_retry_not_before"] == 183
    assert notifications == ["throttled"]


def test_permanent_aliyun_error_is_not_retried(tmp_path):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [_queued_task("task-permanent")])

    class FailingClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=120)

        @staticmethod
        def run_worker_instance(**_kwargs):
            raise AliyunApiError(
                "RunInstances",
                "InvalidParameter.InstanceType",
                "The specified instance type is invalid",
                status_code=400,
            )

    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=FailingClient,
    )
    try:
        result = provisioner.provision_task("task-permanent")
    finally:
        provisioner.close()

    assert result["status"] == "provision_failed"
    assert result.get("provision_retry_count", 0) == 0
    assert _provision_error_kind(
        AliyunApiError("RunInstances", "InternalError", "busy", status_code=500)
    ) == "provider_5xx"


def test_boot_timeout_replacement_releases_old_instance_before_create(
    tmp_path, monkeypatch
):
    tasks_path = tmp_path / "public_tasks.json"
    task = _queued_task("task-replacement")
    task.update(
        {
            "worker_id": "cloud-worker-task-replacement-new",
            "replace_cloud_before_provision": True,
            "boot_replacement_count": 1,
            "cloud": {
                "instance_id": "i-old",
                "public_ip": "203.0.113.9",
                "program": "biliticket",
            },
        }
    )
    save_json_file(str(tasks_path), [task])
    calls = []
    monkeypatch.setattr(
        "src.cloud_provisioning.delete_redis_firewall_for_ip",
        lambda ip, port: calls.append(("firewall", ip, port)) or {"ok": True},
    )

    class FakeClient:
        config = SimpleNamespace(redis_port=6379, worker_boot_timeout=300)

        @staticmethod
        def delete_instance(instance_id, force=True):
            calls.append(("delete", instance_id, force))
            return {"deleted": instance_id}

        @staticmethod
        def run_worker_instance(**_kwargs):
            calls.append(("run", _kwargs["worker_id"]))
            return {"instance_id": "i-new", "program": "biliticket"}

        @staticmethod
        def wait_instance_network(_instance_id, timeout):
            assert timeout == 90
            return {}

    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=FakeClient,
    )
    try:
        result = provisioner.provision_task("task-replacement")
    finally:
        provisioner.close()

    assert result["status"] == "worker_booting"
    assert result["cloud"]["instance_id"] == "i-new"
    assert result["cloud_history"][-1]["instance_id"] == "i-old"
    assert result["cloud_history"][-1]["release_reason"] == "worker_boot_timeout"
    assert calls[:3] == [
        ("delete", "i-old", True),
        ("firewall", "203.0.113.9", 6379),
        ("run", "cloud-worker-task-replacement-new"),
    ]


def test_bilibili_provisioner_refuses_cpp_program(tmp_path):
    tasks_path = tmp_path / "public_tasks.json"
    task = _queued_task("task-cpp-boundary")
    task["program"] = "cppticket"
    save_json_file(str(tasks_path), [task])

    provisioner = CloudProvisioner(
        repository_path=str(tasks_path),
        concurrency=1,
        client_factory=lambda: (_ for _ in ()).throw(
            AssertionError("CPP 不得进入 B站云客户端")
        ),
    )
    try:
        result = provisioner.provision_task("task-cpp-boundary")
    finally:
        provisioner.close()

    assert result["status"] == "provision_failed"
    assert "拒绝 program=cppticket" in result["cloud"]["provision_error"]


def test_activation_reconciler_dispatches_ready_worker_without_wait_thread(
    tmp_path, monkeypatch
):
    tasks_path = tmp_path / "public_tasks.json"
    task = _queued_task("task-ready")
    task.update(
        {
            "status": "worker_booting",
            "worker_boot_deadline": 9999,
            "cloud": {"instance_id": "i-ready"},
        }
    )
    save_json_file(str(tasks_path), [task])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))

    class Heartbeats:
        def get_workers(self, ids):
            assert ids == ["cloud-worker-task-ready"]
            return {ids[0]: {"status": "idle"}}

    monkeypatch.setattr(api_mod, "_bus", Heartbeats())
    dispatched = []
    monkeypatch.setattr(
        api_mod,
        "_dispatch_ready_public_task",
        lambda task_id, worker_id: dispatched.append((task_id, worker_id)) or {"job_id": "j"},
    )

    assert api_mod._reconcile_cloud_activations_once(now=100) == 1
    assert dispatched == [("task-ready", "cloud-worker-task-ready")]


def test_activation_reconciler_replaces_boot_timeout_once(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    task = _queued_task("task-boot-timeout")
    task.update(
        {
            "status": "worker_booting",
            "worker_boot_deadline": 100,
            "cloud": {"instance_id": "i-timeout", "program": "biliticket"},
        }
    )
    save_json_file(str(tasks_path), [task])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        api_mod,
        "_replacement_cloud_worker_id",
        lambda _task_id: "cloud-worker-task-boot-timeout-new",
    )

    assert api_mod._reconcile_cloud_activations_once(now=101) == 1
    updated = api_mod._public_task_snapshot()[0]
    assert updated["status"] == "provision_queued"
    assert updated["worker_id"] == "cloud-worker-task-boot-timeout-new"
    assert updated["boot_replacement_count"] == 1
    assert updated["replace_cloud_before_provision"] is True
    assert updated["cloud"]["instance_id"] == "i-timeout"


def test_activation_reconciler_releases_second_boot_timeout_without_replacing(
    tmp_path, monkeypatch
):
    tasks_path = tmp_path / "public_tasks.json"
    task = _queued_task("task-second-timeout")
    task.update(
        {
            "status": "worker_booting",
            "worker_boot_deadline": 100,
            "boot_replacement_count": 1,
            "cloud": {"instance_id": "i-second", "program": "biliticket"},
        }
    )
    save_json_file(str(tasks_path), [task])
    released = []
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(
        api_mod,
        "_schedule_cloud_instance_release",
        lambda task_id, instance_id, reason: released.append(
            (task_id, instance_id, reason)
        ),
    )

    assert api_mod._reconcile_cloud_activations_once(now=101) == 1
    updated = api_mod._public_task_snapshot()[0]
    assert updated["status"] == "dispatch_failed"
    assert released == [
        ("task-second-timeout", "i-second", "worker_boot_timeout")
    ]


def test_cloud_archive_response_offloads_bytes_to_nginx_cache(tmp_path, monkeypatch):
    source = tmp_path / "source.tar.gz"
    source.write_bytes(b"archive-payload")
    cache_dir = tmp_path / "nginx-cache"
    monkeypatch.setenv("CLOUD_PACKAGE_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("CLOUD_PACKAGE_NGINX_PREFIX", "/_ticket_cloud_packages")

    response = api_mod._cloud_archive_response(
        str(source),
        media_type="application/gzip",
        filename="ticket-worker-source.tar.gz",
    )

    redirect = response.headers["x-accel-redirect"]
    assert redirect.startswith("/_ticket_cloud_packages/")
    cached = cache_dir / redirect.rsplit("/", 1)[-1]
    assert cached.read_bytes() == b"archive-payload"
    assert response.body == b""
