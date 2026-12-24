"""使用模拟卖家订单核对发货权限、订单状态和重复提交。"""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import HTTPException

from src.platform import xianyu as xy
from src.platform import xianyu_shipping as shipping

ORDER = "1234567890123456"
OTHER = "1234567890123457"


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = xy.XianyuRepository(str(tmp_path / "xianyu.db"), secret=b"x" * 32)
    repo.save_session("模拟卖家", "10", [{"name": "unb", "value": "10"}], 1)
    monkeypatch.setattr(xy, "_repository_for", lambda _: repo)
    monkeypatch.setattr(shipping, "_SHIP_CHECK_DELAYS", (0, 0, 0, 0))
    rows = {ORDER: "待发货", OTHER: "待发货"}
    purchases = {ORDER: "2", OTHER: "1"}
    links = [(ORDER, "票务-1", "测试活动", 1, "买家需求-1"), (ORDER, "票务-2", "测试活动", 1, "买家需求-2")]
    calls = []
    messages = []

    def order(order_id, state):
        return {
            "commonData": {"orderId": order_id, "itemId": "111", "orderStatus": state},
            "buyerInfoVO": {"buyerId": "456", "userNick": "模拟买家", "address": "不可返回"},
            "itemVO": {"title": "测试商品"},
            "priceVO": {"buyNum": purchases[order_id]},
        }

    async def listing(client, query):
        selected = query["orderIds"]
        items = [order(id_, state) for id_, state in rows.items() if not selected or selected == id_]
        return {"data": {"module": {"items": items, "totalCount": len(items)}}}

    async def submit(client, order_id):
        calls.append(order_id)
        rows[order_id] = "已发货"
        return "accepted"

    @asynccontextmanager
    async def open_chat(client, seller):
        assert seller == "10"

        async def conversation(buyer, item):
            assert (buyer, item) == ("456", "111")
            assert rows[ORDER] in {"已发货", "交易完成"}
            return "buyer-conversation"

        async def send(buyer, cid, message):
            messages.append((buyer, cid, message))

        yield SimpleNamespace(conversation=conversation, send=send)

    monkeypatch.setattr(shipping, "_ticket_links", lambda user, business: iter(links))
    monkeypatch.setattr(xy, "_merchant_mtop_request", listing)
    monkeypatch.setattr(shipping, "_submit_once", submit)
    monkeypatch.setattr(shipping, "open_chat", open_chat)
    request = SimpleNamespace(state=SimpleNamespace(admin_user={"id": 1, "role": "super_admin"}))
    return SimpleNamespace(request=request, repo=repo, rows=rows, purchases=purchases,
                           links=links, calls=calls, messages=messages)


async def _preview(env):
    response = await shipping.preview(env.request, "bilibili")
    assert len(response["rows"]) == 1
    row = response["rows"][0]
    assert row["id"] == ORDER
    assert row["item_id"] == "111"
    assert "address" not in row
    return shipping.ConfirmShipment(
        order_id=row["id"], token=row["token"], stamp=response["stamp"], business="bilibili",
    )


def test_platform_request_uses_no_logistics_and_does_not_follow_redirects():
    requests = []

    def send(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.url.path == "/h5/mtop.taobao.idle.logistic.consign.dummy/1.0/"
        assert json.loads(parse_qs(request.content.decode())["data"][0]) == {
            "orderId": ORDER, "tradeText": "", "picList": [], "newUnconsign": True,
        }
        return httpx.Response(302, headers={"Location": "https://www.goofish.com/"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(send), follow_redirects=True) as client:
            with pytest.raises(httpx.HTTPStatusError):
                await shipping._submit_once(client, ORDER)
        assert len(requests) == 1
    asyncio.run(run())


@pytest.mark.parametrize(("payload", "expected"), [
    ({"ret": ["SUCCESS::调用成功"]}, "accepted"),
    ({"ret": ["SUCCESS::调用成功"], "data": {"success": False}}, "unknown"),
    ({"ret": ["FAIL_SYS_TOKEN_EXOIRED::令牌过期"]}, "rejected"),
    ([], "unknown"),
])
def test_platform_shipment_acknowledgement(payload, expected):
    async def run():
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
        async with httpx.AsyncClient(transport=transport) as client:
            assert await shipping._submit_once(client, ORDER) == expected
    asyncio.run(run())


def test_confirm_only_selected_order_and_dedupe(env):
    async def run():
        body = await _preview(env)
        assert not env.calls
        assert (await shipping.confirm(body, env.request))["status"] == "shipped"
        assert (await shipping.confirm(body, env.request))["status"] == "shipped"
        assert env.calls == [ORDER]
        assert not env.messages
        rows = (await shipping.preview(env.request, "bilibili", force=False))["rows"]
        assert rows[0]["status"] == "shipped"
        assert len(rows[0]["tickets"]) == 2 and rows[0]["token"] == ""
    asyncio.run(run())


def test_notification_reaches_verified_buyer_once_and_remains_visible(env):
    async def run():
        body = (await _preview(env)).model_copy(update={"notification": "您的订单已发货。\n请查看订单详情。"})
        result = await shipping.confirm(body, env.request)
        assert (result["status"], result["notice_status"]) == ("shipped", "pending")
        assert (await shipping.confirm(body, env.request))["notice_status"] == "pending"
        assert not env.messages
        assert (await shipping.notify(body, env.request))["notice_status"] == "sent"
        assert (await shipping.notify(body, env.request))["notice_status"] == "sent"
        assert env.messages == [
            ("456", "buyer-conversation", {"contentType": 1, "text": {"text": body.notification}}),
        ]
        assert (await shipping.preview(env.request, "bilibili"))["rows"][0]["notice_status"] == "sent"
    asyncio.run(run())


@pytest.mark.parametrize(("submission", "ship_state", "expected", "notice"), [
    ("unknown", "已发货", "shipped", "pending"),
    ("accepted", "待发货", "verify", "pending"),
    ("rejected", "待发货", "rejected", "skipped"),
])
def test_notification_requires_confirmed_shipment(env, monkeypatch, submission, ship_state, expected, notice):
    async def submit(client, order_id):
        env.rows[order_id] = ship_state
        return submission

    monkeypatch.setattr(shipping, "_submit_once", submit)

    async def run():
        body = (await _preview(env)).model_copy(update={"notification": "测试通知"})
        result = await shipping.confirm(body, env.request)
        assert (result["status"], result["notice_status"]) == (expected, notice)
        assert not env.messages
        if result.get("can_recheck"):
            followup = await shipping.notify(body, env.request)
            assert followup["notice_status"] == ("sent" if expected == "shipped" else notice)
        assert len(env.messages) == int(expected == "shipped")
    asyncio.run(run())


@pytest.mark.parametrize(("stage", "status"), [("conversation", "failed"), ("send", "verify")])
def test_notification_failure_preserves_shipment_and_is_not_resent(env, monkeypatch, stage, status):
    connections = []
    monkeypatch.setattr(shipping, "_NOTICE_RETRY_DELAYS", (0, 0, 0))

    @asynccontextmanager
    async def open_chat(client, seller):
        connections.append(seller)
        async def conversation(buyer, item):
            if stage == "conversation":
                raise shipping.ChatError("模拟会话失败")
            return "conversation"

        async def send(*args):
            env.messages.append(args)
            raise TimeoutError("模拟消息回执超时")

        yield SimpleNamespace(conversation=conversation, send=send)

    monkeypatch.setattr(shipping, "open_chat", open_chat)

    async def run():
        body = (await _preview(env)).model_copy(update={"notification": "测试通知"})
        assert (await shipping.confirm(body, env.request))["notice_status"] == "pending"
        result = await shipping.notify(body, env.request)
        assert (result["status"], result["notice_status"]) == ("shipped", status)
        assert (await shipping.notify(body, env.request))["notice_status"] == status
        assert len(env.messages) == int(stage == "send")
        assert len(connections) == (3 if stage == "conversation" else 1)
        assert env.calls == [ORDER]
    asyncio.run(run())


@pytest.mark.parametrize("resend", [False, True])
def test_notification_retries_before_send_and_recovers(env, monkeypatch, resend):
    connections = []
    monkeypatch.setattr(shipping, "_NOTICE_RETRY_DELAYS", (0, 0, 0))

    @asynccontextmanager
    async def open_chat(client, seller):
        connections.append(seller)
        if len(connections) < 3:
            raise TimeoutError("模拟消息连接超时")

        async def conversation(buyer, item):
            return "conversation"

        async def send(buyer, cid, content):
            env.messages.append((buyer, cid, content))

        yield SimpleNamespace(conversation=conversation, send=send)

    monkeypatch.setattr(shipping, "open_chat", open_chat)

    async def run():
        if resend:
            env.rows[ORDER] = "交易完成"
            body = await _resend_body(env)
            result = await shipping.resend_notice(body, env.request)
        else:
            body = (await _preview(env)).model_copy(update={"notification": "发货通知"})
            await shipping.confirm(body, env.request)
            result = await shipping.notify(body, env.request)
        assert result["notice_status"] == "sent"
        assert len(connections) == 3
        assert len(env.messages) == 1
        assert len(env.calls) == (0 if resend else 1)

    asyncio.run(run())


@pytest.mark.parametrize("change", ["order", "seller", "ticket", "refund", "token", "purchase_quantity"])
def test_confirmation_revalidates_preview(env, change):
    async def run():
        body = await _preview(env)
        if change == "order":
            body.order_id = OTHER
        elif change == "seller":
            env.repo.save_session("新卖家", "11", [{"name": "unb", "value": "11"}], 1)
        elif change == "ticket":
            env.links.pop()
        elif change == "refund":
            env.rows[ORDER] = "退款中"
        elif change == "purchase_quantity":
            env.purchases[ORDER] = "3"
        else:
            body.token = "0" * 64
        with pytest.raises(HTTPException) as error:
            await shipping.confirm(body, env.request)
        assert error.value.status_code == 409
        assert not env.calls
    asyncio.run(run())


def test_conflicting_ticket_links_are_not_eligible(env):
    async def run():
        env.links.append((OTHER, "票务-1", "测试活动", 1, "买家需求-1"))
        assert (await shipping.preview(env.request, "cpp"))["rows"] == []
        assert not env.calls
    asyncio.run(run())


@pytest.mark.parametrize(("purchase", "ticket_counts", "secured", "partial"), [
    ("2", [(1, "买家需求-1")], 1, True),
    ("2", [(1, "买家需求-1"), (1, "买家需求-1")], 1, True),
    ("2", [(1, "买家需求-1"), (1, "买家需求-2")], 2, False),
    ("2", [(2, "买家需求-1")], 2, False),
    ("", [(1, "买家需求-1")], 1, False),
    ("2", [(None, "")], None, False),
])
def test_preview_marks_partially_secured_orders(env, purchase, ticket_counts, secured, partial):
    async def run():
        env.purchases[ORDER] = purchase
        env.links[:] = [(ORDER, f"票务-{i}", "测试活动", count, demand)
                        for i, (count, demand) in enumerate(ticket_counts)]
        response = await shipping.preview(env.request, "bilibili")
        row = response["rows"][0]
        assert row["purchase_quantity"] == (int(purchase) if purchase else None)
        assert row["secured_quantity"] == secured
        assert row["partial"] is partial
        assert row["token"]
        assert all("demand" not in ticket for ticket in row["tickets"])
    asyncio.run(run())


@pytest.mark.parametrize("platform_state", ["pending", "completed", "cancelled", "closed", "refunded", "refunding"])
def test_bilibili_uses_confirmed_buyer_count_when_present(monkeypatch, platform_state):
    application = {"job_id": "job", "xianyu_order_id": ORDER, "owner_admin_id": 1}
    result = {
        "job_id": "job", "result_success": True, "order_id": "票务-1", "owner_admin_id": 1,
        "ticket_count": 2, "buyers_secured": [100], "demand_key": "买家需求",
        "platform_status_state": platform_state,
    }
    monkeypatch.setattr(xy, "_audit_snapshot_for_user", lambda _: {
        "applications": [application], "results": [result],
    })
    assert list(shipping._ticket_links({"id": 1, "role": "super_admin"}, "bilibili")) == [
        (ORDER, "票务-1", None, 1, "买家需求"),
    ]


def test_bilibili_keeps_both_successful_orders_after_cancellation(monkeypatch):
    applications = [
        {"job_id": "job-1", "xianyu_order_id": ORDER, "owner_admin_id": 1},
        {"job_id": "job-2", "xianyu_order_id": ORDER, "owner_admin_id": 1},
    ]
    results = [
        {"job_id": f"job-{index}", "result_success": True, "order_id": f"票务-{index}",
         "owner_admin_id": 1, "ticket_count": 1, "buyers_secured": [index],
         "demand_key": f"购买人-{index}", "platform_status_state": "cancelled"}
        for index in (1, 2)
    ]
    monkeypatch.setattr(xy, "_audit_snapshot_for_user", lambda _: {
        "applications": applications, "results": results,
    })
    tickets = shipping._matches({"id": 1, "role": "super_admin"}, "bilibili")[ORDER]
    assert {ticket["id"] for ticket in tickets} == {"票务-1", "票务-2"}
    assert shipping._secured_quantity(tickets) == 2


def test_timeout_requires_reconciliation_before_another_write(env, monkeypatch):
    async def timeout(client, order_id):
        env.calls.append(order_id)
        raise httpx.ReadTimeout("模拟回执超时")

    monkeypatch.setattr(shipping, "_submit_once", timeout)
    async def run():
        body = await _preview(env)
        assert (await shipping.confirm(body, env.request))["status"] == "verify"
        assert (await shipping.confirm(body, env.request))["status"] == "verify"
        assert env.calls == [ORDER]
        current = await shipping.preview(env.request, "bilibili")
        assert current["rows"][0]["status"] == "verify"
        env.rows[ORDER] = "已发货"
        await shipping.preview(env.request, "bilibili")
        receipt = shipping._receipts(env.repo, "10")[ORDER]
        assert (receipt["state"], receipt["notice_state"]) == ("shipped", "")
    asyncio.run(run())


def test_delayed_status_is_rechecked_after_an_ambiguous_write(env, monkeypatch):
    reads = 0
    get_order = shipping._get_order
    submit_calls = []

    async def submit(client, order_id):
        submit_calls.append(order_id)
        raise httpx.ReadTimeout("模拟发货回执超时")

    async def get_after_delay(client, order_id):
        nonlocal reads
        if submit_calls:
            reads += 1
            if reads == 1:
                return None
            if reads == 2:
                raise httpx.ReadTimeout("模拟查询超时")
            if reads == 3:
                env.rows[ORDER] = "已发货"
        return await get_order(client, order_id)

    monkeypatch.setattr(shipping, "_get_order", get_after_delay)
    monkeypatch.setattr(shipping, "_submit_once", submit)

    async def run():
        body = (await _preview(env)).model_copy(update={"notification": "原始通知"})
        assert (await shipping.confirm(body, env.request))["status"] == "verify"
        assert not env.messages
        result = await shipping.notify(body, env.request)
        assert (result["status"], result["notice_status"]) == ("shipped", "sent")
        assert reads == 3
        assert (await shipping.notify(body, env.request))["notice_status"] == "sent"
        assert submit_calls == [ORDER]
        assert env.messages == [("456", "buyer-conversation", {"contentType": 1, "text": {"text": "原始通知"}})]
    asyncio.run(run())


def test_recheck_can_resume_the_original_notification_without_shipping_again(env, monkeypatch):
    async def accepted_without_immediate_update(client, order_id):
        env.calls.append(order_id)
        return "accepted"

    monkeypatch.setattr(shipping, "_submit_once", accepted_without_immediate_update)

    async def run():
        body = (await _preview(env)).model_copy(update={"notification": "原始通知"})
        result = await shipping.confirm(body, env.request)
        assert (result["status"], result["can_recheck"]) == ("verify", True)
        receipt = shipping._receipts(env.repo, "10")[ORDER]
        assert receipt["notice_state"] == "pending" and "原始通知" not in receipt["notice_ciphertext"]
        assert not env.messages
        env.rows[ORDER] = "交易完成"
        page = await shipping.preview(env.request, "bilibili")
        row = page["rows"][0]
        assert row["can_recheck"] and row["notice_status"] == "pending"
        assert not env.messages
        repeat = body.model_copy(update={"stamp": page["stamp"], "token": row["token"], "notification": "修改后的通知"})
        assert (await shipping.confirm(repeat, env.request))["notice_status"] == "pending"
        assert not env.messages
        assert (await shipping.notify(repeat, env.request))["notice_status"] == "sent"
        assert (await shipping.notify(repeat, env.request))["notice_status"] == "sent"
        assert env.calls == [ORDER]
        assert env.messages == [("456", "buyer-conversation", {"contentType": 1, "text": {"text": "原始通知"}})]
        assert not shipping._receipts(env.repo, "10")[ORDER]["notice_ciphertext"]
    asyncio.run(run())


def test_recheck_only_cannot_create_a_new_shipment(env):
    async def run():
        body = await _preview(env)
        with pytest.raises(HTTPException) as error:
            await shipping.notify(body, env.request)
        assert error.value.status_code == 409
        assert not env.calls
    asyncio.run(run())



async def _resend_body(env):
    preview = await shipping.preview(env.request)
    row = preview["rows"][0]
    assert row["can_resend_notice"] and not row["token"]
    return shipping.ResendNotice(
        business="bilibili", order_id=row["id"], token=row["resend_token"],
        stamp=preview["stamp"], notification="补发通知",
    )


@pytest.mark.parametrize("previous", [None, "", "skipped", "failed"])
def test_resend_notice_sends_once_without_submitting_shipment(env, previous):
    async def run():
        env.rows[ORDER] = "交易完成"
        if previous is not None:
            with env.repo._connect() as db:
                db.execute(
                    "INSERT INTO xianyu_shipping_receipts(seller,order_id,owner,state,updated,notice_state) "
                    "VALUES ('10',?,1,'shipped',0,?)",
                    (ORDER, previous),
                )
        body = await _resend_body(env)
        first, second = await asyncio.gather(
            shipping.resend_notice(body, env.request),
            shipping.resend_notice(body, env.request),
            return_exceptions=True,
        )
        results = [first, second]
        assert sum(isinstance(result, HTTPException) and result.status_code == 409 for result in results) == 1
        assert [result["notice_status"] for result in results if isinstance(result, dict)] == ["sent"]
        assert env.calls == []
        assert env.messages == [("456", "buyer-conversation", {"contentType": 1, "text": {"text": "补发通知"}})]
        assert not (await shipping.preview(env.request))["rows"][0]["can_resend_notice"]
    asyncio.run(run())


@pytest.mark.parametrize("change", ["pending", "verify", "sent", "owner", "refund", "ticket", "wrong_action"])
def test_resend_revalidates_notice_owner_and_order_state(env, change):
    async def run():
        env.rows[ORDER] = "已发货"
        body = await _resend_body(env)
        if change == "refund":
            env.rows[ORDER] = "退款中"
        elif change == "ticket":
            env.links.clear()
        elif change == "wrong_action":
            env.rows[ORDER] = "待发货"
            with pytest.raises(HTTPException) as rejected:
                await shipping.confirm(shipping.ConfirmShipment(**body.model_dump()), env.request)
            assert rejected.value.status_code == 409
        else:
            with env.repo._connect() as db:
                db.execute(
                    "INSERT INTO xianyu_shipping_receipts(seller,order_id,owner,state,updated,notice_state) "
                    "VALUES ('10',?,?,'shipped',0,?)",
                    (ORDER, 2 if change == "owner" else 1, "failed" if change == "owner" else change),
                )
        with pytest.raises(HTTPException) as rejected:
            await shipping.resend_notice(body, env.request)
        assert rejected.value.status_code == 409
        assert env.messages == env.calls == []
    asyncio.run(run())


def test_resend_with_missing_chat_ack_cannot_be_sent_twice(env, monkeypatch):
    @asynccontextmanager
    async def open_chat(client, seller):
        async def conversation(buyer, item):
            return "buyer-conversation"

        async def send(*args):
            env.messages.append(args)
            raise TimeoutError("回执超时")

        yield SimpleNamespace(conversation=conversation, send=send)

    monkeypatch.setattr(shipping, "open_chat", open_chat)

    async def run():
        env.rows[ORDER] = "交易完成"
        body = await _resend_body(env)
        result = await shipping.resend_notice(body, env.request)
        assert result["notice_status"] == "verify"
        assert not result["can_resend_notice"]
        with pytest.raises(HTTPException) as duplicate:
            await shipping.resend_notice(body, env.request)
        assert duplicate.value.status_code == 409
        assert len(env.messages) == 1 and not env.calls
    asyncio.run(run())
