from contextlib import contextmanager

from scripts import run_real_cloud_preparation_batch as batch


def test_batch_snapshot_tracks_all_manifest_tasks_beyond_global_list_limit(monkeypatch):
    run_id = "b-prep-regression"
    task_ids = [f"load-task-{index:03d}" for index in range(400)]
    rows = [
        {
            "data": {
                "task_id": task_id,
                "loadtest_run_id": run_id,
                "status": "worker_booting",
            }
        }
        for task_id in task_ids
    ]

    class FakeConnection:
        def execute(self, query, parameters):
            assert "task_id = ANY" in query
            assert parameters == (task_ids,)
            return self

        def fetchall(self):
            return rows

    class FakePool:
        @contextmanager
        def connection(self):
            yield FakeConnection()

    class TruncatedRepository:
        def list_tasks(self, **_kwargs):
            return [
                {"task_id": f"older-{index}", "loadtest_run_id": "other"}
                for index in range(1000)
            ]

    monkeypatch.setattr(batch, "_pool", lambda: FakePool())
    monkeypatch.setattr(batch, "_repository", lambda: TruncatedRepository())

    snapshot = batch._batch_snapshot({"run_id": run_id, "task_ids": task_ids})

    assert len(snapshot) == 400
    assert set(snapshot) == set(task_ids)

