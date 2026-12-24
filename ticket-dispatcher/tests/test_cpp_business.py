from __future__ import annotations

import os
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.api import _admin_api_path, _admin_auth
import src.cpp_business.router as cpp_router
from src.cpp_business.repository import CppRepository
from src.cpp_business.runtime import CppTicketRuntime
from src.platform import xianyu


def _fake_cppticket(path: Path) -> Path:
    path.write_text(
        """#!/usr/bin/env python3
import json
import os
import sys
config = json.load(open('cpp_config.json', encoding='utf-8'))
assert config['cookies']['JSESSIONID'] == 'platform-session'
assert os.environ['LD_PRELOAD'].endswith('author_domain_block.so')
print('=== 配置中已登录 ===', flush=True)
print('=== 请选择 ===', flush=True)
print('1. 选择活动和购票信息', flush=True)
print('输入选择 (1/2/3): ', end='', flush=True)
assert input().strip() == '1'
print('请输入热门活动编号或自定义ID/URL: ', end='', flush=True)
assert input().strip() == '7073'
print('=== 选择票种 ===', flush=True)
print('1. 2      ￥82.00  开票时间: 2026-08-20 12:00:00', flush=True)
print('输入选项编号：', end='', flush=True)
assert input().strip() == '1'
print('=== 请选择购票人（支持多选，用逗号分隔，例如 1,3） ===', flush=True)
print(' 1. 姓名：甲        身份证：310000000000000000', flush=True)
print('请输入选项编号（多个用逗号分隔）：', end='', flush=True)
assert input().strip() == '1'
print('=== 选择通知方式（可多选） ===', flush=True)
print('1. 无通知', flush=True)
assert input().strip() == '1'
print('任务已启动', flush=True)
""",
        encoding="utf-8",
    )
    path.chmod(0o700)
    return path


def _prompting_fake_cppticket(path: Path) -> Path:
    path.write_text(
"""#!/usr/bin/env python3
import json
import sys
from pathlib import Path

config = json.loads(Path('cpp_config.json').read_text(encoding='utf-8'))
assert config['event_id'] == '7073'
assert config['ticket'][0]['ticket_id'] == 6163
assert config['buyer'] == 'buyer-one'
print('\\x1b[93m=== 配置中已有购票数据 ===\\x1b[0m', flush=True)
print('=== 请选择 ===', flush=True)
print('1. 继续抢票', flush=True)
print('输入选择 (1/2/3/4/5): ', end='', flush=True)
answers = [input().strip()]
Path('received.json').write_text(json.dumps(answers, ensure_ascii=False), encoding='utf-8')
print('任务已启动', flush=True)
sys.stdout.write('开票时间为: 2026-08-16 19:00:00, 距离开票还有:\\r')
sys.stdout.flush()
sys.stdout.write('00:04:59\\r')
sys.stdout.flush()
""",
        encoding="utf-8",
    )
    path.chmod(0o700)
    return path


def test_cpp_repository_uses_an_independent_database(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    token = repo.create_session(account)
    session = repo.session(token)
    task = repo.create_task(session, {
        "event_name": "CPP32",
        "session_name": "首日场",
        "ticket_name": "普通票",
        "quantity": 2,
        "buyers": ["甲", "乙"],
        "sale_time": "2026-08-20T12:00",
        "expected_revenue_cents": 1200,
    })

    assert task["task_id"].startswith("cpp-task-")
    assert task["buyers"] == ["甲", "乙"]
    assert repo.tasks({7})[0]["event_name"] == "CPP32"
    assert {row["action"] for row in repo.audits({7})} == {"task_submitted"}
    assert not (tmp_path / "public_tasks.json").exists()
    assert not (tmp_path / "scheduler.db").exists()


def test_cpp_removing_console_task_keeps_audit_snapshot(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    session = repo.session(repo.create_session(account))
    task = repo.create_task(session, {
        "event_id": "100536", "event_name": "COMICUP08",
        "session_name": "2026-08-22", "ticket_name": "普通票",
        "quantity": 2, "buyers": ["甲"], "sale_time": "1786878000000",
    })
    repo.update_task(task["task_id"], "success", "订单已确认", "CPP-ORDER-1")

    assert repo.remove_task(task["task_id"]) is True
    assert repo.tasks({7}) == []
    assert repo.audit_tasks({7}) == [{
        **repo.audit_tasks({7})[0],
        "task_id": task["task_id"],
        "owner_admin_id": 7,
        "event_name": "COMICUP08",
        "status": "success",
        "order_id": "CPP-ORDER-1",
    }]


def test_cpp_task_logs_are_isolated_even_when_tasks_share_one_account(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    session = repo.session(repo.create_session(account))
    first = repo.create_task(session, {"event_name": "活动一", "session_name": "场次一", "ticket_name": "票一"})
    second = repo.create_task(session, {"event_name": "活动二", "session_name": "场次二", "ticket_name": "票二"})

    repo.append_task_logs(first["task_id"], account["account_id"], ["任务一日志"])
    repo.append_task_logs(second["task_id"], account["account_id"], ["任务二日志"])

    assert repo.task_logs(first["task_id"]) == ["任务一日志"]
    assert repo.task_logs(second["task_id"]) == ["任务二日志"]
    repo.clear_task_logs(first["task_id"])
    assert repo.task_logs(first["task_id"]) == []
    assert repo.task_logs(second["task_id"]) == ["任务二日志"]


def test_cpp_countdown_preserves_raw_frames_for_biliticket_style_display_window(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    session = repo.session(repo.create_session(account))
    task = repo.create_task(session, {"event_name": "活动一", "session_name": "场次一", "ticket_name": "票一"})

    repo.append_task_logs(task["task_id"], account["account_id"], ["当前版本CPP-1.0.9", "配置已加载"])
    for second in range(250, 0, -1):
        repo.append_task_logs(task["task_id"], account["account_id"], [
            "开票时间为: 2026-08-16 19:00:00, 距离开票还有:",
            f"00:04:{second % 60:02d}",
        ])

    stored = repo.task_logs(task["task_id"], limit=1000)
    assert stored[:2] == ["当前版本CPP-1.0.9", "配置已加载"]
    assert len(stored) == 502
    assert stored[-2:] == [
        "开票时间为: 2026-08-16 19:00:00, 距离开票还有:",
        "00:04:01",
    ]


def test_cpp_login_cookie_is_encrypted_and_restorable_after_api_restart(tmp_path):
    path = tmp_path / "cpp-only.db"
    key = tmp_path / "cpp-only.key"
    repo = CppRepository(str(path), secret_path=str(key))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_session(account["account_id"], {"JSESSIONID": "private-platform-session"})

    assert b"private-platform-session" not in path.read_bytes()
    restored_repo = CppRepository(str(path), secret_path=str(key))
    cookies = restored_repo.account_session(account["account_id"])
    assert cookies == {"JSESSIONID": "private-platform-session"}

    restored_runtime = CppTicketRuntime(
        str(tmp_path / "missing-until-task-start"), str(tmp_path / "runtime"),
        str(tmp_path / "privacy-blocker"),
    )
    assert restored_runtime.restore_account(
        account["account_id"], account["phone"], "password", cookies,
    ) is True
    assert account["account_id"] in restored_runtime.active_account_ids()


def test_cpp_restore_does_not_create_runtime_directories(tmp_path):
    runtime_root = tmp_path / "runtime"

    for index in range(20):
        runtime = CppTicketRuntime(
            str(tmp_path / "missing-until-task-start"), str(runtime_root),
            str(tmp_path / "privacy-blocker"),
        )
        assert runtime.restore_account(
            f"cpp-{index}", "13800138000", "restored",
            {"JSESSIONID": f"session-{index}"},
        ) is True

    assert list(runtime_root.iterdir()) == []


def test_cpp_public_task_query_uses_bound_phone_without_login_session(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    session = repo.session(repo.create_session(account))
    created = repo.create_task(session, {
        "event_name": "CPP32",
        "session_name": "首日场",
        "ticket_name": "普通票",
        "quantity": 1,
        "buyers": ["甲"],
        "sale_time": "2026-08-20T12:00",
    })
    monkeypatch.setattr(cpp_router, "repository", repo)

    result = cpp_router.public_query_tasks({"phone": "13800138000"})
    empty = cpp_router.public_query_tasks({"phone": "13900139000"})

    assert [item["task_id"] for item in result["tasks"]] == [created["task_id"]]
    assert empty == {"tasks": []}
    assert result["tasks"][0]["buyers"] == ["甲"]
    assert result["tasks"][0]["xianyu_order_id"] == ""
    assert not ({"phone", "account_id", "owner_admin_id"} & result["tasks"][0].keys())


def test_cpp_public_submit_accepts_any_nonempty_xianyu_order_number(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    token = repo.create_session(account)
    monkeypatch.setattr(cpp_router, "repository", repo)

    result = cpp_router.public_submit({
        "token": token,
        "event_name": "CPP32",
        "session_name": "2026-08-22",
        "ticket_name": "普通票",
        "quantity": 1,
        "buyers": ["甲"],
        "xianyu_order_id": "111",
    })

    assert result["status"] == "ok"
    assert result["task"]["xianyu_order_id"] == "111"


def test_cpp_resubmit_same_config_only_updates_xianyu_order(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    token = repo.create_session(account)
    monkeypatch.setattr(cpp_router, "repository", repo)
    first = cpp_router.public_submit({
        "token": token,
        "event_id": "100536",
        "event_name": "COMICUP08",
        "session_name": "2026-08-22",
        "ticket_name": "普通票",
        "quantity": 1,
        "buyers": ["甲"],
        "xianyu_order_id": "111",
    })
    repo.update_task(first["task"]["task_id"], "running", "正在抢票")

    result = cpp_router.public_submit({
        "token": token,
        "event_id": "100536",
        "event_name": "COMICUP08",
        "session_name": "2026-08-22",
        "ticket_name": "普通票",
        "quantity": 1,
        "buyers": ["甲"],
        "xianyu_order_id": "222",
    })
    tasks = repo.tasks({7}, account["account_id"])

    assert result["updated"] is True
    assert result["message"] == "已更新上一个抢票申请的闲鱼订单号"
    assert len(tasks) == 1
    assert tasks[0]["task_id"] == first["task"]["task_id"]
    assert tasks[0]["xianyu_order_id"] == "222"
    assert tasks[0]["status"] == "running"
    assert tasks[0]["status_message"] == "正在抢票"


def test_cpp_resubmit_changed_ticket_creates_new_application(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    token = repo.create_session(account)
    monkeypatch.setattr(cpp_router, "repository", repo)
    common = {
        "token": token, "event_id": "100536", "event_name": "COMICUP08",
        "session_name": "2026-08-22", "quantity": 1, "buyers": ["甲"],
    }
    cpp_router.public_submit({**common, "ticket_name": "普通票", "xianyu_order_id": "111"})

    result = cpp_router.public_submit({**common, "ticket_name": "VIP票", "xianyu_order_id": "222"})

    assert result.get("updated") is not True
    assert len(repo.tasks({7}, account["account_id"])) == 2


def test_cpp_resubmit_same_name_but_different_buyer_id_creates_new_application(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    token = repo.create_session(account)
    monkeypatch.setattr(cpp_router, "repository", repo)
    common = {
        "token": token, "event_id": "100536", "event_name": "COMICUP08",
        "session_name": "2026-08-22", "ticket_name": "普通票", "quantity": 1,
    }
    cpp_router.public_submit({
        **common, "buyers": ["同名购买人"], "buyer_ids": ["buyer-1"], "xianyu_order_id": "111",
    })

    result = cpp_router.public_submit({
        **common, "buyers": ["同名购买人"], "buyer_ids": ["buyer-2"], "xianyu_order_id": "222",
    })

    assert result.get("updated") is not True
    assert len(repo.tasks({7}, account["account_id"])) == 2


def test_cpp_public_update_uses_official_ticket_and_account_buyers(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [
        {"id": "buyer-1", "name": "甲", "tel": "13800138000", "personal_id": "310101199001011234"},
        {"id": "buyer-2", "name": "乙", "tel": "13900139000", "personal_id": "310101199101011234"},
    ])
    token = repo.create_session(repo.account(account["account_id"]))
    session = repo.session(token)
    created = repo.create_task(session, {
        "event_id": "100536", "event_name": "旧活动", "session_name": "旧场次",
        "ticket_name": "旧票档", "quantity": 1, "buyers": ["甲"],
        "xianyu_order_id": "1", "sale_time": "2026-08-20T12:00",
    })
    repo.update_task(created["task_id"], "running", "旧配置运行中")
    stopped = []
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "stop_task_process", lambda account_id: stopped.append(account_id))
    monkeypatch.setattr(cpp_router.runtime, "event_info", lambda event_id, account_ids: {
        "project_id": event_id,
        "name": "COMICUP08",
        "tickets": [{
            "ticket_id": "ticket-2", "name": "DAY2 普通票", "event_start": "2026-08-23T10:00:00+08:00",
            "sale_start": "2026-08-16T19:00:00+08:00", "purchase_limit": 2,
        }],
    })

    result = cpp_router.public_update_task({
        "token": token,
        "phone": "13800138000",
        "task_id": created["task_id"],
        "event_id": "100536",
        "ticket_id": "ticket-2",
        "buyer_ids": ["buyer-2"],
        "xianyu_order_id": "222",
    })

    task = result["task"]
    assert result["message"] == "上号成功！"
    assert task["event_name"] == "COMICUP08"
    assert task["session_name"] == "2026-08-23"
    assert task["ticket_name"] == "DAY2 普通票"
    assert task["buyers"] == ["乙"]
    assert task["quantity"] == 1
    assert task["xianyu_order_id"] == "222"
    assert task["status"] == "pending"
    assert stopped == [account["account_id"]]


def test_cpp_public_update_non_realname_ticket_needs_quantity_not_buyer(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    token = repo.create_session(repo.account(account["account_id"]))
    created = repo.create_task(repo.session(token), {
        "event_id": "100536", "event_name": "COMICUP08", "session_name": "2026-08-22",
        "ticket_name": "旧票档", "quantity": 1, "buyers": [], "xianyu_order_id": "1",
    })
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "event_info", lambda event_id, account_ids: {
        "project_id": event_id,
        "name": "COMICUP08",
        "realname_auth": False,
        "tickets": [{
            "ticket_id": "ticket-non-realname", "name": "非实名票",
            "event_start": "2026-08-23T10:00:00+08:00", "purchase_limit": 4,
            "realname_auth": False,
        }],
    })

    result = cpp_router.public_update_task({
        "token": token,
        "phone": "13800138000",
        "task_id": created["task_id"],
        "event_id": "100536",
        "ticket_id": "ticket-non-realname",
        "buyer_ids": [],
        "quantity": 2,
        "xianyu_order_id": "222",
    })

    assert result["task"]["buyers"] == []
    assert result["task"]["quantity"] == 2


def test_cpp_public_event_lookup_returns_buyers_for_authorized_session(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [
        {"id": "buyer-1", "name": "甲", "tel": "13800138000", "personal_id": "310101199001011234"},
    ])
    token = repo.create_session(repo.account(account["account_id"]))
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "event_info", lambda event_id, account_ids: {
        "project_id": event_id, "name": "COMICUP08", "tickets": [],
    })

    result = cpp_router.public_event_info("100536", {"token": token})

    assert result["available_buyers"][0]["id"] == "buyer-1"
    assert result["available_buyers"][0]["personal_id"] == "310101199001011234"


def test_cpp_public_event_lookup_uses_queried_phone_without_update_authorization(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [
        {"id": "buyer-1", "name": "甲", "tel": "13800138000", "personal_id": "310101199001011234"},
    ])
    task = repo.create_task(repo.session(repo.create_session(repo.account(account["account_id"]))), {
        "event_id": "100536", "event_name": "COMICUP08", "session_name": "2026-08-22",
        "ticket_name": "普通票", "buyers": ["甲"], "xianyu_order_id": "1",
    })
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "event_info", lambda event_id, account_ids: {
        "project_id": event_id,
        "name": "COMICUP08",
        "tickets": [{"ticket_id": "ticket-1", "name": "普通票", "event_start": "2026-08-22"}],
    })

    result = cpp_router.public_event_info("100536", {
        "phone": "13800138000", "lookup_task_id": task["task_id"],
    })

    assert result["tickets"][0]["ticket_id"] == "ticket-1"
    assert result["available_buyers"][0]["name"] == "甲"


def test_cpp_event_lookup_uses_public_allcpp_endpoint_without_runtime_session(tmp_path, monkeypatch):
    runtime = CppTicketRuntime(str(tmp_path / "missing-cppticket"), str(tmp_path / "runtime"))
    seen = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "ticketMain": {"name": "COMICUP08"},
                "ticketTypeList": [{"ticketTypeId": 11, "ticketName": "普通票", "ticketPrice": 8200}],
            }

    monkeypatch.setattr("src.cpp_business.runtime.httpx.get", lambda url, **kwargs: seen.update(url=url, **kwargs) or Response())

    result = runtime.event_info("7073", {"cpp-account"})

    assert result["name"] == "COMICUP08"
    assert result["tickets"][0]["ticket_id"] == "11"
    assert seen["cookies"] == {}


def test_cpp_public_update_rejects_missing_authorization(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票",
        "buyers": ["甲"], "xianyu_order_id": "1",
    })
    monkeypatch.setattr(cpp_router, "repository", repo)

    with pytest.raises(HTTPException) as denied:
        cpp_router.public_update_task({
            "phone": "13800138000", "task_id": task["task_id"],
        }, SimpleNamespace(cookies={}))

    assert denied.value.status_code == 401


def test_cpp_account_directory_persists_platform_buyers(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    repo.set_account_buyers(account["account_id"], [
        {"id": "buyer-1", "name": "张三", "tel": "13800138000", "personal_id": "310***********1234"},
    ])

    stored = repo.account(account["account_id"])
    assert stored["buyers"] == [{
        "id": "buyer-1", "name": "张三", "tel": "13800138000", "personal_id": "310***********1234",
    }]


def test_cpp_login_uses_platform_api_and_starts_cppticket_only_for_task(tmp_path, monkeypatch):
    binary = _fake_cppticket(tmp_path / "fake-cppticket")
    runtime = CppTicketRuntime(str(binary), str(tmp_path / "runtime"))
    calls = []
    monkeypatch.setattr(
        runtime,
        "_platform_password_login",
        lambda phone, password: calls.append(("password", phone, password)) or {"JSESSIONID": "platform-session"},
    )
    monkeypatch.setattr(
        runtime,
        "_platform_sms_send",
        lambda phone: calls.append(("sms_send", phone)),
    )
    monkeypatch.setattr(
        runtime,
        "_platform_sms_login",
        lambda phone, code: calls.append(("sms_login", phone, code)) or {"JSESSIONID": "platform-session"},
    )

    password_session = runtime.login_password("13800138000", "private-password")
    runtime.bind_account(password_session, "cpp_password")
    assert password_session.process is None
    assert password_session.platform_cookies["JSESSIONID"] == "platform-session"
    assert not (Path(password_session.workdir) / "cpp_config.json").exists()
    assert "private-password" not in "\n".join(runtime.output("cpp_password"))

    sms_session = runtime.begin_sms("13900139000")
    finished = runtime.finish_sms(sms_session.challenge_id, "123456")
    runtime.bind_account(finished, "cpp_sms")
    assert finished.process is None
    assert finished.platform_cookies["JSESSIONID"] == "platform-session"
    assert "123456" not in "\n".join(runtime.output("cpp_sms"))
    assert calls == [
        ("password", "13800138000", "private-password"),
        ("sms_send", "13900139000"),
        ("sms_login", "13900139000", "123456"),
    ]

    message = runtime.execute_task("cpp_password", {
        "event_id": "7073", "event_name": "CPP32", "session_name": "1", "ticket_name": "2",
        "quantity": 1, "buyers": ["甲"], "sale_time": "2026-08-20T12:00",
    })
    assert "任务已启动" in message
    assert password_session.process is not None
    assert (Path(password_session.workdir) / "cpp_config.json").is_file()
    runtime.close_account("cpp_password")
    runtime.close_account("cpp_sms")
    assert not Path(password_session.workdir).exists()
    assert not Path(sms_session.workdir).exists()


def test_cpp_approve_immediately_starts_cppticket_and_enters_running_state(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票",
        "quantity": 1, "buyers": ["甲"], "sale_time": "2026-08-20T12:00",
    })
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one",
    }))
    executed = []

    class InlineThread:
        def __init__(self, target, args, daemon, **_kwargs):
            self.target, self.args, self.daemon = target, args, daemon

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.threading, "Thread", InlineThread)
    monkeypatch.setattr(
        cpp_router.runtime,
        "execute_task",
        lambda account_id, submitted: executed.append((account_id, submitted["task_id"])) or "任务已启动",
    )

    result = cpp_router.admin_task_action(task["task_id"], {"action": "approve"}, request)

    assert result["task"]["status"] == "starting"
    assert executed == [(account["account_id"], task["task_id"])]
    assert repo.task(task["task_id"])["status"] == "running"


def test_cpp_release_stops_task_process_but_preserves_logged_in_account(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票",
        "quantity": 1, "buyers": ["甲"],
    })
    repo.update_task(task["task_id"], "running", "运行中")
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one",
    }))
    stopped = []
    closed = []
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "stop_task_process", stopped.append)
    monkeypatch.setattr(cpp_router.runtime, "close_account", closed.append)

    result = cpp_router.admin_task_action(task["task_id"], {"action": "stop"}, request)

    assert result["task"]["status"] == "stopped"
    assert stopped == [account["account_id"]]
    assert closed == []
    assert repo.account(account["account_id"])["status"] == "online"


def test_cpp_release_removes_the_cpp_task_record_after_releasing_runtime(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票",
        "quantity": 1, "buyers": ["甲"],
    })
    repo.update_task(task["task_id"], "running", "运行中")
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one",
    }))
    stopped = []
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "stop_task_process", stopped.append)

    result = cpp_router.admin_task_action(task["task_id"], {"action": "release"}, request)

    assert result == {"status": "ok", "task_id": task["task_id"], "deleted": True}
    assert stopped == [account["account_id"]]
    assert repo.task(task["task_id"]) == {}
    assert repo.account(account["account_id"])["status"] == "online"


def test_cpp_success_record_can_be_deleted_only_after_cloud_is_released(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    session = repo.session(repo.create_session(account))
    released = repo.create_task(session, {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票", "quantity": 1,
    })
    pending_release = repo.create_task(session, {
        "event_name": "CPP33", "session_name": "次日场", "ticket_name": "VIP票", "quantity": 1,
    })
    repo.update_task_execution(
        released["task_id"], status="success", worker_id="cpp-worker-complete",
        cloud={"instance_id": "i-released", "released_at": 1, "release_reason": "job_success"},
    )
    repo.update_task_execution(
        pending_release["task_id"], status="success", worker_id="cpp-worker-pending",
        cloud={"instance_id": "i-pending"},
    )
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one",
    }))
    monkeypatch.setattr(cpp_router, "repository", repo)

    assert cpp_router.admin_delete_task(released["task_id"], request)["status"] == "ok"
    assert repo.task(released["task_id"]) == {}
    with pytest.raises(HTTPException, match="云服务器尚未释放"):
        cpp_router.admin_delete_task(pending_release["task_id"], request)
    assert repo.task(pending_release["task_id"])["status"] == "success"


def test_cpp_provision_failed_record_can_be_deleted_when_no_cloud_is_active(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票", "quantity": 1,
    })
    repo.update_task(task["task_id"], "provision_failed", "CPP 登录状态已失效")
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one",
    }))
    monkeypatch.setattr(cpp_router, "repository", repo)

    assert cpp_router.admin_delete_task(task["task_id"], request) == {
        "status": "ok", "task_id": task["task_id"],
    }
    assert repo.task(task["task_id"]) == {}
    assert repo.audit_tasks({7})[0]["status"] == "provision_failed"
    assert repo.audits({7})[0]["action"] == "task_deleted"


def test_cpp_cloud_worker_dispatch_keeps_state_in_cpp_repository(tmp_path, monkeypatch):
    from src.cpp_business import cloud_execution
    from src.cpp_business.cloud_provisioning import CppCloudProvisioner

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [{"id": "buyer-1", "name": "甲"}])
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "2026-08-22",
        "ticket_name": "DAY1 VIP票", "quantity": 1, "buyers": ["甲"],
        "sale_time": "1786878000000",
    })
    jobs = []

    class FakeBus:
        def list_workers(self):
            return {cloud_execution._worker_id(task["task_id"]): {"status": "idle"}}

        def push_job(self, job):
            jobs.append(job)

        def publish(self, _event):
            pass

    class FakeClient:
        def __init__(self):
            self.config = SimpleNamespace(worker_boot_timeout=1, redis_port=6379)

        def run_worker_instance(self, **_kwargs):
            return {"instance_id": "i-cpp-only", "program": "cppticket", "bootstrap_mode": "package"}

        def wait_instance_network(self, _instance_id, timeout):
            assert timeout == 90
            return {"public_ip": "203.0.113.9"}

    class InlineThread:
        def __init__(self, target, args, **_kwargs):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    cookies = {"JSESSIONID": "cpp-private-session"}
    repo.set_account_session(account["account_id"], cookies)
    runtime_stub = CppTicketRuntime(runtime_root=str(tmp_path / "runtime"))
    runtime_stub.restore_account(account["account_id"], account["phone"], "password", cookies)
    runtime_stub.event_info = lambda _event_id, _account_ids: {
        "name": "COMICUPG08",
        "tickets": [{
            "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
            "price": 15800, "sale_start": 1786878000000, "realname_auth": True,
        }],
    }
    accepted = cloud_execution.start_task(repo, runtime_stub, task, "agent-seven")

    assert accepted["status"] == "provision_queued"
    assert jobs == []
    monkeypatch.setattr(
        "src.cpp_business.cloud_provisioning.allow_redis_from_ip",
        lambda *_args: {"ok": True},
    )
    provisioner = CppCloudProvisioner(
        repository=repo,
        runtime=runtime_stub,
        bus=FakeBus(),
        concurrency=1,
        client_factory=FakeClient,
        run_instances_limiter=SimpleNamespace(acquire=lambda: None),
    )
    try:
        assert provisioner.provision_task(task["task_id"])["status"] == "worker_booting"
        assert provisioner.dispatch_task(task["task_id"])["status"] == "dispatching"
    finally:
        provisioner.close()

    assert len(jobs) == 1
    assert jobs[0].program == "cppticket"
    assert jobs[0].task_id == task["task_id"]
    assert jobs[0].push_config["cpp_sale_time"] == "1786878000000"
    assert jobs[0].push_config["cpp_ticket"]["ticket_id"] == "6163"
    assert jobs[0].sku_id == 6163
    stored = repo.task(task["task_id"])
    assert stored["status"] == "dispatching"
    assert stored["job_id"] == jobs[0].job_id
    assert stored["cloud"]["instance_id"] == "i-cpp-only"


def test_cpp_cloud_approval_returns_http_202_after_persisting_queue(tmp_path, monkeypatch):
    from fastapi import Response

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP32", "session_name": "首日场", "ticket_name": "普通票",
        "quantity": 1, "buyers": ["甲"],
    })
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one",
    }))
    response = Response()
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(
        cpp_router,
        "_start_task",
        lambda current, _actor: repo.update_task_execution(
            current["task_id"],
            status="provision_queued",
            message="已进入 CPP 云服务器创建队列",
        ),
    )

    result = cpp_router.admin_task_action(
        task["task_id"], {"action": "approve"}, request, response
    )

    assert response.status_code == 202
    assert result["status"] == "accepted"
    assert result["task"]["status"] == "provision_queued"


def test_cpp_realname_job_uses_submitted_buyer_id_and_preflights_worker_config(tmp_path):
    """实名票必须按申请保存的购票人 ID 派发，并能直接生成 Worker 配置。"""
    from src.cpp_business.cloud_execution import _job
    from src.driver.cppticket import cppticket_config

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [
        {"id": "buyer-one", "name": "同名"},
        {"id": "buyer-two", "name": "同名"},
    ])
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "DAY1",
        "ticket_name": "DAY1 VIP票", "quantity": 1, "buyers": ["同名"],
        "buyer_ids": ["buyer-two"], "sale_time": "1786878000000",
    })
    ticket = {
        "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
        "price": 15800, "sale_start": 1786878000000,
        "realname_auth": True, "event_name": "COMICUPG08",
    }

    job = _job(task, repo.account(account["account_id"]), {
        "account_id": account["account_id"], "cookie": {"JSESSIONID": "private"},
    }, "cpp-worker", ticket)

    assert job.buyer_ids == ["buyer-two"]
    assert cppticket_config(job)["buyer"] == "buyer-two"


def test_cpp_server_is_not_created_when_worker_config_preflight_fails(tmp_path, monkeypatch):
    """缺失 cppticket 必需字段时，必须在创建 ECS 前拒绝该申请。"""
    from src.cpp_business import cloud_execution
    from src.cpp_business.cloud_provisioning import CppCloudProvisioner

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [{"id": "buyer-one", "name": "甲"}])
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "DAY1",
        "ticket_name": "DAY1 VIP票", "quantity": 1, "buyers": ["甲"],
        "buyer_ids": ["buyer-one"], "sale_time": "1786878000000",
    })
    created = []

    class FakeClient:
        def __init__(self):
            self.config = SimpleNamespace(worker_boot_timeout=1, redis_port=6379)

        def run_worker_instance(self, **_kwargs):
            created.append(True)
            return {"instance_id": "must-not-exist", "program": "cppticket"}

    runtime_stub = SimpleNamespace(
        account_snapshot=lambda _account_id: {"account_id": account["account_id"], "cookie": {}},
        restore_account=lambda *_args: True,
        event_info=lambda *_args: {"name": "COMICUPG08", "tickets": [{
            "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
            "price": 15800, "sale_start": 1786878000000, "realname_auth": True,
        }]},
    )
    accepted = cloud_execution.start_task(repo, runtime_stub, task, "agent-seven")
    assert accepted["status"] == "provision_queued"
    provisioner = CppCloudProvisioner(
        repository=repo,
        runtime=runtime_stub,
        bus=SimpleNamespace(publish=lambda *_args: None),
        concurrency=1,
        client_factory=FakeClient,
        run_instances_limiter=SimpleNamespace(acquire=lambda: None),
    )
    try:
        failed = provisioner.provision_task(task["task_id"])
    finally:
        provisioner.close()
    assert failed["status"] == "provision_failed"
    assert "JSESSIONID" in failed["status_message"]
    assert created == []


def test_cpp_relaunch_after_released_server_uses_a_new_worker_identity():
    from src.cpp_business.cloud_execution import _worker_id

    task_id = "cpp-task-relaunch"
    assert _worker_id(task_id, 0) != _worker_id(task_id, 1)


def test_cpp_relaunch_replaces_missing_old_ecs_and_dispatches_to_new_worker(tmp_path, monkeypatch):
    from src.cpp_business import cloud_execution
    from src.cpp_business.cloud_provisioning import CppCloudProvisioner

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [{"id": "buyer-1", "name": "甲"}])
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "DAY1",
        "ticket_name": "DAY1 VIP票", "buyers": ["甲"], "sale_time": "1786878000000",
    })
    old_worker = cloud_execution._worker_id(task["task_id"], 0)
    task = repo.update_task_execution(
        task["task_id"], status="dispatch_failed", worker_id=old_worker,
        cloud={"instance_id": "i-deleted", "program": "cppticket"},
    )
    created_workers, jobs = [], []

    class FakeBus:
        def drop_job(self, *_args): pass
        def push_signal(self, *_args): pass
        def forget_worker(self, *_args): pass
        def publish(self, *_args): pass
        def push_job(self, job): jobs.append(job)
        def list_workers(self):
            return {created_workers[-1]: {"status": "idle"}} if created_workers else {}

    class FakeClient:
        def __init__(self): self.config = SimpleNamespace(worker_boot_timeout=1, redis_port=6379)
        def delete_instance(self, *_args, **_kwargs):
            raise RuntimeError("InvalidInstanceId.NotFound The specified InstanceId does not exist")
        def run_worker_instance(self, **kwargs):
            created_workers.append(kwargs["worker_id"])
            return {"instance_id": "i-new", "program": "cppticket"}
        def wait_instance_network(self, *_args, **_kwargs): return {"public_ip": "203.0.113.10"}

    class InlineThread:
        def __init__(self, target, args, **_kwargs): self.target, self.args = target, args
        def start(self): self.target(*self.args)

    cookies = {"JSESSIONID": "private"}
    repo.set_account_session(account["account_id"], cookies)
    runtime_stub = CppTicketRuntime(runtime_root=str(tmp_path / "runtime"))
    runtime_stub.restore_account(account["account_id"], account["phone"], "password", cookies)
    runtime_stub.event_info = lambda *_args: {"name": "COMICUPG08", "tickets": [{
        "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
        "price": 15800, "sale_start": 1786878000000, "realname_auth": True,
    }]}
    bus = FakeBus()
    accepted = cloud_execution.start_task(repo, runtime_stub, task, "agent-seven")

    assert accepted["status"] == "provision_queued"
    monkeypatch.setattr(
        "src.cpp_business.cloud_provisioning.allow_redis_from_ip",
        lambda *_args: {"ok": True},
    )
    monkeypatch.setattr(
        "src.cpp_business.cloud_provisioning.delete_redis_firewall_for_ip",
        lambda *_args: {"ok": True},
    )
    provisioner = CppCloudProvisioner(
        repository=repo,
        runtime=runtime_stub,
        bus=bus,
        concurrency=1,
        client_factory=FakeClient,
        run_instances_limiter=SimpleNamespace(acquire=lambda: None),
    )
    try:
        assert provisioner.provision_task(task["task_id"])["status"] == "worker_booting"
        assert provisioner.dispatch_task(task["task_id"])["status"] == "dispatching"
    finally:
        provisioner.close()

    assert created_workers == [cloud_execution._worker_id(task["task_id"], 1)]
    assert created_workers[0] != old_worker
    assert repo.task(task["task_id"])["cloud"]["instance_id"] == "i-new"
    assert repo.task(task["task_id"])["status"] == "dispatching"
    assert len(jobs) == 1


def test_cpp_cloud_instance_stop_and_start_reuses_server_then_redispatches(tmp_path, monkeypatch):
    from src.cpp_business import cloud_execution

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_buyers(account["account_id"], [{"id": "buyer-1", "name": "甲"}])
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "DAY1",
        "ticket_name": "DAY1 VIP票", "buyers": ["甲"], "sale_time": "1786878000000",
    })
    worker_id = cloud_execution._worker_id(task["task_id"])
    task = repo.update_task_execution(
        task["task_id"], status="running", worker_id=worker_id, job_id="cpp-job-old",
        cloud={"instance_id": "i-cpp-power", "public_ip": "203.0.113.20", "program": "cppticket"},
    )
    calls, jobs = [], []

    class FakeBus:
        def drop_job(self, worker, job): calls.append(("drop", worker, job))
        def push_signal(self, signal): calls.append(("signal", signal.signal))
        def forget_worker(self, worker): calls.append(("forget", worker))
        def list_workers(self): return {worker_id: {"status": "idle"}}
        def push_job(self, job): jobs.append(job)
        def publish(self, _event): pass

    class FakeClient:
        def __init__(self): self.config = SimpleNamespace(worker_boot_timeout=1, redis_port=6379)
        def stop_instance(self, instance_id, **kwargs):
            calls.append(("stop", instance_id, kwargs))
            return {"request_id": "stop-request"}
        def start_instance(self, instance_id):
            calls.append(("start", instance_id))
            return {"request_id": "start-request"}
        def wait_instance_status(self, instance_id, expected, timeout):
            calls.append(("wait", instance_id, tuple(sorted(expected)), timeout))
            return {"instance_status": "Stopped", "stopped_mode": "StopCharging"} if "Stopped" in expected else {"instance_status": "Running"}
        def wait_instance_network(self, instance_id, timeout):
            calls.append(("network", instance_id, timeout))
            return {"public_ip": "203.0.113.21"}

    class InlineThread:
        def __init__(self, target, args, **_kwargs): self.target, self.args = target, args
        def start(self): self.target(*self.args)

    runtime_stub = SimpleNamespace(
        account_snapshot=lambda _id: {"account_id": account["account_id"], "cookie": {"JSESSIONID": "private"}},
        event_info=lambda *_args: {"name": "COMICUPG08", "tickets": [{
            "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
            "price": 15800, "sale_start": 1786878000000, "realname_auth": True,
        }]},
    )
    monkeypatch.setattr(cloud_execution, "_bus", lambda: FakeBus())
    monkeypatch.setattr(cloud_execution, "AliyunEcsClient", FakeClient)
    monkeypatch.setattr(cloud_execution, "AliyunConfig", SimpleNamespace(from_env=lambda: SimpleNamespace(redis_port=6379)))
    monkeypatch.setattr(cloud_execution, "allow_redis_from_ip", lambda *_args: {"ok": True})
    monkeypatch.setattr(cloud_execution, "delete_redis_firewall_for_ip", lambda *_args: {"ok": True})
    monkeypatch.setattr(cloud_execution.threading, "Thread", InlineThread)

    stopping = cloud_execution.stop_instance(repo, task)

    assert stopping["status"] == "instance_stopping"
    stopped = repo.task(task["task_id"])
    assert stopped["status"] == "instance_stopped"
    assert stopped["job_id"] == ""
    assert stopped["cloud"]["instance_id"] == "i-cpp-power"
    assert stopped["cloud"]["instance_state"] == "stopped"

    starting = cloud_execution.start_instance(repo, runtime_stub, stopped, "agent-seven")

    assert starting["status"] == "instance_starting"
    resumed = repo.task(task["task_id"])
    assert resumed["status"] == "dispatching"
    assert resumed["cloud"]["instance_id"] == "i-cpp-power"
    assert resumed["cloud"]["public_ip"] == "203.0.113.21"
    assert len(jobs) == 1
    assert jobs[0].program == "cppticket"
    assert any(call[0] == "stop" for call in calls)
    assert any(call[0] == "start" for call in calls)


@pytest.mark.parametrize(("status", "event_job", "expected"), [
    ("success", "current-job", "success"),
    ("failed", "current-job", "failed"),
    ("terminated", "current-job", "terminated"),
    ("dispatching", "previous-job", "dispatching"),
    ("dispatching", "current-job", "running"),
])
def test_cpp_replayed_start_does_not_replace_newer_task_state(tmp_path, status, event_job, expected):
    from src.cpp_business.cloud_execution import handle_worker_event

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP", "session_name": "首日场", "ticket_name": "普通票",
    })
    task_id = task["task_id"]
    repo.update_task_execution(task_id, status=status, worker_id="cpp-worker", job_id="current-job")
    assert handle_worker_event(repo, {"type": "job_started", "task_id": task_id,
                                      "worker_id": "cpp-worker", "job_id": event_job})
    saved = repo.task(task_id)
    assert saved["status"] == expected
    assert saved["job_id"] == "current-job"


def test_cpp_worker_result_does_not_write_b_business_state(tmp_path, monkeypatch):
    from src.cpp_business import cloud_execution
    from src.models import AttemptResult

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "2026-08-22",
        "ticket_name": "DAY1 VIP票", "quantity": 1, "buyers": ["甲"],
    })
    repo.update_task_execution(
        task["task_id"], status="running", worker_id="cpp-cloud-one", job_id="cpp-job-one",
        cloud={"instance_id": "i-cpp-only"},
    )
    released = []

    def fake_release(repository, submitted, *, reason):
        released.append((submitted["task_id"], reason))
        cloud = dict(submitted.get("cloud") or {})
        cloud["released_at"] = 1
        return repository.update_task_execution(
            submitted["task_id"], status="stopped", worker_id=submitted["worker_id"],
            job_id=submitted["job_id"], cloud=cloud,
        )

    monkeypatch.setattr(cloud_execution, "release_task", fake_release)
    result = AttemptResult(
        job_id="cpp-job-one", task_id=task["task_id"], worker_id="cpp-cloud-one",
        success=True, order_id="CPP-ORDER-1", reason="ok",
    )

    assert cloud_execution.handle_result(repo, result) is True
    stored = repo.task(task["task_id"])
    assert stored["status"] == "success"
    assert stored["order_id"] == "CPP-ORDER-1"
    assert stored["cloud"]["released_at"] == 1
    assert released == [(task["task_id"], "job_success")]


def test_late_cpp_success_on_released_task_remains_visible_to_refund_checks(tmp_path):
    from src.cpp_business import cloud_execution
    from src.models import AttemptResult

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    order = "1234567890123456"
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_name": "CPP", "session_name": "首日场", "ticket_name": "普通票", "xianyu_order_id": order,
    })
    repo.update_task_execution(task["task_id"], status="terminated", worker_id="cpp-cloud-one", job_id="")
    assert repo.remove_task(task["task_id"])
    assert not repo.refund_tasks([order])[0]["result_success"]

    result = AttemptResult(
        job_id="cpp-job-one", task_id=task["task_id"], worker_id="cpp-cloud-one",
        success=True, order_id="CPP-ORDER-1", reason="ok",
    )
    assert cloud_execution.handle_result(repo, result)
    assert cloud_execution.handle_result(repo, result)
    archived, = repo.audit_tasks({7})
    assert archived["status"] == "success" and archived["order_id"] == "CPP-ORDER-1"
    assert repo.refund_tasks([order])[0]["result_success"]
    assert sum(row["action"] == "task_success" for row in repo.audits({7})) == 1
    assert not repo.task(task["task_id"])


def test_cpp_releasing_a_successful_task_keeps_the_successful_order(tmp_path, monkeypatch):
    """释放云资源是资源状态，不得覆盖已确认的 CPP 成功事实。"""
    from src.cpp_business import cloud_execution

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7079", "event_name": "杭州英雄联盟only3.0", "session_name": "2026-10-17",
        "ticket_name": "日场票", "quantity": 1, "buyers": ["甲"],
    })
    repo.update_task_execution(
        task["task_id"], status="success", message="CPP 抢票成功", order_id="CPP-ORDER-WIN",
        cloud={"release_state": "active"},
    )
    monkeypatch.setattr(cloud_execution, "_bus", lambda: None)

    released = cloud_execution.release_task(repo, repo.task(task["task_id"]), reason="manual")

    assert released["status"] == "success"
    assert released["order_id"] == "CPP-ORDER-WIN"
    assert released["cloud"]["release_state"] == "released"


def test_cpp_audit_tasks_use_task_success_time_for_order_timeline(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7079", "event_name": "杭州英雄联盟only3.0", "session_name": "2026-10-17",
        "ticket_name": "日场票", "quantity": 1, "buyers": ["甲"],
    })
    repo.update_task(task["task_id"], "success", "CPP 抢票成功", "CPP-ORDER-WIN")
    repo.audit(7, "CPP Worker", "task_success", "task", task["task_id"], "CPP-ORDER-WIN")
    with repo.connect() as db:
        db.execute("UPDATE cpp_audit SET created_at=? WHERE target_id=? AND action='task_success'", (1786850882.5, task["task_id"]))

    audit_task = next(item for item in repo.audit_tasks({7}) if item["task_id"] == task["task_id"])

    assert audit_task["success_at"] == 1786850882.5


def test_cpp_success_release_retries_initializing_ecs_and_keeps_success_card(tmp_path, monkeypatch):
    from src.cpp_business import cloud_execution
    from src.models import AttemptResult

    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    task = repo.create_task(repo.session(repo.create_session(account)), {
        "event_id": "7073", "event_name": "COMICUPG08", "session_name": "2026-08-22",
        "ticket_name": "DAY1 VIP票", "quantity": 1, "buyers": ["甲"],
    })
    repo.update_task_execution(
        task["task_id"], status="running", worker_id="cpp-cloud-retry", job_id="cpp-job-retry",
        cloud={"instance_id": "i-cpp-retry"},
    )
    attempts = []

    def fake_release(repository, submitted, *, reason):
        attempts.append(reason)
        if len(attempts) == 1:
            raise RuntimeError("IncorrectInstanceStatus.Initializing")
        cloud = dict(submitted.get("cloud") or {})
        cloud.update({"released_at": 1, "release_reason": reason, "release_state": "released"})
        return repository.update_task_execution(
            submitted["task_id"], status="terminated", worker_id=submitted["worker_id"],
            job_id="", cloud=cloud,
        )

    class InlineThread:
        def __init__(self, target, args, **_kwargs):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(cloud_execution, "release_task", fake_release)
    monkeypatch.setattr(cloud_execution.threading, "Thread", InlineThread)
    monkeypatch.setattr(cloud_execution.time, "sleep", lambda _seconds: None)
    result = AttemptResult(
        job_id="cpp-job-retry", task_id=task["task_id"], worker_id="cpp-cloud-retry",
        success=True, order_id="CPP-ORDER-RETRY", reason="ok",
    )

    assert cloud_execution.handle_result(repo, result) is True

    stored = repo.task(task["task_id"])
    assert attempts == ["job_success", "job_success"]
    assert stored["status"] == "success"
    assert stored["order_id"] == "CPP-ORDER-RETRY"
    assert stored["cloud"]["released_at"] == 1
    assert stored["cloud"]["release_reason"] == "job_success"


def test_cpp_cloud_bootstrap_and_driver_use_isolated_cppticket_runtime(tmp_path, monkeypatch):
    from src.cloud import AliyunConfig, _worker_bootstrap_script
    from src.driver.cppticket import CppTicketDriver
    from src.models import Job

    cfg = AliyunConfig(
        access_key_id="test", access_key_secret="test", redis_host="127.0.0.1",
        bootstrap_url="https://example.test/public/cloud/bootstrap/token.sh",
    )
    script = _worker_bootstrap_script(cfg, "cpp-worker", "cppticket")
    assert "WORKER_PROGRAM=cppticket" in script
    assert "program=cppticket" in script
    assert "CPPTICKET_BINARY=/opt/ticket-system/cppticket1.0.9/analysis/reverse-current/linux/cpp.bin" in script
    assert "CPPTICKET_PRIVACY_BLOCKER=/opt/ticket-system/cppticket1.0.9/analysis/reverse-current/linux/author_domain_block.so" in script
    assert "BILITICKET_BINARY=/opt/ticket-system/biliticket1.3.1" in script

    binary = tmp_path / "cpp.bin"
    blocker = tmp_path / "author_domain_block.so"
    binary.write_bytes(b"binary")
    binary.chmod(0o700)
    blocker.write_bytes(b"blocker")
    monkeypatch.setenv("CPPTICKET_BINARY", str(binary))
    monkeypatch.setenv("CPPTICKET_PRIVACY_BLOCKER", str(blocker))
    monkeypatch.setattr("src.driver.base.RUNTIME_ROOT", str(tmp_path / "runtime"))
    job = Job.build(
        job_id="cpp-job-test", worker_id="cpp-worker", program="cppticket",
        task_id="cpp-task-test", project_id=7073, project_name="COMICUPG08",
        screen_id=0, screen_name="2026-08-22", sku_id=6163, sku_desc="DAY1 VIP票",
        count=1, pay_money=0, deadline=1786878000,
        account={"account_id": "cpp-one", "cookie": {"JSESSIONID": "private"}},
        buyers=[{"id": "buyer-one", "name": "甲"}],
        push_config={
            "cpp_sale_time": "1786878000000",
            "cpp_ticket": {
                "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
                "price": 15800, "sale_start": 1786878000000,
                "realname_auth": True, "event_name": "COMICUPG08",
            },
        },
    )
    driver = CppTicketDriver()
    workdir = Path(driver.prepare(job))
    config = (workdir / "cpp_config.json").read_text(encoding="utf-8")
    assert '"JSESSIONID": "private"' in config
    assert "SESSDATA" not in config
    payload = json.loads(config)
    assert payload["event_id"] == "7073"
    assert payload["ticket"][0]["ticket_id"] == 6163
    assert payload["ticket"][0]["square"] == "DAY1"
    assert payload["buyer"] == "buyer-one"
    assert payload["notice"] == {"noticetype": [1]}


def test_cpp_custom_image_bootstrap_downloads_latest_worker_source_only():
    from src.cloud import AliyunConfig, AliyunEcsClient, _worker_bootstrap_script

    cfg = AliyunConfig(
        access_key_id="test",
        access_key_secret="test",
        redis_host="127.0.0.1",
        bootstrap_url="https://example.test/public/cloud/bootstrap/token.sh",
        cppticket_image_id="m-cppticket",
        cppticket_image_runtime_sha256="binary-sha",
        cppticket_image_blocker_sha256="blocker-sha",
    )

    script = _worker_bootstrap_script(cfg, "cpp-worker-image", "cppticket")

    assert "CPPTICKET_IMAGE_MANIFEST" in script
    assert "binary_sha256=binary-sha" in script
    assert "blocker_sha256=blocker-sha" in script
    assert "/public/cloud/bootstrap/" not in script
    assert "/public/cloud/package/" not in script
    assert "/public/cloud/source/token.tar.gz" in script
    assert "apt-get" not in script
    assert "pip install" not in script
    assert "ExecStart=/usr/bin/python3 main.py worker" in script
    assert AliyunEcsClient(cfg).resolve_image_id("cppticket") == "m-cppticket"


def test_cppticket_package_fallback_uses_sixteen_parallel_parts():
    from src.cloud import local_bootstrap_script

    script = local_bootstrap_script(
        "token",
        "https://example.test",
        "cppticket",
        parallel_parts=16,
    )

    assert "ThreadPoolExecutor(max_workers=part_count)" in script
    assert '"Range": "bytes=0-0"' in script
    assert "'/tmp/ticket-system.tar.xz' 16" in script


def test_cpp_cloud_driver_writes_non_realname_quantity_without_buyer(tmp_path, monkeypatch):
    from src.driver.cppticket import CppTicketDriver, cppticket_config
    from src.models import Job

    binary = tmp_path / "cpp.bin"
    blocker = tmp_path / "author_domain_block.so"
    binary.write_bytes(b"binary")
    binary.chmod(0o700)
    blocker.write_bytes(b"blocker")
    monkeypatch.setenv("CPPTICKET_BINARY", str(binary))
    monkeypatch.setenv("CPPTICKET_PRIVACY_BLOCKER", str(blocker))
    monkeypatch.setattr("src.driver.base.RUNTIME_ROOT", str(tmp_path / "runtime"))
    job = Job.build(
        job_id="cpp-job-non-realname", worker_id="cpp-worker", program="cppticket",
        task_id="cpp-task-non-realname", project_id=7073, project_name="COMICUPG08",
        screen_id=0, screen_name="2026-08-22", sku_id=6163, sku_desc="非实名票",
        count=2, pay_money=0, deadline=1786878000,
        account={"account_id": "cpp-one", "cookie": {"JSESSIONID": "private"}},
        buyers=[],
        push_config={
            "cpp_sale_time": "1786878000000",
            "cpp_ticket": {
                "ticket_id": "6163", "name": "非实名票", "square": "",
                "price": 8200, "sale_start": 1786878000000,
                "realname_auth": False, "event_name": "COMICUPG08",
            },
        },
    )

    workdir = Path(CppTicketDriver().prepare(job))
    payload = json.loads((workdir / "cpp_config.json").read_text(encoding="utf-8"))

    assert payload["ticket"][0]["realnameAuth"] is False
    assert payload["buyer"] == "2"
    assert "count" not in payload

    realname_job = job.model_copy(deep=True)
    realname_job.push_config["cpp_ticket"]["realname_auth"] = True
    with pytest.raises(ValueError, match="有效购票人 ID"):
        cppticket_config(realname_job)


def test_cpp_cloud_driver_uses_event_id_and_cleans_terminal_output(tmp_path, monkeypatch):
    from src.driver.cppticket import CppTicketDriver
    from src.driver._cppticket_interaction import clean_terminal_output
    from src.models import Job

    binary = _prompting_fake_cppticket(tmp_path / "cpp.bin")
    blocker = tmp_path / "author_domain_block.so"
    blocker.write_bytes(b"not-a-real-preload-library")
    monkeypatch.setenv("CPPTICKET_BINARY", str(binary))
    monkeypatch.setenv("CPPTICKET_PRIVACY_BLOCKER", str(blocker))
    monkeypatch.setattr("src.driver.base.RUNTIME_ROOT", str(tmp_path / "runtime"))
    job = Job.build(
        job_id="cpp-job-prompt", worker_id="cpp-worker", program="cppticket",
        task_id="cpp-task-prompt", project_id=7073, project_name="COMICUPG08",
        screen_id=0, screen_name="2026-08-22", sku_id=6163, sku_desc="DAY1 VIP票",
        count=1, pay_money=0, deadline=1786878000,
        account={"account_id": "cpp-one", "cookie": {"JSESSIONID": "private"}},
        buyers=[{"id": "buyer-one", "name": "甲"}],
        push_config={
            "cpp_sale_time": "1786878000000",
            "cpp_ticket": {
                "ticket_id": "6163", "name": "DAY1 VIP票", "square": "DAY1",
                "price": 15800, "sale_start": 1786878000000,
                "realname_auth": True, "event_name": "COMICUPG08",
            },
        },
    )
    driver = CppTicketDriver()
    workdir = Path(driver.prepare(job))
    handle = driver.start(job)
    handle.proc.wait(timeout=3)
    deadline = time.monotonic() + 2
    while not handle.reader_done and time.monotonic() < deadline:
        time.sleep(0.01)

    lines = driver.new_output(handle)
    received = json.loads((workdir / "received.json").read_text(encoding="utf-8"))

    assert received == ["1"]
    assert "输入格式有误" not in "\n".join(lines)
    assert "\x1b" not in "\n".join(lines)
    assert "开票时间为: 2026-08-16 19:00:00, 距离开票还有:\r00:04:59" in lines
    assert "00:04:59" not in lines
    assert clean_terminal_output("\ufffd[93m配置中已有购票数据\ufffd[0m") == "配置中已有购票数据"


def test_cpp_cloud_worker_is_hidden_from_b_business_worker_directory(monkeypatch):
    from src import api as api_module

    bus = SimpleNamespace(list_workers=lambda: {
        "worker-b": {"worker_id": "worker-b", "program": "biliticket", "status": "idle"},
        "cpp-cloud-private": {"worker_id": "cpp-cloud-private", "program": "cppticket", "status": "idle"},
    })
    monkeypatch.setattr(api_module, "_bus", bus)
    monkeypatch.setattr(api_module, "_worker_configs", {})
    monkeypatch.setattr(api_module, "_public_task_snapshot", lambda: [])

    workers = api_module._list_workers_snapshot()

    assert "worker-b" in workers
    assert "cpp-cloud-private" not in workers


def test_orphan_public_worker_is_hidden_from_b_business_worker_directory(monkeypatch):
    from src import api as api_module

    bus = SimpleNamespace(list_workers=lambda: {
        "cloud-worker-old": {"worker_id": "cloud-worker-old", "program": "biliticket", "status": "offline"},
        "public-worker-old": {"worker_id": "public-worker-old", "program": "bhyg", "status": "offline"},
        "worker-b": {"worker_id": "worker-b", "program": "biliticket", "status": "idle"},
    })
    monkeypatch.setattr(api_module, "_bus", bus)
    monkeypatch.setattr(api_module, "_worker_configs", {})
    monkeypatch.setattr(api_module, "_public_task_snapshot", lambda: [])

    workers = api_module._list_workers_snapshot()

    assert "worker-b" in workers
    assert "cloud-worker-old" not in workers
    assert "public-worker-old" not in workers


def test_cpp_task_refuses_to_start_without_matching_privacy_blocker(tmp_path, monkeypatch):
    binary = _fake_cppticket(tmp_path / "fake-cppticket")
    runtime = CppTicketRuntime(
        str(binary),
        str(tmp_path / "runtime"),
        str(tmp_path / "missing-author-domain-block.so"),
    )
    monkeypatch.setattr(
        runtime,
        "_platform_password_login",
        lambda *_args: {"JSESSIONID": "platform-session"},
    )
    session = runtime.login_password("13800138000", "private-password")
    runtime.bind_account(session, "cpp_password")

    try:
        runtime.execute_task("cpp_password", {
            "event_name": "CPP32", "session_name": "1", "ticket_name": "2",
            "quantity": 1, "buyers": ["甲"], "sale_time": "2026-08-20T12:00",
        })
    except Exception as exc:
        assert "作者域名拦截库不存在" in str(exc)
    else:
        raise AssertionError("缺少配套隐私拦截库时不应启动 cppticket 核心")


def test_cpp_sms_send_uses_allcpp_web_api_signature(monkeypatch):
    captured = {}

    class Response:
        text = "SUCCESS:提交成功！"

        def raise_for_status(self):
            return None

    def fake_get(url, **kwargs):
        captured.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr("src.cpp_business.runtime.httpx.get", fake_get)

    CppTicketRuntime._platform_sms_send("13900139000")

    assert captured["url"] == "https://user.allcpp.cn/api/code/phone/web"
    assert captured["params"] == {
        "country": "86",
        "phone": "13900139000",
        "sign": "62a4324575e908232a19a51caf8114fe",
    }


def test_cpp_official_event_payload_is_normalized_for_management_lookup():
    view = CppTicketRuntime._event_view("100536", {
        "result": {
            "ticketMain": {"eventName": "COMICUP 测试活动", "cityName": "上海"},
            "ticketTypeList": [{
                "ticketTypeId": 11,
                "ticketName": "普通票",
                "ticketPrice": 8800,
                "sellStartTime": "2026-08-20 12:00:00",
                "realnameAuth": False,
            }],
        },
    })

    assert view["project_id"] == "100536"
    assert view["name"] == "COMICUP 测试活动"
    assert view["tickets"] == [{
        "ticket_id": "11",
        "name": "普通票",
        "square": "",
        "price": 8800,
        "sale_start": "2026-08-20 12:00:00",
        "sale_end": "",
        "event_start": "",
        "sale_status": "",
        "purchase_limit": 0,
        "remaining": None,
        "realname_auth": False,
    }]
    assert view["realname_auth"] is False


def test_cpp_official_event_payload_keeps_sale_status_and_purchase_limit():
    view = CppTicketRuntime._event_view("7073", {
        "result": {
            "ticketMain": {"eventName": "COMICUPG08"},
            "ticketTypeList": [{
                "ticketTypeId": 11,
                "ticketName": "DAY1 VIP票",
                "ticketPrice": 15800,
                "sellStartTime": 1786878000000,
                "sellEndTime": 1786964400000,
                "ticketGPStartTime": 1787362800000,
                "purchaseNum": 2,
                "remainderNum": 0,
                "realnameAuth": True,
            }],
        },
    })

    assert view["tickets"][0] == {
        "ticket_id": "11",
        "name": "DAY1 VIP票",
        "square": "",
        "price": 15800,
        "sale_start": 1786878000000,
        "sale_end": 1786964400000,
        "event_start": 1787362800000,
        "sale_status": "",
        "purchase_limit": 2,
        "remaining": 0,
        "realname_auth": True,
    }
    assert view["realname_auth"] is True


def test_cpp_official_buyer_payload_is_normalized_for_account_directory():
    buyers = CppTicketRuntime._buyer_view({
        "result": [
            {"purchaserId": 31, "realName": "张三", "mobile": "13800138000", "idCard": "310101199001011234"},
            {"id": "32", "name": "李四"},
        ],
    })

    assert buyers == [
        {"id": "31", "name": "张三", "tel": "13800138000", "personal_id": "310101199001011234"},
        {"id": "32", "name": "李四", "tel": "", "personal_id": ""},
    ]


def test_cpp_official_buyer_payload_accepts_current_lowercase_fields():
    buyers = CppTicketRuntime._buyer_view({
        "result": {
            "list": [{
                "id": 31,
                "realname": "张三",
                "mobile": "13800138000",
                "idcard": "310101199001011234",
            }],
        },
    })

    assert buyers == [{
        "id": "31",
        "name": "张三",
        "tel": "13800138000",
        "personal_id": "310101199001011234",
    }]


def test_cpp_official_profile_payload_uses_real_allcpp_nickname():
    profile = CppTicketRuntime._profile_view({
        "id": 9527,
        "nickname": "我的真实CPP昵称",
        "identity": {"trueName": "不应覆盖公开昵称"},
    })

    assert profile == {
        "user_id": "9527",
        "display_name": "我的真实CPP昵称",
    }


def test_cpp_account_profile_reads_nickname_from_current_user_api(monkeypatch):
    requested = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"id": 9527, "nickname": "我的真实CPP昵称"}

    def fake_get(url, **kwargs):
        requested.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr("src.cpp_business.runtime.httpx.get", fake_get)
    session = SimpleNamespace(platform_cookies={"JSESSIONID": "platform-session"})

    profile = CppTicketRuntime().account_profile(session)

    assert requested["url"] == "https://user.allcpp.cn/rest/my"
    assert profile["display_name"] == "我的真实CPP昵称"


def test_cpp_admin_is_protected_but_cpp_public_is_not_admin_api():
    assert _admin_api_path("/cpp/admin/bootstrap")
    assert not _admin_api_path("/cpp/public/login/password")


def test_cpp_frontend_is_a_separate_entry_and_switches_all_five_titles():
    root = Path(__file__).parents[1] / "dashboard"
    assert (root / "cpp.html").is_file()
    assert "CppPublicPortal" in (root / "src/cpp-main.js").read_text(encoding="utf-8")
    for name in ("WorkerConsole", "AccountPanel", "AuditPanel", "RevenueCenter", "AdminManagement"):
        source = (root / f"src/components/{name}.vue").read_text(encoding="utf-8")
        assert "<PageHeader" in source
    header = (root / "src/components/PageHeader.vue").read_text(encoding="utf-8")
    assert "<BusinessSwitch" in header
    app = (root / "src/App.vue").read_text(encoding="utf-8")
    assert "business.value === 'cpp'" in app
    assert "store.stop()" in app


def test_cpp_frontend_replicates_existing_admin_and_public_information_architecture():
    root = Path(__file__).parents[1] / "dashboard"
    admin = (root / "src/components/CppAdminPage.vue").read_text(encoding="utf-8")
    public = (root / "src/components/CppPublicPortal.vue").read_text(encoding="utf-8")
    assert all(marker in admin for marker in (
        "task-view-card", "campaign-spotlight", "cpp-live-log-panel",
        "cpp-directory-layout", "audit-analytics-grid", "cpp-revenue-workspace",
        "cpp-management-workspace",
    ))
    assert all(marker in public for marker in (
        "login-panel", "authorization-form", "login-tabs", "config-card", "lookup",
    ))
    assert "短信登录" in public and "密码登录" in public
    assert "位购买人已读取" in public
    assert "ALLCPP 平台接口登录会话" not in public
    assert "cppticket 1.0.9（任务启动时）" not in public
    assert "cppticket 1.0.9 独立登录会话" not in public
    assert "useSchedulerStore" in admin
    assert "store.cppSnapshot" in admin
    assert "store.refreshCpp" in admin


def test_cpp_catalog_and_xianyu_order_fields_stay_in_cpp_database(tmp_path):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    session = repo.session(repo.create_session(account))
    task = repo.create_task(session, {
        "event_id": "100536",
        "event_name": "CPP 活动",
        "session_name": "首日场",
        "ticket_name": "普通票",
        "xianyu_order_id": "3316528560039024990",
    })

    created = repo.create_catalog_item("100536", "CPP 用户端活动", created_by=7, now=10)

    assert task["event_id"] == "100536"
    assert task["xianyu_order_id"] == "3316528560039024990"
    assert created["project_id"] == "100536"
    assert repo.catalog() == [created]
    assert not (tmp_path / "public_ticket_catalog.json").exists()


def test_cpp_admin_event_lookup_uses_cpp_runtime_session(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(
        cpp_router.runtime,
        "event_info",
        lambda event_id, account_ids: {
            "project_id": event_id,
            "name": "COMICUP 测试活动",
            "tickets": [{"ticket_id": "11", "name": "普通票"}],
        },
    )
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "username": "root",
        "role": "super_admin",
        "visible_owner_ids": None,
    }))

    result = cpp_router.admin_event_info("100536", request)

    assert result["project_id"] == "100536"
    assert result["name"] == "COMICUP 测试活动"
    assert account["account_id"] in repo.account_ids(None)


def test_cpp_admin_password_login_assigns_account_to_authenticated_owner(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    process_session = SimpleNamespace(phone="13800138000")
    bound = {}
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "login_password", lambda phone, password: process_session)
    monkeypatch.setattr(cpp_router.runtime, "bind_account", lambda session, account_id: bound.update(session=session, account_id=account_id))
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "username": "agent-seven",
        "role": "level_one",
        "visible_owner_ids": [7],
    }))

    result = cpp_router.admin_login_password({"phone": "13800138000", "password": "secret"}, request)

    assert result["account"]["owner_admin_id"] == 7
    assert result["account"]["login_method"] == "password"
    assert bound["session"] is process_session
    assert bound["account_id"] == result["account"]["account_id"]


def test_cpp_public_password_login_assigns_account_to_authorization_owner(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    process_session = SimpleNamespace(phone="13800138000")
    bound = {}
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router, "_public_grant", lambda body, request: {
        "id": 7,
        "username": "agent-seven",
        "grant_id": "grant-public-password",
    })
    monkeypatch.setattr(cpp_router.runtime, "login_password", lambda phone, password: process_session)
    monkeypatch.setattr(cpp_router.runtime, "bind_account", lambda session, account_id: bound.update(session=session, account_id=account_id))
    monkeypatch.setattr(cpp_router.runtime, "account_profile", lambda session: {
        "user_id": "9527", "display_name": "我的真实CPP昵称",
    })
    monkeypatch.setattr(cpp_router.runtime, "account_buyers", lambda session: None)
    request = SimpleNamespace(cookies={})

    result = cpp_router.login_password({
        "authorization_token": "signed-grant",
        "phone": "13800138000",
        "password": "secret",
    }, request)

    assert result["account"]["owner_admin_id"] == 7
    assert result["account"]["login_method"] == "password"
    assert result["account"]["display_name"] == "我的真实CPP昵称"
    assert bound["session"] is process_session
    assert bound["account_id"] == result["account"]["account_id"]


def test_cpp_public_session_returns_buyers_and_event_lookup_is_account_scoped(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "真实账号")
    repo.set_account_buyers(account["account_id"], [
        {"id": "31", "name": "张三", "tel": "13800138000", "personal_id": ""},
        {"id": "32", "name": "李四", "tel": "13900139000", "personal_id": ""},
    ])
    token = repo.create_session(repo.account(account["account_id"]))
    seen = {}
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "active_account_ids", lambda: {account["account_id"]})
    monkeypatch.setattr(cpp_router.runtime, "event_info", lambda event_id, account_ids: seen.update(
        event_id=event_id, account_ids=account_ids,
    ) or {
        "project_id": event_id,
        "name": "COMICUP 测试活动",
        "tickets": [{"ticket_id": "11", "name": "普通票", "price": 8800, "sale_start": "2026-08-20 12:00:00"}],
    })

    session_result = cpp_router.public_session({"token": token})
    event_result = cpp_router.public_event_info("100536", {"token": token})

    assert session_result["account"]["display_name"] == "真实账号"
    assert [buyer["name"] for buyer in session_result["account"]["buyers"]] == ["张三", "李四"]
    assert event_result["tickets"][0]["name"] == "普通票"
    assert seen == {"event_id": "100536", "account_ids": {account["account_id"]}}


def test_cpp_public_page_rejects_database_session_after_runtime_restart(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "真实账号")
    token = repo.create_session(account)
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "active_account_ids", lambda: set())

    try:
        cpp_router.public_session({"token": token})
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 401
        assert "重新登录" in str(getattr(exc, "detail", exc))
    else:
        raise AssertionError("服务重启后不应把仅存于数据库的旧会话显示为已登录")

    assert repo.session(token) == {}


def test_cpp_admin_account_directory_uses_owner_name_buyers_and_live_runtime_status(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    repo.set_account_buyers(account["account_id"], [
        {"id": "31", "name": "张三", "tel": "13800138000", "personal_id": ""},
    ])
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "active_account_ids", lambda: set())
    monkeypatch.setattr(_admin_auth, "owner_names", lambda owner_ids: {7: "代理小王"})
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 1,
        "username": "anon",
        "role": "super_admin",
        "visible_owner_ids": None,
    }))

    result = cpp_router.admin_bootstrap(request)

    row = result["accounts"][0]
    assert row["status"] == "offline"
    assert row["owner_admin_name"] == "代理小王"
    assert row["buyers"] == [{
        "id": "31", "name": "张三", "tel": "13800138000", "personal_id": "",
    }]


def test_cpp_bootstrap_keeps_deleted_console_task_in_audit_data(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    session = repo.session(repo.create_session(account))
    task = repo.create_task(session, {
        "event_name": "COMICUP08", "session_name": "2026-08-22",
        "ticket_name": "普通票", "sale_time": "1786878000000",
    })
    repo.update_task(task["task_id"], "success", "订单已确认", "CPP-ORDER-1")
    repo.remove_task(task["task_id"])
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "active_account_ids", lambda: set())
    monkeypatch.setattr(_admin_auth, "owner_names", lambda owner_ids: {7: "代理小王"})
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 1, "username": "anon", "role": "super_admin", "visible_owner_ids": None,
    }))

    result = cpp_router.admin_bootstrap(request)

    assert result["tasks"] == []
    assert [(item["task_id"], item["order_id"], item["audit_archived"])
            for item in result["audit_tasks"]] == [(task["task_id"], "CPP-ORDER-1", True)]


def test_cpp_admin_account_refresh_and_delete_are_real_owner_scoped_actions(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "refresh_account", lambda account_id: [{
        "id": "31", "name": "张三", "tel": "13800138000", "personal_id": "",
    }])
    closed = []
    monkeypatch.setattr(cpp_router.runtime, "close_account", closed.append)
    owner_request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one", "visible_owner_ids": [7],
    }))
    other_request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 8, "username": "agent-eight", "role": "level_one", "visible_owner_ids": [8],
    }))

    refreshed = cpp_router.admin_account_refresh(account["account_id"], owner_request)
    assert refreshed["account"]["buyers"][0]["name"] == "张三"
    assert refreshed["account"]["status"] == "online"

    try:
        cpp_router.admin_account_delete(account["account_id"], other_request)
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("其他代理不应能删除该 CPP 账号")

    assert cpp_router.admin_account_delete(account["account_id"], owner_request)["status"] == "ok"
    assert closed == [account["account_id"]]
    assert repo.account(account["account_id"]) == {}


def test_cpp_password_account_refresh_renews_missing_session_from_encrypted_password(tmp_path, monkeypatch):
    """密码登录账号的刷新应自动续期 CPP 会话，而不是要求再次人工输入密码。"""
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password", "测试昵称")
    repo.set_account_password(account["account_id"], "private-password")
    monkeypatch.setattr(cpp_router, "repository", repo)

    def session_missing(_account_id):
        raise cpp_router.CppRuntimeError("CPP 登录状态已失效，请重新登录")

    renewed = SimpleNamespace(phone="13800138000", platform_cookies={"JSESSIONID": "renewed-session"})
    seen = {}
    monkeypatch.setattr(cpp_router.runtime, "refresh_account", session_missing)
    monkeypatch.setattr(
        cpp_router.runtime,
        "login_password",
        lambda phone, password: seen.update(phone=phone, password=password) or renewed,
    )
    monkeypatch.setattr(
        cpp_router.runtime,
        "bind_account",
        lambda session, account_id: seen.update(session=session, account_id=account_id),
    )
    monkeypatch.setattr(cpp_router.runtime, "account_profile", lambda _session: {"display_name": "续期昵称"})
    monkeypatch.setattr(cpp_router.runtime, "account_buyers", lambda _session: [
        {"id": "31", "name": "张三", "tel": "13800138000", "personal_id": ""},
    ])
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7, "username": "agent-seven", "role": "level_one", "visible_owner_ids": [7],
    }))

    refreshed = cpp_router.admin_account_refresh(account["account_id"], request)

    assert seen["phone"] == "13800138000"
    assert seen["password"] == "private-password"
    assert seen["account_id"] == account["account_id"]
    assert repo.account_session(account["account_id"])["JSESSIONID"] == "renewed-session"
    assert refreshed["account"]["status"] == "online"
    assert refreshed["account"]["display_name"] == "续期昵称"


def test_cpp_approval_reports_missing_session_without_claiming_server_is_busy(monkeypatch):
    """会话缺失必须返回可操作的 409，而不是被前端当作服务器繁忙。"""
    from src.cpp_business import cloud_execution

    monkeypatch.setattr(cloud_execution, "cloud_enabled", lambda: True)

    def missing_session(*_args, **_kwargs):
        raise cpp_router.CppRuntimeError("CPP 登录状态已失效，请重新登录后再创建抢票服务器")

    monkeypatch.setattr(cloud_execution, "start_task", missing_session)

    with pytest.raises(HTTPException) as raised:
        cpp_router._start_task({"task_id": "cpp-task-session-missing"}, "agent-seven")

    assert raised.value.status_code == 409
    assert "登录状态已失效" in str(raised.value.detail)


def test_cpp_admin_sms_challenge_cannot_be_completed_by_another_owner(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    process_session = SimpleNamespace(challenge_id="sms-admin-challenge", phone="13900139000")
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(cpp_router.runtime, "begin_sms", lambda phone: process_session)
    monkeypatch.setattr(cpp_router.runtime, "finish_sms", lambda challenge_id, code: process_session)
    monkeypatch.setattr(cpp_router.runtime, "bind_account", lambda session, account_id: None)
    owner_request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 7, "username": "agent-seven", "role": "level_one"}))
    other_request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 8, "username": "agent-eight", "role": "level_one"}))

    sent = cpp_router.admin_login_sms_send({"phone": "13900139000"}, owner_request)
    assert sent["challenge_id"] == "sms-admin-challenge"

    try:
        cpp_router.admin_login_sms_verify({"challenge_id": sent["challenge_id"], "code": "123456"}, other_request)
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404
    else:
        raise AssertionError("其他代理不应能完成该 CPP 验证码登录")

    result = cpp_router.admin_login_sms_verify({"challenge_id": sent["challenge_id"], "code": "123456"}, owner_request)
    assert result["account"]["owner_admin_id"] == 7
    assert result["account"]["login_method"] == "sms"


def test_cpp_order_gap_reads_only_cpp_applications(tmp_path, monkeypatch):
    repo = CppRepository(str(tmp_path / "cpp-only.db"))
    account = repo.upsert_account(7, "13800138000", "password")
    session = repo.session(repo.create_session(account))
    repo.create_task(session, {
        "event_id": "100536",
        "event_name": "CPP 活动",
        "session_name": "首日场",
        "ticket_name": "普通票",
        "xianyu_order_id": "3316528560039024990",
    })
    monkeypatch.setattr(cpp_router, "repository", repo)
    monkeypatch.setattr(
        xianyu,
        "admin_public_tasks",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("不应读取 B 站申请")),
    )
    user = {"id": 7, "role": "super_admin", "visible_owner_ids": None}
    request = SimpleNamespace(state=SimpleNamespace(admin_user=user))

    tasks, accounts = xianyu._business_application_tasks("cpp", request, user)

    assert [task["xianyu_order_id"] for task in tasks] == ["3316528560039024990"]
    assert accounts[account["account_id"]]["display_name"].startswith("CPP ")
