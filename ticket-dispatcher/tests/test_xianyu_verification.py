"""闲鱼会话有效性与订单查询结果跨刷新保留。"""
import asyncio
import sqlite3
from types import SimpleNamespace

import pytest
from src.platform import xianyu


def request(user_id=7, role="admin"):
    return SimpleNamespace(state=SimpleNamespace(admin_user={"id": user_id, "username": "测试", "role": role}))


@pytest.fixture
def repository(tmp_path):
    return xianyu.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)


def test_legacy_saved_cookie_is_pending_not_verified(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE xianyu_admin_sessions (owner_admin_id INTEGER PRIMARY KEY, account_name TEXT NOT NULL, account_id TEXT NOT NULL DEFAULT '', cookies_ciphertext TEXT NOT NULL, updated_at INTEGER NOT NULL, verified_at INTEGER NOT NULL)")
        db.execute("INSERT INTO xianyu_admin_sessions VALUES (7,'历史账号','10001','private',100,100)")
    repo = xianyu.XianyuRepository(str(path), secret=b"x" * 32)
    assert repo.status(7)["connected"] is False
    assert repo.status(7)["has_session"] is True
    assert repo.status(7)["verification_state"] == "pending"


def test_expired_session_is_visible_without_deleting_cookie(repository, monkeypatch):
    repository.save_session("测试", "10001", [{"name": "cookie2", "value": "fixture"}], 7)
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {"3316528560039024990": 7})
    class Client:
        async def aclose(self): pass
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    async def expired(_client):
        raise xianyu.XianyuSessionExpired("SESSION_EXPIRED")
    monkeypatch.setattr(xianyu, "_verify_account", expired)
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": ["3316528560039024990"]}, request()))
    assert result["session"]["connected"] is False
    assert result["session"]["verification_state"] == "expired"
    assert result["session"]["has_session"] is True
    assert repository.load_cookies(7) is not None
    cached = xianyu.xianyu_cached_revenue_snapshot(request())
    assert cached["orders"][0]["error"] == result["orders"][0]["error"]
    assert "amount_cents" not in cached["orders"][0]


def test_transient_order_error_survives_bootstrap_and_has_retry_cooldown(repository, monkeypatch):
    order_id = "3316528560039024990"
    repository.save_session("测试", "10001", [{"name": "cookie2", "value": "fixture"}], 7)
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {order_id: 7})
    class Client:
        async def aclose(self): pass
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    monkeypatch.setattr(xianyu, "_cookie_records", lambda _client: [{"name": "cookie2", "value": "fixture"}])
    async def verify(_client): return {"account_name": "测试", "account_id": "10001"}
    calls = []
    async def busy(_client, value):
        calls.append(value)
        raise xianyu.XianyuUpstreamError("平台暂时繁忙")
    monkeypatch.setattr(xianyu, "_verify_account", verify)
    monkeypatch.setattr(xianyu, "_fetch_order_price", busy)
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": [order_id]}, request()))
    assert result["orders"][0]["error"] == "平台暂时繁忙"
    assert xianyu.xianyu_cached_revenue_snapshot(request())["orders"][0]["error"] == "平台暂时繁忙"
    asyncio.run(xianyu.xianyu_order_prices({"order_ids": [order_id]}, request()))
    assert calls == [order_id]
    asyncio.run(xianyu.xianyu_order_prices({"order_ids": [order_id], "force": True}, request()))
    assert calls == [order_id, order_id]


def test_successful_query_replaces_previous_error(repository, monkeypatch):
    order_id = "3316528560039024990"
    repository.save_query_error(order_id, "平台繁忙", owner_admin_id=7)
    repository.save_price({"order_id": order_id, "amount_cents": 8000, "status_text": "待发货"})
    price = repository.cached_prices([order_id])[order_id]
    assert "error" not in price
    assert price["status_text"] == "待发货"


def test_session_verification_does_not_overwrite_newer_login(repository):
    old = [{"name": "cookie2", "value": "old"}]
    new = [{"name": "cookie2", "value": "new"}]
    repository.save_session("旧", "1", old, 7)
    repository.save_session("新", "2", new, 7)
    repository.record_session_check(7, "expired", "登录失效", expected_cookies=old)
    assert repository.status(7)["verification_state"] == "valid"
    assert repository.load_cookies(7) == new


def test_verification_expiry_keeps_credentials_and_transient_errors_are_pending(repository, monkeypatch):
    clock = [1000]
    monkeypatch.setattr(xianyu.time, "time", lambda: clock[0])
    cookies = [{"name": "cookie2", "value": "fixture"}]
    repository.save_session("测试", "10001", cookies, 7)
    clock[0] += xianyu._SESSION_CHECK_SECONDS
    assert repository.status(7)["verification_state"] == "pending"
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    class Client:
        async def aclose(self): pass
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    async def busy(_client): raise xianyu.XianyuUpstreamError("平台暂时繁忙")
    monkeypatch.setattr(xianyu, "_verify_account", busy)
    result = asyncio.run(xianyu.xianyu_sessions_verify({}, request()))
    assert result["session"]["connected"] is False
    assert result["session"]["verification_state"] == "pending"
    assert result["session"]["verification_error"] == "平台暂时繁忙"
    assert repository.load_cookies(7) == cookies


def test_verification_endpoint_is_scoped_coalesces_fresh_checks_and_limits_concurrency(repository, monkeypatch):
    clock = [1000]
    monkeypatch.setattr(xianyu.time, "time", lambda: clock[0])
    for owner in range(7, 12):
        repository.save_session("测试", str(owner), [{"name": "owner", "value": str(owner)}], owner, verified=False)
    clock[0] += 61
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    active, maximum, calls = 0, 0, []
    class Client:
        def __init__(self, cookies): self.fixture = cookies
        async def aclose(self): pass
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", Client)
    monkeypatch.setattr(xianyu, "_cookie_records", lambda client: client.fixture)
    async def verify(client):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        calls.append(client.fixture)
        await asyncio.sleep(0.001)
        active -= 1
        return {"account_name": "测试", "account_id": "10001"}
    monkeypatch.setattr(xianyu, "_verify_account", verify)
    result = asyncio.run(xianyu.xianyu_sessions_verify({}, request(role="super_admin")))
    assert maximum == 2
    assert len(calls) == 5
    assert all(item["connected"] for item in result["sessions"])
    asyncio.run(xianyu.xianyu_sessions_verify({}, request(role="super_admin")))
    assert len(calls) == 5
    own = asyncio.run(xianyu.xianyu_sessions_verify({}, request()))
    assert [item["owner_admin_id"] for item in own["sessions"]] == [7]
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        asyncio.run(xianyu.xianyu_sessions_verify({"owner_ids": [8]}, request()))
    assert exc.value.status_code == 404


def test_new_qr_session_bypasses_old_query_failure_cooldown(repository, monkeypatch):
    order_id = "3316528560039024990"
    clock = [1000]
    monkeypatch.setattr(xianyu.time, "time", lambda: clock[0])
    repository.save_session("旧登录", "10001", [{"name": "cookie2", "value": "old"}], 7)
    repository.save_query_error(order_id, "登录已失效", owner_admin_id=7)
    clock[0] += 1
    repository.save_session("新登录", "10001", [{"name": "cookie2", "value": "new"}], 7)
    assert order_id not in repository.cached_prices([order_id])


def test_query_error_does_not_erase_cached_amount_or_manual_report(repository):
    order_id = "3316528560039024990"
    repository.save_price({"order_id": order_id, "amount_cents": 8000, "status_text": "待发货"})
    repository.save_query_error(order_id, "平台繁忙", owner_admin_id=7)
    price = repository.cached_prices([order_id])[order_id]
    assert price["amount_cents"] == 8000
    assert price["stale"] is True
    repository.save_actual_report(order_id=order_id, order_owner_admin_id=7, amount_cents=7000, evidence_mime="", evidence_name="", evidence_content=b"", note="", reporter_admin_id=7, reporter_name="测试")
    effective = xianyu._effective_prices(repository, {order_id: price}, [order_id])[order_id]
    assert effective["amount_cents"] == 7000
    assert effective["xianyu_amount_cents"] == 8000
    assert effective["error"] == "平台繁忙"


def test_cookie_rotation_preserves_query_errors_but_same_second_relogin_resets_them(repository, monkeypatch):
    order_id = "3316528560039024990"
    monkeypatch.setattr(xianyu.time, "time", lambda: 1000)
    old = [{"name": "cookie2", "value": "old"}]
    rotated = [{"name": "cookie2", "value": "rotated"}]
    repository.save_session("测试", "10001", old, 7)
    repository.save_query_error(order_id, "暂时繁忙", owner_admin_id=7)
    repository.save_session("测试", "10001", rotated, 7, expected_cookies=old)
    assert repository.cached_prices([order_id])[order_id]["error"] == "暂时繁忙"
    repository.save_session("测试", "10001", [{"name": "cookie2", "value": "new-login"}], 7)
    assert order_id not in repository.cached_prices([order_id])
    assert repository.save_query_error(order_id, "旧查询的失效响应", owner_admin_id=7, expected_cookies=old) is False
    assert order_id not in repository.cached_prices([order_id])
