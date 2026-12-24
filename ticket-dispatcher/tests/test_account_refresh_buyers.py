"""单账号刷新同步购买人，管理页批量刷新只检查 Cookie。"""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src import api as api_mod
from src.platform import bilibili as bilibili_mod


@pytest.fixture
def refresh_scenario(monkeypatch):
    old = {"id": 1, "name": "旧购买人", "tel": "test-old", "personal_id": "test-id", "id_type": 0, "uid": "42"}
    account = SimpleNamespace(cookie={"sess_data": "test-session"}, buyers=[old], username="测试账号", phone="")
    state = {
        "account": account, "buyers": [{**old, "id": 2, "name": "新购买人"}],
        "buyer_error": None, "buyer_payload": None, "requests": [], "saved": [],
        "nav_payload": {"data": {"isLogin": True}},
    }

    class Response:
        status_code = 200

        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

    class Client:
        is_closed = False

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            self.is_closed = True

        async def get(self, url, **_kwargs):
            state["requests"].append(url)
            if "web-interface/nav" in url:
                return Response(state["nav_payload"])
            assert "buyer/list" in url
            if state["buyer_error"]:
                raise state["buyer_error"]
            payload = state["buyer_payload"]
            return Response(payload if payload is not None else {"code": 0, "data": {"list": state["buyers"]}})

    def save(account_id, fields):
        assert account_id == "bili_42"
        state["saved"].append(deepcopy(fields))
        for key, value in fields.items():
            setattr(account, key, deepcopy(value))

    monkeypatch.setattr(bilibili_mod, "load_accounts", lambda: {"bili_42": account})
    monkeypatch.setattr(bilibili_mod.httpx, "AsyncClient", Client)
    monkeypatch.setattr(api_mod, "require_account_access", lambda *_args: None)
    monkeypatch.setattr(api_mod, "_update_account_fields", save)
    monkeypatch.setattr(api_mod, "_update_account_fields_batch", lambda updates: [save(key, value) for key, value in updates.items()])
    monkeypatch.setattr(api_mod, "_bus", None)
    monkeypatch.setattr(bilibili_mod, "_account_refresh_tasks", {})
    monkeypatch.setattr(bilibili_mod, "_buyer_list_tasks", {})
    monkeypatch.setattr(bilibili_mod, "_buyer_list_cache", {"bili_42": (bilibili_mod.time.monotonic(), {"buyers": [old], "count": 1})})
    monkeypatch.setattr(bilibili_mod, "_buyer_412_cooldown_until", 0.0)
    monkeypatch.setattr(bilibili_mod, "_buyer_412_streak", 0)
    return state


def run_single_refresh():
    return asyncio.run(bilibili_mod.account_refresh({"account_id": "bili_42"}, None))


@pytest.mark.parametrize("empty", [False, True])
def test_manual_account_refresh_replaces_buyers_and_invalidates_old_cache(refresh_scenario, empty):
    state = refresh_scenario
    if empty:
        state["buyers"] = []

    result = run_single_refresh()

    assert "error" not in result
    assert state["account"].buyers == state["buyers"]
    assert state["account"].buyers_checked_at > 0
    cached = asyncio.run(bilibili_mod.buyer_list({"account_id": "bili_42"}, None))
    assert cached["buyers"] == state["buyers"]
    assert any("buyer/list" in url for url in state["requests"])


def test_buyer_refresh_failure_keeps_old_buyers_and_reports_failure(refresh_scenario):
    state = refresh_scenario
    before = deepcopy(state["account"].buyers)
    state["buyer_error"] = RuntimeError("购买人读取暂时失败")

    result = run_single_refresh()

    assert "购买人" in result.get("error", "")
    assert state["account"].buyers == before
    assert state["account"].cookie_status == "valid"
    assert result["logged_in"] is True


def test_malformed_buyer_response_does_not_clear_saved_buyers(refresh_scenario):
    state = refresh_scenario
    before = deepcopy(state["account"].buyers)
    state["buyer_payload"] = {"code": 0, "data": {}}

    result = run_single_refresh()

    assert result.get("error")
    assert state["account"].buyers == before


def test_batch_refresh_leaves_buyers_and_cache_intact(refresh_scenario):
    state = refresh_scenario
    account = state["account"]
    account.buyers_checked_at = 123
    before = deepcopy(account.buyers)
    cached = bilibili_mod._buyer_list_cache["bili_42"]
    state["buyer_error"] = RuntimeError("购买人接口正处于冷却中")

    result = asyncio.run(bilibili_mod.account_refresh_all({"account_ids": ["bili_42"]}, None))

    assert result["success"] == 1
    assert state["requests"] == ["https://api.bilibili.com/x/web-interface/nav"]
    assert account.cookie_status == "valid"
    assert account.buyers == before
    assert account.buyers_checked_at == 123
    assert bilibili_mod._buyer_list_cache["bili_42"] is cached


@pytest.mark.parametrize("payload", [{"data": {}}, {"code": -412, "message": "请求被拦截"}])
def test_batch_refresh_keeps_saved_status_when_login_cannot_be_verified(refresh_scenario, payload):
    state = refresh_scenario
    state["nav_payload"] = payload

    result = asyncio.run(bilibili_mod.account_refresh_all({"account_ids": ["bili_42"]}, None))

    assert result["failed"] == 1
    assert state["requests"] == ["https://api.bilibili.com/x/web-interface/nav"]
    assert state["saved"] == []
