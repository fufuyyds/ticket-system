"""Bilibili 平台 API 辅助端点。

提供前端号池管理所需的平台交互能力：扫码登录、活动查询、购票人列表、账号刷新等。
这些是「平台 API 调用」，不是「抢票执行逻辑」——抢票执行在 Driver 里，这里只做辅助查询。

通过 register_api_router() 注册到主 API，挂载在 /bilibili/ 前缀下。
Driver 作者可以参考此模块为其他平台实现类似的辅助端点。
"""
from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
import logging
import math
import os
import sys
import threading
import time
import weakref

from fastapi import APIRouter, HTTPException, Request
import httpx

from ..api import _qr_data_url, register_api_router
from ..config import load_account, load_accounts
from ..state_backend import postgres_enabled
from ..paths import bhyg_root
from .bhyg_client import (
    cookie_header,
    fetch_order_list_direct,
    fetch_order_list_with_bhyg_client,
    show_headers,
)
from .order_list import fetch_order_info, main_order_status, normalize_order_status
from .ticket_catalog import build_event_view

log = logging.getLogger("platform.bilibili")


@asynccontextmanager
async def _bilibili_lifespan(_app):
    try:
        yield
    finally:
        await _close_bilibili_clients()


router = APIRouter(
    prefix="/bilibili",
    tags=["bilibili"],
    lifespan=_bilibili_lifespan,
)

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")

# 同一账号可能被多个浏览器标签页或“单个刷新/全部刷新”同时触发。
# 合并飞行中的刷新，避免重复打 B 站接口并重复写账号文件。
_account_refresh_tasks: dict[str, asyncio.Task] = {}
_account_login_clients: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_buyer_clients: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_buyer_list_tasks: dict[str, asyncio.Task] = {}
_buyer_list_cache: dict[str, tuple[float, dict]] = {}
_order_status_cache: dict[
    str,
    tuple[float, dict[str, dict], frozenset[str]],
] = {}
_account_refresh_tasks_guard = threading.Lock()
_order_status_cache_lock = threading.Lock()
_order_status_request_limiters: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
_BUYER_LIST_CACHE_SECONDS = 45
_ORDER_STATUS_CACHE_SECONDS = 45
try:
    _order_status_max_pages_configured = int(
        os.environ.get("BILIBILI_ORDER_STATUS_MAX_PAGES", "10")
    )
except (TypeError, ValueError):
    _order_status_max_pages_configured = 10
_ORDER_STATUS_MAX_PAGES = max(3, min(25, _order_status_max_pages_configured))
_ORDER_STATUS_PAGE_SIZE = 20
try:
    _order_status_concurrency_configured = int(
        os.environ.get("BILIBILI_ORDER_STATUS_CONCURRENCY", "2")
    )
except (TypeError, ValueError):
    _order_status_concurrency_configured = 2
_ORDER_STATUS_CONCURRENCY = max(1, min(4, _order_status_concurrency_configured))
_ORDER_STATUS_RATE_LIMIT_RETRIES = 2
_ORDER_STATUS_RETRY_BASE_SECONDS = 0.75
_ORDER_INFO_CONCURRENCY = 4
try:
    _buyer_request_configured = int(
        os.environ.get("BILIBILI_BUYER_REQUEST_CONCURRENCY", "12")
    )
except (TypeError, ValueError):
    _buyer_request_configured = 12
_BUYER_REQUEST_CONCURRENCY = max(1, min(24, _buyer_request_configured))
_BUYER_412_BASE_COOLDOWN_SECONDS = 60
_BUYER_412_MAX_COOLDOWN_SECONDS = 10 * 60
_buyer_412_cooldown_until = 0.0
_buyer_412_streak = 0
_buyer_request_limiters: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
try:
    _account_refresh_all_configured = int(
        os.environ.get("ACCOUNT_REFRESH_ALL_CONCURRENCY", "30")
    )
except (TypeError, ValueError):
    _account_refresh_all_configured = 30
_ACCOUNT_REFRESH_ALL_CONCURRENCY = max(1, min(64, _account_refresh_all_configured))


class BuyerRefreshCooldown(RuntimeError):
    """B 站返回 412 后主动冷却，避免继续放大平台风控。"""


def _account_login_client() -> httpx.AsyncClient:
    """单账号登录态检测复用连接，避免每次点击重复 TLS 建连。"""
    loop = asyncio.get_running_loop()
    with _account_refresh_tasks_guard:
        client = _account_login_clients.get(loop)
        if client is None or getattr(client, "is_closed", False):
            client = httpx.AsyncClient(
                timeout=10,
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=16),
            )
            _account_login_clients[loop] = client
        return client


def _buyer_client() -> httpx.AsyncClient:
    """自动和手动购买人检测复用连接池，降低周期同步的建连开销。"""
    loop = asyncio.get_running_loop()
    with _account_refresh_tasks_guard:
        client = _buyer_clients.get(loop)
        if client is None or getattr(client, "is_closed", False):
            client = httpx.AsyncClient(
                timeout=10,
                limits=httpx.Limits(
                    max_connections=_BUYER_REQUEST_CONCURRENCY,
                    max_keepalive_connections=_BUYER_REQUEST_CONCURRENCY,
                ),
            )
            _buyer_clients[loop] = client
        return client


async def _close_bilibili_clients() -> None:
    with _account_refresh_tasks_guard:
        clients = [
            *_account_login_clients.values(),
            *_buyer_clients.values(),
        ]
        _account_login_clients.clear()
        _buyer_clients.clear()
    await asyncio.gather(*(
        client.aclose()
        for client in clients
        if not getattr(client, "is_closed", False)
    ), return_exceptions=True)


def _buyer_request_limiter() -> asyncio.Semaphore:
    """每个事件循环共享购票人接口并发限制，覆盖单刷、全刷与自动同步。"""
    loop = asyncio.get_running_loop()
    with _account_refresh_tasks_guard:
        limiter = _buyer_request_limiters.get(loop)
        if limiter is None:
            limiter = asyncio.Semaphore(_BUYER_REQUEST_CONCURRENCY)
            _buyer_request_limiters[loop] = limiter
        return limiter


def _buyer_cooldown_remaining() -> int:
    with _account_refresh_tasks_guard:
        remaining = _buyer_412_cooldown_until - time.monotonic()
    return max(0, math.ceil(remaining))


def _activate_buyer_412_cooldown() -> int:
    global _buyer_412_cooldown_until, _buyer_412_streak
    now = time.monotonic()
    with _account_refresh_tasks_guard:
        # 同一批已放行请求可能同时返回 412，只计为一次风控事件。
        if _buyer_412_cooldown_until > now:
            return max(1, math.ceil(_buyer_412_cooldown_until - now))
        _buyer_412_streak += 1
        seconds = min(
            _BUYER_412_MAX_COOLDOWN_SECONDS,
            _BUYER_412_BASE_COOLDOWN_SECONDS * (2 ** (_buyer_412_streak - 1)),
        )
        _buyer_412_cooldown_until = now + seconds
        return seconds


def _clear_buyer_412_streak_after_success() -> None:
    global _buyer_412_streak
    with _account_refresh_tasks_guard:
        if _buyer_412_cooldown_until <= time.monotonic():
            _buyer_412_streak = 0


async def _request_buyer_payload(client: httpx.AsyncClient, acc) -> dict:
    remaining = _buyer_cooldown_remaining()
    if remaining:
        raise BuyerRefreshCooldown(f"B站购买人接口冷却中，约 {remaining} 秒后再试")
    async with _buyer_request_limiter():
        # 排队期间其他请求可能已经触发 412，放行前必须再次检查。
        remaining = _buyer_cooldown_remaining()
        if remaining:
            raise BuyerRefreshCooldown(f"B站购买人接口冷却中，约 {remaining} 秒后再试")
        response = await client.get(
            "https://show.bilibili.com/api/ticket/buyer/list?nomask=1",
            headers=show_headers(acc),
        )
        try:
            payload = _upstream_json(response, "购买人")
        except RuntimeError:
            if int(getattr(response, "status_code", 0) or 0) == 412:
                seconds = _activate_buyer_412_cooldown()
                log.warning("B站购买人接口触发 412，进入 %d 秒全局冷却", seconds)
            raise
        _clear_buyer_412_streak_after_success()
        return payload


def _clear_account_refresh_task(account_id: str, completed: asyncio.Task) -> None:
    """请求方提前断开时，也要在共享刷新结束后释放任务引用。"""
    with _account_refresh_tasks_guard:
        if _account_refresh_tasks.get(account_id) is completed:
            _account_refresh_tasks.pop(account_id, None)


def _clear_buyer_list_task(account_id: str, completed: asyncio.Task) -> None:
    with _account_refresh_tasks_guard:
        if _buyer_list_tasks.get(account_id) is completed:
            _buyer_list_tasks.pop(account_id, None)


def _csrf(acc) -> str:
    cookie = acc.cookie or {}
    return cookie.get("bili_jct") or cookie.get("csrf") or ""


def _load_account_record(account_id: str):
    """生产 PostgreSQL 使用单行查询，文件/测试保留原有加载 seam。"""
    if postgres_enabled():
        return load_account(account_id)
    return load_accounts().get(account_id)


def _get_account(account_id: str, request: Request | None = None):
    if request is not None:
        from ..api import require_account_access
        require_account_access(request, account_id)
    acc = _load_account_record(account_id)
    if not acc:
        raise HTTPException(404, f"账号 {account_id} 不存在")
    if not (acc.cookie.get("SESSDATA") or acc.cookie.get("sess_data")):
        raise HTTPException(400, "账号无 SESSDATA，请重新登录")
    return acc


# ═══════════════════════════════════════════
#  扫码登录
# ═══════════════════════════════════════════

@router.post("/qr/gen")
async def qr_gen():
    """生成扫码登录二维码。返回 {qrcode_key, url}。"""
    headers = {"User-Agent": _UA, "Referer": "https://www.bilibili.com"}
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.get("https://passport.bilibili.com/x/passport-login/web/qrcode/generate")
        data = r.json().get("data", {})
        url = data.get("url", "")
        return {"qrcode_key": data.get("qrcode_key", ""), "url": url, "qr_data_url": _qr_data_url(url, box_size=7)}


@router.post("/qr/poll")
async def qr_poll(body: dict):
    """轮询扫码状态。入参 {qrcode_key}，返回 {status, cookie, uid}。"""
    qrcode_key = body.get("qrcode_key", "")
    if not qrcode_key:
        raise HTTPException(400, "缺少 qrcode_key")
    headers = {"User-Agent": _UA, "Referer": "https://passport.bilibili.com/login"}
    async with httpx.AsyncClient(timeout=10, follow_redirects=False, headers=headers) as client:
        r = await client.get(
            "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
            params={"qrcode_key": qrcode_key})
        data = r.json().get("data", {})
        code = data.get("code", -1)
        result = {"status": code, "message": data.get("message", "")}
        if code == 0:
            cookies = {}
            for name in ("SESSDATA", "bili_jct", "DedeUserID"):
                for c in r.cookies.items():
                    if c[0] == name:
                        cookies[name] = c[1]
            result["cookie"] = cookies
            result["uid"] = cookies.get("DedeUserID") or data.get("mid", "")
        return result


@router.post("/check/login")
async def check_login(body: dict, request: Request):
    """检查登录状态。入参 {uid}，从 accounts 配置读 cookie 验证。"""
    uid = body.get("uid", 0)
    acc = (
        _load_account_record(f"bili_{uid}")
        if str(uid or "").isdigit()
        else None
    )
    sess_data = ""
    if acc:
        from ..api import require_account_access
        require_account_access(request, acc.account_id)
        sess_data = acc.cookie.get("sess_data", "") or acc.cookie.get("SESSDATA", "")
    if not sess_data:
        return {"logged_in": False, "error": "账号无 SESSDATA，请扫码登录"}
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            "https://api.bilibili.com/x/web-interface/nav",
            headers={"Cookie": f"SESSDATA={sess_data}"})
        data = r.json().get("data", {})
        if data.get("isLogin"):
            return {
                "logged_in": True, "uid": data.get("mid", 0),
                "username": data.get("uname", ""), "face": data.get("face", ""),
                "sessdata": sess_data,
            }
        return {"logged_in": False}


@router.post("/check/login/cookie")
async def check_login_cookie(body: dict):
    """用 cookie 直接检查登录状态。入参 {sess_data}。"""
    sess_data = body.get("sess_data", "")
    if not sess_data:
        return {"logged_in": False, "error": "无 SESSDATA"}
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            "https://api.bilibili.com/x/web-interface/nav",
            headers={"Cookie": f"SESSDATA={sess_data}", "User-Agent": _UA})
        data = r.json().get("data", {})
        if data.get("isLogin"):
            return {"logged_in": True, "uid": data.get("mid", 0), "username": data.get("uname", "")}
        return {"logged_in": False}


# ═══════════════════════════════════════════
#  活动 / 票务查询
# ═══════════════════════════════════════════

@router.post("/event/info")
async def event_info(body: dict, request: Request = None):
    """查询活动详情（场次 + 票种）。入参 {project_id}。"""
    project_id = body.get("project_id")
    if not project_id:
        raise HTTPException(400, "缺少 project_id")
    sale_date = str(body.get("sale_date") or "").strip()
    cookie_str = body.get("cookie", "")
    account_id = str(body.get("account_id") or "").strip()
    if account_id and not cookie_str:
        cookie_str = cookie_header(_get_account(account_id, request))
    headers = {"User-Agent": _UA,
               "Referer": f"https://show.bilibili.com/platform/detail.html?id={project_id}"}
    if cookie_str:
        headers["Cookie"] = cookie_str
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            "https://show.bilibili.com/api/ticket/project/getV2",
            params={"version": 134, "id": project_id}, headers=headers)
        data = r.json()
        code = data.get("code", data.get("errno", -1))
        if code != 0:
            return {"error": data.get("message") or data.get("msg", "查询失败"), "errno": code}
        info = data.get("data", {})
        selected_sale_date = sale_date if info.get("project_type", 1) == 2 else ""
        if not selected_sale_date and info.get("project_type", 1) == 2:
            sales_dates = info.get("sales_dates") or []
            first = sales_dates[0] if sales_dates else {}
            selected_sale_date = str((first.get("date") if isinstance(first, dict) else first) or "").strip()
        if selected_sale_date and info.get("project_type", 1) == 2:
            by_date = await client.get(
                "https://show.bilibili.com/api/ticket/project/infoByDate",
                params={"id": project_id, "date": selected_sale_date}, headers=headers)
            by_date_data = by_date.json()
            if by_date_data.get("code") == 0:
                info = {**info, **(by_date_data.get("data") or {})}
            else:
                return {"error": by_date_data.get("message") or by_date_data.get("msg", "查询失败"), "errno": by_date_data.get("code")}
        return build_event_view(project_id, info, sale_date=selected_sale_date)


@router.post("/event/stock")
async def event_stock(body: dict):
    """查询活动票务状态。入参 {project_id}。"""
    project_id = body.get("project_id")
    if not project_id:
        raise HTTPException(400, "缺少 project_id")
    headers = {"User-Agent": _UA}
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            "https://show.bilibili.com/api/ticket/project/get",
            params={"id": project_id}, headers=headers)
        data = r.json()
        if data.get("errno", -1) != 0:
            return {"error": data.get("msg", "查询失败")}
        info = data.get("data", {})
        tickets = []
        for s in info.get("screen_list", []):
            for t in s.get("ticket_list", []):
                tickets.append({
                    "screen_id": s.get("id", 0), "sku_id": t.get("id", 0),
                    "clickable": t.get("clickable", False), "sale_start": t.get("sale_start", ""),
                    "stock_text": t.get("stock_text", ""), "desc": t.get("desc", ""),
                })
        return {
            "project_id": project_id, "name": info.get("name", ""),
            "hot_project": info.get("hotProject", False), "tickets": tickets,
        }


# ═══════════════════════════════════════════
#  购票人 / 账号刷新
# ═══════════════════════════════════════════

@router.post("/buyer/list")
async def buyer_list(body: dict, request: Request):
    """查询账号的购票人列表。入参 {account_id}。"""
    account_id = body.get("account_id", "")
    from ..api import require_account_access
    require_account_access(request, account_id)

    force = body.get("force") is True
    now = time.monotonic()
    with _account_refresh_tasks_guard:
        cached = _buyer_list_cache.get(account_id)
        if not force and cached and now - cached[0] < _BUYER_LIST_CACHE_SECONDS:
            return cached[1]
        task = _buyer_list_tasks.get(account_id)
        if task is None or task.done():
            task = asyncio.create_task(_refresh_buyer_list(account_id))
            _buyer_list_tasks[account_id] = task
            task.add_done_callback(
                lambda completed, current_id=account_id: _clear_buyer_list_task(
                    current_id,
                    completed,
                )
            )
    return await asyncio.shield(task)


def _buyer_view(buyer) -> dict:
    def value(key: str, default):
        if isinstance(buyer, dict):
            return buyer.get(key, default)
        return getattr(buyer, key, default)

    return {
        "id": value("id", 0),
        "name": value("name", ""),
        "tel": value("tel", ""),
        "personal_id": value("personal_id", ""),
        "id_type": value("id_type", 0),
        "uid": value("uid", ""),
    }


async def _refresh_buyer_list(account_id: str):
    from ..api import _bus, _update_account_fields

    acc = _load_account_record(account_id)
    if not acc:
        return {"error": "账号不存在", "buyers": []}
    sess_data = acc.cookie.get("sess_data", "") or acc.cookie.get("SESSDATA", "")
    if not sess_data:
        return {"error": "账号 cookie 已失效或被清空，请重新登录", "buyers": []}
    try:
        data = await _request_buyer_payload(_buyer_client(), acc)
    except (httpx.HTTPError, RuntimeError) as exc:
        if _is_login_invalid_error(exc):
            message = "cookie 已失效，请重新登录"
            _update_account_fields(account_id, {
                "cookie_status": "invalid",
                "cookie_error": message,
                "cookie_checked_at": time.time(),
            })
            if _bus:
                _bus.publish({"type": "account_refreshed", "account_id": account_id})
            return {"error": message, "buyers": []}
        return {"error": str(exc), "buyers": []}
    try:
        buyers = _buyers_from_payload(data)
    except RuntimeError as exc:
        return {"error": str(exc), "buyers": []}
    current_buyers = [_buyer_view(b) for b in (getattr(acc, "buyers", []) or [])]
    changed = current_buyers != buyers
    if changed:
        _update_account_fields(account_id, {
            "buyers": buyers,
            "buyers_checked_at": time.time(),
        })
        if _bus:
            _bus.publish({
                "type": "account_refreshed",
                "account_id": account_id,
                "source": "buyer_auto_sync",
            })
    result = {"buyers": buyers, "count": len(buyers), "changed": changed}
    with _account_refresh_tasks_guard:
        _buyer_list_cache[account_id] = (time.monotonic(), result)
    return result


def _upstream_json(response, label: str) -> dict:
    status_code = int(getattr(response, "status_code", 200) or 200)
    if status_code >= 400:
        raise RuntimeError(f"B站{label}接口返回 HTTP {status_code}")
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"B站{label}接口返回了非 JSON 响应") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"B站{label}接口响应格式异常")
    code = payload.get("code", payload.get("errno"))
    if code not in (None, 0):
        message = payload.get("message") or payload.get("msg") or "请求失败"
        raise RuntimeError(f"B站{label}接口失败(code={code})：{message}")
    return payload


def _is_login_invalid_error(error: Exception | str) -> bool:
    """识别平台子接口返回的登录失效，避免只依赖 nav 的 isLogin。"""
    normalized = str(error or "").strip().lower()
    return any(marker in normalized for marker in (
        "未登录",
        "登录失效",
        "登录已失效",
        "登录失败",
        "请先登录",
        "请登录",
        "cookie 已失效",
        "cookie失效",
        "not logged in",
        "login required",
    ))


def _account_headers(sess_data: str) -> dict:
    return {
        "User-Agent": _UA,
        "Cookie": f"SESSDATA={sess_data}",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://show.bilibili.com/",
    }


def _account_profile_fields(nav_data: dict) -> dict:
    """从登录态响应提取可选资料；旧响应缺字段时不覆盖已保存资料。"""
    fields = {}
    if "vipStatus" in nav_data:
        fields["vip_status"] = nav_data.get("vipStatus", 0)
    if "vipType" in nav_data:
        fields["vip_type"] = nav_data.get("vipType", 0)
    if "vip_label" in nav_data:
        fields["vip_label"] = str(
            (nav_data.get("vip_label") or {}).get("text") or ""
        ).strip()
    if "vipDueDate" in nav_data:
        fields["vip_due_date"] = nav_data.get("vipDueDate", 0)
    if "level_info" in nav_data:
        level_info = nav_data.get("level_info") or {}
        fields["level"] = level_info.get("current_level", 0)
        fields["level_info"] = level_info
    return fields


def _buyers_from_payload(payload: dict) -> list[dict]:
    """只有明确返回的列表才能覆盖已有购买人，合法空列表也必须同步。"""
    data = payload.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("list"), list):
        raise RuntimeError("B站购买人接口未返回有效列表")
    if any(not isinstance(buyer, dict) for buyer in data["list"]):
        raise RuntimeError("B站购买人接口返回了无效资料")
    return [_buyer_view(buyer) for buyer in data["list"]]


def _invalidate_refreshed_buyer_cache(updates: dict[str, dict]) -> None:
    """先持久化最新购买人，再移除刷新前的短缓存。"""
    with _account_refresh_tasks_guard:
        for account_id, fields in updates.items():
            if "buyers" in fields:
                _buyer_list_cache.pop(account_id, None)


async def _fetch_account_refresh(
    account_id: str,
    acc,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    *,
    refresh_buyers: bool,
) -> tuple[str, dict | None, dict]:
    async with semaphore:
        started_at = time.monotonic()
        sess_data = acc.cookie.get("sess_data", "") or acc.cookie.get("SESSDATA", "")
        if not sess_data:
            message = "账号无 SESSDATA，请重新登录"
            return account_id, {
                "cookie_status": "missing",
                "cookie_error": message,
                "cookie_checked_at": time.time(),
            }, {"account_id": account_id, "ok": False, "error": message}

        nav_headers = _account_headers(sess_data)
        try:
            nav_response = await client.get(
                "https://api.bilibili.com/x/web-interface/nav",
                headers=nav_headers,
            )
            nav_payload = _upstream_json(nav_response, "登录状态")
            nav_data = nav_payload.get("data")
            if not isinstance(nav_data, dict) or not isinstance(nav_data.get("isLogin"), bool):
                raise RuntimeError("B站登录接口未返回有效的登录状态")
            if not nav_data.get("isLogin"):
                message = "cookie 已失效，请重新登录"
                return account_id, {
                    "cookie_status": "invalid",
                    "cookie_error": message,
                    "cookie_checked_at": time.time(),
                }, {"account_id": account_id, "ok": False, "error": message}
            fields = {
                "cookie_status": "valid",
                "cookie_error": "",
                "cookie_checked_at": time.time(),
            }
            if refresh_buyers:
                fields.update(_account_profile_fields(nav_data))
                try:
                    payload = await _request_buyer_payload(client, acc)
                    fields["buyers"] = _buyers_from_payload(payload)
                    fields["buyers_checked_at"] = time.time()
                except Exception as exc:  # noqa: BLE001
                    message = f"购买人刷新失败：{exc}"
                    if _is_login_invalid_error(exc):
                        fields.update(cookie_status="invalid", cookie_error=message)
                    return account_id, fields, {
                        "account_id": account_id,
                        "ok": False,
                        "error": message,
                        "duration_ms": int((time.monotonic() - started_at) * 1000),
                    }
            return account_id, fields, {
                "account_id": account_id,
                "ok": True,
                "duration_ms": int((time.monotonic() - started_at) * 1000),
            }
        except Exception as exc:  # noqa: BLE001
            if _is_login_invalid_error(exc):
                message = "cookie 已失效，请重新登录"
                return account_id, {
                    "cookie_status": "invalid",
                    "cookie_error": message,
                    "cookie_checked_at": time.time(),
                }, {"account_id": account_id, "ok": False, "error": message}
            return account_id, None, {
                "account_id": account_id,
                "ok": False,
                "error": str(exc),
                "duration_ms": int((time.monotonic() - started_at) * 1000),
            }


@router.post("/account/refresh-all")
async def account_refresh_all(body: dict, request: Request):
    """批量核验 Cookie 登录态，并在全部请求完成后一次落盘。"""
    from ..api import (
        _bus,
        _update_account_fields_batch,
        require_account_access,
    )

    accounts = load_accounts()
    requested_ids = body.get("account_ids") or list(accounts)
    account_ids = list(dict.fromkeys(str(account_id) for account_id in requested_ids))
    if len(account_ids) > 1000:
        raise HTTPException(400, "单次最多刷新 1000 个账号")
    selected = {}
    for account_id in account_ids:
        require_account_access(request, account_id)
        account = accounts.get(account_id)
        if account:
            selected[account_id] = account

    adaptive_concurrency = max(
        _ACCOUNT_REFRESH_ALL_CONCURRENCY,
        (len(selected) + 4) // 5,
    )
    try:
        requested_concurrency = int(body.get("concurrency") or adaptive_concurrency)
    except (TypeError, ValueError):
        requested_concurrency = _ACCOUNT_REFRESH_ALL_CONCURRENCY
    concurrency = max(1, min(64, requested_concurrency))
    semaphore = asyncio.Semaphore(concurrency)
    started_at = time.monotonic()
    limits = httpx.Limits(
        max_connections=concurrency,
        max_keepalive_connections=concurrency,
    )
    async with httpx.AsyncClient(timeout=10, limits=limits) as client:
        outcomes = await asyncio.gather(*(
            _fetch_account_refresh(account_id, account, client, semaphore, refresh_buyers=False)
            for account_id, account in selected.items()
        ))

    updates = {
        account_id: fields
        for account_id, fields, _result in outcomes
        if fields is not None
    }
    if updates:
        await asyncio.to_thread(_update_account_fields_batch, updates)
    results = [result for _account_id, _fields, result in outcomes]
    success = sum(bool(result.get("ok")) for result in results)
    failed = len(results) - success
    if _bus:
        _bus.publish({
            "type": "account_refreshed",
            "account_ids": list(selected),
            "success": success,
            "failed": failed,
        })
    return {
        "status": "ok",
        "total": len(results),
        "success": success,
        "failed": failed,
        "concurrency": concurrency,
        "duration_ms": int((time.monotonic() - started_at) * 1000),
        "results": results,
    }


@router.post("/account/refresh")
async def account_refresh(body: dict, request: Request):
    """刷新账号登录态和购买人并持久化。入参 {account_id}。"""
    from ..api import _update_account_fields
    account_id = body.get("account_id", "")
    from ..api import require_account_access
    require_account_access(request, account_id)
    acc = _load_account_record(account_id)
    if not acc:
        raise HTTPException(404, f"账号 {account_id} 不存在")
    sess_data = acc.cookie.get("sess_data", "") or acc.cookie.get("SESSDATA", "")
    if not sess_data:
        _update_account_fields(account_id, {
            "cookie_status": "missing",
            "cookie_error": "账号无 SESSDATA，请重新登录",
            "cookie_checked_at": time.time(),
        })
        return {"error": "账号无 SESSDATA，请重新登录", "logged_in": False}

    with _account_refresh_tasks_guard:
        task = _account_refresh_tasks.get(account_id)
        if task is None or task.done():
            task = asyncio.create_task(_refresh_account(account_id, acc, sess_data))
            _account_refresh_tasks[account_id] = task
            task.add_done_callback(
                lambda completed, current_id=account_id: _clear_account_refresh_task(
                    current_id,
                    completed,
                )
            )
    try:
        # 某个 HTTP 请求断开时，不取消其他请求正在共享的刷新任务。
        return await asyncio.shield(task)
    except (httpx.HTTPError, RuntimeError) as exc:
        log.warning("账号刷新上游请求失败: account=%s error=%s", account_id, exc)
        return {"error": str(exc), "logged_in": False}
    finally:
        if task.done():
            with _account_refresh_tasks_guard:
                if _account_refresh_tasks.get(account_id) is task:
                    _account_refresh_tasks.pop(account_id, None)


async def _refresh_account(account_id: str, acc, sess_data: str):
    from ..api import _bus, _update_account_fields

    _account_id, fields, result = await _fetch_account_refresh(
        account_id, acc, _account_login_client(), asyncio.Semaphore(1), refresh_buyers=True,
    )
    if fields:
        _update_account_fields(account_id, fields)
        _invalidate_refreshed_buyer_cache({account_id: fields})
        if _bus:
            _bus.publish({"type": "account_refreshed", "account_id": account_id})
    log.info(
        "账号与购买人刷新完成: account=%s ok=%s duration_ms=%d",
        account_id,
        result["ok"],
        result.get("duration_ms", 0),
    )
    if not result["ok"]:
        return {
            "error": result["error"],
            "logged_in": bool(fields and fields.get("cookie_status") == "valid"),
            "account_id": account_id,
        }
    return {
        "status": "ok",
        "logged_in": True,
        "account_id": account_id,
        "duration_ms": result["duration_ms"],
    }


# ═══════════════════════════════════════════
#  BHYG 辅助动作：订单 / 奖励 / BWS
# ═══════════════════════════════════════════

@router.post("/order/list")
async def order_list(body: dict, request: Request):
    """查看订单列表。入参 {account_id}。"""
    account_id = str(body.get("account_id", ""))
    from ..api import require_account_read_access
    require_account_read_access(request, account_id)
    acc = _get_account(account_id)
    page = int(body.get("page", 0) or 0)
    page_size = max(1, min(int(body.get("page_size", 20) or 20), 20))
    try:
        data = fetch_order_list_with_bhyg_client(acc, page, page_size)
    except Exception as exc:  # noqa: BLE001
        log.warning("BHYG order list client failed, fallback to direct httpx: %s", exc)
        data = await fetch_order_list_direct(acc, page, page_size)

    order_data = data.get("data") if isinstance(data.get("data"), dict) else {}
    raw_orders = order_data.get("list")
    if data.get("code") not in (0, None):
        return {
            "error": f"{data.get('message', '获取订单列表失败')} (code={data.get('code')})",
            "orders": [],
            "raw": data,
        }
    if raw_orders is None:
        return {
            "error": data.get("message") or "获取订单列表失败：接口返回异常，请确认账号 Cookie 是否仍然有效",
            "orders": [],
            "raw": data,
        }

    orders = []
    for order in raw_orders:
        item = order.get("item_info") or {}
        main_status = main_order_status(
            order.get("status"),
            order.get("refund_status"),
        )
        orders.append({
            "order_id": str(order.get("order_id", "")),
            **main_status,
            "name": item.get("name", ""),
            "screen_name": item.get("screen_name", ""),
            "sku_name": item.get("sku_name") or item.get("sku_desc") or item.get("desc", ""),
            "count": order.get("count") or item.get("count") or "",
            "pay_money": order.get("pay_money") or order.get("total_money") or "",
            "ctime": order.get("ctime", ""),
            "raw": order,
        })
    return {"orders": orders, "count": len(orders)}


def _audit_order_status(order: dict, account_id: str, refreshed_at: float) -> dict:
    return normalize_order_status(order, account_id, refreshed_at)


def _order_status_store():
    """延迟读取 API 生命周期中的 Store，避免模块导入时固定为 None。"""
    from ..api import current_store
    return current_store()


def _last_detected_order_statuses(
    account_id: str, order_ids: set[str]
) -> dict[str, dict]:
    """合并持久化历史与进程缓存，返回每单最新成功检测值。"""
    history: dict[str, dict] = {}
    store = _order_status_store()
    if store is not None:
        try:
            history.update(store.get_order_statuses(account_id, order_ids))
        except Exception as exc:  # noqa: BLE001
            log.warning("读取订单状态历史失败: account=%s error=%s", account_id, exc)
    with _order_status_cache_lock:
        cached = _order_status_cache.get(account_id)
    if cached:
        for order_id, status in cached[1].items():
            if order_id not in order_ids:
                continue
            previous = history.get(order_id)
            if not previous or float(status.get("refreshed_at") or 0) >= float(
                previous.get("refreshed_at") or 0
            ):
                history[order_id] = dict(status)
    for order_id, status in history.items():
        history[order_id] = {
            **status,
            **main_order_status(
                status.get("status"),
                status.get("refund_status"),
            ),
        }
    return history


def _record_detected_order_statuses(statuses: dict[str, dict]) -> None:
    store = _order_status_store()
    if store is None or not statuses:
        return
    try:
        store.record_order_statuses(statuses.values())
    except Exception as exc:  # noqa: BLE001
        log.warning("持久化订单状态历史失败: error=%s", exc)


def _stale_order_statuses(
    account_id: str, order_ids: set[str], refresh_error: str
) -> dict[str, dict]:
    return {
        order_id: {
            **status,
            "stale": True,
            "refresh_error": refresh_error,
        }
        for order_id, status in _last_detected_order_statuses(
            account_id, order_ids
        ).items()
    }


def _order_status_request_limiter() -> asyncio.Semaphore:
    """跨浏览器请求复用同一事件循环的限流器，避免同时冲击平台订单接口。"""
    loop = asyncio.get_running_loop()
    with _account_refresh_tasks_guard:
        limiter = _order_status_request_limiters.get(loop)
        if limiter is None:
            limiter = asyncio.Semaphore(_ORDER_STATUS_CONCURRENCY)
            _order_status_request_limiters[loop] = limiter
        return limiter


def _order_status_platform_error(data: dict) -> tuple[str, bool]:
    """将平台错误归一成可操作提示，并识别适合短暂退避重试的限流。"""
    code = data.get("code")
    message = str(data.get("message") or "").strip()
    normalized = message.lower()
    rate_limited = code in (412, -412, 429, -429) or any(
        marker in normalized
        for marker in ("请慢一点", "太频繁", "频繁", "rate limit", "too many")
    )
    if rate_limited:
        return "平台查询频繁，请稍后重试", True
    if any(marker in normalized for marker in ("登录失败", "未登录", "cookie", "请登录")):
        return "账号登录已失效，请重新登录", False
    if message:
        return f"平台订单查询失败：{message}", False
    return "平台订单状态刷新失败", False


async def _fetch_account_order_statuses(
    account_id: str,
    wanted_order_ids: set[str],
    request: Request,
    force: bool,
    limiter: asyncio.Semaphore,
) -> tuple[dict[str, dict], str]:
    """按账号批量读取近期订单状态；同一账号只触发一组分页请求。"""
    try:
        from ..api import require_account_read_access
        require_account_read_access(request, account_id)
        account = _get_account(account_id)
    except HTTPException:
        message = "账号不可用或登录已失效"
        return _stale_order_statuses(
            account_id, wanted_order_ids, message
        ), message

    now_mono = time.monotonic()
    if not force:
        with _order_status_cache_lock:
            cached = _order_status_cache.get(account_id)
        if cached and now_mono - cached[0] < _ORDER_STATUS_CACHE_SECONDS:
            covered_order_ids = set(cached[1])
            if len(cached) > 2:
                covered_order_ids.update(cached[2])
            # 缓存只对当时实际覆盖的订单有效；换页后出现的新目标必须重新查询。
            if wanted_order_ids <= covered_order_ids:
                return cached[1], ""

    statuses: dict[str, dict] = {}
    refreshed_at = time.time()
    try:
        async with limiter:
            for page in range(_ORDER_STATUS_MAX_PAGES):
                data = None
                for retry in range(_ORDER_STATUS_RATE_LIMIT_RETRIES + 1):
                    data = await fetch_order_list_direct(
                        account,
                        page,
                        _ORDER_STATUS_PAGE_SIZE,
                    )
                    if data.get("code") in (0, None):
                        break
                    user_message, rate_limited = _order_status_platform_error(data)
                    if not rate_limited or retry >= _ORDER_STATUS_RATE_LIMIT_RETRIES:
                        raise RuntimeError(user_message)
                    await asyncio.sleep(
                        _ORDER_STATUS_RETRY_BASE_SECONDS * (2 ** retry)
                    )
                order_data = data.get("data") if isinstance(data.get("data"), dict) else {}
                raw_orders = order_data.get("list")
                if not isinstance(raw_orders, list):
                    raise RuntimeError("平台订单列表返回格式异常")
                for order in raw_orders:
                    normalized = _audit_order_status(order, account_id, refreshed_at)
                    if normalized["order_id"]:
                        statuses[normalized["order_id"]] = normalized
                if wanted_order_ids <= statuses.keys() or len(raw_orders) < _ORDER_STATUS_PAGE_SIZE:
                    break
    except Exception as exc:  # noqa: BLE001
        log.warning("审计订单状态刷新失败: account=%s error=%s", account_id, exc)
        message = str(exc).strip()
        if not message:
            message = "平台订单状态刷新失败"
        elif not message.startswith(("平台", "账号")):
            message = "平台连接失败，请稍后重试"
        return _stale_order_statuses(account_id, wanted_order_ids, message), message

    missing_order_ids = wanted_order_ids - statuses.keys()
    if missing_order_ids:
        # 已取消订单可由账号所有者从近期列表删除，但精确订单详情仍保留真实
        # 状态与下单时间。列表缺失不能直接判为“未找到”。这里使用小型有界
        # 并发逐单核对，最多四个请求，不随批量订单数无限放大。
        detail_limiter = asyncio.Semaphore(_ORDER_INFO_CONCURRENCY)

        async def resolve_deleted_order(order_id: str) -> tuple[str, dict | None]:
            try:
                async with detail_limiter:
                    response = await fetch_order_info(account, order_id)
                if response.get("code") not in (0, None):
                    return order_id, None
                detail = response.get("data")
                if not isinstance(detail, dict):
                    return order_id, None
                if str(detail.get("order_id") or "").strip() != order_id:
                    return order_id, None
                return order_id, _audit_order_status(
                    detail,
                    account_id,
                    refreshed_at,
                )
            except Exception as exc:  # noqa: BLE001
                log.info(
                    "订单详情精确核对未取得结果: account=%s order=%s error=%s",
                    account_id,
                    order_id,
                    exc,
                )
                return order_id, None

        detail_results = await asyncio.gather(*[
            resolve_deleted_order(order_id)
            for order_id in sorted(missing_order_ids)
        ])
        for order_id, status in detail_results:
            if status is not None:
                statuses[order_id] = status

    _record_detected_order_statuses(statuses)
    missing_order_ids = wanted_order_ids - statuses.keys()
    if missing_order_ids:
        statuses.update(_stale_order_statuses(
            account_id,
            set(missing_order_ids),
            "近期订单中未找到",
        ))
    unresolved_order_ids = frozenset(wanted_order_ids - statuses.keys())
    with _order_status_cache_lock:
        _order_status_cache[account_id] = (
            now_mono,
            statuses,
            unresolved_order_ids,
        )
    return statuses, ""


@router.post("/order/statuses")
async def order_statuses(body: dict, request: Request):
    """批量刷新审计页当前可见订单的真实平台状态。"""
    raw_targets = body.get("orders") or []
    if not isinstance(raw_targets, list):
        raise HTTPException(400, "orders 必须是数组")
    if len(raw_targets) > 50:
        raise HTTPException(400, "单次最多刷新 50 笔订单")

    targets: list[dict[str, str]] = []
    grouped: dict[str, set[str]] = {}
    for raw in raw_targets:
        if not isinstance(raw, dict):
            raise HTTPException(400, "订单参数格式错误")
        account_id = str(raw.get("account_id") or "").strip()
        order_id = str(raw.get("order_id") or "").strip()
        if not account_id or not order_id:
            raise HTTPException(400, "订单缺少 account_id 或 order_id")
        targets.append({"account_id": account_id, "order_id": order_id})
        grouped.setdefault(account_id, set()).add(order_id)

    force = bool(body.get("force"))
    limiter = _order_status_request_limiter()
    account_ids = list(grouped)
    resolved = await asyncio.gather(*[
        _fetch_account_order_statuses(
            account_id,
            grouped[account_id],
            request,
            force,
            limiter,
        )
        for account_id in account_ids
    ])

    statuses: dict[str, dict] = {}
    for account_id, (account_statuses, error) in zip(account_ids, resolved):
        for order_id in grouped[account_id]:
            key = f"{account_id}|{order_id}"
            if order_id in account_statuses:
                statuses[key] = account_statuses[order_id]
            elif error:
                statuses[key] = {
                    "account_id": account_id,
                    "order_id": order_id,
                    "found": False,
                    "error": error,
                    "refreshed_at": time.time(),
                }
            else:
                statuses[key] = {
                    "account_id": account_id,
                    "order_id": order_id,
                    "found": False,
                    "status_text": "近期订单中未找到",
                    "refreshed_at": time.time(),
                }
    return {"statuses": statuses, "refreshed_at": time.time()}


@router.post("/order/payparam")
async def order_payparam(body: dict, request: Request):
    """获取待支付订单的支付参数/二维码链接。入参 {account_id, order_id}。"""
    acc = _get_account(body.get("account_id", ""), request)
    order_id = str(body.get("order_id", "")).strip()
    if not order_id:
        raise HTTPException(400, "缺少 order_id")
    headers = show_headers(acc)
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.get(
            "https://show.bilibili.com/api/ticket/order/getpayparam",
            params={"order_id": order_id},
        )
        data = r.json()
    if data.get("code") != 0:
        return {"error": data.get("message", "获取支付参数失败")}
    pay = data.get("data") or {}
    return {"order_id": order_id, "code_url": pay.get("code_url", ""), "pay_param": pay}


@router.post("/lottery/receive")
async def lottery_receive(body: dict, request: Request):
    """活动奖励领取。入参 {account_id, reward_id, activity_code}。"""
    acc = _get_account(body.get("account_id", ""), request)
    reward_id = body.get("reward_id")
    activity_code = str(body.get("activity_code", "")).strip()
    if not reward_id or not activity_code:
        raise HTTPException(400, "缺少 reward_id 或 activity_code")
    csrf = _csrf(acc)
    if not csrf:
        raise HTTPException(400, "账号缺少 bili_jct/csrf，请重新登录")
    headers = {
        "User-Agent": _UA,
        "Cookie": cookie_header(acc),
        "Referer": "https://www.bilibili.com/",
    }
    payload = {
        "reward_id": int(reward_id),
        "activity_code": activity_code,
        "csrf": csrf,
    }
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.post(
            "https://api.bilibili.com/pgc/activity/dokodemoDoor/req/lottery_common_doDirectReceive",
            json=payload,
        )
        data = r.json()
    if data.get("code") != 0:
        return {"error": data.get("message", "领取失败"), "raw": data}
    return {"status": "ok", "raw": data}


@router.post("/bws/reserve/info")
async def bws_reserve_info(body: dict, request: Request):
    """BWS 活动预约信息。入参 {account_id, reserve_date?, reserve_type?}。"""
    acc = _get_account(body.get("account_id", ""), request)
    csrf = _csrf(acc)
    reserve_date = body.get("reserve_date") or "20250711,20250712,20250713"
    reserve_type = body.get("reserve_type", -1)
    headers = {"User-Agent": _UA, "Cookie": cookie_header(acc)}
    params = {"csrf": csrf, "reserve_date": reserve_date, "reserve_type": reserve_type}
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.get(
            "https://api.bilibili.com/x/activity/bws/online/park/reserve/info",
            params=params,
        )
        data = r.json()
    if data.get("code") != 0:
        return {"error": data.get("message", "获取 BWS 预约信息失败"), "errno": data.get("code"), "raw": data}
    return {"status": "ok", "data": data.get("data") or {}}


@router.post("/bws/reserve/do")
async def bws_reserve_do(body: dict, request: Request):
    """BWS 活动预约。入参 {account_id, inter_reserve_id, ticket_no}。"""
    acc = _get_account(body.get("account_id", ""), request)
    csrf = _csrf(acc)
    reserve_id = body.get("inter_reserve_id")
    ticket_no = str(body.get("ticket_no", "")).strip()
    if not reserve_id or not ticket_no:
        raise HTTPException(400, "缺少 inter_reserve_id 或 ticket_no")
    headers = {"User-Agent": _UA, "Cookie": cookie_header(acc)}
    payload = {"csrf": csrf, "inter_reserve_id": int(reserve_id), "ticket_no": ticket_no}
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.post(
            "https://api.bilibili.com/x/activity/bws/online/park/reserve/do",
            data=payload,
        )
        data = r.json()
    if data.get("code") != 0:
        return {"error": data.get("message", "预约失败"), "errno": data.get("code"), "raw": data}
    return {"status": "ok", "raw": data}


@router.post("/bws/ticket/bind")
async def bws_ticket_bind(body: dict, request: Request):
    """BWS 门票绑定。入参 {account_id, id_type, user_name, personal_id, ticket_no}。"""
    acc = _get_account(body.get("account_id", ""), request)
    csrf = _csrf(acc)
    user_name = str(body.get("user_name", "")).strip()
    personal_id = str(body.get("personal_id", "")).strip()
    ticket_no = str(body.get("ticket_no", "")).strip()
    if not user_name or not personal_id or not ticket_no:
        raise HTTPException(400, "缺少 user_name、personal_id 或 ticket_no")
    headers = {"User-Agent": _UA, "Cookie": cookie_header(acc)}
    payload = {
        "bid": int(body.get("bid", 202501)),
        "csrf": csrf,
        "id_type": int(body.get("id_type", 0)),
        "personal_id": personal_id,
        "ticket_no": ticket_no,
        "user_name": user_name,
    }
    async with httpx.AsyncClient(timeout=10, headers=headers) as client:
        r = await client.post(
            "https://api.bilibili.com/x/activity/bws/online/park/ticket/bind",
            data=payload,
        )
        data = r.json()
    if data.get("code") != 0:
        return {"error": data.get("message", "绑定失败"), "errno": data.get("code"), "raw": data}
    return {"status": "ok", "raw": data}


@router.post("/push/test")
async def push_test(body: dict):
    """测试 BHYG 原生 push_config。入参 {push_config, ticket_name?, buyers?, username?}。"""
    push_config = body.get("push_config") or {"push_actions": []}
    if not isinstance(push_config, dict) or not isinstance(push_config.get("push_actions", []), list):
        raise HTTPException(400, "push_config 必须是 BHYG 兼容 JSON，且包含 push_actions 数组")
    if not push_config.get("push_actions"):
        return {"error": "push_actions 为空，没有可测试的推送渠道"}
    root = bhyg_root()
    if not os.path.isdir(root):
        raise HTTPException(400, f"BHYG_ROOT 不存在: {root}")
    if root not in sys.path:
        sys.path.insert(0, root)
    from push import do_push
    ok = do_push(
        push_config,
        "ticket-dispatcher 测试推送",
        body.get("ticket_name") or "BHYG 测试项目",
        body.get("buyers") or "测试购买人",
        body.get("username") or "ticket-dispatcher",
        code_url=body.get("code_url") or "",
    )
    return {"status": "ok" if ok else "failed", "success": bool(ok)}


# 自动注册
from .bilibili_follow import router as follow_router
router.include_router(follow_router)
register_api_router(router)
