import asyncio
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from src.platform import xianyu as xy
from src.platform import xianyu_reviews as reviews
from src.platform.xianyu_reviews import _review_order

ORDER = "1234567890123456"


def merchant_order(status, rate_state, *, in_refund=False):
    return {
        "commonData": {
            "orderId": "1234567890123456", "itemId": "123456", "orderStatus": status,
            "sellerRateStatus": rate_state, "inRefund": in_refund, "finishTime": "2026-12-18 10:00:00",
        },
        "itemVO": {"title": "测试商品"},
        "buyerInfoVO": {"userNick": "测试买家", "buyerId": "123", "address": "不返回"},
    }


def test_only_completed_merchant_orders_are_listed():
    assert _review_order(merchant_order("待发货", "待评价")) is None
    assert _review_order(merchant_order("已发货", "待评价")) is None
    assert _review_order(merchant_order("交易成功", "待评价", in_refund=True)) is None
    row = _review_order(merchant_order("交易成功", "已评价"))
    assert row["status"] == "completed"
    assert row["review_status"] == "已评价"
    assert row["item_id"] == "123456"
    assert "buyer" not in row and "address" not in row
    assert _review_order(merchant_order("已收货", "待评价"))["status"] == "completed"


def test_rating_codes_follow_reference_repository():
    assert _review_order(merchant_order("交易成功", 4))["review_status"] == "已评价"
    assert _review_order(merchant_order("交易成功", "5"))["review_status"] == "待评价"
    row = _review_order(merchant_order("交易成功", 9))
    assert row["review_status"] == "评价状态待核对"


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = xy.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    cookies = [{"name": "unb", "value": "10", "domain": ".goofish.com"},
               {"name": "_m_h5_tk", "value": "token_9999999999999", "domain": ".goofish.com"}]
    repo.save_session("模拟卖家", "10", cookies, 1)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 1, "role": "super_admin"}))
    state = SimpleNamespace(repo=repo, request=request, cookies=cookies, status="交易成功", rating="5",
                            calls=[], found=True, refund=False, result={"ret": ["SUCCESS::调用成功"]},
                            timeout=False, headers={}, during_read=None)

    def send(request):
        state.calls.append(request)
        if "rate.create" in request.url.path:
            if state.timeout:
                raise httpx.ReadTimeout("模拟中断", request=request)
            return httpx.Response(200, json=state.result, headers=state.headers)
        assert "merchant.sold.get" in request.url.path
        item = merchant_order(state.status, state.rating, in_refund=state.refund)
        if state.during_read:
            state.during_read()
        return httpx.Response(200, json={"ret": ["SUCCESS::调用成功"], "data": {"module": {
            "items": [item] if state.found else [], "totalCount": int(state.found),
        }}})

    original_client = xy._client_from_cookie_records
    monkeypatch.setattr(xy, "_repository_for", lambda _: repo)
    monkeypatch.setattr(xy, "_client_from_cookie_records",
                        lambda records: original_client(records, transport=httpx.MockTransport(send)))
    return state


async def body_for(env):
    listing = await reviews.review_orders(env.request)
    row, = listing["rows"]
    assert row["can_review"]
    return reviews.Review(order_id=row["order_id"], token=row["token"], feedback="很好的买家，谢谢！")


def submissions(env):
    return [request for request in env.calls if "rate.create" in request.url.path]


def test_direct_review_uses_reference_protocol_and_persists_success(env):
    async def run():
        body = await body_for(env)
        assert (await reviews.submit(body, env.request))["status"] == "reviewed"
        request, = submissions(env)
        assert request.method == "POST"
        assert request.url.path == "/h5/mtop.taobao.idle.rate.create/4.0/"
        assert request.url.params["appKey"] == "34839810"
        data = parse_qs(request.content.decode())["data"][0]
        assert json.loads(data) == {"tradeId": ORDER, "rate": 1, "feedback": body.feedback, "createOrAppend": 0}
        stamp = request.url.params["t"]
        assert request.url.params["sign"] == hashlib.md5(f"token&{stamp}&34839810&{data}".encode()).hexdigest()
        assert (await reviews.submit(body, env.request))["status"] == "reviewed"
        assert len(submissions(env)) == 1
        reads = len(env.calls)
        row, = (await reviews.review_orders(env.request, force=False))["rows"]
        assert len(env.calls) == reads + 1
        assert row["review_status"] == "已评价" and not row["can_review"]
    asyncio.run(run())


@pytest.mark.parametrize("change", ["shipped", "refunding", "missing", "reviewed", "unknown"])
def test_submit_rechecks_current_order_before_writing(env, change):
    async def run():
        body = await body_for(env)
        if change == "shipped": env.status = "已发货"
        if change == "refunding": env.refund = True
        if change == "missing": env.found = False
        if change == "reviewed": env.rating = "4"
        if change == "unknown": env.rating = "9"
        if change == "reviewed":
            assert (await reviews.submit(body, env.request))["status"] == "reviewed"
        else:
            with pytest.raises(HTTPException) as exc:
                await reviews.submit(body, env.request)
            assert exc.value.status_code == 409
        assert not submissions(env)
    asyncio.run(run())


@pytest.mark.parametrize("change", ["token", "owner", "session", "during_read"])
def test_rejects_tampered_reference_or_changed_account(env, change):
    async def run():
        body = await body_for(env)
        def replace_session():
            env.repo.save_session("新账号", "10", env.cookies, 1)
        if change == "token": body = body.model_copy(update={"order_id": "1234567890123457"})
        if change == "owner": env.request.state.admin_user["id"] = 2
        if change == "session": replace_session()
        if change == "during_read": env.during_read = replace_session
        if change == "owner":
            env.repo.save_session("模拟卖家", "10", env.cookies, 2)
        with pytest.raises(HTTPException) as exc:
            await reviews.submit(body, env.request)
        assert exc.value.status_code == 409
        assert not submissions(env)
    asyncio.run(run())


@pytest.mark.parametrize("failure", ["timeout", "empty", "business_false"])
def test_uncertain_result_is_rechecked_without_resubmission_even_after_restart(env, failure):
    async def run():
        body = await body_for(env)
        env.timeout = failure == "timeout"
        if failure == "empty": env.result = {}
        if failure == "business_false": env.result = {"ret": ["SUCCESS::调用成功"], "data": {"success": False}}
        assert (await reviews.submit(body, env.request))["can_recheck"]
        env.repo._init_db()
        assert (await reviews.submit(body, env.request))["can_recheck"]
        assert len(submissions(env)) == 1
        row, = (await reviews.review_orders(env.request))["rows"]
        assert row["can_recheck"] and not row["can_review"]
        env.rating = "4"
        assert (await reviews.submit(body, env.request))["status"] == "reviewed"
        assert len(submissions(env)) == 1
    asyncio.run(run())


def test_explicit_rejection_allows_retry(env):
    async def run():
        body = await body_for(env)
        env.result = {"ret": ["FAIL_BIZ::订单超出评价期限"]}
        result = await reviews.submit(body, env.request)
        assert result["status"] == "rejected" and result["can_review"]
        assert "超出评价期限" in result["message"]
        env.result = {"ret": ["SUCCESS::调用成功"]}
        assert (await reviews.submit(body, env.request))["status"] == "reviewed"
        assert len(submissions(env)) == 2
    asyncio.run(run())


def test_token_refresh_uses_new_cookie_and_persists_it(env):
    async def run():
        body = await body_for(env)
        env.result = {"ret": ["FAIL_SYS_TOKEN_EXOIRED::令牌过期"]}
        env.headers = {"set-cookie": "_m_h5_tk=renewed_9999999999999; Domain=.goofish.com; Path=/"}
        result = await reviews.submit(body, env.request)
        assert result["status"] == "rejected"
        first, second = submissions(env)
        assert first.url.params["sign"] != second.url.params["sign"]
        assert "renewed_" in second.headers["cookie"]
        assert any(c["name"] == "_m_h5_tk" and c["value"].startswith("renewed_") for c in env.repo.load_cookies(1))
    asyncio.run(run())


def test_receipt_reservation_is_atomic(env):
    assert reviews._reserve(env.repo, "10", ORDER)
    assert not reviews._reserve(env.repo, "10", ORDER)
    reviews._set_receipt(env.repo, "10", ORDER, "rejected")
    assert reviews._reserve(env.repo, "10", ORDER)


@pytest.mark.parametrize("fields", [{"feedback": "  "}, {"feedback": "字" * 501}, {"order_id": "bad"},
                                  {"token": "bad"}, {"rate": -1}])
def test_review_input_validation(fields):
    with pytest.raises(ValidationError):
        reviews.Review(**({"order_id": ORDER, "token": "a" * 64} | fields))
