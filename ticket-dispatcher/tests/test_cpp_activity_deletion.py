"""CPP 活动清理覆盖历史快照，且不删除账号、会话或其他平台的订单。"""
from types import SimpleNamespace
import sqlite3

import pytest
from fastapi import HTTPException

from src import api
from src.cpp_business import router
from src.cpp_business.repository import CppRepository
from src.cpp_business.runtime import CppProcessSession, CppTicketRuntime
from src.platform import xianyu


@pytest.fixture
def state(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp.db"))
    runtime = CppTicketRuntime(binary=str(tmp_path / "unused"), runtime_root=str(tmp_path / "runtime"))
    market = xianyu.XianyuRepository(str(tmp_path / "market.db"), secret=b"t" * 32)
    monkeypatch.setattr(router, "repository", repo)
    monkeypatch.setattr(router, "runtime", runtime)
    monkeypatch.setattr(router, "_bilibili_marketplace_order_ids", lambda: set())
    monkeypatch.setattr(xianyu, "_repository", lambda: market)
    monkeypatch.setattr(api, "_bus", None)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 1, "role": "super_admin", "username": "管理员"}))
    tasks = []
    for number, event in enumerate(["10", "20", "10"]):
        account = repo.upsert_account(1, f"1380013800{number}", "password", "测试账号")
        repo.set_account_buyers(account["account_id"], [{"id": "one", "name": "购买人"}])
        repo.set_account_password(account["account_id"], "saved-password")
        repo.set_account_session(account["account_id"], {"JSESSIONID": "saved-session"})
        token = repo.create_session(account)
        runtime._accounts[account["account_id"]] = CppProcessSession(challenge_id=token, phone=account["phone"], method="password", process=None, workdir=str(tmp_path), account_id=account["account_id"], output="历史输出", platform_cookies={"JSESSIONID": "saved-session"})
        task = repo.create_task(repo.session(token), {"event_id": event, "event_name": "同名活动", "session_name": "场次", "ticket_name": "票档", "buyers": ["购买人"], "xianyu_order_id": f"market-{number}"})
        task = repo.update_task(task["task_id"], "success", order_id=f"ticket-{number}")
        tasks.append(task)
        repo.append_task_logs(task["task_id"], account["account_id"], ["日志"])
        repo.audit(1, "管理员", "task_success", "task", task["task_id"], "订单成功")
        market.save_actual_report(order_id=f"market-{number}", order_owner_admin_id=1, amount_cents=100, evidence_mime="image/png", evidence_name="凭证", evidence_content=b"proof", note="", reporter_admin_id=1, reporter_name="管理员")
    repo.remove_task(tasks[2]["task_id"])
    repo.append_task_logs(tasks[2]["task_id"], tasks[2]["account_id"], ["归档日志"])
    repo.create_catalog_item("10", "同名活动", created_by=1)
    repo.create_catalog_item("20", "同名活动", created_by=1)
    return SimpleNamespace(repo=repo, runtime=runtime, market=market, request=request, tasks=tasks)


def delete(state, key="10"):
    preview = router.admin_activity_deletion_preview(key, state.request)
    return router.admin_delete_activity(key, {"confirmation_token": preview["confirmation_token"]}, state.request)


def test_cpp_cleanup_removes_current_and_archived_information_but_preserves_login(state):
    with state.repo.connect() as db:
        accounts = [dict(row) for row in db.execute("SELECT * FROM cpp_accounts ORDER BY account_id").fetchall()]
        sessions = [dict(row) for row in db.execute("SELECT * FROM cpp_sessions ORDER BY token_hash").fetchall()]
    preview = router.admin_activity_deletion_preview("10", state.request)
    assert preview["counts"]["applications"] == 2
    assert preview["counts"]["cpp_task_logs"] == 2
    result = delete(state)
    assert len(result["task_ids"]) == 2
    assert [task["event_id"] for task in state.repo.audit_tasks(None)] == ["20"]
    assert [item["event_id"] for item in state.repo.catalog()] == ["20"]
    assert state.repo.task_logs(state.tasks[0]["task_id"]) == []
    assert state.repo.task_logs(state.tasks[2]["task_id"]) == []
    assert state.repo.task_logs(state.tasks[1]["task_id"]) == ["日志"]
    assert "market-0" not in state.market.latest_actual_reports(["market-0"])
    assert "market-1" in state.market.latest_actual_reports(["market-1"])
    with state.repo.connect() as db:
        assert [dict(row) for row in db.execute("SELECT * FROM cpp_accounts ORDER BY account_id").fetchall()] == accounts
        assert [dict(row) for row in db.execute("SELECT * FROM cpp_sessions ORDER BY token_hash").fetchall()] == sessions
    assert state.runtime._accounts[state.tasks[0]["account_id"]].output == ""
    assert state.runtime._accounts[state.tasks[1]["account_id"]].output == "历史输出"
    with pytest.raises(HTTPException) as missing:
        router.admin_activity_deletion_preview("10", state.request)
    assert missing.value.status_code == 404


def test_cpp_delete_requires_super_admin_and_unchanged_confirmation(state):
    preview = router.admin_activity_deletion_preview("10", state.request)
    state.repo.append_task_logs(state.tasks[0]["task_id"], state.tasks[0]["account_id"], ["新日志"])
    with pytest.raises(HTTPException) as stale:
        router.admin_delete_activity("10", {"confirmation_token": preview["confirmation_token"]}, state.request)
    assert stale.value.status_code == 409
    state.request.state.admin_user["role"] = "admin"
    for action in [lambda: router.admin_activity_deletion_preview("10", state.request), lambda: router.admin_delete_activity("10", {}, state.request)]:
        with pytest.raises(HTTPException) as forbidden:
            action()
        assert forbidden.value.status_code == 403
    assert len(state.repo.audit_tasks(None)) == 3


@pytest.mark.parametrize("kind", ["running", "cloud", "local_process"])
def test_cpp_delete_blocks_live_processes_and_unreleased_servers(state, kind):
    task = state.tasks[0]
    if kind == "running":
        state.repo.update_task(task["task_id"], "running")
    elif kind == "cloud":
        state.repo.update_task_execution(task["task_id"], status="success", cloud={"instance_id": "i-not-released"})
    else:
        state.runtime._accounts[task["account_id"]].process = SimpleNamespace(poll=lambda: None)
    preview = router.admin_activity_deletion_preview("10", state.request)
    assert preview["can_delete"] is False
    with pytest.raises(HTTPException) as blocked:
        router.admin_delete_activity("10", {"confirmation_token": preview["confirmation_token"]}, state.request)
    assert blocked.value.status_code == 409
    assert len(state.repo.audit_tasks(None)) == 3


def test_cpp_cleanup_preserves_bilibili_shared_marketplace_proof(state, monkeypatch):
    monkeypatch.setattr(router, "_bilibili_marketplace_order_ids", lambda: {"market-0"})
    delete(state)
    assert "market-0" in state.market.latest_actual_reports(["market-0"])


def test_cpp_legacy_activity_without_event_id_is_scoped_by_its_directory_key(state):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from urllib.parse import quote
    task = state.repo.create_task(state.repo.session(state.runtime._accounts[state.tasks[0]["account_id"]].challenge_id), {"event_name": "旧活动/夏日场", "session_name": "场次", "ticket_name": "票档"})
    state.repo.update_task(task["task_id"], "rejected")
    app = FastAPI()
    @app.middleware("http")
    async def authenticate(request, call_next):
        request.state.admin_user = state.request.state.admin_user
        return await call_next(request)
    app.include_router(router.router)
    with TestClient(app) as client:
        path = f"/cpp/admin/activities/{quote('旧活动/夏日场', safe='')}"
        preview = client.get(f"{path}/deletion")
        assert preview.status_code == 200
        deleted = client.post(f"{path}/delete", json={"confirmation_token": preview.json()["confirmation_token"]})
        assert deleted.status_code == 200
    assert state.repo.task(task["task_id"]) == {}
    assert len(state.repo.audit_tasks(None)) == 3


def test_cpp_failure_rolls_back_all_cpp_tables(state, monkeypatch):
    from src.cpp_business import activity_deletion
    original = activity_deletion.scope_for

    # 只在完成确认后的写入阶段注入错误，检验前面几张表的 DELETE 也会回滚。
    from src.activity_deletion import fingerprint

    def injected(*args):
        scope = original(*args)
        scope["filters"]["does_not_exist"] = ("1=1", [])
        return scope

    # 先生成同一计划的令牌，再让真实事务运行到坏 SQL。
    with state.repo.connect() as db:
        scope = injected(state.repo, db, "10")
    monkeypatch.setattr(activity_deletion, "scope_for", injected)
    with pytest.raises(sqlite3.OperationalError):
        state.repo.delete_activity_records("10", fingerprint(scope))
    assert len(state.repo.audit_tasks(None)) == 3
    assert state.repo.task_logs(state.tasks[0]["task_id"]) == ["日志"]
