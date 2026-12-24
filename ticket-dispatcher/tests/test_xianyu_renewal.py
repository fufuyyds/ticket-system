"""真实 HTTP Cookie 处理、后台续期、失效恢复和并发重新扫码回归。"""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from src import api
from src.platform import xianyu
from src.platform.xianyu_renewal import renew_web_session


@pytest.fixture
def clock(monkeypatch):
    value = [1_800_000_000]
    monkeypatch.setattr(xianyu.time, "time", lambda: value[0])
    return value


@pytest.fixture
def repository(tmp_path, clock):
    repo = xianyu.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    client = xianyu._client_from_cookie_records([
        {"name": "unb", "value": "fixture-user", "domain": ".goofish.com"},
        {"name": "cookie2", "value": "old", "domain": ".goofish.com"},
    ])
    repo.save_session("测试", "fixture-user", xianyu._cookie_records(client), 7)
    asyncio.run(client.aclose())
    return repo


def wire(monkeypatch, handler):
    factory = xianyu._client_from_cookie_records
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda records: factory(records, transport=transport))


def nav_ok():
    return httpx.Response(200, json={"ret": ["SUCCESS"], "data": {"module": {"base": {"displayName": "测试", "activeSubAccount": "fixture-user"}}}})


def test_restore_cookie_keeps_domain_path_expiry_secure_and_does_not_leak_to_sibling(clock):
    records = [
        {"name": "base", "value": "shared", "domain": ".goofish.com", "path": "/", "expires": clock[0] + 7200, "secure": True},
        {"name": "passport", "value": "private", "domain": "passport.goofish.com", "path": "/newlogin", "secure": True},
        {"name": "expired", "value": "gone", "domain": ".goofish.com", "expires": clock[0] - 1},
        {"name": "foreign", "value": "private", "domain": ".example.com"},
    ]
    client = xianyu._client_from_cookie_records(records)
    restored = {item["name"]: item for item in xianyu._cookie_records(client)}
    assert set(restored) == {"base", "passport"}
    assert restored["base"]["expires"] == clock[0] + 7200
    assert restored["base"]["secure"] is True
    assert restored["passport"]["path"] == "/newlogin"
    request = client.build_request("GET", "https://h5api.m.goofish.com/h5/test/")
    assert "passport=" not in request.headers.get("cookie", "")
    assert not client.build_request("GET", "http://www.goofish.com/").headers.get("cookie")
    asyncio.run(client.aclose())


def test_due_background_renewal_persists_all_steps_and_honors_deletion(repository, clock, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        cookie = request.headers.get("cookie", "")
        if request.url.path.endswith("/hasLogin.do"):
            return httpx.Response(200, headers=[("set-cookie", "cookie2=rotated; Domain=.goofish.com; Path=/; Secure")], json={"content": {"success": True}})
        if request.url.path.endswith("/silentHasLogin.do"):
            assert "cookie2=rotated" in cookie
            return httpx.Response(200, headers=[("set-cookie", "old_key=; Max-Age=0; Domain=.goofish.com; Path=/")], json={"content": {"success": True}})
        if request.url.path.endswith("/setLoginSettings.do"):
            assert "status=0" == request.content.decode()
            return httpx.Response(200, headers=[("set-cookie", "havana_lgc2_77=renewed; Max-Age=2592000; Domain=.goofish.com; Path=/; Secure")], json={"content": {"success": True}})
        return nav_ok()

    wire(monkeypatch, handler)
    clock[0] += 3601
    asyncio.run(xianyu._maintain_sessions_once(repository))
    saved = {c["name"]: c for c in repository.load_cookies(7)}
    assert saved["cookie2"]["value"] == "rotated"
    assert saved["havana_lgc2_77"]["expires"] == clock[0] + 2592000
    assert repository.status(7)["connected"] is True
    assert len(calls) == 4
    asyncio.run(xianyu._maintain_sessions_once(repository))
    assert len(calls) == 4
    with repository._connect() as db:
        row = db.execute("SELECT * FROM xianyu_admin_sessions WHERE owner_admin_id=7").fetchone()
    assert row["renewal_succeeded_at"] == clock[0]
    assert "rotated" not in row["cookies_ciphertext"]


def test_background_verifies_before_status_becomes_pending(repository, clock, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return nav_ok()

    wire(monkeypatch, handler)
    clock[0] += xianyu._SESSION_BACKGROUND_CHECK_SECONDS - 1
    asyncio.run(xianyu._maintain_session_verifications_once(repository))
    assert not calls
    clock[0] += 1

    async def run():
        lock = xianyu._session_operation_lock(repository, 7)
        async with lock:
            await xianyu._maintain_session_verifications_once(repository)
            assert not calls
        await xianyu._maintain_session_verifications_once(repository)
        await xianyu._maintain_session_verifications_once(repository)

    asyncio.run(run())
    assert len(calls) == 1
    assert repository.status(7)["verification_checked_at"] == clock[0]
    clock[0] += xianyu._SESSION_BACKGROUND_CHECK_SECONDS
    assert repository.status(7)["connected"] is True
    assert repository.sessions_due_for_renewal() == []


def test_background_verification_waits_after_transient_failure_and_skips_expired(repository, clock, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        raise httpx.ReadTimeout("fixture", request=request)

    wire(monkeypatch, handler)
    clock[0] += xianyu._SESSION_BACKGROUND_CHECK_SECONDS
    asyncio.run(xianyu._maintain_session_verifications_once(repository))
    assert repository.status(7)["verification_state"] == "pending"
    attempted = len(calls)
    clock[0] += xianyu._SESSION_BACKGROUND_RETRY_SECONDS - 1
    asyncio.run(xianyu._maintain_session_verifications_once(repository))
    assert len(calls) == attempted
    clock[0] += 1
    asyncio.run(xianyu._maintain_session_verifications_once(repository))
    assert len(calls) > attempted
    attempted = len(calls)
    repository.record_session_check(7, "expired")
    clock[0] += xianyu._SESSION_BACKGROUND_RETRY_SECONDS
    asyncio.run(xianyu._maintain_session_verifications_once(repository))
    assert len(calls) == attempted


def test_verification_recovers_expired_session_instead_of_requesting_qr(repository, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if "/h5/" in request.url.path:
            if "cookie2=new" in request.headers.get("cookie", ""):
                return nav_ok()
            return httpx.Response(200, json={"ret": ["FAIL_SYS_SESSION_EXPIRED"]})
        return httpx.Response(200, headers={"set-cookie": "cookie2=new; Domain=.goofish.com; Path=/; Secure"}, json={"content": {"success": True}})

    wire(monkeypatch, handler)
    result = asyncio.run(xianyu._check_saved_session(repository, 7, force=True))
    assert result["connected"] is True
    assert any(c["value"] == "new" for c in repository.load_cookies(7))
    assert len(calls) == 5


@pytest.mark.parametrize("failure", ["expired", "timeout", "risk"])
def test_renew_failure_preserves_credentials_and_backs_off(repository, clock, monkeypatch, failure):
    before = repository.load_cookies(7)
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if failure == "timeout":
            raise httpx.ReadTimeout("fixture", request=request)
        if failure == "risk":
            return httpx.Response(412)
        return httpx.Response(200, json={"ret": ["FAIL_SYS_SESSION_EXPIRED"]})

    wire(monkeypatch, handler)
    clock[0] += 3601
    asyncio.run(xianyu._maintain_sessions_once(repository))
    assert repository.load_cookies(7) == before
    assert repository.status(7)["verification_state"] == ("expired" if failure == "expired" else "pending")
    count = len(calls)
    clock[0] += 60
    asyncio.run(xianyu._maintain_sessions_once(repository))
    assert len(calls) == count
    clock[0] += 241
    asyncio.run(xianyu._maintain_sessions_once(repository))
    assert len(calls) > count
    with repository._connect() as db:
        row = db.execute("SELECT renewal_next_at, renewal_failure_count FROM xianyu_admin_sessions WHERE owner_admin_id=7").fetchone()
    assert row["renewal_failure_count"] == 2
    assert row["renewal_next_at"] == clock[0] + 600


def test_inflight_renewal_cannot_overwrite_new_qr_login(repository, clock, monkeypatch):
    new = [{"name": "cookie2", "value": "new-login", "domain": ".goofish.com"}]

    def handler(request):
        if request.url.path.endswith("/hasLogin.do"):
            repository.save_session("新登录", "new-user", new, 7)
        if "/h5/" in request.url.path:
            return nav_ok()
        return httpx.Response(200, headers={"set-cookie": "cookie2=old-rotation; Domain=.goofish.com; Path=/"}, json={})

    wire(monkeypatch, handler)
    clock[0] += 3601
    asyncio.run(xianyu._maintain_sessions_once(repository))
    assert repository.load_cookies(7) == new
    assert repository.status(7)["account_name"] == "新登录"
    assert repository.status(7)["connected"] is True


def test_actual_application_lifecycle_starts_and_cancels_maintenance(monkeypatch):
    events = []

    async def maintain():
        events.append("started")
        try:
            await asyncio.Event().wait()
        finally:
            events.append("stopped")

    @asynccontextmanager
    async def core(_app):
        yield

    monkeypatch.setattr(xianyu, "_session_maintenance_loop", maintain, raising=False)
    monkeypatch.setattr(api, "_pending_routers", [xianyu.router])
    monkeypatch.setattr(api, "_original_lifespan", core)
    monkeypatch.setattr(api, "_install_dashboard_routes", lambda _app: None)
    from fastapi import FastAPI
    app = FastAPI(lifespan=api._lifespan_with_routers)

    async def run():
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0)
            assert events == ["started"]
        assert events == ["started", "stopped"]

    asyncio.run(run())


def test_revenue_query_recovers_then_retries_only_expired_orders(repository, monkeypatch):
    order_id = "3316528560039024990"
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if "/h5/" in request.url.path:
            return nav_ok()
        return httpx.Response(200, headers={"set-cookie": "cookie2=new; Domain=.goofish.com; Path=/; Secure"}, json={})

    wire(monkeypatch, handler)
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {order_id: 7})
    queries = []

    async def price(client, requested_id):
        queries.append(requested_id)
        if xianyu._cookie_value(client, "cookie2") != "new":
            raise xianyu.XianyuSessionExpired("fixture expired")
        return {"order_id": requested_id, "amount_cents": 8000, "status_text": "交易成功"}

    monkeypatch.setattr(xianyu, "_fetch_order_price", price)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 7, "role": "admin"}))
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": [order_id]}, request))
    assert result["session"]["connected"] is True
    assert result["orders"][0]["amount_cents"] == 8000
    assert "error" not in result["orders"][0]
    assert queries == [order_id, order_id]
    assert len(calls) == 5


def test_queries_do_not_delay_hourly_renewal_and_schedule_survives_reopen(repository, clock):
    cookies = repository.load_cookies(7)
    clock[0] += 3590
    repository.save_session("测试", "fixture-user", cookies, 7, expected_cookies=cookies)
    clock[0] += 11
    reopened = xianyu.XianyuRepository(repository.db_path, secret=b"x" * 32)
    assert reopened.sessions_due_for_renewal() == [7]
    assert reopened.claim_session_renewal(7, cookies) is True
    assert repository.claim_session_renewal(7, cookies) is False
    assert repository.claim_session_renewal(7, cookies, recovery=True) is False


def test_order_specific_expiry_does_not_invalidate_verified_account(repository, monkeypatch):
    order_id = "3316528560039024990"
    wire(monkeypatch, lambda _request: nav_ok())
    monkeypatch.setattr(xianyu, "_repository", lambda: repository)
    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {order_id: 7})

    async def unavailable(_client, _order_id):
        raise xianyu.XianyuSessionExpired("fixture order-only expiry")

    monkeypatch.setattr(xianyu, "_fetch_order_price", unavailable)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 7, "role": "admin"}))
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": [order_id]}, request))
    assert result["session"]["connected"] is True
    assert "该订单暂时无法读取" in result["orders"][0]["error"]
    assert "重新扫码" not in result["orders"][0]["error"]


@pytest.mark.parametrize("header", [
    "havana_lgc2_77=; Max-Age=0; Domain=.goofish.com; Path=/",
    "havana_lgc2_77=old; Max-Age=0; Domain=passport.goofish.com; Path=/",
    "irrelevant=anything; Domain=.goofish.com; Path=/",
])
def test_cookie_deletion_or_unrelated_cookie_is_not_long_login_success(header):
    def handler(request):
        return httpx.Response(200, headers={"set-cookie": header} if request.url.path.endswith("/setLoginSettings.do") else {}, json={})

    async def run():
        cookies = httpx.Cookies()
        cookies.set("unb", "fixture", domain=".goofish.com")
        cookies.set("havana_lgc2_77", "old", domain=".goofish.com")
        async with httpx.AsyncClient(cookies=cookies, transport=httpx.MockTransport(handler)) as client:
            assert await renew_web_session(client) is False

    asyncio.run(run())


def test_concurrent_verify_calls_share_cookie_rotation(repository, monkeypatch):
    calls = []

    async def handler(request):
        calls.append(request.url.path)
        await asyncio.sleep(0)
        if "/h5/" in request.url.path:
            if "cookie2=new" in request.headers.get("cookie", ""):
                return nav_ok()
            return httpx.Response(200, json={"ret": ["FAIL_SYS_SESSION_EXPIRED"]})
        return httpx.Response(200, headers={"set-cookie": "cookie2=new; Domain=.goofish.com; Path=/"}, json={})

    wire(monkeypatch, handler)

    async def run():
        results = await asyncio.gather(*(xianyu._check_saved_session(repository, 7, force=True) for _ in range(4)))
        assert all(result["connected"] for result in results)

    asyncio.run(run())
    assert sum(path.endswith("/hasLogin.do") for path in calls) == 1


def test_manual_remove_during_renewal_is_not_undone(repository, clock, monkeypatch):
    def handler(request):
        repository.clear_session(7)
        return nav_ok()

    wire(monkeypatch, handler)
    clock[0] += 3601
    asyncio.run(xianyu._maintain_sessions_once(repository))
    assert repository.status(7)["has_session"] is False


def test_disabled_maintenance_does_not_start_background(monkeypatch):
    monkeypatch.setenv("XIANYU_SESSION_RENEW_ENABLED", "0")

    async def forbidden():
        pytest.fail("关闭开关后不应发起后台续期")

    monkeypatch.setattr(xianyu, "_session_maintenance_loop", forbidden)

    async def run():
        async with xianyu._xianyu_lifespan(None):
            await asyncio.sleep(0)

    asyncio.run(run())
