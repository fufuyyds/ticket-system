"""一条已授权的占位订单不能阻断整批正常订单的收益核对。"""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.platform import xianyu

VALID = "3316528560039024990"
INVALID = "zch"


def request():
    return SimpleNamespace(state=SimpleNamespace(admin_user={"id": 7, "username": "测试", "role": "admin"}))


@pytest.fixture
def repository(tmp_path, monkeypatch):
    repo = xianyu.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    monkeypatch.setattr(xianyu, "_repository_for", lambda _user: repo)
    monkeypatch.setattr(xianyu, "_visible_success_xianyu_owners", lambda _user: {VALID: 7, INVALID: 7})
    return repo


def test_cached_mixed_batch_returns_valid_amount_and_per_order_validation_error(repository):
    repository.save_price({"order_id": VALID, "amount_cents": 8000, "status_text": "交易成功"})
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": [VALID, INVALID], "cached_only": True}, request()))
    good, bad = result["orders"]
    assert good["amount_cents"] == 8000
    assert bad["order_id"] == INVALID
    assert bad["error_code"] == "invalid_order_id"
    assert "格式不正确" in bad["error"]
    assert "amount_cents" not in bad
    assert repository.cached_prices([INVALID]) == {}


def test_live_mixed_batch_queries_only_valid_order_and_keeps_login(repository, monkeypatch):
    cookies = [{"name": "cookie2", "value": "fixture"}]
    repository.save_session("测试闲鱼", "10001", cookies, 7)
    calls = []

    class Client:
        async def aclose(self):
            pass

    async def verify(_repository, _owner, _client, records):
        return {"account_name": "测试闲鱼", "account_id": "10001"}, records

    async def fetch(_client, order_id):
        calls.append(order_id)
        return {"order_id": order_id, "amount_cents": 8000, "status_text": "交易成功"}

    monkeypatch.setattr(xianyu, "_client_from_cookie_records", lambda _records: Client())
    monkeypatch.setattr(xianyu, "_verify_with_recovery", verify)
    monkeypatch.setattr(xianyu, "_cookie_records", lambda _client: cookies)
    monkeypatch.setattr(xianyu, "_fetch_order_price", fetch)
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": [VALID, INVALID]}, request()))
    assert calls == [VALID]
    assert result["orders"][0]["amount_cents"] == 8000
    assert result["orders"][1]["error_code"] == "invalid_order_id"
    assert result["session"]["connected"] is True


def test_first_paint_cached_snapshot_identifies_invalid_order_without_failing(repository):
    repository.save_price({"order_id": VALID, "amount_cents": 8000, "status_text": "交易成功"})
    result = xianyu.xianyu_cached_revenue_snapshot(request())
    by_id = {item["order_id"]: item for item in result["orders"]}
    assert by_id[VALID]["amount_cents"] == 8000
    assert by_id[INVALID]["error_code"] == "invalid_order_id"


@pytest.mark.parametrize("cached_only", [True, False])
def test_invalid_only_batch_returns_row_error_without_upstream_call(repository, monkeypatch, cached_only):
    def forbidden(*_args):
        raise AssertionError("格式异常订单不应读取登录凭据或访问上游")

    monkeypatch.setattr(repository, "load_cookies", forbidden)
    result = asyncio.run(xianyu.xianyu_order_prices({"order_ids": [INVALID], "cached_only": cached_only}, request()))
    assert len(result["orders"]) == 1
    assert result["orders"][0]["error_code"] == "invalid_order_id"
    assert result["orders"][0]["query_checked_at"] > 0


def test_malformed_order_outside_visible_scope_still_rejected(repository):
    with pytest.raises(HTTPException) as exc:
        asyncio.run(xianyu.xianyu_order_prices({"order_ids": [VALID, "other-placeholder"], "cached_only": True}, request()))
    assert exc.value.status_code == 404


def test_batch_limit_and_body_validation_stay_strict(repository):
    for body in [{"order_ids": "not-an-array"}, {"order_ids": [str(10**18 + i) for i in range(101)]}]:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(xianyu.xianyu_order_prices(body, request()))
        assert exc.value.status_code == 400


def test_actual_revenue_write_still_rejects_malformed_order(repository):
    with pytest.raises(HTTPException) as exc:
        xianyu.xianyu_actual_revenue_report(INVALID, {"amount_yuan": "1.00"}, request())
    assert exc.value.status_code == 400


def test_cpp_prices_read_xianyu_cache_for_visible_success_even_without_ticket_id(repository, monkeypatch):
    from src.cpp_business.router import repository as cpp_repository

    cpp_order = "5120000000000000001"
    outside = "5120000000000000002"
    terminated = "5120000000000000003"
    repository.save_price({"order_id": cpp_order, "amount_cents": 9000, "status_text": "已发货"})

    def audit_tasks(owner_ids):
        assert owner_ids == {7}
        return [
            {"xianyu_order_id": cpp_order, "owner_admin_id": 7, "status": "success", "order_id": ""},
            {"xianyu_order_id": outside, "owner_admin_id": 8, "status": "success"},
            {"xianyu_order_id": terminated, "owner_admin_id": 7, "status": "terminated"},
        ]

    monkeypatch.setattr(cpp_repository, "audit_tasks", audit_tasks)
    body = {"business": "cpp", "cached_only": True}
    result = asyncio.run(xianyu.xianyu_order_prices({**body, "order_ids": [cpp_order]}, request()))
    assert result["orders"][0]["amount_cents"] == 9000
    assert result["orders"][0]["status_text"] == "已发货"
    for rejected in (VALID, outside, terminated):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(xianyu.xianyu_order_prices({**body, "order_ids": [rejected]}, request()))
        assert exc.value.status_code == 404
