"""云抢票实例节省停机与重新启动契约。"""
from __future__ import annotations

from src import api as api_mod
from src.cloud import AliyunConfig, AliyunEcsClient
from src.json_store import save_json_file


def test_aliyun_client_uses_economical_stop_and_start_actions():
    client = AliyunEcsClient(AliyunConfig(
        access_key_id="test-key",
        access_key_secret="test-secret",
        region_id="cn-shanghai",
    ))
    calls = []
    client.request = lambda action, params: calls.append((action, params)) or {
        "RequestId": "request-1"
    }

    client.stop_instance("i-test", economical=True, force=False)
    client.start_instance("i-test")

    assert calls == [
        ("StopInstance", {
            "RegionId": "cn-shanghai",
            "InstanceId": "i-test",
            "ForceStop": "false",
            "StoppedMode": "StopCharging",
        }),
        ("StartInstance", {
            "RegionId": "cn-shanghai",
            "InstanceId": "i-test",
        }),
    ]


def test_admin_stop_instance_clears_job_and_schedules_status_check(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-stop",
        "job_id": "job-running",
        "worker_id": "cloud-worker-stop",
        "status": "running",
        "cloud": {
            "instance_id": "i-stop",
            "public_ip": "203.0.113.10",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    scheduled = []
    monkeypatch.setattr(
        api_mod,
        "_schedule_cloud_instance_stop",
        lambda task_id, instance_id: scheduled.append((task_id, instance_id)),
    )

    class FakeClient:
        def stop_instance(self, instance_id, economical=True, force=False):
            assert (instance_id, economical, force) == ("i-stop", True, False)
            return {"RequestId": "stop-request"}

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeClient)

    signals = []

    class FakeBus:
        @staticmethod
        def drop_job(worker_id, job_id):
            return (worker_id, job_id) == ("cloud-worker-stop", "job-running")

        @staticmethod
        def push_signal(signal):
            signals.append(signal)

        @staticmethod
        def publish(_event):
            return None

        @staticmethod
        def list_workers():
            return {}

    monkeypatch.setattr(api_mod, "_bus", FakeBus())

    response = api_mod.admin_stop_public_task_instance("utask-stop")
    updated = api_mod._public_task_snapshot()[0]

    assert response["status"] == "ok"
    assert updated["status"] == "instance_stopping"
    assert updated["job_id"] == ""
    assert updated["stopped_job_id"] == "job-running"
    assert updated["cloud"]["stop_mode"] == "StopCharging"
    assert signals[0].reason == "manual_instance_stop"
    assert scheduled == [("utask-stop", "i-stop")]


def test_admin_stop_instance_records_manual_termination_before_clearing_job(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-stop-result",
        "label": "无畏契约季后赛",
        "job_id": "job-running-result",
        "worker_id": "cloud-worker-stop-result",
        "status": "running",
        "cloud": {"instance_id": "i-stop-result"},
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_schedule_cloud_instance_stop", lambda *_: None)
    monkeypatch.setattr(api_mod, "_record_admin_operation", lambda *args, **kwargs: None)

    class FakeStore:
        def __init__(self):
            self.results = []

        @staticmethod
        def is_attempt_started(job_id):
            return job_id == "job-running-result"

        @staticmethod
        def get_result(_job_id):
            return None

        @staticmethod
        def get_recent_results(_limit):
            return []

        def record_result(self, result):
            self.results.append(result)
            return True

    store = FakeStore()
    monkeypatch.setattr(api_mod, "_store", store)

    class FakeClient:
        @staticmethod
        def stop_instance(*_args, **_kwargs):
            return {"RequestId": "stop-request"}

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeClient)

    class FakeBus:
        @staticmethod
        def drop_job(*_args):
            return True

        @staticmethod
        def push_signal(_signal):
            return None

        @staticmethod
        def publish(_event):
            return None

        @staticmethod
        def list_workers():
            return {}

    monkeypatch.setattr(api_mod, "_bus", FakeBus())

    api_mod.admin_stop_public_task_instance("utask-stop-result")

    assert len(store.results) == 1
    assert store.results[0].job_id == "job-running-result"
    assert store.results[0].success is False
    assert store.results[0].reason == "manual_instance_stop"


def test_admin_start_instance_waits_for_worker_and_redispatches(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-start",
        "job_id": "",
        "worker_id": "cloud-worker-start",
        "status": "instance_stopped",
        "cloud": {
            "instance_id": "i-start",
            "instance_state": "stopped",
            "stopped_mode": "StopCharging",
        },
    }])
    monkeypatch.setattr(api_mod, "PUBLIC_TASKS_PATH", str(tasks_path))
    monkeypatch.setattr(api_mod, "_store", None)
    monkeypatch.setattr(api_mod, "_bus", None)
    scheduled = []
    monkeypatch.setattr(
        api_mod,
        "_schedule_public_task_dispatch",
        lambda task_id, worker_id, timeout: scheduled.append(
            (task_id, worker_id, timeout)
        ),
    )

    class FakeClient:
        config = type("Config", (), {"worker_boot_timeout": 123})()

        @staticmethod
        def start_instance(instance_id):
            assert instance_id == "i-start"
            return {"RequestId": "start-request"}

    monkeypatch.setattr("src.cloud.AliyunEcsClient", FakeClient)

    response = api_mod.admin_start_public_task_instance("utask-start")
    updated = api_mod._public_task_snapshot()[0]

    assert response["status"] == "ok"
    assert updated["status"] == "instance_starting"
    assert updated["cloud"]["instance_state"] == "starting"
    assert scheduled == [("utask-start", "cloud-worker-start", 123)]
