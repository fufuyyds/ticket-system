"""根据已记录的票务订单，手动确认本人闲鱼卖家订单的无需物流发货。"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .xianyu_broadcast import _seller_session
from .xianyu_order_preview import _ORDER_ID, _parse_shipping_order, _quantity, mark_order_preview_dirty, preview_orders
from .xianyu_chat import ChatError, open_chat

shipping_router = APIRouter(prefix="/shipping")
log = logging.getLogger(__name__)
_SHIP_API = "mtop.taobao.idle.logistic.consign.dummy"
_POST_SHIP = {"shipped", "completed"}
_RESENDABLE_NOTICE = {"", "skipped", "failed"}
_RESEND_TOKEN_PURPOSE = "shipping-resend-notice-v1"
_SHIP_CHECK_DELAYS = (0, 1, 2, 4)
_NOTICE_RETRY_DELAYS = (0, 1, 2)


def _ticket_links(user, business):
    """仅使用归属权限内已保存的真实票务订单号和闲鱼订单号。"""
    from . import xianyu as xy
    from .xianyu_application_links import group_links, read_links

    supplemental = group_links(read_links(xy._repository_for(user), business))

    def order_links(row, ticket_id, title, secured, demand, task_id, requested):
        primary_id = str(row.get("xianyu_order_id") or "").strip()
        related = supplemental.get((business, task_id, int(row.get("owner_admin_id") or 0), primary_id))
        if not related:
            yield (row.get("xianyu_order_id"), ticket_id, title, secured, demand)
            return
        primary_quantity = related[0]["primary_quantity"]
        total_quantity = primary_quantity + sum(link["quantity"] for link in related)
        # 合单按整份申请确认。只掌握部分出票时，不向其中任何一笔推断可发货。
        if requested is None or secured is None or secured < requested or total_quantity > requested:
            return
        yield (primary_id, ticket_id, title, primary_quantity, demand, task_id)
        for link in related:
            yield (link["order_id"], ticket_id, title, link["quantity"], demand, task_id)

    if business == "cpp":
        from ..cpp_business.router import repository

        for row in repository.audit_tasks(xy._visible_owner_ids_for(user)):
            if row.get("status") == "success" or row.get("success_at"):
                count = _quantity(row.get("quantity"))
                yield from order_links(row, row.get("order_id"), row.get("event_name"), count,
                                       row.get("demand_key"), str(row.get("task_id") or ""), count)
        return

    audit = xy._audit_snapshot_for_user(user)
    attempts = {
        str(row["job_id"]): row for row in audit["results"]
        if row.get("job_id") and row.get("result_success") is True and row.get("order_id")
    }
    for application in audit["applications"]:
        attempt = attempts.get(str(application.get("job_id") or ""))
        if not attempt or application.get("owner_admin_id") != attempt.get("owner_admin_id"):
            continue
        # 抢到票数反映已确认的历史出单结果，后续票务订单状态不扣减成功数量。
        secured = {str(value).strip() for value in attempt.get("buyers_secured") or [] if value}
        attempted = _quantity(attempt.get("ticket_count"))
        yield from order_links(
            application, attempt.get("order_id"), application.get("project_name") or attempt.get("project_name"),
            len(secured) or attempted, attempt.get("demand_key") or application.get("demand_key"),
            str(application.get("application_task_id") or application.get("task_id") or ""),
            _quantity(application.get("ticket_count")) or attempted,
        )


def _matches(user, business):
    links = defaultdict(dict)
    orders_by_ticket = defaultdict(set)
    groups_by_ticket = defaultdict(set)
    groups_by_order = defaultdict(set)
    for xianyu_id, ticket_id, title, quantity, demand, *shared in _ticket_links(user, business):
        order = str(xianyu_id or "").strip()
        ticket = str(ticket_id or "").strip()
        if not _ORDER_ID.fullmatch(order) or not ticket:
            continue
        group = shared[0] if shared else ""
        links[order].setdefault(ticket, {
            "id": ticket, "event": str(title or "").strip(), "quantity": quantity, "demand": demand or "",
        })
        orders_by_ticket[ticket].add(order)
        groups_by_ticket[ticket].add(group)
        groups_by_order[order].add(group)
    invalid_groups = {
        group for groups in (*groups_by_ticket.values(), *groups_by_order.values())
        if len(groups) > 1 for group in groups if group
    }
    return {
        order: [tickets[ticket] for ticket in sorted(tickets)]
        for order, tickets in links.items()
        if not groups_by_order[order] & invalid_groups and all(
            len(orders_by_ticket[ticket]) == 1 or
            (len(groups_by_ticket[ticket]) == 1 and "" not in groups_by_ticket[ticket])
            for ticket in tickets
        )
    }


def _secured_quantity(tickets):
    quantities = {}
    for ticket in tickets:
        count = ticket["quantity"]
        if count is None:
            return None
        group = ("demand", ticket["demand"]) if ticket["demand"] else ("order", ticket["id"])
        quantities[group] = max(quantities.get(group, 0), count)
    return sum(quantities.values())


def _token(repo, owner, session, business, order, tickets, stamp, *, purpose="shipping-v2"):
    data = json.dumps([purpose, owner, session, business, order["order_id"],
                       order["item_id"], order["buyer"], order["purchase_quantity"], tickets, stamp])
    return hmac.digest(repo.secret, data.encode(), "sha256").hex()


def _receipts(repo, seller, order_id=None):
    query = "SELECT order_id,owner,state,notice_state,notice_ciphertext FROM xianyu_shipping_receipts WHERE seller=?"
    params = (seller,)
    if order_id is not None:
        query += " AND order_id=?"
        params = (seller, order_id)
    with repo._connect() as db:
        return {row["order_id"]: row for row in db.execute(query, params)}


def _can_recheck(receipt, owner):
    return bool(receipt and receipt["owner"] == owner
                and (receipt["state"] == "verify" or receipt["notice_state"] == "pending"))


def _can_resend_notice(receipt, owner):
    return receipt is None or (receipt["owner"] == owner and receipt["notice_state"] in _RESENDABLE_NOTICE)


def _notice_purpose(owner, seller, order):
    return json.dumps(["shipping-notice-v1", owner, seller, order["order_id"],
                       order["buyer"], order["item_id"]]).encode()


def _reserve_order(repo, seller, order, owner, notification):
    # 断线或重启后保留待核实状态，避免再次发出同一笔请求。
    ciphertext = repo._encrypt_blob(notification.encode(), _notice_purpose(owner, seller, order)) if notification else ""
    with repo._connect() as db:
        cursor = db.execute(
            "INSERT INTO xianyu_shipping_receipts(seller,order_id,owner,state,updated,notice_state,notice_ciphertext) "
            "SELECT ?,?,?,'verify',?,?,? WHERE NOT EXISTS "
            "(SELECT 1 FROM xianyu_refund_receipts WHERE seller=? AND order_id=?) "
            "ON CONFLICT(seller,order_id) DO UPDATE SET "
            "owner=excluded.owner,state=excluded.state,updated=excluded.updated,"
            "notice_state=excluded.notice_state,notice_ciphertext=excluded.notice_ciphertext "
            "WHERE xianyu_shipping_receipts.state='rejected'",
            (seller, order["order_id"], owner, int(time.time()), "pending" if notification else "", ciphertext,
             seller, order["order_id"]),
        )
        if cursor.rowcount != 1:
            raise HTTPException(409, "该订单已有退款或发货处理记录，请先核对闲鱼交易状态")


def _set_receipt(repo, seller, order_id, state):
    with repo._connect() as db:
        db.execute(
            "UPDATE xianyu_shipping_receipts SET state=?,updated=? "
            "WHERE seller=? AND order_id=? AND state='verify'",
            (state, int(time.time()), seller, order_id),
        )
        if state == "rejected":
            db.execute(
                "UPDATE xianyu_shipping_receipts SET notice_state='skipped',notice_ciphertext='' "
                "WHERE seller=? AND order_id=? AND state='rejected' AND notice_state='pending'",
                (seller, order_id),
            )


def _update_notice(repo, seller, order_id, owner, previous, state):
    with repo._connect() as db:
        return db.execute(
            "UPDATE xianyu_shipping_receipts SET notice_state=?,notice_ciphertext='',updated=? "
            "WHERE seller=? AND order_id=? AND owner=? AND state='shipped' AND notice_state=?",
            (state, int(time.time()), seller, order_id, owner, previous),
        ).rowcount == 1


def _reserve_resend_notice(repo, seller, order, owner, text):
    ciphertext = repo._encrypt_blob(text.encode(), _notice_purpose(owner, seller, order))
    with repo._connect() as db:
        cursor = db.execute(
            "INSERT INTO xianyu_shipping_receipts(seller,order_id,owner,state,updated,notice_state,notice_ciphertext) "
            "VALUES (?,?,?,'shipped',?,'pending',?) "
            "ON CONFLICT(seller,order_id) DO UPDATE SET state='shipped',updated=excluded.updated,"
            "notice_state=excluded.notice_state,notice_ciphertext=excluded.notice_ciphertext "
            "WHERE xianyu_shipping_receipts.owner=excluded.owner "
            "AND xianyu_shipping_receipts.notice_state IN ('','skipped','failed')",
            (seller, order["order_id"], owner, int(time.time()), ciphertext),
        )
        if cursor.rowcount != 1:
            raise HTTPException(409, "该订单的通知状态已变化，请刷新订单核对")


async def _get_order(client, order_id):
    from . import xianyu as xy

    data = await xy._merchant_mtop_request(client, {
        "pageNumber": 1, "rowsPerPage": 30, "orderIds": order_id,
        "queryCode": "ALL", "orderSearchParam": "{}",
    })
    for item in ((data.get("data") or {}).get("module") or {}).get("items") or []:
        order = _parse_shipping_order(item)
        if order and order["order_id"] == order_id:
            return order
    return None


async def _recheck_shipment(client, order_id, delays):
    from . import xianyu as xy

    latest = None
    for delay in delays:
        if delay:
            await asyncio.sleep(delay)
        try:
            async with asyncio.timeout(5):
                order = await _get_order(client, order_id)
        except xy.XianyuSessionExpired:
            return None
        except (TimeoutError, httpx.HTTPError, ValueError, xy.XianyuUpstreamError):
            continue
        if order:
            latest = order
            if order["status"] in (_POST_SHIP | {"cancelled", "refunded", "refunding"}):
                break
    return latest


async def _submit_once(client, order_id):
    from . import xianyu as xy

    payload = json.dumps({"orderId": order_id, "tradeText": "", "picList": [],
                          "newUnconsign": True}, separators=(",", ":"))
    stamp = str(int(time.time() * 1000))
    key = xy._MERCHANT_MTOP_APP_KEY
    token = xy._cookie_value(client, "_m_h5_tk").split("_", 1)[0]
    sign = hashlib.md5(f"{token}&{stamp}&{key}&{payload}".encode()).hexdigest()
    response = await client.post(
        f"{xy._MTOP_BASE}/{_SHIP_API}/1.0/",
        params={"jsv": "2.7.2", "appKey": key, "t": stamp, "sign": sign,
                "v": "1.0", "type": "originaljson", "accountSite": "xianyu",
                "dataType": "json", "api": _SHIP_API, "sessionOption": "AutoLoginOnly"},
        data={"data": payload},
        headers={"Origin": "https://www.goofish.com", "Referer": "https://www.goofish.com/"},
        follow_redirects=False,
    )
    response.raise_for_status()
    # 请求响应仍需通过卖家订单状态确认。传输失败和含义不明的回执不重发。
    result = response.json()
    if not isinstance(result, dict):
        return "unknown"
    code = xy._mtop_failure(result).split("::", 1)[0]
    if code in {"FAIL_SYS_TOKEN_EMPTY", "FAIL_SYS_TOKEN_EXOIRED", "FAIL_SYS_TOKEN_EXPIRED",
                "FAIL_SYS_SESSION_EXPIRED", "FAIL_SYS_ILLEGAL_ACCESS"}:
        return "rejected"
    data = result.get("data")
    if code == "SUCCESS" and (not isinstance(data, dict) or data.get("success") is not False):
        return "accepted"
    return "unknown"


async def _send_notice(client, seller, order, receipt, repo, owner, revision):
    order_id = order["order_id"]
    claimed = False
    try:
        text = repo._decrypt_blob(receipt["notice_ciphertext"], _notice_purpose(owner, seller, order)).decode()
        async with asyncio.timeout(45):
            for delay in _NOTICE_RETRY_DELAYS:
                if delay:
                    await asyncio.sleep(delay)
                if repo.load_session_cookies(owner)[1] != revision:
                    raise ChatError("闲鱼账号已变化")
                try:
                    async with asyncio.timeout(20):
                        async with open_chat(client, seller) as chat:
                            buyer = order["buyer"]
                            cid = await chat.conversation(buyer, order["item_id"])
                            if repo.load_session_cookies(owner)[1] != revision:
                                raise ChatError("闲鱼账号已变化")
                            # 消息发送前先持久化占用，回执丢失时禁止再次发送。
                            claimed = _update_notice(repo, seller, order_id, owner, "pending", "verify")
                            if claimed:
                                await chat.send(buyer, cid, {"contentType": 1, "text": {"text": text}})
                                _update_notice(repo, seller, order_id, owner, "verify", "sent")
                            return
                except Exception as exc:
                    if claimed:
                        raise
                    log.info("闲鱼发货通知连接失败，异常类型 %s", type(exc).__name__)
            raise ChatError("发货通知连接多次失败")
    except Exception as exc:
        if not claimed:
            _update_notice(repo, seller, order_id, owner, "pending", "failed")
        log.warning("闲鱼发货通知未完成，是否已占用发送 %s，异常类型 %s", claimed, type(exc).__name__)


async def _confirmed_shipment(client, seller, order, repo, owner, revision, *, notify):
    order_id = order["order_id"]
    _set_receipt(repo, seller, order_id, "shipped")
    receipt = _receipts(repo, seller, order_id).get(order_id)
    if notify and _can_recheck(receipt, owner) and receipt["notice_state"] == "pending":
        await _send_notice(client, seller, order, receipt, repo, owner, revision)
        receipt = _receipts(repo, seller, order_id)[order_id]
    return {"status": "shipped", "message": "闲鱼已确认发货",
            "notice_status": receipt["notice_state"] if receipt else "",
            "can_recheck": _can_recheck(receipt, owner)}


@shipping_router.get("/preview")
async def preview(request: Request, business: Literal["bilibili", "cpp"] = "bilibili", force: bool = True):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    links = await asyncio.to_thread(_matches, user, business)
    async with _seller_session(repo, owner) as (client, seller, session):
        orders, _ = await preview_orders(client, session, force=force)
        stamp = int(time.time())
        receipts = _receipts(repo, seller)
        rows = []
        for order in orders:
            order_id = order["order_id"]
            if order_id not in links:
                continue
            state = order["status"]
            receipt = receipts.get(order_id)
            receipt_state = receipt["state"] if receipt else ""
            notice_state = receipt["notice_state"] if receipt else ""
            if state in _POST_SHIP and receipt_state == "verify":
                _set_receipt(repo, seller, order_id, "shipped")
                receipt = _receipts(repo, seller, order_id).get(order_id)
            if state == "pending_ship" and receipt_state in {"verify", "shipped"}:
                state = "verify"
            can_recheck = state in (_POST_SHIP | {"verify"}) and _can_recheck(receipt, owner)
            can_resend = (state in _POST_SHIP and _can_resend_notice(receipt, owner)
                          and order["item_id"].isdigit() and order["buyer"].isdigit()
                          and order["buyer"] not in {"0", seller})
            tickets = links[order_id]
            purchased = order["purchase_quantity"]
            secured = _secured_quantity(tickets)
            rows.append({
                "id": order_id, "item_id": order["item_id"], "title": order["title"], "nickname": order["nickname"],
                "spec": order["spec"], "status": state, "notice_status": notice_state,
                "status_text": "待核实发货结果" if state == "verify" else order["status_text"],
                "tickets": [{"id": ticket["id"], "event": ticket["event"]} for ticket in tickets],
                "purchase_quantity": purchased, "secured_quantity": secured,
                "partial": purchased is not None and secured is not None and secured < purchased,
                "can_recheck": can_recheck, "can_resend_notice": can_resend,
                "token": _token(repo, owner, session.session, business, order, tickets, stamp)
                if ((can_recheck or state == "pending_ship") and order["item_id"].isdigit()
                    and order["buyer"].isdigit() and order["buyer"] not in {"0", seller}) else "",
                "resend_token": _token(repo, owner, session.session, business, order, tickets, stamp,
                                       purpose=_RESEND_TOKEN_PURPOSE) if can_resend else "",
            })
        return {"rows": rows, "stamp": stamp, "account": repo.status(owner)["account_name"]}


class ShipmentReference(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    business: Literal["bilibili", "cpp"]
    stamp: int
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    order_id: str = Field(pattern=r"^[0-9]{12,24}$")


class ConfirmShipment(ShipmentReference):
    notification: str = Field(default="", max_length=1000)


class ResendNotice(ShipmentReference):
    notification: str = Field(min_length=1, max_length=1000)


@shipping_router.post("/confirm")
async def confirm(body: ConfirmShipment, request: Request):
    return await _process_shipment(body, request, can_submit=True, notification=body.notification)


@shipping_router.post("/notify")
async def notify(body: ShipmentReference, request: Request):
    return await _process_shipment(body, request, can_submit=False)


@asynccontextmanager
async def _checked_shipment(body, request, *, recheck=False, purpose="shipping-v2"):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    if not 0 <= time.time() - body.stamp < 1800:
        raise HTTPException(409, "发货预览已过期，请刷新后重新确认")
    links = await asyncio.to_thread(_matches, user, body.business)
    tickets = links.get(body.order_id)
    if not tickets:
        raise HTTPException(409, "未找到有效的票务订单关联，请刷新名单")
    async with _seller_session(repo, owner) as (client, seller, session):
        order = await (_recheck_shipment(client, body.order_id, _SHIP_CHECK_DELAYS)
                       if recheck else _get_order(client, body.order_id))
        if not order:
            raise HTTPException(409, "暂时无法读取闲鱼订单，请稍后复查")
        if not hmac.compare_digest(
            body.token, _token(repo, owner, session.session, body.business, order, tickets, body.stamp,
                               purpose=purpose)
        ):
            raise HTTPException(409, "闲鱼账号、订单、购买数量或票务关联已变化，请刷新名单")
        mark_order_preview_dirty(session, body.order_id)
        yield client, seller, session, order, repo, owner


@shipping_router.post("/resend-notice")
async def resend_notice(body: ResendNotice, request: Request):
    order_id = body.order_id
    async with _checked_shipment(body, request, purpose=_RESEND_TOKEN_PURPOSE) as (
        client, seller, session, order, repo, owner
    ):
        if (order["status"] not in _POST_SHIP or not order["item_id"].isdigit()
                or not order["buyer"].isdigit() or order["buyer"] in {"0", seller}):
            raise HTTPException(409, "该订单当前不支持补发通知，请刷新订单")
        if repo.load_session_cookies(owner)[1] != session.session[1]:
            raise HTTPException(409, "闲鱼账号已变化，请重新核对")
        _reserve_resend_notice(repo, seller, order, owner, body.notification)
        receipt = _receipts(repo, seller, order_id)[order_id]
        await _send_notice(client, seller, order, receipt, repo, owner, session.session[1])
        updated = _receipts(repo, seller, order_id)[order_id]
        return {
            "notice_status": updated["notice_state"],
            "can_resend_notice": _can_resend_notice(updated, owner),
            "can_recheck": _can_recheck(updated, owner),
        }


async def _process_shipment(body, request, *, can_submit, notification=""):
    from . import xianyu as xy

    async with _checked_shipment(body, request, recheck=not can_submit) as (client, seller, session, order, repo, owner):
        if order["status"] in _POST_SHIP:
            return await _confirmed_shipment(client, seller, order, repo, owner, session.session[1],
                                             notify=not can_submit)
        if order["status"] != "pending_ship":
            raise HTTPException(409, "该闲鱼订单已不处于待发货状态")
        receipt = _receipts(repo, seller, body.order_id).get(body.order_id)
        if not _can_recheck(receipt, owner):
            if not can_submit:
                raise HTTPException(409, "没有可复查的发货请求，请刷新名单")
            if repo.load_session_cookies(owner)[1] != session.session[1]:
                raise HTTPException(409, "闲鱼账号已变化，请重新核对")
            _reserve_order(repo, seller, order, owner, notification)
            try:
                async with asyncio.timeout(12):
                    submission = await _submit_once(client, body.order_id)
            except (TimeoutError, httpx.HTTPError, ValueError, xy.XianyuSessionExpired, xy.XianyuUpstreamError):
                submission = "unknown"
            if submission == "rejected":
                _set_receipt(repo, seller, body.order_id, "rejected")
                return {"status": "rejected", "message": "闲鱼未接受请求，请在闲鱼核对账号状态",
                        "notice_status": "skipped" if notification else ""}
        if can_submit:
            latest = await _recheck_shipment(client, body.order_id, (0,))
            if latest and latest["status"] in _POST_SHIP:
                return await _confirmed_shipment(client, seller, latest, repo, owner, session.session[1], notify=False)
        receipt = _receipts(repo, seller, body.order_id)[body.order_id]
        message = "等待复查发货结果" if can_submit else "多次复查后仍未确认发货，请稍后复查该订单"
        return {"status": "verify", "message": message,
                "notice_status": receipt["notice_state"], "can_recheck": _can_recheck(receipt, owner)}
