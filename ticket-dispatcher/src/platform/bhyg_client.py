"""Adapters around BHYG's own client code.

This module isolates the intentionally tight coupling to the sibling
BHYG-main project. Platform routes can call these helpers without carrying
BHYG import-path and cookie bootstrapping details inline.
"""
from __future__ import annotations

import logging
import os
import random
import sys
import time
import uuid
from urllib.parse import quote, urlencode

import httpx

from ..paths import bhyg_root

log = logging.getLogger("platform.bhyg_client")

BHYG_SHOW_UA = (
    "Mozilla/5.0 (Linux; Android 15; PKR110 Build/AP3A.240905.015; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 "
    "Chrome/135.0.7049.111 Mobile Safari/537.36 "
    "BiliApp/8350200 mobi_app/android isNotchWindow/1 NotchHeight=28 "
    "mallVersion/8350200 mVersion/296 disable_rcmd/0 "
    "magent/BILI_H5_ANDROID_15_8.35.0_8350200"
)
ORDER_API_URL = "https://show.bilibili.com/api/ticket/ordercenter/ticketList"


def normalize_bhyg_response(data: dict) -> dict:
    """Match BHYG BilibiliClient.get: code/errno, message/msg, data."""
    return {
        "code": data["code"] if "code" in data else data["errno"] if "errno" in data else None,
        "message": data["message"] if "message" in data else data["msg"] if "msg" in data else None,
        "data": data["data"] if "data" in data else None,
    }


def account_cookie_for_bhyg(acc) -> dict:
    cookie = acc.cookie or {}
    out = {}
    aliases = {
        "SESSDATA": ("SESSDATA", "sess_data"),
        "bili_jct": ("bili_jct", "csrf"),
        "DedeUserID": ("DedeUserID", "dede_user_id"),
    }
    for key, names in aliases.items():
        value = next((cookie.get(name) for name in names if cookie.get(name)), "")
        if value:
            out[key] = str(value)
    return out


def cookie_header(acc) -> str:
    cookie = acc.cookie or {}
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
    for key, value in account_cookie_for_bhyg(acc).items():
        parts.append(f"{key}={value}")
    return "; ".join(parts)


def show_headers(acc) -> dict:
    return {
        "User-Agent": BHYG_SHOW_UA,
        "Cookie": cookie_header(acc),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://show.bilibili.com/",
    }


def fetch_order_list_with_bhyg_client(acc, page: int, page_size: int) -> dict:
    """Use BHYG's own BilibiliClient to fetch the ticket order list."""
    root = bhyg_root()
    if root not in sys.path:
        sys.path.insert(0, root)
    from bilibili_util import BilibiliClient

    client = BilibiliClient()
    try:
        client.session.cookies.update(account_cookie_for_bhyg(acc))
        client.uid = int(acc.uid or acc.cookie.get("DedeUserID") or 0)
        client.username = acc.username or ""
        client.init_show_cookies()
        try:
            client._getKeys()
        except Exception as exc:  # noqa: BLE001
            log.warning("BHYG _getKeys failed before order list: %s", exc)
        return client.get(f"{ORDER_API_URL}?page={page}&page_size={page_size}")
    finally:
        try:
            client.session.close()
        except Exception:
            pass


async def fetch_order_list_direct(acc, page: int, page_size: int) -> dict:
    """Fallback direct HTTP implementation using the same URL and headers."""
    headers = show_headers(acc)
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.get(f"{ORDER_API_URL}?page={page}&page_size={page_size}")
        try:
            return normalize_bhyg_response(r.json())
        except Exception:
            return {"code": -r.status_code, "message": f"HTTP {r.status_code}", "data": None}
