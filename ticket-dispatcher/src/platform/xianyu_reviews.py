"""本人卖家订单的手动好评；接口参数参考 xianyu-auto-reply，来源见研究文档。"""
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .xianyu_broadcast import _seller_session
from .xianyu_order_preview import _review_order, mark_order_preview_dirty, preview_orders

review_router = APIRouter(prefix="/reviews")
_RATE_API = "mtop.taobao.idle.rate.create"


@asynccontextmanager
async def _review_session(repo, owner):
    from . import xianyu as xy

    async with _seller_session(repo, owner) as session:
        client, _, _ = session
        original = repo.load_cookies(owner)
        try:
            yield session
        finally:
            updated = xy._cookie_records(client)
            if updated != original:
                repo.rotate_session_cookies(owner, updated, expected_cookies=original)


def _token(repo, owner, session, order_id):
    data = json.dumps(["review-v1", owner, session, order_id]).encode()
    return hmac.digest(repo.secret, data, "sha256").hex()


def _receipt(repo, seller, order_id):
    with repo._connect() as db:
        row = db.execute("SELECT state FROM xianyu_review_receipts WHERE seller=? AND order_id=?",
                         (seller, order_id)).fetchone()
    return row["state"] if row else ""


def _set_receipt(repo, seller, order_id, state):
    with repo._connect() as db:
        db.execute(
            "INSERT INTO xianyu_review_receipts(seller,order_id,state,updated) VALUES(?,?,?,?) "
            "ON CONFLICT(seller,order_id) DO UPDATE SET state=excluded.state,updated=excluded.updated",
            (seller, order_id, state, int(time.time())),
        )


def _reserve(repo, seller, order_id):
    with repo._connect() as db:
        return db.execute(
            "INSERT INTO xianyu_review_receipts(seller,order_id,state,updated) VALUES(?,?,'pending',?) "
            "ON CONFLICT(seller,order_id) DO UPDATE SET state='pending',updated=excluded.updated "
            "WHERE xianyu_review_receipts.state='rejected'",
            (seller, order_id, int(time.time())),
        ).rowcount == 1


@review_router.get("/orders")
async def review_orders(request: Request, force: bool = True):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    async with _review_session(repo, owner) as (client, seller, cache):
        orders, truncated = await preview_orders(client, cache, force=force, allow_partial=True)
        with repo._connect() as db:
            states = dict(db.execute("SELECT order_id,state FROM xianyu_review_receipts WHERE seller=?", (seller,)))
        # 操作凭证与本地回执仅写入本次响应，避免污染共享预览。
        rows = [order["review"].copy() for order in orders if order["review"]]
        for row in rows:
            state = states.get(row["order_id"])
            if row["review_status"] == "已评价" or state == "reviewed":
                row["review_status"] = "已评价"
            row["can_recheck"] = state == "pending" and row["review_status"] != "已评价"
            row["can_review"] = row["review_status"] == "待评价" and not row["can_recheck"]
            row["token"] = _token(repo, owner, cache.session, row["order_id"])
        return {"rows": rows, "account": repo.status(owner)["account_name"], "truncated": truncated}


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    order_id: str = Field(pattern=r"^[0-9]{12,24}$")
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    feedback: str = Field(default="不错的买家", min_length=1, max_length=500)


async def _get_order(client, order_id):
    from . import xianyu as xy

    payload = await xy._merchant_mtop_request(client, {
        "pageNumber": 1, "rowsPerPage": 30, "orderIds": order_id,
        "queryCode": "ALL", "orderSearchParam": "{}",
    })
    for item in ((payload.get("data") or {}).get("module") or {}).get("items") or []:
        row = _review_order(item)
        if row and row["order_id"] == order_id:
            return row
    return None


async def _submit_once(client, order_id, feedback):
    """沿用参考仓库的 rate.create 4.0 参数；仅在明确令牌失效并收到新令牌时重试。"""
    from . import xianyu as xy

    data = json.dumps({"tradeId": order_id, "rate": 1, "feedback": feedback,
                       "createOrAppend": 0}, ensure_ascii=False, separators=(",", ":"))
    for attempt in range(2):
        cookie = xy._cookie_value(client, "_m_h5_tk")
        stamp = str(int(time.time() * 1000))
        key = xy._MERCHANT_MTOP_APP_KEY
        sign = hashlib.md5(f"{cookie.split('_', 1)[0]}&{stamp}&{key}&{data}".encode()).hexdigest()
        response = await client.post(
            f"{xy._MTOP_BASE}/{_RATE_API}/4.0/",
            params={"jsv": "2.7.2", "appKey": key, "t": stamp, "sign": sign,
                    "v": "4.0", "type": "originaljson", "accountSite": "xianyu",
                    "dataType": "json", "timeout": "20000", "api": _RATE_API,
                    "sessionOption": "AutoLoginOnly"},
            data={"data": data}, headers={"Origin": "https://www.goofish.com",
                                         "Referer": "https://www.goofish.com/"},
            follow_redirects=False,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return "pending", "评价结果待核实，请稍后核对结果"
        failure = xy._mtop_failure(payload)
        code, _, message = failure.partition("::")
        result_data = payload.get("data")
        if code == "SUCCESS" and (not isinstance(result_data, dict) or result_data.get("success") is not False):
            return "reviewed", "评价成功"
        if code in {"FAIL_SYS_TOKEN_EMPTY", "FAIL_SYS_TOKEN_EXOIRED", "FAIL_SYS_TOKEN_EXPIRED"}:
            if attempt == 0 and xy._cookie_value(client, "_m_h5_tk") != cookie:
                continue
            return "rejected", "评价令牌已失效，请刷新订单后重试"
        if "SESSION_EXPIRED" in code:
            return "rejected", "闲鱼登录已失效，请重新扫码"
        if code.startswith("FAIL"):
            return "rejected", (message or "闲鱼拒绝了本次评价，请核对订单状态")[:200]
        return "pending", "评价结果待核实，请稍后核对结果"


def _result(state, message):
    return {"status": state, "message": message, "can_recheck": state == "pending",
            "can_review": state == "rejected"}


@review_router.post("/submit")
async def submit(body: Review, request: Request):
    from . import xianyu as xy

    user = xy._request_admin(request)
    repo, owner = xy._repository_for(user), int(user["id"])
    async with _review_session(repo, owner) as (client, seller, cache):
        if not hmac.compare_digest(body.token, _token(repo, owner, cache.session, body.order_id)):
            raise HTTPException(409, "闲鱼账号或订单名单已变化，请刷新订单")
        order = await _get_order(client, body.order_id)
        if repo.load_session_cookies(owner)[1] != cache.session[1]:
            raise HTTPException(409, "闲鱼账号已变化，请刷新订单")
        if not order:
            raise HTTPException(409, "该订单不在当前账号的已收货订单中，请刷新订单")
        mark_order_preview_dirty(cache, body.order_id)
        state = _receipt(repo, seller, body.order_id)
        if order["review_status"] == "已评价" or state == "reviewed":
            _set_receipt(repo, seller, body.order_id, "reviewed")
            return _result("reviewed", "该订单已评价")
        if state == "pending":
            return _result("pending", "评价结果尚未同步，请稍后核对结果或到闲鱼工作台查看")
        if order["review_status"] != "待评价":
            raise HTTPException(409, "该订单当前不支持评价，请刷新订单核对状态")
        # 先持久化，连接中断或服务重启后只核对结果，避免重复提交。
        if not _reserve(repo, seller, body.order_id):
            return _result("pending", "该订单正在处理，请稍后核对结果")
        try:
            state, message = await _submit_once(client, body.order_id, body.feedback)
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            return _result("pending", "连接中断或评价回执异常，请核对结果")
        _set_receipt(repo, seller, body.order_id, state)
        return _result(state, message)
