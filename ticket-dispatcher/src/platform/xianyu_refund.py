"""筛选零出票订单并接入闲鱼卖家工作台的退款流程。"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
from collections import defaultdict
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .xianyu_broadcast import _seller_session
from .xianyu_chat import open_chat
from .xianyu_order_preview import _ORDER_ID, _parse_refund_order, mark_order_preview_dirty, preview_orders
from .xianyu_shipping import ShipmentReference

refund_router = APIRouter(prefix="/refund")
log = logging.getLogger(__name__)
_TERMINAL = {"failed", "cancelled", "terminated", "rejected"}
_SETTLEMENT_STATES = {"cancelled", "refunding", "refunded"}
_REASONS_API = "mtop.taobao.idle.trade.merchant.order.close.reason.get"
_CLOSE_API = "mtop.taobao.idle.trade.merchant.close.by.seller"
_REFUND_DETAIL_API = "mtop.taobao.idle.merchant.refund.detail"
_VERIFY_API = "mtop.idle.alipay.verify.url.query"
_AGREE_API = "mtop.taobao.idle.merchant.refund.agree.refund"
_VERIFY_HOST = "pcauth-site.alipay.com"
_VERIFY_TTL = 300
_SELLER_REFUNDS = "https://seller.goofish.com/?site=COMMONPRO#/seller-trade/refund-manage"
_SESSION_REJECTIONS = {"FAIL_SYS_TOKEN_EMPTY", "FAIL_SYS_TOKEN_EXOIRED", "FAIL_SYS_TOKEN_EXPIRED",
                       "FAIL_SYS_SESSION_EXPIRED", "FAIL_SYS_ILLEGAL_ACCESS"}


def _found_ticket(row):
    return bool(row.get("order_id") or row.get("result_success") or row.get("success")
                or row.get("buyers_secured") or row.get("status") == "success")


def _live_blocks_refund(row):
    result = row.get("result")
    return (row.get("status") not in _TERMINAL or _found_ticket(row)
            or (isinstance(result, dict) and _found_ticket(result)))


def _refund_candidates(user, business, order_ids):
    from .. import api
    from ..cpp_business.router import repository
    from . import xianyu as xy
    from .xianyu_application_links import read_links

    if not order_ids:
        return {}
    if api._store is None:
        raise HTTPException(503, "抢票记录暂不可用")
    requested = set(order_ids)
    supplemental = [link for link in read_links(xy._repository_for(user)) if link["order_id"] in requested]
    query_orders = sorted(requested | {link["primary_order_id"] for link in supplemental})
    groups = defaultdict(list)
    for source, rows in (
        ("bilibili", api._store.get_refund_applications(query_orders)),
        ("cpp", repository.refund_tasks(query_orders)),
    ):
        for row in rows:
            groups[str(row["xianyu_order_id"]).strip()].append({**row, "business": source})

    # 当前申请可能比审计表先更新，退款前同时排除尚未结束或已经出单的任务。
    blocked = {
        str(row.get("xianyu_order_id") or (row.get("assign_body") or {}).get("xianyu_order_id") or "").strip()
        for row in api._public_task_snapshot()
        if _live_blocks_refund(row)
    }
    for link in supplemental:
        primary_id, order_id = link["primary_order_id"], link["order_id"]
        source_rows = [row for row in groups[primary_id] if (
            row["business"] == link["business"] and row.get("task_id") == link["task_id"]
            and int(row.get("owner_admin_id") or 0) == link["owner_admin_id"]
        )]
        if not source_rows or primary_id in blocked or any(
            row["status"] not in _TERMINAL or _found_ticket(row) for row in groups[primary_id]
        ):
            blocked.add(order_id)
        groups[order_id].extend(source_rows)
    candidates = {}
    for order_id, rows in groups.items():
        if order_id not in requested:
            continue
        if order_id in blocked or any(row["status"] not in _TERMINAL or _found_ticket(row) for row in rows):
            continue
        finished = [
            row for row in rows
            if row["business"] == business and api._can_access_owner(user, row.get("owner_admin_id"))
        ]
        if finished:
            candidates[order_id] = sorted({
                row.get("project_name") or row.get("event_name") or "" for row in finished
            } - {""})
    return candidates


def _token(repo, owner, session, business, order, stamp, *, review=False):
    action = ["review", order.get("buyer_refund_id")] if review else ["close"]
    data = json.dumps(["refund-v2", owner, session, business, order["order_id"],
                       order["item_id"], order["buyer"], order["amount_cents"], stamp, action])
    return hmac.digest(repo.secret, data.encode(), "sha256").hex()


async def _seller_call(client, api, version, data):
    from . import xianyu as xy

    data_text = json.dumps(data, separators=(",", ":"))
    stamp = str(int(time.time() * 1000))
    token = xy._cookie_value(client, "_m_h5_tk").split("_", 1)[0]
    key = xy._MERCHANT_MTOP_APP_KEY
    sign = hashlib.md5(f"{token}&{stamp}&{key}&{data_text}".encode()).hexdigest()
    response = await client.post(
        f"{xy._MTOP_BASE}/{api}/{version}/",
        params={"jsv": "2.7.2", "appKey": key, "t": stamp, "sign": sign, "v": version,
                "type": "json", "api": api, "accountSite": "xianyu", "dataType": "json",
                "sessionOption": "AutoLoginOnly"},
        data={"data": data_text},
        headers={"Origin": "https://seller.goofish.com", "Referer": "https://seller.goofish.com/",
                 "idle_site_biz_code": "COMMONPRO"},
        follow_redirects=False,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("无效的闲鱼回执")
    return payload


async def _close_reasons(client, order_id):
    from . import xianyu as xy

    reply = await _seller_call(client, _REASONS_API, "1.0", {"bizOrderId": order_id})
    if not xy._mtop_failure(reply).startswith("SUCCESS"):
        return []
    reasons = ((reply.get("data") or {}).get("module") or {}).get("closeReasons") or []
    return [reason for reason in reasons if isinstance(reason, str) and 0 < len(reason) <= 100]


async def _seller_order(client, order_id):
    from . import xianyu as xy

    data = await xy._merchant_mtop_request(client, {
        "pageNumber": 1, "rowsPerPage": 30, "orderIds": order_id,
        "queryCode": "ALL", "orderSearchParam": "{}",
    })
    for item in ((data.get("data") or {}).get("module") or {}).get("items") or []:
        order = _parse_refund_order(item)
        if order and order["order_id"] == order_id:
            return order
    return None


def _reserve_refund(repo, seller, order_id, owner, *, state="verify", notification=""):
    with repo._connect() as db:
        inserted = db.execute(
            "INSERT INTO xianyu_refund_receipts(seller,order_id,owner,state,updated,notice_state) "
            "SELECT ?,?,?,?,?,? WHERE NOT EXISTS "
            "(SELECT 1 FROM xianyu_shipping_receipts WHERE seller=? AND order_id=? AND state!='rejected') "
            "ON CONFLICT(seller,order_id) DO NOTHING",
            (seller, order_id, owner, state, int(time.time()),
             "pending" if notification else "", seller, order_id),
        ).rowcount
    if not inserted:
        raise HTTPException(409, "该订单已有退款或发货处理记录，请核对闲鱼状态")


def _set_state(repo, seller, order_id, state):
    with repo._connect() as db:
        db.execute("UPDATE xianyu_refund_receipts SET state=?,updated=? WHERE seller=? AND order_id=? AND state!=?",
                   (state, int(time.time()), seller, order_id, state))


def _update_notice(repo, seller, order_id, owner, previous, state):
    with repo._connect() as db:
        return bool(db.execute(
            "UPDATE xianyu_refund_receipts SET notice_state=?,updated=? "
            "WHERE seller=? AND order_id=? AND owner=? AND notice_state=?",
            (state, int(time.time()), seller, order_id, owner, previous),
        ).rowcount)


async def _notify_refund(client, seller, order, repo, owner, revision, text):
    """仅在闲鱼确认受理后发送一次，未知回执保留待核实状态。"""
    order_id = order["order_id"]
    claimed = False
    try:
        buyer, item_id = str(order["buyer"]), str(order["item_id"])
        if not buyer.isdigit() or buyer in {"0", seller} or not item_id.isdigit():
            raise ValueError("退款通知缺少有效买家或商品")
        async with asyncio.timeout(20):
            async with open_chat(client, seller) as chat:
                cid = await chat.conversation(buyer, item_id)
                if repo.load_session_cookies(owner)[1] != revision:
                    raise ValueError("闲鱼账号已变化")
                claimed = _update_notice(repo, seller, order_id, owner, "pending", "verify")
                if claimed:
                    await chat.send(buyer, cid, {"contentType": 1, "text": {"text": text}})
                    _update_notice(repo, seller, order_id, owner, "verify", "sent")
    except Exception as exc:
        if not claimed:
            _update_notice(repo, seller, order_id, owner, "pending", "failed")
        log.warning("闲鱼退款通知未完成，是否已占用发送 %s，异常类型 %s", claimed, type(exc).__name__)
    with repo._connect() as db:
        receipt = db.execute(
            "SELECT notice_state FROM xianyu_refund_receipts WHERE seller=? AND order_id=? AND owner=?",
            (seller, order_id, owner),
        ).fetchone()
    return receipt["notice_state"] if receipt else ""


def _refund_status(order, previous=""):
    state = order["status"]
    if previous == "buyer_verify" and state == "refunding":
        return "verify"
    if state in _SETTLEMENT_STATES:
        return state
    if previous:
        return "verify"
    return state


@refund_router.get("/preview")
async def preview(request: Request, business: Literal["bilibili", "cpp"] = "bilibili", force: bool = True):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    async with _seller_session(repo, owner) as (client, seller, session):
        feed, _ = await preview_orders(client, session, force=force)
        orders = {row["order_id"]: row for row in feed if _ORDER_ID.fullmatch(row["order_id"])}
        candidates = await asyncio.to_thread(_refund_candidates, user, business, list(orders))
        with repo._connect() as db:
            refunded = {row["order_id"]: row for row in db.execute(
                "SELECT order_id,state,notice_state FROM xianyu_refund_receipts WHERE seller=?", (seller,)
            )}
            shipping = {row["order_id"] for row in db.execute(
                "SELECT order_id FROM xianyu_shipping_receipts WHERE seller=? AND state!='rejected'", (seller,)
            )}
        stamp = int(time.time())
        rows = []
        for order_id, order in orders.items():
            if order_id not in candidates or order_id in shipping:
                continue
            receipt = refunded.get(order_id)
            previous = receipt["state"] if receipt else ""
            if not previous and not order["can_close"] and order["status"] not in {"refunding", "refunded"}:
                continue
            state = _refund_status(order, previous)
            if previous and previous != state and state in _SETTLEMENT_STATES:
                _set_state(repo, seller, order_id, state)
            selectable = not previous and order["can_close"] and order["buyer"] != seller
            reviewable = not previous and bool(order.get("buyer_refund_id")) and order["buyer"] != seller
            rows.append({
                "id": order_id, "item_id": order["item_id"], "title": order["title"], "nickname": order["nickname"], "spec": order["spec"],
                "events": candidates[order_id], "amount_cents": order["amount_cents"],
                "status": "buyer_requested" if reviewable else state,
                "notice_status": receipt["notice_state"] if receipt else "",
                "token": _token(repo, owner, session.session, business, order, stamp) if selectable else "",
                "review_token": _token(repo, owner, session.session, business, order, stamp, review=True) if reviewable else "",
                "review_url": _SELLER_REFUNDS + "/refund-detail?orderId=" + order_id
                if previous == "buyer_verify" and state == "verify" else "",
            })
        first = next((row for row in rows if row["token"]), None)
        reasons = await _close_reasons(client, first["id"]) if first else []
        return {"rows": rows, "reasons": reasons, "stamp": stamp, "account": repo.status(owner)["account_name"]}


class ConfirmRefund(ShipmentReference):
    reason: str = Field(min_length=1, max_length=100)
    notification: str = Field(default="", max_length=1000)


class AgreeRefund(ShipmentReference):
    challenge: str = Field(min_length=1, max_length=4096)
    notification: str = Field(default="", max_length=1000)


async def _review_order(body, user, repo, owner, client, seller, session):
    order = await _seller_order(client, body.order_id)
    if (not order or not order.get("buyer_refund_id") or order["status"] != "refunding"
            or order["buyer"] == seller or not hmac.compare_digest(
                body.token, _token(repo, owner, session.session, body.business, order, body.stamp, review=True)
            )):
        raise HTTPException(409, "闲鱼退款申请、金额或登录账号已变化，请刷新名单")
    if body.order_id not in await asyncio.to_thread(_refund_candidates, user, body.business, [body.order_id]):
        raise HTTPException(409, "关联抢票结果已变化，请重新核对")
    if repo.load_session_cookies(owner)[1] != session.session[1]:
        raise HTTPException(409, "闲鱼账号已变化，请重新核对")
    with repo._connect() as db:
        existing = db.execute(
            "SELECT 1 FROM xianyu_refund_receipts WHERE seller=? AND order_id=? "
            "UNION ALL SELECT 1 FROM xianyu_shipping_receipts WHERE seller=? AND order_id=? AND state!='rejected'",
            (seller, body.order_id, seller, body.order_id),
        ).fetchone()
    if existing:
        raise HTTPException(409, "该订单已有退款或发货处理记录，请刷新名单")
    return order


async def _requested_refund(client, order):
    from . import xianyu as xy

    order_id, refund_id = order["order_id"], order["buyer_refund_id"]
    reply = await _seller_call(client, _REFUND_DETAIL_API, "1.0", {"orderId": order_id, "refundId": refund_id})
    detail = (reply.get("data") or {}).get("data") or {}
    if (not xy._mtop_failure(reply).startswith("SUCCESS")
            or str(detail.get("orderId")) != order_id or str(detail.get("refundId")) != refund_id
            or str(detail.get("seller")).lower() != "true" or str(detail.get("refundStatus")) != "1"):
        raise HTTPException(409, "闲鱼退款申请已变化，请刷新名单")
    components = [item.get("data") for item in detail.get("components") or [] if isinstance(item, dict)]
    action_present = any(
        action.get("code") == "agreeRefundApply"
        for data in components if isinstance(data, list) for action in data if isinstance(action, dict)
    )
    for data in components:
        if (not isinstance(data, dict) or str(data.get("refundId")) != refund_id
                or data.get("refundType") != "REFUND" or data.get("goodsStatus") != "UNSHIPPED"
                or data.get("refundStatus") != "REFUND_WAIT_SELLER_AGREE"):
            continue
        amount = str(data.get("applyMoney") or "").strip()
        changed_at = str(data.get("gmtModifiedTime") or "")
        if action_present and re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?", amount):
            cents = xy._yuan_to_cents(amount)
            if 0 < cents <= order["amount_cents"]:
                return cents, changed_at
    raise HTTPException(409, "这笔申请需要在闲鱼退款详情处理")


def _challenge_purpose(body, owner):
    return json.dumps(["refund-challenge-v1", owner, body.business, body.order_id, body.token]).encode()


def _valid_verification_url(url):
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        query = parse_qs(parsed.query, max_num_fields=5)
    except ValueError:
        return False
    return (parsed.scheme == "https" and parsed.netloc == _VERIFY_HOST and parsed.path == "/home"
            and not parsed.fragment and set(query) == {"verifyId"} and len(query["verifyId"]) == 1)


@refund_router.post("/review")
async def review(body: ShipmentReference, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    if not 0 <= time.time() - body.stamp < 1800:
        raise HTTPException(409, "退款预览已过期，请刷新名单")
    order_id = body.order_id
    async with _seller_session(repo, owner) as (client, seller, session):
        await _review_order(body, user, repo, owner, client, seller, session)
    return {"url": _SELLER_REFUNDS + "/refund-detail?orderId=" + order_id}


@refund_router.post("/prepare-agree")
async def prepare_agree(body: ShipmentReference, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    if not 0 <= time.time() - body.stamp < 1800:
        raise HTTPException(409, "退款预览已过期，请刷新名单")
    async with _seller_session(repo, owner) as (client, seller, session):
        order = await _review_order(body, user, repo, owner, client, seller, session)
        amount, changed_at = await _requested_refund(client, order)
        reply = await _seller_call(client, _VERIFY_API, "1.0", {
            "bizId": order["buyer_refund_id"], "scene": "REFUND_PC", "callBackUrl": _SELLER_REFUNDS,
        })
        module = (reply.get("data") or {}).get("module") or {}
        verify_url, provider_token = module.get("verifyUrl"), module.get("token")
        if (not xy._mtop_failure(reply).startswith("SUCCESS") or not _valid_verification_url(verify_url)
                or not isinstance(provider_token, str) or not 0 < len(provider_token) <= 1536):
            raise HTTPException(409, "支付宝验证暂不可用，请打开闲鱼退款详情处理")
        encrypted = repo._encrypt_blob(json.dumps([
            int(time.time()) + _VERIFY_TTL, order["buyer_refund_id"], amount, changed_at, provider_token,
        ]).encode(), _challenge_purpose(body, owner))
    return {"verify_url": verify_url, "challenge": encrypted, "amount_cents": amount}


@refund_router.post("/agree")
async def agree(body: AgreeRefund, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    try:
        expires, refund_id, amount, changed_at, provider_token = json.loads(
            repo._decrypt_blob(body.challenge, _challenge_purpose(body, owner))
        )
    except (ValueError, xy.XianyuUpstreamError):
        raise HTTPException(409, "退款验证已失效，请重新发起") from None
    if expires <= time.time() or not 0 <= time.time() - body.stamp < 1800:
        raise HTTPException(409, "退款验证已过期，请重新发起")
    async with _seller_session(repo, owner) as (client, seller, session):
        order = await _review_order(body, user, repo, owner, client, seller, session)
        mark_order_preview_dirty(session, body.order_id)
        if order["buyer_refund_id"] != refund_id or await _requested_refund(client, order) != (amount, changed_at):
            raise HTTPException(409, "退款申请已变化，请重新发起")
        if body.order_id not in await asyncio.to_thread(_refund_candidates, user, body.business, [body.order_id]):
            raise HTTPException(409, "关联抢票结果已变化，请重新核对")
        if repo.load_session_cookies(owner)[1] != session.session[1]:
            raise HTTPException(409, "闲鱼账号已变化，请重新核对")
        if expires <= time.time():
            raise HTTPException(409, "退款验证已过期，请重新发起")
        _reserve_refund(repo, seller, body.order_id, owner, state="buyer_verify", notification=body.notification)
        try:
            async with asyncio.timeout(12):
                reply = await _seller_call(client, _AGREE_API, "1.0", {
                    "refundId": refund_id, "authToken": provider_token,
                })
        except (TimeoutError, httpx.HTTPError, ValueError):
            reply = {}
        data = reply.get("data")
        if (xy._mtop_failure(reply).split("::", 1)[0] == "SUCCESS" and data is not False
                and (not isinstance(data, dict) or data.get("success") is not False)):
            _set_state(repo, seller, body.order_id, "refunding")
            result = {"status": "refunding", "message": "闲鱼已受理，退款结果以闲鱼为准。"}
            if body.notification:
                result["notice_status"] = await _notify_refund(
                    client, seller, order, repo, owner, session.session[1], body.notification,
                )
            return result
        result = {"status": "verify", "message": "尚未确认闲鱼已受理，请到闲鱼退款详情核对。"}
        if body.notification:
            _update_notice(repo, seller, body.order_id, owner, "pending", "skipped")
            result["notice_status"] = "skipped"
        return result


@refund_router.post("/confirm")
async def confirm(body: ConfirmRefund, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    if not 0 <= time.time() - body.stamp < 1800:
        raise HTTPException(409, "退款预览已过期，请刷新名单")
    order_id = body.order_id
    async with _seller_session(repo, owner) as (client, seller, session):
        order = await _seller_order(client, order_id)
        if not order or not hmac.compare_digest(body.token, _token(repo, owner, session.session, body.business, order, body.stamp)):
            raise HTTPException(409, "闲鱼账号、订单或金额已变化，请刷新名单")
        mark_order_preview_dirty(session, order_id)
        if order["status"] in _SETTLEMENT_STATES:
            return {"status": order["status"]}
        if not order["can_close"] or order["buyer"] == seller:
            raise HTTPException(409, "该闲鱼订单当前无法关闭，请刷新名单")
        if body.reason not in await _close_reasons(client, order_id):
            raise HTTPException(409, "该订单的取消原因已变化，请刷新名单")
        candidates = await asyncio.to_thread(_refund_candidates, user, body.business, [order_id])
        if order_id not in candidates:
            raise HTTPException(409, "关联抢票结果已变化，请重新核对")
        if repo.load_session_cookies(owner)[1] != session.session[1]:
            raise HTTPException(409, "闲鱼账号已变化，请重新核对")
        _reserve_refund(repo, seller, order_id, owner, notification=body.notification)
        try:
            async with asyncio.timeout(12):
                reply = await _seller_call(client, _CLOSE_API, "2.0", {
                    "tid": order_id, "bizOrderId": order_id, "closeReason": body.reason,
                })
        except (TimeoutError, httpx.HTTPError, ValueError):
            reply = {}
        if xy._mtop_failure(reply).split("::", 1)[0] in _SESSION_REJECTIONS:
            with repo._connect() as db:
                db.execute("DELETE FROM xianyu_refund_receipts WHERE seller=? AND order_id=? AND state='verify'",
                           (seller, order_id))
            return {"status": "rejected", "message": "闲鱼未受理，请核对登录状态后刷新"}
        for delay in (0, 1, 2):
            if delay:
                await asyncio.sleep(delay)
            try:
                async with asyncio.timeout(5):
                    latest = await _seller_order(client, order_id)
            except (TimeoutError, httpx.HTTPError, ValueError, xy.XianyuUpstreamError, xy.XianyuSessionExpired):
                continue
            if latest and latest["status"] in _SETTLEMENT_STATES:
                _set_state(repo, seller, order_id, latest["status"])
                result = {"status": latest["status"]}
                if body.notification:
                    result["notice_status"] = await _notify_refund(
                        client, seller, order, repo, owner, session.session[1], body.notification,
                    )
                return result
        result = {"status": "verify"}
        if body.notification:
            _update_notice(repo, seller, order_id, owner, "pending", "skipped")
            result["notice_status"] = "skipped"
        return result
