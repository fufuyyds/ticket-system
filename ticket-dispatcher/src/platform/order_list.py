"""Bilibili 票务订单列表的通用只读 HTTP 客户端。"""
from __future__ import annotations

import random
import time
import uuid
from urllib.parse import quote, urlencode

import httpx


ORDER_API_URL = "https://show.bilibili.com/api/ticket/ordercenter/ticketList"
ORDER_INFO_API_URL = "https://show.bilibili.com/api/ticket/order/info"
ORDER_MAIN_STATUS = {
    1: ("未支付", "pending"),
    2: ("已支付", "completed"),
    3: ("已退款", "refunded"),
    4: ("已取消", "cancelled"),
}
SHOW_UA = (
    "Mozilla/5.0 (Linux; Android 15; PKR110 Build/AP3A.240905.015; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
    "Chrome/135.0.7049.111 Mobile Safari/537.36 "
    "BiliApp/8350200 mobi_app/android isNotchWindow/1 NotchHeight=28 "
    "mallVersion/8350200 mVersion/296 disable_rcmd/0 "
    "magent/BILI_H5_ANDROID_15_8.35.0_8350200"
)


def main_order_status(status: object, refund_status: object = 0) -> dict:
    """按主状态返回统一语义；退款完成状态优先于已支付。"""
    try:
        normalized = int(status or 0)
    except (TypeError, ValueError):
        normalized = 0
    try:
        normalized_refund = int(refund_status or 0)
    except (TypeError, ValueError):
        normalized_refund = 0
    if normalized_refund in (2, 4):
        text, state = "已退款", "refunded"
    elif normalized_refund in (1, 3):
        text, state = "退款中", "refunding"
    else:
        text, state = ORDER_MAIN_STATUS.get(
            normalized,
            (f"状态 {normalized}", "unknown"),
        )
    return {
        "status": normalized,
        "refund_status": normalized_refund,
        "status_text": text,
        "state": state,
    }


def normalize_order_status(
    order: dict,
    account_id: str,
    refreshed_at: float,
) -> dict:
    """把订单列表状态统一成审计页可持久化的状态。"""
    main_status = main_order_status(
        order.get("status"),
        order.get("refund_status"),
    )
    return {
        "account_id": str(account_id or "").strip(),
        "order_id": str(order.get("order_id") or "").strip(),
        **main_status,
        "ctime": str(order.get("ctime") or ""),
        "found": True,
        "refreshed_at": float(refreshed_at or 0),
    }


def _account_cookie(account) -> dict:
    cookie = account.cookie or {}
    output = {}
    aliases = {
        "SESSDATA": ("SESSDATA", "sess_data"),
        "bili_jct": ("bili_jct", "csrf"),
        "DedeUserID": ("DedeUserID", "dede_user_id"),
    }
    for key, names in aliases.items():
        value = next((cookie.get(name) for name in names if cookie.get(name)), "")
        if value:
            output[key] = str(value)
    return output


def _headers(account) -> dict:
    cookie = account.cookie or {}
    device_fp = cookie.get("deviceFingerprint") or uuid.uuid4().hex
    parts = [
        "msource=bilibiliapp",
        "kfcSource=bilibiliapp",
        f"deviceFingerprint={device_fp}",
        "screenInfo=362*795*24",
        f"canvasFp={''.join(random.choice('0123456789abcdef') for _ in range(32))}",
        f"webglFp={''.join(random.choice('0123456789abcdef') for _ in range(32))}",
        f"feSign={''.join(random.choice('0123456789abcdef') for _ in range(32))}",
        "identify=" + quote(urlencode({"ts": int(time.time() * 1000)})),
    ]
    parts.extend(f"{key}={value}" for key, value in _account_cookie(account).items())
    return {
        "User-Agent": SHOW_UA,
        "Cookie": "; ".join(parts),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://show.bilibili.com/",
    }


async def fetch_order_list(account, page: int = 0, page_size: int = 20) -> dict:
    """直接读取账号订单列表，不加载任何抢票工具的代码。"""
    async with httpx.AsyncClient(timeout=10, headers=_headers(account)) as client:
        response = await client.get(
            ORDER_API_URL,
            params={"page": page, "page_size": page_size},
        )
        try:
            data = response.json()
        except Exception:
            return {
                "code": -response.status_code,
                "message": f"HTTP {response.status_code}",
                "data": None,
            }
    return {
        "code": data["code"] if "code" in data else data.get("errno"),
        "message": data["message"] if "message" in data else data.get("msg"),
        "data": data.get("data"),
    }


async def fetch_order_info(account, order_id: str) -> dict:
    """按订单号读取详情；用于订单已从近期列表删除后的精确核对。"""
    async with httpx.AsyncClient(timeout=10, headers=_headers(account)) as client:
        response = await client.get(
            ORDER_INFO_API_URL,
            params={"order_id": str(order_id or "").strip()},
        )
        try:
            data = response.json()
        except Exception:
            return {
                "code": -response.status_code,
                "message": f"HTTP {response.status_code}",
                "data": None,
            }
    return {
        "code": data["code"] if "code" in data else data.get("errno"),
        "message": data["message"] if "message" in data else data.get("msg"),
        "data": data.get("data"),
    }
