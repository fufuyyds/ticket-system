import asyncio
from types import SimpleNamespace

from src import api as api_mod
from src.platform import bilibili as bilibili_mod


def test_agent_team_scope_is_readable_but_only_self_is_manageable():
    level_one = {
        "id": 7,
        "role": "admin",
        "agent_level": 1,
        "visible_owner_ids": [7, 8, 9],
    }
    level_two = {
        "id": 8,
        "role": "admin",
        "agent_level": 2,
        "parent_admin_id": 7,
        "visible_owner_ids": [8],
    }

    assert api_mod._can_access_owner(level_one, 8) is True
    assert api_mod._can_access_owner(level_one, 10) is False
    assert api_mod._owner_query_filter(level_one) is None
    assert api_mod._can_manage_owner(level_one, 7) is True
    assert api_mod._can_manage_owner(level_one, 8) is False
    assert api_mod._can_access_owner(level_two, 8) is True
    assert api_mod._can_access_owner(level_two, 7) is False
    assert api_mod._owner_query_filter(level_two) == 8


def test_account_owner_lookup_reuses_unchanged_account_snapshot(monkeypatch, tmp_path):
    accounts_path = tmp_path / "accounts.yaml"
    accounts_path.write_text("version: 1\n", encoding="utf-8")
    calls = 0

    def load_accounts():
        nonlocal calls
        calls += 1
        return {"bili_42": SimpleNamespace(owner_admin_id=7)}

    monkeypatch.setattr(api_mod, "ACCOUNTS_PATH", str(accounts_path))
    monkeypatch.setattr("src.config.load_accounts", load_accounts)
    api_mod._account_owner_cache_signature = None
    api_mod._account_owner_cache = {}

    assert api_mod._account_owner_id("bili_42") == 7
    assert api_mod._account_owner_id("bili_42") == 7
    assert calls == 1

    accounts_path.write_text("version: 100\n", encoding="utf-8")
    assert api_mod._account_owner_id("bili_42") == 7
    assert calls == 2


def test_account_view_includes_bilibili_bound_phone(monkeypatch):
    account = SimpleNamespace(
        uid=42,
        username="测试账号",
        phone="138*****000",
        program="bhyg",
        buyers=[],
        status="idle",
        cookie={"sess_data": "test"},
        vip_status=1,
        vip_type=2,
        vip_label="年度大会员",
        vip_due_date=0,
        level=6,
        cookie_status="valid",
        cookie_error="",
        cookie_checked_at=0,
        owner_admin_id=7,
        activity_project_id=1004605,
    )
    monkeypatch.setattr("src.config.load_accounts", lambda: {"bili_42": account})

    result = api_mod._read_accounts_public()

    assert result["bili_42"]["phone"] == "138*****000"
    assert result["bili_42"]["level"] == 6
    assert result["bili_42"]["activity_project_id"] == 1004605


def test_account_activity_migration_persists_manual_project_override(monkeypatch):
    saved = []
    events = []
    request = SimpleNamespace(state=SimpleNamespace(admin_user={
        "id": 7,
        "role": "admin",
        "visible_owner_ids": [7],
    }))
    monkeypatch.setattr(api_mod, "_account_owner_id", lambda _account_id: 7)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields",
        lambda account_id, fields: saved.append((account_id, fields)) or True,
    )
    monkeypatch.setattr(
        api_mod,
        "_bus",
        SimpleNamespace(publish=lambda event: events.append(event)),
    )

    result = api_mod.reassign_account_activity(
        "bili_42",
        {"project_id": 1004536},
        request,
    )

    assert result == {
        "status": "ok",
        "account_id": "bili_42",
        "activity_project_id": 1004536,
    }
    assert saved[0][0] == "bili_42"
    assert saved[0][1]["activity_project_id"] == 1004536
    assert saved[0][1]["activity_changed_by"] == 7
    assert saved[0][1]["activity_changed_at"] > 0
    assert events == [{
        "type": "account_activity_changed",
        "account_id": "bili_42",
        "activity_project_id": 1004536,
    }]


def test_public_buyer_refresh_publishes_realtime_account_event(monkeypatch):
    account = SimpleNamespace(cookie={"sess_data": "test"})
    events = []

    class Response:
        @staticmethod
        def json():
            return {"data": {"list": []}}

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr("src.config.load_account", lambda _account_id: account)
    monkeypatch.setattr("httpx.Client", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "_update_account_fields", lambda *_args: True)
    monkeypatch.setattr(
        api_mod,
        "_bus",
        SimpleNamespace(publish=lambda event: events.append(event)),
    )

    result = api_mod._refresh_bilibili_buyers_for_account("bili_42")

    assert result == []
    assert events == [{
        "type": "account_refreshed",
        "account_id": "bili_42",
        "source": "public_buyer_refresh",
    }]


def test_buyer_list_refresh_persists_latest_buyers(monkeypatch):
    account = SimpleNamespace(cookie={"sess_data": "test"}, buyers=[])
    saved = []
    events = []
    request_count = 0

    class Response:
        @staticmethod
        def json():
            return {
                "data": {
                    "list": [{
                        "id": 9,
                        "name": "新购票人",
                        "tel": "13800000000",
                        "personal_id": "TEST-ID",
                        "id_type": 0,
                        "verify_status": 1,
                        "uid": "42",
                    }],
                },
            }

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            nonlocal request_count
            request_count += 1
            return Response()

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_update_account_fields", lambda account_id, fields: saved.append((account_id, fields)))
    monkeypatch.setattr(
        api_mod,
        "_bus",
        SimpleNamespace(publish=lambda event: events.append(event)),
    )
    monkeypatch.setattr(bilibili_mod, "_buyer_412_cooldown_until", 0.0)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_streak", 0)
    bilibili_mod._buyer_list_cache.clear()

    result = asyncio.run(bilibili_mod.buyer_list({"account_id": "bili_42"}, None))
    cached_result = asyncio.run(bilibili_mod.buyer_list({"account_id": "bili_42"}, None))

    assert result["count"] == 1
    assert result["changed"] is True
    assert cached_result == result
    assert request_count == 1
    assert saved[0][0] == "bili_42"
    assert saved[0][1]["buyers"] == result["buyers"]
    assert saved[0][1]["buyers_checked_at"] > 0
    assert events == [{
        "type": "account_refreshed",
        "account_id": "bili_42",
        "source": "buyer_auto_sync",
    }]


def test_buyer_list_does_not_write_or_publish_when_buyers_are_unchanged(monkeypatch):
    buyers = [{
        "id": 9,
        "name": "已有购票人",
        "tel": "13800000000",
        "personal_id": "TEST-ID",
        "id_type": 0,
        "uid": "42",
    }]
    account = SimpleNamespace(cookie={"sess_data": "test"}, buyers=buyers)
    saved = []
    events = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"data": {"list": buyers}}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields",
        lambda account_id, fields: saved.append((account_id, fields)),
    )
    monkeypatch.setattr(
        api_mod,
        "_bus",
        SimpleNamespace(publish=lambda event: events.append(event)),
    )
    monkeypatch.setattr(bilibili_mod, "_buyer_412_cooldown_until", 0.0)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_streak", 0)

    result = asyncio.run(bilibili_mod._refresh_buyer_list("bili_42"))

    assert result["changed"] is False
    assert saved == []
    assert events == []


def test_buyer_list_force_bypasses_recent_cache(monkeypatch):
    calls = 0

    async def refresh(account_id):
        nonlocal calls
        calls += 1
        return {"buyers": [{"id": 2}], "count": 1, "changed": True}

    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(bilibili_mod, "_refresh_buyer_list", refresh)
    bilibili_mod._buyer_list_tasks.clear()
    bilibili_mod._buyer_list_cache.clear()
    bilibili_mod._buyer_list_cache["bili_42"] = (
        bilibili_mod.time.monotonic(),
        {"buyers": [{"id": 1}], "count": 1, "changed": False},
    )

    cached = asyncio.run(bilibili_mod.buyer_list({"account_id": "bili_42"}, None))
    forced = asyncio.run(bilibili_mod.buyer_list(
        {"account_id": "bili_42", "force": True},
        None,
    ))

    assert cached["buyers"] == [{"id": 1}]
    assert forced["buyers"] == [{"id": 2}]
    assert calls == 1


def test_sequential_forced_buyer_refreshes_reuse_client(monkeypatch):
    accounts = {
        f"bili_{uid}": SimpleNamespace(
            cookie={"sess_data": f"test-{uid}"},
            buyers=[],
        )
        for uid in (1, 2)
    }
    client_instances = 0

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"data": {"list": []}}

    class Client:
        is_closed = False

        def __init__(self, **_kwargs):
            nonlocal client_instances
            client_instances += 1

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.is_closed = True

        async def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: accounts)
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", Client)
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_update_account_fields", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_bus", None)
    bilibili_mod._buyer_list_tasks.clear()
    bilibili_mod._buyer_list_cache.clear()
    if hasattr(bilibili_mod, "_buyer_clients"):
        bilibili_mod._buyer_clients.clear()

    async def scenario():
        await bilibili_mod.buyer_list({"account_id": "bili_1", "force": True}, None)
        await bilibili_mod.buyer_list({"account_id": "bili_2", "force": True}, None)

    asyncio.run(scenario())

    assert client_instances == 1


def test_buyer_list_marks_platform_login_failure_as_invalid(monkeypatch):
    account = SimpleNamespace(cookie={"sess_data": "test"})
    saved = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"errno": -101, "msg": "账号未登录"}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields",
        lambda account_id, fields: saved.append((account_id, fields)),
    )
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_cooldown_until", 0.0)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_streak", 0)
    bilibili_mod._buyer_list_cache.clear()

    result = asyncio.run(bilibili_mod.buyer_list({"account_id": "bili_42"}, None))

    assert result == {"error": "cookie 已失效，请重新登录", "buyers": []}
    assert saved[0][1]["cookie_status"] == "invalid"


def test_account_refresh_waits_for_login_and_reloads_buyers(monkeypatch):
    account = SimpleNamespace(
        cookie={"sess_data": "test"},
        username="测试账号",
        phone="138*****000",
    )
    saved = []
    nav_started = None
    release_nav = None
    buyer_requests = 0

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            nonlocal buyer_requests
            if "web-interface/nav" in url:
                nav_started.set()
                await release_nav.wait()
                return Response({"data": {
                    "isLogin": True,
                    "uname": "测试账号",
                    "vipStatus": 1,
                    "vipType": 2,
                    "vip_label": {"text": "年度大会员"},
                    "vipDueDate": 1_800_000_000_000,
                    "level_info": {"current_level": 6},
                }})
            buyer_requests += 1
            return Response({"data": {"list": []}})

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields",
        lambda account_id, fields: saved.append((account_id, fields)),
    )
    monkeypatch.setattr(api_mod, "_bus", None)

    async def scenario():
        nonlocal nav_started, release_nav
        nav_started = asyncio.Event()
        release_nav = asyncio.Event()
        task = asyncio.create_task(
            bilibili_mod.account_refresh({"account_id": "bili_42"}, None)
        )
        await asyncio.wait_for(nav_started.wait(), timeout=0.2)
        release_nav.set()
        return await task

    result = asyncio.run(scenario())

    assert buyer_requests == 1
    assert result["status"] == "ok"
    assert saved
    assert saved[0][1]["level"] == 6
    assert saved[0][1]["vip_label"] == "年度大会员"
    assert set(saved[0][1]) == {
        "cookie_status", "cookie_error", "cookie_checked_at",
        "vip_status", "vip_type", "vip_label", "vip_due_date",
        "level", "level_info",
        "buyers", "buyers_checked_at",
    }


def test_repeated_buyer_refresh_respects_412_cooldown(monkeypatch):
    account = SimpleNamespace(
        cookie={"sess_data": "test-sess", "DedeUserID": "42"},
        username="测试账号",
        phone="138*****000",
        buyers=[{"id": 7, "name": "已有购票人"}],
    )
    buyer_requests = 0

    class Response:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self.payload = payload

        def json(self):
            return self.payload

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            nonlocal buyer_requests
            buyer_requests += 1
            return Response(412, {})

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_update_account_fields", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_cooldown_until", 0.0)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_streak", 0)

    async def scenario():
        first = await bilibili_mod.buyer_list({"account_id": "bili_42", "force": True}, None)
        second = await bilibili_mod.buyer_list({"account_id": "bili_42", "force": True}, None)
        return first, second

    first, second = asyncio.run(scenario())

    assert "HTTP 412" in first["error"]
    assert "冷却" in second["error"]
    assert buyer_requests == 1


def test_account_refresh_converts_upstream_failure_to_structured_error(monkeypatch):
    account = SimpleNamespace(
        cookie={"sess_data": "test-sess"},
        username="测试账号",
        phone="138*****000",
        buyers=[],
    )

    async def fail_upstream(*_args):
        raise RuntimeError("B站登录状态接口返回 HTTP 503")

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(bilibili_mod, "_refresh_account", fail_upstream)

    result = asyncio.run(
        bilibili_mod.account_refresh({"account_id": "bili_42"}, None)
    )

    assert result == {
        "error": "B站登录状态接口返回 HTTP 503",
        "logged_in": False,
    }


def test_sequential_account_refreshes_reuse_login_client(monkeypatch):
    accounts = {
        f"bili_{uid}": SimpleNamespace(
            cookie={"sess_data": f"test-{uid}"},
            username=f"账号{uid}",
            phone="138*****000",
        )
        for uid in (1, 2)
    }
    client_instances = 0

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"data": {"isLogin": True}}

    class Client:
        is_closed = False

        def __init__(self, **_kwargs):
            nonlocal client_instances
            client_instances += 1

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.is_closed = True

        async def get(self, url, **_kwargs):
            if "buyer/list" in url:
                return SimpleNamespace(status_code=200, json=lambda: {"data": {"list": []}})
            return Response()

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: accounts)
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", Client)
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_update_account_fields", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_bus", None)
    if hasattr(bilibili_mod, "_account_login_clients"):
        bilibili_mod._account_login_clients.clear()

    async def scenario():
        for account_id in ("bili_1", "bili_2"):
            result = await bilibili_mod.account_refresh({"account_id": account_id}, None)
            assert result["status"] == "ok"

    asyncio.run(scenario())

    assert client_instances == 1


def test_refresh_all_handles_200_accounts_with_one_client_and_one_write(monkeypatch):
    accounts = {
        f"bili_{uid}": SimpleNamespace(
            cookie={"sess_data": f"test-{uid}"},
            username=f"账号{uid}",
            phone="138*****000",
        )
        for uid in range(1, 201)
    }
    client_instances = 0
    active_requests = 0
    max_active_requests = 0
    buyer_requests = 0
    saved_batches = []

    class Response:
        def __init__(self, payload):
            self.payload = payload
            self.status_code = 200

        def json(self):
            return self.payload

    class Client:
        def __init__(self, **_kwargs):
            nonlocal client_instances
            client_instances += 1

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            nonlocal active_requests, max_active_requests
            nonlocal buyer_requests
            is_buyer_request = "buyer/list" in url
            active_requests += 1
            max_active_requests = max(max_active_requests, active_requests)
            if is_buyer_request:
                buyer_requests += 1
            await asyncio.sleep(0.01)
            active_requests -= 1
            if "web-interface/nav" in url:
                return Response({"data": {"isLogin": True, "uname": "测试账号"}})
            return Response({"data": {"list": []}})

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: accounts)
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", Client)
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields_batch",
        lambda updates: saved_batches.append(updates),
        raising=False,
    )
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(bilibili_mod, "_ACCOUNT_REFRESH_ALL_CONCURRENCY", 30)

    result = asyncio.run(bilibili_mod.account_refresh_all({}, None))

    assert result["success"] == 200
    assert result["failed"] == 0
    assert result["concurrency"] == 40
    assert result["duration_ms"] < 1_000
    assert client_instances == 1
    assert max_active_requests == 40
    assert buyer_requests == 0
    assert len(saved_batches) == 1
    assert set(saved_batches[0]) == set(accounts)
    assert all(
        set(fields) == {"cookie_status", "cookie_error", "cookie_checked_at"}
        for fields in saved_batches[0].values()
    )


def test_refresh_all_marks_nav_login_failure_as_invalid(monkeypatch):
    account = SimpleNamespace(
        cookie={"sess_data": "test-sess"},
        username="测试账号",
        phone="138*****000",
    )
    saved_batches = []

    class Response:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            assert "web-interface/nav" in url
            return Response({"data": {"isLogin": False}})

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(
        api_mod,
        "_update_account_fields_batch",
        lambda updates: saved_batches.append(updates),
        raising=False,
    )
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_cooldown_until", 0.0)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_streak", 0)

    result = asyncio.run(bilibili_mod.account_refresh_all({}, None))

    assert result["failed"] == 1
    assert saved_batches[0]["bili_42"]["cookie_status"] == "invalid"
    assert "失效" in saved_batches[0]["bili_42"]["cookie_error"]


def test_concurrent_account_refresh_calls_share_login_and_buyer_requests(monkeypatch):
    account = SimpleNamespace(
        cookie={"sess_data": "test"},
        username="测试账号",
        phone="138*****000",
    )
    request_count = 0
    request_started = None
    release_requests = None

    class Response:
        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            nonlocal request_count
            request_count += 1
            request_started.set()
            await release_requests.wait()
            if "web-interface/nav" in url:
                return Response({"data": {"isLogin": True, "uname": "测试账号"}})
            return Response({"data": {"list": []}})

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", lambda **_kwargs: Client())
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_update_account_fields", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_bus", None)

    async def scenario():
        nonlocal request_started, release_requests
        request_started = asyncio.Event()
        release_requests = asyncio.Event()
        first = asyncio.create_task(
            bilibili_mod.account_refresh({"account_id": "bili_42"}, None)
        )
        second = asyncio.create_task(
            bilibili_mod.account_refresh({"account_id": "bili_42"}, None)
        )
        await asyncio.wait_for(request_started.wait(), timeout=0.2)
        await asyncio.sleep(0)
        release_requests.set()
        return await asyncio.gather(first, second)

    results = asyncio.run(scenario())

    assert request_count == 2
    assert [result["status"] for result in results] == ["ok", "ok"]
