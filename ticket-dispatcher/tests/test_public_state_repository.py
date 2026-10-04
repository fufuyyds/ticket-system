"""公开任务与登录会话文件仓库的并发行为契约。"""

import threading

from src.json_store import load_json_file, save_json_file
from src.public_state_repository import (
    PublicSessionRepository,
    PublicTaskRepository,
)


def test_task_repository_retains_one_thousand_applications(tmp_path):
    path = tmp_path / "public_tasks.json"
    save_json_file(str(path), [
        {"task_id": f"task-{index:04d}", "status": "pending_review"}
        for index in range(999)
    ])
    repository = PublicTaskRepository(str(path))

    repository.upsert({"task_id": "task-0999", "status": "pending_review"})

    tasks = repository.snapshot()
    assert len(tasks) == 1000
    assert tasks[0]["task_id"] == "task-0000"
    assert tasks[-1]["task_id"] == "task-0999"


def test_task_repository_selects_only_one_accounts_tasks(tmp_path):
    repository = PublicTaskRepository(str(tmp_path / "public_tasks.json"))
    repository.upsert({"task_id": "a-1", "account_id": "bili_1"})
    repository.upsert({"task_id": "b-1", "account_id": "bili_2"})

    selected = repository.account_tasks("bili_1")
    selected[0]["changed"] = True

    assert selected == [{"task_id": "a-1", "account_id": "bili_1", "changed": True}]
    assert repository.find_task("a-1") == {
        "task_id": "a-1",
        "account_id": "bili_1",
    }


def test_concurrent_task_mutations_do_not_overwrite_each_other(tmp_path):
    repository = PublicTaskRepository(str(tmp_path / "public_tasks.json"))
    repository.upsert({"task_id": "task-a", "status": "queued"})
    repository.upsert({"task_id": "task-b", "status": "queued"})
    ready = threading.Barrier(2)

    def update_task(task_id, field):
        ready.wait()

        def mutate(task):
            task[field] = True

        assert repository.mutate_task(task_id, mutate) is True

    threads = [
        threading.Thread(target=update_task, args=("task-a", "cloud_ready")),
        threading.Thread(target=update_task, args=("task-b", "result_ready")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert repository.find_task("task-a") == {
        "task_id": "task-a",
        "status": "queued",
        "cloud_ready": True,
    }
    assert repository.find_task("task-b") == {
        "task_id": "task-b",
        "status": "queued",
        "result_ready": True,
    }


def test_task_remove_reports_whether_a_record_existed(tmp_path):
    repository = PublicTaskRepository(str(tmp_path / "public_tasks.json"))
    repository.upsert({"task_id": "task-a", "status": "queued"})

    assert repository.remove("task-a") is True
    assert repository.find_task("task-a") is None
    assert repository.remove("task-a") is False


def test_task_can_be_found_and_mutated_by_job_id(tmp_path):
    repository = PublicTaskRepository(str(tmp_path / "public_tasks.json"))
    repository.upsert({
        "task_id": "task-a",
        "job_id": "job-a",
        "status": "running",
    })

    def finish(task):
        task["status"] = "success"

    assert repository.mutate_job("job-a", finish) is True
    assert repository.find_job("job-a")["status"] == "success"


def test_worker_mutation_can_skip_terminal_tasks(tmp_path):
    repository = PublicTaskRepository(str(tmp_path / "public_tasks.json"))
    repository.upsert({
        "task_id": "active",
        "worker_id": "worker-a",
        "status": "running",
    })
    repository.upsert({
        "task_id": "terminal",
        "worker_id": "worker-a",
        "status": "success",
    })

    def stop_unless_terminal(task):
        if task["status"] == "success":
            return False
        task["status"] = "stopped"
        return True

    assert repository.mutate_worker(
        "worker-a",
        stop_unless_terminal,
    ) == 1
    assert repository.find_task("active")["status"] == "stopped"
    assert repository.find_task("terminal")["status"] == "success"


def test_only_one_concurrent_transition_can_claim_a_task(tmp_path):
    repository = PublicTaskRepository(str(tmp_path / "public_tasks.json"))
    repository.upsert({
        "task_id": "task-claim",
        "status": "pending_review",
    })
    ready = threading.Barrier(2)
    claims = []

    def claim(worker_id):
        ready.wait()
        claims.append(repository.transition(
            "task-claim",
            expected_statuses={"pending_review"},
            status="provisioning",
            fields={"worker_id": worker_id},
        ))

    threads = [
        threading.Thread(target=claim, args=("worker-a",)),
        threading.Thread(target=claim, args=("worker-b",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    successful = [claim for claim in claims if claim is not None]
    assert len(successful) == 1
    assert successful[0]["status"] == "provisioning"
    assert repository.find_task("task-claim")["worker_id"] in {
        "worker-a",
        "worker-b",
    }


def test_concurrent_session_logins_are_both_preserved(tmp_path):
    repository = PublicSessionRepository(
        str(tmp_path / "public_sessions.json")
    )
    ready = threading.Barrier(2)

    def login(token, uid):
        ready.wait()
        repository.put({
            "token": token,
            "account_id": f"bili_{uid}",
            "uid": uid,
            "last_seen": 100.0,
        })

    threads = [
        threading.Thread(target=login, args=("token-a", 101)),
        threading.Thread(target=login, args=("token-b", 202)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert repository.touch("token-a", now=110.0) == {
        "token": "token-a",
        "account_id": "bili_101",
        "uid": 101,
        "last_seen": 110.0,
    }
    assert repository.touch("token-b", now=120.0) == {
        "token": "token-b",
        "account_id": "bili_202",
        "uid": 202,
        "last_seen": 120.0,
    }


def test_session_touch_coalesces_persistent_heartbeat_writes(tmp_path):
    path = tmp_path / "public_sessions.json"
    repository = PublicSessionRepository(str(path), touch_write_interval=60.0)
    repository.put({
        "token": "token-a",
        "account_id": "bili_101",
        "uid": 101,
        "last_seen": 100.0,
    })

    assert repository.touch("token-a", now=110.0)["last_seen"] == 110.0
    assert load_json_file(str(path), {})["token-a"]["last_seen"] == 100.0

    assert repository.touch("token-a", now=170.0)["last_seen"] == 170.0
    assert load_json_file(str(path), {})["token-a"]["last_seen"] == 170.0


def test_same_account_login_merges_session_and_replaces_old_token(tmp_path):
    repository = PublicSessionRepository(
        str(tmp_path / "public_sessions.json")
    )
    repository.put({
        "token": "old-token",
        "account_id": "public_bili_303",
        "uid": 303,
        "username": "旧名称",
        "profile": {"level": 5},
        "last_seen": 100.0,
    })

    repository.put({
        "token": "new-token",
        "account_id": "bili_303",
        "uid": 303,
        "username": "新名称",
        "last_seen": 200.0,
    })

    assert repository.touch("old-token", now=210.0) is None
    assert repository.touch("new-token", now=220.0) == {
        "token": "new-token",
        "account_id": "bili_303",
        "uid": 303,
        "username": "新名称",
        "profile": {"level": 5},
        "last_seen": 220.0,
    }


def test_concurrent_same_account_logins_are_merged_into_one_session(tmp_path):
    repository = PublicSessionRepository(
        str(tmp_path / "public_sessions.json")
    )
    ready = threading.Barrier(2)

    def login(token, field):
        ready.wait()
        repository.put({
            "token": token,
            "account_id": "public_bili_404",
            "uid": 404,
            field: True,
        })

    threads = [
        threading.Thread(target=login, args=("token-a", "from_a")),
        threading.Thread(target=login, args=("token-b", "from_b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    sessions = [
        session
        for token in ("token-a", "token-b")
        if (session := repository.touch(token, now=300.0)) is not None
    ]
    assert len(sessions) == 1
    assert sessions[0]["account_id"] == "bili_404"
    assert sessions[0]["from_a"] is True
    assert sessions[0]["from_b"] is True


def test_session_revoke_is_atomic_and_idempotent(tmp_path):
    repository = PublicSessionRepository(
        str(tmp_path / "public_sessions.json")
    )
    repository.put({
        "token": "token-a",
        "account_id": "public_bili_303",
        "uid": 0,
        "last_seen": 100.0,
    })

    assert repository.touch("token-a", now=110.0)["account_id"] == "bili_303"
    assert repository.revoke("token-a") is True
    assert repository.touch("token-a", now=120.0) is None
    assert repository.revoke("token-a") is False
