"""用模拟订单验证零出票筛选、发货互斥与退款重试。"""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import HTTPException

from src import api
from src.cpp_business import router as cpp
from src.platform import xianyu as xy
from src.platform import xianyu_refund as refund
from src.platform import xianyu_shipping as shipping
from src.store import Store

ORDER = "1234567890123456"
OTHER = "1234567890123457"
REASON = "其他原因"


def _finished(**overrides):
    return {
        "xianyu_order_id": ORDER, "task_id": "task-1", "owner_admin_id": 1,
        "status": "terminated", "project_name": "测试活动", "sale_at": 100,
        "job_id": "job-1", "started_at": 90, "result_success": 0,
        "order_id": "", "result_at": 105, **overrides,
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = xy.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    repo.save_session("模拟卖家", "10", [{"name": "unb", "value": "10"}], 1)
    monkeypatch.setattr(xy, "_repository_for", lambda _: repo)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 1, "role": "super_admin"}))
    source = SimpleNamespace(bili=[_finished()], cpp=[], live=[], outcomes=[], calls=[], orders={
        ORDER: {"order_id": ORDER, "buyer": "21", "nickname": "买家", "item_id": "22",
                "title": "测试商品", "spec": "普票", "amount_cents": 5000, "status": "pending_ship", "can_close": True},
    })

    monkeypatch.setattr(api, "_store", SimpleNamespace(
        get_refund_applications=lambda ids: [row for row in source.bili if row["xianyu_order_id"] in ids],
    ))
    monkeypatch.setattr(cpp.repository, "refund_tasks", lambda ids: [
        row for row in source.cpp if row["xianyu_order_id"] in ids
    ])
    monkeypatch.setattr(api, "_public_task_snapshot", lambda: source.live)

    async def feed(*args, **kwargs):
        return {"orders": [dict(order) for order in source.orders.values()], "total_count": len(source.orders), "truncated": False}

    async def order(client, order_id):
        return source.orders.get(order_id)

    async def seller_call(client, endpoint, version, payload):
        if endpoint == refund._REASONS_API:
            return {"ret": ["SUCCESS::调用成功"], "data": {"module": {"closeReasons": [REASON]}}}
        assert endpoint == refund._CLOSE_API and version == "2.0"
        assert payload == {"tid": ORDER, "bizOrderId": ORDER, "closeReason": REASON}
        source.calls.append(payload)
        outcome = source.outcomes.pop(0) if source.outcomes else "cancelled"
        if outcome == "timeout":
            raise httpx.ReadTimeout("模拟闲鱼回执丢失")
        if outcome == "rejected":
            return {"ret": ["FAIL_SYS_TOKEN_EMPTY::需要登录"]}
        source.orders[ORDER]["status"] = outcome
        return {"ret": ["SUCCESS::调用成功"]}

    monkeypatch.setattr(xy, "_fetch_merchant_orders", feed)
    monkeypatch.setattr(refund, "_seller_order", order)
    monkeypatch.setattr(refund, "_seller_call", seller_call)
    return SimpleNamespace(repo=repo, request=request, source=source)


async def _preview(env):
    data = await refund.preview(env.request, "bilibili")
    row, = data["rows"]
    return refund.ConfirmRefund(business="bilibili", order_id=row["id"], token=row["token"],
                                stamp=data["stamp"], reason=REASON)


@pytest.mark.parametrize("blocker", ["bili-success", "cpp-success", "running", "owner"])
def test_refund_only_includes_accessible_finished_zero_ticket_groups(env, blocker):
    source = env.source
    async def run():
        assert (await refund.preview(env.request, "bilibili"))["rows"][0]["token"]
        if blocker == "bili-success":
            source.bili.append(_finished(task_id="task-2", order_id="ticket-1", result_success=1))
        elif blocker == "cpp-success":
            source.cpp.append({"xianyu_order_id": ORDER, "status": "success", "order_id": "ticket-2", "owner_admin_id": 2})
        elif blocker == "running":
            source.live.append({"xianyu_order_id": ORDER, "status": "running"})
        else:
            env.request.state.admin_user = {"id": 1, "role": "level_one", "visible_owner_ids": [1]}
            source.bili[0]["owner_admin_id"] = 2
        assert (await refund.preview(env.request, "bilibili"))["rows"] == []
    asyncio.run(run())


@pytest.mark.parametrize("business", ["bilibili", "cpp"])
def test_manually_terminated_orders_do_not_need_failure_receipts(env, business):
    ended = _finished(result_success=None, result_at=None)
    if business == "cpp":
        env.source.bili.clear()
        env.source.cpp.append({**ended, "job_id": "", "event_name": "模拟 CPP 活动"})
    else:
        env.source.bili[:] = [ended]

    async def run():
        preview = await refund.preview(env.request, business)
        row, = preview["rows"]
        assert row["id"] == ORDER and row["token"]
        assert row["item_id"] == "22"
        assert not env.source.calls
    asyncio.run(run())


@pytest.mark.parametrize("change", ["ticket", "amount", "seller-action", "reason", "shipping"])
def test_refund_revalidates_before_sending_money(env, change):
    async def run():
        body = await _preview(env)
        if change == "ticket":
            env.source.cpp.append({"xianyu_order_id": ORDER, "status": "success", "order_id": "ticket-1", "owner_admin_id": 2})
        elif change == "amount":
            env.source.orders[ORDER]["amount_cents"] += 10
        elif change == "seller-action":
            env.source.orders[ORDER]["can_close"] = False
        elif change == "reason":
            body.reason = "非闲鱼退款原因"
        else:
            shipping._reserve_order(env.repo, "10", env.source.orders[ORDER], 1, "")
        with pytest.raises(HTTPException) as error:
            await refund.confirm(body, env.request)
        assert error.value.status_code == 409
        assert not env.source.calls
    asyncio.run(run())


def test_refund_close_has_a_single_write_and_blocks_shipping(env):
    async def run():
        body = await _preview(env)
        assert await refund.confirm(body, env.request) == {"status": "cancelled"}
        assert await refund.confirm(body, env.request) == {"status": "cancelled"}
        with pytest.raises(HTTPException):
            shipping._reserve_order(env.repo, "10", env.source.orders[ORDER], 1, "")
        assert len(env.source.calls) == 1
    asyncio.run(run())


@pytest.mark.parametrize("outcome,expected", [
    ("cancelled", "sent"), ("timeout", "skipped"), ("chat-timeout", "verify"),
])
def test_refund_notification_only_after_confirmed_refund(env, monkeypatch, outcome, expected):
    messages = []

    async def no_wait(delay):
        return None

    @asynccontextmanager
    async def open_chat(client, seller):
        assert env.source.orders[ORDER]["status"] == "cancelled"

        async def conversation(buyer, item):
            assert (seller, buyer, item) == ("10", "21", "22")
            return "conversation"

        async def send(buyer, cid, content):
            messages.append((buyer, cid, content))
            if outcome == "chat-timeout":
                raise httpx.ReadTimeout("模拟消息回执丢失")

        yield SimpleNamespace(conversation=conversation, send=send)

    monkeypatch.setattr(refund, "open_chat", open_chat)
    monkeypatch.setattr(refund.asyncio, "sleep", no_wait)
    env.source.outcomes.append("timeout" if outcome == "timeout" else "cancelled")

    async def run():
        body = (await _preview(env)).model_copy(update={"notification": "退款已受理"})
        result = await refund.confirm(body, env.request)
        assert result["notice_status"] == expected
        if outcome == "timeout":
            assert messages == []
        else:
            assert messages == [("21", "conversation", {"contentType": 1, "text": {"text": "退款已受理"}})]
            await refund.confirm(body, env.request)
            assert len(messages) == 1
        row, = (await refund.preview(env.request, "bilibili", force=False))["rows"]
        assert row["notice_status"] == expected

    asyncio.run(run())


def test_close_uses_seller_protocol_without_following_redirect():
    calls = []

    def respond(request):
        calls.append(request)
        assert request.method == "POST"
        assert request.url.path == "/h5/mtop.taobao.idle.trade.merchant.close.by.seller/2.0/"
        assert request.headers["origin"] == "https://seller.goofish.com"
        assert json.loads(parse_qs(request.content.decode())["data"][0]) == {
            "tid": ORDER, "bizOrderId": ORDER, "closeReason": REASON,
        }
        return httpx.Response(302, headers={"Location": "https://seller.goofish.com/"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), follow_redirects=True) as client:
            with pytest.raises(httpx.HTTPStatusError):
                await refund._seller_call(client, refund._CLOSE_API, "2.0", {
                    "tid": ORDER, "bizOrderId": ORDER, "closeReason": REASON,
                })
        assert len(calls) == 1
    asyncio.run(run())


@pytest.mark.parametrize(("state", "paid", "close_disabled", "eligible"), [
    ("待发货", True, "false", True),
    ("待发货", True, "true", False),
    ("待发货", False, "false", False),
    ("已发货", True, "false", False),
])
def test_refund_requires_paid_and_enabled_merchant_action(state, paid, close_disabled, eligible):
    order = refund._parse_refund_order({
        "commonData": {"orderId": ORDER, "itemId": "22", "orderStatus": state, "paySuccessTime": "2026" if paid else ""},
        "buyerInfoVO": {"buyerId": "21"},
        "priceVO": {"totalPrice": "50.00"},
        "rightVO": {"btnList": [{"buttonDisable": close_disabled, "clickEvent": {"data": {
            "code": "CLOSE_ORDER", "params": {"orderId": ORDER, "isSeller": "true"},
        }}}]},
    })
    assert order["can_close"] is eligible
    assert order["amount_cents"] == 5000


@pytest.mark.parametrize(("site", "linked_order", "disabled", "eligible"), [
    ("h5.m.goofish.com", ORDER, "false", True),
    ("wrong.example", ORDER, "false", False),
    ("h5.m.goofish.com", OTHER, "false", False),
    ("h5.m.goofish.com", ORDER, "true", False),
])
def test_buyer_refund_requires_enabled_action_for_the_same_order(site, linked_order, disabled, eligible):
    order = refund._parse_refund_order({
        "commonData": {"orderId": ORDER, "itemId": "22", "orderStatus": "退款中", "paySuccessTime": "2026"},
        "buyerInfoVO": {"buyerId": "21"},
        "priceVO": {"totalPrice": "50.00"},
        "rightVO": {"btnList": [{
            "buttonDisable": disabled, "tradeAction": "DEAL_REFUND",
            "clickEvent": {"type": "openPage", "data": {
                "url": f"https://{site}/wow/moyu/moyu-project/idle-reverse/pages/refundDetail?orderId={linked_order}&refundId={OTHER}",
            }},
        }]},
    })
    assert bool(order["buyer_refund_id"]) is eligible
    assert not order["can_close"]


@pytest.mark.parametrize("change", ["none", "cpp-success", "new-request", "processing", "shipping"])
def test_review_revalidates_zero_ticket_refund_and_uses_the_official_page(env, change):
    async def run():
        order = env.source.orders[ORDER]
        order.update(status="refunding", can_close=False, buyer_refund_id=OTHER)
        preview = await refund.preview(env.request, "bilibili")
        row, = preview["rows"]
        assert row["status"] == "buyer_requested" and row["review_token"] and not row["token"]
        body = shipping.ShipmentReference(business="bilibili", order_id=ORDER, stamp=preview["stamp"],
                                          token=row["review_token"])
        if change == "none":
            result = await refund.review(body, env.request)
            assert result["url"] == (
                "https://seller.goofish.com/?site=COMMONPRO#/seller-trade/refund-manage/refund-detail?orderId=" + ORDER
            )
            with pytest.raises(HTTPException) as error:
                await refund.confirm(refund.ConfirmRefund(**body.model_dump(), reason=REASON), env.request)
            assert error.value.status_code == 409
        else:
            if change == "cpp-success":
                env.source.cpp.append({"xianyu_order_id": ORDER, "status": "success", "order_id": "ticket-1", "owner_admin_id": 2})
            elif change == "new-request":
                order["buyer_refund_id"] = ORDER
            elif change == "processing":
                refund._reserve_refund(env.repo, "10", ORDER, 1)
            else:
                shipping._reserve_order(env.repo, "10", order, 1, "")
            with pytest.raises(HTTPException) as error:
                await refund.review(body, env.request)
            assert error.value.status_code == 409
        assert not env.source.calls
    asyncio.run(run())


def test_timeout_reserves_order_until_read_reconciliation(env, monkeypatch):
    async def no_wait(delay):
        return None

    monkeypatch.setattr(refund.asyncio, "sleep", no_wait)
    env.source.outcomes.append("timeout")
    async def run():
        body = await _preview(env)
        assert await refund.confirm(body, env.request) == {"status": "verify"}
        with pytest.raises(HTTPException) as error:
            await refund.confirm(body, env.request)
        assert error.value.status_code == 409
        assert len(env.source.calls) == 1
        env.source.orders[ORDER]["status"] = "refunded"
        row, = (await refund.preview(env.request, "bilibili", force=False))["rows"]
        assert row["status"] == "refunded" and not row["token"]
    asyncio.run(run())


def test_reads_exact_audit_order_group_and_older_attempts(tmp_path):
    store = Store(str(tmp_path / "audit.db"))
    for task_id, order_id, job in [("t1", ORDER, "j1"), ("t2", OTHER, "j2")]:
        store.conn.execute(
            "INSERT INTO audit_applications(task_id,owner_admin_id,xianyu_order_id,status,deadline,job_id) "
            "VALUES(?,1,?,'terminated',100,?)", (task_id, order_id, job),
        )
    for job_id, task_id, got_ticket in [("j1", "label", False), ("old-j1", "t1", True), ("j2", "label", False)]:
        store.conn.execute(
            "INSERT INTO attempts(job_id,task_id,worker_id,owner_admin_id,started_at) VALUES(?,?,'w',1,90)",
            (job_id, task_id),
        )
        store.conn.execute(
            "INSERT INTO results(job_id,worker_id,success,order_id,ts) VALUES(?,'w',?,?,105)",
            (job_id, int(got_ticket), "ticket-1" if got_ticket else ""),
        )
    rows = store.get_refund_applications([ORDER])
    assert {(row["job_id"], row["result_success"]) for row in rows} == {("j1", 0), ("old-j1", 1)}
    assert all(row["xianyu_order_id"] == ORDER for row in rows)


@pytest.mark.parametrize("change", ["none", "success", "amount", "tampered", "timeout", "wrong-site", "notification"])
def test_buyer_refund_agreement_binds_official_auth_to_current_request(env, monkeypatch, change):
    source = env.source
    order = source.orders[ORDER]
    order.update(status="refunding", can_close=False, buyer_refund_id=OTHER)
    detail = {"orderId": ORDER, "refundId": OTHER, "seller": "true", "refundStatus": "1", "components": [
        {"data": [{"code": "agreeRefundApply"}]},
        {"data": {"refundId": OTHER, "refundType": "REFUND", "goodsStatus": "UNSHIPPED",
                  "refundStatus": "REFUND_WAIT_SELLER_AGREE", "applyMoney": "45.00", "gmtModifiedTime": "1"}},
    ]}

    async def seller_call(client, endpoint, version, payload):
        if endpoint == refund._REFUND_DETAIL_API:
            assert payload == {"orderId": ORDER, "refundId": OTHER}
            return {"ret": ["SUCCESS"], "data": {"data": detail}}
        if endpoint == refund._VERIFY_API:
            assert payload["bizId"] == OTHER and payload["scene"] == "REFUND_PC"
            host = "wrong.example" if change == "wrong-site" else refund._VERIFY_HOST
            return {"ret": ["SUCCESS"], "data": {"module": {
                "verifyUrl": f"https://{host}/home?verifyId=demo", "token": "provider-auth-test",
            }}}
        assert endpoint == refund._AGREE_API
        assert payload == {"refundId": OTHER, "authToken": "provider-auth-test"}
        source.calls.append(endpoint)
        if change == "timeout":
            raise httpx.ReadTimeout("模拟回执丢失")
        return {"ret": ["SUCCESS"], "data": {"success": True}}

    monkeypatch.setattr(refund, "_seller_call", seller_call)
    messages = []

    @asynccontextmanager
    async def open_chat(client, seller):
        assert source.calls == [refund._AGREE_API]

        async def conversation(buyer, item):
            assert (seller, buyer, item) == ("10", "21", "22")
            return "conversation"

        async def send(buyer, cid, content):
            messages.append(content["text"]["text"])

        yield SimpleNamespace(conversation=conversation, send=send)

    monkeypatch.setattr(refund, "open_chat", open_chat)

    async def run():
        preview = await refund.preview(env.request, "bilibili")
        row, = preview["rows"]
        body = shipping.ShipmentReference(business="bilibili", order_id=ORDER, stamp=preview["stamp"],
                                          token=row["review_token"])
        if change == "wrong-site":
            with pytest.raises(HTTPException):
                await refund.prepare_agree(body, env.request)
            assert not source.calls
            return
        prepared = await refund.prepare_agree(body, env.request)
        assert prepared["amount_cents"] == 4500 and "provider-auth-test" not in str(prepared)
        assert not source.calls

        challenge = prepared["challenge"]
        if change == "success":
            source.bili.append(_finished(task_id="late-success", result_success=1, order_id="ticket"))
        if change == "amount":
            detail["components"][1]["data"]["applyMoney"] = "44.00"
        if change == "tampered":
            challenge = "tampered"
        approval = refund.AgreeRefund(**body.model_dump(), challenge=challenge,
                                      notification="退款已受理" if change in {"notification", "timeout"} else "")
        if change in {"success", "amount", "tampered"}:
            with pytest.raises(HTTPException):
                await refund.agree(approval, env.request)
            assert not source.calls
        else:
            result = await refund.agree(approval, env.request)
            assert result["status"] == ("verify" if change == "timeout" else "refunding")
            if change in {"notification", "timeout"}:
                assert result["notice_status"] == ("skipped" if change == "timeout" else "sent")
            with pytest.raises(HTTPException):
                await refund.agree(approval, env.request)
            assert source.calls == [refund._AGREE_API]
            assert messages == (["退款已受理"] if change == "notification" else [])
            current, = (await refund.preview(env.request, "bilibili"))["rows"]
            assert current["status"] == result["status"] and not current["review_token"]
    asyncio.run(run())
