"""一键关注的目标隔离、扫码凭证保护与真实请求参数测试。"""
import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from src import api
from src.platform import bilibili, bilibili_follow as follow
from src.store import Store


def request(user_id=7, role="agent"):
    return SimpleNamespace(state=SimpleNamespace(admin_user={"id": user_id, "role": role}))


@pytest.fixture
def setup(monkeypatch, tmp_path):
    store = Store(str(tmp_path / "follow.db"))
    monkeypatch.setattr(api, "_store", store)
    monkeypatch.setattr(api, "_account_owner_id", lambda account_id: 7)
    account = SimpleNamespace(uid=101, username="执行账号", cookie={"sess_data": "source-secret", "bili_jct": "csrf-secret"})
    monkeypatch.setattr(bilibili, "_load_account_record", lambda account_id: account)
    follow._qr_sessions.clear()
    follow._following.clear()
    follow._last_follow.clear()
    yield store, account
    store.close()


def client_mock(monkeypatch, handler):
    original = httpx.AsyncClient
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(follow.httpx, "AsyncClient", lambda **kwargs: original(transport=transport, **kwargs))


def test_targets_persist_deduplicate_and_isolate_owners(setup, tmp_path):
    store, _ = setup
    store.save_follow_target(7, "202", "目标")
    store.save_follow_target(7, "202", "更新昵称")
    store.save_follow_target(8, "202", "其他代理")
    assert follow.targets(request())["targets"] == [{"uid": "202", "username": "更新昵称"}]
    reopened = Store(str(tmp_path / "follow.db"))
    assert reopened.list_follow_targets(7) == store.list_follow_targets(7)
    reopened.close()
    follow.remove_target("202", request())
    assert store.list_follow_targets(7) == []
    assert len(store.list_follow_targets(8)) == 1


def test_scan_identifies_target_without_returning_or_storing_cookie(setup, monkeypatch):
    async def qr_gen():
        return {"qrcode_key": "test-key", "qr_data_url": "data:image/png;base64,abc", "url": "https://example.test/qr"}
    async def qr_poll(body):
        return {"status": 0, "cookie": {"SESSDATA": "target-secret", "bili_jct": "target-csrf"}, "uid": "999"}
    monkeypatch.setattr(bilibili, "qr_gen", qr_gen)
    monkeypatch.setattr(bilibili, "qr_poll", qr_poll)
    def handler(req):
        assert req.url.path == "/x/web-interface/nav"
        assert "target-secret" in req.headers["cookie"]
        return httpx.Response(200, json={"code": 0, "data": {"isLogin": True, "mid": 202, "uname": "目标账号"}})
    client_mock(monkeypatch, handler)
    asyncio.run(follow.generate_qr(request()))
    with pytest.raises(HTTPException) as denied:
        asyncio.run(follow.poll_qr({"qrcode_key": "test-key"}, request(8)))
    assert denied.value.status_code == 404
    result = asyncio.run(follow.poll_qr({"qrcode_key": "test-key"}, request()))
    assert result == {"status": 0, "target": {"uid": "202", "username": "目标账号"}}
    assert "secret" not in str(result)
    assert not follow._qr_sessions
    assert "secret" not in str(follow.targets(request()))


def test_expired_qr_and_unconfirmed_scan_do_not_save_targets(setup, monkeypatch):
    follow._qr_sessions["expired"] = {"owner": 7, "expires": 0, "busy": False}
    assert asyncio.run(follow.poll_qr({"qrcode_key": "expired"}, request()))["status"] == 86038
    async def qr_poll(body):
        return {"status": 86090, "message": "请确认", "cookie": {"SESSDATA": "hidden"}}
    monkeypatch.setattr(bilibili, "qr_poll", qr_poll)
    follow._qr_sessions["pending"] = {"owner": 7, "expires": float("inf"), "busy": False}
    result = asyncio.run(follow.poll_qr({"qrcode_key": "pending"}, request()))
    assert result == {"status": 86090, "message": "请确认"}
    assert follow.targets(request())["targets"] == []


def test_follow_uses_source_session_target_and_csrf(setup, monkeypatch):
    store, _ = setup
    store.save_follow_target(7, "202", "目标")
    calls = []
    def handler(req):
        calls.append(req)
        assert req.method == "POST"
        assert str(req.url) == "https://api.bilibili.com/x/relation/modify"
        assert "SESSDATA=source-secret" in req.headers["cookie"]
        assert "bili_jct=csrf-secret" in req.headers["cookie"]
        from urllib.parse import parse_qs
        assert parse_qs(req.content.decode()) == {"fid": ["202"], "act": ["1"], "re_src": ["11"], "csrf": ["csrf-secret"]}
        return httpx.Response(200, json={"code": 0, "message": "0"})
    client_mock(monkeypatch, handler)
    assert asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "202"}, request())) == {"status": "success", "message": "关注成功"}
    assert len(calls) == 1
    assert not follow._following


@pytest.mark.parametrize("user_id,target_owner", [(8, 8), (7, 8)])
def test_cannot_follow_with_other_owners_source_or_target(setup, monkeypatch, user_id, target_owner):
    store, _ = setup
    store.save_follow_target(target_owner, "202", "目标")
    def handler(req):
        pytest.fail("权限不足时不能请求 B站")
    client_mock(monkeypatch, handler)
    with pytest.raises(HTTPException) as denied:
        asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "202"}, request(user_id)))
    assert denied.value.status_code == 404


def test_self_follow_missing_csrf_and_concurrent_request(setup, monkeypatch):
    store, account = setup
    store.save_follow_target(7, "101", "自己")
    store.save_follow_target(7, "202", "目标")
    assert asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "101"}, request()))["status"] == "skipped"
    account.cookie.pop("bili_jct")
    assert asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "202"}, request()))["status"] == "failed"
    account.cookie["bili_jct"] = "csrf"
    follow._following.add("101")
    with pytest.raises(HTTPException) as busy:
        asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "202"}, request()))
    assert busy.value.status_code == 409


@pytest.mark.parametrize("code,message,expected", [(-101, "0", "登录信息已失效"), (-111, "0", "登录信息已失效"), (22003, "目标位于黑名单", "目标位于黑名单"), (-412, "请求被拦截", "请求被拦截")])
def test_bilibili_failures_are_reported_without_false_success(setup, monkeypatch, code, message, expected):
    setup[0].save_follow_target(7, "202", "目标")
    client_mock(monkeypatch, lambda req: httpx.Response(200, json={"code": code, "message": message}))
    result = asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "202"}, request()))
    assert result["status"] == "failed"
    assert expected in result["message"]


def test_network_failure_does_not_leak_credentials_or_retry(setup, monkeypatch):
    setup[0].save_follow_target(7, "202", "目标")
    calls = []
    def handler(req):
        calls.append(req)
        raise httpx.ReadTimeout("source-secret csrf-secret")
    client_mock(monkeypatch, handler)
    result = asyncio.run(follow.execute_follow({"account_id": "bili_101", "target_uid": "202"}, request()))
    assert result["status"] == "failed"
    assert "secret" not in str(result)
    assert len(calls) == 1


@pytest.mark.parametrize("uid", [None, 0, -1, [], "１２３", "x", "9" * 100, str(2**63)])
def test_invalid_target_uid_rejected_before_upstream_request(uid):
    with pytest.raises(HTTPException) as invalid:
        follow._uid(uid)
    assert invalid.value.status_code == 400
