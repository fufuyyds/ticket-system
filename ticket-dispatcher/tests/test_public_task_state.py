from src.json_store import load_json_file, save_json_file
from src.models import AttemptResult
from src import public_task_state


def test_success_result_is_persisted_to_public_task_snapshot(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-1",
        "job_id": "job-1",
        "status": "queued",
        "reason": "",
        "order_id": "",
    }])
    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tasks_path))

    changed = public_task_state.persist_public_task_result(AttemptResult(
        job_id="job-1",
        task_id="utask-1",
        worker_id="worker-1",
        success=True,
        order_id="800123456789",
        reason="ok",
        ts=123.0,
    ))

    task = load_json_file(str(tasks_path), [])[0]
    assert changed is True
    assert task["status"] == "success"
    assert task["reason"] == "ok"
    assert task["order_id"] == "800123456789"
    assert task["success_at"] == 123.0
    assert task["result"]["success"] is True


def test_success_order_id_can_enrich_terminal_success_snapshot(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-enrich",
        "job_id": "job-enrich",
        "status": "success",
        "reason": "ok",
        "order_id": "",
        "success_at": 120.0,
        "result_at": 120.0,
        "result": {
            "job_id": "job-enrich",
            "success": True,
            "order_id": "",
            "reason": "ok",
            "ts": 120.0,
        },
    }])
    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tasks_path))

    changed = public_task_state.persist_public_task_result(AttemptResult(
        job_id="job-enrich",
        task_id="utask-enrich",
        worker_id="worker-1",
        success=True,
        order_id="8001400972637278",
        reason="ok",
        ts=120.0,
    ))

    task = load_json_file(str(tasks_path), [])[0]
    assert changed is True
    assert task["status"] == "success"
    assert task["order_id"] == "8001400972637278"
    assert task["success_at"] == 120.0
    assert task["result"]["order_id"] == "8001400972637278"


def test_non_public_result_does_not_rewrite_snapshot(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{"task_id": "utask-1", "job_id": "job-1"}])
    before = tasks_path.stat().st_mtime_ns
    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tasks_path))

    changed = public_task_state.persist_public_task_result(AttemptResult(
        job_id="unrelated-job",
        worker_id="worker-1",
        success=False,
        reason="sold_out",
    ))

    assert changed is False
    assert tasks_path.stat().st_mtime_ns == before


def test_stale_pause_result_cannot_downgrade_released_terminal_task(
    tmp_path,
    monkeypatch,
):
    tasks_path = tmp_path / "public_tasks.json"
    original = {
        "task_id": "utask-released",
        "job_id": "job-released",
        "status": "terminated",
        "reason": "manual_cloud_release",
        "terminated_at": 100.0,
        "cloud": {
            "instance_id": "i-released",
            "released_at": 101.0,
            "release_reason": "manual",
        },
    }
    save_json_file(str(tasks_path), [original])
    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tasks_path))

    changed = public_task_state.persist_public_task_result(AttemptResult(
        job_id="job-released",
        task_id="utask-released",
        worker_id="worker-released",
        success=False,
        reason="manual_pause",
        ts=99.0,
    ))

    assert changed is False
    assert load_json_file(str(tasks_path), [])[0] == original


def test_success_result_promotes_released_terminal_task(tmp_path, monkeypatch):
    tasks_path = tmp_path / "public_tasks.json"
    save_json_file(str(tasks_path), [{
        "task_id": "utask-released-success",
        "job_id": "job-released-success",
        "status": "terminated",
        "reason": "manual_cloud_release",
        "cloud": {"instance_id": "i-released", "released_at": 101.0},
    }])
    monkeypatch.setattr(public_task_state, "PUBLIC_TASKS_PATH", str(tasks_path))

    changed = public_task_state.persist_public_task_result(AttemptResult(
        job_id="job-released-success",
        task_id="utask-released-success",
        worker_id="worker-released-success",
        success=True,
        order_id="8001406466373112",
        reason="ok",
        ts=102.0,
    ))

    task = load_json_file(str(tasks_path), [])[0]
    assert changed is True
    assert task["status"] == "success"
    assert task["order_id"] == "8001406466373112"


def test_recovered_public_task_uses_original_cloud_task_id():
    record = public_task_state.recovered_public_task_from_success(
        AttemptResult(
            job_id="job-recovery", worker_id="cloud-worker-utask-original",
            success=True, order_id="8001406462169220", ts=123.0,
        ),
        {
            "task_id": "活动名称", "account_id": "bili_1", "owner_admin_id": 4,
            "project_id": 10, "screen_id": 11, "sku_id": 12,
            "buyer_ids": [99], "buyer_names": ["购买人"], "ticket_count": 1,
            "created_at": 100.0,
        },
    )

    assert record["task_id"] == "utask-original"
    assert record["job_id"] == "job-recovery"
    assert record["recovery_source"] == "persisted_success_result"


def test_public_task_repositories_keep_two_thousand_records(tmp_path):
    from src.public_state_repository import JsonPublicTaskRepository, MAX_PUBLIC_TASKS
    from src.postgres_state_repository import PostgresPublicTaskRepository, MAX_PUBLIC_TASKS as POSTGRES_LIMIT

    assert MAX_PUBLIC_TASKS == POSTGRES_LIMIT == 2000
    repository = JsonPublicTaskRepository(str(tmp_path / 'tasks.json'))
    repository.upsert_many([{'task_id': str(index), 'status': 'pending_review'} for index in range(2001)])
    rows = repository.snapshot()
    assert len(rows) == 2000 and rows[0]['task_id'] == '1' and rows[-1]['task_id'] == '2000'

    class FakeConnection:
        def execute(self, query, parameters):
            assert 'DELETE FROM runtime_public_tasks' in query
            assert parameters == (1999,)

    PostgresPublicTaskRepository._trim(FakeConnection())
